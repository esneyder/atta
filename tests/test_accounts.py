"""`atta account` and the factory's own account (odd/tasks/cuenta-fabrica.md, S1-S5)."""

import contextlib
import io
import json
import os
import stat
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import accounts, cli, doctor, guard, runner

FAKE = REPO_ROOT / "tests" / "fakeclaude" / "fakeclaude.py"
OK = {"type": "result", "subtype": "success", "is_error": False, "terminal_reason": "completed",
      "api_error_status": None, "result": "ok", "total_cost_usd": 0.0, "permission_denials": []}
INHERITED = {"ANTHROPIC_API_KEY": "sk-shell", "CLAUDE_CODE_OAUTH_TOKEN": "tok-shell",
             "ANTHROPIC_AUTH_TOKEN": "auth-shell", "CLAUDE_CONFIG_DIR": "/home/me/.claude"}


class AccountBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.root = self.tmp / "proj"
        self.root.mkdir()
        self.plan = self.tmp / "plan.json"
        self.set_plan()
        env = {"ATTA_HOME": str(self.home), "ATTA_CLAUDE": str(FAKE),
               "FAKECLAUDE_PLAN": str(self.plan)}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in INHERITED:
            os.environ.pop(var, None)

    def set_plan(self, active="yo@personal.co", login_email="fabrica@empresa.co", login_exit=0):
        plan = {"default": {"json": OK}, "active_email": active,
                "login": {"email": login_email, "exit": login_exit}}
        self.plan.write_text(json.dumps(plan), encoding="utf-8")

    def calls(self):
        path = Path(str(self.plan) + ".calls")
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def auth_calls(self, action):
        return [c for c in self.calls() if c["argv"][:2] == ["auth", action]]

    def atta(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin)):
            code = cli.main(["--project", str(self.root), "account", *argv])
        return code, out.getvalue(), err.getvalue()

    @property
    def file(self):
        return self.home / "accounts.json"

    @property
    def folder(self):
        return self.home / "accounts" / "claude"


class FactoryEnvTest(AccountBase):
    """S2/S5: run_agent hands claude the linked account; without a link nothing changes."""

    def run_env(self):
        result = runner.run_agent(self.root, "atta-x", "sonnet", "hola", timeout_s=30)
        agent_calls = [c for c in self.calls() if "--agent" in c["argv"]]
        return result, (agent_calls[-1]["env"] if agent_calls else None)

    def test_without_link_the_inherited_session_passes_unchanged(self):
        with mock.patch.dict(os.environ, INHERITED):
            result, env = self.run_env()
        self.assertEqual(result.status, "ok")
        self.assertEqual(env, INHERITED)

    def test_login_link_uses_its_folder_and_drops_inherited_credentials(self):
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.folder)})
        with mock.patch.dict(os.environ, INHERITED):
            result, env = self.run_env()
        self.assertEqual(result.status, "ok")
        self.assertEqual(env, {"CLAUDE_CONFIG_DIR": str(self.folder)})

    def test_token_link_sets_the_token_and_its_own_folder(self):
        accounts.save_link("claude", {"method": "token", "config_dir": str(self.folder),
                                      "secret": "tok-fabrica"})
        with mock.patch.dict(os.environ, INHERITED):
            _, env = self.run_env()
        self.assertEqual(env, {"CLAUDE_CONFIG_DIR": str(self.folder),
                               "CLAUDE_CODE_OAUTH_TOKEN": "tok-fabrica"})

    def test_api_key_link_sets_the_key(self):
        accounts.save_link("claude", {"method": "api-key", "config_dir": str(self.folder),
                                      "secret": "sk-fabrica"})
        with mock.patch.dict(os.environ, INHERITED):
            _, env = self.run_env()
        self.assertEqual(env, {"CLAUDE_CONFIG_DIR": str(self.folder),
                               "ANTHROPIC_API_KEY": "sk-fabrica"})

    def test_unreadable_accounts_file_fails_closed_without_launching(self):
        self.home.mkdir(parents=True)
        self.file.write_text("{roto", encoding="utf-8")
        result, env = self.run_env()
        self.assertEqual(result.status, "error")
        self.assertIn("accounts.json", result.detail)
        self.assertIsNone(env)

    def test_save_link_writes_owner_only(self):
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.folder)})
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)


