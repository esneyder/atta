"""`atta doctor` (F3 S3, G1): one line per check, a fix hint per failure, exit 1 only on ✗."""

import contextlib
import io
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from support import TempDirMixin

from atta.spine import cli, config, doctor, gate, initcmd, project
from atta.spine.store import JobStore
from atta.spine.timeutil import from_iso, to_iso

HAS_GIT = shutil.which("git") is not None
FAKEGH = Path(__file__).resolve().parent / "fakegh" / "fakegh.py"
LABELS = ["atta", "atta:needs-info", "atta:needs-human", "atta:needs-review", "atta:ratchet"]
CHECKS = {"checks": [{"name": "lint", "run": "ruff check ."},
                     {"name": "tests", "run": "python -m unittest"}], "timeout_s": 900}
PIP = "24.0"
CLAUDE = "2.1.0 (Claude Code)"


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args], cwd=str(cwd), check=True,
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)


def tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if ".git" in p.relative_to(root).parts or not p.is_file():
            continue
        out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


RED_BASE_LINE = ("✓ gate.red_base: warn (avisa si los tests nuevos del job pasan también en la "
                 "base, sin gastar ronda; es el valor por defecto, nuevo: para cambiarlo, atta "
                 "settings set gate.red_base off|enforce)")


@unittest.skipUnless(HAS_GIT, "git no disponible")
class DoctorBase(TempDirMixin, unittest.TestCase):
    """A healthy project: atta init, one check, develop pushed to a bare origin, fake gh."""

    def setUp(self):
        super().setUp()
        self.root = (self.tmp / "proj").resolve()
        self.root.mkdir()
        self.origin = self.tmp / "origin.git"
        self.bin = self.tmp / "bin"
        git("init", "-q", "--bare", str(self.origin), cwd=self.tmp)
        git("init", "-q", cwd=self.root)
        git("checkout", "-q", "-b", "develop", cwd=self.root)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(initcmd.run(self.root, no_github=True,
                                         templates_dir=project.TEMPLATES_DIR), 0)
        self.write_checks(CHECKS)
        workflow = self.root / ".github" / "workflows" / "ci.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("name: ci\n", encoding="utf-8")  # S8: a project that has CI
        self.set_matrix(True)  # a project that already took a side on the F4 routing matrix
        git("add", "-A", cwd=self.root)
        git("commit", "-q", "-m", "atta init", cwd=self.root)
        git("remote", "add", "origin", str(self.origin), cwd=self.root)
        git("push", "-q", "origin", "HEAD:develop", cwd=self.root)
        self.state = self.tmp / "fakegh.json"
        self.set_gh({"user": "operador", "repo": {"name": "proj"}, "repo_labels": list(LABELS)})
        self.which = {"atta": str(self.bin / "atta"), "atta-board": str(self.bin / "atta-board")}
        # What the Filtro's preflight finds on the PATH for the first command of a check (T6).
        self.commands = {"python": str(self.bin / "python"), "ruff": str(self.bin / "ruff")}
        self.claude = CLAUDE

    def set_matrix(self, value):
        """Put `routing_matrix` in atta/config.json (None: take the key out)."""
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("routing_matrix", None)
        if value is not None:
            data["routing_matrix"] = value
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def write_checks(self, data):
        (self.root / "atta" / "checks.json").write_text(json.dumps(data), encoding="utf-8")

    def set_gh(self, state):
        self.state.write_text(json.dumps(state), encoding="utf-8")

    def gh_calls(self):
        return [c["argv"] for c in
                json.loads(self.state.read_text(encoding="utf-8")).get("calls", [])]

    def run_doctor(self, *, no_github=False, via_cli=False, stdout=None, env=None,
                   jobs_dir=None):
        out = stdout if stdout is not None else io.StringIO()
        environ = {"ATTA_GH": str(FAKEGH), "FAKEGH_STATE": str(self.state), **(env or {})}
        with mock.patch.dict(os.environ, environ), \
                mock.patch.object(doctor, "_which", side_effect=self.which.get), \
                mock.patch.object(doctor, "_pip_version", return_value=PIP), \
                mock.patch.object(doctor, "_claude_version", side_effect=lambda: self.claude), \
                mock.patch.object(gate, "_command_which",
                                  side_effect=lambda name, path=None: self.commands.get(name)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            os.environ.pop("ATTA_ASCII", None)
            if via_cli:
                argv = ["--project", str(self.root)] + (
                    ["--jobs-dir", str(jobs_dir)] if jobs_dir else []) + ["doctor"] + (
                    ["--no-github"] if no_github else [])
                code = cli.main(argv)
            else:
                code = doctor.run(self.root, no_github=no_github)
        if stdout is not None:
            return code, None
        return code, out.getvalue()

    def base_sha(self):
        return git("rev-parse", "origin/develop", cwd=self.root).stdout.strip()

    def healthy_lines(self):
        py = f"{platform.python_version()} con pip {PIP} ({sys.executable})"
        return [
            f"Atta doctor: {self.root}",
            f"✓ atta está en el PATH ({self.bin / 'atta'})",
            f"✓ atta-board está en el PATH ({self.bin / 'atta-board'})",
            f"✓ Python {py}",
            f"✓ proyecto: {self.root} (repo git)",
            "✓ atta/config.json es válido",
            "✓ atta/checks.json tiene 2 checks",
            f"✓ remoto origin: {self.origin}",
            "✓ origin/develop existe: ahí integra Atta",
            "✓ el checkout principal (develop) está al día con origin/develop",
            f"✓ gate.baseline: warn (origin/develop {self.base_sha()[:7]} sin chequear; "
            "corre atta baseline)",
            RED_BASE_LINE,
            "✓ gh instalado (gh version 2.0.0 (fakegh))",
            "✓ gh tiene una sesión iniciada",
            "✓ la cuenta operador de gh ve el repo proj",
            "✓ labels de Atta en el repo: " + ", ".join(LABELS),
            "✓ ninguna otra fábrica comenta en los issues de la cola",
            "✓ .claude/agents: los 12 agentes de Atta",
            "✓ .claude/skills/atta/SKILL.md existe",
            "✓ /atta registrado (.claude/commands/atta.md)",
            "✓ hook del guard instalado (.claude/settings.json)",
            f"✓ Claude Code {CLAUDE}",
            "✓ archivos de Claude Code al día con esta versión de Atta",
        ]


class HealthyTest(DoctorBase):
    def test_healthy_project_is_all_ok_and_exits_0(self):
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), self.healthy_lines() + [
            "Resumen: 22 bien, 0 avisos, 0 fallas.",
            "Todo listo para correr /atta.",
            "— Atta",
        ])
        self.assertEqual(tree(self.root), before)
        self.assertIn(["repo", "view", "--json", "name"], self.gh_calls())
        self.assertIn(["auth", "status"], self.gh_calls())

    def test_cli_wiring_runs_doctor(self):
        code, out = self.run_doctor(via_cli=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[:len(self.healthy_lines())], self.healthy_lines())

    def test_ascii_fallback_when_stdout_cannot_encode(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="ascii", errors="replace", newline="\n")
        code, _ = self.run_doctor(stdout=stream)
        stream.flush()
        lines = raw.getvalue().decode("ascii").splitlines()
        self.assertEqual(code, 0)
        self.assertTrue(lines[1].startswith("[ok] atta est"), lines[1])
        self.assertEqual(lines[-1], "-- Atta")
        self.assertFalse(any(line.startswith("?") for line in lines), lines)

    def test_no_github_skips_gh_with_a_warning(self):
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertIn("⚠ GitHub (gh y labels): salteado (--no-github)", lines)
        for gone in ("✓ gh instalado", "✓ gh tiene", "✓ la cuenta", "✓ labels"):
            self.assertFalse(any(line.startswith(gone) for line in lines), gone)
        self.assertEqual(self.gh_calls(), [])
        self.assertEqual(lines[-3:], ["Resumen: 17 bien, 1 aviso, 0 fallas.",
                                      "Listo para correr /atta; revisa los avisos.", "— Atta"])


