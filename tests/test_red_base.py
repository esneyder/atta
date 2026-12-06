"""P1 «RED contra la base»: con gate.red_base el Filtro exige que al menos uno de los tests que el
job agrega o cambia falle sobre la base. Git es real (GateFixture)."""

import json
import os
import unittest
from unittest import mock

import support  # noqa: F401
from test_gate import GateFixture, SHELL, OK, check, git, py, write

from atta.spine import baseline, config, events, gate

MSG = ("Los tests nuevos del job pasan también en la base ({sha7}): no prueban el cambio. Al "
       "menos uno de los tests que el job agrega o cambia tiene que fallar sin el cambio.")
SECTION = "RED contra la base"
# passes when src/fix.py exists, like a test that needs the change
NEEDS_FIX = py("import os, sys; sys.exit(0 if os.path.exists('src/fix.py') else 1)")


class RedBaseCase(GateFixture):
    mode = "enforce"

    def setUp(self):
        super().setUp()
        self.job = {"id": "12-job", "base_sha": self.base}
        self.cfg = self.config(self.mode)

    def config(self, mode, **gate_keys):
        return config.with_defaults({"gate": {"red_base": mode, **gate_keys}})

    def gate(self, cfg=None, job=None):
        return gate.run_gate(self.main, self.wt, job or self.job, self.round, base_ref=self.base,
                             config=cfg or self.cfg)

    def add_test(self, name="tests/test_new.py", text="x = 1\n", fix=False):
        write(self.wt / name, text)
        if fix:
            write(self.wt / "src" / "fix.py", "y = 1\n")
        self.commit_wt("test")

    def worktrees(self):
        return git(self.main, "worktree", "list", "--porcelain").count("worktree ")

    def job_events(self):
        return events.read_events(self.round.parent)

    def seed_base(self, checks, failing):
        cache = self.round.parent.parent / ".baseline"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{self.base}.json").write_text(json.dumps(
            {"sha": self.base, "result": "fail", "checks": checks, "failing": failing}),
            encoding="utf-8")


