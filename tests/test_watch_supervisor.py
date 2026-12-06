"""U1 S5-S6: the machine supervisor (`atta watch run`), its heartbeat and `atta watch status`."""

import contextlib
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from support import TempDirMixin

from atta.spine import cli, registry, supervisor


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FakeChild:
    _next_pid = 1000

    def __init__(self, argv, cwd):
        FakeChild._next_pid += 1
        self.pid, self.argv, self.cwd, self.code = FakeChild._next_pid, argv, cwd, None

    def poll(self):
        return self.code


class Base(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = 1_000_000.0
        self.spawned, self.stopped, self.stop_dirs = [], [], []
        self.notified = []  # U11: never send a real notice from a supervisor test
        self.locked, self.paused = set(), set()
        self.sup = supervisor.Supervisor(
            spawner=self.spawn, stopper=self.stop, clock=lambda: self.now,
            sleep=self.sleep, lock_held=lambda p: str(p) in self.locked,
            paused=lambda p: str(p) in self.paused, notifier=self.notify)

    def notify(self, jobs_dir, name, **kw):
        self.notified.append((Path(jobs_dir), name, kw))

    def spawn(self, argv, cwd, log_path, env=None):
        child = FakeChild(argv, cwd)
        child.log_path, child.env = log_path, env
        self.spawned.append(child)
        return child

    def stop(self, child, work_dir=None):
        self.stopped.append(child)
        self.stop_dirs.append(work_dir)

    def sleep(self, seconds):
        self.now += seconds

    def project(self, name, atta=True):
        p = (self.tmp / "repos" / name)
        (p / "atta" if atta else p).mkdir(parents=True, exist_ok=True)
        return p.resolve()

    def register(self, *paths, **extra):
        self.home.mkdir(parents=True, exist_ok=True)
        data = {"projects": [{"path": str(p)} for p in paths], **extra}
        (self.home / "watch.json").write_text(json.dumps(data), encoding="utf-8")

    def conductors(self):
        return [c for c in self.spawned if c.argv[2] == "atta.spine.cli"]

    def boards(self):
        return [c for c in self.spawned if c.argv[2] == "atta.spine.board"]

    def heartbeat(self):
        return json.loads((self.home / "watch-status.json").read_text(encoding="utf-8"))


class SingleInstance(Base):
    def test_second_supervisor_is_refused_without_touching_the_heartbeat(self):
        self.home.mkdir(parents=True)
        held = supervisor.acquire(self.home)
        try:
            code, out, err = run_cli("watch", "run", "--once")
        finally:
            held.__exit__(None, None, None)
        self.assertEqual(code, 2)
        self.assertIn("Ya hay un supervisor corriendo en esta máquina", err)
        self.assertIn("— Atta", err)
        self.assertEqual(out, "")
        self.assertFalse((self.home / "watch-status.json").exists())

    def test_run_once_with_fakes_writes_heartbeat_and_exits_zero(self):
        p = self.project("a")
        self.register(p)
        self.assertEqual(supervisor.run(once=True, supervisor=self.sup), 0)
        self.assertEqual(self.heartbeat()["passes"], 1)
        self.assertEqual(len(self.conductors()), 1)
        # the lock is released afterwards: another supervisor can start
        supervisor.acquire(self.home).__exit__(None, None, None)


class Passes(Base):
    def test_spawns_a_conductor_when_none_holds_the_lock(self):
        p = self.project("a")
        self.register(p)
        report = self.sup.run_pass()
        c = self.conductors()
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0].argv, [sys.executable, "-m", "atta.spine.cli", "--project", str(p), "work"])
        self.assertEqual(str(c[0].cwd), str(p))
        self.assertEqual(report["projects"]["a"]["state"], "arrancado")
        self.assertEqual(report["projects"]["a"]["pid"], c[0].pid)
        self.sup.run_pass()
        self.assertEqual(len(self.conductors()), 1, "no second spawn while ours lives")
        self.assertEqual(self.sup.report["projects"]["a"]["state"], "corriendo")

    def test_conductor_of_someone_else_is_respected(self):
        p = self.project("a")
        self.register(p)
        self.locked.add(str(p))
        report = self.sup.run_pass()
        self.assertEqual(self.conductors(), [])
        self.assertEqual(report["projects"]["a"]["state"], "corriendo")
        self.assertIn("otra persona", report["projects"]["a"]["detail"])

    def test_paused_conductor_is_reported_as_paused(self):
        p = self.project("a")
        self.register(p)
        self.locked.add(str(p))
        self.paused.add(str(p))
        self.assertEqual(self.sup.run_pass()["projects"]["a"]["state"], "pausado")

    def test_missing_and_non_atta_projects_are_skipped_and_others_continue(self):
        good = self.project("good")
        plain = self.project("plain", atta=False)
        gone = self.tmp / "repos" / "gone"
        self.register(gone, plain, good)
        report = self.sup.run_pass()["projects"]
        self.assertEqual(report["gone"]["state"], "falta")
        self.assertEqual(report["plain"]["state"], "falta")
        self.assertIn("falta atta/", report["plain"]["detail"])
        self.assertEqual(report["good"]["state"], "arrancado")
        self.assertEqual(len(self.conductors()), 1)
        log = (self.home / "watch.log").read_text(encoding="utf-8")
        self.assertIn("aviso: gone: la carpeta no existe", log)

    def test_three_fast_failures_mark_falla_and_back_off(self):
        p = self.project("a")
        self.register(p)
        for _ in range(3):
            self.sup.run_pass()
            self.conductors()[-1].code = 1
        report = self.sup.run_pass()["projects"]["a"]
        self.assertEqual(len(self.conductors()), 3)
        self.assertEqual(report["state"], "falla")
        for _ in range(8):  # passes 5..12 -> no retry before pass 4 + 10
            self.sup.run_pass()
        self.assertEqual(len(self.conductors()), 3)
        for _ in range(2):
            report = self.sup.run_pass()["projects"]["a"]
        self.assertEqual(len(self.conductors()), 4, "one retry after the back-off")
        self.conductors()[-1].code = 1
        self.assertEqual(self.sup.run_pass()["projects"]["a"]["state"], "falla")
        self.assertEqual(len(self.conductors()), 4)

    def test_a_slow_exit_is_not_a_failure(self):
        p = self.project("a")
        self.register(p)
        for _ in range(5):
            self.sup.run_pass()
            self.now += 600
            self.conductors()[-1].code = 1
        self.assertEqual(len(self.conductors()), 5)
        self.assertNotEqual(self.sup.report["projects"]["a"]["state"], "falla")

    def test_removed_project_gets_a_graceful_stop_request_and_is_not_respawned(self):
        a, b = self.project("a"), self.project("b")
        self.register(a, b)
        self.sup.run_pass()
        child_a = next(c for c in self.conductors() if c.cwd == a)
        self.register(b)
        report = self.sup.run_pass()
        self.assertEqual(self.stopped, [child_a])
        self.assertNotIn("a", report["projects"])
        self.assertEqual(len(self.conductors()), 2)
        self.sup.run_pass()
        self.assertEqual(self.stopped, [child_a], "asked once")
        child_a.code = 0
        self.sup.run_pass()
        self.assertEqual(self.sup.retiring, [])

    def test_board_is_started_and_restarted_when_it_exits(self):
        self.register(board_port=9123)
        report = self.sup.run_pass()
        self.assertEqual(self.boards()[0].argv[2:],
                         ["atta.spine.board", "--machine", "--port", "9123", "--quiet"])
        self.assertEqual(report["board"]["url"], "http://127.0.0.1:9123/")
        self.assertEqual(report["board"]["state"], "arrancado")
        self.boards()[0].code = 0
        report = self.sup.run_pass()
        self.assertEqual(len(self.boards()), 2)
        self.assertEqual(report["board"]["pid"], self.boards()[1].pid)

    def test_board_backs_off_after_three_fast_failures(self):
        self.register()
        for _ in range(3):
            self.sup.run_pass()
            self.boards()[-1].code = 1
        self.assertEqual(self.sup.run_pass()["board"]["state"], "falla")
        self.assertEqual(len(self.boards()), 3)

    def test_invalid_watch_json_keeps_the_last_good_configuration(self):
        p = self.project("a")
        self.register(p)
        self.sup.run_pass()
        (self.home / "watch.json").write_text("{nope", encoding="utf-8")
        report = self.sup.run_pass()
        self.assertEqual(report["projects"]["a"]["state"], "corriendo")
        self.assertEqual(self.stopped, [])
        self.assertIn("watch.json inválido", (self.home / "watch.log").read_text(encoding="utf-8"))

    def test_utf16_watch_json_keeps_the_last_good_configuration(self):  # B2
        p = self.project("a")
        self.register(p)
        self.sup.run_pass()
        (self.home / "watch.json").write_bytes('{"projects": []}'.encode("utf-16"))
        report = self.sup.run_pass()
        self.assertEqual(report["projects"]["a"]["state"], "corriendo")
        self.assertIn("UTF-8", (self.home / "watch.log").read_text(encoding="utf-8"))

    def test_heartbeat_content(self):
        p = self.project("a")
        self.register(p, interval_s=30, board_port=9000)
        self.sup.run_pass()
        hb = self.heartbeat()
        self.assertEqual(hb["pid"], os.getpid())
        self.assertEqual((hb["passes"], hb["interval_s"], hb["stopped"]), (1, 30, False))
        self.assertEqual(hb["last_pass_ts"], self.now)
        self.assertTrue(hb["last_pass_at"].endswith("Z"))
        self.assertEqual(hb["projects"]["a"]["path"], str(p))
        self.assertEqual(hb["projects"]["a"]["state"], "arrancado")
        self.assertEqual(hb["board"]["port"], 9000)
        self.assertEqual(hb["board"]["url"], "http://127.0.0.1:9000/")
        self.assertEqual([f.name for f in self.home.iterdir() if f.name.endswith(".tmp")], [])

    def test_stop_file_ends_the_loop_and_stops_children_gracefully(self):
        p = self.project("a")
        self.register(p, interval_s=10)
        real_sleep = self.sleep

        def sleep(seconds):
            real_sleep(seconds)
            if self.sup.passes == 1:
                (self.home / "watch.stop").write_text("", encoding="utf-8")
        def stop(child, work_dir=None):  # the children obey the stop request
            self.stopped.append(child)
            self.stop_dirs.append(work_dir)
            child.code = 0
        self.sup.sleep = sleep
        self.sup.stop_child = stop
        self.sup.serve()
        self.assertEqual(self.sup.passes, 1)
        self.assertEqual(len(self.stopped), 2)  # conductor and board
        self.assertTrue(self.heartbeat()["stopped"])

    def test_stale_stop_file_is_ignored_at_start(self):
        self.home.mkdir(parents=True)
        (self.home / "watch.stop").write_text("", encoding="utf-8")
        supervisor.run(once=True, supervisor=self.sup)
        self.assertEqual(self.sup.passes, 1)


