"""H3: chequeo de la base (atta/spine/baseline.py) y su cableado en queue, start, status y doctor.

Git es real (FlowBase: clon con `origin` bare); los checks son scripts de Python que cuentan sus
corridas en un archivo y siguen un plan de códigos de salida, así se ve cuántas veces corrieron.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from test_flow import FlowBase, JID, SHELL, PY, git, write

from atta.spine import baseline, cli, config, doctor, gate, flow, lock
from atta.spine.events import read_events

REAL_SPAWN = baseline.spawn_background if hasattr(baseline, "spawn_background") else None
MARK = "BOOM-DE-LA-BASE"


def cfg_with(mode, **extra):
    return config.with_defaults({"gate": {"baseline": mode}, **extra})


class BaselineBase(FlowBase):
    def setUp(self):
        super().setUp()
        self.counter = self.tmp / "counter.txt"
        self.plan = self.tmp / "plan.txt"
        self.script = self.tmp / "check.py"
        write(self.script, (
            "import os, sys, time\n"
            f"counter, plan = {str(self.counter)!r}, {str(self.plan)!r}\n"
            "open(counter, 'a').write(os.getcwd() + '\\n')\n"
            "codes = open(plan).read().split() if os.path.exists(plan) else []\n"
            "code = int(codes.pop(0)) if codes else 0\n"
            "open(plan, 'w').write(' '.join(codes))\n"
            "if os.environ.get('SLOW'): time.sleep(0.6)\n"
            f"print({MARK!r}) if code else None\n"
            "sys.exit(code)\n"))
        self.set_checks([{"name": "tests", "run": f'{PY} "{self.script}"', "shell": SHELL}])
        self.sha = self.origin_sha("develop")

    def set_checks(self, checks):
        write(self.root / "atta" / "checks.json", json.dumps({"checks": checks}))

    def set_plan(self, *codes):
        self.plan.write_text(" ".join(str(c) for c in codes), encoding="utf-8")

    def runs(self):
        return self.counter.read_text(encoding="utf-8").splitlines() if self.counter.exists() \
            else []

    def check(self, cfg=None, **kw):
        return baseline.check(self.root, cfg or self.cfg, self.sha, jobs_dir=self.jobs_dir, **kw)

    def cache_file(self):
        return self.jobs_dir / ".baseline" / f"{self.sha}.json"

    def worktrees(self):
        out = subprocess.run(["git", "-C", str(self.root), "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, encoding="utf-8").stdout
        return [line for line in out.splitlines() if line.startswith("worktree ")]


class CheckTests(BaselineBase):
    def test_pass_is_cached_and_a_second_call_runs_nothing(self):
        first = self.check()
        self.assertEqual((first["result"], first["attempts"], first["failed_check"]),
                         ("pass", 1, None))
        self.assertEqual(len(self.runs()), 1)
        cached = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertEqual((cached["sha"], cached["result"], cached["attempts"]),
                         (self.sha, "pass", 1))
        self.assertTrue({"duration_s", "ts", "tail", "failed_check"} <= set(cached))
        second = self.check()
        self.assertEqual((second["result"], second["cached"]), ("pass", True))
        self.assertEqual(len(self.runs()), 1)

    def test_the_checks_run_on_a_detached_copy_of_the_sha_not_the_main_checkout(self):
        self.check()
        (cwd,) = self.runs()
        self.assertNotEqual(Path(cwd).resolve(), self.root.resolve())
        self.assertTrue(Path(cwd).resolve().is_relative_to(self.jobs_dir.resolve()))

    def test_a_flaky_failure_passes_on_the_retry_with_two_attempts(self):
        self.set_plan(1, 0)
        result = self.check()
        self.assertEqual((result["result"], result["attempts"]), ("pass", 2))
        self.assertEqual(len(self.runs()), 2)
        self.assertEqual(json.loads(self.cache_file().read_text())["attempts"], 2)

    def test_red_is_recorded_only_after_two_failures(self):
        self.set_plan(3, 3, 0)
        result = self.check()
        self.assertEqual((result["result"], result["attempts"], result["failed_check"],
                          result["exit_code"]), ("fail", 2, "tests", 3))
        self.assertIn(MARK, result["tail"])
        self.assertEqual(len(self.runs()), 2)
        again = self.check()
        self.assertEqual((again["result"], again["cached"]), ("fail", True))
        self.assertEqual(len(self.runs()), 2)

    def test_a_configuration_problem_is_not_a_red_base_and_is_not_cached(self):
        self.set_checks([{"name": "tests", "run": "comando-que-no-existe-h3 --x",
                          "shell": SHELL}])
        result = self.check()
        self.assertEqual(result["result"], "config")
        self.assertEqual(result["kind"], "config")
        self.assertIn("comando-que-no-existe-h3", result["problems"][0])
        self.assertFalse(self.cache_file().exists())
        self.assertEqual(self.runs(), [])
        self.set_checks([{"name": "tests", "run": f'{PY} "{self.script}"', "shell": SHELL}])
        self.assertEqual(self.check()["result"], "pass")

    def test_the_temporary_worktree_is_removed_after_success_and_after_failure(self):
        self.check()
        (cwd,) = self.runs()
        self.assertFalse(Path(cwd).exists())
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        self.set_plan(1, 1)
        self.check(refresh=True)
        self.assertFalse(Path(self.runs()[-1]).exists())
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())

    def test_an_orphan_worktree_dir_of_an_earlier_run_is_cleaned(self):
        orphan = self.jobs_dir / ".baseline" / f"wt-{self.sha[:12]}"
        write(orphan / "viejo.txt", "sobra\n")
        self.assertEqual(self.check()["result"], "pass")
        self.assertFalse(orphan.exists())

    def test_the_event_has_sha_result_duration_and_attempts(self):
        self.set_plan(1, 0)
        self.check()
        (event,) = read_events(self.jobs_dir / ".baseline")
        self.assertEqual((event["event"], event["sha"], event["result"], event["attempts"]),
                         ("baseline", self.sha, "pass", 2))
        self.assertIsInstance(event["duration_s"], (int, float))
        self.check()  # a cache hit adds no event
        self.assertEqual(len(read_events(self.jobs_dir / ".baseline")), 1)

    def test_two_processes_on_the_same_sha_run_the_checks_once(self):
        results = []
        env_patch = mock.patch.dict("os.environ", {"SLOW": "1"})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        threads = [threading.Thread(target=lambda: results.append(self.check()))
                   for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([r["result"] for r in results], ["pass", "pass"])
        self.assertEqual(len(self.runs()), 1)

    def test_refresh_forgets_the_cache_and_runs_again(self):
        self.check()
        self.check(refresh=True)
        self.assertEqual(len(self.runs()), 2)

    def test_mode_off_runs_nothing(self):
        self.assertIsNone(baseline.ensure(self.root, cfg_with("off"), jobs_dir=self.jobs_dir))
        self.assertEqual(self.runs(), [])
        self.assertFalse((self.jobs_dir / ".baseline").exists())


class PerCheckResultsTests(BaselineBase):
    """U8: the cache keeps the outcome of each check, and `failing_checks` reads it."""

    def failing(self, cfg=None, sha=None):
        return baseline.failing_checks(self.root, cfg or self.cfg, sha or self.sha,
                                       jobs_dir=self.jobs_dir)

    def test_the_cache_stores_pass_or_fail_per_check_in_run_order(self):
        self.set_checks([{"name": "lint", "run": f'{PY} "{self.script}"', "shell": SHELL},
                         {"name": "tests", "run": f'{PY} "{self.script}"', "shell": SHELL}])
        self.set_plan(1, 0, 1, 0)  # lint red on both attempts; tests (run after it) green
        result = self.check()
        self.assertEqual(result["checks"], {"lint": "fail", "tests": "pass"})
        cached = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertEqual(cached["checks"], {"lint": "fail", "tests": "pass"})
        self.assertEqual(self.failing(), ["lint"])

    def test_a_green_base_has_no_failing_checks(self):
        self.check()
        self.assertEqual(json.loads(self.cache_file().read_text(encoding="utf-8"))["checks"],
                         {"tests": "pass"})
        self.assertEqual(self.failing(), [])

    def test_the_retry_outcome_is_the_one_kept(self):
        self.set_plan(1, 0)
        self.check()
        self.assertEqual(self.failing(), [])

    def test_unknown_when_nothing_is_cached_or_the_sha_differs(self):
        self.assertIsNone(self.failing())
        self.check()
        self.assertIsNone(self.failing(sha="f" * 40))
        self.assertIsNone(baseline.failing_checks(self.root, self.cfg, None,
                                                  jobs_dir=self.jobs_dir))

    def test_an_old_cache_file_without_checks_is_unknown(self):
        self.check()
        data = json.loads(self.cache_file().read_text(encoding="utf-8"))
        del data["checks"]
        self.cache_file().write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.check()["result"], "pass")  # still a valid cached result
        self.assertIsNone(self.failing())

    def test_unknown_when_the_mode_is_off(self):
        self.set_plan(1, 1)
        self.check()
        self.assertEqual(self.failing(), ["tests"])
        self.assertIsNone(self.failing(cfg_with("off")))


class RedBaseFlow(BaselineBase):
    """origin/develop is red: the check fails twice."""

    def setUp(self):
        super().setUp()
        self.set_plan(*[3] * 10)
        self.red = (f"la base origin/develop ({self.sha[:7]}) está en rojo: falla `tests` "
                    "(exit 3)")

    def job_ids(self):
        return self.store.list_ids()

    def prime(self):
        """The result a background run would have left in the cache (red: two failures)."""
        self.assertEqual(self.check()["result"], "fail")

    def test_warn_start_continues_with_a_warning_and_records_it_in_the_job(self):
        self.prime()
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertEqual(err, f"Aviso: {self.red}. El job sigue, pero sus rondas pueden "
                              "gastarse en un fallo que no es suyo.\n")
        self.assertEqual(self.job_ids(), [JID])
        self.assertEqual(self.job()["baseline"],
                         {"sha": self.sha, "result": "fail", "failed_check": "tests"})
        (event,) = [e for e in read_events(self.store.job_dir(JID)) if e["event"] == "baseline"]
        self.assertEqual((event["sha"], event["result"], event["attempts"], event["job"],
                          event["cached"]), (self.sha, "fail", 2, JID, True))

    def test_default_mode_is_warn(self):
        self.prime()
        code, out, err = self.run_cmd("start", "12")  # self.cfg is with_defaults({})
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertTrue(err.startswith("Aviso: la base origin/develop"), err)

    def test_status_shows_a_line_for_a_job_on_a_red_base(self):
        self.prime()
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        code, out, err = self.cli_status()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[-1],
                         f"Aviso: {JID} empezó sobre una base en rojo ({self.sha[:7]}: "
                         "falla `tests`).")

    def cli_status(self):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "status"])
        return code, out.getvalue(), err.getvalue()

    def test_warn_queue_keeps_the_rows_and_warns_on_stderr(self):
        self.prime()
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("warn"))
        rows = json.loads(out)
        self.assertEqual((code, [r["action"] for r in rows]), (0, ["new"]))
        self.assertTrue(err.startswith(f"Aviso: {self.red}."), err)

    def test_enforce_queue_holds_new_jobs_and_says_why(self):
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("enforce"))
        (row,) = json.loads(out)
        self.assertEqual((code, err, row["action"]), (0, "", "hold"))
        self.assertEqual(row["reason"], f"{self.red}; con gate.baseline en enforce no empiezan "
                                        "jobs nuevos (corrige la base y corre atta baseline "
                                        "--refresh).")

    def test_enforce_start_refuses_and_leaves_job_storage_untouched(self):
        before = sorted(p.name for p in self.jobs_dir.glob("*")) if self.jobs_dir.exists() else []
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, (
            f"El issue #12 espera: {self.red}. Con gate.baseline en enforce Atta no empieza "
            "jobs nuevos sobre ella; los que ya están en curso siguen. Deja develop en verde y "
            "corre `atta baseline --refresh` (o espera un commit nuevo).\n"))
        self.assertEqual(self.job_ids(), [])
        # `.locks` (C7) holds only the git lock file, never job data
        self.assertEqual(sorted(p.name for p in self.jobs_dir.glob("*") if p.name != ".locks"),
                         [n for n in before if n != ".baseline"] + [".baseline"])

    def test_enforce_does_not_stop_jobs_already_in_progress(self):
        job = self.store.create(12, "Agregar exportación a CSV", None, self.cfg)
        self.set_job(job["id"], stage="build")
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("enforce"))
        (row,) = json.loads(out)
        self.assertEqual((code, err, row["action"], row["stage"]), (0, "", "resume", "build"))
        self.assertEqual(self.runs(), [], "sin filas new no se chequea la base")

    def test_the_second_start_reuses_the_cached_result(self):
        self.prime()
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        runs = len(self.runs())
        self.run_cmd("queue", cfg=cfg_with("warn"))
        self.assertEqual(len(self.runs()), runs)

    def test_off_runs_nothing_and_prints_nothing_extra(self):
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("off"))
        self.assertEqual((code, out, err), (0, f"{JID}\n", ""))
        code, out, err = self.run_cmd("queue", cfg=cfg_with("off"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.runs(), [])
        self.assertNotIn("baseline", self.job())

    def test_a_new_sha_is_checked_again_so_a_fixed_develop_unblocks_enforce(self):
        self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.set_plan()  # develop is green again
        self.push_to_develop("src/arreglo.py", "ok = True\n")
        git(self.root, "fetch", "-q", "origin")  # queue and start use the local ref
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.assertEqual((code, out, err), (0, f"{JID}\n", ""))

    def test_a_config_problem_warns_but_never_blocks_even_with_enforce(self):
        self.set_checks([{"name": "tests", "run": "comando-que-no-existe-h3", "shell": SHELL}])
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertTrue(err.startswith(
            f"Aviso: no pude chequear la base origin/develop ({self.sha[:7]}): "), err)
        self.assertFalse(self.cache_file().exists())


class GreenBaseFlow(BaselineBase):
    def test_a_passing_base_changes_nothing_in_start_and_queue(self):
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual((code, err, [r["action"] for r in json.loads(out)]), (0, "", ["new"]))
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.assertEqual((code, out, err), (0, f"{JID}\n", ""))
        self.assertEqual(self.job()["baseline"]["result"], "pass")
        self.assertEqual(len(self.runs()), 1)


class CommandTests(BaselineBase):
    def baseline_cmd(self, *argv, cfg=None):
        return self.run_cmd("baseline", *argv, cfg=cfg or cfg_with("warn"))

    def run_cmd(self, *argv, cfg=None):
        import argparse
        import contextlib
        import io
        parser = argparse.ArgumentParser(prog="atta")
        sub = parser.add_subparsers(dest="command", required=True)
        from atta.spine import flow
        flow.register(sub)
        baseline.register(sub)
        args = parser.parse_args(argv)
        args.root = self.root
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = args.func(args, cfg or self.cfg, self.store)
        return code, out.getvalue(), err.getvalue()

    def test_without_a_result_it_says_so_and_runs_nothing(self):
        code, out, err = self.baseline_cmd()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"La base origin/develop ({self.sha[:7]}) aún no se chequeó; "
                              "corre `atta baseline --refresh`.\n")
        self.assertEqual(self.runs(), [])

    def test_refresh_runs_and_then_shows_the_cached_green(self):
        code, out, err = self.baseline_cmd("--refresh")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, rf"^La base origin/develop \({self.sha[:7]}\) está en verde: "
                              r"los checks pasaron en [\d.]+ s\.\n$")
        code, out2, _ = self.baseline_cmd()
        self.assertEqual((code, out2), (0, out))
        self.assertEqual(len(self.runs()), 1)

    def test_red_exits_1_with_the_tail(self):
        self.set_plan(3, 3)
        code, out, err = self.baseline_cmd("--refresh")
        self.assertEqual((code, err), (1, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], f"La base origin/develop ({self.sha[:7]}) está en rojo: "
                                   "falla `tests` (exit 3) (2 intentos).")
        self.assertIn(MARK, lines)

    def test_clear_forgets_the_result(self):
        self.baseline_cmd("--refresh")
        code, out, _ = self.baseline_cmd("--clear")
        self.assertEqual((code, out), (0, f"Olvidé el resultado de la base origin/develop "
                                          f"({self.sha[:7]}): el próximo job la vuelve a "
                                          "chequear.\n"))
        self.assertFalse(self.cache_file().exists())

    def test_off_says_so(self):
        code, out, _ = self.baseline_cmd(cfg=cfg_with("off"))
        self.assertEqual((code, out), (0, "gate.baseline está en off: Atta no chequea la base "
                                          "antes de trabajar.\n"))

    def test_help_documents_the_command(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["baseline", "--help"])
        self.assertEqual(code, 0)
        for word in ("--refresh", "--clear", "gate.baseline"):
            self.assertIn(word, out.getvalue())


# ---------------------------------------------------------------- L3: warn in the background

class WarnBackgroundTests(BaselineBase):
    """`warn` never waits for the checks: no cache → a detached process computes it."""

    def setUp(self):
        super().setUp()
        self.spawn = mock.patch.object(baseline, "spawn_background", create=True)
        self.spawn_mock = self.spawn.start()
        self.addCleanup(self.spawn.stop)

    def test_without_a_cache_start_returns_at_once_with_no_warning_and_spawns_once(self):
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.assertEqual((code, out, err), (0, f"{JID}\n", ""))
        self.assertEqual(self.runs(), [], "ni un check dentro de queue/start")
        self.spawn_mock.assert_called_once()
        self.assertEqual(self.spawn_mock.call_args.args[2], self.sha)
        self.assertNotIn("baseline", self.job())

    def test_queue_in_warn_also_spawns_and_keeps_its_rows(self):
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("warn"))
        self.assertEqual((code, err, [r["action"] for r in json.loads(out)]),
                         (0, "", ["new"]))
        self.spawn_mock.assert_called_once()
        self.assertEqual(self.runs(), [])

    def test_ensure_says_pending_and_a_cached_red_warns_without_spawning(self):
        got = baseline.ensure(self.root, cfg_with("warn"), jobs_dir=self.jobs_dir)
        self.assertEqual((got[0], got[1]["result"]), (self.sha, "pending"))
        self.set_plan(3, 3)
        self.check()
        self.spawn_mock.reset_mock()
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("warn"))
        self.assertTrue(err.startswith("Aviso: la base origin/develop"), err)
        self.spawn_mock.assert_not_called()

    def test_no_second_run_while_one_holds_the_lock(self):
        lock_dir = self.jobs_dir / ".baseline" / self.sha
        lock_dir.mkdir(parents=True)
        with lock.job_lock(lock_dir):
            got = baseline.ensure(self.root, cfg_with("warn"), jobs_dir=self.jobs_dir)
        self.assertEqual(got[1]["result"], "pending")
        self.spawn_mock.assert_not_called()

    def test_a_fresh_marker_blocks_a_second_spawn_and_a_stale_one_does_not(self):
        base = self.jobs_dir / ".baseline"
        base.mkdir(parents=True)
        marker = base / f"{self.sha}.running"
        marker.write_text("1\n", encoding="utf-8")
        baseline.ensure(self.root, cfg_with("warn"), jobs_dir=self.jobs_dir)
        self.spawn_mock.assert_not_called()
        import os
        os.utime(marker, (1, 1))
        baseline.ensure(self.root, cfg_with("warn"), jobs_dir=self.jobs_dir)
        self.spawn_mock.assert_called_once()

    def test_off_and_enforce_never_spawn(self):
        self.assertIsNone(baseline.ensure(self.root, cfg_with("off"), jobs_dir=self.jobs_dir))
        got = baseline.ensure(self.root, cfg_with("enforce"), jobs_dir=self.jobs_dir)
        self.assertEqual(got[1]["result"], "pass")  # enforce waits inline
        self.spawn_mock.assert_not_called()
        self.assertEqual(len(self.runs()), 1)


@unittest.skipIf(REAL_SPAWN is None, "sin spawn_background")
class RealSpawnTests(BaselineBase):
    def test_a_detached_process_computes_and_caches_the_base_and_leaves_a_log(self):
        import time
        cfg = cfg_with("warn")
        got = baseline.ensure(self.root, cfg, jobs_dir=self.jobs_dir)
        self.assertEqual(got[1]["result"], "pending")  # returned without the result
        # (the FlowBase double inline-spawns; here we use the real one explicitly)
        with mock.patch.object(baseline, "spawn_background", REAL_SPAWN):
            self.check_cache_gone()
            REAL_SPAWN(self.root, cfg, self.sha, jobs_dir=self.jobs_dir)
        deadline = time.monotonic() + 60
        marker = self.jobs_dir / ".baseline" / f"{self.sha}.running"
        while time.monotonic() < deadline and (not self.cache_file().exists()
                                               or marker.exists()):
            time.sleep(0.1)
        self.assertTrue(self.cache_file().exists())
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads(self.cache_file().read_text())["result"], "pass")
        log = self.jobs_dir / ".baseline" / f"{self.sha}.log"
        self.assertTrue(log.is_file())
        self.assertEqual(self.worktrees().__len__(), 1)

    def check_cache_gone(self):
        # the double of FlowBase already computed it inline: forget it for the real run
        baseline.clear(self.root, self.sha, jobs_dir=self.jobs_dir)
        self.counter.unlink(missing_ok=True)


class JobStartedWhilePending(BaselineBase):
    """B2: a job started while the background result is pending learns the red base later."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(baseline, "spawn_background")
        patcher.start()
        self.addCleanup(patcher.stop)

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "status"])
        return code, out.getvalue()

    def line(self):
        return f"Aviso: {JID} empezó sobre una base en rojo ({self.sha[:7]}: falla `tests`)."

    def test_the_red_base_reaches_the_job_once_the_background_result_is_cached(self):
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.assertEqual((code, out, err), (0, f"{JID}\n", ""))
        self.assertEqual(self.job()["base_sha"], self.sha)
        self.assertNotIn("baseline", self.job())
        self.set_plan(3, 3)
        self.check()
        self.run_cmd("queue", cfg=cfg_with("warn"))
        code, out = self.status()
        self.assertEqual(code, 0)
        self.assertIn(self.line(), out.splitlines())
        self.assertEqual(self.job()["baseline"],
                         {"sha": self.sha, "result": "fail", "failed_check": "tests"})
        events = [e for e in read_events(self.store.job_dir(JID)) if e["event"] == "baseline"]
        self.assertEqual([(e["sha"], e["result"], e["job"]) for e in events],
                         [(self.sha, "fail", JID)])

    def test_status_alone_shows_the_line_and_the_event_is_written_once(self):
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.set_plan(3, 3)
        self.check()
        for _ in range(2):
            code, out = self.status()
            self.assertIn(self.line(), out.splitlines())
        self.run_cmd("queue", cfg=cfg_with("warn"))
        events = [e for e in read_events(self.store.job_dir(JID)) if e["event"] == "baseline"]
        self.assertEqual(len(events), 1)

    def test_without_a_cached_result_nothing_is_written_and_no_line_is_shown(self):
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        before = self.job()
        code, out = self.status()
        self.run_cmd("queue", cfg=cfg_with("warn"))
        self.assertNotIn("Aviso:", out)
        self.assertEqual(self.job(), before)

    def test_a_green_base_is_recorded_without_a_warning_and_other_shas_are_left_alone(self):
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        other = self.store.create(30, "Otra base", None, self.cfg)
        self.set_job(other["id"], base_sha="0" * 40, stage="build")
        self.check()  # green
        code, out = self.status()
        self.assertNotIn("Aviso:", out)
        self.assertEqual(self.job()["baseline"]["result"], "pass")
        self.assertNotIn("baseline", self.store.load(other["id"]))

    def test_a_held_job_lock_skips_the_backfill_instead_of_failing(self):
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.set_plan(3, 3)
        self.check()
        with mock.patch.object(baseline, "record_job", side_effect=baseline.LockTimeout("x")):
            baseline.backfill(self.store, jobs_dir=self.jobs_dir)
        self.assertNotIn("baseline", self.job())

    def test_merged_and_rejected_jobs_are_not_backfilled(self):
        self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.set_job(stage="merged")
        self.set_plan(3, 3)
        self.check()
        self.status()
        self.run_cmd("queue", cfg=cfg_with("warn"))
        self.assertNotIn("baseline", self.job())


