"""S1: the Filtro tells the files its own checks create from real uncommitted changes."""

import os
import stat
import subprocess
import sys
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

    # verifier findings B1/B2 + advisories
    def test_artifact_in_a_dir_that_only_had_ignored_files_is_cleaned(self):
        write(self.wt / ".gitignore", "*.log\n")
        self.commit_wt("ignore logs")
        write(self.wt / "logs" / "old.log", "viejo\n")
        self.assertEqual(gate.dirty_entries(self.wt), [])
        self.set_checks([check("junit", py("open('logs/junit.xml', 'w').write('x')"))])
        result = self.run_gate(kind="merge-checks")
        self.assertTrue(result.passed, result.summary)
        self.assertFalse((self.wt / "logs" / "junit.xml").exists())
        self.assertTrue((self.wt / "logs" / "old.log").exists())  # ignored file untouched
        self.assertEqual(gate.dirty_entries(self.wt), [])
        self.assertIn("`logs/junit.xml`", self.section(SECTION, "merge-checks"))

    def test_self_ignored_cache_dir_is_not_an_artifact(self):
        self.set_checks([check("cache", py(
            "import os; os.makedirs('.pytest_cache'); "
            "open('.pytest_cache/.gitignore', 'w').write('*\\n'); "
            "open('.pytest_cache/v', 'w').write('x')"))])
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertNotIn(SECTION, self.report())
        self.assertTrue((self.wt / ".pytest_cache" / "v").exists())  # not ours to delete

    def test_empty_dirs_and_dirs_with_only_ignored_files_are_not_untracked(self):
        write(self.wt / ".gitignore", "*.log\n")
        self.commit_wt("ignore logs")
        write(self.wt / "logs" / "old.log", "x")
        (self.wt / "vacio").mkdir()
        self.assertEqual(gate.untracked_paths(self.wt), [])

    def test_pre_existing_empty_dir_is_kept(self):
        (self.wt / "vacio").mkdir()
        self.set_checks([check("w", py("open('vacio/a.txt', 'w').write('x')"))])
        self.assertTrue(self.run_gate().passed)
        self.assertFalse((self.wt / "vacio" / "a.txt").exists())
        self.assertTrue((self.wt / "vacio").is_dir())

    def test_new_empty_dirs_are_pruned_after_removing_their_files(self):
        self.set_checks([check("w", py(
            "import os; os.makedirs('a/b/c'); open('a/b/c/f.txt', 'w').write('x')"))])
        self.assertTrue(self.run_gate().passed)
        self.assertFalse((self.wt / "a").exists())

    def test_nested_repo_under_a_new_dir_is_kept(self):
        self.set_checks([check("w", py(
            "import os, subprocess; os.makedirs('vendor/lib'); "
            "subprocess.run(['git', 'init', '-q', 'vendor/lib'], check=True); "
            "open('vendor/lib/f.txt', 'w').write('x')"))])
        self.assertTrue(self.run_gate().passed)
        self.assertTrue((self.wt / "vendor" / "lib" / ".git").exists())
        self.assertTrue((self.wt / "vendor" / "lib" / "f.txt").exists())

    def test_git_dir_is_never_touched(self):
        left = gate._remove_untracked(self.wt, [".git/config", "x/.git/HEAD", ".git/"])
        self.assertEqual(sorted(left), sorted([".git/config", "x/.git/HEAD", ".git/"]))
        self.assertTrue((self.wt / ".git").exists())

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_read_only_artifact_dir_is_removed(self):
        self.set_checks([check("w", py(
            "import os; os.makedirs('ro'); open('ro/f.txt', 'w').write('x'); "
            "os.chmod('ro/f.txt', 0o444); os.chmod('ro', 0o555)"))])
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        self.assertFalse((self.wt / "ro").exists())
        self.assertEqual(gate.dirty_entries(self.wt), [])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "needs POSIX non-root")
    def test_an_undeletable_artifact_is_reported_not_hidden(self):
        (self.wt / "keep").mkdir()
        write(self.wt / "keep" / "f.txt", "x")
        real = os.unlink
        def deny(path, *a, **k):
            raise PermissionError(13, "denegado", str(path))
        from unittest import mock
        with mock.patch.object(os, "unlink", deny), mock.patch.object(os, "remove", deny), \
                mock.patch.object(gate.Path, "unlink", lambda self, *a, **k: deny(self)):
            left = gate._remove_untracked(self.wt, ["keep/f.txt"])
        self.assertEqual(left, ["keep/f.txt"])
        self.assertTrue((self.wt / "keep" / "f.txt").exists())

    @unittest.skipIf(sys.platform in ("win32", "darwin"), "needs byte-exact file names")
    def test_non_utf8_names_round_trip(self):
        name = os.fsdecode(b"raro-\xff.txt")
        (self.wt / name).write_text("x")
        self.assertEqual(gate._untracked_files(self.wt), [name])
        self.assertEqual(gate._remove_untracked(self.wt, [name]), [])
        self.assertFalse((self.wt / name).exists())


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
