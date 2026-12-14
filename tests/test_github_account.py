"""The GitHub account of a project (`atta account link github`; odd/tasks/cuenta-github.md, S1-S5)."""

import contextlib
import http.client
import io
import json
import os
import shutil
import stat
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import accounts, board, cli, config, doctor, feedback, github, guard

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "jobs"
ESCALATED = "36-cifrar-tokens-de-sesion"
ISSUE_URL = "https://github.com/colonia/tienda/issues/36"
FAKEGH = REPO_ROOT / "tests" / "fakegh" / "fakegh.py"
ALICE, BOB = "tok-alice-SECRET-1111", "tok-bob-SECRET-2222"
LEAKY = {"GH_TOKEN": "tok-shell-SECRET", "GITHUB_TOKEN": "tok-shell-SECRET-2",
         "GH_ENTERPRISE_TOKEN": "tok-ent", "GITHUB_ENTERPRISE_TOKEN": "tok-ent-2"}


class GhBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.a = self.tmp / "proj-a"
        self.b = self.tmp / "proj-b"
        self.a.mkdir()
        self.b.mkdir()
        self.state = self.tmp / "gh.json"
        self.set_state()
        patcher = mock.patch.dict(os.environ, {"ATTA_HOME": str(self.home),
                                               "ATTA_GH": str(FAKEGH),
                                               "FAKEGH_STATE": str(self.state)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in (*LEAKY, "GIT_CONFIG_COUNT", accounts.MARK_ACCOUNT, accounts.MARK_ROOT,
                    accounts.MARK_GITCFG):
            os.environ.pop(var, None)
        github.clear_operator_cache()
        self.addCleanup(github.clear_operator_cache)
        accounts._TOKENS.clear()
        self.addCleanup(accounts._TOKENS.clear)

    def base(self, **extra):
        """A bare environment that still lets the fake gh run (what os.environ gives a child)."""
        return {"PATH": os.environ["PATH"], "ATTA_GH": str(FAKEGH),
                "FAKEGH_STATE": str(self.state), **extra}

    def set_state(self, **extra):
        state = {"user": "activa", "accounts": {"alice": ALICE, "bob": BOB, "shell": "tok-shell-SECRET"},
                 **extra}
        self.state.write_text(json.dumps(state), encoding="utf-8")

    def gh_state(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def calls(self):
        state = self.gh_state()
        return list(zip((c["argv"] for c in state.get("calls", [])), state.get("envs", [])))

    def calls_of(self, *prefix):
        return [(a, e) for a, e in self.calls() if a[:len(prefix)] == list(prefix)]

    def atta(self, *argv, root=None, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin)):
            code = cli.main(["--project", str(root or self.a), *argv])
        return code, out.getvalue(), err.getvalue()

    def link(self, root, login):
        accounts.save_github_link(root, login)

    @property
    def file(self):
        return self.home / "accounts.json"


class StorageTest(GhBase):
    """T1: the link lives in accounts.json under «github»; it is only a login, never a token."""

    def test_link_stores_login_and_time_per_canonical_root_and_no_token(self):
        self.link(self.a, "alice")
        data = json.loads(self.file.read_text(encoding="utf-8"))
        [(root, link)] = data["github"].items()
        self.assertEqual(root, str(self.a.resolve()))
        self.assertEqual(set(link), {"login", "linked_at"})
        self.assertEqual(link["login"], "alice")
        self.assertNotIn(ALICE, self.file.read_text(encoding="utf-8"))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_github_and_claude_links_preserve_each_other(self):
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.tmp / "c")})
        self.link(self.a, "alice")
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.tmp / "d")})
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")
        accounts.remove_link("claude")
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")
        accounts.remove_github_link(self.a)
        self.assertIsNone(accounts.github_link(self.a))
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.tmp / "d")})
        self.assertEqual(accounts.link_for("claude")["method"], "login")

    def test_an_older_atta_that_reads_only_links_keeps_working(self):
        self.link(self.a, "alice")
        data = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(data["links"], {})
        self.assertIsNone(accounts.link_for("claude"))

    def test_invalid_login_or_relative_path_is_rejected_on_load(self):
        self.home.mkdir(parents=True)
        for github_key in ({str(self.a): {"login": "-rf"}}, {str(self.a): {"login": "a b"}},
                           {str(self.a): {}}, {"rel/path": {"login": "alice"}}, [],
                           {str(self.a): {"login": "x" * 40}}):
            self.file.write_text(json.dumps({"links": {}, "github": github_key}), encoding="utf-8")
            with self.assertRaises(accounts.AccountsError, msg=str(github_key)):
                accounts.load()

    def test_save_rejects_an_invalid_login_and_writes_nothing(self):
        with self.assertRaises(accounts.AccountsError):
            accounts.save_github_link(self.a, "mal usuario")
        self.assertFalse(self.file.exists())


