"""S3: the heavy-check semaphore: N file-lock slots under `<jobs>/.locks`."""

import threading
import unittest

import support  # noqa: F401
from support import TempDirMixin

from atta.spine import lock


class HeavySlotTests(TempDirMixin, unittest.TestCase):
    def test_one_slot_is_exclusive_and_released_after_the_block(self):
        with lock.heavy_slot(self.tmp, 1):
            with self.assertRaises(lock.LockBusy):
                with lock.heavy_slot(self.tmp, 1, timeout=0.2):
                    self.fail("the second holder must not get the only slot")
        with lock.heavy_slot(self.tmp, 1, timeout=0.2):
            pass

    def test_two_slots_allow_two_holders_and_not_a_third(self):
        results = []

        def holder(release, got):
            with lock.heavy_slot(self.tmp, 2):
                got.set()
                release.wait(5)

        events = [(threading.Event(), threading.Event()) for _ in range(2)]
        threads = [threading.Thread(target=holder, args=(r, g)) for r, g in events]
        for t in threads:
            t.start()
        try:
            for _, got in events:
                self.assertTrue(got.wait(5))
            with self.assertRaises(lock.LockBusy):
                with lock.heavy_slot(self.tmp, 2, timeout=0.2):
                    results.append("third")
        finally:
            for release, _ in events:
                release.set()
            for t in threads:
                t.join()
        self.assertEqual(results, [])

    def test_the_slot_files_live_under_the_locks_dir(self):
        with lock.heavy_slot(self.tmp, 2):
            pass
        names = sorted(p.name for p in (self.tmp / ".locks").iterdir())
        self.assertTrue(names and all(n.startswith("heavy-") and n.endswith(".lock")
                                      for n in names), names)

    def test_a_slot_count_below_one_is_a_bug_of_the_caller(self):
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                with lock.heavy_slot(self.tmp, bad):
                    pass

    def test_the_order_is_base_then_job_then_heavy_and_never_back(self):
        job = self.tmp / "1-a"
        job.mkdir()
        with lock.base_lock(self.tmp, "develop", timeout=0.5):
            with lock.job_lock(job, timeout=0.5):
                with lock.heavy_slot(self.tmp, 1, timeout=0.5):
                    pass
        with lock.heavy_slot(self.tmp, 1, timeout=0.5):  # a leaf: nothing is taken inside it
            with self.assertRaises(lock.LockOrderError):
                with lock.job_lock(job, timeout=0.5):
                    pass


if __name__ == "__main__":
    unittest.main()
