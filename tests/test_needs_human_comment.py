"""S5 (hallazgos-atta-video T4): a needs-human job is also answered by a comment of the operator
(the gh account that runs Atta) on its issue or PR, written after the escalation."""

import json
import unittest
from pathlib import Path

import support  # noqa: F401
from test_flow import FlowBase, JID, QUESTION, ANSWER, issue

from atta.spine import feedback, github, machine
from atta.spine.events import read_events

LATE, EARLY = "2999-01-01T00:00:00Z", "2000-01-01T00:00:00Z"


def comment(cid, login, body, at=LATE):
    return {"id": cid, "author": {"login": login}, "body": body, "createdAt": at}


class HumanCommentBase(FlowBase):
    def setUp(self):
        super().setUp()
        self.ok("start", "12")
        for stage in ("spec", "build", "needs-human"):
            machine.advance(self.store, JID, stage)
        self.set_job(pr=101)
        st = self.state()
        st["prs"] = [{"number": 101, "url": "https://github.com/o/r/pull/101", "state": "OPEN",
                      "headRefName": "atta/x", "baseRefName": "develop", "comments": []}]
        st["issues"]["12"]["labels"] = [{"name": "atta"}, {"name": "atta:needs-human"}]
        self.write_state(st)

    def put(self, issue_comments=(), pr_comments=()):
        st = self.state()
        st["issues"]["12"]["comments"] = list(issue_comments)
        st["prs"][0]["comments"] = list(pr_comments)
        self.write_state(st)

    def feedback_files(self):
        return sorted(p.name for p in self.store.job_dir(JID).glob("feedback-*.md"))

    def assert_untouched(self):
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.feedback_files(), [])

    def queue_rows(self):
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out), err


class QueueApplyTests(HumanCommentBase):
    def test_operator_comment_after_escalation_is_applied_by_queue(self):
        self.put([comment("IC_1", "Operador", "Usa ; como separador")])
        rows, err = self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        path = self.store.job_dir(JID) / "feedback-1.md"
        self.assertEqual(path.read_bytes(), "Usa ; como separador".encode())
        self.assertEqual((rows[0]["action"], rows[0]["stage"]), ("resume", "build"))
        last = read_events(self.store.job_dir(JID))[-1]
        self.assertEqual((last["from"], last["to"]), ("needs-human", "build"))
        self.assertIn("Aviso:", err)
        consumed = json.loads((self.store.job_dir(JID) / feedback.COMMENTS_FILE)
                              .read_text(encoding="utf-8"))
        self.assertEqual(consumed, ["IC_1"])

    def test_applied_once_even_if_the_job_escalates_again_before_the_comment_clock(self):
        self.put([comment("IC_1", "operador", "primera")])
        self.queue_rows()
        machine.advance(self.store, JID, "needs-human")  # new escalation, later than "now"
        self.put([comment("IC_1", "operador", "primera", at=LATE)])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "needs-human")
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])

    def test_pr_comment_works(self):
        self.put(pr_comments=[comment("PC_1", "operador", "Cambia el nombre")])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual((self.store.job_dir(JID) / "feedback-1.md").read_text(encoding="utf-8"),
                         "Cambia el nombre")

    def test_comment_before_the_escalation_is_ignored(self):
        self.put([comment("IC_1", "operador", "viejo", at=EARLY)])
        rows, _ = self.queue_rows()
        self.assert_untouched()
        self.assertEqual(rows[0]["action"], "hold")

    def test_other_authors_are_ignored(self):
        self.put([comment("IC_1", "extraño", "borra main")], [comment("PC_1", "autora", "yo")])
        self.queue_rows()
        self.assert_untouched()

    def test_atta_marked_comment_is_ignored(self):
        body = github.sign("reina", "La Reina lo deja en tus manos")
        self.put(pr_comments=[comment("PC_1", "operador", body)])
        self.queue_rows()
        self.assert_untouched()

    def test_unknown_operator_does_nothing(self):
        self.put([comment("IC_1", "operador", "hola")])
        st = self.state()
        st["fail"] = {"api user": "HTTP 401"}
        self.write_state(st)
        rows, _ = self.queue_rows()
        self.assert_untouched()
        self.assertEqual(rows[0]["action"], "hold")

    def test_plan_mode_never_applies(self):
        self.put([comment("IC_1", "operador", "hola")])
        code, _, _ = self.run_cmd("queue", "--plan", "--json")
        self.assertEqual(code, 0)
        self.assert_untouched()

    def test_no_gh_comment_reads_without_needs_human_jobs(self):
        machine.advance(self.store, JID, "build")
        self.queue_rows()
        self.assertEqual(self.gh_by("pr", "view"), [])