class EnvTest(GhBase):
    """T1: the factory environment for gh and git."""

    def test_without_link_the_environment_is_exactly_the_base_and_gh_is_not_asked(self):
        base = self.base(**LEAKY, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="a.b",
                         GIT_CONFIG_VALUE_0="c")
        self.assertEqual(accounts.github_env(base, self.a), base)
        self.assertEqual(self.calls(), [])

    def test_linked_env_carries_the_account_token_markers_and_credential_helper(self):
        self.link(self.a, "alice")
        base = self.base(**LEAKY, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="a.b",
                         GIT_CONFIG_VALUE_0="c")
        env = accounts.github_env(base, self.a)
        self.assertEqual(env["GH_TOKEN"], ALICE)
        for var in ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
            self.assertNotIn(var, env)
        self.assertEqual(env["ATTA_GITHUB_ACCOUNT"], "alice")
        self.assertEqual(env["ATTA_GITHUB_ROOT"], str(self.a.resolve()))
        self.assertEqual(env["PATH"], os.environ["PATH"])
        self.assertEqual(env["GIT_CONFIG_COUNT"], "5")           # the user's one stays first
        self.assertEqual((env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]), ("a.b", "c"))
        got = [(env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"]) for i in range(1, 5)]
        self.assertEqual([k for k, _ in got], ["credential.helper", "credential.helper",
                                               "credential.https://github.com.helper",
                                               "credential.https://github.com.helper"])
        self.assertEqual([v for _, v in got][0::2], ["", ""])    # reset: no other helper answers
        for helper in [v for _, v in got][1::2]:
            self.assertTrue(helper.startswith("!"), helper)
            self.assertTrue(helper.endswith(" auth git-credential"), helper)
            self.assertIn("fakegh.py", helper)
        self.assertNotIn(ALICE, " ".join(v for k, v in env.items() if k != "GH_TOKEN"))
        self.assertNotIn("tok-shell-SECRET", " ".join(env.values()))

    def test_the_token_is_asked_with_every_inherited_token_variable_removed(self):
        self.link(self.a, "alice")
        accounts.github_env(self.base(**LEAKY), self.a)
        [(argv, env)] = self.calls_of("auth", "token")
        self.assertEqual(argv, ["auth", "token", "--user", "alice"])
        self.assertEqual(env["token_vars"], [])

    def test_no_session_fails_closed_with_the_exact_fix_and_never_falls_back(self):
        self.link(self.a, "carol")           # carol has no session in gh
        with self.assertRaises(accounts.AccountsError) as ctx:
            accounts.github_env(self.base(**LEAKY), self.a)
        message = str(ctx.exception)
        self.assertIn("carol", message)
        self.assertIn("gh auth login", message)
        self.assertNotIn("tok-shell", message)

    def test_an_environment_already_prepared_for_the_project_is_reused_without_gh(self):
        self.link(self.a, "alice")
        env = accounts.github_env(self.base(), self.a)
        accounts._TOKENS.clear()
        before = len(self.calls())
        again = accounts.github_env(env, self.a)
        self.assertEqual(again, env)
        self.assertEqual(len(self.calls()), before)

    def test_another_project_replaces_what_atta_added_and_keeps_the_users_entries(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        base = self.base(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="a.b", GIT_CONFIG_VALUE_0="c")
        env_a = accounts.github_env(base, self.a)
        env_b = accounts.github_env(env_a, self.b)
        self.assertEqual(env_b, accounts.github_env(base, self.b))
        self.assertEqual(env_b["GH_TOKEN"], BOB)
        self.assertEqual(env_b["GIT_CONFIG_COUNT"], "5")
        self.assertEqual(env_b["ATTA_GITHUB_ACCOUNT"], "bob")

    def test_a_project_without_link_gets_the_base_back_when_another_was_applied(self):
        self.link(self.a, "alice")
        base = self.base(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="a.b", GIT_CONFIG_VALUE_0="c")
        env_a = accounts.github_env(base, self.a)
        self.assertEqual(accounts.github_env(env_a, self.b), base)

    def test_tokens_are_cached_in_memory_per_project_and_account(self):
        self.link(self.a, "alice")
        accounts.github_env(self.base(), self.a)
        accounts.github_env(self.base(), self.a)
        self.assertEqual(len(self.calls_of("auth", "token")), 1)
        [((root, login), (token, _asked))] = accounts._TOKENS.items()
        self.assertEqual((root, login, token), (str(self.a.resolve()), "alice", ALICE))
        self.assertNotIn(ALICE, self.file.read_text(encoding="utf-8"))


class RunPerCallTest(GhBase):
    """T1: github.run(cwd=...) in a process that serves several projects (the board)."""

    def who(self, cwd):
        github.run(["api", "user", "--jq", ".login"], cwd=cwd)
        return self.calls()[-1][1]["gh_token_login"]

    def test_each_call_uses_the_account_of_the_project_it_runs_in(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        c = self.tmp / "proj-c"
        c.mkdir()
        self.assertEqual(self.who(self.a), "alice")
        self.assertEqual(self.who(self.b), "bob")
        self.assertEqual(self.who(self.a), "alice")
        self.assertIsNone(self.who(c))                  # no link: gh's active account, no token

    def test_a_job_worktree_maps_to_the_main_root(self):
        self.link(self.a, "alice")
        wt = self.a / ".worktrees" / "job-1"
        wt.mkdir(parents=True)
        self.assertEqual(self.who(wt), "alice")

    def test_a_process_prepared_for_one_project_does_not_leak_into_another(self):
        self.link(self.a, "alice")
        os.environ.update(accounts.github_env(os.environ, self.a))
        self.assertEqual(self.who(self.a), "alice")
        self.assertIsNone(self.who(self.b))
        self.assertEqual(self.calls()[-1][1]["git_config"], [])

    def test_without_any_link_nothing_is_added_to_the_call(self):
        with mock.patch.dict(os.environ, {"GH_TOKEN": "tok-shell-SECRET"}):
            github.run(["api", "user"], cwd=self.a)
        env = self.calls()[-1][1]
        self.assertEqual(env["token_vars"], ["GH_TOKEN"])      # inherited, untouched (S4)
        self.assertEqual(self.calls_of("auth", "token"), [])

    def test_a_linked_project_without_session_raises_gherror_and_never_runs_gh(self):
        self.link(self.a, "carol")
        with self.assertRaises(github.GhError) as ctx:
            github.run(["api", "user"], cwd=self.a)
        self.assertIn("gh auth login", str(ctx.exception))
        self.assertEqual(self.calls_of("api", "user"), [])

    def test_operator_cache_is_per_effective_account(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        self.assertEqual(github.operator_cached(cwd=self.a), "alice")
        self.assertEqual(github.operator_cached(cwd=self.b), "bob")
        self.assertEqual(github.operator_cached(cwd=self.a), "alice")
        self.assertEqual(len(self.calls_of("api", "user")), 2)
        accounts.remove_github_link(self.a)
        self.assertEqual(github.operator_cached(cwd=self.a), "activa")


class MainTest(GhBase):
    """T1: cli.main applies the project's account to the whole process."""

    def test_a_command_runs_with_the_linked_env_and_the_environment_is_restored(self):
        self.link(self.a, "alice")
        before = dict(os.environ)
        code, out, err = self.atta("doctor")
        self.assertIn(code, (0, 1), err)
        gh_calls = [e for a, e in self.calls() if a[:2] in (["repo", "view"], ["auth", "status"])]
        self.assertTrue(gh_calls)
        self.assertEqual({e["gh_token_login"] for e in gh_calls}, {"alice"})
        self.assertEqual(dict(os.environ), before)
        for text in (out, err):
            self.assertNotIn(ALICE, text)

    def test_a_project_without_link_keeps_todays_behaviour(self):
        code, out, err = self.atta("doctor", root=self.b)
        gh_calls = [e for a, e in self.calls() if a[:2] == ["repo", "view"]]
        self.assertEqual({e["gh_token_login"] for e in gh_calls}, {None})
        self.assertNotIn("cuenta de GitHub del proyecto", out)

    def test_a_linked_account_without_session_refuses_the_command(self):
        self.link(self.a, "carol")
        code, out, err = self.atta("status")
        self.assertEqual(code, 2)
        self.assertIn("gh auth login", err)
        self.assertEqual(out, "")

    def test_account_and_doctor_still_work_with_a_broken_link(self):
        self.link(self.a, "carol")
        code, out, err = self.atta("account", "status", "github")
        self.assertEqual(code, 1, err)
        self.assertIn("carol", out)
        code, out, err = self.atta("doctor")
        self.assertEqual(code, 1, err)
        self.assertIn("✗ cuenta de GitHub del proyecto: carol (enlazada) no tiene sesión en gh", out)
        self.assertIn("gh auth login", out)

    def test_a_broken_accounts_file_refuses_but_doctor_reports_it(self):
        self.home.mkdir(parents=True)
        self.file.write_text("[]", encoding="utf-8")
        code, _, err = self.atta("status")
        self.assertEqual(code, 2)
        self.assertIn("accounts.json", err)
        code, out, _ = self.atta("doctor")
        self.assertEqual(code, 1)
        self.assertIn("cuenta de GitHub del proyecto", out)


class LinkCommandTest(GhBase):
    """T2: atta account link|unlink|status github."""

    def test_link_validates_through_gh_and_stores_only_the_login(self):
        code, out, err = self.atta("account", "link", "github", "alice")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")
        self.assertIn("alice", out)
        for text in (out, err, self.file.read_text(encoding="utf-8")):
            self.assertNotIn(ALICE, text)
        [(_, env)] = self.calls_of("repo", "view")
        self.assertEqual(env["gh_token_login"], "alice")

    def test_the_login_is_matched_case_insensitively_and_stored_as_gh_reports_it(self):
        code, _, err = self.atta("account", "link", "github", "ALICE")
        self.assertEqual(code, 0, err)
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")

    def test_no_session_is_refused_with_the_fix_and_links_nothing(self):
        code, out, err = self.atta("account", "link", "github", "carol")
        self.assertEqual(code, 2)
        self.assertIn("gh auth login", err)
        self.assertIn("No enlacé nada", err)
        self.assertFalse(self.file.exists())

    def test_a_session_that_is_another_login_is_refused(self):
        self.set_state(accounts={"alice": BOB, "bob": BOB})   # alice's token belongs to bob
        code, _, err = self.atta("account", "link", "github", "alice")
        self.assertEqual(code, 2)
        self.assertIn("«bob»", err)
        self.assertIn("«alice»", err)
        self.assertNotIn(BOB, err)
        self.assertIsNone(accounts.github_link(self.a))

    def test_a_token_gh_api_rejects_is_refused(self):
        state = self.gh_state()
        state["accounts"]["alice"] = ALICE
        state["fail"] = {"api user": "gh: Bad credentials (HTTP 401)"}
        self.state.write_text(json.dumps(state), encoding="utf-8")
        code, _, err = self.atta("account", "link", "github", "alice")
        self.assertEqual(code, 2)
        self.assertIn("Bad credentials", err)
        self.assertNotIn(ALICE, err)
        self.assertIsNone(accounts.github_link(self.a))

    def test_an_account_that_cannot_see_the_repo_links_with_a_warning(self):
        self.set_state(repo_access={"alice": False})
        code, out, err = self.atta("account", "link", "github", "alice")
        self.assertEqual(code, 0, err)
        self.assertIn("⚠ alice no ve el repositorio", out)
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")

    def test_project_option_links_that_folder(self):
        code, _, err = self.atta("account", "link", "github", "bob", "--project", str(self.b))
        self.assertEqual(code, 0, err)
        self.assertEqual(accounts.github_link(self.b)["login"], "bob")
        self.assertIsNone(accounts.github_link(self.a))

    def test_an_invalid_login_or_a_missing_one_is_refused(self):
        code, _, err = self.atta("account", "link", "github", "--", "-rf")
        self.assertEqual(code, 2)
        code, _, err = self.atta("account", "link", "github")
        self.assertEqual(code, 2)
        self.assertIn("atta account link github <usuario>", err)
        self.assertFalse(self.file.exists())

    def test_ssh_origin_is_warned_on_link(self):
        import subprocess
        subprocess.run(["git", "init", "-q", str(self.a)], check=True)
        subprocess.run(["git", "-C", str(self.a), "remote", "add", "origin",
                        "git@github.com:o/r.git"], check=True)
        code, out, err = self.atta("account", "link", "github", "alice")
        self.assertEqual(code, 0, err)
        self.assertIn("origin usa SSH", out)

    def test_unlink_removes_only_this_projects_link(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        code, out, err = self.atta("account", "unlink", "github")
        self.assertEqual((code, err), (0, ""))
        self.assertIsNone(accounts.github_link(self.a))
        self.assertEqual(accounts.github_link(self.b)["login"], "bob")
        code, _, err = self.atta("account", "unlink", "github")
        self.assertEqual(code, 2)
        self.assertIn("no tiene cuenta de GitHub", err)

    def test_claude_unlink_and_link_do_not_touch_the_github_link(self):
        self.link(self.a, "alice")
        accounts.save_link("claude", {"method": "login", "config_dir": str(self.tmp / "c")})
        self.atta("account", "unlink", "claude")
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")

    def test_claude_link_rejects_a_login_argument(self):
        code, _, err = self.atta("account", "link", "claude", "alice")
        self.assertEqual(code, 2)
        self.assertIn("github", err)

    def test_status_shows_the_project_link_text_and_json_without_the_token(self):
        code, out, _ = self.atta("account", "status")
        self.assertIn("sin enlace", out.split("Cuenta de GitHub")[1])
        self.assertIn("atta account link github <usuario>", out)
        self.link(self.a, "alice")
        code, out, err = self.atta("account", "status", "github")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("enlazada a alice", out)
        code, out, _ = self.atta("account", "--json", "status")
        view = json.loads(out)["github"]
        self.assertEqual((view["linked"], view["login"], view["logged_in"]),
                         (True, "alice", True))
        self.assertNotIn(ALICE, out)
        self.assertNotIn("claude", json.loads(self.atta("account", "status", "github",
                                                         "--json")[1]))

    def test_the_guard_denies_the_github_form_to_agents_and_allows_status(self):
        for cmd, denied in (("atta account link github alice", True),
                            ("atta account unlink github", True),
                            ("atta account status", False)):
            hook = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                    "tool_input": {"command": cmd}, "cwd": str(self.a),
                    "permission_mode": "acceptEdits", "agent_type": "atta-cortadora"}
            out = io.StringIO()
            guard.run(json.dumps(hook), out, root=self.a)
            self.assertEqual('"deny"' in out.getvalue(), denied, cmd)


class InitTest(GhBase):
    """T2: atta init --github-account and the line init prints without it."""

    def init(self, *extra):
        return self.atta("init", "--allow-no-git", "--no-watch", *extra)

    def test_option_links_before_the_labels_so_they_use_that_account(self):
        code, out, err = self.init("--github-account", "bob")
        self.assertEqual(accounts.github_link(self.a)["login"], "bob")
        labels = self.calls_of("label", "create")
        self.assertTrue(labels)
        self.assertEqual({e["gh_token_login"] for _, e in labels}, {"bob"})
        self.assertIn("cuenta de GitHub: bob (enlazada", out)
        for text in (out, err):
            self.assertNotIn(BOB, text)

    def test_a_failed_link_refuses_and_prepares_nothing(self):
        code, _, err = self.init("--github-account", "carol")
        self.assertEqual(code, 2)
        self.assertIn("gh auth login", err)
        self.assertFalse((self.a / "atta").exists())
        self.assertFalse(self.file.exists())

    def test_option_does_not_combine_with_no_github_or_check(self):
        for flag in ("--no-github", "--check"):
            code, _, err = self.init("--github-account", "bob", flag)
            self.assertEqual(code, 2, flag)
            self.assertIn("--github-account", err)
        self.assertFalse(self.file.exists())

    def test_without_the_option_init_says_which_account_it_uses_and_how_to_change_it(self):
        code, out, _ = self.init()
        self.assertIn("cuenta de GitHub: activa (la cuenta activa de gh)", out)
        self.assertIn("atta account link github <usuario>", out)
        self.assertIsNone(accounts.github_link(self.a))
        self.assertEqual({e["gh_token_login"] for _, e in self.calls_of("label", "create")},
                         {None})


class DoctorTest(GhBase):
    """T3: the doctor row for the project's GitHub account."""

    def rows(self, root=None):
        root = root or self.a
        report = doctor.Report()
        genv, why = doctor._github_env(root)
        doctor._gh(report, Path(root), config.with_defaults({}), None, genv, why)
        return report.rows

    def texts(self, root=None):
        return [(k, t, h) for k, t, h in self.rows(root)]

    def test_without_link_no_account_row_and_the_hint_mentions_both_fixes(self):
        self.set_state(fail={"repo view": "not found"})
        rows = self.texts()
        self.assertFalse([r for r in rows if "cuenta de GitHub del proyecto" in r[1]])
        [(_, text, hint)] = [r for r in rows if r[0] == "fail" and "no ve el repo" in r[1]]
        self.assertIn("gh auth switch -u <usuario>", hint)
        self.assertIn("atta account link github <usuario>", hint)

    def test_linked_with_session_is_ok_and_checks_run_with_the_linked_account(self):
        self.link(self.a, "alice")
        rows = self.texts()
        self.assertIn(("ok", "cuenta de GitHub del proyecto: alice (enlazada)", None),
                      [(k, t, h) for k, t, h in rows])
        self.assertIn("la cuenta alice de gh ve el repo r", [t for _, t, _ in rows])
        for argv, env in self.calls():
            if argv[:2] in (["repo", "view"], ["api", "user"], ["label", "list"], ["auth", "status"]):
                self.assertEqual(env["gh_token_login"], "alice", argv)

    def test_linked_without_session_fails_with_the_exact_fix(self):
        self.link(self.a, "carol")
        rows = self.texts()
        [(kind, text, hint)] = [r for r in rows if "cuenta de GitHub del proyecto" in r[1]]
        self.assertEqual(kind, "fail")
        self.assertIn("carol", text)
        self.assertIn("gh auth login", hint)
        self.assertIn("atta account unlink github", hint)
        self.assertTrue([r for r in rows if r[0] == "warn" and "repo en gh: salteado" in r[1]])
        self.assertEqual(self.calls_of("repo", "view"), [])

    def test_linked_account_that_cannot_see_the_repo_names_it_and_the_fix(self):
        self.link(self.a, "alice")
        self.set_state(repo_access={"alice": False})
        [(kind, text, hint)] = [r for r in self.texts() if r[0] == "fail" and "no ve el repo" in r[1]]
        self.assertEqual(kind, "fail")
        self.assertIn("la cuenta enlazada (alice)", text)
        self.assertIn("atta account link github <usuario>", hint)

    def test_linked_account_without_write_permission_fails(self):
        self.link(self.a, "alice")
        self.set_state(repo_perm={"alice": "READ"})
        [(kind, text, hint)] = [r for r in self.texts() if r[0] == "fail" and "no puede escribir" in r[1]]
        self.assertEqual(kind, "fail")
        self.assertIn("alice", hint)

    def test_ssh_origin_with_a_link_is_a_warning(self):
        import subprocess
        self.link(self.a, "alice")
        subprocess.run(["git", "init", "-q", str(self.a)], check=True)
        subprocess.run(["git", "-C", str(self.a), "remote", "add", "origin",
                        "git@github.com:o/r.git"], check=True)
        [(kind, text, hint)] = [r for r in self.texts() if "origin usa SSH" in r[1]]
        self.assertEqual(kind, "warn")
        self.assertIn("llave SSH", text)
        accounts.remove_github_link(self.a)
        self.assertFalse([r for r in self.texts() if "origin usa SSH" in r[1]])

    def test_a_broken_accounts_file_is_a_fail_row(self):
        self.home.mkdir(parents=True)
        self.file.write_text("[]", encoding="utf-8")
        [(kind, text, _)] = [r for r in self.texts() if "cuenta de GitHub del proyecto" in r[1]]
        self.assertEqual(kind, "fail")
        self.assertIn("accounts.json", text)


class BoardTest(GhBase):
    """B1: the single-project board posts with the project's account, not gh's active one."""

    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        shutil.copytree(FIXTURES, self.jobs_dir)
        path = self.jobs_dir / ESCALATED / "job.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job["stage"] = "needs-info"
        path.write_text(json.dumps(job), encoding="utf-8")
        self.set_state(user="ana", issues={"36": {
            "number": 36, "url": ISSUE_URL, "author": {"login": "alice"}, "comments": []}})
        self.server = board.make_server(self.jobs_dir, host="127.0.0.1", port=0, quiet=True,
                                        project_root=self.a)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()

        def stop():
            self.server.shutdown()
            self.server.server_close()
            thread.join(5)
        self.addCleanup(stop)

    def reply(self):
        token = self.server.RequestHandlerClass.token
        origin = f"http://127.0.0.1:{self.port}"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", f"/api/jobs/{ESCALATED}/reply",
                         body=json.dumps({"text": "Es para pagos."}).encode("utf-8"),
                         headers={"Origin": origin, "X-Atta-Token": token,
                                  "Content-Type": "application/json",
                                  "Sec-Fetch-Site": "same-origin"})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def test_every_gh_call_of_a_reply_carries_the_linked_account(self):
        self.link(self.a, "alice")
        status, body = self.reply()
        self.assertEqual(status, 200, body)
        calls = self.calls()
        self.assertTrue([a for a, _ in calls if a[:2] == ["issue", "comment"]])
        self.assertEqual({e["gh_token_login"] for a, e in calls if a[0] != "auth"}, {"alice"})

    def test_without_link_the_reply_uses_the_active_account_as_always(self):
        status, body = self.reply()
        self.assertEqual(status, 200, body)
        self.assertEqual({e["gh_token_login"] for _, e in self.calls()}, {None})

    def test_the_audit_login_of_a_cli_style_answer_uses_the_project_scope(self):
        self.link(self.a, "alice")
        with github.project_scope(self.a):
            self.assertEqual(feedback.operator_login(), "alice")
        self.assertEqual({e["gh_token_login"] for a, e in self.calls() if a[0] == "api"},
                         {"alice"})


class UnlinkOptionsTest(GhBase):
    def test_unlink_github_refuses_logout_and_keeps_the_link(self):
        self.link(self.a, "alice")
        code, _, err = self.atta("account", "unlink", "github", "--logout")
        self.assertEqual(code, 2)
        self.assertIn("--logout", err)
        self.assertEqual(accounts.github_link(self.a)["login"], "alice")


class NoSessionMessageTest(GhBase):
    def test_a_link_attempt_does_not_talk_about_an_existing_link(self):
        code, _, err = self.atta("account", "link", "github", "carol")
        self.assertEqual(code, 2)
        self.assertIn("«carol» no tiene sesión en gh", err)
        self.assertIn("gh auth login", err)
        self.assertNotIn("unlink", err)
        self.assertNotIn("enlazada a este proyecto", err)

    def test_a_broken_existing_link_still_offers_the_unlink(self):
        self.link(self.a, "carol")
        with self.assertRaises(accounts.AccountsError) as ctx:
            accounts.github_env(self.base(), self.a)
        self.assertIn("atta account unlink github", str(ctx.exception))


class CaseInsensitivePathTest(GhBase):
    """B3: a differently-cased path to the same folder finds the link (macOS, Windows)."""

    def test_other_casing_of_the_project_path_uses_the_link(self):
        real = self.tmp / "CaseProj"
        real.mkdir()
        other = self.tmp / "caseproj"
        if not other.exists():
            self.skipTest("case-sensitive filesystem")
        self.link(real, "alice")
        env = accounts.github_env(self.base(), other)
        self.assertEqual(env["GH_TOKEN"], ALICE)
        self.assertEqual(env["ATTA_GITHUB_ROOT"], accounts.canonical_root(real))
        github.run(["api", "user"], cwd=other)
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "alice")
        accounts.remove_github_link(other)             # same folder: unlinks the stored one
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["github"], {})

    def test_a_stored_root_that_no_longer_exists_is_skipped(self):
        gone = self.tmp / "gone"
        gone.mkdir()
        self.link(gone, "alice")
        shutil.rmtree(gone)
        self.assertEqual(accounts.github_env(self.base(), self.a), self.base())


class TokenRefreshTest(GhBase):
    """A4: a cached token lives a few minutes and never survives an auth failure."""

    def setUp(self):
        super().setUp()
        self.now = [1000.0]
        patcher = mock.patch.object(accounts, "_clock", lambda: self.now[0])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.link(self.a, "alice")

    def rotate(self, token):
        self.set_state(accounts={"alice": token})

    def test_the_cache_expires_and_a_renewed_login_is_picked_up(self):
        accounts.github_env(self.base(), self.a)
        self.now[0] += accounts.TOKEN_TTL_S - 1
        accounts.github_env(self.base(), self.a)
        self.assertEqual(len(self.calls_of("auth", "token")), 1)
        self.rotate("tok-alice-NEW-3333")
        self.now[0] += 2
        env = accounts.github_env(self.base(), self.a)
        self.assertEqual(env["GH_TOKEN"], "tok-alice-NEW-3333")
        self.assertEqual(len(self.calls_of("auth", "token")), 1)   # rotate() reset the call log

    def test_an_environment_prepared_long_ago_is_not_reused(self):
        env = accounts.github_env(self.base(), self.a)
        self.assertEqual(accounts.github_env(env, self.a), env)
        self.assertNotIn("tok-alice", json.dumps({k: v for k, v in env.items()
                                                  if k != "GH_TOKEN"}))
        self.rotate("tok-alice-NEW-3333")
        self.now[0] += accounts.TOKEN_TTL_S + 1
        self.assertEqual(accounts.github_env(env, self.a)["GH_TOKEN"], "tok-alice-NEW-3333")

    def test_an_auth_failure_drops_the_cached_token(self):
        github.run(["api", "user"], cwd=self.a)
        self.rotate("tok-alice-NEW-3333")        # the old one is now revoked
        self.set_state(accounts={"alice": "tok-alice-NEW-3333"})
        with self.assertRaises(github.GhError):  # still sends the old, cached one
            github.run(["api", "user"], cwd=self.a)
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "unknown")
        github.run(["api", "user"], cwd=self.a)  # same instant: re-asked after the failure
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "alice")
        self.assertEqual(len(self.calls_of("auth", "token")), 1)   # asked again after the failure

    def test_a_conductor_without_cwd_refreshes_its_process_environment(self):
        os.environ.update(accounts.github_env(os.environ, self.a))
        self.rotate("tok-alice-NEW-3333")
        self.now[0] += accounts.TOKEN_TTL_S + 1
        github.run(["api", "user"])
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "alice")
        self.assertEqual(os.environ["GH_TOKEN"], "tok-alice-NEW-3333")   # git sees it too