class StatusTest(AccountBase):
    def test_without_link_reports_the_active_session(self):
        code, out, err = self.atta()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("sin enlace", out)
        self.assertIn("yo@personal.co", out)
        self.assertIn("atta account link claude", out)
        self.assertFalse(self.file.exists())

    def test_status_action_equals_bare_command(self):
        self.assertEqual(self.atta("status"), self.atta())

    def test_linked_but_logged_out_is_a_negative_verdict(self):
        self.folder.mkdir(parents=True)
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.folder),
                                      "account": "fabrica@empresa.co"})
        code, out, _ = self.atta("status")
        self.assertEqual(code, 1)
        self.assertIn("no tiene sesión", out)

    def test_json_never_prints_the_secret(self):
        accounts.save_link("claude", {"method": "token", "config_dir": str(self.folder),
                                      "secret": "tok-secreto-1234"})
        code, out, _ = self.atta("status", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertNotIn("tok-secreto", out)
        self.assertEqual(data["claude"]["method"], "token")
        self.assertTrue(data["claude"]["logged_in"])


class LinkLoginTest(AccountBase):
    def test_login_links_the_factory_to_its_own_folder(self):
        code, out, err = self.atta("link", "claude")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("fabrica@empresa.co", out)
        login = self.auth_calls("login")
        self.assertEqual(len(login), 1)
        self.assertEqual(login[0]["env"], {"CLAUDE_CONFIG_DIR": str(self.folder)})
        link = json.loads(self.file.read_text(encoding="utf-8"))["links"]["claude"]
        self.assertEqual(link["method"], "login")
        self.assertEqual(link["config_dir"], str(self.folder))
        self.assertEqual(link["account"], "fabrica@empresa.co")
        code, out, _ = self.atta()
        self.assertEqual(code, 0)
        self.assertIn("enlazada", out)
        self.assertIn("fabrica@empresa.co", out)

    def test_login_passes_console_and_email(self):
        code, _, _ = self.atta("link", "claude", "--console", "--email", "f@e.co")
        self.assertEqual(code, 0)
        self.assertEqual(self.auth_calls("login")[0]["argv"],
                         ["auth", "login", "--console", "--email", "f@e.co"])

    def test_failed_login_links_nothing(self):
        self.set_plan(login_exit=1)
        code, out, err = self.atta("link", "claude")
        self.assertEqual(code, 2)
        self.assertIn("No enlacé nada", err)
        self.assertFalse(self.file.exists())

    def test_same_account_as_the_active_session_is_refused(self):
        self.set_plan(login_email="yo@personal.co")
        code, _, err = self.atta("link", "claude")
        self.assertEqual(code, 2)
        self.assertIn("misma cuenta", err)
        self.assertIn("--relogin", err)
        self.assertFalse(self.file.exists())
        code, _, _ = self.atta("link", "claude", "--allow-same")
        self.assertEqual(code, 0)
        self.assertTrue(self.file.exists())

    def test_existing_login_in_the_folder_is_reused(self):
        self.assertEqual(self.atta("link", "claude")[0], 0)
        self.assertEqual(self.atta("link", "claude")[0], 0)
        self.assertEqual(len(self.auth_calls("login")), 1)

    def test_relogin_logs_out_then_in(self):
        self.atta("link", "claude")
        self.set_plan(login_email="otra@empresa.co")
        code, out, _ = self.atta("link", "claude", "--relogin")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.auth_calls("logout")), 1)
        self.assertIn("otra@empresa.co", out)

    def test_custom_config_dir(self):
        folder = self.tmp / "mi-carpeta"
        code, _, _ = self.atta("link", "claude", "--config-dir", str(folder))
        self.assertEqual(code, 0)
        self.assertEqual(self.auth_calls("login")[0]["env"], {"CLAUDE_CONFIG_DIR": str(folder.resolve())})

    def test_unknown_provider_is_a_usage_error(self):
        code, _, _ = self.atta("link", "nadie")
        self.assertEqual(code, 2)
        self.assertFalse(self.file.exists())


