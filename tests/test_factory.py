"""D6 (S7): one factory per repository. `factory_id` per checkout, `factory=<id>` in the marker of
Atta's comments (old `<!-- atta -->` still recognised), `atta start` refuses another factory."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import support  # noqa: F401
from flow_support import JID, FlowBase, issue
from support import TempDirMixin

from atta.spine import factory, feedback, github, machine

ROOT = Path(__file__).resolve().parent.parent
OTHER = "0123456789ab"
OLD = "<!-- atta -->"


def signed(factory_id, text="hola"):
    return github.sign("reina", text, factory_id=factory_id)


class FactoryIdTests(TempDirMixin, unittest.TestCase):
    def test_read_before_creation_is_none_and_writes_nothing(self):
        self.assertIsNone(factory.read_id(self.tmp / "jobs"))
        self.assertFalse((self.tmp / "jobs").exists())

    def test_id_is_12_hex_created_once_and_stable(self):
        jobs = self.tmp / "jobs"
        first = factory.get_id(jobs)
        self.assertRegex(first, r"\A[0-9a-f]{12}\Z")
        self.assertEqual((jobs / ".factory").read_text(encoding="utf-8").strip(), first)
        self.assertEqual(factory.get_id(jobs), first)
        self.assertEqual(factory.read_id(jobs), first)

    def test_other_checkout_gets_another_id(self):
        self.assertNotEqual(factory.get_id(self.tmp / "a"), factory.get_id(self.tmp / "b"))

    def test_concurrent_creation_ends_with_the_same_id(self):
        jobs = self.tmp / "jobs"
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from atta.spine import factory; print(factory.get_id(sys.argv[2]))")
        procs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(jobs)],
                                  stdout=subprocess.PIPE, text=True) for _ in range(8)]
        ids = {p.communicate()[0].strip() for p in procs}
        self.assertEqual(len(ids), 1, ids)
        self.assertEqual(ids, {(jobs / ".factory").read_text(encoding="utf-8").strip()})
        self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])


class MarkerTests(unittest.TestCase):
    def test_signed_comment_carries_the_id_in_the_marker(self):
        body = signed(OTHER)
        self.assertTrue(body.startswith(f"<!-- atta factory={OTHER} -->\n"), body)
        self.assertEqual(github.factory_of(body), OTHER)
        self.assertTrue(github.is_atta(body))

    def test_mention_still_opens_the_line_and_is_recognised(self):
        body = github.sign("reina", "hola", "@ana ", factory_id=OTHER)
        self.assertTrue(body.startswith(f"@ana <!-- atta factory={OTHER} -->\n"), body)
        self.assertEqual(github.factory_of(body), OTHER)

    def test_old_marker_is_atta_without_factory(self):
        self.assertTrue(github.is_atta(f"{OLD}\nx"))
        self.assertIsNone(github.factory_of(f"{OLD}\nx"))
        self.assertTrue(github.is_atta(f"@ana {OLD}\nx"))

    def test_plain_text_is_not_atta(self):
        for text in ("hola", "<!-- atta:journal job=x -->", "<!-- atta factory= -->"):
            self.assertFalse(github.is_atta(text), text)
            self.assertIsNone(github.factory_of(text), text)

    def test_filter_comments_treats_both_forms_as_atta(self):
        rows = github.filter_comments(
            [{"author": {"login": "operador"}, "body": signed(OTHER)},
             {"author": {"login": "operador"}, "body": f"{OLD}\nviejo"},
             {"author": {"login": "autora"}, "body": signed(OTHER)}], "autora", "operador")
        self.assertEqual([r["author"] for r in rows], ["Atta", "Atta", "autora"])

    def test_drop_journal_drops_a_signed_journal(self):
        journal = github.sign("espina", f"{github.JOURNAL_MARKER} job=j episode=1 -->\nB",
                              factory_id=OTHER)
        kept = github.drop_journal([{"body": journal}, {"body": signed(OTHER)}])
        self.assertEqual(kept, [{"body": signed(OTHER)}])

    def test_operator_answer_excludes_both_marked_forms(self):
        import tempfile
        from atta.spine.events import append_event
        for body, counts in ((signed(OTHER), False), (f"{OLD}\nx", False), ("respuesta", True)):
            with tempfile.TemporaryDirectory() as d:
                job_dir = Path(d)
                append_event(job_dir, {"ts": "2000-01-01T00:00:00Z", "job": "j",
                                       "event": "transition", "to": "needs-human"})
                found = feedback.operator_answer(
                    job_dir, "operador", [{"id": 1, "author": {"login": "operador"}, "body": body,
                      "createdAt": "2030-01-01T00:00:00Z"}])
                self.assertEqual(found is not None, counts, body)


class SigningTests(FlowBase):
    def test_comment_command_signs_with_this_checkouts_id(self):
        self.ok("start", "12")
        note = self.tmp / "nota.md"
        note.write_text("Listo.\n", encoding="utf-8")
        self.ok("comment", JID, "--role", "reina", "--file", str(note))
        body = self.state()["comments"][-1]["body"]
        own = (self.jobs_dir / ".factory").read_text(encoding="utf-8").strip()
        self.assertEqual(github.factory_of(body), own)
        self.assertRegex(own, r"\A[0-9a-f]{12}\Z")


class StartRefusalTests(FlowBase):
    def set_comments(self, *comments, number=12):
        st = self.state()
        st["issues"][str(number)]["comments"] = list(comments)
        self.write_state(st)

    def snapshot(self):
        return sorted(str(p.relative_to(self.tmp)) for p in self.jobs_dir.rglob("*")) \
            if self.jobs_dir.exists() else []

    def refusal(self):
        return f"#12: lo tomó otra fábrica ({OTHER}); en un repositorio corre una sola fábrica.\n"

    def assert_refused(self, *argv):
        before = self.snapshot()
        code, out, err = self.run_cmd(*(argv or ("start", "12")))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, self.refusal())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.list_ids(), [])
        self.assertFalse((self.jobs_dir / ".factory").exists())
        for prefix in (["issue", "edit"], ["issue", "comment"], ["label", "create"]):
            self.assertEqual(self.gh_by(*prefix), [])

    def test_foreign_marker_from_the_operator_refuses_and_writes_nothing(self):
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        self.assert_refused()

    def test_foreign_marker_from_anyone_refuses(self):
        self.set_comments({"author": {"login": "extraño"}, "body": signed(OTHER)})
        self.assert_refused()

    def test_foreign_marker_with_a_mention_refuses(self):
        self.set_comments({"author": {"login": "operador"},
                           "body": github.sign("reina", "x", "@autora ", factory_id=OTHER)})
        self.assert_refused()

    def test_own_marker_does_not_block(self):
        own = factory.get_id(self.jobs_dir)
        self.set_comments({"author": {"login": "operador"}, "body": signed(own)})
        self.assertEqual(self.ok("start", "12"), JID + "\n")
        text = (self.store.job_dir(JID) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("### @Atta\n\n> <!-- atta factory=", text)

    def test_old_marker_does_not_block(self):
        self.set_comments({"author": {"login": "operador"}, "body": f"{OLD}\nviejo"})
        self.assertEqual(self.ok("start", "12"), JID + "\n")
        text = (self.store.job_dir(JID) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("### @Atta\n\n> <!-- atta -->\n> viejo", text)

    def test_issue_without_comments_starts(self):
        self.set_comments()
        self.assertEqual(self.ok("start", "12"), JID + "\n")

    def test_reopen_with_own_comments_still_works(self):
        self.ok("start", "12")
        own = factory.get_id(self.jobs_dir)
        machine.advance(self.store, JID, "rejected")
        self.set_comments({"author": {"login": "operador"}, "body": signed(own)})
        self.assertIn("Reabrí #12", self.ok("reopen", "12"))

    def test_reopen_with_another_factorys_comment_refuses(self):
        self.ok("start", "12")
        machine.advance(self.store, JID, "rejected")
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        before = self.snapshot()
        code, out, err = self.run_cmd("reopen", "12")
        self.assertEqual((code, out, err), (2, "", self.refusal()))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.list_ids(), [JID])


if __name__ == "__main__":
    unittest.main()
