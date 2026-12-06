"""C7 (M2 T4, S7): lock per base branch for merges, rework and the sync; events.jsonl appended
under the job lock; a short git lock for fetch / worktree add|remove on the main checkout.
Lock order: base → job → git."""

import contextlib
import subprocess
import sys
import threading
from pathlib import Path
import unittest
from unittest import mock

import support  # noqa: F401
import test_flow
from test_flow import JID, git, write

from atta.spine import baseline, flow, fresh, lock, machine
from atta.spine.events import read_events


@contextlib.contextmanager
def held_by_other_thread(factory):
    """Hold `factory()` (a lock context manager) in another thread, like a second session."""
    ready, release = threading.Event(), threading.Event()

    def run():
        with factory():
            ready.set()
            release.wait(30)

    t = threading.Thread(target=run)
    t.start()
    assert ready.wait(10)
    try:
        yield
    finally:
        release.set()
        t.join(10)


def is_held_elsewhere(factory) -> bool:
    """True when another thread cannot take `factory()` right now."""
    out = []

    def run():
        try:
            with factory():
                out.append(False)
        except lock.LockTimeout:
            out.append(True)

    t = threading.Thread(target=run)
    t.start()
    t.join(10)
    return out == [True]


class LockPrimitiveTests(support.TempDirMixin, unittest.TestCase):
    def test_base_lock_is_per_branch_and_names_are_distinct(self):
        a = lock.base_lock_path(self.tmp, "develop")
        self.assertEqual(a, self.tmp / ".locks" / "base-develop.lock")
        self.assertNotEqual(lock.base_lock_path(self.tmp, "feat/x"),
                            lock.base_lock_path(self.tmp, "feat_x"))
        self.assertNotIn("/", lock.base_lock_path(self.tmp, "feat/x").name)

    def test_same_base_is_exclusive_other_base_is_not(self):
        with held_by_other_thread(lambda: lock.base_lock(self.tmp, "develop")):
            with self.assertRaises(lock.LockTimeout) as cm:
                with lock.base_lock(self.tmp, "develop", timeout=0.1):
                    pass
            self.assertIn("«develop»", str(cm.exception))
            with lock.base_lock(self.tmp, "release", timeout=0.1):
                pass

    def test_base_and_git_locks_are_reentrant_in_a_thread(self):
        with lock.base_lock(self.tmp, "develop", timeout=0.1):
            with lock.base_lock(self.tmp, "develop", timeout=0.1):
                with lock.git_lock(self.tmp, timeout=0.1):
                    with lock.git_lock(self.tmp, timeout=0.1):
                        pass

    def test_order_base_job_git_is_allowed(self):
        job = self.tmp / "1-a"
        job.mkdir()
        with lock.base_lock(self.tmp, "develop"):
            with lock.job_lock(job):
                with lock.git_lock(self.tmp):
                    pass

    def test_inverted_order_is_a_bug_not_a_deadlock(self):
        job = self.tmp / "1-a"
        job.mkdir()
        with lock.job_lock(job):
            with self.assertRaises(lock.LockOrderError):
                with lock.base_lock(self.tmp, "develop"):
                    pass
        with lock.git_lock(self.tmp):
            with self.assertRaises(lock.LockOrderError):
                with lock.job_lock(job):
                    pass
            with self.assertRaises(lock.LockOrderError):
                with lock.base_lock(self.tmp, "develop"):
                    pass


