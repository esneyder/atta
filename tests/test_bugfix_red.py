"""S4: «un bugfix empieza en rojo»: con gate.bugfix_red en enforce y un issue con la label de
labels.bug, el Filtro exige tests que fallen en la base. Git es real (GateFixture)."""

import os
import unittest

import support  # noqa: F401
from test_gate import GateFixture, check, git, py, write

from atta.spine import baseline, config, gate, store

MSG_GREEN = ("El test nuevo pasa también en la base ({sha7}): no reproduce el bug. Un bugfix "
             "empieza con un test que falla sin el arreglo.")
MSG_NONE = ("El issue es un bug y el job no agrega ni cambia tests: un bugfix empieza con un "
            "test que falla sin el arreglo.")
# passes when src/fix.py exists, like a test that needs the fix
NEEDS_FIX = py("import os, sys; sys.exit(0 if os.path.exists('src/fix.py') else 1)")


class BugfixRedBase(GateFixture):
    def setUp(self):
        super().setUp()
        self.cfg = config.with_defaults({"gate": {"bugfix_red": "enforce"}})
        self.job = {"id": "12-job", "labels": ["atta", "bug"]}

    def run_gate(self, job="12-job", **kw):
        kw.setdefault("base_ref", self.base)
        kw.setdefault("config", self.cfg)
        return gate.run_gate(self.main, self.wt, job, self.round, **kw)

    def gate(self, job=None, cfg=None):
        return self.run_gate(job=job or self.job, config=cfg or self.cfg)

    def worktrees(self):
        return git(self.main, "worktree", "list", "--porcelain").count("worktree ")


class BugfixRedLockTests(BugfixRedBase, unittest.TestCase):
    """C7: the temporary base worktree takes the git lock of the job's own jobs dir."""

    def _commit_a_test(self):
        write(self.wt / "tests" / "test_bug.py", "def test_x(): pass\n")
        self.commit_wt("test")

    def test_git_lock_lives_in_the_jobs_dir_of_the_job(self):
        self._commit_a_test()
        self.gate()
        jobs_dir = self.round.parent.parent
        self.assertTrue((jobs_dir / ".locks" / "git.lock").exists())
        self.assertFalse((self.main / "atta" / "jobs" / ".locks").exists())

    def test_busy_git_lock_raises_busy_and_writes_no_report_and_leaves_no_files(self):
        import threading
        from unittest import mock
        from atta.spine import lock
        self._commit_a_test()
        jobs_dir = self.round.parent.parent
        before = self.worktrees()
        ready, release = threading.Event(), threading.Event()

        def hold():
            with lock.git_lock(jobs_dir):
                ready.set()
                release.wait(30)

        t = threading.Thread(target=hold)
        t.start()
        self.assertTrue(ready.wait(10))
        try:
            with mock.patch.object(baseline, "GIT_LOCK_WAIT_S", 0.2):
                with self.assertRaises(lock.LockBusy):
                    self.gate()
        finally:
            release.set()
            t.join(10)
        self.assertFalse((self.round / "checks.md").exists())
        self.assertEqual(self.worktrees(), before)
        self.assertEqual(git(self.wt, "status", "--porcelain"), "")
        self.assertTrue(self.gate().passed is False)  # the retry runs the rule normally