class OtherFactoryTest(DoctorBase):
    OTHER = "0123456789ab"

    def set_issues(self, issues):
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["issues"] = {str(i["number"]): i for i in issues}
        self.set_gh(state)

    def issue(self, number, *bodies, label="atta"):
        return {"number": number, "title": "t", "state": "OPEN", "labels": [{"name": label}],
                "comments": [{"author": {"login": "operador"}, "body": b} for b in bodies]}

    def foreign(self):
        return f"<!-- atta factory={self.OTHER} -->\nhola"

    def test_ok_line_when_no_other_factory_comments(self):
        self.set_issues([self.issue(3, "<!-- atta -->\nviejo", "hola")])
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertIn("✓ ninguna otra fábrica comenta en los issues de la cola", out.splitlines())
        self.assertIn(["issue", "list", "--label", "atta", "--state", "open", "--json",
                       "number,comments", "--limit", "100"], self.gh_calls())

    def test_warns_with_the_other_id_and_the_issues(self):
        self.set_issues([self.issue(3, self.foreign()), self.issue(5, "hola"),
                         self.issue(8, self.foreign())])
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        i = lines.index(f"⚠ otra fábrica ({self.OTHER}) comenta en #3, #8: en un repositorio "
                        "corre una sola fábrica.")
        self.assertTrue(lines[i + 1].lstrip().startswith("→"), lines[i + 1])

    def test_one_issue_list_call_and_no_factory_file_created(self):
        self.set_issues([self.issue(3, self.foreign())])
        code, out = self.run_doctor()
        lists = [c for c in self.gh_calls() if c[:2] == ["issue", "list"]]
        self.assertEqual(len(lists), 1, lists)
        self.assertFalse((project.jobs_dir(self.root) / ".factory").exists())

    def test_no_github_makes_no_call(self):
        self.set_issues([self.issue(3, self.foreign())])
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(self.gh_calls(), [])
        self.assertNotIn("otra fábrica", out)

    def test_gh_failure_on_the_list_is_a_warning_line(self):
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["fail"] = {"issue list": "HTTP 502"}
        self.set_gh(state)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertIn("⚠ no pude revisar si otra fábrica comenta en la cola: HTTP 502",
                      out.splitlines())

    def test_warning_carries_the_recovery_hint(self):
        from atta.spine import factory
        self.set_issues([self.issue(3, self.foreign())])
        code, out = self.run_doctor()
        self.assertIn(factory.recovery(project.jobs_dir(self.root), self.root), out)

    def test_marker_from_a_commenter_without_write_is_not_a_warning(self):
        issue = self.issue(3, self.foreign())
        issue["comments"][0]["author"]["login"] = "extrano"
        self.set_issues([issue])
        code, out = self.run_doctor()
        self.assertNotIn("otra fábrica (", out)

    def test_marker_not_at_the_signed_position_makes_no_permission_call(self):
        issue = self.issue(3, f"> {self.foreign()}", f"hola {self.foreign()}")
        issue["comments"][0]["author"]["login"] = "extrano"
        self.set_issues([issue])
        code, out = self.run_doctor()
        self.assertNotIn("otra fábrica (", out)
        self.assertEqual([c for c in self.gh_calls() if c[:1] == ["api"] and
                          any("collaborators" in a for a in c)], [])

    def test_collaborator_with_write_is_a_warning(self):
        issue = self.issue(3, self.foreign())
        issue["comments"][0]["author"]["login"] = "colaboradora"
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["permissions"] = {"colaboradora": "maintain"}
        self.set_gh(state)
        self.set_issues([issue])
        code, out = self.run_doctor()
        self.assertIn(f"otra fábrica ({self.OTHER}) comenta en #3", out)

    def test_reader_and_misplaced_markers_do_not_warn_and_one_list_call(self):
        a = self.issue(4); a["comments"] = [{"author": {"login": "lector"}, "body": self.foreign()}]
        b = self.issue(6, "x " + self.foreign())
        self.set_issues([a, b])
        code, out = self.run_doctor()
        self.assertIn("✓ ninguna otra fábrica comenta en los issues de la cola", out.splitlines())
        self.assertEqual(sum(c[:2] == ["issue", "list"] for c in self.gh_calls()), 1)
        self.assertFalse((project.jobs_dir(self.root) / ".factory").exists())

    def test_99_rows_have_no_limit_note(self):
        self.set_issues([self.issue(n, "hola") for n in range(1, 100)])
        code, out = self.run_doctor()
        self.assertNotIn("revisé los primeros", out)

    def test_the_unverified_note_only_goes_on_the_ids_that_came_from_an_unverified_comment(self):
        second = "e123456789ab"
        a = self.issue(3, self.foreign())
        a["comments"][0]["author"]["login"] = "colab"
        b = self.issue(5, f"<!-- atta factory={second} -->\nhola")  # the operator: no lookup
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["fail"] = {"api repos/{owner}/{repo}/collaborators/colab/permission": "HTTP 502"}
        self.set_gh(state)
        self.set_issues([a, b])
        code, out = self.run_doctor()
        lines = out.splitlines()
        first = next(l for l in lines if f"otra fábrica ({self.OTHER})" in l)
        other = next(l for l in lines if f"otra fábrica ({second})" in l)
        self.assertIn("No pude verificar los permisos", first)
        self.assertNotIn("No pude verificar", other)

    def test_a_full_page_says_only_the_first_100_were_checked(self):
        self.set_issues([self.issue(n, "hola") for n in range(1, 101)])
        code, out = self.run_doctor()
        self.assertIn("✓ ninguna otra fábrica comenta en los issues de la cola "
                      "(revisé los primeros 100 issues de la cola)", out.splitlines())

    def test_gh_missing_prints_a_skip_line_for_the_factory_check(self):
        code, out = self.run_doctor(env={"ATTA_GH": str(self.tmp / "no-existe")})
        self.assertIn("⚠ otras fábricas en la cola: salteado (gh no está listo)", out.splitlines())

    def test_own_factory_marker_is_not_a_warning(self):
        from atta.spine import factory
        own = factory.get_id(project.jobs_dir(self.root))
        self.set_issues([self.issue(3, f"<!-- atta factory={own} -->\nhola")])
        code, out = self.run_doctor()
        self.assertNotIn("otra fábrica (", out)


