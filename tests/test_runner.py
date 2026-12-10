import json
import os
import subprocess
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


DENIAL = {"tool_name": "Bash", "tool_use_id": "t", "tool_input": {"command": "touch x"}}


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
    def write_agent(self, name, tools):
        agents = self.root / ".claude" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        (agents / f"{name}.md").write_text(
            f"---\nname: {name}\ndescription: d\ntools: {tools}\nmodel: haiku\n---\n\nBody.\n",
            encoding="utf-8")

    def test_agent_declaring_bash_may_run_commands_without_prompts(self):  # S3
        self.write_agent("atta-cortadora", "Read, Grep, Glob, Edit, Write, Bash")
        self.run_one({"json": ok_json()})
        (call,) = self.calls()
        self.assertEqual(call["argv"], ["-p", "--agent", "atta-cortadora", "--model", "haiku",
                                        "--allowedTools", "Bash",
                                        "--output-format", "json", "--permission-mode",
                                        "acceptEdits", "--no-session-persistence", "haz"])

    def test_agent_without_bash_gets_no_allowed_tools(self):  # S3
        self.write_agent("atta-cortadora", "Read, Grep, Glob, Write")
        self.run_one({"json": ok_json()})
        (call,) = self.calls()
        self.assertNotIn("--allowedTools", call["argv"])

    def test_bash_only_from_the_tools_line_of_the_frontmatter(self):  # S3
        agents = self.root / ".claude" / "agents"
        agents.mkdir(parents=True)
        (agents / "atta-cortadora.md").write_text(
            "---\nname: atta-cortadora\ntools: Read, Write\n---\n\nNever run Bash here.\n",
            encoding="utf-8")
        self.run_one({"json": ok_json()})
        self.assertNotIn("--allowedTools", self.calls()[0]["argv"])

    def test_declares_bash_never_reads_outside_the_agents_folder(self):  # S3
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "evil.md").write_text("---\ntools: Bash\n---\n",
                                                       encoding="utf-8")
        for name in ("../evil", "atta-x/../../evil", "", "ATTA X"):
            with self.subTest(name=name):
                self.assertFalse(runner.declares_bash(self.root, name))

    def test_bash_must_be_an_exact_token_of_the_tools_line(self):  # S3
        for tools in ("Read, Bashful", "NotBash, Read", "bash", "Bash(git:*)", "Read Bash",
                      "Bash2, Read", "Read, Write # Bash"):
            with self.subTest(tools=tools):
                self.write_agent("atta-cortadora", tools)
                self.assertFalse(runner.declares_bash(self.root, "atta-cortadora"))
        for tools in ("Bash", "Bash,Read", "  Read ,  Bash  ", "Read, Bash, Write"):
            with self.subTest(tools=tools):
                self.write_agent("atta-cortadora", tools)
                self.assertTrue(runner.declares_bash(self.root, "atta-cortadora"))

    def test_odd_agent_files_never_declare_bash(self):  # S3
        agents = self.root / ".claude" / "agents"
        agents.mkdir(parents=True)
        path = agents / "atta-cortadora.md"
        cases = {"not utf-8": b"---\ntools: Bash\n---\n\xff\xfe",
                 "empty": b"",
                 "no front matter": b"tools: Bash\n",
                 "front matter never closed, tools in body": b"---\nname: x\n---\ntools: Bash\n"}
        for label, data in cases.items():
            with self.subTest(label=label):
                path.write_bytes(data)
                self.assertFalse(runner.declares_bash(self.root, "atta-cortadora"))
        path.unlink()
        path.mkdir()                                    # a directory where the file should be
        self.assertFalse(runner.declares_bash(self.root, "atta-cortadora"))
        path.rmdir()
        self.assertFalse(runner.declares_bash(self.root, "atta-cortadora"))   # missing

    def test_the_prompt_is_never_swallowed_by_allowed_tools(self):  # S3
        self.write_agent("atta-cortadora", "Read, Bash")
        for prompt in ("haz", "-x", "Bash", "--output-format json"):
            with self.subTest(prompt=prompt):
                argv = runner.build_argv("atta-cortadora", "haiku", prompt, bash=True)
                i = argv.index("--allowedTools")
                self.assertEqual(argv[i + 1], "Bash")
                self.assertTrue(argv[i + 2].startswith("--"), argv)   # the list ends at a flag
                self.assertEqual(argv[-1].strip(), prompt)
                self.assertEqual(argv.count("--allowedTools"), 1)
        self.run_one({"json": ok_json()})
        self.assertEqual(self.calls()[-1]["argv"][-1], "haz")

    def test_exact_argv_and_cwd(self):  # S2
        self.run_one({"json": ok_json()})
        (call,) = self.calls()
        self.assertEqual(call["argv"], ["-p", "--agent", "atta-cortadora", "--model", "haiku",
                                        "--output-format", "json", "--permission-mode",
                                        "acceptEdits", "--no-session-persistence", "haz"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.root))
        self.assertTrue(call["stdin_eof"])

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
    def test_guard_deny_with_worktree_root_uses_main_checkout_config(self):  # S4, L8 (B3)
        import subprocess
        git = ["git", "-c", "user.email=a@b", "-c", "user.name=t"]
        subprocess.run([*git, "init", "-q", "-b", "main", str(self.root)], check=True)
        subprocess.run([*git, "-C", str(self.root), "commit", "-q", "--allow-empty", "-m", "i"],
                       check=True)
        wt = self.root / ".worktrees" / "1-x"
        subprocess.run([*git, "-C", str(self.root), "worktree", "add", "-q", str(wt), "-b",
                        "atta/1-x"], check=True)
        (self.root / "atta").mkdir()
        (self.root / "atta" / "config.json").write_text(
            json.dumps({"guard": {"deny_commands": ["frobnicate now"]}}), encoding="utf-8")
        denial = {"tool_name": "Bash", "tool_use_id": "t",
                  "tool_input": {"command": "frobnicate now"}}
        res = runner.classify("atta-cortadora", 0,
                              json.dumps(ok_json(permission_denials=[denial])), "", wt)
        self.assertEqual(res.status, "guard-deny")

    def test_ok_keeps_the_reply_cost_and_denials(self):
        res = self.run_one({"json": ok_json("hola\nmundo", total_cost_usd=0.5,
                                            permission_denials=[DENIAL])})
        self.assertEqual((res.status, res.reason, res.reply, res.returncode, res.cost_usd),
                         ("ok", None, "hola\nmundo", 0, 0.5))
        self.assertEqual(res.permission_denials, (DENIAL,))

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

    def api_error(self, text="x", status=None, exit_code=1, stderr=None, **extra):
        resp = {"exit": exit_code, "json": ok_json(text, is_error=True,
                                                   terminal_reason="api_error",
                                                   api_error_status=status, **extra)}
        if stderr:
            resp["stderr"] = stderr
        return self.run_one(resp)

    def test_api_error_without_status_or_wording_is_error(self):  # B2
        res = self.api_error("???")
        self.assertEqual((res.status, res.reason), ("error", None))

    def test_context_and_auth_api_errors_are_errors_not_network(self):  # B2
        for text in ("Prompt is too long", "context window exceeded",
                     "Invalid API key · Please run /login", "authentication_error"):
            with self.subTest(text=text):
                res = self.api_error(text)
                self.assertEqual((res.status, res.reason), ("error", None))

    def test_non_api_errors_never_are_model_failures(self):  # B2, S4 «nunca ante otros errores»
        cases = (
            ok_json("fixing the connection pool timeout", is_error=True,
                    terminal_reason="max_turns"),
            ok_json("disk quota refactor incomplete", is_error=True, terminal_reason="error"),
            ok_json("rate limit network quota", is_error=True, terminal_reason="error",
                    api_error_status=429),
        )
        for data in cases:
            with self.subTest(data=data["result"]):
                res = self.run_one({"exit": 1, "json": data})
                self.assertEqual((res.status, res.reason), ("error", None))

    def test_clean_json_with_stderr_warning_is_not_a_model_failure(self):  # B2
        res = self.run_one({"exit": 1, "stderr": "warning: socket hang up",
                            "json": ok_json("x")})
        self.assertEqual((res.status, res.reason), ("error", None))

    def test_missing_json_with_connection_stderr_is_an_error(self):  # B2, conservative
        res = self.run_one({"exit": 1, "stderr": "fetch failed: ECONNRESET"})
        self.assertEqual((res.status, res.reason), ("error", None))

    def test_malformed_status(self):  # B2
        for status, expected in (("429", ("model-failed", "rate-limit")),
                                 (" 402 ", ("model-failed", "quota")),
                                 ("503", ("model-failed", "network")),
                                 (True, ("error", None)), ("abc", ("error", None)),
                                 (4.5, ("error", None)), ([429], ("error", None))):
            with self.subTest(status=status):
                res = self.api_error("rate limit quota", status=status)
                self.assertEqual((res.status, res.reason), expected)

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

    LIVE_PROTECTED = {"tool_name": "Bash", "tool_use_id": "toolu_01DRo1RcmDjz9U5WKxmLxEcA",
                      "tool_input": {"command": "mkdir -p .github/workflows && echo \"name: x\""
                                                " > .github/workflows/x.yml",
                                     "description": "Create workflow test file"}}
    LIVE_DRIVER_ONLY = {"tool_name": "Bash", "tool_use_id": "toolu_02",
                        "tool_input": {"command": "atta model-failed 1-x --agent atta-cortadora "
                                                  "--reason quota"}}

    def denial_run(self, denials):
        return self.run_one({"json": ok_json("no pude", permission_denials=denials)})

    def test_guard_deny_protected_path_live_shape(self):  # B1
        res = self.denial_run([self.LIVE_PROTECTED])
        self.assertEqual(res.status, "guard-deny")
        self.assertEqual(res.reply, "no pude")
        self.assertEqual(res.permission_denials, (self.LIVE_PROTECTED,))
        self.assertIn("Atta", res.detail)

    def test_failed_run_with_a_guard_denial_is_an_error_carrying_the_guard(self):  # U7 S1
        res = self.run_one({"json": ok_json("Reached max turns (30)", is_error=True,
                            terminal_reason="max_turns",
                            permission_denials=[self.LIVE_PROTECTED]), "exit": 1})
        self.assertEqual(res.status, "error")
        self.assertEqual(res.detail, "Reached max turns (30)")
        self.assertIn("Atta", res.guard)

    def test_guard_deny_driver_only_command_live_shape(self):  # B1
        res = self.denial_run([self.LIVE_DRIVER_ONLY])
        self.assertEqual(res.status, "guard-deny")

    def test_guard_is_asked_as_the_agent_that_ran(self):  # B1
        seen = []
        real = runner.guard.decide

        def spy(hook, **kw):
            seen.append((hook, kw))
            return real(hook, **kw)
        with mock.patch.object(runner.guard, "decide", spy):
            self.denial_run([self.LIVE_DRIVER_ONLY])
        (hook, kw), = seen
        self.assertEqual((hook["tool_name"], hook["agent_type"], hook["permission_mode"],
                          hook["hook_event_name"], "agent_id" in hook),
                         ("Bash", "atta-cortadora", "acceptEdits", "PreToolUse", False))
        self.assertEqual(os.path.realpath(hook["cwd"]), os.path.realpath(self.root))
        self.assertEqual(hook["tool_input"], self.LIVE_DRIVER_ONLY["tool_input"])

    def test_ordinary_denial_the_guard_allows_is_not_a_guard_deny(self):  # B1
        denial = {"tool_name": "Bash", "tool_use_id": "t",
                  "tool_input": {"command": "touch x", "description": "d"}}
        res = self.denial_run([denial])
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.permission_denials, (denial,))

    def test_denial_text_with_atta_is_not_a_guard_deny(self):  # B1
        denial = {"tool_name": "Bash", "tool_use_id": "t",
                  "tool_input": {"command": "echo Atta «Atta» hola",
                                 "description": "Atta notes"}}
        self.assertEqual(self.denial_run([denial]).status, "ok")

    def test_guard_deny_among_ordinary_denials(self):  # B1
        res = self.denial_run([{"tool_name": "Bash", "tool_input": {"command": "touch x"}},
                               self.LIVE_PROTECTED])
        self.assertEqual(res.status, "guard-deny")

    def test_guard_evaluation_failure_is_an_error(self):  # B1
        with mock.patch.object(runner.guard, "decide", side_effect=RuntimeError("boom")):
            res = self.denial_run([self.LIVE_PROTECTED])
        self.assertEqual(res.status, "error")
        self.assertIn("boom", res.detail)

    def test_no_denials_never_asks_the_guard(self):
        with mock.patch.object(runner.guard, "decide", side_effect=AssertionError):
            self.assertEqual(self.run_one({"json": ok_json()}).status, "ok")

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