class Hardening(Base):
    def test_children_get_the_package_parent_first_on_pythonpath(self):  # B1
        p = self.project("a")
        self.register(p)
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/other"}):
            self.sup.run_pass()
        parent = str(Path(supervisor.__file__).resolve().parents[2])
        for child in self.spawned:
            self.assertEqual(child.env["PYTHONPATH"].split(os.pathsep), [parent, "/other"])

    def test_child_that_dies_at_startup_is_not_reported_as_started(self):  # B1
        p = self.project("a")
        self.register(p)

        def spawn(argv, cwd, log_path, env=None):
            child = FakeChild(argv, cwd)
            if argv[2] == "atta.spine.cli":
                child.code = 1
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_path.write_text("linea\nModuleNotFoundError: No module named 'atta.spine'\n",
                                    encoding="utf-8")
            self.spawned.append(child)
            return child
        self.sup.spawn = spawn
        report = self.sup.run_pass()
        info = report["projects"]["a"]
        self.assertEqual(info["state"], "falla")
        self.assertIn("código 1", info["detail"])
        self.assertEqual(report["board"]["state"], "arrancado")
        log = (self.home / "watch.log").read_text(encoding="utf-8")
        self.assertIn("No module named 'atta.spine'", log)
        self.assertEqual(self.heartbeat()["projects"]["a"]["state"], "falla")

    def test_startup_failures_count_toward_back_off(self):  # B1
        p = self.project("a")
        self.register(p)
        spawned = []

        def spawn(argv, cwd, log_path, env=None):
            child = FakeChild(argv, cwd)
            if argv[2] == "atta.spine.cli":
                child.code = 1
                spawned.append(child)
            return child
        self.sup.spawn = spawn
        for _ in range(6):
            self.sup.run_pass()
        self.assertEqual(len(spawned), 3)
        self.assertEqual(self.sup.report["projects"]["a"]["state"], "falla")

    def test_removed_project_stop_goes_to_its_work_dir_and_log_uses_the_name(self):  # B4
        a, b = self.project("alfa"), self.project("beta")
        self.register(a, b)
        self.sup.run_pass()
        self.register(b)
        self.sup.run_pass()
        self.assertEqual(self.stop_dirs, [a / "atta" / "jobs" / ".work"])
        log = (self.home / "watch.log").read_text(encoding="utf-8")
        self.assertIn("proyecto alfa: quitado de watch.json", log)

    def test_board_is_stopped_without_a_work_dir(self):  # B4: no agents there
        self.register()
        self.sup.run_pass()
        self.sup.shutdown()
        self.assertEqual(self.stop_dirs, [None])

    def test_default_stop_writes_the_stop_file_for_a_conductor(self):  # B4
        work_dir = self.tmp / "w" / ".work"
        work_dir.mkdir(parents=True)
        supervisor.default_stop(FakeChild(["x"], None), work_dir)
        self.assertTrue((work_dir / "stop").exists())

    def test_default_stop_never_creates_folders(self):  # re-verify B1
        work_dir = self.tmp / "gone" / "atta" / "jobs" / ".work"
        supervisor.default_stop(FakeChild(["x"], None), work_dir)
        self.assertFalse((self.tmp / "gone").exists())

    def test_moved_project_is_not_recreated_nor_restarted(self):  # re-verify B1
        a = self.project("a")
        (a / "atta" / "jobs" / ".work").mkdir(parents=True)
        self.register(a)
        self.sup.stop_child = supervisor.default_stop
        self.sup.run_pass()
        self.assertEqual(len(self.conductors()), 1)
        a.rename(a.with_name("a.moved"))
        for _ in range(3):
            report = self.sup.run_pass()
            self.assertEqual(report["projects"]["a"]["state"], "falta")
        self.assertFalse(a.exists())
        self.assertEqual(len(self.conductors()), 1)

    def test_shutdown_asks_again_while_a_conductor_is_still_starting(self):  # re-verify N1
        a = self.project("a")
        work = a / "atta" / "jobs" / ".work"
        work.mkdir(parents=True)
        self.register(a)
        self.sup.stop_child = supervisor.default_stop
        self.sup.run_pass()
        conductor = self.conductors()[0]
        board = self.boards()[0]
        board.terminate = lambda: setattr(board, "code", 0)
        ticks = []

        def sleep(seconds):
            self.now += seconds
            ticks.append(1)
            if len(ticks) == 1:
                (work / "stop").unlink()  # the starting conductor clears a stale request
            elif (work / "stop").exists():
                conductor.code = 0
        self.sup.sleep = sleep
        self.sup.shutdown()
        self.assertEqual(conductor.code, 0)
        self.assertEqual(len(ticks), 2)

    def test_shutdown_writes_stop_files_for_conductors(self):  # B4
        a = self.project("a")
        self.register(a)
        self.sup.stop_child = supervisor.default_stop
        self.sup.run_pass()
        conductor = self.conductors()[0]
        board = self.boards()[0]
        board.terminate = lambda: setattr(board, "code", 0)
        stop = a / "atta" / "jobs" / ".work" / "stop"
        stop.parent.mkdir(parents=True)

        def sleep(seconds):
            self.now += seconds
            if stop.exists():  # the conductor obeys its stop file
                conductor.code = 0
        self.sup.sleep = sleep
        self.sup.shutdown()
        self.assertTrue(stop.exists())
        self.assertEqual(conductor.code, 0)
        self.assertEqual(board.code, 0)

    def test_shutdown_keeps_refreshing_the_heartbeat_as_stopping(self):  # non-blocking
        a = self.project("a")
        self.register(a)
        self.sup.run_pass()
        beats = []
        child = self.conductors()[0]

        def sleep(seconds):
            self.now += seconds
            beats.append(self.heartbeat())
            if len(beats) == 3:
                child.code = 0
        self.sup.sleep = sleep
        self.sup.shutdown()
        self.assertGreaterEqual(len(beats), 3)
        self.assertTrue(all(b["stopping"] and not b["stopped"] for b in beats))
        self.assertTrue(self.heartbeat()["stopped"])