class FiltroConfigTest(DoctorBase):
    """S5: uncommitted checks.json / config.json, and a Filtro without lint or ast-grep rules."""

    CHECKS_WARNING = ("⚠ atta/checks.json tiene cambios sin commitear: los jobs corren los "
                      "checks de origin/develop, no los tuyos.")
    CONFIG_WARNING = ("⚠ atta/config.json tiene cambios sin commitear: los jobs corren la "
                      "configuración de origin/develop, no la tuya.")
    COMMIT_HINT = ("Commitéalo en develop (o descarta el cambio) para que todos los jobs usen "
                   "los mismos checks.")
    LINT_WARNING = "⚠ El Filtro solo corre tests: no hay lint ni reglas ast-grep."
    LINT_HINT = ("Agrega un check de lint en atta/checks.json (por ejemplo, ruff check .) o "
                 "reglas ast-grep en sgconfig.yml (ruleDirs).")

    def assert_line(self, out, line, hint=None):
        lines = out.splitlines()
        self.assertIn(line, lines, out)
        if hint is not None:
            self.assertEqual(lines[lines.index(line) + 1], f"    → {hint}", out)

    def edit_checks(self, extra=None):
        data = json.loads(json.dumps(CHECKS))
        data["timeout_s"] = 901
        if extra:
            data["checks"].append(extra)
        self.write_checks(data)

    def test_modified_checks_json_warns_and_exit_stays_0(self):
        self.edit_checks()
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, self.CHECKS_WARNING, self.COMMIT_HINT)
        self.assertNotIn("atta/config.json tiene cambios", out)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", out.splitlines())
        self.assertEqual(tree(self.root), before)

    def test_modified_config_json_warns_with_the_configured_branch(self):
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["integration_branch"] = "trunk"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        _, out = self.run_doctor()
        self.assert_line(out, "⚠ atta/config.json tiene cambios sin commitear: los jobs corren "
                              "la configuración de origin/trunk, no la tuya.",
                         "Commitéalo en trunk (o descarta el cambio) para que todos los jobs "
                         "usen los mismos checks.")

    def test_untracked_checks_json_warns(self):
        git("rm", "-q", "--cached", "atta/checks.json", cwd=self.root)
        git("commit", "-q", "-m", "untrack", cwd=self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, self.CHECKS_WARNING, self.COMMIT_HINT)

    def test_both_files_warn_checks_first(self):
        self.edit_checks()
        path = self.root / "atta" / "config.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        _, out = self.run_doctor()
        lines = out.splitlines()
        self.assertLess(lines.index(self.CHECKS_WARNING), lines.index(self.CONFIG_WARNING))

    def test_committed_files_and_other_dirty_files_are_silent(self):
        (self.root / "notas.txt").write_text("x\n", encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertNotIn("sin commitear", out)

    def test_no_lint_check_and_no_rules_warns(self):
        self.write_checks({"checks": [{"name": "tests", "run": "python -m unittest"}],
                           "timeout_s": 900})
        git("commit", "-q", "-am", "sin lint", cwd=self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, self.LINT_WARNING, self.LINT_HINT)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", out.splitlines())

    def test_lint_by_name_or_by_command_is_silent(self):
        for check in ({"name": "lint", "run": "python -m unittest"},
                      {"name": "style", "run": "python -m flake8 ."},
                      {"name": "tests", "run": "python -m pylint src"},
                      {"name": "Ruff", "run": "python x.py"}):
            with self.subTest(check=check):
                self.write_checks({"checks": [check], "timeout_s": 900})
                _, out = self.run_doctor()
                self.assertNotIn("El Filtro solo corre tests", out)

    def test_ast_grep_rules_are_silent(self):
        self.write_checks({"checks": [{"name": "tests", "run": "python -m unittest"}],
                           "timeout_s": 900})
        (self.root / "sgconfig.yml").write_text("ruleDirs:\n  - rules\n", encoding="utf-8")
        (self.root / "rules").mkdir()
        (self.root / "rules" / "no-print.yml").write_text("id: no-print\n", encoding="utf-8")
        self.which["ast-grep"] = str(self.bin / "ast-grep")
        _, out = self.run_doctor()
        self.assertNotIn("El Filtro solo corre tests", out)

    def test_sgconfig_without_rule_files_still_warns(self):
        self.write_checks({"checks": [{"name": "tests", "run": "python -m unittest"}],
                           "timeout_s": 900})
        (self.root / "sgconfig.yml").write_text("ruleDirs:\n  - rules\n", encoding="utf-8")
        self.which["ast-grep"] = str(self.bin / "ast-grep")
        _, out = self.run_doctor()
        self.assertIn(self.LINT_WARNING, out.splitlines())

    def test_no_checks_adds_only_the_existing_failure(self):
        self.write_checks({"checks": [], "timeout_s": 900})
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assertIn("✗ atta/checks.json no tiene checks: el Filtro siempre falla", out)
        self.assertNotIn("El Filtro solo corre tests", out)

    def test_missing_command_check_still_behaves_the_same(self):
        self.commands.pop("ruff")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertIn("⚠ No se encontró el comando «ruff» en el PATH de este equipo "
                      "(check «lint»): el Filtro no va a correr (needs-human)", out)

    def test_missing_red_command_is_reported_like_a_check(self):
        data = json.loads((self.root / "atta" / "checks.json").read_text(encoding="utf-8"))
        data["checks"][0]["red"] = {"run": "atta-no-such-red tests", "shell": data["checks"][0]
                                    .get("shell", "bash")}
        self.write_checks(data)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertIn("⚠ No se encontró el comando «atta-no-such-red» en el PATH de este equipo "
                      f"(check «{data['checks'][0]['name']} (red)»): el Filtro no va a correr "
                      "(needs-human)", out)

    def test_not_a_git_repo_skips_the_uncommitted_check(self):
        def writable(func, path, _exc):  # git objects are read-only: Windows refuses to unlink
            os.chmod(path, stat.S_IWRITE)
            func(path)
        shutil.rmtree(self.root / ".git", onerror=writable)
        self.edit_checks()
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assertIn(f"✗ {self.root} no es un repo git", out)
        self.assertNotIn("sin commitear", out)


class CIAuditTest(DoctorBase):
    """S8 / D4: ⚠ when there is no CI workflow; ⚠ for commits on origin/<integration> that no Atta
    job made. Neither changes the exit code."""

    NO_CI = "⚠ No hay CI: la calidad depende solo del Filtro local."
    NO_CI_HINT = "    → Genera uno con atta init --ci."
    AUDIT_HINT = ("    → Pasa los cambios por un issue con la etiqueta atta para que la colonia "
                  "los revise.")

    def remove_workflow(self):
        os.remove(self.root / ".github" / "workflows" / "ci.yml")

    def commit_on_develop(self, subject, *, merge_branch=None):
        """A first-parent commit on develop (a merge of `merge_branch` when given), then push."""
        if merge_branch:
            git("checkout", "-q", "-b", merge_branch, cwd=self.root)
            (self.root / f"{merge_branch.replace('/', '_')}.txt").write_text("x", encoding="utf-8")
            git("add", "-A", cwd=self.root)
            git("commit", "-q", "-m", "trabajo del job", cwd=self.root)
            git("checkout", "-q", "develop", cwd=self.root)
            git("merge", "-q", "--no-ff", merge_branch, "-m", subject, cwd=self.root)
        else:
            git("commit", "-q", "--allow-empty", "-m", subject, cwd=self.root)
        git("push", "-q", "origin", "HEAD:develop", cwd=self.root)

    def sha7(self):
        return self.base_sha()[:7]

    def test_missing_workflow_is_a_warning_with_the_init_hint_and_exit_0(self):
        self.remove_workflow()
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        at = lines.index(self.NO_CI)
        self.assertEqual(lines[at + 1], self.NO_CI_HINT)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", lines)

    def test_yaml_extension_counts_and_a_workflow_silences_the_warning(self):
        os.rename(self.root / ".github" / "workflows" / "ci.yml",
                  self.root / ".github" / "workflows" / "build.yaml")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertNotIn(self.NO_CI, out.splitlines())

    def test_a_workflows_folder_without_yaml_still_warns(self):
        self.remove_workflow()
        (self.root / ".github" / "workflows" / "README.md").write_text("x", encoding="utf-8")
        _, out = self.run_doctor()
        self.assertIn(self.NO_CI, out.splitlines())

    def test_manual_commit_on_develop_is_audited(self):
        self.commit_on_develop("Merge pull request #1 from dueno/atta/1", merge_branch="atta/1")
        self.commit_on_develop("arreglo a mano")
        self.commit_on_develop("otro arreglo")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        want = (f"⚠ 2 commits en develop no vienen de un job de Atta (el último: "
                f"{self.sha7()} otro arreglo).")
        self.assertIn(want, lines)
        self.assertEqual(lines[lines.index(want) + 1], self.AUDIT_HINT)

    def test_a_single_manual_commit_uses_the_singular(self):
        self.commit_on_develop("arreglo a mano")
        _, out = self.run_doctor()
        self.assertIn(f"⚠ 1 commit en develop no viene de un job de Atta (el último: "
                      f"{self.sha7()} arreglo a mano).", out.splitlines())

    def test_only_atta_merges_and_the_root_commit_are_silent(self):
        self.commit_on_develop("Merge pull request #1 from dueno/atta/1", merge_branch="atta/1")
        self.commit_on_develop("Merge pull request #2 from dueno/atta/2", merge_branch="atta/2")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[:len(self.healthy_lines())][1:3],
                         self.healthy_lines()[1:3])
        self.assertNotIn("no vienen de un job de Atta", out)
        self.assertNotIn("no viene de un job de Atta", out)
        self.assertIn("Resumen: 22 bien, 0 avisos, 0 fallas.", out.splitlines())

    def test_lookalike_branches_are_not_atta_jobs(self):
        self.commit_on_develop("Merge pull request #9 from me/not-atta/x",
                               merge_branch="not-atta/x")
        self.commit_on_develop("Merge pull request #10 from me/regatta/x",
                               merge_branch="regatta/x")
        self.commit_on_develop("Merge pull request #54 from esneyder/atta/54-x",
                               merge_branch="atta/54-x")
        _, out = self.run_doctor()
        self.assertIn("⚠ 2 commits en develop no vienen de un job de Atta", out)

    def test_local_merge_form_is_anchored_too(self):
        self.commit_on_develop("Merge branch 'not-atta/x'", merge_branch="not-atta/x")
        self.commit_on_develop("Merge branch 'atta/5-x'", merge_branch="atta/5-x")
        _, out = self.run_doctor()
        self.assertIn("⚠ 1 commit en develop no viene de un job de Atta", out)

    def test_uses_the_configured_branch_prefix(self):
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["branch_prefix"] = "fabrica/"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        git("commit", "-q", "-am", "prefijo", cwd=self.root)
        git("push", "-q", "origin", "HEAD:develop", cwd=self.root)
        self.commit_on_develop("Merge pull request #1 from dueno/fabrica/1",
                               merge_branch="fabrica/1")
        _, out = self.run_doctor()
        self.assertIn(f"⚠ 1 commit en develop no viene de un job de Atta (el último: "
                      f"{git('rev-parse', '--short', 'origin/develop~1', cwd=self.root).stdout.strip()} "
                      "prefijo).", out.splitlines())

    def test_only_the_last_50_first_parent_commits_are_audited(self):
        self.commit_on_develop("viejo a mano")
        for i in range(50):
            self.commit_on_develop(f"Merge pull request #{i} from dueno/atta/{i}")
        _, out = self.run_doctor()
        self.assertNotIn("no viene de un job de Atta", out)

    def test_silent_without_origin_branch(self):
        git("update-ref", "-d", "refs/remotes/origin/develop", cwd=self.root)
        _, out = self.run_doctor(no_github=True)
        self.assertNotIn("de un job de Atta", out)


