"""S2: `→ merged` from an active stage is legal only for the hand-merge close path (by_hand=True,
never reachable from `atta advance`) and only when the job has a PR."""

import unittest

import support  # noqa: F401

from atta.spine import config, machine, store

STAGES = ("spec", "spec-review", "build", "gate", "review", "approve")


class MergedFromActiveStagesTest(unittest.TestCase):
    def job(self, stage, pr=41):
        cfg = config.with_defaults({})
        job = store.new_job(12, "Agregar exportación a CSV", None, cfg, support.T0)
        return {**job, "stage": stage, "pr": pr}

    def test_merged_by_hand_is_legal_from_every_active_stage_with_a_pr(self):
        for stage in STAGES + ("merging", "awaiting-merge", "needs-human"):
            machine.check(self.job(stage), "merged", by_hand=True)

    def test_a_plain_advance_never_closes_an_active_job_as_merged(self):
        for stage in STAGES:
            with self.assertRaises(machine.Refused, msg=stage) as ctx:
                machine.check(self.job(stage), "merged")
            self.assertTrue(str(ctx.exception).startswith(
                f"Transición ilegal en {self.job(stage)['id']}: {stage} → merged."), stage)

    def test_merged_by_hand_needs_a_pr(self):
        for stage in STAGES:
            with self.assertRaises(machine.Refused, msg=stage):
                machine.check(self.job(stage, pr=None), "merged", by_hand=True)

    def test_by_hand_opens_no_other_edge(self):
        with self.assertRaises(machine.Refused):
            machine.check(self.job("build"), "review", by_hand=True)

    def test_stages_without_a_pr_cannot_merge(self):
        for stage in ("intake", "needs-info"):
            with self.assertRaises(machine.Refused):
                machine.check(self.job(stage), "merged", by_hand=True)

    def test_the_listed_exits_of_the_stages_do_not_change(self):
        with self.assertRaises(machine.Refused) as ctx:
            machine.check(self.job("build"), "spec")
        self.assertIn("Desde build solo se puede ir a: gate, needs-human.", str(ctx.exception))

    def test_terminal_stages_stay_terminal(self):
        self.assertEqual(machine.TERMINAL, frozenset({"merged", "rejected"}))