class Status(Base):
    def beat(self, **kw):
        data = {"pid": os.getpid(), "started": "x", "last_pass_at": "2025-01-01T00:00:00Z",
                "last_pass_ts": time.time(), "passes": 4, "interval_s": 60, "stopped": False,
                "projects": {"alfa": {"path": "/x/alfa", "state": "corriendo", "detail": "", "pid": 1},
                             "beta": {"path": "/x/beta", "state": "falta", "detail": "la carpeta no existe",
                                      "pid": None}},
                "board": {"pid": 2, "port": 8765, "url": "http://127.0.0.1:8765/", "state": "corriendo"},
                **kw}
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "watch-status.json").write_text(json.dumps(data), encoding="utf-8")

    def test_alive(self):
        self.beat()
        code, out, err = run_cli("watch", "status")
        self.assertEqual(code, 0)
        self.assertIn("El supervisor está vivo", out)
        self.assertIn("alfa", out)
        self.assertIn("corriendo", out)
        self.assertIn("la carpeta no existe", out)
        self.assertIn("http://127.0.0.1:8765/", out)
        self.assertEqual(err, "")

    def test_stale_heartbeat_is_stopped(self):
        self.beat(last_pass_ts=time.time() - 3 * 60 - 5)
        code, out, _ = run_cli("watch", "status")
        self.assertEqual(code, 1)
        self.assertIn("El supervisor está detenido", out)
        self.assertIn("alfa", out)

    def test_dead_pid_is_stopped(self):
        self.beat(pid=2 ** 22 + 12345)
        with mock.patch.object(supervisor, "pid_alive", lambda pid: False):
            code, out, _ = run_cli("watch", "status")
        self.assertEqual(code, 1)
        self.assertIn("ya no existe", out)

    def test_clean_stop_is_stopped_and_states_are_last_known(self):
        self.beat(stopped=True)
        code, out, _ = run_cli("watch", "status")
        self.assertEqual(code, 1)
        self.assertIn("El supervisor está detenido", out)
        self.assertIn("último estado conocido", out)

    def test_stopping_supervisor_is_not_reported_as_stopped(self):
        self.beat(stopping=True, last_pass_ts=time.time() - 1000, updated_ts=time.time())
        code, out, _ = run_cli("watch", "status")
        self.assertEqual(code, 0)
        self.assertIn("se está deteniendo", out)
        self.assertNotIn("detenido:", out)

    def test_no_heartbeat(self):
        code, out, _ = run_cli("watch", "status")
        self.assertEqual(code, 1)
        self.assertIn("El supervisor está detenido", out)
        self.assertIn("atta watch install", out)


