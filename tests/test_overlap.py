"""C3 (S1-S7): atta.spine.overlap, the pure rule behind «espera a #n: comparte <archivo>»."""

import argparse
import contextlib
import io
import json
import unittest

import support  # noqa: F401
from flow_support import FlowBase, git, write

from atta.spine import machine, next as nxt, overlap


def job(issue, stage="build", **fields):
    return {"id": f"{issue}-x", "issue": issue, "stage": stage, "total_rounds": 0, **fields}


def verdict(me, jobs, files):
    return overlap.check(me, [me, *jobs], files)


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
        for started in (job(30, total_rounds=1), job(30, build_claimed_at="2020-01-01T00:00:00Z"),
                        job(30, pending_agent={"stage": "build"})):
            self.assertEqual(verdict(job(20), [started], self.FILES)["blockers"], [30])

    def test_a_worktree_is_not_started(self):  # T4: Atta creates it when spec ends (L10)
        early = job(30, worktree="/w")
        self.assertFalse(overlap.started(early))
        self.assertIsNone(verdict(job(20), [early], self.FILES))  # 30 yields to 20
        held = job(20, worktree="/w")
        self.assertEqual(verdict(held, [job(7, "review")], self.FILES)["blockers"], [7])

    def test_a_started_job_is_never_held(self):  # S2
        for me in (job(20, total_rounds=1), job(20, build_claimed_at="2020-01-01T00:00:00Z"),
                   job(20, pending_agent=[{"stage": "build", "agent": "atta-cortadora"}])):
            self.assertIsNone(verdict(me, [job(7, "review")], self.FILES))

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



HIGH = "13-agregar-es-par"
LOW = "12-agregar-exportacion-a-csv"
FILES = "calc.py, tests/test_calc.py"