class StalledJobsTest(DoctorBase):
    """A1 (S7): one ⚠ per job whose stage outlived its limit; never an error, never a write."""

    def setUp(self):
        super().setUp()
        self.store = JobStore(project.jobs_dir(self.root))
        self.cfg = config.with_defaults({})
        self.job = self.store.create(12, "Agregar CSV", None, self.cfg)
        self.start = from_iso(self.job["stage_since"])

    def set_job(self, jid=None, **fields):
        jid = jid or self.job["id"]
        job = self.store.load(jid)
        job.update(fields)
        self.store.save(job)

    def doctor_at(self, seconds):
        with mock.patch.object(doctor, "utcnow",
                               return_value=self.start + timedelta(seconds=seconds)):
            return self.run_doctor()

    def test_stalled_job_is_one_warning_with_the_message_and_exit_0(self):
        self.set_job(stage="build")
        before = tree(self.root)
        code, out = self.doctor_at(3601)
        self.assertEqual(code, 0, out)
        self.assertIn(f"⚠ {self.job['id']}: sin avance hace 1 h 0 min (límite 1 h 0 min): "
                      "retómalo con /atta run o atta work", out.splitlines())
        self.assertEqual(sum("sin avance" in line for line in out.splitlines()), 1)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", out)
        self.assertEqual(tree(self.root), before)

    def test_one_warning_per_stalled_job(self):
        other = self.store.create(13, "Otra", None, self.cfg)
        self.set_job(other["id"], stage_since=to_iso(self.start))
        code, out = self.doctor_at(601)
        self.assertEqual(code, 0)
        self.assertEqual(sum("sin avance" in line for line in out.splitlines()), 2)
        self.assertIn(f"⚠ {other['id']}: sin avance hace 10 min 1 s (límite 10 min 0 s)", out)

    def test_exactly_at_the_limit_is_healthy_and_unchanged(self):
        code, out = self.doctor_at(600)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[:len(self.healthy_lines())], self.healthy_lines())
        self.assertIn("Resumen: 22 bien, 0 avisos, 0 fallas.", out)

    def test_pending_agent_and_custom_limit(self):
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["stage_timeouts_s"] = {"intake": 30}
        path.write_text(json.dumps(data), encoding="utf-8")
        self.set_job(pending_agent={"stage": "intake", "agent": "atta-exploradora",
                                    "model": "haiku",
                                    "at": to_iso(self.start + timedelta(seconds=100))})
        self.assertNotIn("sin avance", self.doctor_at(130)[1])
        self.assertIn("sin avance hace 31 s (límite 30 s)", self.doctor_at(131)[1])

    def test_human_and_terminal_stages_are_not_flagged(self):
        for stage in ("needs-human", "merged"):
            self.set_job(stage=stage)
            self.assertNotIn("sin avance", self.doctor_at(10 ** 7)[1], stage)

    def test_jobs_dir_option_is_honoured(self):
        other = JobStore(self.tmp / "otros")
        made = other.create(14, "En otro lado", None, self.cfg)
        made["stage_since"] = to_iso(self.start)
        other.save(made)
        with mock.patch.object(doctor, "utcnow",
                               return_value=self.start + timedelta(seconds=601)):
            code, out = self.run_doctor(via_cli=True, jobs_dir=self.tmp / "otros")
        self.assertEqual(code, 0)
        self.assertEqual(sum("sin avance" in line for line in out.splitlines()), 1)
        self.assertIn("14-en-otro-lado", out)
        self.assertNotIn("12-agregar-csv", out)


