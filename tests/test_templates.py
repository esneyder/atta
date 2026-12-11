"""The colony subagent templates pass the structural checker."""

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import support  # noqa: F401
from support import TempDirMixin

REPO = Path(__file__).resolve().parents[1]
CHECKER = REPO / "atta" / "templates" / "claude" / "check_templates.py"
TEMPLATES = CHECKER.parent


def run_checker(*args):
    return subprocess.run([sys.executable, str(CHECKER), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


class TemplateTests(unittest.TestCase):
    def test_templates_pass_checker(self):
        done = run_checker()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("OK: 12 plantillas válidas.", done.stdout)


class RastreadorRuleTests(TempDirMixin, unittest.TestCase):
    """The checker enforces the Rastreador's tools, T3 tier and adversarial contract (G6)."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "claude"
        (self.root / "agents").mkdir(parents=True)
        shutil.copy(TEMPLATES / "models.json", self.root / "models.json")
        for path in (TEMPLATES / "agents").glob("atta-*.md"):
            shutil.copy(path, self.root / "agents" / path.name)
        self.path = self.root / "agents" / "atta-rastreador.md"
        self.text = self.path.read_text(encoding="utf-8")

    def check(self, old, new):
        self.assertIn(old, self.text)
        self.path.write_text(self.text.replace(old, new), encoding="utf-8")
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        return done.stdout

    def test_rastreador_cannot_edit(self):
        out = self.check("tools: Read, Grep, Glob, Bash, Write",
                         "tools: Read, Grep, Glob, Bash, Write, Edit")
        self.assertIn("agents/atta-rastreador.md: este rol no puede tener la herramienta Edit.",
                      out)

    def test_rastreador_needs_bash_to_grep(self):
        out = self.check("tools: Read, Grep, Glob, Bash, Write", "tools: Read, Grep, Glob, Write")
        self.assertIn("agents/atta-rastreador.md: tools debe ser Bash, Glob, Grep, Read, Write; "
                      "es Read, Grep, Glob, Write.", out)

    def test_rastreador_runs_only_on_t3(self):
        for tier in ("T0", "T1", "T2"):
            with self.subTest(tier=tier):
                out = self.check("{{model:T3}}", "{{model:%s}}" % tier)
                self.assertIn(f"agents/atta-rastreador.md: model usa {tier}; para este rol "
                              "usa T3.", out)

    def test_rastreador_keeps_its_contract_tokens(self):
        for token in ("VERDICT: PASS|CHANGES", "review-rastreador.md", "PREVENTION:",
                      "[blocker|major|minor] path:line", "try to break the change",
                      "grep the call, not the loop you touched",
                      "every caller, writer and reader", "bypass", "partial failure",
                      "data loss", "concurrency", "Never edit code"):
            with self.subTest(token=token):
                out = self.check(token, "xyz")
                self.assertIn(f"agents/atta-rastreador.md: el prompt no contiene «{token}».",
                              out)

    def test_rastreador_scope_and_context_budget(self):
        for token in ("correctness and the stated requirements only; do not invent work",
                      "## Context budget", "do not read the whole repo", "## Summary"):
            with self.subTest(token=token):
                out = self.check(token, "xyz")
                self.assertIn(f"agents/atta-rastreador.md: el prompt no contiene «{token}».",
                              out)

    def test_rastreador_checklist_has_at_most_twelve_items(self):
        out = self.check("\n\n## Verdict rules", "\n12. One more item.\n13. And another.\n\n## Verdict rules")
        self.assertIn("agents/atta-rastreador.md: «## Core checklist» debe tener entre 1 y "
                      "12 puntos; tiene 13.", out)

    def test_missing_rastreador_template_is_reported(self):
        self.path.unlink()
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("agents/atta-rastreador.md: falta la plantilla.", done.stdout)


class RefutadorRuleTests(TempDirMixin, unittest.TestCase):
    """The checker enforces the Refutador's tools, tier and contract tokens (G4)."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "claude"
        (self.root / "agents").mkdir(parents=True)
        shutil.copy(TEMPLATES / "models.json", self.root / "models.json")
        for path in (TEMPLATES / "agents").glob("atta-*.md"):
            shutil.copy(path, self.root / "agents" / path.name)
        self.path = self.root / "agents" / "atta-refutador.md"
        self.text = self.path.read_text(encoding="utf-8")

    def check(self, text):
        self.path.write_text(text, encoding="utf-8")
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        return done.stdout

    def test_refutador_cannot_edit(self):
        out = self.check(self.text.replace("tools: Read, Grep, Glob, Bash, Write",
                                           "tools: Read, Grep, Glob, Bash, Write, Edit"))
        self.assertIn("agents/atta-refutador.md: este rol no puede tener la herramienta Edit.",
                      out)

    def test_refutador_runs_on_a_cheap_tier(self):
        out = self.check(self.text.replace("{{model:T1}}", "{{model:T3}}"))
        self.assertIn("agents/atta-refutador.md: model usa T3; para este rol usa T0 o T1.", out)

    def test_refutador_keeps_its_contract(self):
        out = self.check(self.text.replace("REFUTE: UPHELD|REFUTED|PARTIAL", "REFUTE:"))
        self.assertIn("agents/atta-refutador.md: el prompt no contiene "
                      "«REFUTE: UPHELD|REFUTED|PARTIAL».", out)

    def test_missing_refutador_template_is_reported(self):
        self.path.unlink()
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("agents/atta-refutador.md: falta la plantilla.", done.stdout)


class StructuredContractTests(TempDirMixin, unittest.TestCase):
    """The checker enforces the structured contracts of F3 (G10, G11, G12, K2, Vigía cap)."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "claude"
        (self.root / "agents").mkdir(parents=True)
        shutil.copy(TEMPLATES / "models.json", self.root / "models.json")
        for path in (TEMPLATES / "agents").glob("atta-*.md"):
            shutil.copy(path, self.root / "agents" / path.name)

    def check(self, name, old, new):
        path = self.root / "agents" / f"{name}.md"
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        return done.stdout

    def test_cortadora_build_md_needs_every_section(self):
        out = self.check("atta-cortadora", "## Risks\n", "")
        self.assertIn("agents/atta-cortadora.md: las secciones del artefacto deben ser Summary, "
                      "Changes, Tests, Acceptance, Risks, Blocked en ese orden; son Summary, "
                      "Changes, Tests, Acceptance, Blocked.", out)

    def test_cortadora_build_md_sections_keep_their_order(self):
        out = self.check("atta-cortadora", "## Tests\n\n- `python", "## Testsx\n\n- `python")
        self.assertIn("agents/atta-cortadora.md: las secciones del artefacto deben ser Summary, "
                      "Changes, Tests, Acceptance, Risks, Blocked en ese orden; son Summary, "
                      "Changes, Testsx, Acceptance, Risks, Blocked.", out)

    def test_cortadora_rejects_claims_without_evidence(self):
        out = self.check("atta-cortadora", "is not evidence", "is fine")
        self.assertIn("agents/atta-cortadora.md: el prompt no contiene «is not evidence».", out)

    def test_cortadora_writes_build_md_only_with_the_write_tool(self):
        # S1: the template says it and the checker pins it (a hand-off DONE without the file
        # was the bug).
        text = (TEMPLATES / "agents" / "atta-cortadora.md").read_text(encoding="utf-8")
        for needle in ("ONLY with the Write tool", "heredoc, `>`, `tee`, `cp`, python",
                       "do not reply `STATUS: DONE`"):
            self.assertIn(needle, text)
            out = self.check("atta-cortadora", needle, "x")
            self.assertIn(f"agents/atta-cortadora.md: el prompt no contiene «{needle}».", out)

    def test_cortadora_stops_instead_of_leaving_files_under_enforce(self):
        # S3: with scope.enforce the Filtro fails a file outside FILES:, so the Cortadora
        # must stop with BLOCKED instead of «touch it and explain why».
        text = (TEMPLATES / "agents" / "atta-cortadora.md").read_text(encoding="utf-8")
        needle = "write `STATUS: BLOCKED` naming the file and why"
        self.assertIn(needle, text)
        self.assertNotIn("touch it and explain why", text)
        out = self.check("atta-cortadora", needle, "x")
        self.assertIn(f"agents/atta-cortadora.md: el prompt no contiene «{needle}».", out)

    def test_exploradora_rates_numeric_and_timing_changes_medium(self):
        # S2: the rule is pinned by a required token.
        needle = "Numeric or timing computations are at least `RISK: medium`"
        text = (TEMPLATES / "agents" / "atta-exploradora.md").read_text(encoding="utf-8")
        self.assertIn(needle, text)
        out = self.check("atta-exploradora", needle, "x")
        self.assertIn(f"agents/atta-exploradora.md: el prompt no contiene «{needle}».", out)

    def _pinned(self, agent, needle):
        text = (TEMPLATES / "agents" / f"{agent}.md").read_text(encoding="utf-8")
        self.assertIn(needle, text)
        out = self.check(agent, needle, "x")
        self.assertIn(f"agents/{agent}.md: el prompt no contiene «{needle}».", out)

    def test_jardinera_code_flags_tests_without_a_skip_for_missing_dependencies(self):
        # S6: optional dependency or external tool absent = skip with a reason.
        self._pinned("atta-jardinera-code", "skips with a clear reason when it is absent")

    def test_jardinera_code_flags_duplicated_helpers(self):
        # S7: shared helpers live in a common module; no elif chain duplicating a registry.
        self._pinned("atta-jardinera-code", "private `_name` imported across modules")
        self._pinned("atta-jardinera-code", "if/elif dispatch that duplicates a parser or registry")

    def test_guia_requires_a_readme_criterion_per_user_facing_command(self):
        # S9: the Guia adds the acceptance criterion; README in FILES: is covered by S3.
        self._pinned("atta-guia", "appears in the README")

    def test_cortadora_updates_readme_and_help_in_the_same_commit(self):
        self._pinned("atta-cortadora", "README and help text in the same commit")

    def test_cortadora_never_names_guard_config_in_a_command(self):
        # S1: the guard denies a subagent that names .claude/ or atta/{config,checks}.json in a
        # command (9 of 18 denials); the Cortadora reads them with the Read tool instead.
        self._pinned("atta-cortadora", "never name `.claude/`, `atta/config.json` or "
                                       "`atta/checks.json` in a shell command")
        self._pinned("atta-cortadora", "read them with the Read tool")

    def test_cortadora_never_feeds_python_a_heredoc(self):
        # S1: the guard denies code piped to python/python3 by heredoc (9 of 18 denials); the
        # script goes to a file in the system temp folder (allowed) and that file is run.
        self._pinned("atta-cortadora", "never pass code to `python` or `python3` through a heredoc")
        self._pinned("atta-cortadora", "system temp folder")

    def test_cortadora_never_writes_files_from_the_shell(self):
        # Sandbox #95: «No se puede verificar el destino «$TMPDIR/p95.py» de la escritura; usa una
        # ruta literal.» The script was written with a shell redirect; the guard denies variables
        # in shell write targets on purpose (T7 dropped: expanding them opens a bypass).
        self._pinned("atta-cortadora", "never create or write a file from the shell (`>`, `>>`, `tee`)")

    def test_cortadora_resolves_the_temp_folder_to_a_literal_path(self):
        # Sandbox #93: Write to «$TMPDIR/edit93.py» was denied («No se puede verificar el destino
        # … usa una ruta literal»): the Write tool does not expand variables.
        self._pinned("atta-cortadora", "the Write tool does not expand variables")
        self._pinned("atta-cortadora", "use the absolute path it prints")

    def test_cortadora_temp_folder_is_tmpdir_not_slash_tmp(self):
        # Sandbox #90: the Cortadora wrote /tmp/atta90_mutate.py and the guard denied it. On
        # macOS the system temp folder is $TMPDIR (/var/folders/...), not /tmp.
        self._pinned("atta-cortadora", "`$TMPDIR` (`%TEMP%` on Windows), never `/tmp`")
        text = (TEMPLATES / "agents" / "atta-cortadora.md").read_text(encoding="utf-8")
        self.assertNotIn("python3 /tmp/", text)

    def test_review_checklist_stays_within_the_item_cap(self):
        text = (TEMPLATES / "agents" / "atta-jardinera-code.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(re.findall(r"^\d+\. ", text.split("## Core checklist")[1]
                                            .split("## Verdict")[0], re.M)), 12)

    def test_cortadora_rejects_touch_it_and_explain_why(self):
        out = self.check("atta-cortadora", "do not touch it:",
                         "do not touch it, or touch it and explain why:")
        self.assertIn("agents/atta-cortadora.md: el prompt no debe contener "
                      "«touch it and explain why».", out)

    def test_guia_files_lists_docs_manifests_and_fixtures(self):
        text = (TEMPLATES / "agents" / "atta-guia.md").read_text(encoding="utf-8")
        for needle in ("README/docs", "package `__init__.py`", "pyproject.toml",
                       "shared fixtures"):
            self.assertIn(needle, text)

    def test_guia_copies_criteria_verbatim(self):
        out = self.check("atta-guia", "verbatim", "loosely")
        self.assertIn("agents/atta-guia.md: el prompt no contiene «verbatim».", out)

    def test_guia_files_line_is_mandatory(self):
        out = self.check("atta-guia", "The `FILES:` line is mandatory", "The `FILES:` line")
        self.assertIn("agents/atta-guia.md: el prompt no contiene "
                      "«The `FILES:` line is mandatory».", out)

    def test_reviewer_scope_is_bounded(self):
        scope = "correctness and the stated requirements only; do not invent work"
        out = self.check("atta-soldado", scope, "everything")
        self.assertIn(f"agents/atta-soldado.md: el prompt no contiene «{scope}».", out)

    def test_reviewer_checklist_has_at_most_twelve_items(self):
        out = self.check("atta-jardinera-code", "\n\n## Verdict rules",
                         "\n12. One more item.\n13. And another.\n\n## Verdict rules")
        self.assertIn("agents/atta-jardinera-code.md: «## Core checklist» debe tener entre 1 y "
                      "12 puntos; tiene 13.", out)

    def test_reviewer_checks_callers_before_claiming_safe(self):
        out = self.check("atta-jardinera-ux", "callers and writers", "code")
        self.assertIn("agents/atta-jardinera-ux.md: el prompt no contiene "
                      "«callers and writers».", out)

    def test_vigia_caps_revise_rounds(self):
        out = self.check("atta-vigia", "at most 2 `REVISE` rounds", "many rounds")
        self.assertIn("agents/atta-vigia.md: el prompt no contiene "
                      "«at most 2 `REVISE` rounds».", out)

    def test_every_agent_has_a_context_budget(self):
        out = self.check("atta-exploradora", "do not read the whole repo", "read anything")
        self.assertIn("agents/atta-exploradora.md: el prompt no contiene "
                      "«do not read the whole repo».", out)


class DriverModelTests(TempDirMixin, unittest.TestCase):
    """F4 S5 (G8): the /atta command and skill run on the cheap tier, `{{model:T0}}`."""

    FILES = ("commands/atta.md", "skills/atta/SKILL.md")

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "claude"
        shutil.copytree(TEMPLATES, self.root)

    def test_packaged_driver_runs_on_t0(self):
        for rel in self.FILES:
            front = (TEMPLATES / rel).read_text(encoding="utf-8").split("---\n", 2)[1]
            self.assertIn("\nmodel: {{model:T0}}\n", "\n" + front, rel)

    def test_driver_on_another_tier_is_reported(self):
        for rel in self.FILES:
            with self.subTest(rel=rel):
                path = self.root / rel
                original = path.read_text(encoding="utf-8")
                path.write_text(original.replace("{{model:T0}}", "{{model:T2}}"),
                                encoding="utf-8")
                done = run_checker(str(self.root))
                path.write_text(original, encoding="utf-8")
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(f"{rel}: model debe ser {{{{model:T0}}}} (el orquestador /atta "
                              "corre en el tier barato); es {{model:T2}}.", done.stdout)

    def test_driver_without_model_is_reported(self):
        path = self.root / "commands" / "atta.md"
        path.write_text(path.read_text(encoding="utf-8").replace("model: {{model:T0}}\n", ""),
                        encoding="utf-8")
        done = run_checker(str(self.root))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("commands/atta.md: model debe ser {{model:T0}} (el orquestador /atta "
                      "corre en el tier barato); es nada.", done.stdout)


class SkillBusyExitTests(unittest.TestCase):
    """C7 (S10): the skill says exit 3 is a busy lock (retry next pass), not a broken command."""

    def test_skill_explains_exit_3_as_a_busy_lock_to_retry(self):
        text = " ".join((TEMPLATES / "skills" / "atta" / "SKILL.md")
                        .read_text(encoding="utf-8").split())
        self.assertIn("`3` means another session holds a lock", text)
        self.assertIn("do not stop the job", text)
        self.assertIn("retry on the next pass", text)
        self.assertNotIn("`2` or anything else means refused or broken", text)
        self.assertIn("`2` or any other code means refused or broken", text)


class SkillReplyFileTests(unittest.TestCase):
    """F4.x T7 (S7): the guard denies Claude Code's scratchpad, so the skill asks for the
    system temp folder from the start."""

    def test_reply_file_goes_to_the_system_temp_folder_first(self):
        skill = TEMPLATES / "skills" / "atta" / "SKILL.md"
        text = " ".join(skill.read_text(encoding="utf-8").split())
        self.assertNotIn("scratchpad", text)
        self.assertIn('`echo "$TMPDIR"`', text)
        self.assertIn("`$env:TEMP`", text)
        self.assertIn("the Write tool does not expand variables", text)


class PrBodyTemplateTests(unittest.TestCase):
    """atta/templates/pr-body.md (K16) has the fixed sections and documents its placeholders."""

    def setUp(self):
        self.text = (TEMPLATES.parent / "pr-body.md").read_text(encoding="utf-8")
        head, sep, self.body = self.text.partition("-->")
        self.assertTrue(self.text.startswith("<!--") and sep, "falta el comentario inicial")
        self.head = head

    def test_sections_in_order(self):
        headings = [line for line in self.body.splitlines() if line.startswith("## ")]
        self.assertEqual(headings, ["## Resumen", "## Cambios", "## Pruebas",
                                    "## Criterios de aceptación"])
        self.assertEqual(self.body.strip().splitlines()[-1], "Closes #{{issue}}")

    def test_every_placeholder_is_documented(self):
        import re
        used = set(re.findall(r"\{\{([a-z_]+)\}\}", self.body))
        documented = set(re.findall(r"\{\{([a-z_]+)\}\}", self.head))
        self.assertEqual(used, documented)
        self.assertIn("git diff --stat", self.head)


if __name__ == "__main__":
    unittest.main()