class DetachedRunTests(BaselineBase):
    def setUp(self):
        super().setUp()
        self.probe = self.tmp / "pythonpath.txt"
        probe = self.tmp / "probe.py"
        write(probe, ("import os\n"
                      f"open({str(self.probe)!r}, 'w').write(repr(os.environ.get('PYTHONPATH')))\n"))
        self.set_checks([{"name": "tests", "run": f'{PY} "{probe}"', "shell": SHELL}])

    def spawn_and_wait(self):
        import time
        baseline.clear(self.root, self.sha, jobs_dir=self.jobs_dir)
        proc = REAL_SPAWN(self.root, self.cfg, self.sha, jobs_dir=self.jobs_dir)
        self.assertIsNotNone(proc)
        # Windows: the child keeps its log open until it exits, so wait for the exit before the
        # temp dir is removed (WinError 32 otherwise). It has to happen here, not in addCleanup:
        # unittest runs tearDown (which removes the temp dir) before the cleanups.
        try:
            marker = self.jobs_dir / ".baseline" / f"{self.sha}.running"
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and (not self.cache_file().exists()
                                                   or marker.exists()):
                time.sleep(0.1)
        finally:
            proc.wait(60)
        self.assertTrue(self.cache_file().exists())

    def test_the_detached_run_does_not_add_atta_to_the_checks_pythonpath(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONPATH", None)
            self.spawn_and_wait()
        self.assertEqual(self.probe.read_text(encoding="utf-8"), "None")

    def test_the_detached_run_keeps_the_callers_pythonpath_exactly(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/algun/lugar"}):
            self.spawn_and_wait()
        self.assertEqual(self.probe.read_text(encoding="utf-8"), repr("/algun/lugar"))

    def test_concurrent_spawns_start_one_process_thanks_to_an_atomic_marker(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            REAL_SPAWN(self.root, self.cfg, self.sha, jobs_dir=self.jobs_dir)
            REAL_SPAWN(self.root, self.cfg, self.sha, jobs_dir=self.jobs_dir)
        self.assertEqual(popen.call_count, 1)

    def test_the_windows_flags_hide_the_console(self):
        if os.name == "nt":
            self.skipTest("solo se prueba la rama POSIX aquí")
        self.assertEqual(baseline.WINDOWS_FLAGS & 0x08000000, 0x08000000)  # CREATE_NO_WINDOW
        self.assertEqual(baseline.WINDOWS_FLAGS & 0x00000008, 0x00000008)  # DETACHED_PROCESS
        self.assertEqual(baseline.WINDOWS_FLAGS & 0x00000200, 0x00000200)  # NEW_PROCESS_GROUP

    def test_refresh_while_the_check_runs_says_so_in_spanish(self):
        lock_dir = self.jobs_dir / ".baseline" / self.sha
        lock_dir.mkdir(parents=True)
        with lock.job_lock(lock_dir):
            code, out, err = CommandTests.run_cmd(self, "baseline", "--refresh",
                                                  cfg=cfg_with("warn"))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, (f"El chequeo de la base origin/develop ({self.sha[:7]}) ya está "
                               "corriendo; espera a que termine y mira el resultado con "
                               "`atta baseline`.\n"))


class EnforceWaitTests(BaselineBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(baseline, "LOCK_TIMEOUT_S", 0.2)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lock_dir = self.jobs_dir / ".baseline" / self.sha
        self.lock_dir.mkdir(parents=True)
        self.where = f"origin/develop ({self.sha[:7]})"

    def test_enforce_start_fails_closed_when_the_check_is_still_running(self):
        with lock.job_lock(self.lock_dir):
            code, out, err = self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, (
            f"El issue #12 espera: el chequeo de la base {self.where} sigue corriendo en otro "
            "proceso. Con gate.baseline en enforce Atta no empieza jobs nuevos hasta tener el "
            "resultado; intenta de nuevo en unos minutos.\n"))
        self.assertEqual(self.store.list_ids(), [])

    def test_enforce_queue_holds_new_rows_when_the_check_is_still_running(self):
        with lock.job_lock(self.lock_dir):
            code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("enforce"))
        (row,) = json.loads(out)
        self.assertEqual((code, err, row["action"]), (0, "", "hold"))
        self.assertEqual(row["reason"], (
            f"el chequeo de la base {self.where} sigue corriendo en otro proceso; con "
            "gate.baseline en enforce no empiezan jobs nuevos hasta tener el resultado."))


class EnforceMixedQueue(BaselineBase):
    def test_only_new_rows_are_held_and_the_job_in_progress_keeps_resume(self):
        from test_flow import issue
        st = self.state()
        st["issues"] = {"12": issue(12, "Agregar exportación a CSV"),
                        "13": issue(13, "Tarea en curso")}
        self.write_state(st)
        job = self.store.create(13, "Tarea en curso", None, self.cfg)
        self.set_job(job["id"], stage="build")
        self.set_plan(*[3] * 10)
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("enforce"))
        rows = {r["issue"]: r for r in json.loads(out)}
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((rows[12]["action"], rows[13]["action"], rows[13]["stage"]),
                         ("hold", "resume", "build"))
        self.assertEqual(rows[13]["reason"], "en curso en la etapa build.")
        self.assertIn("está en rojo", rows[12]["reason"])


