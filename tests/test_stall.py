"""A1 (S7): `stall.check` decides «sin avance» from stage_since, pending_agent and stage_timeouts_s."""

import copy
import unittest

import support  # noqa: F401
from support import at

from atta.spine import config, stall
from atta.spine.timeutil import to_iso

CFG = config.with_defaults({})
MESSAGE = ("sin avance hace 1 h 0 min (límite 10 min 0 s): "
           "retómalo con /atta run o atta work")


def job(stage="build", since=0, **extra):
    return {"id": "12-x", "stage": stage, "stage_since": to_iso(at(since)), **extra}


def pending(stage="build", when=0, agent="atta-cortadora"):
    return {"stage": stage, "agent": agent, "model": "sonnet", "at": to_iso(at(when))}


class CheckTests(unittest.TestCase):
    def test_exactly_at_the_limit_is_not_stalled(self):
        self.assertIsNone(stall.check(job("build"), CFG, at(3600)))

    def test_one_second_over_the_limit_is_stalled(self):
        self.assertEqual(stall.check(job("build"), CFG, at(3601)),
                         {"elapsed_s": 3601, "limit_s": 3600})

    def test_uses_the_limit_of_the_stage(self):
        self.assertEqual(stall.check(job("intake"), CFG, at(601)),
                         {"elapsed_s": 601, "limit_s": 600})
        self.assertIsNone(stall.check(job("intake"), CFG, at(600)))

    def test_pending_agent_starts_the_clock_instead_of_stage_since(self):
        j = job("build", pending_agent=pending(when=3000))
        self.assertIsNone(stall.check(j, CFG, at(3000 + 3600)))
        self.assertEqual(stall.check(j, CFG, at(3000 + 3601)),
                         {"elapsed_s": 3601, "limit_s": 3600})

    def test_pending_agent_of_an_earlier_stage_entry_is_ignored(self):
        j = job("build", since=100, pending_agent=pending(when=0))
        self.assertEqual(stall.check(j, CFG, at(100 + 3601))["elapsed_s"], 3601)

    def test_pending_agent_of_another_stage_is_ignored(self):
        j = job("build", pending_agent=pending(stage="spec", when=3000))
        self.assertEqual(stall.check(j, CFG, at(3601))["elapsed_s"], 3601)

    def test_oldest_entry_of_a_group_counts(self):
        j = job("review", pending_agent=[pending("review", 100, "atta-a"),
                                         pending("review", 0, "atta-b")])
        self.assertEqual(stall.check(j, CFG, at(1201))["elapsed_s"], 1201)

    def test_custom_stage_timeouts(self):
        cfg = config.with_defaults({"stage_timeouts_s": {"build": 60}})
        self.assertIsNone(stall.check(job("build"), cfg, at(60)))
        self.assertEqual(stall.check(job("build"), cfg, at(61)),
                         {"elapsed_s": 61, "limit_s": 60})
        self.assertIsNone(stall.check(job("spec"), cfg, at(900)))  # default of another stage

    def test_terminal_and_human_stages_are_never_stalled(self):
        for stage in ("merged", "rejected", "needs-human", "needs-info", "awaiting-merge"):
            self.assertIsNone(stall.check(job(stage), CFG, at(10 ** 7)), stage)

    def test_stages_without_a_limit_are_never_stalled(self):
        for stage in ("gate", "merging"):
            self.assertIsNone(stall.check(job(stage), CFG, at(10 ** 7)), stage)

    def test_bad_data_is_not_stalled(self):
        for bad in ({"stage_since": None}, {"stage_since": "ayer"}, {"stage": None},
                    {"pending_agent": "x"}, {"pending_agent": {"at": 5}}):
            j = {**job("build"), **bad}
            stall.check(j, CFG, at(10 ** 7))  # must not raise

    def test_does_not_modify_the_job(self):
        j = job("build", pending_agent=pending())
        before = copy.deepcopy(j)
        stall.check(j, CFG, at(5000))
        self.assertEqual(j, before)


class MessageTests(unittest.TestCase):
    def test_message_is_exact(self):
        self.assertEqual(stall.message({"elapsed_s": 3600, "limit_s": 600}), MESSAGE)

    def test_duration_format_is_the_one_of_status(self):
        self.assertEqual([stall.format_seconds(s) for s in (0, 45, 60, 185, 3600, 7440)],
                         ["0 s", "45 s", "1 min 0 s", "3 min 5 s", "1 h 0 min", "2 h 4 min"])


if __name__ == "__main__":
    unittest.main()
