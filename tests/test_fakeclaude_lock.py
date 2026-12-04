"""The fake claude's calls lock retries when Windows reports a just-removed lock file as access
denied (delete pending), instead of crashing the fake run (flaky GroupTests on windows CI)."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401

_SPEC = importlib.util.spec_from_file_location(
    "fakeclaude_mod", Path(__file__).parent / "fakeclaude" / "fakeclaude.py")
fakeclaude = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fakeclaude)


class CallsLockTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.lock = os.path.join(self.dir, "plan.json.calls.lock")

    def tearDown(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_delete_pending_lock_is_retried_not_raised(self):
        real_open = os.open
        attempts = []

        def flaky_open(path, flags, *a):
            attempts.append(path)
            if len(attempts) == 1:
                raise PermissionError(13, "Access is denied", path)
            return real_open(path, flags, *a)

        with mock.patch.object(fakeclaude.os, "open", side_effect=flaky_open):
            with fakeclaude._calls_lock(self.lock, timeout=5):
                self.assertTrue(os.path.exists(self.lock))
        self.assertEqual(len(attempts), 2)
        self.assertFalse(os.path.exists(self.lock))

    def test_a_held_lock_still_times_out(self):  # previous behaviour
        Path(self.lock).write_text("")
        with self.assertRaises(FileExistsError):
            with fakeclaude._calls_lock(self.lock, timeout=0.05):
                pass


if __name__ == "__main__":
    unittest.main()