class PlatformTests(RunnerBase):
    def test_prompt_starting_with_dash_is_not_a_flag(self):  # A2
        for prompt in ("-p injected", "--help", "-"):
            with self.subTest(prompt=prompt):
                argv = runner.build_argv("atta-x", "haiku", prompt)
                self.assertFalse(argv[-1].startswith("-"))
                self.assertEqual(argv[-1].strip(), prompt)
        self.assertEqual(runner.build_argv("a", "m", "hola")[-1], "hola")

    def test_windows_starts_a_new_process_group(self):  # A1
        self.set_plan(default={"json": ok_json()})
        with mock.patch.object(runner, "_is_windows", return_value=True), \
                mock.patch.object(runner.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = ("{}", "")
            popen.return_value.returncode = 0
            runner.run_agent(self.root, "atta-x", "haiku", "p", 5)
        kw = popen.call_args.kwargs
        self.assertEqual(kw["creationflags"], 0x200)
        self.assertNotIn("start_new_session", kw)

    def test_windows_kill_uses_taskkill_tree(self):  # A1
        proc = mock.Mock(pid=4242)
        with mock.patch.object(runner, "_is_windows", return_value=True), \
                mock.patch.object(runner.subprocess, "run",
                                  return_value=mock.Mock(returncode=0)) as run:
            runner._kill(proc)
        self.assertEqual(run.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "4242"])
        proc.kill.assert_not_called()

    def test_windows_kill_falls_back_to_proc_kill(self):  # A1
        for failure in ({"return_value": mock.Mock(returncode=128)},
                        {"side_effect": FileNotFoundError()}):
            with self.subTest(failure=list(failure)):
                proc = mock.Mock(pid=7)
                with mock.patch.object(runner, "_is_windows", return_value=True), \
                        mock.patch.object(runner.subprocess, "run", **failure):
                    runner._kill(proc)
                proc.kill.assert_called_once_with()

    @unittest.skipUnless(os.name == "posix", "POSIX process groups")
    def test_posix_kill_is_the_process_group(self):  # A1
        proc = mock.Mock(pid=99)
        with mock.patch.object(runner.os, "killpg") as killpg:
            runner._kill(proc)
        killpg.assert_called_once()
        self.assertEqual(killpg.call_args.args[0], 99)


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


