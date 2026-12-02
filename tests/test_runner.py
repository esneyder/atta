import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import fallback, runner

FAKE = REPO_ROOT / "tests" / "fakeclaude" / "fakeclaude.py"


def ok_json(result="respuesta", **extra):
    data = {"type": "result", "subtype": "success", "is_error": False,
            "terminal_reason": "completed", "api_error_status": None, "result": result,
            "total_cost_usd": 0.01, "permission_denials": []}
    data.update(extra)
    return data


class RunnerBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.plan = self.tmp / "plan.json"
        self.root = self.tmp / "proj"
        self.root.mkdir()
        patcher = mock.patch.dict(os.environ, {"ATTA_CLAUDE": str(FAKE),
                                               "FAKECLAUDE_PLAN": str(self.plan)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_plan(self, default=None, **agents):
        plan = {"agents": agents}
        if default is not None:
            plan["default"] = default
        self.plan.write_text(json.dumps(plan), encoding="utf-8")

    def calls(self):
        path = Path(str(self.plan) + ".calls")
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def run_one(self, response, timeout_s=30):
        self.set_plan(default=response)
        return runner.run_agent(self.root, "atta-cortadora", "haiku", "haz", timeout_s)


class InvocationTests(RunnerBase):
    def test_exact_argv_and_cwd(self):  # S2
        self.run_one({"json": ok_json()})
        (call,) = self.calls()
        self.assertEqual(call["argv"], ["-p", "--agent", "atta-cortadora", "--model", "haiku",
                                        "--output-format", "json", "--permission-mode",
                                        "acceptEdits", "--no-session-persistence", "haz"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.root))
        self.assertFalse(call["stdin_is_tty"])

    def test_never_bare_and_no_other_permission_flags(self):  # S3
        self.run_one({"json": ok_json()})
        argv = self.calls()[0]["argv"]
        for banned in ("--bare", "--dangerously-skip-permissions", "--allowedTools",
                       "--max-budget-usd", "--fallback-model"):
            self.assertNotIn(banned, argv)

    def test_atta_claude_overrides_the_command(self):
        self.assertEqual(runner.command(), [sys.executable, str(FAKE)])
        with mock.patch.dict(os.environ, {"ATTA_CLAUDE": "/opt/claude"}):
            self.assertEqual(runner.command(), ["/opt/claude"])
        with mock.patch.dict(os.environ, {"ATTA_CLAUDE": " "}):
            self.assertEqual(runner.command(), ["claude"])

    def test_missing_claude_is_an_error(self):
        with mock.patch.dict(os.environ, {"ATTA_CLAUDE": str(self.tmp / "nope")}):
            res = runner.run_agent(self.root, "atta-x", "haiku", "p", 5)
        self.assertEqual(res.status, "error")
        self.assertIn("No se encontró claude", res.detail)


class ClassificationTests(RunnerBase):
    def test_ok_keeps_the_reply_cost_and_denials(self):
        res = self.run_one({"json": ok_json("hola\nmundo", total_cost_usd=0.5,
                                            permission_denials=[{"tool_name": "Bash"}])})
        self.assertEqual((res.status, res.reason, res.reply, res.returncode, res.cost_usd),
                         ("ok", None, "hola\nmundo", 0, 0.5))
        self.assertEqual(res.permission_denials, ({"tool_name": "Bash"},))

    def test_model_failed_by_status(self):
        for status, reason in ((429, "rate-limit"), (402, "quota"), (500, "network"),
                               (503, "network"), (529, "network")):
            with self.subTest(status=status):
                res = self.run_one({"exit": 1, "json": ok_json(
                    "boom", is_error=True, terminal_reason="api_error",
                    api_error_status=status)})
                self.assertEqual((res.status, res.reason), ("model-failed", reason))

    def test_model_failed_by_wording_without_status(self):
        for text, reason in (("You have hit your usage limit", "quota"),
                             ("Your credit balance is too low", "quota"),
                             ("Rate limit reached", "rate-limit"),
                             ("Too many requests", "rate-limit"),
                             ("Connection error: ECONNRESET", "network"),
                             ("API Error: request timed out", "network"),
                             ("Overloaded", "network")):
            with self.subTest(text=text):
                res = self.run_one({"exit": 1, "json": ok_json(
                    text, is_error=True, terminal_reason="api_error")})
                self.assertEqual((res.status, res.reason), ("model-failed", reason))

    def test_api_error_without_status_or_wording_is_network(self):
        res = self.run_one({"exit": 1, "json": ok_json(
            "???", is_error=True, terminal_reason="api_error")})
        self.assertEqual((res.status, res.reason), ("model-failed", "network"))

    def test_reasons_are_the_ones_model_failed_accepts(self):
        seen = set()
        for status in (429, 402, 500):
            seen.add(self.run_one({"exit": 1, "json": ok_json(
                "x", is_error=True, terminal_reason="api_error",
                api_error_status=status)}).reason)
        self.assertTrue(seen <= set(fallback.REASONS))

    def test_other_api_errors_are_not_model_failures(self):  # S4: never for other errors
        for status in (404, 400, 401, 403):
            with self.subTest(status=status):
                res = self.run_one({"exit": 1, "json": ok_json(
                    "There's an issue with the selected model; rate limit connection quota",
                    is_error=True, terminal_reason="api_error", api_error_status=status)})
                self.assertEqual((res.status, res.reason), ("error", None))
                self.assertIn("selected model", res.detail)

    def test_wording_in_a_successful_reply_is_not_a_failure(self):
        res = self.run_one({"json": ok_json("el rate limit y la cuota quota network")})
        self.assertEqual(res.status, "ok")

    def test_guard_deny_by_signature(self):
        denial = {"tool_name": "Bash", "tool_input": {"command": "echo x > atta/config.json"},
                  "message": "Atta no deja escribir en la ruta protegida. — «Atta»"}
        res = self.run_one({"json": ok_json("no pude", permission_denials=[denial])})
        self.assertEqual(res.status, "guard-deny")
        self.assertEqual(res.reply, "no pude")
        self.assertEqual(res.permission_denials, (denial,))

    def test_denial_without_signature_is_not_a_guard_deny(self):
        res = self.run_one({"json": ok_json(permission_denials=[
            {"tool_name": "Bash", "tool_input": {"command": "touch x"}}])})
        self.assertEqual(res.status, "ok")

    def test_timeout(self):
        start = time.monotonic()
        res = self.run_one({"delay": 20, "json": ok_json()}, timeout_s=1)
        self.assertEqual(res.status, "timeout")
        self.assertLess(time.monotonic() - start, 15)

    def test_missing_agent_is_an_error(self):
        self.set_plan(default=None)
        res = runner.run_agent(self.root, "atta-nope", "haiku", "p", 30)
        self.assertEqual((res.status, res.returncode), ("error", 1))
        self.assertIn("not found", res.detail)

    def test_malformed_and_empty_json_are_errors(self):
        for stdout in ("no es json", "", "[1, 2]"):
            with self.subTest(stdout=stdout):
                res = self.run_one({"stdout": stdout})
                self.assertEqual(res.status, "error")

    def test_nonzero_exit_with_clean_json_is_an_error(self):
        res = self.run_one({"exit": 3, "stderr": "kaboom", "json": ok_json("x")})
        self.assertEqual((res.status, res.returncode), ("error", 3))

    def test_is_error_without_model_failure_is_an_error(self):
        res = self.run_one({"json": ok_json("se rompió", is_error=True)})
        self.assertEqual((res.status, res.detail), ("error", "se rompió"))

    def test_statuses_are_a_closed_set(self):
        self.assertEqual(runner.STATUSES,
                         ("ok", "model-failed", "guard-deny", "timeout", "error"))


class GroupTests(RunnerBase):
    def test_results_in_order_and_in_parallel(self):
        self.set_plan(**{"atta-a": {"delay": 2, "json": ok_json("A")},
                         "atta-b": {"json": ok_json("B")},
                         "atta-c": {"delay": 2, "exit": 1, "json": ok_json(
                             "C", is_error=True, terminal_reason="api_error",
                             api_error_status=429)}})
        start = time.monotonic()
        results = runner.run_group(
            self.root, [("atta-a", "haiku", "pa"), ("atta-b", "sonnet", "pb"),
                        ("atta-c", "opus", "pc")], 30)
        self.assertEqual([(r.agent, r.status, r.reply) for r in results],
                         [("atta-a", "ok", "A"), ("atta-b", "ok", "B"),
                          ("atta-c", "model-failed", "C")])
        self.assertEqual(results[2].reason, "rate-limit")
        self.assertLess(time.monotonic() - start, 3.9)  # two 2 s runs overlapped
        models = {c["argv"][c["argv"].index("--agent") + 1]: c["argv"][c["argv"].index("--model") + 1]
                  for c in self.calls()}
        self.assertEqual(models, {"atta-a": "haiku", "atta-b": "sonnet", "atta-c": "opus"})

    def test_empty_group(self):
        self.assertEqual(runner.run_group(self.root, [], 5), [])


if __name__ == "__main__":
    unittest.main()