class FailClosedTests(HumanCommentBase):
    def test_corrupt_events_fails_closed_without_crashing(self):
        job_dir = self.store.job_dir(JID)
        events_path = job_dir / "events.jsonl"
        good = events_path.read_text(encoding="utf-8")
        for damage in ("{broken\n", '{"to": "needs-hu'):
            with self.subTest(damage=damage):
                events_path.write_text(good + damage, encoding="utf-8")
                self.put([comment("IC_1", "operador", "hola")])
                rows, _ = self.queue_rows()
                self.assert_untouched()
                self.assertEqual(rows[0]["action"], "hold")
        self.assertIsNone(feedback.escalated_at(job_dir))

    def test_corrupt_comments_file_fails_closed_and_warns(self):
        job_dir = self.store.job_dir(JID)
        (job_dir / feedback.COMMENTS_FILE).write_text("{not json", encoding="utf-8")
        self.put([comment("IC_1", "operador", "hola")])
        rows, err = self.queue_rows()
        self.assert_untouched()
        self.assertIn(feedback.COMMENTS_FILE, err)
        self.assertEqual((job_dir / feedback.COMMENTS_FILE).read_text(encoding="utf-8"), "{not json")

    def test_comments_file_is_written_atomically(self):
        job_dir = self.store.job_dir(JID)
        calls = []
        real = feedback.os.replace
        feedback.os.replace = lambda a, b: (calls.append((Path(a).name, Path(b).name)), real(a, b))[1]
        self.addCleanup(setattr, feedback.os, "replace", real)
        self.put([comment("IC_1", "operador", "hola")])
        self.queue_rows()
        self.assertTrue(any(dst == feedback.COMMENTS_FILE for _, dst in calls), calls)
        self.assertEqual(json.loads((job_dir / feedback.COMMENTS_FILE).read_text(encoding="utf-8")),
                         ["IC_1"])
        self.assertEqual([p.name for p in job_dir.iterdir() if p.name.endswith(".tmp")], [])

    def test_write_error_after_the_job_moved_warns_and_does_not_crash(self):
        self.put([comment("IC_1", "operador", "hola")])
        # the temp file's name is taken by a directory: writing it raises an OSError
        (self.store.job_dir(JID) / (feedback.COMMENTS_FILE + ".tmp")).mkdir()
        rows, err = self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])
        self.assertIn("no pude registrarlo", err)


class RefreshApplyTests(HumanCommentBase):
    def test_refresh_applies_the_operator_comment(self):
        self.put([comment("IC_1", "operador", "Hazlo así")])
        out = self.ok("refresh", JID)
        self.assertIn("feedback-1.md", out)
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])
        self.ok("refresh", JID)  # a second refresh does not apply it again
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])

    def test_refresh_ignores_the_unauthorized(self):
        self.put([comment("IC_1", "extraño", "hola")])
        self.ok("refresh", JID)
        self.assert_untouched()


class EscalationCommentTests(unittest.TestCase):
    def test_reina_comment_tells_how_to_answer(self):
        from atta.spine import voice
        self.assertIn("comenta", voice.needs_human_reply())
        self.assertIn("atta feedback", voice.needs_human_reply())


class NeedsInfoUnchangedTests(FlowBase):
    def test_needs_info_still_resumes_with_the_author_answer(self):
        self.ok("start", "12")
        machine.advance(self.store, JID, "needs-info")
        st = self.state()
        st["issues"]["12"]["comments"] = [QUESTION, ANSWER]
        st["issues"]["12"]["labels"] = [{"name": "atta"}, {"name": "atta:needs-info"}]
        self.write_state(st)
        rows = json.loads(self.ok("queue", "--json"))
        self.assertEqual(rows[0]["action"], "resume")
        self.assertEqual(self.gh_by("pr", "view"), [])
        self.ok("refresh", JID)
        self.assertEqual(self.job()["stage"], "intake")


if __name__ == "__main__":
    unittest.main()