class JobEnvTests(RunnerBase):
    """C5: the conductor binds each agent to its job through ATTA_JOB_ID."""

    def envs(self, call):
        seen = []
        real = subprocess.Popen

        def spy(*a, **kw):
            seen.append(kw.get("env"))
            return real(*a, **kw)
        self.set_plan(default={"json": ok_json("hecho")})
        with mock.patch.object(runner.subprocess, "Popen", spy):
            call()
        return seen

    def test_run_agent_sets_the_job_id(self):
        env, = self.envs(lambda: runner.run_agent(self.root, "atta-x", "haiku", "p", 30,
                                                   job_id="7-agregar-csv"))
        self.assertEqual(env["ATTA_JOB_ID"], "7-agregar-csv")
        self.assertIn("ATTA_CONDUCTOR", env)

    def test_run_group_sets_the_job_id_on_every_agent(self):
        envs = self.envs(lambda: runner.run_group(
            self.root, [("atta-a", "haiku", "p"), ("atta-b", "haiku", "p")], 30,
            job_id="7-agregar-csv"))
        self.assertEqual([e["ATTA_JOB_ID"] for e in envs], ["7-agregar-csv"] * 2)

    def test_without_a_job_an_inherited_job_id_is_dropped(self):
        with mock.patch.dict(os.environ, {"ATTA_JOB_ID": "1-heredado"}):
            env, = self.envs(lambda: runner.run_agent(self.root, "atta-x", "haiku", "p", 30))
        self.assertFalse("ATTA_JOB_ID" in env, "ATTA_JOB_ID heredado en el entorno del agente")

    def test_guard_denial_is_replayed_with_the_job_id(self):
        seen = []

        def spy(hook, **kw):
            seen.append(kw)
            return None
        with mock.patch.object(runner.guard, "decide", spy):
            runner._guard_denial(self.root, "atta-x", [DENIAL], job_id="7-agregar-csv")
            runner._guard_denial(self.root, "atta-x", [DENIAL])
        self.assertEqual(seen[0]["environ"]["ATTA_JOB_ID"], "7-agregar-csv")
        self.assertEqual(seen[1], {})


if __name__ == "__main__":
    unittest.main()