class NotifyPass(Base):
    """U11 S5: the supervisor announces waiting jobs of every healthy project each pass."""

    def test_pass_notifies_every_healthy_project_with_the_machine_settings(self):
        a, b = self.project("a"), self.project("b")
        gone = self.project("gone", atta=False)
        self.register(a, b, gone, board_port=9000,
                      notify={"system": False, "remind_hours": 2})
        self.sup.run_pass()
        self.assertEqual([(str(d), n) for d, n, _ in self.notified],
                         [(str(a / "atta" / "jobs"), "a"), (str(b / "atta" / "jobs"), "b")])
        kw = self.notified[0][2]
        self.assertEqual(kw["settings"], {"system": False, "webhook": None, "remind_hours": 2})
        self.assertEqual(kw["board_port"], 9000)
        self.assertTrue(callable(kw["log"]))
        self.sup.run_pass()
        self.assertEqual(len(self.notified), 4)

    def test_a_channel_exception_is_logged_and_never_stops_the_pass(self):
        a, b = self.project("a"), self.project("b")
        self.register(a, b)

        def boom(jobs_dir, name, **kw):
            self.notified.append(name)
            if name == "a":
                raise RuntimeError("https://hooks.example.com/SECRET")

        self.sup.notifier = boom
        report = self.sup.run_pass()
        self.assertEqual(self.notified, ["a", "b"])
        self.assertEqual(len(self.conductors()), 2)
        self.assertIn("a", report["projects"])
        log = (self.home / "watch.log").read_text(encoding="utf-8")
        self.assertIn("no pude avisar de a (RuntimeError)", log)
        self.assertNotIn("SECRET", log)
        self.assertEqual(self.heartbeat()["passes"], 1)

    def test_real_notifier_sends_through_the_system_channel_once(self):
        from atta.spine import notify, store, config
        p = self.project("a")
        self.register(p)
        jobs = store.JobStore(p / "atta" / "jobs")
        job = jobs.create(5, "Algo", None, config.with_defaults({}))
        job.update(stage="awaiting-merge", stage_since="2025-01-01T00:00:00Z")
        jobs.save(job)
        sent = []
        channels = lambda settings: notify.Channels(  # noqa: E731
            settings, runner=lambda argv, **kw: sent.append(argv) or mock.Mock(returncode=0),
            which=lambda n: n, platform="linux")

        def notifier(jobs_dir, name, settings=None, **kw):
            return notify.notify_project(jobs_dir, name, settings=settings,
                                         channels=channels(settings), **kw)

        self.sup.notifier = notifier
        self.sup.run_pass()
        self.sup.run_pass()
        self.assertEqual(len(sent), 1)
        self.assertIn("a #5: PR listo para tu merge", sent[0][-1])


    def test_a_bracket_webhook_keeps_the_last_good_config(self):  # B2
        p = self.project("a")
        self.register(p, notify={"remind_hours": 2})
        self.sup.run_pass()
        self.register(p, notify={"webhook": "https://[::1/x"})
        self.sup.run_pass()
        self.assertEqual(self.sup.passes, 2)
        self.assertEqual(self.notified[-1][2]["settings"]["remind_hours"], 2)
        self.assertIn("watch.json inválido", (self.home / "watch.log").read_text(encoding="utf-8"))

    def test_the_supervisor_still_notifies_for_a_paused_conductor(self):
        p = self.project("a")
        self.register(p)
        self.paused.add(str(p))
        report = self.sup.run_pass()
        self.assertEqual(report["projects"]["a"]["state"], "pausado")
        self.assertEqual([n for _d, n, _k in self.notified], ["a"])


if __name__ == "__main__":
    unittest.main()
