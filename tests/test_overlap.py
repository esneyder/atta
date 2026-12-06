"""C3 (S1-S7): atta.spine.overlap, the pure rule behind «espera a #n: comparte <archivo>»."""

import unittest

import support  # noqa: F401

from atta.spine import overlap


def job(issue, stage="build", **fields):
    return {"id": f"{issue}-x", "issue": issue, "stage": stage, "total_rounds": 0, **fields}


def verdict(me, jobs, files, worktrees=frozenset()):
    return overlap.check(me, [me, *jobs], files, worktrees)


class SharedTest(unittest.TestCase):
    def test_equal_paths_in_files_order(self):
        self.assertEqual(overlap.shared(["a.py", "tests/test_a.py", "b.py"],
                                        ["tests/test_a.py", "a.py"]), ["a.py", "tests/test_a.py"])

    def test_globs_and_folders_meet_both_ways(self):
        self.assertEqual(overlap.shared(["src/orders/x.py"], ["src/orders/"]), ["src/orders/x.py"])
        self.assertEqual(overlap.shared(["src/orders/"], ["src/orders/x.py"]), ["src/orders/x.py"])
        self.assertEqual(overlap.shared(["src/*.py"], ["src/a.py"]), ["src/a.py"])
        self.assertEqual(overlap.shared(["a.py"], ["b.py"]), [])

    def test_nothing_shared_is_empty(self):
        self.assertEqual(overlap.shared(None, ["a.py"]), [])


class TextTest(unittest.TestCase):
    def test_reason(self):
        self.assertEqual(overlap.reason([61], ["calc.py"]), "espera a #61: comparte calc.py.")
        self.assertEqual(overlap.reason([60, 61], ["calc.py", "tests/test_calc.py"]),
                         "espera a #60 y #61: comparten calc.py, tests/test_calc.py.")
        self.assertEqual(overlap.reason([1, 2, 3], ["a"]), "espera a #1, #2 y #3: comparten a.")