class StatusTests(BaselineBase):
    def test_the_red_base_line_is_only_for_jobs_not_yet_merged_or_rejected(self):
        for number, stage in ((20, "build"), (21, "merged"), (22, "rejected")):
            job = self.store.create(number, f"Tarea {number}", None, self.cfg)
            self.set_job(job["id"], stage=stage,
                         baseline={"sha": self.sha, "result": "fail", "failed_check": "tests"})
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir), "status"])
        avisos = [l for l in out.getvalue().splitlines() if l.startswith("Aviso:")]
        self.assertEqual(len(avisos), 1, avisos)
        self.assertIn("20-tarea-20", avisos[0])


# ---------------------------------------------------------------- B1 and robustness

class OrphanTests(BaselineBase):
    def add_old_worktree(self):
        old = self.sha
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        git(self.root, "fetch", "-q", "origin")
        self.sha = self.origin_sha("develop")
        orphan = self.jobs_dir / ".baseline" / f"wt-{old[:12]}"
        orphan.parent.mkdir(parents=True, exist_ok=True)
        git(self.root, "worktree", "add", "--detach", str(orphan), old)
        return old, orphan

    def test_an_orphan_worktree_of_an_older_sha_is_cleaned(self):
        old, orphan = self.add_old_worktree()
        self.assertEqual(self.check()["result"], "pass")
        self.assertFalse(orphan.exists())
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())

    def test_an_orphan_whose_sha_lock_is_held_is_left_alone(self):
        old, orphan = self.add_old_worktree()
        lock_dir = self.jobs_dir / ".baseline" / old
        lock_dir.mkdir(parents=True, exist_ok=True)
        with lock.job_lock(lock_dir):
            self.assertEqual(self.check()["result"], "pass")
        self.assertTrue(orphan.exists())

    def test_the_worktree_is_removed_when_a_check_raises(self):
        with mock.patch.object(gate, "_run_check", side_effect=RuntimeError("explotó")):
            with self.assertRaises(RuntimeError):
                self.check()
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        self.assertFalse((self.jobs_dir / ".baseline" / f"wt-{self.sha[:12]}").exists())
        self.assertFalse(self.cache_file().exists())

    def test_a_launch_error_is_a_config_result_and_leaves_no_worktree(self):
        with mock.patch.object(gate, "_run_check", side_effect=gate.GateError("sin shell")):
            result = self.check()
        self.assertEqual((result["result"], result["problems"]), ("config", ["sin shell"]))
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())

    def test_a_timeout_is_red_after_two_attempts_and_leaves_no_worktree(self):
        self.set_checks([{"name": "lento", "timeout_s": 1, "shell": SHELL,
                          "run": f'{PY} -c "import time; time.sleep(30)"'}])
        result = self.check()
        self.assertEqual((result["result"], result["attempts"], result["failed_check"],
                          result["timed_out"]), ("fail", 2, "lento", True))
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        self.assertIn("superó el tiempo límite", baseline.red_text(self.cfg, self.sha, result))

    def test_two_real_processes_on_the_same_sha_run_the_checks_once(self):
        code = ("import sys, json\n"
                "from atta.spine import baseline, config\n"
                "r = baseline.check(sys.argv[1], config.with_defaults({}), sys.argv[2], "
                "jobs_dir=sys.argv[3])\n"
                "print(r['result'])\n")
        env = {**__import__("os").environ, "SLOW": "1",
               "PYTHONPATH": str(support.REPO_ROOT)}
        procs = [subprocess.Popen([sys.executable, "-c", code, str(self.root), self.sha,
                                   str(self.jobs_dir)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=env)
                 for _ in range(2)]
        outs = [p.communicate(timeout=120) for p in procs]
        self.assertEqual([(p.returncode, o[0].strip()) for p, o in zip(procs, outs)],
                         [(0, "pass"), (0, "pass")], outs)
        self.assertEqual(len(self.runs()), 1)


class ConfigEventTests(BaselineBase):
    def bad(self, command):
        self.set_checks([{"name": "tests", "run": command, "shell": SHELL}])

    def test_the_config_event_is_appended_once_per_sha_and_problem(self):
        self.bad("comando-que-no-existe-h3")
        for _ in range(3):
            self.assertEqual(self.check()["result"], "config")
        events = read_events(self.jobs_dir / ".baseline")
        self.assertEqual([e["result"] for e in events], ["config"])
        self.bad("otro-comando-que-no-existe-h3")
        self.check()
        self.assertEqual(len(read_events(self.jobs_dir / ".baseline")), 2)


class FetchTests(BaselineBase):
    def test_queue_and_start_use_the_local_origin_ref_without_fetching(self):
        local = git(self.root, "rev-parse", "origin/develop")
        self.push_to_develop("src/otro.py", "y = 2\n")  # origin moves, root has not fetched
        self.assertNotEqual(self.origin_sha("develop"), local)
        self.run_cmd("start", "12", cfg=cfg_with("enforce"))
        (event,) = [e for e in read_events(self.store.job_dir(JID)) if e["event"] == "baseline"]
        self.assertEqual(event["sha"], local)

    def test_refresh_fetches_with_a_short_timeout_and_warns_when_the_fetch_fails(self):
        self.assertEqual(baseline.FETCH_TIMEOUT_S, 30)
        with mock.patch.object(baseline, "fetch_origin", return_value="sin red", create=True):
            code, out, err = CommandTests.run_cmd(self, "baseline", "--refresh",
                                                  cfg=cfg_with("warn"))
        self.assertEqual(code, 0)
        self.assertEqual(err, "Aviso: no pude hacer fetch de origin (sin red); uso la "
                              "referencia origin/develop que ya tenía.\n")


class ArtifactTests(BaselineBase):
    """S2: untracked files the checks leave are recorded and warned about; never a failure."""

    def leave_artifacts(self):
        write(self.script, "import os, sys\nos.makedirs('pkg.egg-info', exist_ok=True)\n"
                           "open('pkg.egg-info/x', 'w').write('x')\nsys.exit(0)\n")

    def test_artifacts_are_recorded_in_the_cache_and_the_result_stays_green(self):
        self.leave_artifacts()
        result = self.check()
        self.assertEqual(result["result"], "pass")
        self.assertEqual(result["artifacts"], ["pkg.egg-info/"])
        cached = json.loads(self.cache_file().read_text(encoding="utf-8"))
        self.assertEqual(cached["artifacts"], ["pkg.egg-info/"])
        self.assertEqual(self.check()["artifacts"], ["pkg.egg-info/"])  # cached read

    def test_warning_and_doctor_line_name_the_paths(self):
        self.leave_artifacts()
        result = self.check()
        self.assertEqual(baseline.warning(self.cfg, self.sha, result), (
            "Aviso: Los checks dejan archivos sin seguimiento: `pkg.egg-info/`. "
            "Agrégalos al .gitignore."))
        status, text = baseline.describe(self.root, cfg_with("warn"), jobs_dir=self.jobs_dir)
        self.assertEqual(status, "warn")
        self.assertIn("Los checks dejan archivos sin seguimiento: `pkg.egg-info/`. "
                      "Agrégalos al .gitignore.", text)

    def test_clean_checks_record_no_artifacts_and_no_warning(self):
        result = self.check()
        self.assertEqual(result["artifacts"], [])
        self.assertIsNone(baseline.warning(self.cfg, self.sha, result))
        self.assertEqual(baseline.describe(self.root, cfg_with("warn"),
                                           jobs_dir=self.jobs_dir)[0], "ok")

    def test_a_self_ignored_dir_is_not_reported(self):
        write(self.script, "import os, sys\nos.makedirs('.pytest_cache', exist_ok=True)\n"
                           "open('.pytest_cache/.gitignore', 'w').write('*\\n')\n"
                           "open('.pytest_cache/v', 'w').write('x')\nsys.exit(0)\n")
        result = self.check()
        self.assertEqual(result["result"], "pass")
        self.assertEqual(result["artifacts"], [])
        self.assertIsNone(baseline.warning(self.cfg, self.sha, result))

    def test_artifacts_text_ignores_a_non_list_value(self):
        for bad in ("pkg/", 5, {"a": 1}):
            self.assertIsNone(baseline.artifacts_text({"result": "pass", "artifacts": bad}))

    def test_an_older_cache_without_artifacts_does_not_warn(self):
        old = {"sha": self.sha, "result": "pass", "attempts": 1, "duration_s": 1.0}
        self.assertIsNone(baseline.warning(self.cfg, self.sha, old))


class DoctorLineTests(BaselineBase):
    def describe(self, mode="warn"):
        return baseline.describe(self.root, cfg_with(mode), jobs_dir=self.jobs_dir)

    def test_not_checked_green_red_and_off(self):
        sha7 = self.sha[:7]
        self.assertEqual(self.describe(), (
            "ok", f"gate.baseline: warn (origin/develop {sha7} sin chequear; corre atta "
                  "baseline)"))
        self.assertEqual(self.runs(), [], "doctor nunca corre los checks")
        self.check()
        self.assertEqual(self.describe("enforce"), (
            "ok", f"gate.baseline: enforce (origin/develop {sha7} en verde)"))
        self.set_plan(3, 3)
        self.check(refresh=True)
        self.assertEqual(self.describe(), (
            "warn", f"gate.baseline: warn (origin/develop {sha7} en rojo: falla `tests` "
                    "(exit 3))"))
        self.assertEqual(self.describe("off"), (
            "ok", "gate.baseline: off (Atta no chequea la base antes de trabajar)"))


class ConfigTests(unittest.TestCase):
    def test_default_is_warn_and_existing_configs_stay_valid(self):
        self.assertEqual(config.with_defaults({})["gate"], {"baseline": "warn"})
        cfg = config.with_defaults({"gate": {}})
        self.assertEqual(cfg["gate"], {"baseline": "warn"})

    def test_each_mode_is_accepted_and_others_are_rejected(self):
        for mode in ("off", "warn", "enforce"):
            self.assertEqual(config.with_defaults({"gate": {"baseline": mode}})["gate"],
                             {"baseline": mode})
        for bad, msg in (({"baseline": "siempre"},
                          "config.json: gate.baseline «siempre» no es válido "
                          "(usa: off, warn, enforce)."),
                         ({"baseline": True},
                          "config.json: gate.baseline «True» no es válido "
                          "(usa: off, warn, enforce)."),
                         ("warn", "config.json: gate debe ser un objeto.")):
            with self.assertRaises(config.ConfigError) as ctx:
                config.with_defaults({"gate": bad})
            self.assertEqual(str(ctx.exception), msg)

    def test_settings_lists_the_key_as_an_editable_enum_defaulting_to_warn(self):
        from atta.spine import settings_registry
        setting = settings_registry.find("gate.baseline")
        self.assertEqual((setting.type, setting.default, setting.choices, setting.editable),
                         ("enum", "warn", ("off", "warn", "enforce"), True))
        for word in ("off", "warn", "enforce", "base"):
            self.assertIn(word, setting.description)


if __name__ == "__main__":
    unittest.main()
