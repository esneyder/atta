"""S2: `atta next` closes a job whose PR a person already merged, from any active stage."""

from unittest import mock

import support  # noqa: F401
from test_next import JID, NextBase

from atta.spine import github
from atta.spine import next as nxt

ACTIVE = ("spec", "spec-review", "build", "gate", "review", "approve")


class MergedInAnyStageTest(NextBase):
    def state(self, state="MERGED", **fields):
        return {"state": state, "baseRefName": "develop", "headRefName": self.job["branch"],
                "headRefOid": "a" * 40, **fields}

    def test_merged_pr_runs_merge_from_every_active_stage_without_agents(self):
        for stage in ACTIVE:
            self.set(stage=stage, pr=41)
            with mock.patch.object(github, "merge_state", return_value=self.state()) as view:
                self.assertEqual(self.decide(), self.run_action("merge", JID), stage)
            view.assert_called_once_with(41)

    def test_open_pr_leaves_the_stage_action_alone(self):
        for stage in ACTIVE:
            self.set(stage=stage, pr=None)
            expected = self.decide()
            self.set(stage=stage, pr=41)
            with mock.patch.object(github, "merge_state", return_value=self.state("OPEN")):
                self.assertEqual(self.decide(), expected, stage)

    def test_without_a_pr_github_is_not_asked(self):
        for stage in ACTIVE:
            self.set(stage=stage, pr=None)
            with mock.patch.object(github, "merge_state") as view:
                self.decide()
            view.assert_not_called()

    def test_unreadable_or_foreign_pr_does_not_close(self):
        self.set(stage="gate", pr=41)
        expected = self.decide()
        with mock.patch.object(github, "merge_state", side_effect=github.GhError("sin red")):
            self.assertEqual(self.decide(), expected)
        for fields in ({"headRefName": "otra"}, {"baseRefName": "main"},
                       {"isCrossRepository": True}, {"headRefOid": "nope"}):
            with mock.patch.object(github, "merge_state", return_value=self.state(**fields)):
                self.assertEqual(self.decide(), expected, fields)

    def test_early_stages_without_pr_and_terminal_stages_are_untouched(self):
        for stage in ("intake", "needs-info"):
            self.set(stage=stage, pr=41)
            with mock.patch.object(github, "merge_state") as view:
                self.decide()
            view.assert_not_called()
        self.set(stage="merged", pr=41)
        with mock.patch.object(github, "merge_state") as view:
            self.assertEqual(self.decide(), {"action": "done", "stage": "merged"})
        view.assert_not_called()
