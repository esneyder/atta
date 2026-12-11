"""S2: a check that fails in the job gate is rerun once before it is classified. Pass on the rerun
is a pass with a `flaky` note and event; a timeout or exit 127 that survives the rerun is the new
kind `env`, which a person looks at and never spends a round."""

import json
import unittest

import support  # noqa: F401
from test_gate import GateFixture, PY, SHELL, FAIL, OK, check, py, write

from atta.spine import baseline, gate, machine, store
from atta.spine.events import read_events


class RerunBase(GateFixture):
    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        self.counter = self.tmp / "count.txt"
        self.plan = self.tmp / "plan.txt"
        self.script = self.tmp / "planned.py"
        # exit codes come from a plan file (one per run); an empty plan means 0
        write(self.script, (
            "import os, sys\n"
            f"counter, plan = {str(self.counter)!r}, {str(self.plan)!r}\n"
            "open(counter, 'a').write('x')\n"
            "codes = open(plan).read().split() if os.path.exists(plan) else []\n"
            "code = int(codes.pop(0)) if codes else 0\n"
            "open(plan, 'w').write(' '.join(codes))\n"
            "print('salida', code)\n"
            "sys.exit(code)\n"))

    def planned(self, *codes, name="tests", **extra):
        self.plan.write_text(" ".join(map(str, codes)), encoding="utf-8")
        self.set_checks([{**check(name, f'{PY} "{self.script}"'), **extra}])

    def runs(self):
        return len(self.counter.read_text()) if self.counter.exists() else 0

    def gate_job(self, **kw):
        return gate.run_gate(self.main, self.wt, {"id": "12-job", "base_sha": self.base},
                             self.round, base_ref=self.base, config=self.cfg, **kw)


class RerunTests(RerunBase, unittest.TestCase):
    def test_a_failure_that_passes_on_the_rerun_is_a_pass_with_a_flaky_note(self):
        self.planned(1, 0)
        result = self.gate_job()
        self.assertTrue(result.passed)
        self.assertEqual(self.runs(), 2)
        self.assertEqual(result.flaky, ["tests"])
        self.assertEqual(self.report().splitlines()[0], "GATE: PASS")
        self.assertIn("flaky", self.report())
        self.assertIn("`tests`", self.section("Flaky"))
        self.assertIn("flaky", result.summary)
        events = [e for e in read_events(self.round.parent) if e["event"] == "flaky"]
        self.assertEqual([(e["check"], e["round"], e["job"]) for e in events],
                         [("tests", "round-1", "12-job")])
        self.assertTrue((self.round / "checks.log").read_text().count("salida") >= 2)

    def test_a_check_that_passes_the_first_time_is_not_rerun_and_has_no_flaky_note(self):
        self.planned()
        result = self.gate_job()
        self.assertEqual((result.passed, self.runs(), result.flaky), (True, 1, []))
        self.assertNotIn("Flaky", self.report())
        self.assertEqual([e for e in read_events(self.round.parent) if e["event"] == "flaky"], [])

    def test_a_code_failure_is_rerun_once_and_stays_code(self):
        self.planned(1, 1, 0)
        result = self.gate_job()
        self.assertEqual((result.passed, result.kind, result.failed_check), (False, "code", "tests"))
        self.assertEqual(self.runs(), 2)
        self.assertEqual(result.flaky, [])
        self.assertEqual(self.report().splitlines()[2], "KIND: code")
        self.assertIn("(exit 1)", result.summary)

    def test_a_timeout_that_passes_on_the_rerun_is_flaky(self):
        slow = self.tmp / "slow.py"
        write(slow, ("import os, sys, time\n"
                     f"c = {str(self.counter)!r}\n"
                     "first = not os.path.exists(c)\n"
                     "open(c, 'a').write('x')\n"
                     "time.sleep(30) if first else sys.exit(0)\n"))
        self.set_checks([{**check("tests", f'{PY} "{slow}"'), "timeout_s": 1}])
        result = self.gate_job()
        self.assertEqual((result.passed, result.flaky, self.runs()), (True, ["tests"], 2))

    def test_a_failure_the_base_already_has_is_not_rerun(self):
        self.planned(1, 0)
        data = {"sha": self.base, "result": "fail", "failed_check": "tests", "exit_code": 1,
                "timed_out": False, "tail": "", "duration_s": 1, "attempts": 1,
                "ts": "2026-01-01T00:00:00Z", "checks": {"tests": "fail"}}
        baseline._write_cache(baseline.base_dir(self.main, self.jobs_dir), self.base, data)
        result = self.gate_job()
        self.assertEqual((result.kind, self.runs()), ("base", 1))

    def test_each_failing_check_is_rerun_separately_and_fail_fast_still_applies(self):
        self.set_checks([check("a", FAIL), check("b", OK)])
        result = self.gate_job()
        self.assertEqual((result.kind, result.failed_check), ("code", "a"))
        self.assertIn("- `b`: no se corrió (fail-fast).", self.section("Checks"))


