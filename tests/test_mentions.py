"""T4 (multiusuario, S6/D4): Atta's comments that open a wait or a rejection start with
`@author` (never for the operator, a bot or a missing author); MARKER/journal keep working."""

import json
import unittest

import support  # noqa: F401
from flow_support import HandoffBase, JID, MergeBase, write

from atta.spine import github, issue as issue_mod

ESCALATE_TRIGGER = ("baseRefName", "main")


def first_line(body):
    return body.splitlines()[0]


class MentionHelpers(unittest.TestCase):
    def test_sign_without_mention_is_unchanged(self):
        self.assertEqual(github.sign("reina", "hola"), "<!-- atta -->\nhola\n\n— La Reina · Atta\n")

    def test_sign_with_mention_opens_the_first_line_and_keeps_the_marker(self):
        body = github.sign("reina", "hola", "@ana ")
        self.assertEqual(first_line(body), "@ana <!-- atta -->")
        self.assertTrue(body.startswith("@ana "))
        self.assertIn(github.MARKER, body)

    def test_marker_comment_with_mention_is_still_atta_in_issue_md(self):
        body = github.sign("exploradora", "¿Qué formato?", "@ana ")
        kept = github.filter_comments(
            [{"author": {"login": "Operador"}, "body": body},
             {"author": {"login": "ana"}, "body": "CSV"}], "ana", "operador")
        self.assertEqual([c["author"] for c in kept], [github.ATTA_AUTHOR, "ana"])

    def test_someone_else_typing_the_marker_with_a_mention_is_not_atta(self):
        kept = github.filter_comments(
            [{"author": {"login": "ana"}, "body": github.sign("reina", "x", "@ana ")}],
            "ana", "operador")
        self.assertEqual(kept[0]["author"], "ana")

    def test_journal_comment_with_a_mention_is_still_dropped(self):
        journal = github.sign("espina", "<!-- atta:journal job=j episode=1 -->\nBitácora", "@ana ")
        other = {"author": {"login": "operador"}, "body": github.sign("reina", "hola", "@ana ")}
        kept = github.drop_journal([{"author": {"login": "operador"}, "body": journal}, other])
        self.assertEqual(kept, [other])

    def test_mention_for_rules(self):
        github.clear_operator_cache()
        self.addCleanup(github.clear_operator_cache)
        github._OPERATOR[(tuple(github.command()), None)] = "Operador"
        self.assertEqual(github.mention_for({"author": "ana"}), "@ana ")
        self.assertEqual(github.mention_for({"author": "OPERADOR"}), "")
        self.assertEqual(github.mention_for({"author": "app/dependabot"}), "")
        self.assertEqual(github.mention_for({"author": "robot", "author_is_bot": True}), "")
        self.assertEqual(github.mention_for({}), "")


class Mentions(MergeBase):
    def setUp(self):
        super().setUp()
        github.clear_operator_cache()
        self.addCleanup(github.clear_operator_cache)

    def comments(self, on):
        return [c["body"] for c in self.state().get("comments", []) if c["on"] == on]

    def note_comment(self, role="exploradora"):
        note = self.tmp / "nota.md"
        write(note, "Necesito saber el formato.")
        self.ok("comment", JID, "--role", role, "--on", "issue", "--file", str(note))
        return self.comments("issue")[-1]

    def test_needs_info_and_rejected_notes_mention_the_author(self):  # the --file notes
        body = self.note_comment()
        self.assertEqual(first_line(body), "@autora <!-- atta -->")
        self.assertEqual(self.note_comment("cortadora").splitlines()[0], "@autora <!-- atta -->")

    def test_needs_human_escalation_mentions_the_author(self):
        st = self.state()
        st["prs"][0]["baseRefName"] = "main"
        self.write_state(st)
        self.merge()
        self.assertEqual(self.job()["stage"], "needs-human")
        body, = self.comments("pr")
        self.assertTrue(body.startswith("@autora <!-- atta -->\n"), body)

    def test_awaiting_merge_comment_mentions_the_author(self):
        self.set_job(intake={"risk": "medium", "surfaces": [], "decision": "ACCEPT"})
        self.ok("handoff", JID)
        self.assertEqual(self.job()["stage"], "awaiting-merge")
        body, = self.comments("pr")
        self.assertTrue(body.startswith("@autora <!-- atta -->\n"), body)

    def test_no_mention_when_the_author_is_the_operator(self):
        self.set_job(author="Operador")
        self.assertEqual(first_line(self.note_comment()), "<!-- atta -->")

    def test_no_mention_for_a_bot_or_a_missing_author(self):
        self.set_job(author="app/dependabot", author_is_bot=True)
        self.assertEqual(first_line(self.note_comment()), "<!-- atta -->")
        job = self.job()
        job.pop("author")
        job.pop("author_is_bot")
        self.store.save(job)
        self.assertEqual(first_line(self.note_comment()), "<!-- atta -->")

    def test_other_comments_do_not_mention(self):
        # `publish` (MergeBase.setUp) posted the PR-opened comment on the issue
        issue_comments = self.comments("issue")
        self.assertTrue(issue_comments)
        self.assertEqual([b for b in issue_comments if b.startswith("@")], [])

    def test_operator_lookup_failure_still_mentions(self):
        st = self.state()
        st["fail"] = {"api user": "boom"}
        self.write_state(st)
        self.assertEqual(first_line(self.note_comment()), "@autora <!-- atta -->")

    def test_operator_is_asked_once_per_process(self):
        def asked():
            return len([c for c in self.state()["calls"] if c["argv"][:2] == ["api", "user"]])
        before = asked()
        self.note_comment()
        self.note_comment()
        self.assertEqual(asked() - before, 1)


class IssueMdRender(unittest.TestCase):
    def test_issue_md_renders_a_mentioned_atta_comment_as_atta(self):
        import tempfile
        from pathlib import Path
        body = github.sign("exploradora", "¿Qué formato?", "@ana ")
        comments = github.filter_comments([{"author": {"login": "operador"}, "body": body}],
                                          "ana", "operador")
        with tempfile.TemporaryDirectory() as d:
            issue_mod.write_issue_md(Path(d), 5, "t", "cuerpo", comments,
                                     allowed_authors={c["author"] for c in comments})
            text = (Path(d) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("@Atta", text)
        self.assertNotIn("@operador", text)


if __name__ == "__main__":
    unittest.main()