class LessonsHealthTest(DoctorBase):
    """S4: doctor warns about near-duplicate lessons and lessons that should become checks."""

    def put(self, lessons):
        from atta.spine import memory
        d = self.root / "atta" / "memory" / "lessons"
        d.mkdir(parents=True, exist_ok=True)
        for l in lessons:
            (d / f"{l.slug}.md").write_text(memory.serialize_one(l), encoding="utf-8")

    def lesson(self, slug, rule, times=1):
        from atta.spine import memory
        return memory.Lesson(slug, rule, [("1-a", [])], times, "2025-03-04")

    def warnings(self, out):
        return [l for l in out.splitlines() if l.startswith("⚠")]

    def test_silent_without_lessons_or_with_distinct_ones(self):
        code, out = self.run_doctor()
        self.assertEqual(self.warnings(out), [])
        self.put([self.lesson("a", "alpha beta gamma delta"),
                  self.lesson("b", "otra regla bien distinta de la anterior", 2)])
        code, out = self.run_doctor()
        self.assertEqual((code, self.warnings(out)), (0, []))
        self.assertIn("Resumen: 22 bien, 0 avisos, 0 fallas.", out)

    def test_near_duplicates_are_counted_and_exit_stays_0(self):
        self.put([self.lesson("a", "alpha beta gamma delta"),
                  self.lesson("b", "alpha beta gamma epsilon"),
                  self.lesson("c", "uno dos tres cuatro cinco seis siete"),
                  self.lesson("c-2", "uno dos tres cuatro cinco seis ocho"),
                  self.lesson("c-3", "uno dos tres cuatro cinco seis nueve"),
                  self.lesson("z", "otra regla bien distinta de la anterior")])
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.warnings(out), [
            "⚠ Hay 3 lecciones casi repetidas en atta/memory/lessons/: la cosecha ya las "
            "agrupa; revisa y une las viejas."])
        self.assertEqual(tree(self.root), before)

    def test_one_near_duplicate_uses_the_singular(self):
        self.put([self.lesson("a", "alpha beta gamma delta"),
                  self.lesson("b", "alpha beta gamma epsilon")])
        code, out = self.run_doctor()
        self.assertEqual(self.warnings(out), [
            "⚠ Hay 1 lección casi repetida en atta/memory/lessons/: la cosecha ya la "
            "agrupa; revísala y únela con la vieja."])

    def test_lessons_seen_three_times_are_candidates_to_become_a_check(self):
        self.put([self.lesson("a", "alpha beta gamma delta", 3),
                  self.lesson("b", "uno dos tres cuatro cinco seis", 5),
                  self.lesson("c", "otra regla bien distinta de la anterior", 2)])
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.warnings(out), [
            "⚠ 2 lecciones se repitieron 3 veces o más: conviértelas en un check o una regla "
            "ast-grep (atta/checks.json)."])

    def test_a_single_repeated_lesson_uses_the_singular(self):
        self.put([self.lesson("a", "alpha beta gamma delta", 3)])
        code, out = self.run_doctor()
        self.assertEqual(self.warnings(out), [
            "⚠ 1 lección se repitió 3 veces o más: conviértela en un check o una regla "
            "ast-grep (atta/checks.json)."])

    def test_damaged_lessons_md_is_a_warning_not_a_crash(self):
        d = self.root / "atta" / "memory" / "lessons"
        d.mkdir(parents=True)
        (d / "x.md").write_text("## x\nbasura\n", encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        [w] = self.warnings(out)
        self.assertIn("x.md está dañado", w)


class FailureTest(DoctorBase):
    def test_doctor_reads_the_baseline_cache_from_the_given_jobs_dir(self):
        sha = self.base_sha()
        jobs = self.tmp / "otros-jobs"
        cache = jobs / ".baseline" / f"{sha}.json"
        cache.parent.mkdir(parents=True)
        cache.write_text(json.dumps({"sha": sha, "result": "fail", "failed_check": "tests",
                                     "exit_code": 3, "timed_out": False, "attempts": 2,
                                     "duration_s": 1, "tail": "", "ts": "x"}), encoding="utf-8")
        code, out = self.run_doctor(via_cli=True, jobs_dir=jobs)
        self.assertEqual(code, 0, out)
        self.assertIn(f"⚠ gate.baseline: warn (origin/develop {sha[:7]} en rojo: falla `tests` "
                      "(exit 3))", out.splitlines())

    def test_red_base_in_the_cache_is_a_warning_and_nothing_runs(self):
        sha = self.base_sha()
        cache = self.root / "atta" / "jobs" / ".baseline" / f"{sha}.json"
        cache.parent.mkdir(parents=True)
        cache.write_text(json.dumps({"sha": sha, "result": "fail", "failed_check": "tests",
                                     "exit_code": 3, "timed_out": False, "attempts": 2,
                                     "duration_s": 1, "tail": "", "ts": "x"}), encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, f"⚠ gate.baseline: warn (origin/develop {sha[:7]} en rojo: falla "
                              "`tests` (exit 3))",
                         "Pon develop en verde y corre atta baseline --refresh (con enforce, "
                         "Atta no empieza jobs nuevos sobre una base en rojo).")
        self.assertEqual(sorted(p.name for p in cache.parent.iterdir()), [cache.name])

    def assert_line(self, out, line, hint=None):
        lines = out.splitlines()
        self.assertIn(line, lines, out)
        if hint is not None:
            self.assertEqual(lines[lines.index(line) + 1], f"    → {hint}", out)

    # T9: on another branch the Filtro reads another checks.json (L7: `main` of a fresh clone).
    def test_main_checkout_on_another_branch_fails_with_the_filtro_hint(self):
        git("checkout", "-q", "-b", "main", cwd=self.root)
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ el checkout principal está en «main», no en develop",
                         "Atta lee checks.json y las reglas desde develop. Corre: git switch "
                         "develop")
        self.assertFalse(any("está al día con origin/develop" in line
                             for line in out.splitlines()), out)
        self.assertIn("Resumen: 21 bien, 0 avisos, 1 falla.", out.splitlines())
        self.assertEqual(tree(self.root), before)

    def test_detached_main_checkout_fails(self):
        git("checkout", "-q", "--detach", cwd=self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ el checkout principal está en «HEAD suelto», no en develop",
                         "Atta lee checks.json y las reglas desde develop. Corre: git switch "
                         "develop")

    def test_missing_label(self):
        self.set_gh({"user": "operador", "repo": {"name": "proj"}, "repo_labels": LABELS[:3]})
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ faltan labels de Atta en el repo: atta:needs-review, atta:ratchet",
                         "Corre atta init en tu terminal: crea las labels que faltan.")
        self.assertIn("Corrige lo marcado con ✗ antes de correr /atta.", out.splitlines())

    def test_repo_not_visible_for_the_active_account(self):
        self.set_gh({"user": "otra", "repo_labels": LABELS, "fail": {
            "repo view": "GraphQL: Could not resolve to a Repository with the name 'o/proj'."}})
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ la cuenta activa de gh (otra) no ve el repo",
                         "Cambia a una cuenta con acceso: gh auth switch -u <usuario> "
                         "(gh auth status lista tus cuentas), o fija la cuenta de este proyecto: "
                         "atta account link github <usuario>.")
        self.assert_line(out, "⚠ labels de Atta: salteado (gh no ve el repo)")

    def test_gh_not_logged_in(self):
        self.set_gh({"fail": {"auth status": "You are not logged into any GitHub hosts."}})
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ gh no tiene una sesión iniciada", "Corre gh auth login.")
        self.assert_line(out, "⚠ repo en gh: salteado (gh no está listo)")
        self.assert_line(out, "⚠ labels de Atta: salteado (gh no está listo)")

    def test_gh_missing(self):
        missing = self.tmp / "no-existe-gh"
        code, out = self.run_doctor(env={"ATTA_GH": str(missing)})
        self.assertEqual(code, 1, out)
        self.assert_line(out, f"✗ no encontré gh ({missing})",
                         "Instala GitHub CLI (https://cli.github.com) o define ATTA_GH.")

    def test_empty_checks_json(self):
        self.write_checks({"checks": [], "timeout_s": 900})
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ atta/checks.json no tiene checks: el Filtro siempre falla",
                         "Agrega los checks reales del proyecto (docs/GUIA.md, sección 4.2).")

    # F3 upgrade: a routing copied before the Rastreador existed never gets it.
    def test_own_routing_without_rastreador_is_a_warning(self):
        import copy, json
        from atta.spine import config
        routing = copy.deepcopy(config.DEFAULT_ROUTING)
        routing["risk"]["high"]["reviewers"] = [
            r for r in routing["risk"]["high"]["reviewers"] if r["reviewer"] != "rastreador"]
        (self.root / "atta" / "config.json").write_text(
            json.dumps({"routing": routing}), encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ tu routing propio no incluye al Rastreador en riesgo alto",
                         "Si nunca editaste «routing», bórralo de atta/config.json para usar "
                         "el de fábrica; si es tuyo, agrega el reviewer rastreador (T3) a «high».")

    # F4 T3 (S9, F3 L18): the default routing changed; existing projects are told.
    MATRIX_WARNING = (
        "⚠ el routing por defecto cambió: los modelos ahora dependen del riesgo del job (bajo: "
        "la Guía y la Jardinera UX bajan un tier; alto: la Cortadora, la Reina y el revisor de "
        "seguridad suben a T3; la Cortadora sube a T3 desde la ronda 2)")
    MATRIX_HINT = ("Mira el efecto con `atta models`. Para aceptarlo, agrega "
                   "\"routing_matrix\": true a atta/config.json; para volver al routing de "
                   "antes, agrega \"routing_matrix\": false (solo una persona edita ese "
                   "archivo).")

    def test_config_without_routing_matrix_warns_and_writes_nothing(self):
        self.set_matrix(None)
        git("commit", "-q", "-am", "matrix", cwd=self.root)
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, self.MATRIX_WARNING, self.MATRIX_HINT)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", out)
        self.assertEqual(tree(self.root), before)

    def set_red_base(self, value):
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["gate"] = {"red_base": value}
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_red_base_set_is_announced_without_the_new_default_note(self):
        for mode, text in (("enforce", "devuelve una ronda a la Cortadora si los tests nuevos "
                                       "del job pasan también en la base"),
                           ("off", "no comprueba que los tests nuevos del job fallen en la base")):
            with self.subTest(mode=mode):
                self.set_red_base(mode)
                code, out = self.run_doctor()
                self.assertEqual(code, 0, out)
                self.assertIn(f"✓ gate.red_base: {mode} ({text})\n", out)

    SCOPE_WARNING = ("⚠ El alcance FILES: solo avisa: los cambios fuera del spec llegan al "
                     "merge.")
    SCOPE_HINT = "Actívalo con atta settings set scope.enforce true."

    def set_scope_enforce(self, value):
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["scope"] = {"enforce": value}
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_scope_enforce_false_is_a_warning_with_the_settings_command(self):
        self.set_scope_enforce(False)
        git("commit", "-q", "-am", "scope", cwd=self.root)
        before = tree(self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, self.SCOPE_WARNING, self.SCOPE_HINT)
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", out)
        self.assertEqual(tree(self.root), before)

    def test_scope_enforce_true_adds_no_line(self):
        self.set_scope_enforce(True)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assertNotIn("El alcance FILES:", out)

    def test_invalid_config_emits_no_scope_warning(self):
        (self.root / "atta" / "config.json").write_text(
            json.dumps({"scope": {"enforce": "no"}}), encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assertIn("scope.enforce debe ser true o false.", out)
        self.assertNotIn("El alcance FILES:", out)

    def test_routing_matrix_true_or_false_is_silent(self):
        for value in (True, False):
            with self.subTest(value=value):
                self.set_matrix(value)
                code, out = self.run_doctor()
                self.assertEqual(code, 0, out)
                self.assertNotIn("el routing por defecto cambió", out)

    def test_invalid_routing_matrix_is_a_config_failure(self):
        self.set_matrix("si")
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assertIn("✗ atta/config.json no es válido: config.json: routing_matrix debe ser "
                      "true o false.", out)

    def test_missing_command_file(self):
        (self.root / ".claude" / "commands" / "atta.md").unlink()
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ falta .claude/commands/atta.md: /atta no aparece en Claude Code",
                         "Corre atta init en tu terminal.")
        self.assert_line(out, "⚠ archivos de Atta desactualizados: .claude/commands/atta.md",
                         "Corre atta init --force en tu terminal "
                         "(atta init --check muestra la lista).")

    def test_missing_hook(self):
        (self.root / ".claude" / "settings.json").write_text('{"hooks": {}}\n', encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ .claude/settings.json no tiene el hook «atta guard»: el guard "
                              "no bloquea nada",
                         "Corre atta init en tu terminal (agrega el hook sin tocar lo tuyo).")
        self.assert_line(out, "⚠ archivos de Atta desactualizados: .claude/settings.json")

    def test_missing_agent(self):
        (self.root / ".claude" / "agents" / "atta-reina.md").unlink()
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ faltan agentes en .claude/agents: atta-reina.md",
                         "Corre atta init en tu terminal.")

    def test_origin_develop_missing(self):
        git("push", "-q", "origin", "HEAD:main", cwd=self.root)
        git("push", "-q", "origin", "--delete", "develop", cwd=self.root)
        code, out = self.run_doctor()
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ no encontré la rama develop en origin",
                         "Atta integra solo en develop (nunca en main): créala en origin, "
                         "p. ej. git push origin HEAD:develop.")
        self.assert_line(out, "⚠ checkout principal: salteado (falta origin/develop)")

    def test_no_origin_remote(self):
        git("remote", "remove", "origin", cwd=self.root)
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ no hay remoto origin",
                         "Agrega el remoto de GitHub: git remote add origin <url>.")
        self.assert_line(out, "⚠ origin/develop: salteado (no hay remoto origin)")

    def test_behind_origin_is_a_warning(self):
        other = self.tmp / "other"
        git("clone", "-q", "-b", "develop", str(self.origin), str(other), cwd=self.tmp)
        (other / "nuevo.txt").write_text("x\n", encoding="utf-8")
        git("add", "-A", cwd=other)
        git("commit", "-q", "-m", "otro", cwd=other)
        git("push", "-q", "origin", "HEAD:develop", cwd=other)
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ el checkout principal (develop) está atrás de origin/develop",
                         "Ponlo al día: git pull --ff-only origin develop (el Filtro lee "
                         "atta/checks.json de este checkout).")

    def test_atta_not_on_path(self):
        self.which.pop("atta")
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ atta no está en el PATH",
                         "Agrega al PATH la carpeta Scripts del Python donde instalaste Atta "
                         "(p. ej. …\\Python311\\Scripts) o corre pipx ensurepath, y abre una "
                         "terminal nueva. Sin atta en el PATH el hook del guard no bloquea nada.")

    def test_claude_missing_is_a_warning(self):
        self.claude = None
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ no encontré claude en el PATH",
                         "Instala Claude Code para correr /atta.")

    def test_invalid_config_is_reported_by_the_cli(self):
        (self.root / "atta" / "config.json").write_text('{"concurrency": 0}', encoding="utf-8")
        code, out = self.run_doctor(no_github=True, via_cli=True)
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ atta/config.json no es válido: config.json: concurrency debe "
                              "ser un entero mayor que 0.",
                         "Corrígelo a mano en tu terminal (atta settings muestra cada clave).")

    def test_unknown_profile_says_how_to_get_out(self):  # S1 (F2.y A1)
        path = self.root / "atta" / "config.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "profile": "barato"}), encoding="utf-8")
        before = tree(self.root)
        code, out = self.run_doctor(no_github=True, via_cli=True)
        self.assertEqual(code, 1, out)
        self.assert_line(out, "✗ atta/config.json no es válido: config.json: profile «barato» "
                              "no existe: usa economico, equilibrado o calidad.",
                         "Quítalo con atta profiles clear en tu terminal o borra «profile» de "
                         "atta/config.json.")
        self.assertEqual(tree(self.root), before)

    def test_sgconfig_without_ast_grep_is_a_warning(self):
        (self.root / "sgconfig.yml").write_text("ruleDirs:\n  - rules\n", encoding="utf-8")
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ hay sgconfig.yml y no encontré ast-grep (ni sg) en el PATH: el "
                              "Filtro va a fallar",
                         "Instala ast-grep (npm i -g @ast-grep/cli, pip install ast-grep-cli o "
                         "cargo install ast-grep) o quita sgconfig.yml del checkout principal.")

    def test_sgconfig_with_ast_grep_is_ok(self):
        (self.root / "sgconfig.yml").write_text("ruleDirs:\n  - rules\n", encoding="utf-8")
        self.which["ast-grep"] = str(self.bin / "ast-grep")
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        exe = self.bin / "ast-grep"
        self.assert_line(out, f"✓ ast-grep para las reglas de sgconfig.yml ({exe})")

    # F4.x T6 (S8): the Filtro now stops as a config failure when a check's command is missing.
    def test_check_command_missing_from_path_is_a_warning(self):
        self.write_checks({"checks": [{"name": "lint", "run": "ruff check ."},
                                      {"name": "tests", "run": "pytest -q"}],
                           "timeout_s": 900})
        git("commit", "-q", "-am", "checks", cwd=self.root)
        before = tree(self.root)
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ No se encontró el comando «pytest» en el PATH de este equipo "
                              "(check «tests»): el Filtro no va a correr (needs-human)",
                         "Instálalo o corrige atta/checks.json en el checkout principal.")
        self.assertIn("Resumen: 17 bien, 2 avisos, 0 fallas.", out.splitlines())
        self.assertEqual(tree(self.root), before)

    def test_check_command_on_path_adds_no_line(self):
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        self.assertFalse(any("No se encontró" in line for line in out.splitlines()), out)
        self.assertIn("Resumen: 17 bien, 1 aviso, 0 fallas.", out.splitlines())

    def test_outdated_agent_is_a_warning(self):
        agent = self.root / ".claude" / "agents" / "atta-guia.md"
        agent.write_text(agent.read_text(encoding="utf-8") + "\nmío\n", encoding="utf-8")
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        self.assert_line(out, "⚠ archivos de Atta desactualizados: .claude/agents/atta-guia.md")


