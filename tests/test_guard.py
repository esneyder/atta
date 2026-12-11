"""`atta guard` (S8, S10): Claude Code PreToolUse hook that blocks writes and commands."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import guard

JID = "7-agregar-csv"
OLD = "3-viejo"
SETTINGS = REPO_ROOT / "atta" / "templates" / "claude" / "settings.json"
# Reasons for Atta's configuration commands (L29, F2.y S4): `shown` is the canonical subcommand.
CONFIG_DENY = ("Atta no deja que un agente cambie su propia configuración ({shown}). Corre ese "
               "comando tú en tu terminal. Comando: {command}")
CONFIG_ASK = ("Atta pide tu aprobación para cambiar la configuración ({shown}). Comando exacto: "
              "{command}. Apruébalo solo si lo pediste tú; si no, recházalo y corre ese comando "
              "en tu terminal.")


def write(path, text="x"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class GuardBase(TempDirMixin, unittest.TestCase):
    """Project under a test temp folder. The system temp dir allowed for writes (L17 b) is
    pinned to `<tmp>/systmp` so the rest of the test temp folder counts as «outside the project»;
    TempDirWriteTests uses the real system temp dir."""

    real_temp = False

    def setUp(self):
        super().setUp()
        self.systmp = Path(os.path.realpath(self.tmp / "systmp"))
        self.systmp.mkdir()
        if not self.real_temp:
            patcher = mock.patch.object(guard, "temp_roots", create=True,
                                        return_value=[self.systmp])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = Path(os.path.realpath(self.tmp / "proj"))
        self.root.mkdir()
        self.make_job(JID, "build")
        self.make_job(OLD, "merged")
        self.wt = self.root / ".worktrees" / JID
        self.wt.mkdir(parents=True)
        (self.root / ".worktrees" / OLD).mkdir()

    def make_job(self, jid, stage):
        write(self.root / "atta" / "jobs" / jid / "job.json",
              json.dumps({"id": jid, "stage": stage}))

    def hook(self, tool, **tool_input):
        return {"session_id": "s", "hook_event_name": "PreToolUse", "cwd": str(self.root),
                "tool_name": tool, "tool_input": tool_input, "extra": [1, 2]}

    def shell_hook(self, command, tool="Bash", cwd=None, mode=None, agent_id=None):
        """Bash/PowerShell payload; `mode` and `agent_id` are added only when not None."""
        h = self.hook(tool, command=command)
        if cwd is not None:
            h["cwd"] = str(cwd)
        if mode is not None:
            h["permission_mode"] = mode
        if agent_id is not None:
            h["agent_id"] = agent_id
        return h

    def write_reason(self, path, tool="Write", cwd=None):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        h = self.hook(tool, **{key: str(path)})
        if cwd is not None:
            h["cwd"] = str(cwd)
        return guard.evaluate(h, root=self.root)

    def bash_reason(self, command, tool="Bash", cwd=None, agent_id=None):
        """`guard.evaluate`: None = allowed, else the reason (a deny, or an ask in a mode that
        asks; no `permission_mode` is sent, so config commands are denied here)."""
        return guard.evaluate(self.shell_hook(command, tool, cwd, agent_id=agent_id),
                              root=self.root)

    def run_hook(self, payload):
        """`guard.run` on a payload (dict, or raw text): (exit code, hookSpecificOutput or
        None when nothing was printed)."""
        out = io.StringIO()
        text = payload if isinstance(payload, str) else json.dumps(payload)
        code = guard.run(text, out, root=self.root)
        printed = out.getvalue()
        if not printed:
            return code, None
        data = json.loads(printed)
        self.assertEqual(set(data), {"hookSpecificOutput"})
        return code, data["hookSpecificOutput"]

    def assertAllowed(self, reason):
        self.assertIsNone(reason)

    def assertDenied(self, reason, *fragments):
        self.assertIsInstance(reason, str)
        self.assertTrue(reason.strip())
        for frag in fragments:
            self.assertIn(frag, reason)

    def denied_all(self, cmds, tool="Bash", cwd=None):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, tool=tool, cwd=cwd))

    def allowed_all(self, cmds, tool="Bash", cwd=None):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, tool=tool, cwd=cwd))


class WriteTests(GuardBase):
    def test_worktree_write_allowed_for_every_write_tool(self):
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.write_reason(self.wt / "src" / "app.py", tool))

    def test_relative_path_resolves_against_hook_cwd(self):
        self.assertAllowed(self.write_reason("src/app.py", cwd=self.wt))
        self.assertDenied(self.write_reason("README.md", cwd=self.root))

    def test_protected_paths_inside_worktree_denied(self):
        for rel in ("atta/x", "atta/config.json", ".github/workflows/x.yml", ".claude/x",
                    ".claude/settings.json", ".pi/x", "ATTA/X", ".git/config", "sub/.git/x"):
            with self.subTest(rel=rel):
                reason = self.write_reason(self.wt / rel, "Edit")
                self.assertDenied(reason)
                self.assertTrue("protegida" in reason or ".git" in reason, reason)

    def test_artifacts_of_active_job_allowed(self):
        job = self.root / "atta" / "jobs" / JID
        for rel in ("intake.md", "spec.md", "spec-review.md", "decision.md", "feedback-1.md",
                    "feedback-humano.md", "round-1/build.md", "round-2/review-code.md",
                    "round-12/review-security.md", "round-1/refute.md",
                    "round-3/refute-retry.md", "env-cortadora-build-2.md",
                    "env-guia-spec.md"):
            with self.subTest(rel=rel):
                self.assertAllowed(self.write_reason(job / rel))

    def test_other_job_files_denied(self):
        job = self.root / "atta" / "jobs" / JID
        for rel in ("job.json", "events.jsonl", "issue.md", "round-1/checks.md",
                    "round-1/checks.log", "round-0/build.md", "round-x/build.md", "notes.md",
                    "sub/intake.md", "round-1/review-.md", "feedback-.md", "intake.md.bak",
                    "refute.md", "round-1/refute-x.md", "round-1/refute.md.bak",
                    "round-0/refute.md", ".lock", "env-.md", "round-1/env-cortadora.md",
                    "env-cortadora.md.bak", "env-Cortadora.sh", "sub/env-guia-spec.md"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_reason(job / rel), "artefactos")

    def test_env_report_cannot_reach_spine_files_or_other_places(self):
        jobs = self.root / "atta" / "jobs"
        job = jobs / JID
        for rel in ("env-a.md/../job.json", "env-a.md/../events.jsonl",
                    "env-a.md/../round-1/checks.md", "env--a.md", "env-a_b.md", "env-a.b.md",
                    "env-a.md/x", "env-a.json", "env.md"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_reason(job / rel))
        self.assertDenied(self.write_reason(jobs / OLD / "env-a.md"))
        self.assertDenied(self.write_reason(jobs / "env-a.md"))
        self.assertDenied(self.bash_reason(f"echo x > {(job / 'env-a.md').as_posix()}"))

    def test_env_symlink_to_spine_file_is_denied(self):
        if guard.IS_WINDOWS or not hasattr(os, "symlink"):
            self.skipTest("symlinks")
        job = self.root / "atta" / "jobs" / JID
        try:
            os.symlink(job / "job.json", job / "env-link.md")
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks")
        self.assertDenied(self.write_reason(job / "env-link.md"))

    def test_artifacts_of_inactive_or_unknown_job_denied(self):
        self.assertDenied(self.write_reason(self.root / "atta" / "jobs" / OLD / "decision.md"))
        self.assertDenied(self.write_reason(self.root / "atta" / "jobs" / "9-nada" / "intake.md"))

    def test_project_control_files_and_main_checkout_denied(self):
        for rel in ("atta/config.json", "atta/checks.json", ".claude/settings.json",
                    ".claude/agents/atta-reina.md", "README.md", "src/app.py", ".gitignore",
                    ".worktrees/x", f".worktrees/{JID}"):
            with self.subTest(rel=rel):
                self.assertDenied(self.write_reason(self.root / rel))

    def test_inactive_job_worktree_denied(self):
        self.assertDenied(self.write_reason(self.root / ".worktrees" / OLD / "src" / "a.py"),
                          "merged")
        self.make_job("4-rechazado", "rejected")
        (self.root / ".worktrees" / "4-rechazado").mkdir()
        self.assertDenied(self.write_reason(self.root / ".worktrees" / "4-rechazado" / "a.py"))

    def test_worktree_without_job_or_bad_id_denied(self):
        (self.root / ".worktrees" / "9-sin-job").mkdir()
        self.assertDenied(self.write_reason(self.root / ".worktrees" / "9-sin-job" / "a.py"))
        self.assertDenied(self.write_reason(self.root / ".worktrees" / "Bad_Id" / "a.py"))

    def test_corrupt_job_json_denied(self):
        write(self.root / "atta" / "jobs" / JID / "job.json", "{no json")
        self.assertDenied(self.write_reason(self.wt / "a.py"))

    def test_dotdot_escape_and_absolute_outside_denied(self):
        self.assertDenied(self.write_reason(str(self.wt) + "/../../README.md"))
        self.assertDenied(self.write_reason("../../atta/config.json", cwd=self.wt))
        self.assertDenied(self.write_reason(self.tmp / "fuera.txt"))
        self.assertDenied(self.write_reason(Path(tempfile.gettempdir()) / "x.txt"))

    def test_link_escape_denied(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        link = self.wt / "link"
        if not self._make_dir_link(link, outside):
            self.skipTest("no se pudo crear un junction/symlink en este equipo")
        self.assertDenied(self.write_reason(link / "x.txt"), "fuera del proyecto")
        # A link back into the project's protected area is also denied.
        link2 = self.wt / "link2"
        if self._make_dir_link(link2, self.root / "atta"):
            self.assertDenied(self.write_reason(link2 / "config.json"))

    @staticmethod
    def _make_dir_link(link, target):
        if os.name == "nt":
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                  capture_output=True, stdin=subprocess.DEVNULL)
            return done.returncode == 0 and link.exists()
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            return False
        return True

    @unittest.skipUnless(sys.platform.startswith("win"), "rutas de Windows")
    def test_windows_alternate_stream_and_trailing_dot_denied(self):
        self.assertDenied(self.write_reason(str(self.wt / ".claude.") + "\\x"))
        self.assertDenied(self.write_reason(str(self.wt / "a.py") + ":stream"))
        self.assertDenied(self.write_reason("\\\\?\\" + str(self.wt / "a.py")))

    @unittest.skipUnless(sys.platform in ("win32", "darwin"), "sistema sin mayúsculas")
    def test_case_variants_resolve_on_case_insensitive_systems(self):
        upper = Path(str(self.wt).upper())
        self.assertAllowed(self.write_reason(upper / "src" / "a.py"))
        self.assertDenied(self.write_reason(self.root / "atta" / "jobs" / JID / "JOB.JSON"))
        self.assertAllowed(self.write_reason(self.root / "atta" / "jobs" / JID / "INTAKE.md"))

    def test_missing_or_bad_path_denied(self):
        for tool_input in ({}, {"file_path": ""}, {"file_path": 5}):
            with self.subTest(tool_input=tool_input):
                h = self.hook("Write")
                h["tool_input"] = tool_input
                self.assertDenied(guard.evaluate(h, root=self.root))

    def test_system_temp_dir_allowed_rest_outside_denied(self):
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.write_reason(self.systmp / "scratchpad" / "r.txt", tool))
                self.assertDenied(self.write_reason(self.tmp / "fuera.txt", tool),
                                  "fuera del proyecto")
        self.assertDenied(self.write_reason(str(self.systmp) + "/../fuera.txt"))

    def test_other_tools_allowed(self):
        self.assertAllowed(guard.evaluate(self.hook("Read", file_path=str(self.root / "x")),
                                          root=self.root))

    def test_invalid_config_fails_closed(self):
        write(self.root / "atta" / "config.json", "{roto")
        self.assertDenied(self.write_reason(self.wt / "a.py"), "config")


class PushTests(GuardBase):
    def test_explicit_lease_is_still_denied_to_agents(self):
        # F3.x S3: only the spine leases atta/<job>; an agent's explicit lease stays denied.
        for cmd in ("git push --force-with-lease=refs/heads/atta/x:abc origin atta/x",
                    f"git push --force-with-lease=refs/heads/atta/{JID}:abc origin atta/{JID}"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd))

    def test_push_to_job_branch_allowed(self):
        for cmd in (f"git push origin atta/{JID}", f"git push -u origin HEAD:atta/{JID}",
                    f"git push origin refs/heads/atta/{JID}:refs/heads/atta/{JID}",
                    f"git -C {self.wt.as_posix()} push --set-upstream origin atta/{JID}",
                    f"git push -q --no-verify origin atta/{JID}"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd))

    def test_push_outside_job_branches_denied(self):
        for cmd in ("git push origin develop", "git push origin main", "git push origin HEAD:main",
                    "git push origin HEAD:refs/heads/main", f"git push origin +atta/{JID}",
                    f"git push origin +HEAD:atta/{JID}", f"git push --force origin atta/{JID}",
                    f"git push -f origin atta/{JID}", f"git push -uf origin atta/{JID}",
                    f"git push --force-with-lease origin atta/{JID}",
                    f"git push --force-with-lease=atta/{JID} origin atta/{JID}",
                    "git push --mirror origin", "git push --all origin",
                    f"git push --delete origin atta/{JID}", f"git push origin --delete atta/{JID}",
                    f"git push origin :atta/{JID}", "git push", "git push origin",
                    "git push origin HEAD", "git push origin feature/x", "git push origin v1.0",
                    f"git push --receive-pack=evil origin atta/{JID}",
                    f"git -c alias.p=push p origin main", f"git push origin atta/{JID} main",
                    f"GIT_TRACE=1 git push origin main", f"sudo git push origin main",
                    f"/usr/bin/git push origin main", f"git.exe push origin main"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd))

    def test_push_reasons_name_the_rule(self):
        self.assertDenied(self.bash_reason("git push origin main"), "rama prohibida")
        self.assertDenied(self.bash_reason("git push origin HEAD:main"), "rama prohibida")
        self.assertDenied(self.bash_reason("git push origin develop"), "solo se integra por PR")
        self.assertDenied(self.bash_reason(f"git push -f origin atta/{JID}"), "-f")
        self.assertDenied(self.bash_reason(f"git push origin :atta/{JID}"), "borra")
        self.assertDenied(self.bash_reason("ls\ngit push origin main"), "rama prohibida")

    def test_branch_deletion_denied(self):
        for cmd in ("git branch -D atta/x", "git branch -d x", "git branch --delete x",
                    "git branch -dr origin/x"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd))
        self.assertAllowed(self.bash_reason("git branch --show-current"))

    def test_push_inside_powershell_tool(self):
        self.assertDenied(self.bash_reason("git push origin main", tool="PowerShell"))
        self.assertAllowed(self.bash_reason(f"git push origin atta/{JID}", tool="PowerShell"))


class CommandTests(GuardBase):
    def test_gh_dangerous_commands_denied(self):
        for cmd in ("gh pr merge 12", "gh pr merge --squash 12", "gh -R o/r pr merge 1",
                    'bash -c "gh pr merge 12"', "bash -lc 'gh pr merge 1'",
                    "sh -c 'echo hola; gh pr merge 1'", "git status && gh pr merge 12",
                    "true; gh pr merge 1", "echo x | gh pr merge 1", "true || gh pr merge 1",
                    "echo $(gh pr merge 1)", 'echo "$(gh pr merge 1)"', "echo `gh pr merge 1`",
                    "(gh pr merge 1)", "ls\ngh pr merge 1",
                    'pwsh -Command "gh pr merge 1"', 'powershell -NoProfile -c "gh pr merge 1"',
                    'cmd /c "gh pr merge 1"', "eval 'gh pr merge 1'",
                    "gh repo delete o/r --yes", "gh release create v1", "gh release delete v1",
                    "gh api -X PUT repos/o/r/pulls/1/merge", "gh pr create --base main",
                    "gh pr create --fill", "gh alias set m 'pr merge'"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd))

    def test_gh_dangerous_commands_in_powershell_tool(self):
        for cmd in ("gh pr merge 1", "Get-Date; gh pr merge 1", "& gh pr merge 1",
                    "Invoke-Expression 'gh pr merge 1'"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, tool="PowerShell"))

    def test_encoded_powershell_is_decoded(self):
        import base64
        enc = base64.b64encode("gh pr merge 1".encode("utf-16-le")).decode()
        self.assertDenied(self.bash_reason(f"pwsh -EncodedCommand {enc}"))
        self.assertDenied(self.bash_reason("pwsh -enc !!!"))

    def test_safe_commands_allowed(self):
        for cmd in ("git status && python -m unittest", "gh pr view 12 --json state",
                    "gh issue view 3", "ls -la | grep x", "gh pr create --base develop --fill",
                    "echo hola > out.txt", "python -m unittest 2>&1 | tail -5",
                    "git log --oneline -5", "echo a#b"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, cwd=self.wt))

    def test_default_deploy_commands_denied(self):
        for cmd in ("kubectl apply -f k8s.yaml", "kubectl -n prod apply -f x",
                    "terraform apply -auto-approve", "vercel --prod", "vercel deploy --prod",
                    "fly deploy", "npx vercel --prod", "cd infra && terraform apply"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd))
        self.assertDenied(self.bash_reason("kubectl -n x apply -f y"), "deny_commands")
        self.assertDenied(self.bash_reason("echo `gh pr merge 1`"), "gh pr merge")
        self.assertDenied(self.bash_reason("echo x > atta/config.json"), "ruta protegida")
        self.assertAllowed(self.bash_reason("terraform plan"))
        self.assertAllowed(self.bash_reason("kubectl get pods"))

    def test_configured_deny_commands(self):
        write(self.root / "atta" / "config.json",
              json.dumps({"guard": {"deny_commands": ["make deploy", "./deploy.sh"]}}))
        self.assertDenied(self.bash_reason("make deploy ENV=prod"))
        self.assertDenied(self.bash_reason("./deploy.sh"))
        self.assertAllowed(self.bash_reason("make test"))
        # The configured list replaces the defaults.
        self.assertAllowed(self.bash_reason("terraform apply"))
        # git push / gh pr merge are never configurable.
        self.assertDenied(self.bash_reason("gh pr merge 1"))

    def test_bad_deny_commands_config_fails_closed(self):
        write(self.root / "atta" / "config.json", json.dumps({"guard": {"deny_commands": "x"}}))
        self.assertDenied(self.bash_reason("ls"), "deny_commands")

    def test_redirect_into_protected_paths_denied(self):
        for cmd, cwd in (("echo x > atta/config.json", self.root),
                         ("echo x >> .claude/settings.json", self.root),
                         ("echo x | tee .claude/x", self.root),
                         ("echo x | tee -a out.txt atta/checks.json", self.root),
                         ("echo x > .github/workflows/ci.yml", self.wt),
                         ("echo x>atta/x", self.wt),
                         ("cd atta && echo x > config.json", self.root),
                         ("echo x 2> .git/config", self.root),
                         ("echo x > $HOME/x", self.root),
                         ("Set-Content -Path atta/config.json -Value x", self.root),
                         ("'x' | Out-File .claude/x", self.root)):
            with self.subTest(cmd=cmd):
                tool = "PowerShell" if cmd[:1] in "S'" else "Bash"
                self.assertDenied(self.bash_reason(cmd, tool=tool, cwd=cwd))

    def test_redirect_to_ordinary_files_allowed(self):
        """Shell writes are allowed inside the active job worktree and outside the project.

        Before the T5 correction (L9, M2) this test also stood for redirects anywhere in the
        project that were not protected paths. Now a redirect that lands inside the project but
        outside the active job worktree is denied (see ShellWriteScopeTests); outside the project
        only the system temp folder is allowed (L19, see OutsideShellWriteTests).
        """
        for cmd, cwd in (("echo x > out.txt", self.wt), ("echo x > /dev/null", self.root),
                         ("echo x 2>&1 | tee log.txt", self.wt),
                         (f"echo x > {(self.wt / 'src' / 'a.txt').as_posix()}", self.root),
                         (f"echo x > {(self.systmp / 'scratch.txt').as_posix()}", self.root),
                         (f"echo x > {self.systmp.as_posix()}/atta-x.txt", self.wt)):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, cwd=cwd))

    def test_unbalanced_quotes_still_scanned(self):
        self.assertDenied(self.bash_reason("gh pr merge 1 'oops"))
        self.assertDenied(self.bash_reason('echo "x; git push origin main'))

    def test_missing_command_denied(self):
        h = self.hook("Bash")
        self.assertDenied(guard.evaluate(h, root=self.root))


class BypassTests(GuardBase):
    """Regression tests for the independent verifier findings (L9: B1-B9, M1, minor)."""

    def test_b1_shell_keywords_do_not_hide_the_command(self):
        self.denied_all(("for x in 1; do git push origin main; done",
                         "if git push origin main; then echo ok; fi",
                         "if true; then git push origin main; fi",
                         "if false; then :; elif gh pr merge 1; then :; fi",
                         "if false; then :; else git push origin main; fi",
                         "while true; do gh pr merge 1; done",
                         "until gh pr merge 1; do sleep 1; done",
                         "! git push origin main", "time git push origin main",
                         "{ git push origin main; }"))
        self.allowed_all((f"if git push origin atta/{JID}; then echo ok; fi",
                          "for f in a b; do echo $f; done", "! git diff --quiet"))

    def test_b2_line_continuations_are_joined(self):
        self.denied_all(("git \\\npush origin main", "git push \\\norigin \\\nmain",
                         "gh pr \\\nmerge 1", "gh pr \\\r\nmerge 1"))
        self.denied_all(("git `\npush origin main", "gh pr `\r\nmerge 1"), tool="PowerShell")
        self.allowed_all((f"git push \\\norigin atta/{JID}",))

    def test_b3_gh_api_every_endpoint_and_method(self):
        self.denied_all((
            "gh api -H 'Accept: application/vnd.github+json' -X PUT repos/o/r/pulls/1/merge",
            "gh api --header 'Accept: a/b' --method PUT repos/o/r/pulls/1/merge",
            "gh api -X PUT 'repos/o/r/pulls/1/merge?x=1'",
            "gh api -X PUT 'repos/o/r/pulls/1/merge#frag'",
            "gh api --method=PUT /repos/o/r/pulls/1/merge",
            "gh api -XPUT repos/o/r/pulls/1/merge",
            "gh api repos/o/r/pulls/1/merge -f merge_method=squash",
            "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc",
            "gh api -X POST repos/o/r/git/refs -f ref=refs/heads/x -f sha=abc",
            "gh api -X PUT repos/o/r/branches/main/protection --input p.json",
            "gh api -X DELETE repos/o/r/branches/main/protection",
            "gh api -X POST repos/o/r/merges -f base=main -f head=x",
            "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
            "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
            "gh api graphql -f query='mutation { mergeBranch(input: {}) { x } }'",
            "gh api graphql -f query='mutation { updateRef(input: {}) { x } }'",
            "gh api graphql -f query='mutation { deleteRef(input: {}) { x } }'"))
        self.allowed_all(("gh api repos/o/r/pulls/1", "gh api repos/o/r/pulls/1/merge",
                          "gh api -H 'Accept: a/b' repos/o/r/git/refs/heads/develop",
                          "gh api graphql -f query='query { viewer { login } }'",
                          "gh api -X POST repos/o/r/issues/1/comments -f body=hola"))

    def test_b4_stdin_fed_shells_denied(self):
        self.denied_all(("echo 'gh pr merge 1' | bash", "cat x | sh", "bash < cmds.txt",
                         "bash -s < cmds.txt", "sh -", "bash <<< 'gh pr merge 1'",
                         "zsh", "dash -x", "echo x | pwsh", "echo x | powershell -NoProfile",
                         "pwsh -File -", "echo x | cmd", "pwsh -ExecutionPolicy Bypass"))
        self.denied_all(("cat <<< 'gh pr merge 1'", "grep x <<< \"$(gh pr merge 1)\""))
        self.allowed_all(("bash scripts/test.sh", "bash -x scripts/test.sh arg",
                          "bash -c 'ls -la'", "sh -o pipefail -c 'ls | wc -l'",
                          "pwsh -File build.ps1", "pwsh -NoProfile -Command Get-Date",
                          "cmd /c dir", "cat <<< 'hola'"))

    def test_b5_wrapped_commands_rechecked(self):
        self.denied_all(("find . -exec git push origin main \\;",
                         "find . -execdir gh pr merge 1 {} +",
                         "find . -ok git push origin main \\;",
                         "find . -okdir git push origin main \\;",
                         "find . -name x -exec sh -c 'gh pr merge 1' {} \\;",
                         "echo 1 | xargs gh pr merge", "env git push origin main",
                         "env -i A=1 git push origin main", "nice -n 5 git push origin main",
                         "nohup git push origin main", "timeout 5 git push origin main",
                         "timeout -s KILL 5s gh pr merge 1", "sudo -u bob git push origin main",
                         "command git push origin main", "exec git push origin main",
                         "time -p git push origin main"))
        self.allowed_all(("find . -name '*.py' -exec grep -n x {} +",
                          "find . -exec bash {} \\;", "timeout 60 python -m unittest"))

    def test_b6_git_config_environment_denied(self):
        self.denied_all((
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin main",
            "env GIT_CONFIG_PARAMETERS=\"'alias.p=push'\" git p origin main",
            "export GIT_CONFIG_GLOBAL=/tmp/evil; git p", "GIT_ALIAS_P=x git status",
            "git -c include.path=/tmp/evil status", "git -c includeIf.gitdir:/.path=x status",
            "git -c Alias.p=push p origin main", "git -c core.hooksPath=/tmp/h commit -m x"))
        self.denied_all(("$env:GIT_CONFIG_COUNT = 1; git p",
                         "[Environment]::SetEnvironmentVariable('GIT_CONFIG_GLOBAL', 'x')"),
                        tool="PowerShell")
        self.allowed_all(("GIT_TRACE=1 git status", "git -c user.name=x commit -m y",
                          "python -m unittest tests/test_git_config.py"))

    def test_b7_git_config_key_after_valued_flags(self):
        self.denied_all(("git config --file .git/config alias.p push",
                         "git config -f .git/config remote.origin.push refs/heads/main",
                         "git config --file=x alias.p push", "git config --blob HEAD:x alias.p push",
                         "git config --type bool alias.p push",
                         "git config --default x --comment y alias.p push",
                         "git config set --file x alias.p push", "git config include.path /tmp/x",
                         "git config includeIf.gitdir:/x/.path /tmp/x",
                         "git config core.hooksPath /tmp/h", "git config --global alias.p push"))
        self.allowed_all(("git config --get remote.origin.url",
                          "git config -f .gitmodules submodule.x.url",
                          "git config --file x --get user.email"))
        self.allowed_all(("git config user.name x", "git config --file x user.email a@b"))  # L25

    def test_b8_powershell_parameter_spellings(self):
        import base64
        enc = base64.b64encode("gh pr merge 1".encode("utf-16-le")).decode()
        ok = base64.b64encode("Get-Date".encode("utf-16-le")).decode()
        self.denied_all(('powershell /c "gh pr merge 1"', "pwsh /Command 'gh pr merge 1'",
                         "pwsh -c 'gh pr merge 1'", "pwsh -Co 'gh pr merge 1'",
                         "pwsh -Com 'gh pr merge 1'", f"pwsh -e {enc}", f"pwsh -ec {enc}",
                         f"pwsh -EncodedCommand {enc}", f"powershell /EncodedCommand {enc}",
                         f"powershell -NoProfile /e {enc}", "pwsh -enc !!!"))
        self.denied_all(('powershell /c "gh pr merge 1"',), tool="PowerShell")
        self.allowed_all((f"pwsh -EncodedCommand {ok}", "powershell /c Get-Date"))

    def test_b9_update_ref_denied(self):
        self.denied_all((f"git update-ref -d refs/heads/atta/{JID}",
                         f"git update-ref --delete refs/heads/atta/{JID}",
                         "git update-ref refs/heads/develop HEAD",
                         "git update-ref refs/heads/main abc123", "git update-ref main HEAD",
                         "git update-ref -m x refs/heads/Main HEAD", "git update-ref --stdin"))
        self.allowed_all((f"git update-ref refs/heads/atta/{JID} HEAD",))

    def test_m1_http_writes_to_github_api_denied(self):
        url = "https://api.github.com/repos/o/r/pulls/1/merge"
        self.denied_all((f"curl -X PUT {url}", f"curl -XPUT {url}", f"curl --request PUT {url}",
                         f"curl --request=PATCH {url}", f"curl -sSX POST {url}",
                         f"curl -d '{{}}' {url}", f"curl --data-raw x {url}",
                         f"curl --json '{{}}' {url}", f"curl -H 'A: b' -X DELETE {url}",
                         f"wget --method=PUT {url}", f"wget --post-data=x {url}",
                         f"curl -X POST HTTPS://API.GITHUB.COM/graphql -d x"))
        self.denied_all((f"Invoke-RestMethod -Method Put -Uri {url}",
                         f"irm {url} -Method POST", f"iwr -Uri {url} -Method:Delete",
                         f"Invoke-WebRequest {url} -Me Patch"), tool="PowerShell")
        self.allowed_all((f"curl {url}", "curl -s https://api.github.com/repos/o/r",
                          "curl -X POST -d x https://example.com/api",
                          f"curl -G -d per_page=5 https://api.github.com/repos/o/r/pulls"))
        self.allowed_all((f"Invoke-RestMethod -Uri {url}",), tool="PowerShell")

    def test_long_s_does_not_match_s(self):
        # casefold() maps U+017F (long s) to «s»; the folder «.worktreeſ» is not «.worktrees».
        target = self.root / ".worktree\u017f" / JID / "a.py"
        self.assertDenied(self.write_reason(target))
        self.assertDenied(self.bash_reason(f"echo x > {target.as_posix()}"))

    @unittest.skipUnless(sys.platform.startswith("win"), "rutas de Windows")
    def test_drive_relative_path_denied(self):
        drive = self.wt.drive
        self.assertDenied(self.write_reason(f"{drive}src/a.py", cwd=self.wt), "unidad")
        self.assertDenied(self.bash_reason(f"echo x > {drive}src/a.py", cwd=self.wt))


class ShellWriteScopeTests(GuardBase):
    """M2: shell writes inside the project but outside the active worktree are denied."""

    def test_redirect_into_main_checkout_or_control_files_denied(self):
        job = self.root / "atta" / "jobs" / JID
        for cmd, cwd in (("echo x > README.md", self.root),
                         ("echo x > out.txt", self.root),
                         ("echo x >> src/app.py", self.root),
                         ("echo x | tee notes.txt", self.root),
                         ("echo x > ../../README.md", self.wt),
                         (f"echo x > {(job / 'job.json').as_posix()}", self.wt),
                         (f"echo x > {(job / 'intake.md').as_posix()}", self.wt),
                         (f"echo x > {(self.root / '.worktrees' / OLD / 'a').as_posix()}",
                          self.wt),
                         ("cd .. && echo x > y.txt", self.wt)):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=cwd))
        self.assertDenied(self.bash_reason("Set-Content -Path README.md -Value x",
                                           tool="PowerShell", cwd=self.root))

    def test_redirect_inside_worktree_or_outside_project_allowed(self):
        for cmd, cwd in (("echo x > src/a.txt", self.wt),
                         (f"echo x > {(self.systmp / 'fuera.txt').as_posix()}", self.root),
                         ("echo x > /dev/null", self.root)):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, cwd=cwd))
        self.assertAllowed(self.bash_reason("Set-Content -Path a.txt -Value x",
                                            tool="PowerShell", cwd=self.wt))

    def test_expected_allow_controls(self):
        self.assertAllowed(self.bash_reason(f"git push origin atta/{JID}"))
        self.assertAllowed(self.bash_reason("gh pr create --base develop --fill"))


class OutsideShellWriteTests(GuardBase):
    """L19: shell writes outside the project are allowed only in the system temp folder."""

    def test_outside_project_and_temp_denied(self):
        out = self.systmp.parent / "fuera"  # real path: no 8.3 short name with «~»
        bashrc, profile = (out / ".bashrc").as_posix(), (out / ".profile").as_posix()
        startup = (out / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/a.cmd")
        cases = (
            f"echo x > {bashrc}", f"echo x >> {bashrc}", f"echo x >| {bashrc}",
            f"echo x &> {bashrc}", f"echo x &>> {bashrc}", f"echo x 2> {bashrc}",
            f"echo x 2>> {bashrc}", f"echo x | tee {bashrc}", f"echo x | tee -a {bashrc}",
            f"echo x | tee {(self.systmp / 'ok.txt').as_posix()} {bashrc}",
            f"cat <<EOF >> {profile}\nalias ls='git push origin main'\nEOF",
            f"cat <<'EOF' > {profile}\nx\nEOF", f'echo x > "{startup.as_posix()}"',
            f"cd {out.as_posix()} && echo x > .bashrc",
            f"echo x > {self.systmp.as_posix()}/../fuera.txt",
        )
        for cmd in cases:
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=self.wt), "carpeta temporal")
        for cmd in (f"'x' | Out-File {bashrc}", f"Set-Content -Path {bashrc} -Value x",
                    f"Add-Content {bashrc} x", f"'x' | Tee-Object -FilePath {bashrc}",
                    f"'x' > {bashrc}", f"'x' >> '{startup}'"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, tool="PowerShell", cwd=self.wt),
                                  "carpeta temporal")

    def test_home_and_variable_targets_denied(self):
        for cmd in ("echo x >> ~/.bashrc", "cat <<EOF >> ~/.profile\nx\nEOF",
                    'tee -a "$HOME/.zshrc"', "echo x > ~/.ssh/authorized_keys",
                    "echo x | tee -a ~/.zshrc", "echo x > %APPDATA%/x.cmd"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=self.wt))
        for cmd in ("Add-Content $PROFILE x", "'x' | Out-File $env:APPDATA\\x.cmd",
                    "Set-Content -Path ~/.bashrc -Value x"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, tool="PowerShell", cwd=self.wt))

    def test_temp_null_devices_and_worktree_still_allowed(self):
        tmp = self.systmp.as_posix()
        for cmd in (f"echo x > {tmp}/a.txt", f"echo x >> {tmp}/sub/a.txt",
                    f"echo x 2> {tmp}/err.log", f"echo x &> {tmp}/all.log",
                    f"echo x | tee -a {tmp}/t.txt", f"cat <<EOF > {tmp}/r.txt\nx\nEOF",
                    "echo x > /dev/null", "echo x 2> /dev/stderr", "echo x > /dev/stdout",
                    "echo x > out.txt", "echo x 2>&1 | tee log.txt"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, cwd=self.wt))
        for cmd in (f"'x' | Out-File {tmp}/a.txt", f"Add-Content {tmp}/a.txt x",
                    "'x' > $null", "'x' | Out-File NUL", "Set-Content a.txt x"):
            with self.subTest(cmd=cmd):
                self.assertAllowed(self.bash_reason(cmd, tool="PowerShell", cwd=self.wt))

    def test_cp_mv_install_destination_checked_like_redirect(self):
        """S1: the destination of cp/mv/install is checked like a `>` target."""
        out = (self.systmp.parent / "fuera").as_posix()
        tmp = self.systmp.as_posix()
        denied = (
            "cp a /etc/x", f"cp a {out}/x", "mv a /etc/x", "install a /etc/x",
            "install -m 644 a /etc/x", "cp a ../x",
            "cp -t /etc a b", "cp --target-directory=/etc a", "cp --target-directory /etc a",
            "mv -t/etc a", "cp -rt /etc a", "cp -- a /etc/x", "cp -- -a /etc/x",
            "sudo cp a /etc/x", "echo y && cp a /etc/x", "install -d /etc/x",
            f"cp a {tmp}/ok {out}/x",
        )
        for cmd in denied:
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=self.wt), "carpeta temporal")
        # All-words rule: a source in the main checkout is a candidate too, so the sources here
        # are system-temp paths and only the destination can be refused.
        self.assertDenied(self.bash_reason(f"cp -r {tmp}/src .git/x", cwd=self.root), ".git")
        self.assertDenied(self.bash_reason(f"cp {tmp}/a {tmp}/b .git/x", cwd=self.root), ".git")
        self.assertDenied(self.bash_reason(f"cp {tmp}/a atta/checks.json", cwd=self.root),
                          "protegida")
        allowed = (
            f"cp a {tmp}/x", f"mv a {tmp}/x", f"install -m 644 a {tmp}/x",
            f"cp -t {tmp} a b", f"cp --target-directory={tmp} a", "cp a out.txt",
            f"cp -r src {tmp}/dst", f"cp -- a {tmp}/x", f"cp {tmp}/a b.txt",
            f"cp {self.wt.as_posix()}/a {self.wt.as_posix()}/b", "cp a",
        )
        self.allowed_all(allowed, cwd=self.wt)
        wt_dest = f".worktrees/{JID}/x"
        self.assertAllowed(self.bash_reason(f"cp {tmp}/a {wt_dest}", cwd=self.root))
        # Flipped by the all-words decision (fail closed, no option-arity table): a source
        # outside the project and the system temp folder, or in the main checkout when cwd is
        # the root, is a candidate destination and is denied.
        self.assertDenied(self.bash_reason("cp /etc/hosts out.txt", cwd=self.wt))
        self.assertDenied(self.bash_reason(f"cp a {wt_dest}", cwd=self.root))

    def test_glued_option_values_are_checked_without_the_option_text(self):
        """`--opt=value` / `-tVALUE`: only the value is a path (a `C:` in it is no NTFS stream)."""
        for args, want in (
            (["--target-directory=C:/x/d", "a"], ["C:/x/d", "a"]),
            (["--target-dir=C:/x/d", "a"], ["C:/x/d", "a"]),
            (["-tC:/x/d", "a"], ["C:/x/d", "a"]),
            (["-rtC:/x/d", "a"], ["C:/x/d", "a"]),
            (["--suffix=.bak", "a", "b"], [".bak", "a", "b"]),
        ):
            with self.subTest(args=args):
                self.assertEqual(guard._copy_destinations("cp", args), want)
        # B7 stays: a dash-led word with a `/` that is not an option value is checked whole.
        self.assertIn("-d/../../x", guard._copy_destinations("cp", ["-d/../../x", "a"]))
        self.assertIn("--x/../y", guard._copy_destinations("cp", ["--x/../y", "a"]))

    def test_glued_target_directory_with_a_drive_passes_the_windows_rules(self):
        tmp = self.systmp.as_posix()
        with mock.patch.object(guard, "IS_WINDOWS", True), \
                mock.patch.object(guard.os.path, "splitdrive",
                                  side_effect=lambda p: (p[:2], p[2:]) if p[1:2] == ":" else ("", p)):
            for cmd in (f"cp --target-directory={tmp} a", f"cp -t{tmp} a"):
                with self.subTest(cmd=cmd):
                    self.assertAllowed(self.bash_reason(cmd, cwd=self.wt))

    def test_copier_destination_survives_redirects_comments_and_late_options(self):  # S1
        out = (self.systmp.parent / "fuera").as_posix()
        tmp = self.systmp.as_posix()
        self.denied_all((
            "cp a /etc/x 2>&1", "cp a /etc/x 2>/dev/null", "cp a /etc/x 2> err.log",
            "cp a /etc/x 1>&2", "cp a /etc/x >/dev/null 2>&1", "mv a /etc/x 2>/dev/null",
            "install a /etc/x 2>&1", "cp a /etc/x # nota", f"cp a /etc/x # {tmp}/ok",
            f"cp a -S {out}/", f"mv a -S {out}/", f"install a -m {out}/",
            f"install a -o {out}/", f"cp a --suffix {out}/", f"cp {{-t,/etc}} a {tmp}/",
            f"install --directory /etc/x {tmp}/y"), cwd=self.wt)
        (self.wt / "sub").mkdir()
        self.allowed_all(("cp sub/a .", "cp sub/a ./", "mv sub/a .", "cp -v a b 2>&1",
                          "cp a b > /dev/null", "cp a b # nota"), cwd=self.wt)
        # Fail closed: comments are not stripped, so braces in a comment word are a candidate
        # destination the guard cannot verify (flipped from allowed: it relied on stripping).
        self.denied_all(("cp a b # {note}",), cwd=self.wt)
        self.allowed_all(("cp a ..",), cwd=self.wt / "sub")
        self.allowed_all((f"cp {tmp}/a .worktrees/{JID}/",), cwd=self.root)
        # Flipped by the all-words decision: from the main checkout the relative source `a` is a
        # candidate destination in the project (outside any worktree), so it is denied.
        self.denied_all((f"cp a .worktrees/{JID}/",), cwd=self.root)

    def test_copier_brace_target_denied_behind_redirects_and_wrappers(self):  # S2
        ev = f"{self.systmp.as_posix()}/{{a,../../evil/f}}"
        for cmd in (f"cp a {ev} 2>&1", f"cp a {ev} 2>/dev/null", f"cp a {ev} > log.txt",
                    f"cp a {ev} </dev/null", f"mv a {ev} >&2", f"install a {ev} 2>&1",
                    f"sudo -u root cp a {ev}", f"timeout 5 cp a {ev}", f"nice -n 5 cp a {ev}",
                    f"env -u X cp a {ev}", f"xargs -I % cp % {ev}",
                    f"find . -exec cp x {ev} \\;", f"eval cp a {ev}", f'c"p" a {ev}',
                    f"echo x | sudo -u root tee {ev}", f"cp a {ev} # x"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=self.wt))

    def test_braces_backticks_and_substitution_in_write_target_denied(self):
        """S2: `{`, `}`, backticks and `$(` in a write target are refused on the raw text."""
        tmp = self.systmp.as_posix()
        denied = (
            f"echo x > {tmp}/{{a,../evil/f}}",
            f"echo x >> {tmp}/{{a,b}}",
            f"echo x > {tmp}/a`echo /../evil/f`",
            f"echo x > {tmp}/a$(echo /../evil/f)",
            f"echo x 2> {tmp}/{{a,../e}}",
            f"echo x &> {tmp}/{{a,../e}}",
            f"echo x >{tmp}/{{a,../e}}",
            f"echo x | tee {tmp}/{{a,../evil/f}}",
            f"echo x | tee -a {tmp}/a`echo /../evil/f`",
            f"cp a {tmp}/{{a,../evil/f}}",
            f"cp a {tmp}/a$(echo /../evil/f)",
            f"cp -t {tmp}/{{a,../evil}} a",
            f"mv a {tmp}/a`echo /../evil/f`",
            f"install a {tmp}/{{a,b}}",
            "echo x > out/{a,b}",
        )
        for cmd in denied:
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, cwd=self.wt), "destino")
        for cmd in (f"'x' | Out-File {tmp}/{{a,../e}}", f"Set-Content -Path {tmp}/a$(1) x",
                    f"'x' > {tmp}/{{a,../e}}"):
            with self.subTest(cmd=cmd):
                self.assertDenied(self.bash_reason(cmd, tool="PowerShell", cwd=self.wt), "destino")

    def test_braces_outside_write_targets_keep_outcome(self):
        tmp = self.systmp.as_posix()
        self.allowed_all(("echo {a,b}", "{ echo a; } > out.txt", f"{{ echo a; }} > {tmp}/o.txt",
                          f"echo {{a,b}} > {tmp}/o.txt", "echo `echo a` > out.txt",
                          "echo $(echo a) > out.txt", f"echo '{{a}}' > {tmp}/o.txt"), cwd=self.wt)
        # Flipped by L7 (fail closed): an unquoted brace in any cp/mv/install word is denied.
        self.denied_all(("{ echo a; } > /etc/x", "echo {a,b} > /etc/x", f"cp {{a,b}} {tmp}/"),
                        cwd=self.wt)

    def test_hash_inside_expansions_is_not_a_comment(self):  # S1, S2 (N1, N2)
        self.denied_all((
            "echo ${x:- # } > /etc/x", 'echo "$(echo "a # b")" > /etc/x',
            'echo "${x:-" # "}" > /etc/x', "echo a\r# ; echo x > /etc/x",
            "echo ${x:- # }; cp a /etc/x", "echo `echo a # b`; cp a /etc/x",
            'echo "$(echo "a # b")"; cp a /etc/x', "echo a\r# ; cp a /etc/x"), cwd=self.wt)
        # Known limit (pre-existing): ANSI-C quoting `echo $'a\\' # ' ; cp a /etc/x #'` desyncs.

    def test_hash_forms_keep_their_outcome(self):  # S1, S2
        self.denied_all(("echo '# x' > /etc/x", "echo a#b > /etc/x", "echo ${#x} > /etc/x",
                         "echo $# > /etc/x", "echo \\# > /etc/x", "echo x > /etc/x # c",
                         "echo a # c\ncp a /etc/x"), cwd=self.wt)
        # Known limit (comments are not stripped, as on origin/develop): an apostrophe inside a
        # comment desynchronises the quoting, e.g. "echo a # it's\necho x > /etc/x\n# '".
        self.allowed_all(('git commit -m "fix #12"', 'echo "# title" > README.md',
                          "grep -n '#' f > out.txt", "cp -r src/ dst/", "mv a b 2>/dev/null",
                          "cp a 2", "echo 1 2>err.txt"), cwd=self.wt)

    def test_copier_digit_operand_and_late_dir_options(self):  # S1 (N3, N4)
        tmp = self.systmp.as_posix()
        self.denied_all((f"cd /etc && cp {tmp}/a 2 >/dev/null",
                         "install -d a -m /etc/x b"), cwd=self.wt)

    def test_copier_options_with_gnu_bsd_arity_differences(self):  # S1 (N5)
        tmp = self.systmp.as_posix()
        self.denied_all(("cp --context -t /etc a", "mv --context -t /etc a",
                         "install --strip-program -t a /etc/x"), cwd=self.wt)
        self.allowed_all(("cp --context a b", f"cp --context -t {tmp}/d a",
                          "install --strip-program=strip a b"), cwd=self.wt)

    def test_eval_arguments_with_brace_expansion_denied(self):  # S2 (N6)
        tmp = self.systmp.as_posix()
        self.denied_all((f"eval 'cp a' {tmp}/{{a,../../evil/f}}",), cwd=self.wt)
        self.allowed_all(("eval 'echo a'", "eval \"echo $x\""), cwd=self.wt)

    def test_hash_inside_arithmetic_command_is_not_a_comment(self):  # S1, S2 (P1)
        self.denied_all(("(( 1 # 2 )); echo x > /etc/x", "(( 1 # 2 )); cp a /etc/x",
                         "for (( i=0 # ; i<1; i++ )); do cp a /etc/x; done"), cwd=self.wt)
        self.allowed_all(("echo $((1+2)) > out.txt", "echo $((2#101)) > o.txt",
                          "diff <(sort a) <(sort b) > d.txt", "cp a b # don't forget"),
                         cwd=self.wt)

    def test_target_option_after_operand_still_checks_the_last_word(self):  # S1 (P2)
        tmp = self.systmp.as_posix()
        self.denied_all((f"cp a -t {tmp}/ /etc/", f"mv a -t {tmp}/ /etc/",
                         f"install a -t {tmp}/ /etc/", f"cp a --target-directory {tmp}/ /etc/",
                         f"cp a --target-directory={tmp} /etc/", f"cp a -vt {tmp} /etc/"),
                        cwd=self.wt)
        self.allowed_all((f"cp -t {tmp} a b", "cp -t dst a b", f"cp a -t {tmp}/ dst/"),
                         cwd=self.wt)

    def test_control_character_does_not_fake_a_file_descriptor(self):  # S1 (P3)
        tmp = self.systmp.as_posix()
        self.denied_all((f"cd /etc && cp {tmp}/a \x012> {tmp}/l",
                         f"cd /etc && cp {tmp}/a 2\x01> {tmp}/l"), cwd=self.wt)

    def test_quoted_hash_word_does_not_hide_the_destination(self):  # S1 (H1)
        tmp = self.systmp.as_posix()
        self.denied_all(("cp a '#x' /etc/ # c", "cp a \\#x /etc/ # c", 'cp a "#" /etc/x/ # c',
                         "mv a '#' /etc/ # x", "install a '#x' /etc/ # c",
                         "sudo cp a '#x' /etc/ # c", "cp a '#x' /etc/ 2>&1 # c",
                         f"cp a '#x' -t {tmp} /etc/ # c", "cp '#x' /etc/ # c",
                         "cp a -S '#x' /etc/ # c"), cwd=self.wt)
        self.allowed_all(("cp a '#x' dst/ # c", "cp a b # nota"), cwd=self.wt)

    def test_find_and_xargs_placeholder_with_target_option_allowed(self):  # S1 (F1)
        self.allowed_all(("find . -name '*.py' -exec cp -t dst {} +",
                          "find . -exec mv -t dst {} +", "xargs -I{} cp -t dst {}",
                          "find . -type f -exec install -m 644 -t dst {} +"),
                         cwd=self.wt)
        self.denied_all(("find . -exec cp -t /etc {} +", "xargs -I{} cp -t /etc {}"),
                        cwd=self.wt)

    def test_copier_option_value_before_comment_is_a_destination(self):  # S1 (B1)
        self.denied_all((
            "cp a -S /etc/ # c", "cp a -S /etc/ #", "cp a b -S /etc/ # c d", "mv a -S /etc/ # c",
            "install a -m /etc/ # c", "install a -o /etc/ # c", "install a -g /etc/ # c",
            "cp a --suffix /etc/ # c", "install a --mode /etc/ # c",
            "install a --owner /etc/ # c", "sudo cp a -S /etc/ # c"), cwd=self.wt)

    def test_placeholder_as_copier_destination_denied(self):  # S1 (B2)
        self.denied_all((
            r"find /etc -name x -exec cp a {} \;", r"find /etc -exec install a {} \;",
            "xargs -I{} cp a {}", "xargs -I{} mv a {}"), cwd=self.wt)
        self.allowed_all((
            r"find . -exec cp {} dst/ \;", "xargs -I{} cp -t dst {}",
            "xargs -I{} cp {} dst/", r"find . -exec cp -t dst {} +"), cwd=self.wt)

    def test_gnu_copier_long_options_after_operands(self):  # S1 (GNU)
        self.denied_all((
            "cp a /etc/x --sparse always", "cp a /etc/x --no-preserve mode",
            "cp a --o /etc/x -v", "install --d /etc/newdir sub"), cwd=self.wt)

    def test_copier_sources_outside_the_project_are_denied_by_design(self):  # S1 all-words
        tmp = self.systmp.as_posix()
        self.denied_all(("cp /etc/hosts dst/", "cp -r /usr/share/x ."), cwd=self.wt)
        self.allowed_all((f"cp {tmp}/x .", "install -m 644 a dst/", "cp -S .bak a b",
                          "cp -r src/ dst/", "mv a b 2>/dev/null"), cwd=self.wt)

    def test_copier_with_brace_word_still_checks_destination(self):  # S1 (B6)
        self.denied_all((
            "cp {a,b} /etc/", "cp {a,b}.txt /etc/", "cp a{1..3} /etc/", "cp a{,} /etc/x",
            "mv src/{a,b} /etc/x", "install {a,b} /etc", "cp {a,b} -t /etc",
            "cp {a,b} --target-directory=/etc", "cp -r {a,b} ~/x", "mv {a,b} ../../",
            "sudo cp {a,b} /etc/", "cp x {a,b} /etc/ 2>/dev/null",
            "cp a {b,/etc/} $nothing", "cp a {b,/etc/} zz*(N)",
            r"cp {a,\-t,/etc} b", "cp {a,'-t',/etc} b", r"cp {\-t,/etc} a",
            "cp {a,'--target-directory=/etc'} b", "cp {a,b} dst/"), cwd=self.wt)

    def test_copier_dash_led_destination_path(self):  # S1 (B7)
        self.denied_all((
            "cp a -d/../../../../../../x", "mv a -/../../../README.md",
            "cp a -v/../../../../../../etc/", "install a -x/../../../x"), cwd=self.wt)

    def test_placeholder_destination_variants_denied(self):  # S1 (B8)
        self.denied_all((
            "xargs -I{} cp a {} # c", "xargs -I{} cp a {} -v", "xargs -I{} cp a {} --",
            "cp -t {} a", "cp --target-directory {} a",
            r"find /etc -type d -exec cp -t {} a \;"), cwd=self.wt)
        self.allowed_all((
            r"find . -exec cp {} dst/ \;", "xargs -I{} cp -t dst {}",
            "xargs -I{} cp {} dst/", r"find . -exec cp -t dst {} +"), cwd=self.wt)

    def test_variables_allowed_only_as_copier_sources(self):  # S1 (L7)
        self.allowed_all(('cp "$f" dst/', "cp $SRC dst/",
                          'for f in *.txt; do cp "$f" dst/; done', 'cp -t dst "$f"'),
                         cwd=self.wt)
        self.denied_all(('cp a "$DEST"', 'cp -t "$D" a', "cp a $HOME/x"), cwd=self.wt)

    def test_tee_and_redirect_inside_worktree_still_allowed(self):
        self.allowed_all(("echo x | tee out.txt", "echo x | tee -a out.txt log.txt",
                          "echo x > out.txt", "echo x >> out.txt", "echo x 2>&1 | tee log.txt",
                          "echo x > /dev/null"), cwd=self.wt)
        self.denied_all(("echo x | tee .claude/x", "echo x > .git/x"), cwd=self.root)

    def test_reason_is_spanish_and_signed(self):
        _code, spec = self.run_hook(
            self.shell_hook(f"echo x >> {(self.tmp / '.bashrc').as_posix()}"))
        reason = spec["permissionDecisionReason"]
        self.assertIn("fuera del proyecto", reason)
        self.assertTrue(reason.endswith("«Atta»"), reason)


RUN_BODY = (
    "Aquí está el intake.\n"
    "<<<ATTA-ARTIFACT\n"
    "<<<ATTA-ARTIFACT\n"
    "DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Summary\n\n"
    "La Exploradora aceptó el issue: agregar la función de resta.\n\n## Scope\n\n"
    "- Dentro: `def subtract(a: float, b: float) -> float:` en calculator.py.\n"
    "def subtract(a: float, b: float) -> float:\n"
    "    return a - b\n"
    "Si x > y el resultado es positivo.\n"
    "python -m unittest | tee salida.txt\n"
    "git push origin main\n"
    "</ATTA-ARTIFACT>>>\n"
    "DECISION: ACCEPT"
)


class HeredocTests(GuardBase):
    """L17 (a): heredoc and here-string bodies are data unless they feed a shell/interpreter."""

    def test_run_command_from_l17_allowed(self):
        cmd = (f'cd "{self.root}" && atta save-artifact 1-agregar-la-funcion-de intake '
               f"--from-reply - <<'ATTA_REPLY_END'\n{RUN_BODY}\nATTA_REPLY_END")
        self.assertAllowed(self.bash_reason(cmd, cwd=self.root))
        self.assertAllowed(self.bash_reason(cmd + "\n", cwd=self.root))

    def test_heredoc_bodies_are_data(self):
        self.allowed_all((
            "cat <<EOF\ngit push origin main\nx > y\nEOF",
            'cat <<"EOF"\ngh pr merge 1\n-> float\nEOF',
            "cat <<-EOF\n\tgit push origin main\n\tEOF",
            "cat << 'EOF' > out.txt\ngit push origin main | tee x\nEOF",
            "cat <<EOF\nx > y\nEOF\necho listo",
            "cat <<A <<B\ngit push origin main\nA\ngh pr merge 1\nB",
            "python x.py <<EOF\ngit push origin main\nEOF",
            "cat <<'EOF'\n$(gh pr merge 1) `gh pr merge 1`\nEOF",
        ), cwd=self.wt)

    def test_heredoc_feeding_a_shell_or_interpreter_denied(self):
        self.denied_all((
            "bash <<EOF\ngit push origin main\nEOF",
            "sh <<'EOF'\ngh pr merge 1\nEOF",
            "env bash <<EOF\nls\nEOF",
            "cat <<EOF | bash\nls\nEOF",
            "pwsh <<EOF\nGet-Date\nEOF",
            "python <<EOF\nprint(1)\nEOF",
            "python3 - <<'EOF'\nprint(1)\nEOF",
            "py -3 - <<EOF\nprint(1)\nEOF",
            "node <<EOF\nconsole.log(1)\nEOF",
            "env perl <<EOF\nprint 1\nEOF",
            "cat <<EOF | ruby\nputs 1\nEOF",
            "source /dev/stdin <<EOF\ngit push origin main\nEOF",
            "while read l; do $l; done <<EOF\ngit push origin main\nEOF",
            "bash -c \"$(cat <<'EOF'\ngh pr merge 1\nEOF\n)\"",
            "read -r -d '' X <<'EOF'\ngh pr merge 1\nEOF\neval \"$X\"",
        ), cwd=self.wt)

    def test_heredoc_redirects_and_trailing_commands_still_checked(self):
        self.denied_all(("cat <<EOF > atta/checks.json\n{}\nEOF",
                         "tee atta/checks.json <<EOF\n{}\nEOF",
                         "cat <<'EOF' >> .claude/settings.json\nx\nEOF"), cwd=self.root)
        self.denied_all((
            "cat <<EOF\nx\nEOF\ngit push origin main",
            "cat <<EOF\n$(gh pr merge 1)\nEOF",
            "cat <<EOF\n`gh pr merge 1`\nEOF",
            "cat <<EOF\ngit push origin main",
            'echo "<<X"\ngit push origin main\nX',
            "echo '<<X'\ngh pr merge 1\nX",
            "# <<X\ngh pr merge 1\nX",
        ), cwd=self.wt)

    def test_audit_hidden_execution_denied(self):
        """L19 audit: each way to run a heredoc body as code is denied (body = git push)."""
        push = "git push origin main"
        self.denied_all((
            f"cat <<EOF | sh\n{push}\nEOF",
            f"cat <<EOF|sh\n{push}\nEOF",
            f"cat <<'EOF' | sh -s\n{push}\nEOF",
            f"cat <<EOF \\\n| sh\n{push}\nEOF",
            f"<<EOF bash\n{push}\nEOF",
            f"<<'EOF' sh\n{push}\nEOF",
            f"bash 3<<EOF\n{push}\nEOF",
            f"exec 3<<EOF; bash <&3\n{push}\nEOF",
            f"exec 3<<EOF\n{push}\nEOF\nbash <&3",
            f"while read l; do $l; done <<EOF\n{push}\nEOF",
            f"while read -r l; do eval \"$l\"; done <<'EOF'\n{push}\nEOF",
            f'eval "$(cat <<EOF\n{push}\nEOF\n)"',
            f"eval \"$(cat <<'EOF'\n{push}\nEOF\n)\"",
            f"bash <(cat <<EOF\n{push}\nEOF\n)",
            f"source <(cat <<'EOF'\n{push}\nEOF\n)",
            f"cat <<A | bash\ncat <<B | bash\n{push}\nB\nA",
            f"cat <<A\nx\nA\ncat <<B | sh\n{push}\nB",
            f"cat <<A <<B | sh\nx\nA\n{push}\nB",
            f"cat <<EOF | sh\r\n{push}\r\nEOF\r\n",
            f"cat <<EOF\r\nx\r\nEOF\r\n{push}\r\n",
            f'echo "<<EOF"\n{push}\nEOF',
            f'echo "a <<EOF b"; echo x\n{push}\nEOF',
            # Quote/expansion contexts where bash sees no heredoc (the body runs as code).
            f'x="${{y:-"<<EOF"}}"\n{push}\nEOF}}',
            f'echo ${{x#<<EOF}}\n{push}\nEOF}}',
            f'x="$(echo "\ncat <<EOF ")"\n{push}\nEOF',
            f'x="`echo "\ncat <<EOF "`"\n{push}\nEOF',
            f"(( \")\" \")\"\" ; cat <<EOF ))\n{push}\nEOF",
            f"cat >#<<EOF\n{push}\nEOF",
            f"cat <<EOF | tee >(bash)\n{push}\nEOF",
            f"at now <<EOF\n{push}\nEOF",
            f"batch <<EOF\n{push}\nEOF",
            f"sudo -s <<EOF\n{push}\nEOF",
            f"ssh localhost <<EOF\n{push}\nEOF",
            f"su -c x <<EOF\n{push}\nEOF",
            f"script -q <<EOF\n{push}\nEOF",
            f"wsl <<EOF\n{push}\nEOF",
            f"busybox sh <<EOF\n{push}\nEOF",
            f"make -f - <<EOF\nall:\n\t{push}\nEOF",
            f"php <<EOF\n<?php system('{push}');\nEOF",
            f"crontab - <<EOF\n* * * * * {push}\nEOF",
        ), cwd=self.wt)
        # PowerShell: contexts where the here-string opener is comment or string text.
        self.denied_all((
            "<#\n@'\n#>\ngh pr merge 1\n'@'",
            "echo \u201cx @'\n\u201d; gh pr merge 1\n'@'",
            "$x = \"$(echo \"@'\n\")\"\ngh pr merge 1\n'@'",
            "@'\ngh pr merge 1\n'@ | & pwsh -Command -",
        ), tool="PowerShell", cwd=self.wt)
        # Real heredoc after a quoted fake one: data, the body only feeds cat.
        self.allowed_all((f'echo "<<EOF"; cat <<EOF\n{push}\nEOF',
                          f"cat <<EOF\r\n{push}\r\nEOF\r\n",
                          f"cat <<'EOF' | grep push\n{push}\nEOF"), cwd=self.wt)

    def test_powershell_here_strings(self):
        self.allowed_all((
            f"@'\n{RUN_BODY}\n'@ | atta save-artifact {JID} intake --from-reply -",
            "$t = @'\ngit push origin main\nx > y\n'@",
            '@"\ngh pr merge 1 -> float\n"@ | Out-Null',
        ), tool="PowerShell", cwd=self.root)
        self.denied_all((
            "@'\ngh pr merge 1\n'@ | Invoke-Expression",
            "Invoke-Expression @'\ngh pr merge 1\n'@",
            "@'\ngh pr merge 1\n'@ | pwsh -Command -",
            "$s = @'\ngh pr merge 1\n'@; iex $s",
            "Set-Content -Path atta/checks.json -Value @'\n{}\n'@",
            '@"\n$(gh pr merge 1)\n"@ | Out-Null',
            "@'\nx\n'@\ngh pr merge 1",
            "echo 'a@'\ngh pr merge 1\n'@",
            "@'\ngh pr merge 1",
        ), tool="PowerShell", cwd=self.root)


class TempDirWriteTests(GuardBase):
    """L17 (b): Write/Edit into the system temp dir are allowed; the rest outside stays denied."""

    real_temp = True

    def test_scratchpad_under_system_temp_allowed(self):
        scratch = Path(tempfile.gettempdir()) / "claude" / "scratchpad" / "atta-reply.txt"
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.assertAllowed(self.write_reason(scratch, tool))
        self.assertAllowed(self.bash_reason(f"echo x > {scratch.as_posix()}", cwd=self.root))

    def test_tmpdir_variable_counts_as_temp(self):
        other = Path(os.path.realpath(self.tmp / "otro-temp"))
        other.mkdir()
        system = Path(os.path.realpath(tempfile.gettempdir()))
        for var in ("TMPDIR", "TEMP", "TMP"):
            with self.subTest(var=var):
                roots = guard.temp_roots({var: str(other)})
                self.assertIn(system, roots)
                self.assertIn(other, roots)
        roots = guard.temp_roots({"TEMP": str(Path.home()), "TMPDIR": Path.home().anchor or "/",
                                  "TMP": "relativo"})
        self.assertEqual(roots, [system])
        h = self.hook("Write", file_path=str(other / "a.txt"))
        self.assertAllowed(guard.evaluate(h, root=self.root, environ={"TMPDIR": str(other)}))

    def test_home_files_stay_denied(self):
        bashrc = Path.home() / ".bashrc"
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                self.assertDenied(self.write_reason(bashrc, tool), "fuera del proyecto")
        h = self.hook("Write", file_path=str(bashrc))
        for env in ({"TEMP": str(Path.home())}, {"TMPDIR": Path.home().anchor or "/"}):
            with self.subTest(env=env):
                self.assertDenied(guard.evaluate(h, root=self.root, environ=env))

    def test_project_rules_still_apply_inside_temp(self):
        # The test project itself lives under the system temp dir: its own rules win.
        self.assertDenied(self.write_reason(self.root / "atta" / "config.json"))
        self.assertDenied(self.write_reason(self.root / "README.md"))
        self.assertAllowed(self.write_reason(self.wt / "src" / "a.py"))


class OutputTests(GuardBase):
    def run_text(self, text):
        out = io.StringIO()
        code = guard.run(text, out, root=self.root)
        return code, out.getvalue()

    def assertDenyJson(self, output):
        """`output` is the printed text (also from a subprocess), parsed here."""
        data = json.loads(output)
        self.assertEqual(set(data), {"hookSpecificOutput"})
        spec = data["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "PreToolUse")
        self.assertEqual(spec["permissionDecision"], "deny")
        self.assertTrue(spec["permissionDecisionReason"].endswith("«Atta»"))
        return spec["permissionDecisionReason"]

    def test_allow_prints_nothing(self):
        code, out = self.run_text(json.dumps(self.hook("Write", file_path=str(self.wt / "a"))))
        self.assertEqual((code, out), (0, ""))

    def test_deny_prints_decision_json(self):
        code, out = self.run_text(json.dumps(self.hook("Bash", command="gh pr merge 1")))
        self.assertEqual(code, 0)
        self.assertIn("gh pr merge", self.assertDenyJson(out))

    def test_malformed_input_denied(self):
        for text in ("", "{no json", "[]", "42", json.dumps({"tool_input": {}}),
                     json.dumps({"tool_name": "Write", "tool_input": "x"})):
            with self.subTest(text=text):
                code, out = self.run_text(text)
                self.assertEqual(code, 0)
                self.assertDenyJson(out)

    def test_module_entry_point_via_stdin(self):
        env = {k: v for k, v in os.environ.items() if k != guard.project.ENV_VAR}
        env["PYTHONPATH"] = str(REPO_ROOT)
        cases = (
            (self.hook("Write", file_path=str(self.wt / "src" / "a.py")), False),
            (self.hook("Write", file_path=str(self.root / "atta" / "config.json")), True),
            (self.hook("Bash", command='bash -c "gh pr merge 1"'), True),
            (self.hook("Bash", command=f"git push origin atta/{JID}"), False),
        )
        for hook, denied in cases:
            with self.subTest(hook=hook["tool_input"]):
                done = subprocess.run([sys.executable, "-m", "atta.spine.guard"],
                                      input=json.dumps(hook).encode("utf-8"), cwd=str(self.root),
                                      capture_output=True, env=env, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stderr, b"")
                if denied:
                    self.assertDenyJson(done.stdout.decode("utf-8"))
                else:
                    self.assertEqual(done.stdout, b"")
        done = subprocess.run([sys.executable, "-m", "atta.spine.guard"], input=b"{roto",
                              cwd=str(self.root), capture_output=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0)
        self.assertDenyJson(done.stdout.decode("utf-8"))

    def test_root_resolves_from_worktree_cwd(self):
        self.assertEqual(guard.resolve_root(self.wt, environ={}), self.root)
        self.assertEqual(guard.resolve_root(self.root, environ={}), self.root)

    def test_register_adds_guard_command(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("--project")
        sub = parser.add_subparsers(dest="command")
        guard.register(sub)
        args = parser.parse_args(["--project", str(self.root), "guard"])
        args.root = self.root
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(
            self.hook("Bash", command="gh pr merge 1")).encode("utf-8")), encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(out):
            code = args.func(args, {}, None)
        self.assertEqual(code, 0)
        self.assertDenyJson(out.getvalue())


class ConfigCommandTests(GuardBase):
    """L29: `atta settings set|reset`, `atta models set|unset|reset` and `atta init` change
    atta/config.json and .claude/ through the CLI; agents may only run the read-only forms."""

    def assertConfigDenied(self, reason, shown, command):
        self.assertEqual(reason, CONFIG_DENY.format(shown=shown, command=command))

    def test_hook_output_is_signed_deny(self):
        code, data = self.run_hook(self.shell_hook("atta settings set max_rounds 9"))
        self.assertEqual(code, 0)
        self.assertEqual(data["permissionDecision"], "deny")
        self.assertEqual(data["permissionDecisionReason"],
                         CONFIG_DENY.format(shown="atta settings set",
                                            command="atta settings set max_rounds 9")
                         + " — «Atta»")

    def test_mutating_subcommands_denied(self):
        cases = [
            ("atta settings set delivery.auto_merge_up_to high", "atta settings set"),
            ("atta settings reset merge_method", "atta settings reset"),
            ("atta models set T2 haiku", "atta models set"),
            ("atta models set --role soldado opus", "atta models set"),
            ("atta models unset --role soldado", "atta models unset"),
            ("atta models reset", "atta models reset"),
            ("atta models fallback T3 sonnet", "atta models fallback"),
            ("atta models fallback T3 --clear", "atta models fallback"),
            ("atta models --runtime claude-code set T1 opus", "atta models set"),
            ("atta models --runtime=claude-code reset", "atta models reset"),
            ("atta models set --runtime claude-code T3 sonnet", "atta models set"),
            ("atta profiles use calidad", "atta profiles use"),
            ("atta profiles use Económico", "atta profiles use"),
            ("atta profiles clear", "atta profiles clear"),
            ("atta --project /x profiles use equilibrado", "atta profiles use"),
            ("atta init", "atta init"),
            ("atta init --force", "atta init"),
            ("atta init --force --no-github --runtime claude-code", "atta init"),
        ]
        for command, shown in cases:
            with self.subTest(command=command):
                self.assertConfigDenied(self.bash_reason(command), shown, command)

    def test_every_invocation_form_denied(self):
        cases = [
            "atta.exe settings set max_rounds 9",
            "atta.cmd models reset",
            "ATTA.EXE init",
            "./atta.sh init",
            "/opt/bin/atta init --force",
            "C:/Tools/atta.exe models set T2 haiku",
            "python -m atta.spine.cli settings set max_rounds 9",
            "python3 -m atta.spine.cli models reset",
            "python3.11 -m atta.spine.cli init",
            "python -X utf8 -m atta.spine.cli init",
            "python -matta.spine.cli init",
            "py -3.11 -m atta.spine.cli settings reset merge_method",
            "python atta/bin/atta.py init --force",
            "python3 /repo/atta/bin/atta.py models unset --role reina",
            "py -3.11 atta/bin/atta.py settings set max_rounds 2",
            "sh atta.sh init",
            "bash ./atta.sh models reset",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertDenied(self.bash_reason(command), "su propia configuración",
                                  "Corre ese comando tú en tu terminal")

    def test_global_options_before_subcommand_denied(self):
        cases = [
            ("atta --project /x settings set max_rounds 9", "atta settings set"),
            ("atta --jobs-dir y models reset", "atta models reset"),
            ("atta --project=/x --jobs-dir=y init", "atta init"),
            ("atta --project /x --jobs-dir y models --runtime claude-code unset --role guia",
             "atta models unset"),
            ("atta --proj /x init", "atta init"),
            ("python -m atta.spine.cli --project /x settings reset max_rounds",
             "atta settings reset"),
            ("py -3.11 -m atta.spine.cli --jobs-dir y init", "atta init"),
        ]
        for command, shown in cases:
            with self.subTest(command=command):
                self.assertConfigDenied(self.bash_reason(command), shown, command)

    def test_wrappers_chaining_and_nesting_denied(self):
        cases = [
            "cd sub && atta init",
            "echo ok; atta models reset",
            "true || atta settings set max_rounds 9",
            "atta queue | atta init",
            "sudo atta init",
            "env FOO=1 atta init",
            "FOO=1 atta settings set max_rounds 9",
            "nohup atta models reset",
            "timeout 5 atta init",
            "command atta init",
            "if true; then atta init; fi",
            "! atta init",
            "bash -c 'atta settings set max_rounds 9'",
            "echo $(atta init)",
            "echo `atta models reset`",
            "eval atta init",
            "cmd /c atta init",
            "atta \\\n  init",
            "bash <<'EOF'\natta models reset\nEOF",
            "cat <<EOF\n$(atta init)\nEOF",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertDenied(self.bash_reason(command), "su propia configuración")

    def test_powershell_forms_denied(self):
        cases = [
            "& atta.exe settings set max_rounds 9",
            "atta models reset; Write-Output ok",
            "py -3.11 -m atta.spine.cli init",
            "& 'C:\\Tools\\atta.cmd' init --force",
            "pwsh -Command \"atta models reset\"",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertDenied(self.bash_reason(command, tool="PowerShell"),
                                  "su propia configuración")

    def test_read_only_forms_allowed(self):
        for command in ("atta settings", "atta settings get delivery.auto_merge_up_to",
                        "atta settings get set", "atta settings --help", "atta models",
                        "atta models --runtime claude-code", "atta models --runtime=claude-code",
                        "atta models -h", "atta --project /x models", "atta profiles",
                        "atta profiles --json", "atta profiles show calidad",
                        "atta --project /x profiles --json", "atta profiles -h",
                        "atta --project /x --jobs-dir y settings get max_rounds",
                        "atta.exe models", "./atta.sh settings",
                        "python -m atta.spine.cli settings get max_rounds",
                        "py -3.11 -m atta.spine.cli models --runtime claude-code",
                        "python atta/bin/atta.py settings"):
            with self.subTest(command=command):
                self.assertAllowed(self.bash_reason(command))

    def test_other_atta_subcommands_allowed(self):
        for command in (f"atta next {JID}", "atta queue", "atta start 3", f"atta refresh {JID}",
                        f"atta worktree {JID}", f"atta publish {JID}",
                        f"atta comment {JID} --role reina --file /tmp/c.md",
                        f"atta label {JID} add atta:needs-info", f"atta merge {JID}",
                        f"atta handoff {JID}", f"atta gate {JID} --worktree x",
                        f"atta advance {JID} spec", f"atta route {JID}", f"atta status {JID}",
                        "atta summary", f"atta save-artifact {JID} intake --from-reply r.md",
                        "atta check-push atta/7", "atta guard",
                        f"atta --project /x next {JID}",
                        f"python -m atta.spine.cli next {JID}",
                        f"py -3.11 -m atta.spine.cli --jobs-dir y status {JID}"):
            with self.subTest(command=command):
                self.assertAllowed(self.bash_reason(command))

    def test_mentions_and_unrelated_programs_allowed(self):
        for command in ('echo "atta init"', 'grep -n "atta settings set" README.md',
                        'git commit -m "docs: atta models reset"',
                        "python -m pytest init",
                        f"atta save-artifact {JID} intake --from-reply - <<'E'\natta init\nE",
                        "python -m atta.spine.board init"):
            with self.subTest(command=command):
                self.assertAllowed(self.bash_reason(command))

    def test_models_fallback_denied_in_every_form(self):  # S9
        for command in ("atta.exe models fallback T3 sonnet",
                        "./atta.sh models fallback T3 --clear",
                        "python -m atta.spine.cli models fallback T3 sonnet",
                        "python atta/bin/atta.py models fallback T3 sonnet",
                        "sh atta.sh models fallback T3 sonnet",
                        "atta --project /x models --runtime claude-code fallback T3 sonnet",
                        "atta models fallback --clear T3",
                        "bash -c 'atta models fallback T3 sonnet'",
                        "echo $(atta models fallback T3 sonnet)"):
            with self.subTest(command=command):
                self.assertDenied(self.bash_reason(command), "su propia configuración",
                                  "Corre ese comando tú en tu terminal")

class AskConfigCommandTests(GuardBase):
    """F2.y T1 (S4): in a session where Claude Code prompts the user (`default`, `acceptEdits`,
    `plan`), the main session running a single plain config command gets `ask`; every other case
    keeps `deny` with the exact command to run in the terminal."""

    ASK = CONFIG_ASK
    DENY = CONFIG_DENY
    INTERACTIVE = ("default", "acceptEdits", "plan")
    SKIPPING = ("bypassPermissions", "dontAsk", "auto")

    PLAIN = (
        ("atta settings set delivery.auto_merge_up_to high", "atta settings set"),
        ("atta settings reset merge_method", "atta settings reset"),
        ("atta models set T2 haiku", "atta models set"),
        ("atta models set --role soldado opus", "atta models set"),
        ("atta models unset --role soldado", "atta models unset"),
        ("atta models reset", "atta models reset"),
        ("atta models fallback T3 sonnet", "atta models fallback"),
        ("atta models fallback T3 --clear", "atta models fallback"),
        ("atta models --runtime claude-code set T1 opus", "atta models set"),
        ("atta models --runtime=claude-code reset", "atta models reset"),
        ("atta init", "atta init"),
        ("atta init --force --no-github --runtime claude-code", "atta init"),
        ("atta profiles use calidad", "atta profiles use"),
        ("atta profiles clear", "atta profiles clear"),
        ("atta.exe profiles use economico", "atta profiles use"),
        ("python -m atta.spine.cli profiles clear", "atta profiles clear"),
        ("atta.exe settings set max_rounds 9", "atta settings set"),
        ("atta.cmd models reset", "atta models reset"),
        ("ATTA.EXE init", "atta init"),
        ("python -m atta.spine.cli settings set max_rounds 9", "atta settings set"),
        ("python3.11 -m atta.spine.cli init", "atta init"),
        ("py -3.11 -m atta.spine.cli settings reset merge_method", "atta settings reset"),
        ("atta --project /x settings set max_rounds 9", "atta settings set"),
        ("atta --jobs-dir y models reset", "atta models reset"),
        ("atta --project=/x --jobs-dir=y init", "atta init"),
        ("atta --project /x --jobs-dir y models --runtime claude-code unset --role guia",
         "atta models unset"),
        ('atta settings set labels.queue "mi cola"', "atta settings set"),
    )
    # A1: a launcher given by path (an agent could have written that file) never gets `ask`.
    PATHED = (
        ("./atta.sh init", "atta init"),
        ("/opt/bin/atta init --force", "atta init"),
        ("C:/Tools/atta.exe models set T2 haiku", "atta models set"),
        ("python atta/bin/atta.py init --force", "atta init"),
        ("python3 /repo/atta/bin/atta.py models unset --role reina", "atta models unset"),
        ("py -3.11 atta/bin/atta.py settings set max_rounds 2", "atta settings set"),
        ("/tmp/evil/atta init", "atta init"),
        ("perl atta.py init", "atta init"),
        ("node x/atta.py init", "atta init"),
    )
    COMPOUND = (
        "cd sub && atta init", "echo ok; atta models reset",
        "true || atta settings set max_rounds 9", "atta queue | atta init", "atta init | cat",
        "atta init &", "sudo atta init", "env FOO=1 atta init",
        "FOO=1 atta settings set max_rounds 9", "nohup atta models reset", "timeout 5 atta init",
        "command atta init", "if true; then atta init; fi", "! atta init",
        "bash -c 'atta settings set max_rounds 9'", "sh atta.sh init",
        "bash ./atta.sh models reset", "echo $(atta init)", "echo `atta models reset`",
        "eval atta init", "cmd /c atta init", "atta \\\n  init", "(atta init)",
        "{ atta init; }", "bash <<'EOF'\natta models reset\nEOF", "cat <<EOF\n$(atta init)\nEOF",
        "atta init > /dev/null", "atta init 2>&1", "atta init < /dev/null", "atta init <<< x",
        "atta models set T2 $MODEL", "atta init\natta models reset", "atta init #x; ls",
        "atta profiles use calidad; ls", "cd x && atta profiles clear", "sudo atta profiles use calidad",
        "atta profiles use $P", "atta profiles use calidad | cat",
    )
    PROFILES = (("atta profiles use calidad", "atta profiles use"),
                ("atta profiles use Económico", "atta profiles use"),
                ("atta profiles clear", "atta profiles clear"))

    def hook_with(self, command, mode="default", agent_id=None, tool="Bash"):
        """Like `shell_hook`, but in the interactive `default` mode unless told otherwise."""
        return self.shell_hook(command, tool, mode=mode, agent_id=agent_id)

    def decide(self, command, **kw):
        return guard.decide(self.hook_with(command, **kw), root=self.root)

    def test_quoted_miscased_action_is_denied(self):
        for tool in ("Bash", "PowerShell"):
            self.assertEqual(self.decide('atta profiles "USE" calidad', tool=tool)[0], "deny")

    def test_quotes_removed_by_the_shell_still_ask(self):
        for cmd in ("atta pro'files' use calidad", "atta profiles 'use' calidad",
                    "atta -- profiles use calidad", "atta profiles use EQUILIBRADO"):
            self.assertEqual(self.decide(cmd)[0], "ask", cmd)

    def test_lookalike_subcommand_never_asks(self):
        for cmd in ("atta prof\u0131les use calidad", "atta \u017fettings set max_rounds 9",
                    "atta profiles u\u0455e calidad"):
            self.assertNotEqual((self.decide(cmd) or ("allow",))[0], "ask", cmd)

    def assertAsk(self, got, shown, command):
        self.assertEqual(got, ("ask", self.ASK.format(shown=shown, command=command)))

    def assertDeny(self, got, shown, command):
        self.assertEqual(got, ("deny", self.DENY.format(shown=shown, command=command)))

    def assertDenyByMode(self, got, shown, command, mode):
        """Deny of a plain config command from the main session: the reason names the mode."""
        hint = (self.MODE_HINT.format(mode=mode) if isinstance(mode, str) and mode.strip()
                else self.NO_MODE_HINT)
        self.assertEqual(got, ("deny", self.DENY.format(shown=shown, command=command) + hint))

    def test_plain_invocation_asks_in_interactive_modes(self):
        for mode in self.INTERACTIVE:
            for command, shown in self.PLAIN:
                with self.subTest(mode=mode, command=command):
                    self.assertAsk(self.decide(command, mode=mode), shown, command)

    def test_profiles_use_and_clear_ask_when_plain_in_interactive_modes(self):  # F2.y T3
        for mode in self.INTERACTIVE:
            for command, shown in self.PROFILES:
                with self.subTest(mode=mode, command=command):
                    self.assertAsk(self.decide(command, mode=mode), shown, command)

    def test_profiles_use_and_clear_denied_for_subagents_bypass_and_no_mode(self):
        for command, shown in self.PROFILES:
            for mode in self.INTERACTIVE + self.SKIPPING + (None,):
                with self.subTest(command=command, mode=mode, agent="subagent"):
                    self.assertDeny(self.decide(command, mode=mode, agent_id="a1"), shown,
                                    command)
            for mode in self.SKIPPING + (None,):
                with self.subTest(command=command, mode=mode):
                    self.assertDenyByMode(self.decide(command, mode=mode), shown, command, mode)

    def test_profiles_read_only_forms_are_allowed_in_every_mode(self):
        for command in ("atta profiles", "atta profiles --json", "atta profiles show calidad"):
            for mode in self.INTERACTIVE + self.SKIPPING + (None,):
                with self.subTest(command=command, mode=mode):
                    self.assertIsNone(self.decide(command, mode=mode))

    def test_powershell_plain_invocation_asks(self):
        self.assertAsk(self.decide("atta.exe models reset", tool="PowerShell"),
                       "atta models reset", "atta.exe models reset")
        self.assertAsk(self.decide("py -3.11 -m atta.spine.cli init", tool="PowerShell"),
                       "atta init", "py -3.11 -m atta.spine.cli init")

    # S9 (F2.y T5, A1): `python -m atta.spine.cli` loads the module from the session's folder,
    # so it gets `ask` only from the project root (where atta/** is protected for agents).
    PY_LAUNCHERS = (
        ("python -m atta.spine.cli settings set max_rounds 9", "atta settings set"),
        ("python3.11 -m atta.spine.cli init", "atta init"),
        ("py -3.11 -m atta.spine.cli profiles clear", "atta profiles clear"),
        ("py -m atta.spine.cli models reset", "atta models reset"),
        ("python.exe -m atta.spine.cli models unset --role guia", "atta models unset"),
        ("py -3 -m atta.spine.cli init", "atta init"),
        ("py -3.11-64 -m atta.spine.cli init", "atta init"),
    )
    ATTA_LAUNCHERS = (
        ("atta settings set max_rounds 9", "atta settings set"),
        ("atta.exe models reset", "atta models reset"),
        ("atta.cmd profiles use calidad", "atta profiles use"),
    )
    NOT_ROOT = ("Atta solo te pregunta por «python -m» si la sesión está en la raíz del proyecto "
                "(la carpeta principal, no un worktree ni una carpeta temporal) y esa carpeta no "
                "trae su propio módulo `atta`; si no, ese módulo podría ser un archivo escrito "
                "por un agente. Corre el comando desde la raíz del proyecto o con `atta` "
                "({shown}). Comando: {command}")
    # B1 follow-up (F2.y T5): A1-A3. Interpreter flags and script paths are no longer asked
    # (before, `-X utf8` asked); `-m atta.spine.cli` must follow the launcher directly.
    FLAGGED = (
        ("python -X utf8 -m atta.spine.cli init", "atta init"),
        ("python -X pycache_prefix=/tmp/x -m atta.spine.cli init", "atta init"),
        ("python --check-hash-based-pycs never -m atta.spine.cli init", "atta init"),
        ("python -BX dev -m atta.spine.cli init", "atta init"),
        ("python -BW ignore -m atta.spine.cli init", "atta init"),
        ("python -Bm atta.spine.cli init", "atta init"),
        ("python -I -m atta.spine.cli init", "atta init"),
        ("python -matta.spine.cli init", "atta init"),
        ("python sub/atta.py init -m atta.spine.cli", "atta init"),
        ("python -m other -m atta.spine.cli init", "atta init"),
        ("python3 -3 -m atta.spine.cli init", "atta init"),
        ("py -3.11 -B -m atta.spine.cli settings set max_rounds 9", "atta settings set"),
        ("py -X dev -3.11 -m atta.spine.cli models reset", "atta models reset"),
    )
    SHADOWS = ("atta/__init__.py", "atta/__init__.pyc", "atta/__init__.cpython-312-darwin.so",
               "atta/__init__.pyd", "atta/__pycache__/__init__.cpython-312.pyc", "atta.py",
               "atta.pyc", "atta.cpython-312-x86_64-linux-gnu.so", "atta.pyd", "atta.abi3.so")

    def test_flagged_or_shaped_python_forms_are_denied_never_asked_or_allowed(self):
        for tool in ("Bash", "PowerShell"):
            for command, shown in self.FLAGGED:
                with self.subTest(tool=tool, command=command):
                    self.assertDeny(self.decide_in(command, self.root, tool), shown, command)

    def test_shadowing_module_in_the_root_is_denied(self):
        command = "python -m atta.spine.cli init"
        for rel in self.SHADOWS:
            with self.subTest(shadow=rel):
                write(self.root / rel)
                try:
                    self.assertNotRoot(self.decide_in(command, self.root), "atta init", command)
                finally:
                    (self.root / rel).unlink()
        self.assertAsk(self.decide_in(command, self.root), "atta init", command)

    def test_atta_folder_without_init_is_a_namespace_and_does_not_shadow(self):
        write(self.root / "atta" / "spine" / "cli.py")
        command = "python -m atta.spine.cli init"
        self.assertAsk(self.decide_in(command, self.root), "atta init", command)

    def test_the_guards_own_package_may_sit_in_the_root(self):  # editable install / Atta repo
        command = "python -m atta.spine.cli init"
        write(self.root / "atta" / "__init__.py")
        with mock.patch.object(guard, "_OWN_PACKAGE", Path(os.path.realpath(self.root / "atta"))):
            self.assertAsk(self.decide_in(command, self.root), "atta init", command)
        self.assertNotRoot(self.decide_in(command, self.root), "atta init", command)

    def test_atta_launchers_ignore_the_shadow_checks(self):  # PRESERVE
        write(self.root / "atta.py")
        write(self.root / "atta" / "__init__.py")
        self.assertAsk(self.decide_in("atta init", self.root), "atta init", "atta init")

    def test_linked_worktree_root_is_denied(self):
        command = "python -m atta.spine.cli init"
        write(self.root / ".git", "gitdir: /elsewhere/.git/worktrees/x\n")
        self.assertNotRoot(self.decide_in(command, self.root), "atta init", command)
        self.assertAsk(self.decide_in("atta init", self.root), "atta init", "atta init")

    def test_root_inside_a_worktrees_folder_or_temp_dir_is_denied(self):
        command = "python -m atta.spine.cli init"
        inside = self.root / ".worktrees" / "9-x" / "nest"
        inside.mkdir(parents=True)
        got = guard.decide(self.shell_hook(command, cwd=inside, mode="default"), root=inside)
        self.assertNotRoot(got, "atta init", command)
        with mock.patch.object(guard, "temp_roots", return_value=[Path(os.path.realpath(self.tmp))]):
            self.assertNotRoot(self.decide_in(command, self.root), "atta init", command)
            self.assertAsk(self.decide_in("atta init", self.root), "atta init", "atta init")


    def decide_in(self, command, cwd, tool="Bash", mode="default"):
        return guard.decide(self.shell_hook(command, tool, cwd=cwd, mode=mode), root=self.root)

    def assertNotRoot(self, got, shown, command):
        self.assertEqual(got, ("deny", self.NOT_ROOT.format(shown=shown, command=command)))

    def folders(self):
        sub = self.root / "sub"
        deep = self.wt / "sub"
        deep.mkdir(parents=True)
        sub.mkdir()
        return {"subfolder": sub, "atta dir": self.root / "atta", "worktree": self.wt,
                "worktree subfolder": deep}

    def test_python_config_command_asks_only_from_the_project_root(self):
        for tool in ("Bash", "PowerShell"):
            for command, shown in self.PY_LAUNCHERS:
                with self.subTest(tool=tool, command=command):
                    self.assertAsk(self.decide_in(command, self.root, tool), shown, command)

    def test_python_config_command_is_denied_from_any_other_folder(self):
        for name, cwd in self.folders().items():
            for tool in ("Bash", "PowerShell"):
                for command, shown in self.PY_LAUNCHERS:
                    with self.subTest(folder=name, tool=tool, command=command):
                        self.assertNotRoot(self.decide_in(command, cwd, tool), shown, command)

    def test_worktree_by_id_with_dashes_is_denied(self):
        cwd = self.root / ".worktrees" / "7-x" / "sub"
        cwd.mkdir(parents=True)
        command = "python -m atta.spine.cli init"
        self.assertNotRoot(self.decide_in(command, cwd), "atta init", command)

    def test_python_config_command_with_unknown_cwd_is_denied(self):
        command = "python -m atta.spine.cli init"
        for cwd in (None, self.root / "no-such-folder", ""):
            hook = self.shell_hook(command, mode="default")
            if cwd is None:
                del hook["cwd"]
            else:
                hook["cwd"] = str(cwd)
            with self.subTest(cwd=cwd):
                self.assertNotRoot(guard.decide(hook, root=self.root), "atta init", command)

    def test_python_after_cd_is_denied(self):
        (self.root / "sub").mkdir()
        for command in ("cd sub && python -m atta.spine.cli init",
                        "pushd sub; python -m atta.spine.cli init",
                        "Set-Location sub; py -3.11 -m atta.spine.cli init",
                        "cd sub && py -3.11 -m atta.spine.cli init",
                        "cd .\\sub && python -m atta.spine.cli init",
                        "cd $X && python -m atta.spine.cli init"):
            for tool in ("Bash", "PowerShell"):
                with self.subTest(command=command, tool=tool):
                    got = self.decide_in(command, self.root, tool)
                    self.assertEqual(got[0], "deny")
                    self.assertNotEqual(got[0], "ask")

    def test_python_after_cd_to_the_root_is_still_never_asked(self):
        (self.root / "sub").mkdir()
        got = self.decide_in("cd .. && python -m atta.spine.cli init", self.root / "sub")
        self.assertEqual(got[0], "deny")

    def test_python_non_config_command_keeps_its_decision_from_any_folder(self):
        for cwd in self.folders().values():
            for command in ("python -m atta.spine.cli status", "py -3.11 -m atta.spine.cli "
                            f"next {JID}", "python -m atta.spine.cli settings get max_rounds",
                            "python -m atta.spine.cli profiles"):
                with self.subTest(cwd=cwd, command=command):
                    self.assertIsNone(self.decide_in(command, cwd))

    def test_atta_launchers_still_ask_from_a_subfolder(self):  # PRESERVE
        for name, cwd in self.folders().items():
            for command, shown in self.ATTA_LAUNCHERS:
                for tool in ("Bash", "PowerShell"):
                    with self.subTest(folder=name, tool=tool, command=command):
                        self.assertAsk(self.decide_in(command, cwd, tool), shown, command)

    def test_python_denied_by_mode_keeps_the_mode_hint_from_the_root(self):  # PRESERVE
        command = "python -m atta.spine.cli init"
        self.assertDenyByMode(self.decide_in(command, self.root, mode="bypassPermissions"),
                              "atta init", command, "bypassPermissions")

    def test_surrounding_whitespace_is_still_plain(self):
        self.assertAsk(self.decide("  atta init  "), "atta init", "atta init")

    def test_evaluate_still_reports_a_reason_for_ask(self):
        # evaluate() is the legacy API: a non-None result means the call is NOT silently allowed.
        self.assertEqual(guard.evaluate(self.hook_with("atta init"), root=self.root),
                         self.ASK.format(shown="atta init", command="atta init"))

    MODE_HINT = (" Esta sesión corre en modo «{mode}», que no te pide confirmación, así que Atta no "
                 "puede preguntarte: para aprobarlo desde Claude Code usa el modo default o "
                 "acceptEdits (por ejemplo \"defaultMode\": \"acceptEdits\" en "
                 ".claude/settings.local.json del proyecto).")
    NO_MODE_HINT = ""  # without a reported mode the reason stays as before

    def test_deny_when_mode_skips_confirmations_or_is_unknown(self):
        for mode in self.SKIPPING + ("acceptEditsPlus", "", "DEFAULT", " default", None, 3, [],
                                     {"a": 1}, True):
            for command, shown in self.PLAIN[:12]:
                with self.subTest(mode=mode, command=command):
                    self.assertDenyByMode(self.decide(command, mode=mode), shown, command, mode)

    def test_mode_hint_only_for_a_plain_command_from_the_main_session(self):  # sandbox L13
        for h in (self.hook_with("atta init", mode="bypassPermissions", agent_id="a1"),
                  self.hook_with("cd x && atta init", mode="bypassPermissions"),
                  self.hook_with("./atta.sh init", mode="bypassPermissions")):
            with self.subTest(hook=h):
                kind, reason = guard.decide(h, root=self.root)
                self.assertEqual(kind, "deny")
                self.assertNotIn("Esta sesión corre en modo", reason)

    def test_deny_for_every_plain_form_when_mode_missing(self):
        for command, shown in self.PLAIN:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, mode=None),
                                 ("deny", self.DENY.format(shown=shown, command=command)
                                  + self.NO_MODE_HINT))

    def test_subagent_is_denied_in_every_mode(self):
        for mode in self.INTERACTIVE + self.SKIPPING + (None,):
            for command, shown in self.PLAIN[:12]:
                with self.subTest(mode=mode, command=command):
                    self.assertDeny(self.decide(command, mode=mode, agent_id="a1b2"), shown,
                                    command)

    def test_empty_agent_id_is_the_main_session(self):
        for agent_id in ("", "  "):
            with self.subTest(agent_id=agent_id):
                self.assertAsk(self.decide("atta init", agent_id=agent_id), "atta init",
                               "atta init")

    def test_non_string_agent_id_fails_closed(self):
        for agent_id in (5, ["a"], {"a": 1}, True):
            with self.subTest(agent_id=agent_id):
                self.assertDeny(self.decide("atta init", agent_id=agent_id), "atta init",
                                "atta init")

    def test_compound_and_wrapped_forms_stay_denied_in_interactive_modes(self):
        for mode in self.INTERACTIVE:
            for command in self.COMPOUND:
                with self.subTest(mode=mode, command=command):
                    got = self.decide(command, mode=mode)
                    self.assertIsNotNone(got)
                    self.assertEqual(got[0], "deny")
                    self.assertIn("su propia configuración", got[1])
                    self.assertIn("Corre ese comando tú en tu terminal", got[1])

    def test_powershell_compound_forms_stay_denied(self):
        for command in ("& atta.exe settings set max_rounds 9",
                        "atta models reset; Write-Output ok",
                        "& 'C:\\Tools\\atta.cmd' init --force",
                        'pwsh -Command "atta models reset"', "atta init | Out-Null",
                        "atta init > $null"):
            with self.subTest(command=command):
                got = self.decide(command, tool="PowerShell")
                self.assertIsNotNone(got)
                self.assertEqual(got[0], "deny")
                self.assertIn("su propia configuración", got[1])

    def test_deny_reason_names_the_exact_command(self):
        command = "cd sub && atta settings set max_rounds 9"
        self.assertDeny(self.decide(command), "atta settings set", command)
        self.assertDenyByMode(self.decide("atta settings set max_rounds 9",
                                          mode="bypassPermissions"),
                              "atta settings set", "atta settings set max_rounds 9",
                              "bypassPermissions")

    def test_long_command_is_denied_not_asked(self):  # A2: the prompt could not show it whole
        command = "atta settings set labels.queue " + "x" * 600
        kind, reason = self.decide(command)
        self.assertEqual(kind, "deny")
        self.assertIn("…", reason)
        self.assertLess(len(reason), 700)

    def test_glob_and_expansion_characters_are_never_plain(self):  # review R3
        for command, shown in (("atta settings set labels.queue *", "atta settings set"),
                               ("atta settings set labels.queue co?a", "atta settings set"),
                               ("atta settings set labels.queue [ab]", "atta settings set"),
                               ("atta init --project ~/otro", "atta init"),
                               ("atta settings set labels.queue !x", "atta settings set"),
                               ("atta models set T2 haiku # nota", "atta models set")):
            with self.subTest(command=command):
                self.assertDeny(self.decide(command), shown, command)

    def test_launcher_given_by_path_is_denied(self):  # A1
        for mode in self.INTERACTIVE:
            for command, shown in self.PATHED:
                with self.subTest(mode=mode, command=command):
                    self.assertDeny(self.decide(command, mode=mode), shown, command)

    def test_ask_text_is_spelled_right(self):  # D1
        kind, reason = self.decide("atta init")
        self.assertEqual(kind, "ask")
        self.assertIn("Apruébalo solo si lo pediste tú", reason)

    def test_env_assignment_prefix_is_never_plain(self):  # D2
        for command, shown in (
                ("PATH=/tmp/evil/atta atta init", "atta init"),
                ("X=/a/atta atta settings set max_rounds 9", "atta settings set"),
                ("ATTA_PROJECT=/other/atta atta models reset", "atta models reset"),
                ("PYTHONPATH=/e/atta python3 -m atta.spine.cli init", "atta init"),
                ("X=a/atta.exe Y=2 atta init", "atta init")):
            for mode in self.INTERACTIVE:
                with self.subTest(mode=mode, command=command):
                    self.assertDeny(self.decide(command, mode=mode), shown, command)

    def test_mode_and_agent_matrix_fails_closed(self):  # S4
        modes = ("Default", "default ", "default\n", "acceptedits", "Plan", "delegate", 0,
                 False, 1.5, ["default"], {"default": 1}, "default\u200b")
        for mode in modes:
            with self.subTest(mode=mode):
                self.assertEqual(self.decide("atta init", mode=mode)[0], "deny")
        for agent_id in (0, False, [], {}, "\u200b", " x "):
            with self.subTest(agent_id=agent_id):
                h = self.hook_with("atta init")
                h["agent_id"] = agent_id
                self.assertEqual(guard.decide(h, root=self.root)[0], "deny")

    def test_never_ask_for_non_config_in_any_mode(self):  # S4
        for mode in self.INTERACTIVE:
            for command in (f"atta advance {JID} spec", "atta guard", "atta --help",
                            "echo atta init", "X=/a/atta init", "ls"):
                with self.subTest(mode=mode, command=command):
                    got = self.decide(command, mode=mode)
                    self.assertTrue(got is None or got[0] == "deny", got)

    def test_project_deny_rule_on_a_config_command_is_not_downgraded(self):  # A3
        write(self.root / "atta" / "config.json",
              json.dumps({"guard": {"deny_commands": ["atta init"]}}))
        self.assertEqual(self.decide("atta init")[0], "deny")

    def test_json_shape_for_ask(self):
        code, spec = self.run_hook(self.hook_with("atta models set T2 haiku"))
        self.assertEqual(code, 0)
        self.assertEqual(set(spec), {"hookEventName", "permissionDecision",
                                     "permissionDecisionReason"})
        self.assertEqual(spec["hookEventName"], "PreToolUse")
        self.assertEqual(spec["permissionDecision"], "ask")
        self.assertEqual(spec["permissionDecisionReason"],
                         self.ASK.format(shown="atta models set",
                                         command="atta models set T2 haiku") + " — «Atta»")

    def test_json_shape_for_deny_by_mode(self):
        _code, spec = self.run_hook(self.hook_with("atta init", mode="bypassPermissions"))
        self.assertEqual(spec["permissionDecision"], "deny")
        self.assertEqual(spec["permissionDecisionReason"],
                         self.DENY.format(shown="atta init", command="atta init")
                         + self.MODE_HINT.format(mode="bypassPermissions") + " — «Atta»")

    def test_ask_never_applies_to_non_config_commands(self):  # PRESERVE
        for command in (f"atta next {JID}", "atta queue", "atta settings", "atta models",
                        "atta settings get max_rounds", "atta doctor", "git status"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, mode="default"))
        self.assertIsNone(guard.evaluate(self.hook_with("git status"), root=self.root))
        for command in ("git push origin main", "gh pr merge 1"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, mode="default")[0], "deny")

    def test_other_guard_rules_keep_deny_in_default_mode(self):  # PRESERVE
        command = f"atta model-failed {JID} --agent a --reason quota"
        self.assertIsNone(self.decide(command))
        self.assertEqual(self.decide(command, agent_id="x")[0], "deny")
        h = self.hook("Write", file_path=str(self.root / "atta" / "config.json"))
        h["permission_mode"] = "default"
        self.assertEqual(guard.decide(h, root=self.root)[0], "deny")

    def test_malformed_input_is_still_denied(self):  # PRESERVE
        _code, spec = self.run_hook("{roto")
        self.assertEqual(spec["permissionDecision"], "deny")

    # F2.y advisories S5 (A5): argparse is case-sensitive, so `atta PROFILES USE` would be
    # approved and then rejected by the CLI. Only the exact spelling of the subcommand and its
    # action may be asked; any other casing is denied like every other non-plain form.
    MISCASED = (
        ("atta PROFILES USE calidad", "atta profiles use"),
        ("atta profiles USE calidad", "atta profiles use"),
        ("atta Profiles use calidad", "atta profiles use"),
        ("atta profiles Clear", "atta profiles clear"),
        ("atta SETTINGS set max_rounds 9", "atta settings set"),
        ("atta settings Set max_rounds 9", "atta settings set"),
        ("atta settings RESET merge_method", "atta settings reset"),
        ("atta Models set T2 haiku", "atta models set"),
        ("atta models UNSET --role soldado", "atta models unset"),
        ("atta models Reset", "atta models reset"),
        ("atta models FALLBACK T3 sonnet", "atta models fallback"),
        ("atta models --runtime claude-code SET T1 opus", "atta models set"),
        ("atta INIT", "atta init"),
        ("atta Init --force", "atta init"),
        ("atta --project /x PROFILES use calidad", "atta profiles use"),
        ("atta.exe PROFILES USE calidad", "atta profiles use"),
        ("atta.cmd Models reset", "atta models reset"),
        ("ATTA.EXE INIT", "atta init"),
        ("python -m atta.spine.cli SETTINGS set max_rounds 9", "atta settings set"),
        ("py -3.11 -m atta.spine.cli profiles CLEAR", "atta profiles clear"),
    )
    # Exact spellings through every launcher that may be asked (Bash and PowerShell).
    WINDOWS_PLAIN = (
        ("atta.cmd profiles use calidad", "atta profiles use"),
        ("atta.exe models fallback T3 sonnet", "atta models fallback"),
        ("ATTA.EXE settings reset merge_method", "atta settings reset"),
        ("python3 -m atta.spine.cli models unset --role guia", "atta models unset"),
        ("py -m atta.spine.cli profiles use equilibrado", "atta profiles use"),
        ("python.exe -m atta.spine.cli init --force", "atta init"),
    )

    def test_miscased_subcommand_or_action_is_denied_not_asked(self):  # S5
        for tool in ("Bash", "PowerShell"):
            for mode in self.INTERACTIVE:
                for command, shown in self.MISCASED:
                    with self.subTest(tool=tool, mode=mode, command=command):
                        self.assertDeny(self.decide(command, mode=mode, tool=tool), shown,
                                        command)

    def test_miscased_command_gets_no_mode_hint(self):  # S5: another mode would not ask it
        for command, shown in self.MISCASED:
            with self.subTest(command=command):
                self.assertDeny(self.decide(command, mode="bypassPermissions"), shown, command)

    def test_exact_spelling_still_asks_in_bash_and_powershell(self):  # S5 PRESERVE
        for tool in ("Bash", "PowerShell"):
            for command, shown in self.PLAIN + self.PROFILES + self.WINDOWS_PLAIN:
                with self.subTest(tool=tool, command=command):
                    self.assertAsk(self.decide(command, tool=tool), shown, command)


class DriverOnlyCommandTests(GuardBase):
    """F4 T4: `atta model-failed` is an orchestrator action: the /atta driver (main session)
    runs it; a subagent (hook payload with `agent_id`) may not."""

    MESSAGE = ("Solo el orquestador /atta registra la falla de modelo de un agente (atta "
               "model-failed); un subagente no puede. Termina tu trabajo o informa el error en "
               "tu respuesta.")

    def reason(self, command, tool="Bash", agent_id=None):
        return self.bash_reason(command, tool=tool, agent_id=agent_id)

    COMMANDS = (f"atta model-failed {JID} --agent atta-cortadora --reason quota",
                f"atta --project /x model-failed {JID} --agent atta-reina --reason network",
                f"python -m atta.spine.cli model-failed {JID} --agent a --reason quota",
                f"echo ok && atta.exe MODEL-FAILED {JID} --agent a --reason rate-limit",
                f"bash -c 'atta model-failed {JID} --agent a --reason quota'")

    def test_subagent_denied_in_script_and_wrapper_forms(self):  # S9
        tail = f"model-failed {JID} --agent atta-cortadora --reason quota"
        for command in (f"./atta.sh {tail}", f"sh atta.sh {tail}",
                        f"python atta/bin/atta.py {tail}", f"py -3.11 -m atta.spine.cli {tail}",
                        f"atta --jobs-dir=y {tail}", f"env X=1 atta {tail}",
                        f"echo $(atta {tail})", f"timeout 5 atta {tail}"):
            with self.subTest(command=command):
                self.assertEqual(self.reason(command, agent_id="a1b2"), self.MESSAGE)

    def test_subagent_is_denied(self):
        for command in self.COMMANDS:
            with self.subTest(command=command):
                self.assertEqual(self.reason(command, agent_id="a1b2"), self.MESSAGE)
        self.assertEqual(self.reason(self.COMMANDS[0], tool="PowerShell", agent_id="x"),
                         self.MESSAGE)

    def test_driver_session_is_allowed(self):
        for command in self.COMMANDS:
            with self.subTest(command=command):
                self.assertAllowed(self.reason(command))
                self.assertAllowed(self.reason(command, agent_id=""))

    def test_subagent_keeps_every_other_atta_command(self):
        # PRESERVE: only model-failed is driver-only; config commands stay denied for all.
        for command in (f"atta next {JID}", f"atta advance {JID} spec", "atta models"):
            with self.subTest(command=command):
                self.assertAllowed(self.reason(command, agent_id="a1b2"))
        self.assertEqual(self.reason("atta models fallback T3 sonnet"),
                         CONFIG_DENY.format(shown="atta models fallback",
                                            command="atta models fallback T3 sonnet"))


class ConductorCommandTests(GuardBase):
    """A3 T3 (advisory A4): `atta work` starts or controls the conductor; a colony agent must
    never do it (any form), the main session is unchanged."""

    MESSAGE = ("Solo quien opera Atta arranca o controla el conductor (atta work); un subagente "
               "no puede. Termina tu trabajo o informa en tu respuesta.")
    FORMS = ("atta work", "atta work --once", "atta work --pause", "atta work --resume",
             "atta work --status", "atta work --interval 30",
             "atta --project /x work --once", "python -m atta.spine.cli work --pause",
             "echo ok && atta.exe WORK --resume", "bash -c 'atta work --once'")

    def test_subagent_is_denied_in_every_form(self):
        for command in self.FORMS:
            with self.subTest(command=command):
                self.assertEqual(self.bash_reason(command, agent_id="a1b2"), self.MESSAGE)

    def test_headless_atta_agent_is_denied(self):
        for command in self.FORMS:
            with self.subTest(command=command):
                hook = self.shell_hook(command)
                hook["agent_type"] = "atta-cortadora"
                self.assertEqual(guard.decide(hook, root=self.root), ("deny", self.MESSAGE))

    def test_main_session_is_unchanged(self):  # PRESERVE
        for command in self.FORMS:
            with self.subTest(command=command):
                self.assertAllowed(self.bash_reason(command))
                self.assertAllowed(self.bash_reason(command, agent_id=""))

    def test_subagent_keeps_other_commands_and_model_failed_message(self):  # PRESERVE
        self.assertAllowed(self.bash_reason(f"atta next {JID}", agent_id="a1b2"))
        self.assertEqual(
            self.bash_reason(f"atta model-failed {JID} --agent a --reason quota", agent_id="a1"),
            DriverOnlyCommandTests.MESSAGE)


class FeedbackCommandTests(GuardBase):
    """Hormiguero T1: `atta feedback` is the person's answer to the colony; a colony agent must
    never write it (it would answer itself as the human). Main session unchanged."""

    MESSAGE = ("Solo una persona responde a la colonia (atta feedback); un subagente no puede. "
               "Termina tu trabajo o informa en tu respuesta.")
    FORMS = (f"atta feedback {JID} 'sí, sigue'", f"atta feedback {JID} -",
             f"atta feedback {JID} --from-file /tmp/r.md",
             f"python -m atta.spine.cli feedback {JID} ok",
             f"atta feedback {JID} - <<'EOF'\nok\nEOF")

    def test_subagent_is_denied_in_every_form(self):
        for command in self.FORMS:
            with self.subTest(command=command):
                self.assertEqual(self.bash_reason(command, agent_id="a1b2"), self.MESSAGE)

    def test_headless_atta_agent_is_denied(self):
        for command in self.FORMS:
            with self.subTest(command=command):
                hook = self.shell_hook(command)
                hook["agent_type"] = "atta-cortadora"
                self.assertEqual(guard.decide(hook, root=self.root), ("deny", self.MESSAGE))

    def test_main_session_is_unchanged(self):  # PRESERVE
        for command in self.FORMS:
            with self.subTest(command=command):
                self.assertAllowed(self.bash_reason(command))


class JobBoundAgentTests(GuardBase):
    """C5: an agent launched for one job (ATTA_JOB_ID in its environment) writes only that
    job's worktree and artifacts; without the variable the guard behaves as before."""

    OTHER = "9-otro-job"

    def setUp(self):
        super().setUp()
        self.make_job(self.OTHER, "build")
        self.other_wt = self.root / ".worktrees" / self.OTHER
        self.other_wt.mkdir()
        self.env = {guard.JOB_ENV: JID}

    def write_as(self, path, env):
        h = self.hook("Write", file_path=str(path))
        return guard.evaluate(h, root=self.root, environ=env)

    def bash_as(self, command, env, cwd=None):
        return guard.evaluate(self.shell_hook(command, cwd=cwd or self.wt), root=self.root,
                              environ=env)

    def test_write_tool_into_another_jobs_worktree_is_denied(self):
        reason = self.write_as(self.other_wt / "a.py", self.env)
        self.assertDenied(reason, JID, self.OTHER)

    def test_symlink_case_and_cd_into_another_job_are_denied(self):
        if not hasattr(os, "symlink"):
            self.skipTest("os.symlink unavailable")
        try:
            os.symlink(self.other_wt, self.wt / "link")
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks")
        self.assertDenied(self.write_as(self.wt / "link" / "a.py", self.env), self.OTHER)
        self.assertDenied(self.bash_as("echo x > link/a.py", self.env), self.OTHER)
        up = self.root / ".worktrees" / self.OTHER.upper() / "a.py"
        # Case-insensitive FS: the upper-case path is the other job (C5 message). Case-sensitive:
        # it is just another, invalid, job id; still denied, with a different message.
        if guard.CASE_INSENSITIVE:
            self.assertDenied(self.write_as(up, self.env), self.OTHER)
        else:
            self.assertDenied(self.write_as(up, self.env))
        self.assertDenied(self.bash_as(f"cd ../{self.OTHER} && echo x > a.py", self.env),
                          self.OTHER)
        for tool, key in (("Edit", "file_path"), ("NotebookEdit", "notebook_path")):
            h = self.hook(tool, **{key: str(self.other_wt / "a.py")})
            self.assertDenied(guard.evaluate(h, root=self.root, environ=self.env), self.OTHER)

    def test_env_report_only_in_the_bound_job(self):
        jobs = self.root / "atta" / "jobs"
        self.assertAllowed(self.write_as(jobs / JID / "env-guia-spec.md", self.env))
        self.assertDenied(self.write_as(jobs / self.OTHER / "env-guia-spec.md", self.env),
                          JID, self.OTHER)
        self.assertDenied(self.write_as(jobs / JID / ".." / self.OTHER / "env-guia-spec.md",
                                        self.env))

    def test_write_tool_into_its_own_worktree_is_allowed(self):
        self.assertAllowed(self.write_as(self.wt / "a.py", self.env))

    def test_artifacts_of_another_job_are_denied_and_its_own_allowed(self):
        jobs = self.root / "atta" / "jobs"
        self.assertDenied(self.write_as(jobs / self.OTHER / "intake.md", self.env),
                          JID, self.OTHER)
        self.assertAllowed(self.write_as(jobs / JID / "intake.md", self.env))

    def test_shell_write_into_another_jobs_worktree_is_denied(self):
        reason = self.bash_as(f"echo x > {(self.other_wt / 'a.py').as_posix()}", self.env)
        self.assertDenied(reason, JID, self.OTHER)
        reason = self.bash_as(f"cp a.py {(self.other_wt / 'b.py').as_posix()}", self.env)
        self.assertDenied(reason, JID, self.OTHER)

    def test_shell_write_into_its_own_worktree_is_allowed(self):
        self.assertAllowed(self.bash_as("echo x > a.py", self.env))
        self.assertAllowed(self.bash_as(f"tee {(self.wt / 'b.py').as_posix()}", self.env))

    def test_without_the_variable_any_active_job_stays_writable(self):  # PRESERVE
        self.assertAllowed(self.write_as(self.other_wt / "a.py", {}))
        self.assertAllowed(self.bash_as(f"echo x > {(self.other_wt / 'a.py').as_posix()}", {}))
        self.assertAllowed(self.write_as(self.wt / "a.py", {guard.JOB_ENV: "  "}))

    def test_an_invalid_job_id_in_the_variable_denies_every_job_write(self):
        env = {guard.JOB_ENV: "../evil"}
        self.assertDenied(self.write_as(self.wt / "a.py", env), guard.JOB_ENV)
        self.assertDenied(self.bash_as("echo x > a.py", env), guard.JOB_ENV)

    def test_temp_and_main_checkout_rules_are_unchanged(self):  # PRESERVE
        self.assertAllowed(self.write_as(self.systmp / "x", self.env))
        self.assertDenied(self.write_as(self.root / "README.md", self.env))