class LockHardeningTests(support.TempDirMixin, unittest.TestCase):
    def test_busy_is_a_lock_timeout_with_a_stable_exit_code(self):
        self.assertTrue(issubclass(lock.LockBusy, lock.LockTimeout))
        self.assertEqual(lock.BUSY_EXIT, 3)
        with held_by_other_thread(lambda: lock.base_lock(self.tmp, "develop")):
            with self.assertRaises(lock.LockBusy):
                with lock.base_lock(self.tmp, "develop", timeout=0.1):
                    pass
        with held_by_other_thread(lambda: lock.git_lock(self.tmp)):
            with self.assertRaises(lock.LockBusy):
                with lock.git_lock(self.tmp, timeout=0.1):
                    pass

    def test_job_lock_timeout_is_not_busy(self):
        job = self.tmp / "1-a"
        job.mkdir()
        with held_by_other_thread(lambda: lock.job_lock(job)):
            with self.assertRaises(lock.LockTimeout) as cm:
                with lock.job_lock(job, timeout=0.1):
                    pass
        self.assertNotIsInstance(cm.exception, lock.LockBusy)

    def test_long_branch_names_stay_below_filename_limits(self):
        name = "feat/" + "x" * 400
        path = lock.base_lock_path(self.tmp, name)
        self.assertLessEqual(len(path.name), 140)
        self.assertNotEqual(path, lock.base_lock_path(self.tmp, name + "y"))
        self.assertEqual(path, lock.base_lock_path(self.tmp, name))

    def test_unexpected_os_error_is_raised_not_waited_for(self):
        with mock.patch.object(lock.fcntl if hasattr(lock, "fcntl") else lock.msvcrt,
                               "flock" if hasattr(lock, "fcntl") else "locking",
                               side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(OSError) as cm:
                with lock.base_lock(self.tmp, "develop", timeout=30):
                    pass
        self.assertNotIsInstance(cm.exception, lock.LockTimeout)


class C7Base(test_flow.MergeBase):
    def snap(self):
        d = self.store.job_dir(JID)
        return ((d / "job.json").read_bytes(), (d / "events.jsonl").read_bytes())

    def hold_base(self, base="develop"):
        return held_by_other_thread(lambda: lock.base_lock(self.jobs_dir, base))


class BaseLockTests(C7Base):
    def test_merge_refused_while_another_session_holds_the_base(self):
        before = self.snap()
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.2), self.hold_base():
            code, out, err = self.merge()
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn("Otra sesión está mergeando o sincronizando hacia «develop»", err)
        self.assertIn("vuelve a intentarlo cuando termine", err)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.job()["stage"], "approve")
        self.assertEqual(self.gh_by("pr", "merge"), [])

    def test_merge_to_another_base_is_not_blocked(self):
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.2), self.hold_base("release"):
            code, out, err = self.merge()
        self.assertEqual((code, err, self.job()["stage"]), (0, "", "merged"))

    def test_merge_waits_for_the_holder_and_then_runs(self):
        waiting = threading.Event()
        real = lock._try_lock

        def spy(fh):
            ok = real(fh)
            if not ok:
                waiting.set()
            return ok

        result = []
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 20), \
                mock.patch.object(lock, "_try_lock", side_effect=spy):
            with self.hold_base():
                t = threading.Thread(target=lambda: result.append(self.merge()))
                t.start()
                self.assertTrue(waiting.wait(10))
                self.assertEqual(self.job()["stage"], "approve")  # nothing ran yet
            t.join(60)
        self.assertEqual(result[0][0], 0, result)
        self.assertEqual(self.job()["stage"], "merged")

    def test_resume_of_a_merge_in_progress_is_refused_while_held(self):
        machine.advance(self.store, JID, "merging")
        before = self.snap()
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.2), self.hold_base():
            code, out, err = self.merge()
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn("«develop»", err)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.job()["stage"], "merging")
        self.assertEqual(self.gh_by("pr", "merge"), [])
        # once the first session is done, the resume goes on
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.job()["stage"], "merged")

    def test_handoff_syncs_under_the_base_lock(self):
        before = self.snap()
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.2), self.hold_base():
            code, out, err = self.run_cmd("handoff", JID)
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn("«develop»", err)
        self.assertEqual(self.snap(), before)

    def test_base_lock_is_held_during_sync_and_merge_and_released_after(self):
        seen = {}
        real_sync, real_merge_at = flow._sync_gate_push, flow._merge_at

        def sync(*a, **kw):
            seen["sync"] = is_held_elsewhere(
                lambda: lock.base_lock(self.jobs_dir, "develop", timeout=0))
            return real_sync(*a, **kw)

        def merge_at(*a, **kw):
            seen["merge"] = is_held_elsewhere(
                lambda: lock.base_lock(self.jobs_dir, "develop", timeout=0))
            return real_merge_at(*a, **kw)

        with mock.patch.object(flow, "_sync_gate_push", side_effect=sync), \
                mock.patch.object(flow, "_merge_at", side_effect=merge_at):
            self.assertEqual(self.merge()[0], 0)
        self.assertEqual(seen, {"sync": True, "merge": True})
        self.assertFalse(is_held_elsewhere(
            lambda: lock.base_lock(self.jobs_dir, "develop", timeout=0)))

    def test_apply_rework_takes_the_base_lock(self):
        rework = flow._SyncRework("build", {"event": "sync_conflict", "files": [], "via": "x"},
                                  "msg", "fb")
        before = self.snap()
        with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.2), self.hold_base():
            with self.assertRaises(lock.LockTimeout):
                flow._apply_rework(self.store, self.job(), self.cfg, rework)
        self.assertEqual(self.snap(), before)
        self.assertEqual(self.job()["stage"], "approve")


