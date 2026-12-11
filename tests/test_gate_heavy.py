"""S3: `ATTA_CHANGED_FILES` in every gate check and the optional heavy-check limit
(`checks[].heavy` + config `gate.heavy_slots`)."""

import threading
import time
import unittest

import support  # noqa: F401
from test_gate import GateFixture, PY, SHELL, OK, check, write

from atta.spine import baseline, config, gate, lock


class ChangedFilesTests(GateFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "env.txt"
        self.lst = self.tmp / "list.txt"
        self.script = self.tmp / "dump.py"
        write(self.script, ("import os\n"
                            f"open({str(self.out)!r}, 'w').write(repr(os.environ.get('ATTA_CHANGED_FILES')))\n"
                            "p = os.environ.get('ATTA_CHANGED_FILES_LIST')\n"
                            f"open({str(self.lst)!r}, 'w').write(repr(p) + '|' + "
                            "(open(p, encoding='utf-8').read() if p else ''))\n"))
        self.set_checks([check("dump", f'{PY} "{self.script}"')])

    def test_the_checks_get_the_files_the_job_changed_newline_separated(self):
        write(self.wt / "src" / "app.py", "print('chao')\n")
        write(self.wt / "src" / "otro.py", "y = 2\n")
        self.commit_wt("cambia")
        result = self.run_gate()
        self.assertTrue(result.passed, result.summary)
        value = eval(self.out.read_text())
        # the fixture's own commit adds src/feature.py; the second one changes app.py, adds otro.py
        self.assertEqual(value.split("\n"), ["src/app.py", "src/feature.py", "src/otro.py"])

    def test_the_list_file_has_the_same_paths_and_lives_outside_the_worktree(self):
        self.run_gate()
        quoted, content = self.lst.read_text().split("|", 1)
        path = eval(quoted)
        self.assertEqual(content.splitlines(), ["src/feature.py"])
        self.assertFalse(str(path).startswith(str(self.wt)))
        import os
        self.assertFalse(os.path.exists(path))  # removed after the gate

    def test_deleted_files_are_not_listed_and_an_empty_change_is_an_empty_string(self):
        git = __import__("test_gate").git
        git(self.wt, "rm", "-q", "src/feature.py")
        self.commit_wt("borra")
        self.run_gate()
        self.assertEqual(eval(self.out.read_text()), "")

    def test_merge_checks_get_it_too(self):
        self.run_gate(kind="merge-checks")
        self.assertEqual(eval(self.out.read_text()), "src/feature.py")

    def test_the_baseline_does_not_set_it(self):
        # no diff on the base: a check must run everything when the variable is absent
        import os
        self.assertNotIn("ATTA_CHANGED_FILES", os.environ)
        spec = gate.load_checks(self.main)
        gate._run_check(spec["checks"][0], self.wt)
        self.assertEqual(eval(self.out.read_text()), None)


class HeavyFieldTests(GateFixture, unittest.TestCase):
    def test_heavy_is_an_optional_boolean(self):
        self.set_checks([check("a", OK), {**check("b", OK), "heavy": True},
                         {**check("c", OK), "heavy": False}])
        checks = gate.load_checks(self.main)["checks"]
        self.assertEqual([c.get("heavy", False) for c in checks], [False, True, False])
        for bad in ("yes", 1, None, []):
            self.set_checks([{**check("a", OK), "heavy": bad}])
            with self.assertRaises(gate.GateError) as ctx:
                gate.load_checks(self.main)
            self.assertIn("checks[0].heavy", str(ctx.exception))


class HeavyGateTests(GateFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jobs_dir = self.tmp / "jobs"
        self.mark = self.tmp / "started.txt"
        self.script = self.tmp / "mark.py"
        write(self.script, f"open({str(self.mark)!r}, 'w').write('x')\n")

    def heavy_cfg(self, slots):
        return config.with_defaults({"gate": {"heavy_slots": slots}} if slots else {})

    def run_in_thread(self, cfg):
        box = {}
        t = threading.Thread(target=lambda: box.update(r=self.run_gate(config=cfg)))
        t.start()
        return t, box

    def test_a_heavy_check_waits_for_a_free_slot_and_then_runs(self):
        self.set_checks([{**check("pesado", f'{PY} "{self.script}"'), "heavy": True}])
        with lock.heavy_slot(self.jobs_dir, 1):
            t, box = self.run_in_thread(self.heavy_cfg(1))
            time.sleep(0.8)
            self.assertFalse(self.mark.exists())
        t.join(30)
        self.assertTrue(box["r"].passed, box["r"].summary)
        self.assertTrue(self.mark.exists())

    def test_a_light_check_never_waits(self):
        self.set_checks([check("ligero", f'{PY} "{self.script}"')])
        with lock.heavy_slot(self.jobs_dir, 1):
            self.assertTrue(self.run_gate(config=self.heavy_cfg(1)).passed)
        self.assertTrue(self.mark.exists())

    def test_without_heavy_slots_there_is_no_limit(self):
        self.set_checks([{**check("pesado", f'{PY} "{self.script}"'), "heavy": True}])
        with lock.heavy_slot(self.jobs_dir, 1):
            self.assertTrue(self.run_gate(config=self.heavy_cfg(None)).passed)
        self.assertTrue(self.mark.exists())

    def test_a_free_slot_is_released_after_the_gate(self):
        self.set_checks([{**check("pesado", f'{PY} "{self.script}"'), "heavy": True}])
        self.assertTrue(self.run_gate(config=self.heavy_cfg(1)).passed)
        with lock.heavy_slot(self.jobs_dir, 1, timeout=0.2):
            pass

    def test_the_baseline_honours_the_limit_too(self):
        cfg = self.heavy_cfg(1)
        self.set_checks([{**check("pesado", f'{PY} "{self.script}"'), "heavy": True}])
        spec = gate.load_checks(self.main)
        with lock.heavy_slot(self.jobs_dir, 1):
            box = {}
            t = threading.Thread(target=lambda: box.update(
                r=baseline._attempt(spec, self.wt, cfg, self.jobs_dir)))
            t.start()
            time.sleep(0.8)
            self.assertFalse(self.mark.exists())
        t.join(30)
        self.assertIsNone(box["r"][0])
        self.assertTrue(self.mark.exists())


if __name__ == "__main__":
    unittest.main()