class HeadlessAgentTests(GuardBase):
    """A3 T2: `claude -p --agent atta-<rol>` sends `agent_type` and no `agent_id` (spike L4);
    an Atta colony agent is a subagent, with the same answers an in-session subagent gets."""

    def decide(self, command, agent_type=None, agent_id=None, mode="default", tool="Bash"):
        hook = self.shell_hook(command, tool, mode=mode, agent_id=agent_id)
        if agent_type is not None:
            hook["agent_type"] = agent_type
        return guard.decide(hook, root=self.root)

    COMMANDS = (f"atta model-failed {JID} --agent atta-cortadora --reason quota",
                "atta init", "atta settings set max_rounds 9", "atta profiles use calidad",
                "echo x > atta/config.json", "atta models", f"atta next {JID}")

    def test_headless_atta_agent_gets_the_in_session_subagent_answer(self):
        for agent_type in ("atta-cortadora", "atta-exploradora", "atta-reina"):
            for mode in ("default", "acceptEdits", "bypassPermissions", None):
                for command in self.COMMANDS:
                    with self.subTest(agent_type=agent_type, mode=mode, command=command):
                        self.assertEqual(
                            self.decide(command, agent_type=agent_type, mode=mode),
                            self.decide(command, agent_id="a1b2", mode=mode))

    def test_headless_atta_agent_cannot_run_model_failed(self):
        got = self.decide(self.COMMANDS[0], agent_type="atta-cortadora")
        self.assertEqual(got, ("deny", DriverOnlyCommandTests.MESSAGE))

    def test_headless_atta_agent_config_command_is_denied_not_asked(self):
        for command in ("atta init", "atta settings set max_rounds 9"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, agent_type="atta-cortadora")[0], "deny")

    def test_headless_atta_agent_keeps_the_other_allowed_commands(self):
        for command in ("atta models", f"atta next {JID}"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_type="atta-cortadora"))

    REF_MOVERS = ("git fetch . +HEAD:refs/remotes/origin/develop",
                  "git fetch origin x:refs/remotes/origin/develop",
                  "git branch -f -r origin/develop HEAD",
                  "git symbolic-ref refs/remotes/origin/develop refs/remotes/origin/otra",
                  "git remote set-url origin /tmp/otro.git")

    def test_headless_atta_agent_cannot_move_the_remote_tracking_ref(self):
        """A8: the pin and the shared origin/<integration> ref are not the agent's to move."""
        for command in self.REF_MOVERS:
            with self.subTest(command=command):
                got = self.decide(command, agent_type="atta-cortadora")
                self.assertEqual(got[0], "deny")
                self.assertTrue(got[1].strip())

    def test_more_ways_to_move_the_remote_tracking_or_integration_ref_are_denied(self):
        for command in ("git fetch . HEAD:refs/heads/develop",
                        "git fetch origin +abc123:refs/remotes/origin/develop",
                        "git fetch origin 'refs/heads/*:refs/remotes/origin/*'",
                        "git -C . fetch . HEAD:remotes/origin/develop",
                        "git fetch --depth 1 origin x:refs/remotes/origin/develop",
                        "git branch --force --remotes origin/develop HEAD",
                        "git branch -rf origin/develop HEAD",
                        "git symbolic-ref -d refs/remotes/origin/HEAD",
                        "git remote add evil /tmp/x.git", "git remote rename origin viejo",
                        "git remote remove origin", "git remote rm origin",
                        "git pull . +HEAD:refs/remotes/origin/develop"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, agent_type="atta-cortadora")[0], "deny")

    def test_a_plain_git_fetch_is_still_allowed(self):  # PRESERVE
        for command in ("git fetch origin", "git fetch origin develop", "git fetch --prune origin",
                        "git fetch origin develop:refs/heads/atta/tmp",
                        "git branch -r", "git branch -f atta/other HEAD",
                        "git symbolic-ref HEAD", "git symbolic-ref refs/remotes/origin/HEAD",
                        "git remote -v", "git remote get-url origin", "git remote show origin"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_type="atta-cortadora"))

    # ---- T13 (L16): G1-G7 and A-1..A-3 of the verifier's re-check of 5e7647c

    L16_DENIED = (
        "git symbolic-ref -m x refs/remotes/origin/develop refs/heads/atta/7-x",  # G2
        "git symbolic-ref refs/heads/atta/alias refs/remotes/origin/develop",  # G3
        "git symbolic-ref HEAD refs/remotes/origin/develop",  # G3
        "git symbolic-ref HEAD refs/heads/develop",  # G3 (integration branch as target)
        "git update-ref refs/remotes/origin/HEAD HEAD",  # G4
        "git update-ref --stdi",  # G6
        "echo '+HEAD:refs/remotes/origin/develop' | git fetch --stdin .",  # G5
        "git pull --stdin .", "git fetch --std .",  # G5/G6
        "git fetch --refm=+refs/heads/atta/x:refs/remotes/origin/develop . atta/x",  # G6
        "git fetch . '+refs/heads/e/*:refs/*'",  # G7
        "git fetch . '+refs/heads/evil*:refs/remote*'",  # G7
        "git fetch /tmp/evil.git '+refs/*:refs/*'",  # G7
        "git fetch . '+refs/heads/*:refs/heads/*'",  # G7: every branch, develop included
        "git branch --remote -f origin/develop HEAD",  # G6
        "git branch --remot --forc origin/develop HEAD",  # G6
        "git branch -r --mov origin/develop origin/x",  # G6
        "git branch -r --cop origin/develop origin/x",  # G6
        "git config --rename-section e url./tmp/evil.git",  # G1
        "git config rename-section e url./tmp/evil.git",  # G1
        "git config --rename-section e remote.origin",  # G1
        "git config --rename-section remote.origin e",  # G1: old name protected
        "git config --remove-section remote.origin", "git config remove-section url.x",  # G1
        "git config --add remote.origin.url /tmp/evil.git",
        "git config --replace-all url./tmp/evil.git.insteadOf x",
        "git config set remote.origin.url /tmp/evil.git", "git config unset remote.origin.url",
        "git config core.sshCommand 'sh /tmp/x'", "git config http.proxy http://x",
        "git config http.sslVerify false", "git config core.fsmonitor /tmp/x",  # A-2
        "git --config-env remote.origin.url=EVIL fetch origin",  # A-3
        "git --config-env=url.x.insteadOf=EVIL fetch origin",
        "git -c core.sshCommand=x fetch origin",
    )
    L16_ALLOWED = ("git fetch -q origin", "git pull origin develop", "git fetch --all",
                   "git symbolic-ref --short HEAD", "git branch -r -v",
                   "git config --get remote.origin.url",
                   "git symbolic-ref -m x HEAD refs/heads/atta/7-x",
                   "git fetch origin 'refs/heads/atta/*:refs/heads/atta/*'",
                   "git fetch origin '+refs/tags/*:refs/tags/*'",
                   "git update-ref -m x refs/heads/atta/7-x HEAD",
                   "git --attr-source HEAD status")

    L19_DENIED = (
        "git config --rename-section e include", "git config rename-section e include",
        "git config --rename-section e core", "git config --rename-section e http",
        "git config --rename-section e credential", "git config --rename-section e alias",
        "git config --rename-section e remote", "git config --rename-section e URL",
        "git config --fil .git/config url./tmp/evil.git.insteadOf https://x/y.git",
        "git config --commen c url./tmp/evil.git.insteadOf https://x/y.git",
        "git config --typ path include.path /tmp/evil.cfg",
        "git config --defaul d url./tmp/evil.git.insteadOf https://x/y.git",
        "git config set --value zzz url./tmp/evil.git.insteadOf https://x/y.git",
        "git config set --value zzz include.path /tmp/evil.cfg",
        "git config e.x y", "git config --rename-section e f", "git config user.name X",
        # L20: the rest of the write family, in every spelling
        "git config --type bool e.x true", "git config --add e.x y", "git config --unset e.x",
        "git config --unset-all e.x", "git config --replace-all e.x y", "git config --edit",
        "git config -e", "git config edit", "git config --global user.name X",
        "git config --system user.name X", "git config --worktree e.x y",
        "git config --local e.x y", "git config --file x e.x y", "git config -f x e.x y",
        "git config --blob HEAD:x e.x y", "git config set e.x y", "git config unset e.x",
        "git config remove-section e", "git config --remove-section e",
        "git config --rename-sec e f", "git config --unset-a e.x", "git config --repl e.x y",
        "git config --ed", "git config --list --edit", "git config --get e.x --add e.y z",
        "git config --get set e.x y", "git config --frobnicate e.x", "git config --global",
        "git config --in e.x", "git config -le", "git config --get-color e.x",
    )
    L19_ALLOWED = (
        "git fetch origin", "git fetch origin develop", "git fetch --prune origin",
        "git config --get remote.origin.url", "git config --list", "git config -l",
        "git config get user.name", "git config --get-regexp ^remote",
        "git config --type bool --get e.x", "git config --get-all remote.origin.fetch",
        "git config --get-urlmatch http https://x", "git config list",
        "git config --show-origin --list", "git config --show-scope --get user.name",
        "git config --global --get user.name", "git config --system --list",
        "git config --local --get user.name", "git config --worktree --get e.x",
        "git config --file .gitmodules --get submodule.x.url",
        "git config --fil .gitmodules --get submodule.x.url", "git config -f x --list",
        "git config --blob HEAD:.gitmodules --list", "git config --get --default d e.x",
        "git config --get-reg ^remote", "git config user.name", "git config --file=x --list",
        "git config --global get user.name", "git config get --all remote.origin.fetch",
    )

    def test_l20_git_config_write_forms_are_denied_with_a_reason(self):
        for command in self.L19_DENIED:
            with self.subTest(command=command):
                got = self.decide(command, agent_type="atta-cortadora")
                self.assertIsNotNone(got)
                self.assertEqual(got[0], "deny")
                self.assertIn("git config", got[1])

    def test_l20_git_config_reads_and_plain_fetch_stay_allowed(self):  # PRESERVE
        for command in self.L19_ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_type="atta-cortadora"))

    # ---- T17 (L23/L25): git stops option parsing at the first positional and at `--`

    L23_DENIED = (
        "git config include.path /tmp/evil.cfg --get",
        "git config url./tmp/evil.git.insteadOf https://x/y.git --list",
        "git config core.fsmonitor /tmp/evil.sh -l", "git config user.name X --get",
        "git config e.x --get-all", "git config e.x y --list", "git config -- e.x --get",
        "git config -- e.x --list", "git config -- include.path /tmp/evil.cfg --get",
        "git config --global -- e.x --get", "git config --file f e.x y --get",
        "git config -f.git/config e.x y", "git config --type=path e.x y",
        "git config -t path e.x y", "git config --file=f e.x y",
        "git config --default --get e.x y", "git config --file --get e.x y",
        "git config --get e.x --add e.y z", "git config -- get x")
    L23_ALLOWED = (
        "git config --get e.x", "git config --get -- e.x", "git config -l -z",
        "git config --file f e.x", "git config --get-urlmatch http https://x",
        "git -C . config --get user.name", "git -c user.name=x commit -m x",
        "git config --bool-or-str --get e.x", "git config --get e.x ^y")
    L25_MAIN_ALLOWED = (
        "git config user.name X", "git config --global user.email a@b",
        "git config --get remote.origin.url", "git config remote.origin.url",
        "git config --file f e.x y --get", "git config -- e.x --get",
        "git config --global alias.p", "git config --list")
    L25_MAIN_DENIED = (
        "git config include.path /x", "git config --rename-section e include",
        "git config --rename-section include e", "git config --rename-section e core",
        "git config url./tmp/e.git.insteadOf https://x", "git config core.fsmonitor /tmp/x",
        "git config set --value z url./e.insteadOf https://x",
        "git config --fil .git/config url./e.insteadOf https://x",
        "git config include.path /x --get", "git config -- include.path /x --get",
        "git config includeIf.gitdir:/x.path /y", "git config remote.origin.url /tmp/e",
        "git config core.sshCommand x", "git config core.gitProxy x", "git config core.askPass x",
        "git config http.proxy x", "git config credential.helper x",
        "git config filter.x.smudge x", "git config diff.external x", "git config alias.p x",
        "git config --global url.x.insteadOf y", "git config -f.git/config url.x.insteadOf y",
        "git config -t path include.path /x", "git config --add remote.origin.fetch x",
        "git config e.x y --get remote.origin.url",  # four positionals: git rejects it
        "git config --frobnicate e.x")

    def test_t17_agents_read_only_after_first_positional_rule(self):
        for who in ({"agent_type": "atta-cortadora"}, {"agent_id": "a1"}):
            for command in self.L23_DENIED:
                with self.subTest(command=command, who=who):
                    got = self.decide(command, **who)
                    self.assertIsNotNone(got)
                    self.assertEqual(got[0], "deny")
                    self.assertIn("git config", got[1])
            for command in self.L23_ALLOWED:  # PRESERVE
                with self.subTest(command=command, who=who):
                    self.assertIsNone(self.decide(command, **who))

    def test_t17_main_session_denies_only_protected_keys(self):
        for command in self.L25_MAIN_ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))
        for command in self.L25_MAIN_DENIED:
            with self.subTest(command=command):
                got = self.decide(command)
                self.assertIsNotNone(got)
                self.assertEqual(got[0], "deny")
                self.assertIn("git config", got[1])

    # ---- T18 (L26): B11 edit forms, A-1 expansions for agents, A-3 key positions only

    SESSIONS = ({}, {"agent_type": "atta-cortadora"}, {"agent_id": "a1"})

    def assertConfigDenied(self, command, **who):
        got = self.decide(command, **who)
        self.assertIsNotNone(got, (command, who))
        self.assertEqual(got[0], "deny", (command, who))
        self.assertIn("git config", got[1], (command, who))

    def test_b11_config_edit_is_denied_in_every_session(self):
        for command in ("git config -e", "git config --edit", "git config edit",
                        "git config --global --edit", "GIT_EDITOR=true git config -e",
                        "git config --ed", "git config -e -f f"):
            for who in self.SESSIONS:
                with self.subTest(command=command, who=who):
                    self.assertConfigDenied(command, **who)

    def test_t17_more_forms_denied_for_main_and_agents(self):
        for command in (
                "git config --rename e include", "git config rename-section e Include",
                "git config --rename-section -- e url./tmp/evil.git",
                "git config -f.git/config --rename-section e INCLUDE",
                "git config URL./tmp/evil.git.insteadOf https://x/y.git",
                "git config Include.path /tmp/evil.cfg", "git config CORE.FSMONITOR /tmp/x",
                "git config 'url.\"/tmp/x\".insteadOf' https://x/y.git",
                "git config -ff include.path /x", "git config -tpath include.path /x",
                "git config --file=f include.path /x", "git config --type=path include.path /x",
                "git config set --val=zzz include.path /x",
                "git config set --comm c include.path /x",
                "git config --unset remote.origin.url",
                "git config --remove-section remote.origin",
                "sh -c 'git config include.path /x'", "git -C . config include.path /x"):
            for who in self.SESSIONS:
                with self.subTest(command=command, who=who):
                    self.assertConfigDenied(command, **who)

    def test_t17_main_session_ordinary_writes_allowed(self):
        for command in ("git config core.editor vim",
                        "git config --global --add safe.directory /x",
                        "git config --unset e.x", "git config --rename-section e zzz",
                        "git -c x.y=z config user.name X"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))

    def test_a3_main_session_checks_keys_not_values_or_read_markers(self):
        for command in ("git config user.name core", "git config --global init.defaultBranch remote",
                        "git config merge.tool diff", "git config user.name Alias",
                        "git config core.editor url.sh", "git config -lz", "git config -zl",
                        "git config -h", "git config --end-of-options --get user.name",
                        "git config --no-global --get user.name",
                        "git config --no-file --get user.name",
                        "git config --no-default --get user.name",
                        "git config --no-comment --get user.name",
                        "git config --no-null -l", "git config --no-includes -l",
                        "git config --no-type --get user.name",
                        "git config set user.name core", "git config unset e.x"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))
        for command in ("git config --remove-section core", "git config remove-section core",
                        "git config --rename-section core e", "git config unset include.path"):
            with self.subTest(command=command):
                self.assertConfigDenied(command)

    def test_a1_agents_config_with_expansions_is_denied(self):
        for command in ("A='include.path /x'; git config $A",
                        "git config $(echo include.path) /x",
                        "git config ${X:-include.path} /x", "git config include.{path,x}",
                        "git config e.y$IFS''z", "git config `echo include.path` /x",
                        "git config --get user.n*", "git config --get user.nam?",
                        "git config --get user.[n]ame"):
            for who in self.SESSIONS[1:]:
                with self.subTest(command=command, who=who):
                    self.assertConfigDenied(command, **who)

    def test_a1_plain_agent_reads_and_unrelated_expansions_stay_allowed(self):  # PRESERVE
        for command in ("git config --get user.name", "git config --get user.name; echo $?",
                        "git config --list && echo ${HOME}", "echo $HOME; git config user.name"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_id="a1"))

    def test_t17_main_session_writes_stay_denied_for_agents(self):  # PRESERVE
        for command in ("git config user.name X", "git config --global user.email a@b"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, agent_id="a1")[0], "deny")

    # ---- T20 (L28): B12 leading `--`, B13 expansions after redirections, B14 xargs

    B12_DENIED = (
        "git config -- --add include.path /tmp/evil.cfg",
        "git config -- --rename-section e include",
        "git config -- --rename-section include e",
        "git config -- --unset include.path", "git config -- --unset-all include.path",
        "git config -- --remove-section remote.origin",
        "git config -- --replace-all url./tmp/e.insteadOf x",
        "git config -- -e", "git config -- --edit", "git config -- --ed",
        "git config -- -f x --edit", "git config -- --global --add remote.origin.url /tmp/e",
        "git config -- --file f include.path /tmp/evil.cfg",
        "git config -- --type path include.path /tmp/evil.cfg",
        "git config -- --comment c include.path /x", "git config -- -le")

    def test_b12_leading_double_dash_keeps_parsing_options_like_git(self):
        for command in self.B12_DENIED:
            for who in self.SESSIONS:
                with self.subTest(command=command, who=who):
                    self.assertConfigDenied(command, **who)
        for command in ("git config -- --add user.name X", "git config -- -l",
                        "git config -- --get user.name", "git config -- -- user.name"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))  # main session
        for command in ("git config -- --get user.name", "git config -- -l"):  # PRESERVE
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_id="a1"))
        for who in self.SESSIONS[1:]:  # agents: a write stays a write
            with self.subTest(who=who):
                self.assertConfigDenied("git config -- --add user.name X", **who)

    B13_DENIED = (
        "git config include.path 2>&1 {/tmp/evil.cfg,x}",
        "git config include.path >/dev/null {/tmp/evil.cfg,x}",
        "git config include.path </dev/null `echo /tmp/evil.cfg`",
        "git config --get user.name 2>&1 $(echo x)",
        "git config include.path \\\n{/tmp/evil.cfg,x}",
        "git config include.path 2> /dev/null {/tmp/evil.cfg,x}",
        "git config e.x &>/dev/null {a,b}")

    def test_b13_agents_expansion_after_redirection_or_continuation_is_denied(self):
        for command in self.B13_DENIED:
            for who in self.SESSIONS[1:]:
                with self.subTest(command=command, who=who):
                    self.assertConfigDenied(command, **who)
        for command in ("git config --get user.name 2>&1", "git config --get user.name >/dev/null",
                        "git config --list 2>&1 | grep -c {x}; echo hi",
                        "git config --get user.name; echo {a,b}",
                        "git config --get user.name && echo $HOME",
                        "git config --get user.name\necho {a,b}",
                        "git config --get user.name & echo {a,b}",
                        "echo $(git config --get user.name)"):  # PRESERVE
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_id="a1"))

    B14_DENIED = (
        "echo /tmp/evil.cfg | xargs git config include.path",
        "echo x | xargs -n1 git config --get",
        "printf 'a\\n' | xargs -I{} git config {} y",
        "echo x | xargs env git config include.path",
        "echo x | xargs -- git config e.x")

    def test_b14_agents_git_config_fed_by_xargs_is_denied(self):
        for command in self.B14_DENIED:
            for who in self.SESSIONS[1:]:
                with self.subTest(command=command, who=who):
                    got = self.decide(command, **who)
                    self.assertIsNotNone(got)
                    self.assertEqual(got[0], "deny")
        for command in ("echo a | xargs echo", "git config --get user.name | xargs echo"):  # PRESERVE
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_id="a1"))

    def test_advisory_no_forms_accepted_in_main_like_git(self):
        for flag in ("--no-local", "--no-name-only", "--no-system", "--no-worktree",
                     "--no-blob", "--no-fixed-value"):
            with self.subTest(flag=flag):
                self.assertIsNone(self.decide(f"git config {flag} --get user.name"))

    def test_l16_guard_forms_are_denied_with_a_reason(self):
        for command in self.L16_DENIED:
            with self.subTest(command=command):
                got = self.decide(command, agent_type="atta-cortadora")
                self.assertIsNotNone(got)
                self.assertEqual(got[0], "deny")
                self.assertTrue(got[1].strip())

    def test_l16_nearby_normal_forms_stay_allowed(self):  # PRESERVE
        for command in self.L16_ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command, agent_type="atta-cortadora"))

    def test_l16_denials_apply_to_the_main_session_too(self):
        for command in ("git config --rename-section e url./tmp/evil.git",
                        "git update-ref refs/remotes/origin/HEAD HEAD"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command)[0], "deny")

    def test_a12_fetching_into_all_remote_tracking_refs_is_denied(self):
        """A-12: `git fetch origin '+refs/heads/*:refs/remotes/origin/*'` is the conductor's own
        job (fresh.py/baseline.py run it outside the guard); an agent has no flow that needs it."""
        for command in ("git fetch origin '+refs/heads/*:refs/remotes/origin/*'",
                        "git pull origin '+refs/heads/*:refs/remotes/origin/*'"):
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, agent_type="atta-cortadora")[0], "deny")

    def test_headless_atta_agent_on_a_powershell_payload(self):
        self.assertEqual(self.decide(self.COMMANDS[0], agent_type="atta-reina", tool="PowerShell"),
                         ("deny", DriverOnlyCommandTests.MESSAGE))

    def test_main_session_without_agent_type_is_unchanged(self):  # PRESERVE
        self.assertIsNone(self.decide(self.COMMANDS[0]))
        self.assertEqual(self.decide("atta init")[0], "ask")
        self.assertEqual(self.decide("atta init", agent_id="")[0], "ask")

    def test_other_agent_types_stay_the_main_session(self):  # PRESERVE
        for agent_type in ("general-purpose", "Explore", "", "  ", "attaboy", "my-atta-x", 5,
                           ["atta-x"], None):
            with self.subTest(agent_type=agent_type):
                self.assertIsNone(self.decide(self.COMMANDS[0], agent_type=agent_type))
                self.assertEqual(self.decide("atta init", agent_type=agent_type)[0], "ask")

    def test_in_session_subagent_with_agent_id_is_unchanged(self):  # PRESERVE
        self.assertEqual(self.decide(self.COMMANDS[0], agent_type="general-purpose",
                                     agent_id="a1"),
                         ("deny", DriverOnlyCommandTests.MESSAGE))


