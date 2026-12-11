"""S6: the Filtro reads checks.json and the ast-grep rules from `origin/<integration_branch>`
(git show) when that ref exists, so a main checkout on another branch does not stop it. Without
the ref it reads the working tree as before (and still insists on the integration branch)."""

import subprocess
import unittest

import support  # noqa: F401
from test_gate import (GateFixture, AstGrepFixture, FAIL, OK, check, checks_json, git, write,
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