class CrossProcessTests(C7Base):
    def test_lock_held_by_another_process_and_released_on_kill(self):
        code = ("import sys,time; sys.path.insert(0, sys.argv[1]); from atta.spine import lock\n"
                "cm = lock.base_lock(sys.argv[2], 'develop'); cm.__enter__(); "
                "print('held', flush=True); time.sleep(120)")
        p = subprocess.Popen([sys.executable, "-c", code, str(Path(lock.__file__).parents[2]),
                              str(self.jobs_dir)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.assertEqual(p.stdout.readline().strip(), "held")
        before = self.snap()
        try:
            with mock.patch.object(flow, "BASE_LOCK_WAIT_S", 0.3):
                self.assertEqual(self.merge()[0], lock.BUSY_EXIT)
            self.assertEqual(self.snap(), before)
        finally:
            p.kill()
            p.wait()
        self.assertEqual(self.merge()[0], 0)
        self.assertEqual(self.job()["stage"], "merged")


class PostMergeTests(C7Base):
    def test_base_lock_is_released_once_the_job_is_merged(self):
        seen = {}
        real_after, real_harvest = flow._after_merge, flow._harvest

        def probe():
            return is_held_elsewhere(lambda: lock.base_lock(self.jobs_dir, "develop", timeout=0))

        def after(*a, **kw):
            seen["after"] = probe()
            return real_after(*a, **kw)

        def harvest(*a, **kw):
            seen["harvest"] = probe()
            return real_harvest(*a, **kw)

        with mock.patch.object(flow, "_after_merge", side_effect=after), \
                mock.patch.object(flow, "_harvest", side_effect=harvest):
            self.assertEqual(self.merge()[0], 0)
        self.assertEqual(seen, {"after": False, "harvest": False})
        self.assertEqual(self.job()["stage"], "merged")

    def test_resume_of_an_already_merged_pr_also_releases_the_lock(self):
        self.assertEqual(self.merge()[0], 0)  # sanity: nothing else holds it afterwards
        self.assertFalse(is_held_elsewhere(
            lambda: lock.base_lock(self.jobs_dir, "develop", timeout=0)))


class MidMergeBusyTests(C7Base):
    def test_git_lock_busy_mid_merge_is_busy_exit_and_the_retry_merges(self):
        before_job = self.job()
        with mock.patch.object(flow, "GIT_LOCK_WAIT_S", 0.2), \
                held_by_other_thread(lambda: lock.git_lock(self.jobs_dir)):
            code, out, err = self.merge()
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn("checkout principal está ocupado", err)
        self.assertEqual(self.job()["stage"], "merging")   # cut halfway: the retry resumes it
        self.assertEqual(self.gh_by("pr", "merge"), [])
        code, out, err = self.merge()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.job()["stage"], "merged")
        self.assertEqual(self.job()["sync_attempts"], before_job["sync_attempts"] + 1)


class BaselineBusyMessageTests(C7Base):
    MSG = "El checkout principal está ocupado por otra operación de git (lock x)."

    def test_check_base_reports_a_busy_git_lock_as_such(self):
        import io
        args = type("A", (), {"root": self.root})()
        err = io.StringIO()
        with mock.patch.object(flow.baseline, "ensure", side_effect=lock.LockBusy(self.MSG)), \
                contextlib.redirect_stderr(err):
            flow._check_base(args, self.cfg, self.store)
        self.assertIn(self.MSG, err.getvalue())
        self.assertNotIn("otro proceso sigue corriendo el chequeo", err.getvalue())

    def test_baseline_refresh_reports_a_busy_git_lock_as_such(self):
        import io
        cfg = flow.config.with_defaults({"gate": {"baseline": "warn"}})
        args = type("A", (), {"root": self.root, "refresh": True, "clear": False})()
        err = io.StringIO()
        with mock.patch.object(baseline, "check", side_effect=lock.LockBusy(self.MSG)), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = baseline.cmd_baseline(args, cfg, self.store)
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn(self.MSG, err.getvalue())
        self.assertNotIn("ya está corriendo", err.getvalue())


class JobLockEventTests(C7Base):
    def test_apply_rework_appends_the_event_under_the_job_lock(self):
        held = []
        real = flow.append_event
        job_dir = self.store.job_dir(JID)

        def spy(d, event):
            held.append(is_held_elsewhere(lambda: lock.job_lock(job_dir, timeout=0)))
            return real(d, event)

        rework = flow._SyncRework("build", {"event": "sync_conflict", "files": ["a"], "via": "m"},
                                  "msg", "fb")
        with mock.patch.object(flow, "append_event", side_effect=spy):
            self.assertEqual(flow._apply_rework(self.store, self.job(), self.cfg, rework), 0)
        self.assertEqual(held, [True])
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual([e["event"] for e in read_events(job_dir) if "event" in e],
                         ["sync_conflict"])


class GitLockTests(C7Base):
    def spy_main_git(self, held):
        real = flow.git
        root = str(self.root)

        def spy(cwd, *args, **kw):
            if str(cwd) == root and args and args[0] in ("fetch", "worktree", "branch"):
                held.append((args[0], is_held_elsewhere(
                    lambda: lock.git_lock(self.jobs_dir, timeout=0))))
            return real(cwd, *args, **kw)

        return mock.patch.object(flow, "git", side_effect=spy)

    def test_worktree_fetch_and_add_take_the_git_lock(self):
        held = []
        # a fresh job without worktree
        self.set_job(worktree=None)
        git(self.root, "worktree", "remove", "--force", str(self.wt()))
        git(self.root, "branch", "-D", flow.branches.work_branch(JID, self.cfg))
        with self.spy_main_git(held):
            self.ok("worktree", JID)
        self.assertEqual([h for h in held if h[0] in ("fetch", "worktree")],
                         [("fetch", True), ("worktree", True)])

    def test_worktree_remove_after_merge_takes_the_git_lock(self):
        held = []
        with self.spy_main_git(held):
            self.assertEqual(self.merge()[0], 0)
        kinds = [k for k, h in held]
        self.assertIn("worktree", kinds)
        self.assertIn("branch", kinds)
        self.assertTrue(all(h for k, h in held), held)

    def test_sync_and_push_fetches_take_the_git_lock(self):
        held, real = [], flow.git

        def spy(cwd, *args, **kw):
            if args and args[0] == "fetch":
                held.append(is_held_elsewhere(lambda: lock.git_lock(self.jobs_dir, timeout=0)))
            return real(cwd, *args, **kw)

        with mock.patch.object(flow, "git", side_effect=spy):
            self.assertEqual(self.merge()[0], 0)
        self.assertGreaterEqual(len(held), 1)
        self.assertTrue(all(held), held)

    def test_baseline_fetch_origin_takes_the_git_lock(self):
        held, real = [], subprocess.run

        def spy(cmd, *a, **kw):
            if "fetch" in cmd:
                held.append(is_held_elsewhere(lambda: lock.git_lock(self.jobs_dir, timeout=0)))
            return real(cmd, *a, **kw)

        with mock.patch.object(baseline.subprocess, "run", side_effect=spy):
            self.assertIsNone(baseline.fetch_origin(self.root, jobs_dir=self.jobs_dir))
        self.assertEqual(held, [True])

    def test_baseline_fetch_origin_reports_a_busy_git_lock(self):
        with mock.patch.object(baseline, "GIT_LOCK_WAIT_S", 0.2), \
                held_by_other_thread(lambda: lock.git_lock(self.jobs_dir)):
            why = baseline.fetch_origin(self.root, jobs_dir=self.jobs_dir)
        self.assertIn("git", why)

    def test_baseline_worktree_add_and_remove_take_the_git_lock(self):
        held, real = [], baseline.gate._git_run
        sha = git(self.root, "rev-parse", "HEAD")

        def spy(root, *args, **kw):
            if args and args[0] == "worktree":
                held.append((args[1], is_held_elsewhere(
                    lambda: lock.git_lock(self.jobs_dir, timeout=0))))
            return real(root, *args, **kw)

        with mock.patch.object(baseline.gate, "_git_run", side_effect=spy):
            with baseline._clean_worktree(self.root, self.jobs_dir / ".baseline", sha,
                                          self.jobs_dir):
                pass
        kinds = [k for k, _ in held]
        self.assertTrue({"prune", "add", "remove"} <= set(kinds), kinds)
        self.assertTrue(all(h for _, h in held), held)

    def test_fresh_refresh_main_takes_the_git_lock_for_fetch_and_ff_merge(self):
        self.push_to_develop("src/otro.py", "y = 2\n")
        held, real = [], fresh._git

        def spy(root, *args, **kw):
            if args and args[0] == "merge":
                held.append(is_held_elsewhere(lambda: lock.git_lock(self.jobs_dir, timeout=0)))
            return real(root, *args, **kw)

        fetches, real_fetch = [], baseline.fetch_origin

        def fetch(root, jobs_dir=None):
            fetches.append(is_held_elsewhere(lambda: lock.git_lock(self.jobs_dir, timeout=0)))
            return real_fetch(root, jobs_dir=jobs_dir)

        with mock.patch.object(fresh, "_git", side_effect=spy), \
                mock.patch.object(baseline, "fetch_origin", side_effect=fetch):
            result = fresh.refresh_main(self.root, self.cfg, jobs_dir=self.jobs_dir)
        self.assertEqual((result["ok"], result["kind"]), (True, "updated"), result)
        self.assertEqual(held, [True])
        self.assertEqual(fetches, [False])  # fetch_origin itself takes the lock inside

    def test_fresh_refresh_main_busy_git_lock_is_a_failed_result(self):
        self.push_to_develop("src/otro.py", "y = 2\n")
        with mock.patch.object(baseline, "GIT_LOCK_WAIT_S", 0.2), \
                mock.patch.object(fresh, "GIT_LOCK_WAIT_S", 0.2), \
                held_by_other_thread(lambda: lock.git_lock(self.jobs_dir)):
            result = fresh.refresh_main(self.root, self.cfg, jobs_dir=self.jobs_dir)
        self.assertFalse(result["ok"], result)

    def test_worktree_with_a_busy_git_lock_is_busy_exit_and_changes_nothing(self):
        self.set_job(worktree=None)
        git(self.root, "worktree", "remove", "--force", str(self.wt()))
        git(self.root, "branch", "-D", flow.branches.work_branch(JID, self.cfg))
        before = self.snap()
        with mock.patch.object(flow, "GIT_LOCK_WAIT_S", 0.2), \
                held_by_other_thread(lambda: lock.git_lock(self.jobs_dir)):
            code, out, err = self.run_cmd("worktree", JID)
        self.assertEqual(code, lock.BUSY_EXIT)
        self.assertIn("checkout principal está ocupado", err)
        self.assertEqual(self.snap(), before)
        self.assertIsNone(self.job()["worktree"])

    def test_git_lock_is_released_after_the_command(self):
        self.merge()
        self.assertFalse(is_held_elsewhere(lambda: lock.git_lock(self.jobs_dir, timeout=0)))

    def test_full_merge_uses_the_documented_order(self):
        ranks = []
        real = lock._locked

        @contextlib.contextmanager
        def spy(path, rank, *a, **kw):
            ranks.append(rank)
            with real(path, rank, *a, **kw):
                yield

        with mock.patch.object(lock, "_locked", side_effect=spy):
            self.assertEqual(self.merge()[0], 0)
        self.assertEqual({lock.RANK_BASE, lock.RANK_JOB, lock.RANK_GIT}, set(ranks))
        self.assertEqual(ranks[0], lock.RANK_BASE)

    def test_git_lock_timeout_after_merge_is_a_warning_not_a_failure(self):
        real_after = flow._after_merge

        def after(*a, **kw):  # another session holds the git lock during the cleanup only
            with held_by_other_thread(lambda: lock.git_lock(self.jobs_dir)):
                return real_after(*a, **kw)

        with mock.patch.object(flow, "GIT_LOCK_WAIT_S", 0.2), \
                mock.patch.object(flow, "_after_merge", side_effect=after):
            code, out, err = self.merge()
        # the PR is already merged on GitHub: the lock only turns the cleanup into a warning
        self.assertEqual(code, 0)
        self.assertIn("checkout principal está ocupado", self.merge_md())
        self.assertEqual(self.job()["stage"], "merged")


if __name__ == "__main__":
    unittest.main()
