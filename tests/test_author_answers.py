"""T2 (multiusuario, S3/D2): a needs-human job is also answered by the ticket's author when the
author is not a bot and has write access to the repo; the operator always counts."""

import json
import unittest

import support  # noqa: F401
from test_flow import JID
from test_needs_human_comment import HumanCommentBase, comment, EARLY

from atta.spine import github
from atta.spine.events import read_events

PERM_KEY = "api repos/{owner}/{repo}/collaborators/%s/permission"


class AuthorBase(HumanCommentBase):
    def setUp(self):
        super().setUp()
        github.clear_permission_cache()
        self.addCleanup(github.clear_permission_cache)

    def perms(self, **perms):
        st = self.state()
        st["permissions"] = perms
        self.write_state(st)

    def snapshot(self):
        job_dir = self.store.job_dir(JID)
        moves = [(e.get("from"), e.get("to")) for e in read_events(job_dir) if e.get("to")]
        return (self.job()["stage"], moves, self.feedback_files(),
                (job_dir / "human-comments.json").exists())


class PermissionTests(AuthorBase):
    def test_permission_and_can_write(self):
        self.perms(ana="admin", bea="maintain", cai="write", dan="triage")
        self.assertEqual(github.permission("ana"), "admin")
        self.assertEqual(github.permission("nadie"), "read")  # fake default
        self.assertEqual([github.can_write(x) for x in ("ana", "bea", "cai", "dan", "nadie")],
                         [True, True, True, False, False])

    def test_permission_is_cached_per_login(self):
        self.perms(ana="write")
        github.permission("ana")
        github.permission("ANA")
        calls = [c for c in self.state()["calls"] if "permission" in " ".join(c["argv"])]
        self.assertEqual(len(calls), 1)


class AuthorAnswerTests(AuthorBase):
    def test_author_with_write_answers_like_the_operator(self):
        self.perms(autora="write")
        self.put([comment("IC_1", "autora", "Usa ; como separador")])
        rows, _ = self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual((self.store.job_dir(JID) / "feedback-1.md").read_bytes(),
                         "Usa ; como separador".encode())
        self.assertEqual((rows[0]["action"], rows[0]["stage"]), ("resume", "build"))
        last = read_events(self.store.job_dir(JID))[-1]
        self.assertEqual((last["from"], last["to"]), ("needs-human", "build"))
        self.assertEqual(last["answered_by"], "autora")

    def test_pr_comment_of_the_author_works(self):
        self.perms(autora="maintain")
        self.put(pr_comments=[comment("PC_1", "autora", "Cambia el nombre")])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")

    def test_case_insensitive_login(self):
        self.perms(autora="write")
        self.put([comment("IC_1", "Autora", "hola")])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual(read_events(self.store.job_dir(JID))[-1]["answered_by"], "Autora")

    def test_job_author_stored_with_other_case(self):
        self.perms(autora="write")
        self.set_job(author="AUTORA")
        self.put([comment("IC_1", "autora", "hola")])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")

    def test_author_with_read_is_ignored(self):
        self.perms(autora="read")
        self.put([comment("IC_1", "autora", "hola")])
        before = self.snapshot()
        rows, _ = self.queue_rows()
        self.assertEqual(self.snapshot(), before)
        self.assert_untouched()
        self.assertEqual(rows[0]["action"], "hold")

    def test_collaborator_with_write_who_is_not_the_author_is_ignored(self):
        self.perms(autora="write", tercero="admin")
        self.put([comment("IC_1", "tercero", "yo mando")])
        before = self.snapshot()
        self.queue_rows()
        self.assertEqual(self.snapshot(), before)
        self.assert_untouched()

    def test_bot_author_is_ignored(self):
        self.perms(autora="write")
        self.set_job(author_is_bot=True)
        self.put([comment("IC_1", "autora", "hola")])
        before = self.snapshot()
        self.queue_rows()
        self.assertEqual(self.snapshot(), before)
        self.assert_untouched()
        self.assertEqual([c for c in self.state()["calls"] if "permission" in " ".join(c["argv"])],
                         [])

    def test_author_comment_before_escalation_is_ignored(self):
        self.perms(autora="write")
        self.put([comment("IC_1", "autora", "viejo", at=EARLY)])
        self.queue_rows()
        self.assert_untouched()

    def test_operator_answer_has_answered_by(self):
        self.put([comment("IC_1", "operador", "hola")])
        self.queue_rows()
        self.assertEqual(read_events(self.store.job_dir(JID))[-1]["answered_by"], "operador")

    def test_refresh_applies_author_answer(self):
        self.perms(autora="write")
        self.put([comment("IC_1", "autora", "hola")])
        code, out, err = self.run_cmd("refresh", JID)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "build")


class LookupFailureTests(AuthorBase):
    WARNING = ("Aviso: no pude consultar el permiso de @autora en GitHub (%s): solo cuenta la "
               "respuesta del operador.")

    def fail_lookup(self):
        st = self.state()
        st["permissions"] = {"autora": "write"}
        st["fail"] = {PERM_KEY % "autora": "HTTP 502"}
        self.write_state(st)

    def test_author_ignored_and_warned(self):
        self.fail_lookup()
        self.put([comment("IC_1", "autora", "hola")])
        before = self.snapshot()
        _, err = self.queue_rows()
        self.assertEqual(self.snapshot(), before)
        line = next(x for x in err.splitlines() if "no pude consultar el permiso" in x)
        self.assertTrue(line.startswith("Aviso: no pude consultar el permiso de @autora en "
                                        "GitHub ("), line)
        self.assertTrue(line.endswith("): solo cuenta la respuesta del operador."), line)
        self.assertIn("HTTP 502", line)

    def test_operator_still_works(self):
        self.fail_lookup()
        self.put([comment("IC_1", "autora", "no"), comment("IC_2", "operador", "sí")])
        self.queue_rows()
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual((self.store.job_dir(JID) / "feedback-1.md").read_text(encoding="utf-8"),
                         "sí")
        self.assertEqual(read_events(self.store.job_dir(JID))[-1]["answered_by"], "operador")


class FilterCommentsCaseTests(unittest.TestCase):
    def test_filter_comments_is_case_insensitive_and_keeps_the_login(self):
        rows = github.filter_comments(
            [{"author": {"login": "Autora"}, "body": "a"},
             {"author": {"login": "OPERADOR"}, "body": f"{github.MARKER}\nb"},
             {"author": {"login": "otro"}, "body": "c"}], "autora", "operador")
        self.assertEqual([r["author"] for r in rows], ["Autora", github.ATTA_AUTHOR])


if __name__ == "__main__":
    unittest.main()