class NestedProjectTest(GhBase):
    """A5: only a root and its job worktrees map to the root; a nested repo is its own project."""

    def test_a_nested_independent_repo_does_not_take_the_parents_link(self):
        self.link(self.a, "alice")
        nested = self.a / "vendor" / "lib"
        nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(nested)], check=True)
        github.run(["api", "user"], cwd=nested)
        self.assertIsNone(self.calls()[-1][1]["gh_token_login"])
        self.link(nested, "bob")
        github.run(["api", "user"], cwd=nested)
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "bob")

    def test_a_deep_folder_of_a_job_worktree_maps_to_the_root(self):
        self.link(self.a, "alice")
        deep = self.a / ".worktrees" / "7-algo" / "src" / "pkg"
        deep.mkdir(parents=True)
        github.run(["api", "user"], cwd=deep)
        self.assertEqual(self.calls()[-1][1]["gh_token_login"], "alice")


class PreexistingGitConfigTest(GhBase):
    def test_a_then_b_then_unlinked_restores_the_original_environment_exactly(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        c = self.tmp / "proj-c"
        c.mkdir()
        base = self.base(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="a.b", GIT_CONFIG_VALUE_0="c",
                         GIT_CONFIG_KEY_1="d.e", GIT_CONFIG_VALUE_1="f")
        env = accounts.github_env(accounts.github_env(base, self.a), self.b)
        self.assertEqual(env["GIT_CONFIG_COUNT"], "6")
        self.assertEqual(accounts.github_env(env, c), base)


@unittest.skipIf(os.name == "nt" or shutil.which("git") is None, "POSIX git only")
class RealGitHelperTest(GhBase):
    def test_a_gh_path_with_spaces_answers_git_credential_fill(self):
        folder = self.tmp / "con espacios 'y comillas'"
        folder.mkdir()
        script = folder / "gh"
        script.write_text(
            "#!/bin/sh\n"
            'if [ "$1 $2" = "auth token" ]; then echo tok-real-9999; exit 0; fi\n'
            'if [ "$1 $2" = "auth git-credential" ]; then cat >/dev/null; '
            'echo username=x-access-token; echo "password=$GH_TOKEN"; exit 0; fi\n'
            "exit 1\n", encoding="utf-8")
        script.chmod(0o755)
        self.link(self.a, "alice")
        with mock.patch.dict(os.environ, {"ATTA_GH": str(script)}):
            env = accounts.github_env(self.base(ATTA_GH=str(script)), self.a)
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        done = subprocess.run(["git", "credential", "fill"], env=env, capture_output=True,
                              text=True, input="protocol=https\nhost=github.com\n\n", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("password=tok-real-9999", done.stdout)
        self.assertIn("username=x-access-token", done.stdout)


if __name__ == "__main__":
    unittest.main()


class ScopeThreadsTest(GhBase):
    """S3: concurrent project scopes (the board's handler threads) never cross accounts."""

    def test_concurrent_scopes_never_cross_accounts(self):
        self.link(self.a, "alice")
        self.link(self.b, "bob")
        bad = []

        def work(root, want):
            for _ in range(10):
                with github.project_scope(root):
                    got = github.operator()
                if got != want:
                    bad.append((want, got))

        threads = [threading.Thread(target=work, args=args)
                   for args in ((self.a, "alice"), (self.b, "bob"), (self.tmp, "activa"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(bad, [])
        self.assertIsNone(github._SCOPE.get())