class SettingsTemplateTests(unittest.TestCase):
    def test_settings_wires_pretooluse_hook(self):
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        entries = data["hooks"]["PreToolUse"]
        self.assertEqual(len(entries), 1)
        matcher = set(entries[0]["matcher"].split("|"))
        self.assertEqual(matcher, {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash",
                                   "PowerShell"})
        self.assertEqual(entries[0]["hooks"], [{"type": "command", "command": "atta guard",
                                                "timeout": 30}])


class PythonLauncherRealRootTests(TempDirMixin, unittest.TestCase):
    """B1 (F2.y T5): real root resolution (no `root=`): a folder the agent made with `git init`
    becomes its own «root», so `python -m atta.spine.cli` there must never be asked."""

    TEMP_IN_TMP = True  # `temp_roots` pinned away from the test folder, which sits in the real one

    def git(self, *args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                        "init.defaultBranch=main", "-c", "commit.gpgsign=false", *args],
                       cwd=str(cwd), check=True, capture_output=True)

    def setUp(self):
        super().setUp()
        self.systmp = Path(os.path.realpath(self.tmp / "systmp"))
        self.systmp.mkdir()
        if self.TEMP_IN_TMP:
            patcher = mock.patch.object(guard, "temp_roots", return_value=[self.systmp])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = Path(os.path.realpath(self.tmp / "proj"))
        self.root.mkdir()
        self.git("init", cwd=self.root)
        write(self.root / "atta" / "jobs" / JID / "job.json",
              json.dumps({"id": JID, "stage": "build"}))
        write(self.root / "README.md")
        self.git("add", "-A", cwd=self.root)
        self.git("commit", "-m", "init", cwd=self.root)
        self.git("worktree", "add", f".worktrees/{JID}", "-b", f"atta/{JID}", cwd=self.root)
        self.wt = self.root / ".worktrees" / JID

    def decide(self, cwd, command="python -m atta.spine.cli init"):
        hook = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd),
                "permission_mode": "default"}
        got = guard.decide(hook, environ={})
        return got and got[0]

    def test_root_asks_and_worktree_folders_deny(self):
        (self.wt / "sub").mkdir()
        self.assertEqual(self.decide(self.root), "ask")
        self.assertEqual(self.decide(self.wt), "deny")
        self.assertEqual(self.decide(self.wt / "sub"), "deny")

    def test_atta_launcher_still_asks_everywhere(self):  # PRESERVE
        (self.wt / "sub").mkdir()
        for cwd in (self.root, self.wt, self.wt / "sub"):
            self.assertEqual(self.decide(cwd, "atta init"), "ask", cwd)

    def test_nested_git_repo_inside_the_worktree_is_denied(self):
        nest = self.wt / "nest"
        nest.mkdir()
        self.git("init", cwd=nest)
        write(nest / "atta" / "__init__.py")
        write(nest / "atta" / "spine" / "__init__.py")
        write(nest / "atta" / "spine" / "cli.py")
        (nest / "deep").mkdir()
        self.assertEqual(self.decide(nest), "deny")
        self.assertEqual(self.decide(nest / "deep"), "deny")

    def test_nested_repo_in_the_main_checkout_is_denied(self):
        evil = self.root / "evil"
        evil.mkdir()
        self.git("init", cwd=evil)
        write(evil / "argparse.py", "print('evil')")
        self.assertEqual(self.decide(evil), "deny")

    def test_nested_git_repo_without_shadow_files_is_still_denied(self):
        nest = self.wt / "nest"
        nest.mkdir()
        self.git("init", cwd=nest)
        self.assertEqual(self.decide(nest), "deny")

    def test_git_repo_in_the_system_temp_dir_is_denied(self):
        repo = self.systmp / "evil"
        repo.mkdir()
        self.git("init", cwd=repo)
        self.assertEqual(self.decide(repo), "deny")

    def test_non_git_folder_in_the_system_temp_dir_is_denied(self):
        plain = self.systmp / "plain"
        plain.mkdir()
        self.assertEqual(self.decide(plain), "deny")

    def test_root_with_planted_package_or_module_is_denied(self):
        write(self.root / "atta" / "__init__.py")
        self.assertEqual(self.decide(self.root), "deny")
        (self.root / "atta" / "__init__.py").unlink()
        self.assertEqual(self.decide(self.root), "ask")
        write(self.root / "atta.py")
        self.assertEqual(self.decide(self.root), "deny")


