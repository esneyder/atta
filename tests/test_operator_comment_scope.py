"""T4 A2 (hallazgos-atta-video): operator comments are applied only while the issue is open and
still has the queue label (the rule of `atta refresh`)."""

import unittest
from unittest import mock

import support  # noqa: F401
from test_needs_human_comment import HumanCommentBase, comment

from atta.spine import feedback


class ScopeTests(HumanCommentBase):
    def setUp(self):
        super().setUp()
        self.put([comment("IC_1", "operador", "Usa ; como separador")])

    def set_issue(self, **fields):
        st = self.state()
        st["issues"]["12"].update(fields)
        self.write_state(st)

    def test_closed_issue_is_not_answered_by_queue(self):
        self.set_issue(state="CLOSED")
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0, err)
        self.assert_untouched()
        self.assertIn("Aviso: el issue #12 está cerrado o salió de la cola", err)
        self.assertIn(self.job()["id"], err)

    def test_issue_without_queue_label_is_not_answered_by_queue(self):
        self.set_issue(labels=[{"name": "atta:needs-human"}])
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0, err)
        self.assert_untouched()
        self.assertIn("Aviso: el issue #12 está cerrado o salió de la cola", err)

    def test_refresh_refuses_closed_and_does_not_apply(self):
        self.set_issue(state="CLOSED")
        from test_flow import JID
        code, out, err = self.run_cmd("refresh", JID)
        self.assertEqual(code, 2)
        self.assert_untouched()

    def test_open_labelled_issue_is_still_answered(self):
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual(self.feedback_files(), ["feedback-1.md"])

    def test_write_failure_warns_instead_of_crashing_the_queue(self):
        with mock.patch.object(feedback, "submit_comment", side_effect=OSError("disco")):
            code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0, err)
        self.assert_untouched()
        self.assertIn("Aviso: no apliqué el comentario de @operador a", err)
        self.assertIn("disco", err)


if __name__ == "__main__":
    unittest.main()
