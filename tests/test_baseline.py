"""H3: chequeo de la base (atta/spine/baseline.py) y su cableado en queue, start, status y doctor.

Git es real (FlowBase: clon con `origin` bare); los checks son scripts de Python que cuentan sus
corridas en un archivo y siguen un plan de códigos de salida, así se ve cuántas veces corrieron.
"""

import json
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from test_flow import FlowBase, JID, SHELL, PY, git, write

from atta.spine import baseline, cli, config, doctor, gate
from atta.spine.events import read_events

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


class RedBaseFlow(BaselineBase):
    """origin/develop is red: the check fails twice."""

    def setUp(self):
        super().setUp()
        self.set_plan(*[3] * 10)
        self.red = (f"la base origin/develop ({self.sha[:7]}) está en rojo: falla `tests` "
                    "(exit 3)")

    def job_ids(self):
        return self.store.list_ids()

    def test_warn_start_continues_with_a_warning_and_records_it_in_the_job(self):
        code, out, err = self.run_cmd("start", "12", cfg=cfg_with("warn"))
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertEqual(err, f"Aviso: {self.red}. El job sigue, pero sus rondas pueden "
                              "gastarse en un fallo que no es suyo.\n")
        self.assertEqual(self.job_ids(), [JID])
        self.assertEqual(self.job()["baseline"],
                         {"sha": self.sha, "result": "fail", "failed_check": "tests"})
        (event,) = [e for e in read_events(self.store.job_dir(JID)) if e["event"] == "baseline"]
        self.assertEqual((event["sha"], event["result"], event["attempts"], event["job"]),
                         (self.sha, "fail", 2, JID))

    def test_default_mode_is_warn(self):
        code, out, err = self.run_cmd("start", "12")  # self.cfg is with_defaults({})
        self.assertEqual((code, out), (0, f"{JID}\n"))
        self.assertTrue(err.startswith("Aviso: la base origin/develop"), err)

    def test_status_shows_a_line_for_a_job_on_a_red_base(self):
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
        self.assertEqual(sorted(p.name for p in self.jobs_dir.glob("*")),
                         [n for n in before if n != ".baseline"] + [".baseline"])

    def test_enforce_does_not_stop_jobs_already_in_progress(self):
        job = self.store.create(12, "Agregar exportación a CSV", None, self.cfg)
        self.set_job(job["id"], stage="build")
        code, out, err = self.run_cmd("queue", "--json", cfg=cfg_with("enforce"))
        (row,) = json.loads(out)
        self.assertEqual((code, err, row["action"], row["stage"]), (0, "", "resume", "build"))
        self.assertEqual(self.runs(), [], "sin filas new no se chequea la base")

    def test_the_second_start_reuses_the_cached_result(self):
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
