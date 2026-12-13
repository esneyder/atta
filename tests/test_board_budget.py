"""Monitoreo 2 (S1, S3): the board's APPROVE hint only on approvable jobs, and /api/jobs that
never blocks on a slow call (time budget + last good payload marked stale)."""

import http.client
import json
import os
import stat
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin

from atta.spine import board, feedback, machine, voice

BOARD_DIR = REPO_ROOT / "atta" / "board"
NOW = datetime(2025, 6, 6, 12, 0, 0, tzinfo=timezone.utc)
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "jobs"


class ApprovableTests(TempDirMixin, unittest.TestCase):
    def build(self, **raw):
        job_dir = self.tmp / "40-x"
        job_dir.mkdir(exist_ok=True)
        base = {"id": "40-x", "issue": 40, "title": "X", "stage": "needs-human", "pr": 41,
                machine.ESCALATED_FROM: "approve",
                "started": "2025-06-06T10:00:00Z", "stage_since": "2025-06-06T11:00:00Z"}
        return board.build_job("40-x", job_dir, {**base, **raw}, NOW)

    def test_needs_human_with_pr_escalated_from_approve_is_approvable(self):
        for origin in sorted(machine.APPROVE_FROM):
            with self.subTest(origin=origin):
                self.assertIs(self.build(**{machine.ESCALATED_FROM: origin})["approvable"], True)

    def test_jobs_that_approve_would_send_to_build_are_not(self):
        self.assertIs(self.build(pr=None)["approvable"], False)
        self.assertIs(self.build(**{machine.ESCALATED_FROM: "gate"})["approvable"], False)
        self.assertIs(self.build(**{machine.ESCALATED_FROM: None})["approvable"], False)
        self.assertIs(self.build(stage="build")["approvable"], False)

    def test_preserve_the_rest_of_the_job_view(self):
        j = self.build()
        self.assertEqual((j["stage"], j["pr"], j["escalated_from"]), ("needs-human", 41, "approve"))


class HintTextTests(unittest.TestCase):
    def test_one_text_in_voice_help_and_board(self):
        import contextlib
        import io
        from atta.spine import cli
        self.assertIn(feedback.APPROVE_HINT, voice.needs_human_reply())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["feedback", "--help"]), 0)
        self.assertIn(feedback.APPROVE_HINT, " ".join(out.getvalue().split()))
        for name in ("voice.py", "cli.py"):
            src = (REPO_ROOT / "atta" / "spine" / name).read_text(encoding="utf-8")
            self.assertNotIn("responde solo `APPROVE`", src, name)
        src = (REPO_ROOT / "atta" / "spine" / "feedback.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("responde solo `APPROVE`"), 1)

    def test_board_js_takes_the_text_from_the_payload_not_a_copy(self):
        js = (BOARD_DIR / "board.js").read_text(encoding="utf-8")
        self.assertNotIn("responde solo `APPROVE`", js)
        self.assertIn("approve_hint", js)
        self.assertIn("approvable", js)


class _Server:
    jobs_dir = FIXTURES

    def start(self, **kw):
        self.server = board.make_server(self.jobs_dir, host="127.0.0.1", port=0,
                                        now=lambda: NOW, quiet=True, **kw)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def get(self, path="/api/jobs"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            t0 = time.monotonic()
            conn.request("GET", path)
            resp = conn.getresponse()
            body = resp.read()
            return resp.status, json.loads(body), time.monotonic() - t0
        finally:
            conn.close()


class ApiHintTests(_Server, unittest.TestCase):
    def test_payload_carries_the_hint_text_and_the_flag_per_job(self):
        self.start()
        status, data, _ = self.get()
        self.assertEqual(status, 200)
        self.assertEqual(data["approve_hint"], feedback.APPROVE_HINT)
        self.assertTrue(data["jobs"])
        self.assertTrue(all(isinstance(j["approvable"], bool) for j in data["jobs"]))


class SlowCallTests(TempDirMixin, _Server, unittest.TestCase):
    """S3: a slow call inside the payload (here `collect`, standing in for a slow gh/git) must not
    hold /api/jobs: it answers within the budget with the last good payload, marked stale."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(board, "JOBS_BUDGET_S", 0.3)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.release = threading.Event()
        self.addCleanup(self.release.set)

    def slow(self):
        real = board.collect

        def collect(*a, **kw):
            self.release.wait(5)
            return real(*a, **kw)
        return mock.patch.object(board, "collect", collect)

    def test_fresh_payload_is_not_stale(self):
        self.start()
        _, data, _ = self.get()
        self.assertIs(data["stale"], False)
        self.assertEqual(data["age_s"], 0)
        self.assertTrue(data["jobs"])

    def test_slow_call_returns_the_cached_payload_marked_stale_within_budget(self):
        self.start()
        _, good, _ = self.get()
        with self.slow():
            status, data, took = self.get()
            self.release.set()
        self.assertEqual(status, 200)
        self.assertLess(took, 2.0)
        self.assertIs(data["stale"], True)
        self.assertGreaterEqual(data["age_s"], 0)
        self.assertEqual(data["jobs"], good["jobs"])

    def test_slow_call_without_cache_says_sin_datos(self):
        self.start()
        with self.slow():
            status, data, took = self.get()
            self.release.set()
        self.assertEqual(status, 200)
        self.assertLess(took, 2.0)
        self.assertIs(data["stale"], True)
        self.assertIsNone(data["age_s"])
        self.assertEqual(data["jobs"], [])
        self.assertTrue(any("sin datos" in w.lower() for w in data["warnings"]))

    def test_recovers_when_the_call_gets_fast_again(self):
        self.start()
        with self.slow():
            self.get()
            self.release.set()
            time.sleep(0.5)  # the late computation finishes and refreshes the cache
        _, data, _ = self.get()
        self.assertIs(data["stale"], False)
        self.assertTrue(data["jobs"])

    def test_machine_mode_is_bounded_too(self):
        self.start(machine=True)

        def slow(now):
            self.release.wait(5)
            return {"generated": "x", "jobs": [], "stats": {}, "projects": [], "warnings": []}
        with mock.patch.object(board, "machine_payload", slow):
            status, data, took = self.get()
            self.release.set()
        self.assertEqual(status, 200)
        self.assertLess(took, 2.0)
        self.assertIs(data["stale"], True)

    def test_a_slow_gh_on_path_does_not_hold_the_board(self):
        # The /api/jobs path runs no gh; a fake slow gh on PATH must change nothing.
        gh = self.tmp_gh()
        with mock.patch.dict(os.environ, {"PATH": f"{gh}{os.pathsep}{os.environ['PATH']}"}):
            self.start()
            status, data, took = self.get()
        self.assertEqual(status, 200)
        self.assertLess(took, 2.0)
        self.assertIs(data["stale"], False)

    def tmp_gh(self):
        path = self.tmp / "gh"
        path.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return self.tmp


if __name__ == "__main__":
    unittest.main()
