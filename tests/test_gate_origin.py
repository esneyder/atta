"""S6: the Filtro reads checks.json and the ast-grep rules from `origin/<integration_branch>`
(git show) when that ref exists, so a main checkout on another branch does not stop it. Without
the ref it reads the working tree as before (and still insists on the integration branch)."""

import subprocess
import unittest
from unittest import mock

import support  # noqa: F401
from test_gate import (GateFixture, AstGrepFixture, FAIL, OK, check, checks_json, git, py, write,
                       BRANCH_MSG, RULE)

from atta.spine import baseline, fresh, gate
from atta.spine.events import read_events  # noqa: F401


class OriginFixture:
    def add_origin(self):
        origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True,
                       capture_output=True)
        git(self.main, "remote", "add", "origin", str(origin))
        git(self.main, "push", "-q", "origin", "develop")
        git(self.main, "fetch", "-q", "origin")

    def publish(self, path, text):
        """Commit `path` on develop and push it, leaving the working tree where it was."""
        current = git(self.main, "rev-parse", "--abbrev-ref", "HEAD")
        git(self.main, "checkout", "-q", "develop")
        write(self.main / path, text)
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", f"publica {path}")
        git(self.main, "push", "-q", "origin", "develop")
        git(self.main, "fetch", "-q", "origin")
        if current != "develop":
            git(self.main, "checkout", "-q", current)

    def off_develop(self, checks):
        """The main checkout on `ci/x` with its own (committed) checks.json."""
        git(self.main, "checkout", "-q", "-b", "ci/x")
        write(self.main / "atta" / "checks.json", checks_json(checks))
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "ci")