class RedBaseOutcomeTests(RedBaseCase, unittest.TestCase):
    def test_a_test_failing_on_the_base_passes_in_warn_and_enforce(self):
        self.set_checks([check("tests", NEEDS_FIX)])
        self.add_test(fix=True)
        for mode in ("warn", "enforce"):
            with self.subTest(mode=mode):
                res = self.gate(self.config(mode))
                self.assertEqual((res.passed, res.kind, res.red_base), (True, None, "red"))
                self.assertNotIn(SECTION, self.report())
                self.assertEqual(self.job_events()[-1]["red_base"], "red")

    def test_enforce_a_test_passing_on_the_base_fails_with_kind_code_and_the_message(self):
        self.add_test()
        before = self.worktrees()
        res = self.gate()
        self.assertEqual((res.passed, res.kind, res.red_base), (False, "code", "green_on_base"))
        lines = self.report().splitlines()
        self.assertEqual((lines[0], lines[2]), ("GATE: FAIL", "KIND: code"))
        msg = MSG.format(sha7=self.base[:7])
        self.assertEqual(self.section(SECTION).strip().splitlines()[-1], msg)
        self.assertEqual(res.summary, f"El Filtro no pasó: {msg[0].lower() + msg[1:]}")
        self.assertEqual(gate.report_kind(self.round / "checks.md"), "code")
        self.assertEqual(self.worktrees(), before)
        self.assertEqual(git(self.wt, "status", "--porcelain"), "")
        self.assertEqual(self.job_events()[-1]["red_base"], "green_on_base")

    def test_warn_a_test_passing_on_the_base_passes_with_a_notice_and_an_event_field(self):
        self.add_test()
        res = self.gate(self.config("warn"))
        self.assertEqual((res.passed, res.kind, res.red_base), (True, None, "green_on_base"))
        lines = self.report().splitlines()
        self.assertEqual(lines[0], "GATE: PASS")
        self.assertIn(MSG.format(sha7=self.base[:7]), self.section(SECTION))
        self.assertIn("gate.red_base: warn", self.section(SECTION))
        self.assertIn(f"Avisos en checks.md: {SECTION}", res.summary)
        self.assertEqual(self.job_events()[-1]["red_base"], "green_on_base")
        self.assertEqual(self.job_events()[-1]["event"], "gate")

    def test_the_default_is_warn(self):
        self.add_test()
        res = self.gate(config.with_defaults({}))
        self.assertEqual((res.passed, res.red_base), (True, "green_on_base"))

    def test_off_runs_nothing(self):
        self.add_test()
        with mock.patch.object(baseline, "_clean_worktree") as clean:
            res = self.gate(self.config("off"))
        self.assertEqual((res.passed, res.red_base, clean.call_count), (True, None, 0))
        self.assertNotIn(SECTION, self.report())
        self.assertEqual(self.job_events(), [])

    def test_a_job_without_test_files_is_skipped(self):
        with mock.patch.object(baseline, "_clean_worktree") as clean:
            res = self.gate()
        self.assertEqual((res.passed, res.red_base, clean.call_count), (True, "skipped", 0))
        self.assertEqual(self.job_events(), [])  # the event is only for a run that ran

    def test_a_pure_rename_of_a_test_is_not_a_new_test(self):
        write(self.main / "tests" / "test_old.py", "x\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "old test")
        git(self.wt, "merge", "-q", "--no-edit", "develop")
        git(self.wt, "mv", "tests/test_old.py", "tests/test_renamed.py")
        self.commit_wt("renombra")
        base = git(self.main, "rev-parse", "HEAD")
        with mock.patch.object(baseline, "_clean_worktree") as clean:
            res = gate.run_gate(self.main, self.wt, self.job, self.round, base_ref=base,
                                config=self.cfg)
        self.assertEqual((res.passed, res.red_base, clean.call_count), (True, "skipped", 0))

    def test_a_renamed_and_edited_test_counts(self):
        write(self.main / "tests" / "test_old.py", "a\nb\nc\nd\ne\nf\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "old test")
        git(self.wt, "merge", "-q", "--no-edit", "develop")
        git(self.wt, "mv", "tests/test_old.py", "tests/test_renamed.py")
        write(self.wt / "tests" / "test_renamed.py", "a\nb\nc\nd\ne\nf\ng\n")
        self.commit_wt("renombra y edita")
        base = git(self.main, "rev-parse", "HEAD")
        res = gate.run_gate(self.main, self.wt, self.job, self.round, base_ref=base,
                            config=self.cfg)
        self.assertEqual((res.passed, res.red_base), (False, "green_on_base"))

    def test_main_checks_failing_run_no_base_worktree(self):
        self.set_checks([check("tests", py("import sys; sys.exit(1)"))])
        self.add_test()
        with mock.patch.object(baseline, "_clean_worktree") as clean:
            res = self.gate()
        self.assertEqual((res.failed_check, res.red_base, clean.call_count), ("tests", None, 0))
        self.assertNotIn(SECTION, self.report())


class RedBaseConfigTests(unittest.TestCase):
    def test_red_base_is_optional_and_validated(self):
        cfg = config.with_defaults({})
        self.assertEqual(cfg["gate"], {"baseline": "warn"})  # absent means warn
        config.validate(cfg)
        for mode in ("off", "warn", "enforce"):
            config.validate(config.with_defaults({"gate": {"red_base": mode}}))
        with self.assertRaises(config.ConfigError) as ctx:
            config.validate(config.with_defaults({"gate": {"red_base": "si"}}))
        self.assertIn("gate.red_base «si» no es válido (usa: off, warn, enforce).",
                      str(ctx.exception))


class RedBaseFallbackTests(RedBaseCase, unittest.TestCase):
    def lint_red_on_base(self):
        # lint passes on the job (src/feature.py exists) and fails on the base
        lint = py("import os, sys; sys.exit(0 if os.path.exists('src/feature.py') else 1)")
        self.set_checks([check("lint", lint), check("tests", OK)])
        self.add_test()

    def test_a_check_already_red_on_the_base_does_not_count_as_red(self):
        self.lint_red_on_base()
        self.seed_base({"lint": "fail"}, ["lint"])
        res = self.gate()
        self.assertEqual((res.passed, res.red_base), (False, "green_on_base"))

    def test_without_the_base_cache_a_failing_check_counts(self):
        self.lint_red_on_base()
        res = self.gate()
        self.assertEqual((res.passed, res.red_base), (True, "red"))

    def test_a_check_that_cannot_launch_does_not_count_as_red(self):
        self.add_test()
        real = gate._run_check
        calls = []

        def broken(chk, wt, *a, **kw):
            if calls:  # the first call is the job's own run: the overlay run is the second
                raise gate.GateError("No se pudo lanzar el check «ok»: falta el comando.")
            calls.append(1)
            return real(chk, wt, *a, **kw)

        with mock.patch.object(gate, "_run_check", broken):
            res = self.gate()
        self.assertEqual((res.passed, res.red_base), (True, "skipped"))

    def test_every_check_runs_so_a_later_green_one_can_be_red(self):
        # `lint` is red on the base and listed; `tests` comes after it and is the one that fails
        lint = py("import sys; sys.exit(0)")
        self.set_checks([check("lint", lint), check("tests", NEEDS_FIX)])
        self.add_test(fix=True)
        self.seed_base({"lint": "fail"}, ["lint"])
        self.assertEqual(self.gate().red_base, "red")


    def test_no_check_green_on_the_base_is_skipped_not_green(self):
        self.set_checks([check("tests", NEEDS_FIX)])
        self.add_test(fix=True)
        self.seed_base({"tests": "fail"}, ["tests"])
        res = self.gate()
        self.assertEqual((res.passed, res.red_base), (True, "skipped"))
        self.assertFalse((self.round.parent.parent / ".red-base").exists())


class RedCommandTests(RedBaseCase, unittest.TestCase):
    def red_check(self, code, shell=SHELL, **extra):
        return {**check("tests", OK), "red": {"run": py(code), "shell": shell, **extra}}

    def test_the_red_command_receives_the_test_files_in_the_environment(self):
        out = (self.tmp / "seen.txt").as_posix()
        lst = (self.tmp / "seen-list.txt").as_posix()
        code = (f"import os, sys; open('{out}', 'w').write(os.environ['ATTA_TEST_FILES']); "
                f"open('{lst}', 'w').write(open(os.environ['ATTA_TEST_FILES_LIST']).read()); "
                "sys.exit(1)")
        self.set_checks([self.red_check(code)])
        self.add_test("tests/test_b.py")
        self.add_test("tests/test_a.py")
        write(self.wt / "src" / "app.py", "print('otro')\n")
        self.commit_wt("src")
        res = self.gate()
        self.assertEqual((res.passed, res.red_base), (True, "red"))
        self.assertEqual((self.tmp / "seen.txt").read_text(), "tests/test_a.py\ntests/test_b.py")
        self.assertEqual((self.tmp / "seen-list.txt").read_text(),
                         "tests/test_a.py\ntests/test_b.py\n")

    def test_paths_with_spaces_reach_the_red_command_whole(self):
        out = (self.tmp / "seen.txt").as_posix()
        self.set_checks([self.red_check(
            f"import os,sys; open('{out}','w',encoding='utf-8').write("
            "open(os.environ['ATTA_TEST_FILES_LIST'],encoding='utf-8').read()); sys.exit(1)")])
        self.add_test("tests/con espacio/test_ñ a.py")
        self.assertEqual(self.gate().red_base, "red")
        self.assertEqual((self.tmp / "seen.txt").read_text(encoding="utf-8"),
                         "tests/con espacio/test_ñ a.py\n")

    def test_a_red_timeout_leaves_no_worktree(self):
        self.set_checks([self.red_check("import time; time.sleep(30)", timeout_s=1)])
        self.add_test()
        before = self.worktrees()
        self.assertEqual(self.gate().red_base, "red")
        self.assertEqual(self.worktrees(), before)

    def test_a_red_command_missing_from_the_path_is_a_config_failure(self):
        self.set_checks([{**check("tests", OK),
                          "red": {"run": "atta-no-such-red-cmd tests", "shell": SHELL}}])
        self.add_test()
        res = self.gate()
        self.assertEqual((res.passed, res.kind), (False, "config"))
        msg = ("No se encontró el comando «atta-no-such-red-cmd» en el PATH de este equipo "
               "(check «tests (red)»). Instálalo o corrige atta/checks.json en el checkout "
               "principal.")
        self.assertIn(msg, self.report())
        self.assertEqual(gate.config_problems(self.main, self.cfg), [msg])

    def test_a_zero_exit_of_the_red_command_is_green_on_the_base(self):
        self.set_checks([self.red_check("import sys; sys.exit(0)")])
        self.add_test()
        res = self.gate()
        self.assertEqual((res.passed, res.red_base), (False, "green_on_base"))

    def test_the_red_command_runs_on_the_base_with_the_overlay(self):
        code = ("import os, sys; sys.exit(1 if os.path.exists('tests/test_new.py') "
                "and not os.path.exists('src/feature.py') else 0)")
        self.set_checks([self.red_check(code)])
        self.add_test()
        self.assertEqual(self.gate().red_base, "red")

    def test_the_red_command_replaces_the_fallback(self):
        # the plain check would fail on the base overlay, but the red command says green
        self.set_checks([{**check("tests", NEEDS_FIX),
                          "red": {"run": OK, "shell": SHELL}}])
        self.add_test(fix=True)
        self.assertEqual(self.gate().red_base, "green_on_base")

    def test_a_bad_red_entry_is_a_config_error(self):
        self.set_checks([{**check("tests", OK), "red": {"shell": SHELL}}])
        self.add_test()
        res = self.gate()
        self.assertEqual((res.passed, res.kind), (False, "config"))
        self.assertIn("checks[0].red.run", self.report())

    def test_the_red_key_is_parsed_with_its_own_timeout_and_shell(self):
        self.set_checks([{**check("tests", OK),
                          "red": {"run": "x", "shell": SHELL, "timeout_s": 7}}], timeout_s=30)
        red = gate.load_checks(self.main)["checks"][0]["red"]
        self.assertEqual((red["run"], red["timeout_s"]), ("x", 7))
        self.set_checks([check("tests", OK)])
        self.assertIsNone(gate.load_checks(self.main)["checks"][0].get("red"))


class RedBaseCacheTests(RedBaseCase, unittest.TestCase):
    def test_a_round_that_does_not_touch_tests_reuses_the_result(self):
        self.add_test()
        with mock.patch.object(baseline, "_clean_worktree", wraps=baseline._clean_worktree) as c:
            self.assertEqual(self.gate().red_base, "green_on_base")
            self.assertEqual(c.call_count, 1)
            write(self.wt / "src" / "other.py", "z = 1\n")  # a round without test changes
            self.commit_wt("src")
            self.assertEqual(self.gate().red_base, "green_on_base")
            self.assertEqual(c.call_count, 1)
            write(self.wt / "tests" / "test_new.py", "x = 2\n")  # a changed test reruns
            self.commit_wt("test")
            self.gate()
            self.assertEqual(c.call_count, 2)

    def test_a_changed_red_command_reruns(self):
        self.set_checks([{**check("tests", OK), "red": {"run": OK, "shell": SHELL}}])
        self.add_test()
        with mock.patch.object(baseline, "_clean_worktree", wraps=baseline._clean_worktree) as c:
            self.gate()
            self.set_checks([{**check("tests", OK), "red": {"run": FAIL_RED, "shell": SHELL}}])
            self.assertEqual(self.gate().red_base, "red")
            self.assertEqual(c.call_count, 2)


FAIL_RED = py("import sys; sys.exit(1)")


class RedBaseKeepsBugfixRedTests(RedBaseCase, unittest.TestCase):
    def test_bugfix_red_enforce_still_decides_bug_jobs_and_red_base_stays_out(self):
        cfg = self.config("enforce", bugfix_red="enforce")
        self.add_test()
        job = {**self.job, "labels": ["atta", "bug"]}
        res = self.gate(cfg, job)
        self.assertEqual((res.passed, res.kind, res.red_base), (False, "code", None))
        self.assertIn("no reproduce el bug", res.summary)
        self.assertNotIn(SECTION, self.report())

    def test_bug_without_tests_and_bugfix_red_off_is_skipped_as_today(self):
        job = {**self.job, "labels": ["atta", "bug"]}
        res = self.gate(job=job)
        self.assertEqual((res.passed, res.red_base), (True, "skipped"))


if __name__ == "__main__":
    unittest.main()
