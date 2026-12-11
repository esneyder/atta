"""S1: with `junit` in a check, a failing check whose failing tests all also fail on the base is
the base's (kind base); any new failing test is code. Without `junit` the comparison stays per
check. Also the validation of the field in load_checks."""

import json
import unittest

import support  # noqa: F401
from test_baseline_full import JUNIT_SCRIPT
from test_gate import GateFixture, PY, SHELL, FAIL, OK, check, write

from atta.spine import baseline, gate


class JunitFieldTests(GateFixture, unittest.TestCase):
    def load(self, **extra):
        self.set_checks([{**check("t", OK), **extra}])
        return gate.load_checks(self.main)["checks"][0]

    def test_junit_is_optional_and_kept_when_valid(self):
        self.assertNotIn("junit", self.load())
        self.assertEqual(self.load(junit="out/r.xml")["junit"], "out/r.xml")

    def test_junit_must_be_a_relative_path_inside_the_worktree(self):
        for bad in ("", "   ", 3, ["a"], "/abs/r.xml", "../r.xml", "a/../../r.xml", "C:\\r.xml"):
            with self.subTest(bad=bad):
                with self.assertRaises(gate.GateError) as ctx:
                    self.load(junit=bad)
                self.assertIn("checks[0].junit", str(ctx.exception))


class JunitGateTests(GateFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        self.script = self.tmp / "junit_check.py"
        write(self.script, JUNIT_SCRIPT)

    def junit_check(self, *failing, junit=True, name="tests"):
        entry = {"name": name, "shell": SHELL,
                 "run": f'{PY} "{self.script}" report.xml {" ".join(failing)}'}
        if junit:
            entry["junit"] = "report.xml"
        return entry

    def cache(self, outcome, tests=None):
        data = {"sha": self.base, "result": "fail", "failed_check": None, "exit_code": 1,
                "timed_out": False, "tail": "", "duration_s": 1, "attempts": 1,
                "ts": "2026-01-01T00:00:00Z", "checks": outcome}
        if tests is not None:
            data["tests"] = tests
        baseline._write_cache(baseline.base_dir(self.main, self.jobs_dir), self.base, data)

    def gate_job(self):
        return gate.run_gate(self.main, self.wt, {"id": "12-job", "base_sha": self.base},
                             self.round, base_ref=self.base, config=self.cfg)

    def test_all_failing_tests_already_red_on_the_base_is_kind_base(self):
        self.set_checks([self.junit_check("a.T.one", "b.T.two"), check("lint", OK)])
        self.cache({"tests": "fail", "lint": "pass"}, {"tests": ["a.T.one", "b.T.two", "c.T.x"]})
        result = self.gate_job()
        self.assertEqual((result.passed, result.kind, result.failed_check), (False, "base", "tests"))
        self.assertEqual(self.report().splitlines()[2], "KIND: base")
        self.assertIn("- `lint`: exit 0", self.section("Checks"))
        self.assertEqual(gate.report_base_failing(self.round / "checks.md"), ["tests"])

    def test_a_new_failing_test_next_to_base_ones_is_code_and_lists_the_base_check(self):
        self.set_checks([self.junit_check("a.T.one", "n.T.new")])
        self.cache({"tests": "fail"}, {"tests": ["a.T.one"]})
        result = self.gate_job()
        self.assertEqual((result.kind, result.failed_check), ("code", "tests"))
        self.assertEqual(self.report().splitlines()[2], "KIND: code")
        self.assertIn("n.T.new", self.report())
        self.assertNotIn("Ya fallaban en la base", self.report())

    def test_a_test_failing_now_that_passed_on_a_red_check_of_the_base_is_code(self):
        # the check was red on the base but with other tests: per-check would say «base»
        self.set_checks([self.junit_check("n.T.new")])
        self.cache({"tests": "fail"}, {"tests": ["a.T.one"]})
        self.assertEqual(self.gate_job().kind, "code")

    def test_a_base_test_that_was_only_flaky_there_gets_the_rerun_before_base(self):
        """A1: the base's final outcome for the check was pass (its failing test is only a flaky
        one of an earlier attempt): the job's failure is rerun once; pass → flaky, not base."""
        counter, plan = self.tmp / "count.txt", self.tmp / "plan.txt"
        plan.write_text("1 0")
        wrapper = self.tmp / "wrap.py"
        write(wrapper, (
            "import os, subprocess, sys\n"
            f"open({str(counter)!r}, 'a').write('x')\n"
            f"codes = open({str(plan)!r}).read().split()\n"
            f"open({str(plan)!r}, 'w').write(' '.join(codes[1:]))\n"
            f"sys.exit(0 if codes[0] == '0' else subprocess.call([sys.executable, "
            f"{str(self.script)!r}, 'report.xml', 'a.T.one']))\n"))
        self.set_checks([{"name": "tests", "shell": SHELL, "junit": "report.xml",
                          "run": f'{PY} "{wrapper}"'}])
        self.cache({"tests": "pass"}, {"tests": ["a.T.one"]})
        result = self.gate_job()
        self.assertEqual(len(counter.read_text()), 2)
        self.assertEqual((result.passed, result.flaky), (True, ["tests"]))

    def test_a_base_test_flaky_there_that_fails_again_is_still_base_after_the_rerun(self):
        counter = self.tmp / "count.txt"
        wrapper = self.tmp / "wrap.py"
        write(wrapper, (
            "import subprocess, sys\n"
            f"open({str(counter)!r}, 'a').write('x')\n"
            f"sys.exit(subprocess.call([sys.executable, {str(self.script)!r}, 'report.xml', "
            "'a.T.one']))\n"))
        self.set_checks([{"name": "tests", "shell": SHELL, "junit": "report.xml",
                          "run": f'{PY} "{wrapper}"'}])
        self.cache({"tests": "pass"}, {"tests": ["a.T.one"]})
        result = self.gate_job()
        self.assertEqual((result.kind, len(counter.read_text())), ("base", 2))

    def test_without_junit_the_comparison_stays_per_check(self):
        self.set_checks([self.junit_check("a.T.one", junit=False)])
        self.cache({"tests": "fail"}, {"tests": ["zzz"]})
        self.assertEqual(self.gate_job().kind, "base")

    def test_a_job_run_that_wrote_no_junit_falls_back_to_the_check_name(self):
        self.set_checks([{"name": "tests", "run": FAIL, "shell": SHELL, "junit": "report.xml"}])
        self.cache({"tests": "fail"}, {"tests": ["a.T.one"]})
        self.assertEqual(self.gate_job().kind, "base")

    def test_a_base_cache_without_test_ids_for_the_check_falls_back_to_the_check_name(self):
        self.set_checks([self.junit_check("a.T.one")])
        self.cache({"tests": "fail"}, {})
        self.assertEqual(self.gate_job().kind, "base")

    def test_junit_failures_and_errors_count_and_skipped_do_not(self):
        xml = ('<testsuites><testsuite><testcase classname="a.T" name="f"><failure/></testcase>'
               '<testcase classname="a.T" name="e"><error/></testcase>'
               '<testcase classname="a.T" name="s"><skipped/></testcase>'
               '<testcase name="bare"><failure/></testcase></testsuite></testsuites>')
        path = self.tmp / "r.xml"
        write(path, xml)
        self.assertEqual(gate.junit_failures(path), ["a.T.e", "a.T.f", "bare"])
        write(path, "<not xml")
        self.assertIsNone(gate.junit_failures(path))
        self.assertIsNone(gate.junit_failures(self.tmp / "missing.xml"))


if __name__ == "__main__":
    unittest.main()