class LinkSecretTest(AccountBase):
    def test_token_from_stdin_is_stored_and_never_printed(self):
        code, out, err = self.atta("link", "claude", "--method", "token", "--secret-stdin",
                                   stdin="tok-fabrica-9876\n")
        self.assertEqual(code, 0, err)
        self.assertNotIn("tok-fabrica", out + err)
        self.assertIn("9876", out)
        link = json.loads(self.file.read_text(encoding="utf-8"))["links"]["claude"]
        self.assertEqual((link["method"], link["secret"]), ("token", "tok-fabrica-9876"))
        self.assertEqual(self.auth_calls("login"), [])

    def test_api_key_from_stdin(self):
        code, _, err = self.atta("link", "claude", "--method", "api-key", "--secret-stdin",
                                 stdin="sk-fabrica\n")
        self.assertEqual(code, 0, err)
        status = self.auth_calls("status")[-1]
        self.assertEqual(status["env"], {"CLAUDE_CONFIG_DIR": str(self.folder),
                                         "ANTHROPIC_API_KEY": "sk-fabrica"})

    def test_empty_secret_links_nothing(self):
        code, _, err = self.atta("link", "claude", "--method", "token", "--secret-stdin",
                                 stdin="\n")
        self.assertEqual(code, 2)
        self.assertIn("No enlacé nada", err)
        self.assertFalse(self.file.exists())

    def test_secret_flags_only_with_their_method(self):
        code, _, err = self.atta("link", "claude", "--secret-stdin", stdin="x\n")
        self.assertEqual(code, 2)
        self.assertIn("--secret-stdin", err)
        self.assertFalse(self.file.exists())


class UnlinkTest(AccountBase):
    def test_unlink_restores_the_active_session(self):
        self.atta("link", "claude")
        code, out, _ = self.atta("unlink", "claude")
        self.assertEqual(code, 0)
        self.assertIn("sesión activa", out)
        self.assertEqual(self.auth_calls("logout"), [])
        self.assertIn("sin enlace", self.atta()[1])

    def test_unlink_with_logout_closes_the_folder_session(self):
        self.atta("link", "claude")
        code, _, _ = self.atta("unlink", "claude", "--logout")
        self.assertEqual(code, 0)
        logout = self.auth_calls("logout")
        self.assertEqual(logout[0]["env"], {"CLAUDE_CONFIG_DIR": str(self.folder)})

    def test_unlink_without_link_is_refused(self):
        code, _, err = self.atta("unlink", "claude")
        self.assertEqual(code, 2)
        self.assertIn("no tiene cuenta enlazada", err)


class DoctorTest(AccountBase):
    """S1/S5: atta doctor says which account the factory uses."""

    def rows(self):
        report = doctor.Report()
        doctor._factory_account(report)
        return report.rows

    def test_without_link_adds_no_line_and_runs_nothing(self):
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.calls(), [])

    def test_linked_with_session_is_ok_and_names_the_account(self):
        self.atta("link", "claude")
        [(kind, text, _)] = self.rows()
        self.assertEqual(kind, "ok")
        self.assertIn("fabrica@empresa.co", text)

    def test_linked_without_session_fails(self):
        self.atta("link", "claude")
        (self.folder / "fake-login.json").unlink()
        [(kind, text, hint)] = self.rows()
        self.assertEqual(kind, "fail")
        self.assertIn("--relogin", hint)

    def test_broken_accounts_file_fails(self):
        self.home.mkdir(parents=True)
        self.file.write_text("[]", encoding="utf-8")
        [(kind, text, _)] = self.rows()
        self.assertEqual(kind, "fail")
        self.assertIn("accounts.json", text)