class CheckTest(unittest.TestCase):
    FILES = {"20-x": ["calc.py"], "7-x": ["calc.py"], "30-x": ["calc.py"], "5-x": ["calc.py"]}

    def test_open_stages_block_and_closed_ones_do_not(self):
        me = job(20)
        for stage in ("build", "gate", "review", "approve", "merging", "awaiting-merge"):
            other = job(7, stage, total_rounds=1)
            self.assertEqual(verdict(me, [other], self.FILES)["blockers"], [7], stage)
        for stage in ("merged", "rejected", "spec", "needs-info"):
            self.assertIsNone(verdict(me, [job(7, stage)], self.FILES), stage)

    def test_needs_human_blocks_when_escalated_from_build_or_later(self):  # S6
        me = job(20)
        for src in ("build", "gate", "review", "approve", "merging", "awaiting-merge"):
            self.assertIsNotNone(verdict(me, [job(7, "needs-human", escalated_from=src)],
                                         self.FILES), src)
        self.assertIsNotNone(verdict(me, [job(7, "needs-human")], self.FILES))  # unknown: build
        self.assertIsNone(verdict(me, [job(7, "needs-human", escalated_from="spec")],
                                  self.FILES))

    def test_tie_break_lower_issue_first(self):  # S2
        self.assertIsNone(verdict(job(20), [job(30)], self.FILES))
        self.assertEqual(verdict(job(20), [job(5)], self.FILES)["blockers"], [5])
        self.assertIsNone(verdict(job(5), [job(20)], self.FILES))

    def test_started_build_partner_blocks_whatever_its_number(self):
        for started in (job(30, total_rounds=1), job(30, worktree="/w"),
                        job(30, pending_agent={"stage": "build"})):
            self.assertEqual(verdict(job(20), [started], self.FILES)["blockers"], [30])
        self.assertEqual(verdict(job(20), [job(30)], self.FILES, worktrees={"30-x"})["blockers"],
                         [30])

    def test_a_started_job_is_never_held(self):  # S2
        for me in (job(20, total_rounds=1), job(20, worktree="/w"),
                   job(20, pending_agent=[{"stage": "build", "agent": "atta-cortadora"}])):
            self.assertIsNone(verdict(me, [job(7, "review")], self.FILES))
        self.assertIsNone(verdict(job(20), [job(7, "review")], self.FILES, worktrees={"20-x"}))

    def test_only_a_job_in_build_is_held(self):
        self.assertIsNone(verdict(job(20, "gate"), [job(7, "review")], self.FILES))

    def test_no_files_no_verdict(self):
        self.assertIsNone(verdict(job(20), [job(7, "gate")], {"7-x": ["a.py"]}))
        self.assertIsNone(verdict(job(20), [job(7, "gate")], {"20-x": ["a.py"]}))

    def test_every_shared_file_counts_even_when_many_jobs_name_it(self):  # S5 (L6)
        files = {"20-x": ["README.md"], "7-x": ["README.md"],
                 **{f"{n}-x": ["README.md"] for n in range(30, 40)}}
        got = verdict(job(20), [job(7, "gate"), *[job(n, "merged") for n in range(30, 40)]], files)
        self.assertEqual(got["files"], ["README.md"])

    def test_union_of_blockers_and_the_verdict_shape(self):
        files = {"20-x": ["a.py", "b.py"], "7-x": ["b.py"], "8-x": ["a.py"]}
        got = verdict(job(20), [job(8, "gate"), job(7, "review")], files)
        self.assertEqual(got, {"action": "wait", "blockers": [7, 8], "files": ["a.py", "b.py"],
                               "reason": "espera a #7 y #8: comparten a.py, b.py."})

    def test_a_claim_counts_as_started(self):  # M1
        files = {"20-x": ["a.py"], "5-x": ["a.py"]}
        self.assertIsNone(verdict(job(20, build_claimed_at="2020-01-01T00:00:00Z"),
                                  [job(5)], files))
        self.assertEqual(verdict(job(5), [job(20, build_claimed_at="t")], files)["blockers"], [20])

    def test_a_lower_partner_that_waits_for_this_job_does_not_hold_it(self):  # m1
        files = {"20-x": ["a.py"], "5-x": ["a.py"], "9-x": ["b.py"]}
        direct = job(5, intake={"blocked_by": [20]})
        self.assertIsNone(verdict(job(20), [direct], files))
        mid = job(9, intake={"blocked_by": [20]})
        chain = job(5, intake={"blocked_by": [9]})  # #5 waits for #9 which waits for #20
        self.assertIsNone(verdict(job(20), [chain, mid], files))
        other = job(5, intake={"blocked_by": [99]})  # waits for somebody else: still a partner
        self.assertEqual(verdict(job(20), [other], files)["blockers"], [5])

    def test_a_started_partner_that_waits_for_this_job_does_not_hold_it(self):  # m1'
        files = {"20-x": ["a.py"], "25-x": ["a.py"]}
        for other in (job(25, "gate", intake={"blocked_by": [20]}),
                      job(25, total_rounds=1, intake={"blocked_by": [20]}),
                      job(25, build_claimed_at="t", intake={"blocked_by": [20]}),
                      job(25, "needs-human", intake={"blocked_by": [20]})):
            self.assertIsNone(verdict(job(20), [other], files), other)

    def test_the_job_never_blocks_itself(self):
        me = job(20)
        self.assertIsNone(overlap.check(me, [me], {"20-x": ["a.py"]}))


class ModeTest(unittest.TestCase):
    def test_mode_defaults_to_wait(self):
        self.assertEqual(overlap.mode_of({}), "wait")
        self.assertEqual(overlap.mode_of({"scope": {}}), "wait")
        self.assertEqual(overlap.mode_of({"scope": {"overlap": "off"}}), "off")


if __name__ == "__main__":
    unittest.main()
