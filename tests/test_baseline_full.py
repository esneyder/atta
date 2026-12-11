"""S1: the baseline runs every check (no fail-fast), records flaky attempts and, for checks with
`junit`, the failing test ids, which the gate uses to tell base failures from new ones."""

import json
import unittest

import support  # noqa: F401
from test_baseline import BaselineBase, MARK, SHELL, PY, cfg_with
from test_flow import write

from atta.spine import baseline, gate
from atta.spine.events import read_events

JUNIT_SCRIPT = (
    "import sys\n"
    "out, failing = sys.argv[1], sys.argv[2:]\n"
    "cases = ''.join(f'<testcase classname=\"{t.rsplit(\".\", 1)[0]}\" name=\"{t.rsplit(\".\", 1)[1]}\">"
    "<failure message=\"x\"/></testcase>' for t in failing)\n"
    "open(out, 'w').write('<testsuite><testcase classname=\"s.T\" name=\"ok\"/>' + cases + "
    "'</testsuite>')\n"
    "sys.exit(1 if failing else 0)\n")


class FullRunTests(BaselineBase):
    def two_checks(self, first_code):
        self.set_checks([
            {"name": "lint", "run": f'{PY} -c "import sys; sys.exit({first_code})"',
             "shell": SHELL},
            {"name": "tests", "run": f'{PY} "{self.script}"', "shell": SHELL}])

    def test_a_red_check_does_not_hide_the_checks_after_it(self):
        self.two_checks(1)
        result = self.check()
        self.assertEqual((result["result"], result["failed_check"]), ("fail", "lint"))
        self.assertEqual(result["checks"], {"lint": "fail", "tests": "pass"})
        self.assertEqual(len(self.runs()), 2)  # `tests` ran once per attempt
        self.assertEqual(baseline.failing_checks(self.root, self.cfg, self.sha,
                                                 jobs_dir=self.jobs_dir), ["lint"])

    def test_two_red_checks_are_both_known(self):
        self.set_checks([
            {"name": "a", "run": f'{PY} -c "import sys; sys.exit(1)"', "shell": SHELL},
            {"name": "b", "run": f'{PY} -c "import sys; sys.exit(2)"', "shell": SHELL}])
        result = self.check()
        self.assertEqual(result["checks"], {"a": "fail", "b": "fail"})
        self.assertEqual(result["failed_check"], "a")  # the first one, as before

    def test_a_flaky_base_is_recorded_not_silently_green(self):
        self.set_plan(1, 0)
        result = self.check()
        self.assertEqual((result["result"], result["attempts"]), ("pass", 2))
        self.assertEqual(result["flaky"], ["tests"])
        cached = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertEqual(cached["flaky"], ["tests"])
        event = [e for e in read_events(self.jobs_dir / ".baseline") if e["event"] == "baseline"][-1]
        self.assertEqual((event["result"], event["attempts"], event["flaky"]),
                         ("pass", 2, ["tests"]))

    def test_a_stable_green_base_has_no_flaky_checks(self):
        result = self.check()
        self.assertEqual(result["flaky"], [])


class JunitTests(BaselineBase):
    def setUp(self):
        super().setUp()
        self.junit = self.tmp / "junit_check.py"
        write(self.junit, JUNIT_SCRIPT)

    def junit_check(self, *failing, name="tests", junit=True):
        cmd = f'{PY} "{self.junit}" report.xml {" ".join(failing)}'
        entry = {"name": name, "run": cmd, "shell": SHELL}
        if junit:
            entry["junit"] = "report.xml"
        self.set_checks([entry])

    def failing_tests(self):
        return baseline.failing_tests(self.root, self.cfg, self.sha, jobs_dir=self.jobs_dir)

    def test_the_failing_test_ids_are_recorded_per_check(self):
        self.junit_check("a.T.one", "b.T.two")
        result = self.check()
        self.assertEqual(result["result"], "fail")
        self.assertEqual(result["tests"], {"tests": ["a.T.one", "b.T.two"]})
        self.assertEqual(self.failing_tests(), {"tests": ["a.T.one", "b.T.two"]})
        self.assertEqual(result["checks"], {"tests": "fail"})

    def test_without_junit_nothing_is_recorded_and_failing_tests_is_empty(self):
        self.junit_check("a.T.one", junit=None)
        result = self.check()
        self.assertEqual(result["result"], "fail")
        self.assertEqual(result.get("tests", {}), {})
        self.assertEqual(self.failing_tests(), {})

    def test_a_check_that_wrote_no_junit_has_unknown_tests(self):
        self.set_checks([{"name": "tests", "junit": "nada.xml", "shell": SHELL,
                          "run": f'{PY} -c "import sys; sys.exit(1)"'}])
        self.check()
        self.assertEqual(self.failing_tests(), {})

    def test_unknown_without_a_cache_or_with_the_mode_off_or_an_old_cache(self):
        self.assertIsNone(self.failing_tests())
        self.junit_check("a.T.one")
        self.check()
        self.assertIsNone(baseline.failing_tests(self.root, cfg_with("off"), self.sha,
                                                 jobs_dir=self.jobs_dir))
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        del data["tests"]
        self.cache_file().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.failing_tests(), {})

    def test_a_test_failing_only_on_the_first_attempt_is_still_known_as_flaky_on_the_base(self):
        # attempt 1 fails a.T.one, attempt 2 passes: the check is green but the id is recorded
        counter = self.tmp / "n.txt"
        flip = self.tmp / "flip.py"
        write(flip, (f"import os, subprocess, sys\nn = {str(counter)!r}\n"
                     "k = int(open(n).read()) if os.path.exists(n) else 0\n"
                     "open(n, 'w').write(str(k + 1))\n"
                     f"sys.exit(subprocess.call([sys.executable, {str(self.junit)!r}, "
                     "'report.xml'] + (['a.T.one'] if k == 0 else [])))\n"))
        self.set_checks([{"name": "tests", "run": f'{PY} "{flip}"', "shell": SHELL,
                          "junit": "report.xml"}])
        result = self.check()
        self.assertEqual((result["result"], result["attempts"], result["flaky"]),
                         ("pass", 2, ["tests"]))
        self.assertEqual(self.failing_tests(), {"tests": ["a.T.one"]})


if __name__ == "__main__":
    unittest.main()
