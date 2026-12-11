"""S6: the Filtro reads checks.json and the ast-grep rules from `origin/<integration_branch>`
(git show) when that ref exists, so a main checkout on another branch does not stop it. Without
the ref it reads the working tree as before (and still insists on the integration branch)."""

import subprocess
import unittest
from unittest import mock

import support  # noqa: F401
from test_gate import (GateFixture, AstGrepFixture, FAIL, OK, check, checks_json, git, py, write,
                       BRANCH_MSG, RULE)

from atta.spine import baseline, gate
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