class HardeningTest(AccountBase):
    """Verifier probes (L6): S5 env identity, fail closed, --json order, guard, tmp cleanup."""

    def _env(self, extra):
        seen = {}

        def fake(argv, **kw):
            seen["env"] = kw["env"]
            raise OSError("stop")
        with mock.patch.dict(os.environ, extra), \
                mock.patch.object(runner.subprocess, "Popen", fake):
            want = dict(os.environ, ATTA_CONDUCTOR=str(os.getpid()))
            result = runner.run_agent(self.root, "atta-x", "sonnet", "hola", timeout_s=5)
        return seen.get("env"), want, result

    def test_without_link_whole_env_is_identical(self):
        env, want, _ = self._env(INHERITED)
        self.assertEqual(env, want)
        self.assertFalse(self.home.exists())

    def test_invalid_files_fail_closed(self):
        self.home.mkdir(parents=True)
        for body in ("", "null", "[]", '{"links":[]}', '{"links":{"claude":null}}',
                     '{"links":{"x":{"method":"login","config_dir":"/a"}}}',
                     '{"links":{"claude":{"method":"token","config_dir":"/a"}}}',
                     '{"links":{"claude":{"method":"login","config_dir":"relativa"}}}',
                     '{"links":{"claude":{"method":"api-key","config_dir":"/a",'
                     '"secret":"sk-SECRETO"},"zzz":1}}'):
            self.file.write_text(body, encoding="utf-8")
            env, _, result = self._env(INHERITED)
            self.assertIsNone(env, body)
            self.assertEqual(result.status, "error", body)
            self.assertNotIn("sk-SECRETO", result.detail)

    def test_json_flag_before_the_action_is_honoured(self):
        code, out, _ = self.atta("--json", "status")
        self.assertEqual(code, 0)
        self.assertIn("claude", json.loads(out))

    def test_agents_cannot_change_the_account(self):
        for cmd in ("atta account unlink claude", "atta account link claude"):
            hook = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                    "tool_input": {"command": cmd}, "cwd": str(self.root),
                    "permission_mode": "acceptEdits", "agent_type": "atta-cortadora"}
            out = io.StringIO()
            guard.run(json.dumps(hook), out, root=self.root)
            self.assertIn('"deny"', out.getvalue(), cmd)

    def test_status_stays_allowed_for_agents(self):
        hook = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": "atta account status"}, "cwd": str(self.root),
                "permission_mode": "acceptEdits", "agent_type": "atta-cortadora"}
        out = io.StringIO()
        guard.run(json.dumps(hook), out, root=self.root)
        self.assertEqual(out.getvalue(), "")

    def test_failed_save_leaves_no_tmp_with_the_secret(self):
        with mock.patch.object(accounts.os, "replace", side_effect=PermissionError(13, "x")):
            code, _, err = self.atta("link", "claude", "--method", "token",
                                     "--secret-stdin", stdin="tok-fabrica-9876\n")
        self.assertEqual(code, 2)
        self.assertNotIn("tok-fabrica", err)
        self.assertEqual([p.name for p in self.home.iterdir() if p.name.endswith(".tmp")], [])

    def test_stale_tmp_does_not_widen_the_mode(self):
        self.home.mkdir(parents=True)
        stale = self.home / f"accounts.json.{os.getpid()}.tmp"
        stale.write_text("viejo", encoding="utf-8")
        os.chmod(stale, 0o644)
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.folder)})
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_existing_config_dir_keeps_its_mode(self):
        folder = self.tmp / "mia"
        folder.mkdir()
        os.chmod(folder, 0o755)
        self.assertEqual(self.atta("link", "claude", "--config-dir", str(folder))[0], 0)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o755)

    def test_same_account_check_ignores_case_and_saves_nothing(self):
        self.set_plan(login_email="YO@Personal.co")
        code, _, err = self.atta("link", "claude")
        self.assertEqual(code, 2)
        self.assertIn("No enlacé nada", err)
        self.assertFalse(self.file.exists())


if __name__ == "__main__":
    unittest.main()