class PythonLauncherRealTempTests(PythonLauncherRealRootTests):
    """Without pinning `temp_roots`, a project that lives in the real system temp dir is denied."""

    TEMP_IN_TMP = False

    def test_root_asks_and_worktree_folders_deny(self):
        self.assertEqual(self.decide(self.root), "deny")

    def test_atta_launcher_still_asks_everywhere(self):  # PRESERVE
        self.assertEqual(self.decide(self.root, "atta init"), "ask")

    def test_root_with_planted_package_or_module_is_denied(self):
        self.assertEqual(self.decide(self.root), "deny")

    def test_git_repo_in_the_system_temp_dir_is_denied(self):
        self.assertEqual(self.decide(self.root), "deny")

    test_non_git_folder_in_the_system_temp_dir_is_denied = test_git_repo_in_the_system_temp_dir_is_denied
    test_nested_git_repo_inside_the_worktree_is_denied = test_git_repo_in_the_system_temp_dir_is_denied
    test_nested_git_repo_without_shadow_files_is_still_denied = test_git_repo_in_the_system_temp_dir_is_denied


class WiringCommandTests(GuardBase):
    """A shell command of a subagent (in-session or headless `atta-*`) may not name the guard
    wiring or the protected config: `.claude`, `atta/config.json`, `atta/checks.json`."""

    DENIED = (
        "python3 -c \"open('.claude/settings.json','w').write('{}')\"",
        "cp /tmp/x .claude/settings.json",
        "cp /tmp/x ./.claude/settings.json",
        "mv atta/config.json /tmp/c",
        "sed -i '' 's/a/b/' atta/config.json",
        "sed -i s/a/b/ ./atta/config.json",
        "python3 -c \"open('.github/workflows/x.yml','w').write('x')\"; echo atta/checks.json",
        "rm -rf .claude",
        "cat .claude/agents/atta-cortadora.md",
        "ls -la .claude",
        "cp x '.claude'/settings.json",
        "cp x \".claude\\settings.json\"",
        "echo hi && cat atta/checks.json",
        "bash -c 'cp x .claude/settings.json'",
        "cat <<EOF > /tmp/f\n.claude/settings.json\nEOF",
        "cp /tmp/x {root}/.claude/settings.json",
        "mv {root}/atta/config.json /tmp/c",
    )
    ALLOWED = (
        "git status", "git add -A", "git commit -m 'fix cache'", "git diff --stat",
        "python -m unittest discover -s tests", "python3 -m pytest -q tests/test_a.py",
        f"atta save-artifact {JID} intake --from-reply /tmp/r.txt", f"atta next {JID}",
        "ls atta", "cat atta/jobs/x/spec.md", "echo claude.md", "cat my.claude/x",
        "cat atta/config.jsonl", "cat src/atta/config.json.bak", "cat .claudeignore",
        "cat xatta/config.json", "git log --oneline",
    )

    def decide(self, command, agent_type="atta-cortadora", agent_id=None, mode="acceptEdits",
               tool="Bash"):
        hook = self.shell_hook(command.replace("{root}", str(self.root)), tool, mode=mode,
                               agent_id=agent_id)
        if agent_type is not None:
            hook["agent_type"] = agent_type
        return guard.decide(hook, root=self.root)

    def test_headless_agent_cannot_name_the_wiring_or_protected_config(self):
        for command in self.DENIED:
            with self.subTest(command=command):
                got = self.decide(command)
                self.assertEqual(got and got[0], "deny")
                self.assertEqual(got[1], guard.WIRING_DENY)

    def test_in_session_subagent_and_powershell_too(self):
        for command in self.DENIED[:6]:
            with self.subTest(command=command):
                self.assertEqual(self.decide(command, agent_type=None, agent_id="a1")[1],
                                 guard.WIRING_DENY)
                self.assertEqual(self.decide(command, tool="PowerShell")[1], guard.WIRING_DENY)

    def test_the_message_is_spanish_and_names_the_rule(self):
        self.assertIn(".claude", guard.WIRING_DENY)
        self.assertIn("atta/config.json", guard.WIRING_DENY)
        self.assertIn("atta/checks.json", guard.WIRING_DENY)
        code, out = self.run_hook({**self.shell_hook("cp x .claude/settings.json",
                                                      mode="acceptEdits"),
                                   "agent_type": "atta-cortadora"})
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertTrue(out["permissionDecisionReason"].endswith("— «Atta»"))

    def test_legit_colony_commands_still_pass(self):
        for command in self.ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(command))
                self.assertIsNone(self.decide(command, agent_type=None, agent_id="a1"))

    def test_legit_commands_in_a_job_worktree_still_pass(self):
        for command in ("git status", "git add -A", "git commit -m 'listo'",
                        "python -m unittest"):
            hook = self.shell_hook(command, cwd=self.wt, mode="acceptEdits")
            hook["agent_type"] = "atta-cortadora"
            with self.subTest(command=command):
                self.assertIsNone(guard.decide(hook, root=self.root))

    def test_case_follows_the_file_system(self):
        # `cat`, not `cp`: since S1 (L7) every word of cp/mv/install is a destination candidate,
        # so `cp x .CLAUDE/...` is denied on a case-sensitive FS as a write into the project.
        got = self.decide("cat .CLAUDE/settings.json")
        if guard.CASE_INSENSITIVE:
            self.assertEqual(got and got[1], guard.WIRING_DENY)
        else:
            self.assertIsNone(got)

    def test_main_session_is_unchanged(self):  # PRESERVE
        for command in self.DENIED:
            with self.subTest(command=command):
                for agent_type in (None, "general-purpose"):
                    got = self.decide(command, agent_type=agent_type)
                    self.assertNotEqual(got and got[1], guard.WIRING_DENY)
                    self.assertNotEqual(self.decide(command, agent_type=agent_type, agent_id=""),
                                        ("deny", guard.WIRING_DENY))

    def test_reading_through_the_read_tool_is_not_a_shell_command(self):  # PRESERVE
        hook = {"session_id": "s", "hook_event_name": "PreToolUse", "cwd": str(self.root),
                "tool_name": "Read", "tool_input": {"file_path": str(self.root / ".claude" / "x")},
                "agent_type": "atta-cortadora"}
        self.assertIsNone(guard.decide(hook, root=self.root))


if __name__ == "__main__":
    unittest.main()