class AgentsMdTest(DoctorBase):
    def test_missing_agents_md_is_a_warning_with_the_fix(self):
        (self.root / "AGENTS.md").unlink()
        code, out = self.run_doctor()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        line = ("⚠ falta AGENTS.md en la raíz del proyecto: los agentes no saben consultar la "
                "bitácora")
        self.assertIn(line, lines, out)
        self.assertEqual(lines[lines.index(line) + 1],
                         "    → Corre atta init en tu terminal (lo crea sin tocar lo tuyo).")
        self.assertIn("Resumen: 22 bien, 1 aviso, 0 fallas.", lines)

    def test_present_agents_md_has_no_warning(self):
        code, out = self.run_doctor(no_github=True)
        self.assertEqual(code, 0, out)
        self.assertNotIn("falta AGENTS.md", out)
        self.assertNotIn("AGENTS.md", out)


class NotARepoTest(TempDirMixin, unittest.TestCase):
    def test_folder_without_git_fails(self):
        root = (self.tmp / "suelto").resolve()
        root.mkdir()
        out = io.StringIO()
        with mock.patch.object(doctor, "_which", return_value="/bin/x"), \
                mock.patch.object(doctor, "_pip_version", return_value=PIP), \
                mock.patch.object(doctor, "_claude_version", return_value=CLAUDE), \
                contextlib.redirect_stdout(out):
            code = doctor.run(root, no_github=True)
        self.assertEqual(code, 1)
        lines = out.getvalue().splitlines()
        self.assertIn(f"✗ {root} no es un repo git", lines)
        self.assertIn("    → Corre atta doctor dentro del proyecto o pásale --project <carpeta>.",
                      lines)


if __name__ == "__main__":
    unittest.main()