class RealFlowTest(FlowBase):
    """T4 (S2, S7), the real flow of L10: Atta creates each worktree when spec ends, so both jobs
    reach build WITH a worktree. The higher issue still waits; the lower launches the Cortadora;
    after the lower merges, the held job's worktree is brought up to origin/develop."""

    def setUp(self):
        super().setUp()
        st = self.state()
        st["issues"]["13"] = {**st["issues"]["12"], "number": 13, "title": "Agregar es_par"}
        self.write_state(st)
        for n, jid in ((12, LOW), (13, HIGH)):
            self.ok("start", str(n))
            self.ok("worktree", jid)  # at spec -> spec-review, as in the sandbox work.log
            for stage in ("spec", "spec-review", "build"):
                machine.advance(self.store, jid, stage)
            write(self.store.job_dir(jid) / "spec.md", f"# Spec\n\nFILES: {FILES}\n")
            self.set_job(jid, intake={"risk": "low", "surfaces": [], "decision": "ACCEPT"},
                         agents={"risk": "low", "surfaces": [], "spec_review": False,
                                 "reviewers": [{"reviewer": "code", "lenses": ["reliability"],
                                                "tier": "T2"}]})

    def next(self, jid):
        parser = argparse.ArgumentParser(prog="atta")
        nxt.register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(["next", jid])
        args.root = self.root
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = args.func(args, self.cfg, self.store)
        return code, json.loads(out.getvalue()), err.getvalue()

    def wt_of(self, jid):
        return self.root / ".worktrees" / jid

    def test_worktrees_exist_yet_the_higher_issue_waits_and_the_lower_builds(self):
        self.assertTrue(self.wt_of(HIGH).is_dir() and self.wt_of(LOW).is_dir())
        code, action, err = self.next(HIGH)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(action, {"action": "wait", "reason":
                                  "espera a #12: comparte calc.py, tests/test_calc.py."})
        self.assertNotIn("build_claimed_at", self.job(HIGH))
        code, action, err = self.next(LOW)
        self.assertEqual((code, err, action["action"], action["agent"]),
                         (0, "", "spawn", "atta-cortadora"))
        self.assertTrue(self.job(LOW)["build_claimed_at"])
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")  # still held on the next pass

    def test_a_started_lower_job_is_never_held_by_the_higher_one(self):  # S2
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")  # asks again: still not held

    def test_release_brings_the_worktree_up_to_the_merged_base_before_the_cortadora(self):
        self.assertEqual(self.next(HIGH)[1]["action"], "wait")
        before = git(self.wt_of(HIGH), "rev-parse", "HEAD")
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")
        self.push_to_develop("calc.py", "def cubo(x):\n    return x ** 3\n", "feat: cubo")
        machine.advance(self.store, LOW, "gate")
        machine.advance(self.store, LOW, "review")
        machine.advance(self.store, LOW, "approve")
        self.set_job(LOW, stage="merged")  # the partner's merge
        code, action, err = self.next(HIGH)
        self.assertEqual((code, err, action["action"], action["agent"]),
                         (0, "", "spawn", "atta-cortadora"))
        head = git(self.wt_of(HIGH), "rev-parse", "HEAD")
        self.assertNotEqual(head, before)
        self.assertEqual(head, self.origin_sha("develop"))
        self.assertIn("cubo", (self.wt_of(HIGH) / "calc.py").read_text(encoding="utf-8"))
        self.assertTrue(self.job(HIGH)["base_synced_at"])
        # its later sync has nothing to merge: it builds on the new base
        write(self.wt_of(HIGH) / "calc.py", "def cubo(x):\n    return x ** 3\n\ndef es_par(n):\n"
                                            "    return n % 2 == 0\n")
        git(self.wt_of(HIGH), "add", "-A")
        git(self.wt_of(HIGH), "commit", "-q", "-m", "feat: es_par")
        self.assertIn("Already up to date",
                      git(self.wt_of(HIGH), "merge", "--no-commit", "--no-ff", "origin/develop"))

    def test_the_base_is_synced_once_and_only_before_the_first_launch(self):
        self.push_to_develop("otro.py", "x = 1\n")
        self.assertEqual(self.next(LOW)[1]["action"], "spawn")
        self.assertEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), self.origin_sha("develop"))
        marker = self.job(LOW)["base_synced_at"]
        self.push_to_develop("mas.py", "y = 2\n")
        self.next(LOW)
        self.assertEqual(self.job(LOW)["base_synced_at"], marker)
        self.assertNotEqual(git(self.wt_of(LOW), "rev-parse", "HEAD"), self.origin_sha("develop"))

    def test_a_branch_that_cannot_fast_forward_goes_to_needs_human_not_to_a_stale_build(self):
        self.commit_in_wt_of(LOW)
        self.push_to_develop("otro.py", "x = 1\n")
        code, action, err = self.next(LOW)
        self.assertEqual(code, 0)
        self.assertEqual(action["argv"][:2], ["atta", "label"])
        self.assertIn(["atta", "advance", LOW, "needs-human"], action["then"])
        self.assertIn("no se pudo poner al día", err)
        self.assertTrue((self.store.job_dir(LOW) / "base-stale.md").is_file())
        self.assertNotIn("base_synced_at", self.job(LOW))
        self.assertNotIn("pending_agent", self.job(LOW))

    def test_a_fetch_that_fails_waits_and_retries(self):
        git(self.root, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        code, action, err = self.next(LOW)
        self.assertEqual((code, err, action["action"]), (0, "", "wait"))
        self.assertIn("no se pudo poner al día el worktree con origin/develop", action["reason"])
        self.assertNotIn("pending_agent", self.job(LOW))
        self.assertNotIn("base_synced_at", self.job(LOW))

    def commit_in_wt_of(self, jid):
        write(self.wt_of(jid) / "src" / "mio.py", "z = 3\n")
        git(self.wt_of(jid), "add", "-A")
        git(self.wt_of(jid), "commit", "-q", "-m", "mio")


if __name__ == "__main__":
    unittest.main()