class EnvKindTests(RerunBase, unittest.TestCase):
    def test_env_is_a_failure_kind(self):
        self.assertEqual(gate.KIND_ENV, "env")
        self.assertIn("env", gate.FAILURE_KINDS)

    def test_exit_127_after_the_rerun_is_env(self):
        self.planned(127, 127)
        result = self.gate_job()
        self.assertEqual((result.passed, result.kind, result.failed_check), (False, "env", "tests"))
        self.assertEqual(self.runs(), 2)
        lines = self.report().splitlines()
        self.assertEqual((lines[0], lines[2]), ("GATE: FAIL", "KIND: env"))
        self.assertIn("exit 127", self.section("Entorno"))
        self.assertEqual(gate.report_kind(self.round / "checks.md"), "env")

    def test_a_timeout_after_the_rerun_is_env(self):
        self.set_checks([{**check("lento", py("import time; time.sleep(30)")), "timeout_s": 1}])
        result = self.gate_job()
        self.assertEqual((result.kind, result.failed_check), ("env", "lento"))
        self.assertIn("superó el tiempo límite", result.summary)
        self.assertIn("lento", self.section("Entorno"))

    def test_127_then_a_pass_is_flaky_not_env(self):
        self.planned(127, 0)
        result = self.gate_job()
        self.assertEqual((result.passed, result.flaky), (True, ["tests"]))

    def test_127_then_a_code_failure_is_code(self):
        self.planned(127, 1)
        self.assertEqual(self.gate_job().kind, "code")

    def test_the_stop_is_recorded_in_job_json_like_config_and_base(self):
        job_dir = self.round.parent
        jobs = store.JobStore(self.jobs_dir)
        job = store.new_job(12, "Job", None, self.cfg, support.T0)
        job["id"], job["base_sha"] = "12-job", self.base
        job_dir.mkdir(parents=True, exist_ok=True)
        jobs.save(job)
        self.planned(127, 127)
        self.gate_job()
        failure = jobs.load("12-job")["gate_failure"]
        self.assertEqual(failure["kind"], "env")
        self.assertIn("tests", failure["reason"])
        self.planned()
        self.gate_job()
        self.assertNotIn("gate_failure", jobs.load("12-job"))


class RepeatedEnvTests(RerunBase, unittest.TestCase):
    """A3: an env stop that a person retried and that repeats on the same check and commit is the
    job's own hang or missing command: `code`, a round, feedback for the Cortadora."""

    def setUp(self):
        super().setUp()
        self.store = store.JobStore(self.jobs_dir)
        job = store.new_job(12, "Job", None, self.cfg, support.T0)
        job["id"], job["base_sha"] = "12-job", self.base
        self.round.parent.mkdir(parents=True, exist_ok=True)
        self.store.save(job)

    def failure(self):
        return self.store.load("12-job").get("gate_failure")

    def test_first_time_env_is_still_env_and_records_check_and_commit(self):
        self.planned(127, 127)
        result = self.gate_job()
        self.assertEqual((result.kind, self.runs()), ("env", 2))
        failure = self.failure()
        self.assertEqual((failure["kind"], failure["check"], failure["commit"]),
                         ("env", "tests", result.commit))

    def test_second_env_on_the_same_check_and_commit_is_code(self):
        self.planned(127, 127, 127, 127)
        self.assertEqual(self.gate_job().kind, "env")
        result = self.gate_job()  # the person retried: `atta advance gate` + `atta gate`
        self.assertEqual((result.passed, result.kind, result.failed_check), (False, "code", "tests"))
        self.assertEqual(self.report().splitlines()[2], "KIND: code")
        self.assertIn("`tests`", result.summary)
        self.assertIn("reintent", result.summary)
        self.assertIsNone(self.failure())  # a code failure leaves no env stop behind

    def test_the_same_check_on_a_new_commit_is_env_again(self):
        self.planned(127, 127, 127, 127)
        self.assertEqual(self.gate_job().kind, "env")
        write(self.wt / "src" / "otro.py", "y = 1\n")
        self.commit_wt("otro")
        self.assertEqual(self.gate_job().kind, "env")

    def test_another_check_on_the_same_commit_is_env(self):
        self.planned(127, 127, name="uno")
        self.assertEqual(self.gate_job().kind, "env")
        self.planned(127, 127, name="dos")
        self.assertEqual(self.gate_job().kind, "env")


class EnvMachineTests(unittest.TestCase):
    def test_a_person_may_retry_the_gate_after_an_env_stop_but_next_does_not(self):
        job = {"gate_failure": {"kind": "env", "reason": "x"}}
        self.assertTrue(machine.gate_retryable(job))
        self.assertFalse(machine.gate_config_stop(job))
        self.assertFalse(machine.gate_retryable({"gate_failure": {"kind": "code"}}))


if __name__ == "__main__":
    unittest.main()
