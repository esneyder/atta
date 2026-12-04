"""S1: the Filtro tells the files its own checks create from real uncommitted changes."""

import unittest

import support  # noqa: F401

from atta.spine import gate
from test_gate import GateFixture, check, py, write, OK

MAKE = py("import os; os.makedirs('__pycache__', exist_ok=True); "
          "open('__pycache__/x.pyc', 'w').write('x'); os.makedirs('pkg.egg-info', "
          "exist_ok=True); open('pkg.egg-info/PKG-INFO', 'w').write('x')")
REWRITE = py("open('src/app.py', 'a').write('# tocado')")
FAIL = py("import sys; sys.exit(1)")
SECTION = "Archivos generados por los checks"


class ArtifactTests(GateFixture, unittest.TestCase):
    def test_artifacts_of_the_checks_do_not_fail_and_are_removed_and_listed(self):
        self.set_checks([check("build", MAKE)])
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertFalse((self.wt / "__pycache__").exists())
        self.assertFalse((self.wt / "pkg.egg-info").exists())
        self.assertEqual(gate.dirty_entries(self.wt), [])
        text = self.section(SECTION)
        self.assertIn("`__pycache__/`", text)
        self.assertIn("`pkg.egg-info/`", text)
        self.assertIn(".gitignore", text)
        self.assertIn("Limpio.", self.section("Worktree"))

    def test_a_failing_check_still_cleans_its_artifacts(self):
        self.set_checks([check("build", MAKE), check("rojo", FAIL)])
        result = self.run_gate()
        self.assertFalse(result.passed)
        self.assertEqual(result.kind, "code")
        self.assertEqual(gate.dirty_entries(self.wt), [])
        self.assertIn("`pkg.egg-info/`", self.section(SECTION))

    def test_no_artifacts_no_section(self):
        self.set_checks([check("ok", OK)])
        self.assertTrue(self.run_gate().passed)
        self.assertNotIn(SECTION, self.report())

    def test_ignored_files_are_left_alone_and_not_listed(self):
        write(self.wt / ".gitignore", "__pycache__/\npkg.egg-info/\n")
        self.commit_wt("ignore")
        self.set_checks([check("build", MAKE)])
        self.assertTrue(self.run_gate().passed)
        self.assertNotIn(SECTION, self.report())
        self.assertTrue((self.wt / "__pycache__" / "x.pyc").exists())

    def test_a_check_that_rewrites_a_tracked_file_is_a_real_failure(self):
        self.set_checks([check("fmt", REWRITE)])
        result = self.run_gate()
        self.assertFalse(result.passed)
        self.assertEqual(result.kind, "code")
        self.assertIn("los checks modificaron archivos rastreados", result.summary)
        self.assertIn("src/app.py", result.summary)
        self.assertIn("src/app.py", self.section("Archivos modificados por los checks"))
        self.assertIn("# tocado", (self.wt / "src" / "app.py").read_text())  # never reverted

    def test_merge_checks_path_behaves_the_same(self):
        self.set_checks([check("build", MAKE)])
        result = self.run_gate(kind="merge-checks")
        self.assertTrue(result.passed, result.summary)
        self.assertEqual(gate.dirty_entries(self.wt), [])
        self.assertIn("`pkg.egg-info/`", self.section(SECTION, "merge-checks"))
        self.set_checks([check("fmt", REWRITE)])
        write(self.wt / "src" / "app.py", "print('hola')\n")  # reset for the second run
        result = self.run_gate(kind="merge-checks")
        self.assertFalse(result.passed)
        self.assertIn("los checks modificaron archivos rastreados", result.summary)

    # previous behavior: a worktree already dirty before the checks
    def test_preexisting_untracked_file_still_fails_runs_nothing_and_is_untouched(self):
        self.set_checks([check("build", MAKE)])
        write(self.wt / "notas.txt", "mío\n")
        result = self.run_gate()
        self.assertFalse(result.passed)
        self.assertEqual(result.summary, gate.DIRTY_SUMMARY)
        self.assertIn("?? notas.txt", self.section("Worktree"))
        self.assertIn("No se corrieron", self.section("Checks"))
        self.assertEqual((self.wt / "notas.txt").read_text(), "mío\n")
        self.assertFalse((self.wt / "pkg.egg-info").exists())  # no check ran
        self.assertNotIn(SECTION, self.report())

    def test_preexisting_modified_tracked_file_still_fails(self):
        write(self.wt / "src" / "app.py", "print('sucio')\n")
        result = self.run_gate()
        self.assertEqual(result.summary, gate.DIRTY_SUMMARY)
        self.assertIn(" M src/app.py", self.section("Worktree"))

    def test_remove_untracked_never_leaves_the_worktree(self):
        outside = self.tmp / "afuera.txt"
        outside.write_text("x")
        left = gate._remove_untracked(self.wt, ["../afuera.txt"])
        self.assertEqual(left, ["../afuera.txt"])
        self.assertTrue(outside.exists())


class ConfigHashTests(GateFixture, unittest.TestCase):
    def test_hash_changes_with_checks_json_and_rules(self):
        first = gate.config_hash(self.main)
        self.assertEqual(first, gate.config_hash(self.main))
        self.set_checks([check("otro", OK)])
        second = gate.config_hash(self.main)
        self.assertNotEqual(first, second)
        write(self.main / "sgconfig.yml", "ruleDirs:\n  - rules\n")
        write(self.main / "rules" / "r.yml", "id: r\n")
        third = gate.config_hash(self.main)
        write(self.main / "rules" / "r.yml", "id: r2\n")
        self.assertNotEqual(third, gate.config_hash(self.main))