class BugfixRedTests(BugfixRedBase, unittest.TestCase):
    def test_test_passing_on_the_base_fails_with_the_message_and_kind_code(self):
        write(self.wt / "tests" / "test_bug.py", "def test_x(): pass\n")
        self.commit_wt("test")
        before = self.worktrees()
        res = self.gate()
        self.assertEqual((res.passed, res.kind), (False, "code"))
        lines = self.report().splitlines()
        self.assertEqual((lines[0], lines[2]), ("GATE: FAIL", "KIND: code"))
        msg = MSG_GREEN.format(sha7=self.base[:7])
        self.assertEqual(self.section("Bugfix en rojo").strip().splitlines()[-1], msg)
        self.assertIn("no reproduce el bug", res.summary)
        self.assertEqual(gate.report_kind(self.round / "checks.md"), "code")
        self.assertEqual(self.worktrees(), before)  # the temporary base worktree is gone

    def test_uses_the_job_base_sha_when_the_job_has_one(self):
        write(self.wt / "tests" / "test_bug.py", "x\n")
        self.commit_wt("test")
        res = self.gate(job={**self.job, "base_sha": self.base})
        self.assertIn(self.base[:7], res.summary)

    def test_test_failing_on_the_base_and_passing_on_the_job_passes(self):
        self.set_checks([check("tests", NEEDS_FIX)])
        write(self.wt / "src" / "fix.py", "y = 1\n")
        write(self.wt / "tests" / "test_bug.py", "x\n")
        self.commit_wt("fix")
        res = self.gate()
        self.assertEqual((res.passed, res.kind), (True, None))
        self.assertNotIn("Bugfix en rojo", self.report())
        self.assertEqual(self.report().splitlines()[0], "GATE: PASS")

    def test_the_overlay_runs_the_job_test_files_on_the_base(self):
        # the check only fails on the base when the overlaid test file is there with its content
        run = py("import sys; sys.exit(0 if open('tests/test_bug.py').read() == 'ok' else 1)")
        self.set_checks([check("tests", run)])
        write(self.wt / "tests" / "test_bug.py", "ok")
        self.commit_wt("test")
        self.assertEqual(self.gate().kind, "code")  # passes on the base: overlay was applied

    def test_no_test_files_fails_with_the_second_message(self):
        before = self.worktrees()
        res = self.gate()
        self.assertEqual((res.passed, res.kind), (False, "code"))
        self.assertEqual(self.section("Bugfix en rojo").strip().splitlines()[-1], MSG_NONE)
        self.assertEqual(self.worktrees(), before)

    def test_a_deleted_test_is_not_a_new_test(self):
        write(self.main / "tests" / "test_old.py", "x\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "old test")
        git(self.wt, "merge", "-q", "--no-edit", "develop")
        git(self.wt, "rm", "-q", "tests/test_old.py")
        self.commit_wt("borra")
        self.assertEqual(self.run_gate(job=self.job, config=self.cfg,
                                       base_ref=git(self.main, "rev-parse", "HEAD")).kind, "code")

    def test_a_job_without_the_label_is_unchanged_and_makes_no_worktree(self):
        for job in ({"id": "12-job"}, {"id": "12-job", "labels": ["atta"]}):
            with self.subTest(job=job):
                calls = []
                real = baseline.passes_on_base
                baseline.passes_on_base = lambda *a, **k: calls.append(a)
                try:
                    res = self.gate(job=job)
                finally:
                    baseline.passes_on_base = real
                self.assertEqual((res.passed, calls), (True, []))
                self.assertNotIn("Bugfix en rojo", self.report())

    def test_rule_off_is_unchanged(self):
        for cfg in (config.with_defaults({}),
                    config.with_defaults({"gate": {"bugfix_red": "off"}})):
            res = self.gate(cfg=cfg)
            self.assertEqual(res.passed, True)

    def test_a_custom_bug_label_is_used(self):
        cfg = config.with_defaults({"gate": {"bugfix_red": "enforce"}, "labels": {"bug": "defecto"}})
        self.assertTrue(self.gate(cfg=cfg).passed)  # «bug» is no longer the bug label
        job = {"id": "12-job", "labels": ["defecto"]}
        self.assertFalse(self.gate(job=job, cfg=cfg).passed)

    def test_labels_are_read_from_job_json(self):
        jobs = store.JobStore(self.tmp / "jobs")
        job = store.new_job(12, "Job", None, self.cfg, support.T0)
        job["id"], job["labels"] = "12-job", ["bug"]
        (self.tmp / "jobs" / "12-job").mkdir(parents=True)
        jobs.save(job)
        self.assertFalse(self.run_gate(job="12-job", config=self.cfg).passed)

    def test_failing_regular_checks_stay_as_today_without_base_run(self):
        self.set_checks([check("tests", py("import sys; sys.exit(1)"))])
        res = self.gate()
        self.assertEqual((res.passed, res.kind, res.failed_check), (False, "code", "tests"))
        self.assertNotIn("Bugfix en rojo", self.report())


    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_a_symlinked_directory_under_tests_does_not_crash_the_gate(self):
        write(self.wt / "fixtures" / "a.txt", "a\n")
        (self.wt / "tests").mkdir(exist_ok=True)
        os.symlink("../fixtures", self.wt / "tests" / "data")
        write(self.wt / "tests" / "test_bug.py", "x\n")
        self.commit_wt("test")
        before = self.worktrees()
        res = self.gate()  # no traceback: the symlink is not laid over the base
        self.assertEqual((res.passed, res.kind), (False, "code"))
        self.assertEqual(self.worktrees(), before)

    @unittest.skipIf(os.name == "nt", "exec bit")
    def test_the_overlay_keeps_the_exec_bit_of_a_test_script(self):
        run = py("import os, sys; sys.exit(0 if os.access('tests/run.sh', os.X_OK) else 1)")
        self.set_checks([check("tests", run)])
        write(self.wt / "tests" / "run.sh", "#!/bin/sh\n")
        os.chmod(self.wt / "tests" / "run.sh", 0o755)
        self.commit_wt("test")
        self.assertEqual(self.gate().kind, "code")  # executable on the base too: check passes


class TestFileDetectionTests(unittest.TestCase):
    def test_generic_test_file_patterns(self):
        for path in ("test_a.py", "pkg/a_test.py", "x/a_test.go", "web/a.test.ts", "a.spec.js",
                     "tests/helper.txt", "src/__tests__/a.js", "src/FooTest.java",
                     "spec/a_spec.rb"):
            self.assertTrue(baseline.is_test_file(path), path)
        for path in ("src/app.py", "latest.py", "docs/testing.md", "src/contest/a.py"):
            self.assertFalse(baseline.is_test_file(path), path)

    def test_job_test_files_skips_deletions_and_old_rename_paths(self):
        entries = [("A", ("tests/a.py",)), ("D", ("tests/b.py",)), ("M", ("src/x.py",)),
                   ("R100", ("old_test.py", "new_test.py"))]
        self.assertEqual(baseline.job_test_files(entries), ["new_test.py", "tests/a.py"])


if __name__ == "__main__":
    unittest.main()