class ChecksFromOriginTests(OriginFixture, GateFixture, unittest.TestCase):
    def test_a_main_checkout_on_another_branch_does_not_stop_the_gate(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("desde-origin", OK)]))
        self.off_develop([check("desde-el-arbol", FAIL)])
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertIsNone(result.kind)
        self.assertIn("`desde-origin`", self.report())
        self.assertNotIn("desde-el-arbol", self.report())
        self.assertNotIn("Configuración", self.report())
        self.assertEqual(gate.config_problems(self.main, self.cfg), [])

    def test_a_failing_check_of_origin_fails_even_if_the_working_tree_is_green(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("rojo", FAIL)]))
        self.off_develop([check("verde", OK)])
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind, result.failed_check), (False, "code", "rojo"))

    def test_a_checks_json_missing_from_origin_falls_back_to_the_working_tree(self):
        self.add_origin()
        git(self.main, "checkout", "-q", "develop")
        git(self.main, "rm", "-q", "atta/checks.json")
        git(self.main, "commit", "-q", "-m", "sin checks")
        git(self.main, "push", "-q", "origin", "develop")
        git(self.main, "fetch", "-q", "origin")
        write(self.main / "atta" / "checks.json", checks_json([check("local", OK)]))
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertIn("`local`", self.report())

    def test_load_checks_and_config_hash_take_the_branch(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("desde-origin", OK)]))
        self.off_develop([check("local", OK)])
        self.assertEqual([c["name"] for c in gate.load_checks(self.main, "develop")["checks"]],
                         ["desde-origin"])
        self.assertEqual([c["name"] for c in gate.load_checks(self.main)["checks"]], ["local"])
        h1 = gate.config_hash(self.main, "develop")
        write(self.main / "atta" / "checks.json", checks_json([check("otro", OK)]))
        git(self.main, "commit", "-q", "-am", "otro")
        self.assertEqual(gate.config_hash(self.main, "develop"), h1)  # the tree does not count
        self.publish("atta/checks.json", checks_json([check("nuevo", OK)]))
        self.assertNotEqual(gate.config_hash(self.main, "develop"), h1)

    def drop_checks_from_origin(self):
        git(self.main, "rm", "-q", "atta/checks.json")
        git(self.main, "commit", "-q", "-m", "sin checks")
        git(self.main, "push", "-q", "origin", "develop")
        git(self.main, "fetch", "-q", "origin")

    def test_origin_without_checks_json_is_a_config_problem_not_the_working_tree(self):
        """B2: with the ref in use nothing is copied from the working tree of another branch."""
        self.add_origin()
        self.drop_checks_from_origin()
        marker = "import pathlib; pathlib.Path('permisivo-corrio.txt').write_text('x')"
        self.off_develop([check("permisivo", py(marker))])
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind), (False, "config"))
        self.assertFalse((self.wt / "permisivo-corrio.txt").exists())
        text = self.section("Configuración")
        self.assertIn("atta/checks.json", text)
        self.assertIn("origin/develop", text)
        self.assertNotIn("permisivo", self.report())

    def test_a_git_error_reading_the_ref_is_a_config_problem_not_a_fallback(self):
        """B2: «absent in the ref» and «git failed or timed out» are different, and neither reads
        the working tree."""
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("desde-origin", OK)]))
        self.off_develop([check("desde-el-arbol", OK)])
        real = gate._git_quick

        def flaky(cwd, *args):
            return None if args and args[0] in ("ls-tree", "show") else real(cwd, *args)

        with mock.patch.object(gate, "_git_quick", flaky):
            result = self.run_gate()
        self.assertEqual((result.passed, result.kind), (False, "config"))
        self.assertIn("origin/develop", self.section("Configuración"))
        self.assertNotIn("desde-el-arbol", self.report())

    def test_the_branch_hint_stays_with_the_ref_problem(self):
        self.add_origin()
        self.drop_checks_from_origin()
        self.off_develop([check("local", OK)])
        self.run_gate()
        self.assertIn("El checkout principal está en «ci/x»", self.section("Configuración"))

    def test_a_job_worktree_cannot_move_the_config_ref_the_gate_reads(self):
        """A8: `git update-ref refs/remotes/origin/develop <lax commit>` from the job worktree
        shares the ref; the gate reads the sha the conductor pinned after its fetch."""
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("estricto", FAIL)]))
        self.off_develop([check("laxo", OK)])
        jobs_dir = self.round.parent.parent
        self.assertIsNotNone(gate.record_config_pin(jobs_dir, self.main, "develop"))
        lax = git(self.main, "rev-parse", "HEAD")
        git(self.wt, "update-ref", "refs/remotes/origin/develop", lax)
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind, result.failed_check),
                         (False, "code", "estricto"))
        self.assertNotIn("`laxo`", self.report())

    def test_the_pin_follows_the_conductors_next_fetch(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("uno", FAIL)]))
        self.off_develop([check("local", OK)])
        jobs_dir = self.round.parent.parent
        gate.record_config_pin(jobs_dir, self.main, "develop")
        self.publish("atta/checks.json", checks_json([check("dos", OK)]))
        self.assertEqual(self.run_gate().failed_check, "uno")  # not fetched by the conductor yet
        gate.record_config_pin(jobs_dir, self.main, "develop")
        self.assertTrue(self.run_gate().passed)

    # ---- T12: B3 (the pin follows the conductor pass off-branch) and A8 (source and fail-closed)

    def pin_file(self):
        return gate._pin_file(self.round.parent.parent, "develop")

    def setup_strict_origin_lax_checkout(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("estricto", FAIL)]))
        self.off_develop([check("laxo", OK)])
        return self.round.parent.parent

    def test_a_manual_fetch_or_conductor_pass_off_branch_refreshes_the_pinned_config(self):
        """B3: fetch does not touch the working tree, so the conductor pass off-branch still
        fetches and re-pins; the branch problem is reported as before."""
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("viejo", FAIL)]))
        self.off_develop([check("local", OK)])
        jobs_dir = self.round.parent.parent
        self.assertIsNotNone(gate.record_config_pin(jobs_dir, self.main, "develop"))
        self.assertEqual(self.run_gate().failed_check, "viejo")
        self.publish("atta/checks.json", checks_json([check("nuevo", OK)]))
        result = fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
        self.assertEqual((result["ok"], result["kind"]), (False, "branch"))
        self.assertIn("ci/x", result["message"])
        self.assertEqual(gate._read_pin(jobs_dir, "develop"),
                         git(self.main, "rev-parse", "refs/remotes/origin/develop"))
        self.assertTrue(self.run_gate().passed)

    def test_the_conductor_pass_off_branch_fetches_new_commits_before_pinning(self):
        self.add_origin()
        self.off_develop([check("local", OK)])
        jobs_dir = self.round.parent.parent
        other = self.tmp / "otro"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(self.tmp / "origin.git"), str(other)],
                       check=True, capture_output=True)
        write(other / "atta" / "checks.json", checks_json([check("nuevo", OK)]))
        git(other, "add", "-A")
        git(other, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "n")
        git(other, "push", "-q", "origin", "develop")
        pushed = git(other, "rev-parse", "HEAD")
        fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
        self.assertEqual(gate._read_pin(jobs_dir, "develop"), pushed)

    def test_the_gate_messages_name_a_remedy_that_refreshes_the_pin(self):
        self.add_origin()
        self.drop_checks_from_origin()
        self.off_develop([check("local", OK)])
        with self.assertRaises(gate.GateError) as caught:
            gate.load_checks(self.main, "develop", self.round.parent.parent)
        self.assertIn("atta baseline --refresh", str(caught.exception))
        self.assertNotIn("git fetch origin", str(caught.exception))
        real = gate._git_quick
        with mock.patch.object(gate, "_git_quick",
                               lambda cwd, *a: None if a and a[0] == "ls-tree" else real(cwd, *a)):
            with self.assertRaises(gate.GateError) as caught:
                gate.load_checks(self.main, "develop", self.round.parent.parent)
        self.assertIn("atta baseline --refresh", str(caught.exception))
        self.assertNotIn("git fetch origin", str(caught.exception))

    def test_the_pin_comes_from_the_remote_not_from_the_shared_local_ref(self):
        jobs_dir = self.setup_strict_origin_lax_checkout()
        remote = git(self.main, "ls-remote", "origin", "refs/heads/develop").split()[0]
        lax = git(self.main, "rev-parse", "HEAD")
        git(self.wt, "update-ref", "refs/remotes/origin/develop", lax)  # a job moves the ref
        self.assertEqual(gate.record_config_pin(jobs_dir, self.main, "develop"), remote)
        self.assertEqual(gate._read_pin(jobs_dir, "develop"), remote)

    def test_the_pin_fetches_an_object_the_local_clone_does_not_have_yet(self):
        self.add_origin()
        other = self.tmp / "otro"
        subprocess.run(["git", "clone", "-q", "-b", "develop", str(self.tmp / "origin.git"), str(other)],
                       check=True, capture_output=True)
        write(other / "nuevo.txt", "x")
        git(other, "add", "-A")
        git(other, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "n")
        git(other, "push", "-q", "origin", "develop")
        pushed = git(other, "rev-parse", "HEAD")
        jobs_dir = self.round.parent.parent
        self.assertEqual(gate.record_config_pin(jobs_dir, self.main, "develop"), pushed)
        subprocess.run(["git", "-C", str(self.main), "cat-file", "-e", f"{pushed}^{{commit}}"],
                       check=True)

    def test_a_gate_off_branch_without_a_pin_pins_the_remote_on_the_spot(self):
        jobs_dir = self.setup_strict_origin_lax_checkout()
        lax = git(self.main, "rev-parse", "HEAD")
        git(self.wt, "update-ref", "refs/remotes/origin/develop", lax)  # no pin to protect it
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind, result.failed_check),
                         (False, "code", "estricto"))
        self.assertEqual(gate._read_pin(jobs_dir, "develop"),
                         git(self.main, "ls-remote", "origin", "refs/heads/develop").split()[0])

    def test_off_branch_without_a_pin_and_without_a_reachable_origin_is_a_config_stop(self):
        self.setup_strict_origin_lax_checkout()
        git(self.main, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind), (False, "config"))
        self.assertNotIn("`laxo`", self.report())

    def test_an_unreadable_pin_is_a_config_stop_not_the_shared_ref(self):
        """A8: an existing pin that is not a full lowercase sha never falls back to the ref."""
        jobs_dir = self.setup_strict_origin_lax_checkout()
        gate.record_config_pin(jobs_dir, self.main, "develop")
        lax = git(self.main, "rev-parse", "HEAD")
        git(self.wt, "update-ref", "refs/remotes/origin/develop", lax)
        good = git(self.main, "ls-remote", "origin", "refs/heads/develop").split()[0]
        for body in ("garbage\n", "", "abc123\n", good.upper() + "\n",
                     "refs/remotes/origin/develop\n", good[:39] + "\n"):
            with self.subTest(body=body):
                self.pin_file().write_text(body, encoding="utf-8")
                result = self.run_gate()
                self.assertEqual((result.passed, result.kind), (False, "config"))
                self.assertIn("pin", self.section("Configuración").lower())
                self.assertNotIn("`laxo`", self.report())
        self.assertTrue(gate.config_problems(self.main, self.cfg, jobs_dir))

    def test_pin_to_a_missing_object_is_a_config_stop(self):
        jobs_dir = self.setup_strict_origin_lax_checkout()
        gate.record_config_pin(jobs_dir, self.main, "develop")
        self.pin_file().write_text("0123456789abcdef0123456789abcdef01234567\n", encoding="utf-8")
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind), (False, "config"))
        self.assertNotIn("`laxo`", self.report())

    def test_on_the_branch_the_working_tree_is_read_and_the_pin_is_ignored(self):
        """PRESERVE: unchanged on-branch path (even with a broken pin file)."""
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("origen", FAIL)]))
        write(self.main / "atta" / "checks.json", checks_json([check("arbol", OK)]))
        jobs_dir = self.round.parent.parent
        self.pin_file().parent.mkdir(parents=True, exist_ok=True)
        self.pin_file().write_text("garbage\n", encoding="utf-8")
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertIn("`arbol`", self.report())
        self.assertIsNone(gate.config_ref(self.main, "develop", jobs_dir))

    # ---- T13 (L16): more invalid pins, on-branch without network, detached HEAD, A-6/A-8/A-10

    def test_more_invalid_pins_are_config_stops(self):
        jobs_dir = self.setup_strict_origin_lax_checkout()
        gate.record_config_pin(jobs_dir, self.main, "develop")
        good = git(self.main, "ls-remote", "origin", "refs/heads/develop").split()[0]
        tree = git(self.main, "rev-parse", f"{good}^{{tree}}")
        for label, body in (("bom", "\ufeff" + good + "\n"), ("dos líneas", good + "\n" + good + "\n"),
                            ("árbol", tree + "\n"), ("sha y texto", good + " extra\n")):
            with self.subTest(label=label):
                self.pin_file().write_text(body, encoding="utf-8")
                result = self.run_gate()
                self.assertEqual((result.passed, result.kind), (False, "config"))
                self.assertNotIn("`laxo`", self.report())

    def test_on_the_branch_the_gate_needs_no_network_and_writes_no_pin(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("origen", FAIL)]))
        write(self.main / "atta" / "checks.json", checks_json([check("arbol", OK)]))
        git(self.main, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        calls = []
        real = subprocess.run

        def spy(cmd, *a, **kw):
            # the pin's calls; the read-only freshness report (`ls-remote --heads`) is separate
            if isinstance(cmd, list) and (("ls-remote" in cmd and "--heads" not in cmd)
                                          or "fetch" in cmd):
                calls.append(cmd)
            return real(cmd, *a, **kw)

        with mock.patch.object(gate.subprocess, "run", spy):
            result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertEqual(calls, [])
        self.assertFalse(self.pin_file().exists())

    def test_the_conductor_pass_on_a_detached_head_repins(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("viejo", FAIL)]))
        self.off_develop([check("local", OK)])
        git(self.main, "checkout", "-q", "--detach")
        jobs_dir = self.round.parent.parent
        gate.record_config_pin(jobs_dir, self.main, "develop")
        self.publish("atta/checks.json", checks_json([check("nuevo", OK)]))
        git(self.main, "checkout", "-q", "--detach", "ci/x")  # publish() returned to develop
        result = fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
        self.assertEqual((result["ok"], result["kind"]), (False, "branch"))
        self.assertIn("HEAD suelto", result["message"])
        self.assertEqual(gate._read_pin(jobs_dir, "develop"),
                         git(self.main, "ls-remote", "origin", "refs/heads/develop").split()[0])

    def test_a_failed_repin_in_the_conductor_pass_is_reported_not_ignored(self):
        """A-6: the old pin stays and the Filtro judges by it; the conductor says so once."""
        self.add_origin()
        jobs_dir = self.round.parent.parent
        with mock.patch.object(gate, "_remote_branch_sha", return_value=(None, "origin caído")):
            first = fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
            again = fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
        self.assertIn("origin caído", first["pin_warning"])
        line = fresh.announce(first, None)
        self.assertIn("origin caído", line)
        self.assertIn("pin", line)
        self.assertIsNone(fresh.announce(again, first))  # the same warning is logged once
        ok = fresh.refresh_main(self.main, self.cfg, jobs_dir=jobs_dir)
        self.assertNotIn("pin_warning", ok)
        self.assertIsNone(fresh.announce(ok, first))

    def test_the_gate_asks_origin_once_when_it_cannot_pin(self):
        """A-8: no pin and no reachable origin: one ls-remote per call, not two."""
        self.setup_strict_origin_lax_checkout()
        git(self.main, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        calls = []
        real = subprocess.run

        def spy(cmd, *a, **kw):
            if isinstance(cmd, list) and "ls-remote" in cmd:
                calls.append(cmd)
            return real(cmd, *a, **kw)

        with mock.patch.object(gate.subprocess, "run", spy):
            with self.assertRaises(gate.GateError):
                gate.config_ref(self.main, "develop", self.round.parent.parent)
        self.assertEqual(len(calls), 1)

    def test_the_failure_reason_shows_the_informative_stderr_not_the_last_boilerplate_line(self):
        """A-10."""
        self.setup_strict_origin_lax_checkout()
        git(self.main, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        with self.assertRaises(gate.GateError) as caught:
            gate.config_ref(self.main, "develop", self.round.parent.parent)
        text = str(caught.exception)
        self.assertIn("no-existe.git", text)
        self.assertIn("does not appear to be a git repository", text)
        self.assertNotIn("(and the repository exists.)", text)
        _sha, why = gate._remote_branch_sha(self.main, "develop")
        self.assertNotEqual(why.strip(), "and the repository exists.")

    def test_stderr_summary_joins_short_informative_lines(self):
        raw = (b"ssh: Could not resolve hostname evil\nfatal: Could not read from remote "
               b"repository.\n\nPlease make sure you have the correct access rights\n"
               b"and the repository exists.\n")
        self.assertEqual(gate._stderr_summary(raw, "x"),
                         "ssh: Could not resolve hostname evil | fatal: Could not read from "
                         "remote repository.")
        self.assertEqual(gate._stderr_summary(b"", "por defecto"), "por defecto")
        self.assertLessEqual(len(gate._stderr_summary(b"a" * 1000, "x")), 240)

    def test_config_problems_does_not_repeat_the_ref_failure_line(self):
        self.add_origin()
        self.publish("atta/checks.json", checks_json([check("desde-origin", OK)]))
        self.off_develop([check("local", OK)])
        real = gate._git_quick
        with mock.patch.object(gate, "_git_quick",
                               lambda cwd, *a: None if a and a[0] in ("ls-tree", "show")
                               else real(cwd, *a)):
            problems = gate.config_problems(self.main, self.cfg, self.round.parent.parent)
        self.assertTrue(problems)
        self.assertEqual(len(problems), len(set(problems)), problems)

    def test_without_origin_the_old_behaviour_stays(self):
        git(self.main, "checkout", "-q", "-b", "main")
        result = self.run_gate()
        self.assertEqual((result.passed, result.kind), (False, "config"))
        self.assertIn(f"- {BRANCH_MSG}", self.section("Configuración"))

    def test_main_branch_problem_still_reports_for_other_callers(self):
        self.add_origin()
        git(self.main, "checkout", "-q", "-b", "main")
        self.assertIn("El checkout principal está en «main»", gate.main_branch_problem(self.main, "develop"))


class RulesFromOriginTests(OriginFixture, AstGrepFixture, unittest.TestCase):
    def test_the_rules_of_origin_run_even_if_the_checkout_is_on_a_branch_without_them(self):
        self.add_origin()
        self.publish("sgconfig.yml", "ruleDirs:\n  - rules\n")
        self.publish("rules/no-print.yml", RULE)
        git(self.main, "checkout", "-q", "-b", "ci/x")
        git(self.main, "rm", "-q", "-r", "sgconfig.yml", "rules")
        git(self.main, "commit", "-q", "-m", "sin reglas")
        write(self.wt / "src" / "feature.py", "print('x')\n")
        self.commit_wt()
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        calls = self.sg_calls()
        self.assertTrue(calls, "ast-grep should have scanned with the rules of origin")
        self.assertNotIn("Salteado", self.section("ast-grep"))

    def test_rules_only_in_the_working_tree_still_run_when_origin_has_none(self):
        self.add_origin()
        self.add_rules()
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertTrue(self.sg_calls())

    def test_rules_of_the_working_tree_of_another_branch_are_never_copied(self):
        """B2: origin has no sgconfig.yml; the ci/x checkout does. Nothing runs from the tree."""
        self.add_origin()
        git(self.main, "checkout", "-q", "-b", "ci/x")
        self.add_rules()
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "reglas locales")
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertEqual(self.sg_calls(), [])

    def test_config_problems_judge_the_rules_of_origin(self):
        from unittest import mock
        self.add_origin()
        self.publish("sgconfig.yml", "ruleDirs:\n  - rules\n")
        self.publish("rules/no-print.yml", RULE)
        git(self.main, "checkout", "-q", "-b", "ci/x")
        git(self.main, "rm", "-q", "-r", "sgconfig.yml", "rules")
        git(self.main, "commit", "-q", "-m", "sin reglas")
        with mock.patch.object(gate, "ast_grep_binary", return_value=None):
            problems = gate.config_problems(self.main, self.cfg)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("ast-grep", problems[0])


if __name__ == "__main__":
    unittest.main()
