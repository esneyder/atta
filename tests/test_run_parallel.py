"""Parallel runner (`python -m tests.run_parallel`): same tests as discover, exit codes, tracebacks, -j."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401
from support import REPO_ROOT

PASSING_A = """import unittest

class A(unittest.TestCase):
    def test_one(self):
        pass

    def test_two(self):
        pass

    @unittest.skip("nope")
    def test_skipped(self):
        pass
"""
PASSING_B = """import unittest

class B(unittest.TestCase):
    def test_three(self):
        pass
"""
FAILING = """import unittest

class F(unittest.TestCase):
    def test_boom(self):
        self.assertEqual(1, 2, "marker-assertion")
"""
BROKEN_IMPORT = "import module_that_does_not_exist_xyz\n"
CRASHER = """import os
import unittest

class C(unittest.TestCase):
    def test_crash(self):
        os._exit(3)
"""
HELPER_IMPORT = """import unittest
import helper_mod

class H(unittest.TestCase):
    def test_helper(self):
        self.assertEqual(helper_mod.VALUE, 7)
"""


def run_runner(start_dir, *args):
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, "-m", "tests.run_parallel", "--start-dir", str(start_dir), *args],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


def run_discover(start_dir):
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(start_dir)],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


def ran(output):
    found = re.findall(r"^Ran (\d+) tests?", output, re.M)  # the last one is the total
    return int(found[-1]) if found else None


class RunParallelTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="atta-par-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def put(self, name, body):
        (self.dir / name).write_text(body, encoding="utf-8")

    def test_runs_same_tests_as_discover(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_b.py", PASSING_B)
        self.put("helper_mod.py", "VALUE = 7\n")
        self.put("test_h.py", HELPER_IMPORT)
        self.put("notatest.py", FAILING)  # not matched by test*.py
        expected = run_discover(self.dir)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        self.assertEqual(ran(expected.stderr), 5)
        for jobs in ("1", "3"):
            with self.subTest(jobs=jobs):
                res = run_runner(self.dir, "-j", jobs)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                self.assertEqual(ran(res.stdout), 5, res.stdout)
                self.assertIn("OK", res.stdout)
                self.assertIn("skipped=1", res.stdout)

    def test_list_matches_discover_ids(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_b.py", PASSING_B)
        res = run_runner(self.dir, "--list")
        self.assertEqual(res.returncode, 0, res.stderr)
        listed = sorted(res.stdout.split())
        self.assertEqual(listed, sorted([
            "test_a.A.test_one", "test_a.A.test_two", "test_a.A.test_skipped", "test_b.B.test_three",
        ]))

    def test_failure_exits_nonzero_and_shows_name_and_traceback(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_f.py", FAILING)
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                res = run_runner(self.dir, "-j", jobs)
                out = res.stdout + res.stderr
                self.assertNotEqual(res.returncode, 0, out)
                self.assertIn("FAIL: test_boom (test_f.F", out)
                self.assertIn("Traceback (most recent call last)", out)
                self.assertIn("marker-assertion", out)
                self.assertIn("FAILED", out)
                self.assertEqual(ran(res.stdout), 4, out)

    def test_import_error_is_a_failure_with_traceback(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_bad.py", BROKEN_IMPORT)
        res = run_runner(self.dir, "-j", "2")
        out = res.stdout + res.stderr
        self.assertNotEqual(res.returncode, 0, out)
        self.assertIn("test_bad", out)
        self.assertIn("module_that_does_not_exist_xyz", out)
        self.assertIn("Traceback (most recent call last)", out)

    def test_crashing_module_is_reported_and_fails(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_crash.py", CRASHER)
        res = run_runner(self.dir, "-j", "2")
        out = res.stdout + res.stderr
        self.assertNotEqual(res.returncode, 0, out)
        self.assertIn("test_crash", out)
        self.assertIn("exit code 3", out)

    def test_zero_tests_exits_nonzero_like_discover(self):
        self.put("helper_mod.py", "VALUE = 7\n")
        expected = run_discover(self.dir)
        res = run_runner(self.dir, "-j", "2")
        self.assertEqual(res.returncode, expected.returncode, res.stdout + res.stderr)
        if sys.version_info >= (3, 12):  # before 3.12 unittest exits 0 when no tests ran
            self.assertNotEqual(res.returncode, 0)
        self.assertIn("NO TESTS RAN", res.stdout + res.stderr)

    def test_jobs_must_be_positive(self):
        self.put("test_a.py", PASSING_A)
        res = run_runner(self.dir, "-j", "0")
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("-j", res.stderr)

    def test_default_jobs_is_cpu_count(self):
        self.put("test_a.py", PASSING_A)
        res = run_runner(self.dir)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn(f"{os.cpu_count() or 1} process", res.stdout)

    def test_one_process_runs_a_single_subprocess(self):
        self.put("test_a.py", PASSING_A)
        self.put("test_b.py", PASSING_B)
        res = run_runner(self.dir, "-j", "1")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("1 process", res.stdout)


if __name__ == "__main__":
    unittest.main()
