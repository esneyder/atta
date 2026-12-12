"""S2: «la base ya contiene HEAD» with the job's PR merged closes the job instead of stopping."""

import subprocess
import unittest
from unittest import mock

import support  # noqa: F401

from atta.spine import flow, gate, github
from test_gate_bypass import BypassFixture, git

CONTAINS = "base_ref «atta/2-y» ya contiene HEAD: el diff quedaría vacío."
SHA = "a" * 40


class BaseContainsHeadMergedTests(BypassFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        git(self.wt, "branch", "atta/2-y", "HEAD")
        other = self.tmp / "wt2"
        git(self.main, "worktree", "add", "-q", str(other), "atta/2-y")
        try:
            git(other, "commit", "-q", "--allow-empty", "-m", "adelante")
        finally:
            subprocess.run(["git", "-C", str(self.main), "worktree", "remove", "--force",
                            str(other)], capture_output=True)
        self.job = {"id": "12-job", "stage": "gate", "branch": "atta/12-job", "pr": 41}

    def pr(self, state="MERGED", **fields):
        return {"state": state, "baseRefName": "develop", "headRefName": "atta/12-job",
                "headRefOid": SHA, **fields}

    def gate(self, job=None):
        return self.run_gate(base_ref="atta/2-y", job=job)

    def run_gate(self, job=None, **kw):
        kw.setdefault("config", self.cfg)
        return gate.run_gate(self.main, self.wt, job or self.job, self.round, **kw)

    def test_merged_pr_closes_the_job(self):
        with mock.patch.object(github, "merge_state", return_value=self.pr()), \
                mock.patch.object(flow, "_finish_human_merge", return_value=0) as finish:
            result = self.run_gate(base_ref="atta/2-y")
        finish.assert_called_once()
        self.assertEqual(finish.call_args.args[3]["pr"], 41)
        self.assertFalse(result.passed)
        self.assertEqual(result.kind, "merged")
        self.assertIn("El PR #41 ya está fusionado", result.summary)
        self.assertFalse((self.round / "checks.md").exists())

    def test_open_pr_keeps_the_error(self):
        with mock.patch.object(github, "merge_state", return_value=self.pr("OPEN")), \
                mock.patch.object(flow, "_finish_human_merge") as finish:
            with self.assertRaises(gate.GateError) as ctx:
                self.run_gate(base_ref="atta/2-y")
        self.assertEqual(str(ctx.exception), CONTAINS)
        finish.assert_not_called()

    def test_unreadable_pr_or_no_pr_or_plain_id_keeps_the_error(self):
        for job, patch in (
                (self.job, mock.patch.object(github, "merge_state",
                                             side_effect=github.GhError("sin red"))),
                ({**self.job, "pr": None}, mock.patch.object(github, "merge_state")),
                ("12-job", mock.patch.object(github, "merge_state"))):
            with patch, self.assertRaises(gate.GateError) as ctx:
                self.run_gate(job, base_ref="atta/2-y")
            self.assertEqual(str(ctx.exception), CONTAINS)

    def test_fast_forward_hand_merge_closes_the_job_like_base_contains_head(self):
        with mock.patch.object(github, "merge_state", return_value=self.pr()), \
                mock.patch.object(flow, "_finish_human_merge", return_value=0) as finish:
            result = self.run_gate(base_ref="HEAD")
        finish.assert_called_once()
        self.assertEqual((result.passed, result.kind), (False, "merged"))
        self.assertIn("El PR #41 ya está fusionado", result.summary)

    def test_same_commit_without_a_merged_pr_keeps_the_error(self):
        message = "base_ref «HEAD» apunta al mismo commit que HEAD: el diff quedaría vacío."
        for job, patch in (
                (self.job, mock.patch.object(github, "merge_state", return_value=self.pr("OPEN"))),
                (self.job, mock.patch.object(github, "merge_state",
                                             side_effect=github.GhError("sin red"))),
                ({**self.job, "pr": None}, mock.patch.object(github, "merge_state")),
                ({**self.job, "stage": "merging"}, mock.patch.object(github, "merge_state")),
                ("12-job", mock.patch.object(github, "merge_state"))):
            with patch, mock.patch.object(flow, "_finish_human_merge") as finish, \
                    self.assertRaises(gate.GateError) as ctx:
                self.run_gate(job, base_ref="HEAD")
            self.assertEqual(str(ctx.exception), message)
            finish.assert_not_called()

    def test_merge_time_gate_does_not_close(self):
        job = {**self.job, "stage": "merging"}
        with mock.patch.object(github, "merge_state") as view, \
                self.assertRaises(gate.GateError):
            self.run_gate(job, base_ref="atta/2-y")
        view.assert_not_called()
