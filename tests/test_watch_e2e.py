"""U1 S5 end to end: the real supervisor with a real conductor (fakeclaude, fakegh, real git)."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT
from test_flow import FlowBase, JID
from test_work import FAKE, OPEN_MARK, CLOSE_MARK, ok_json

from atta.spine import registry


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(predicate, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return False


class WatchE2E(FlowBase):
    def setUp(self):
        super().setUp()
        (self.root / "atta" / "config.json").write_text(
            json.dumps({"gate": {"baseline": "off"}}), encoding="utf-8")
        self.home = self.tmp / "attahome"
        self.home.mkdir()
        self.port = free_port()
        self.plan = self.tmp / "plan.json"
        intake = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Summary\n\nAgregar CSV.\n"
        self.plan.write_text(json.dumps({"agents": {"atta-exploradora": {
            "delay": 3, "json": ok_json(f"Listo.\n{OPEN_MARK}\n{intake}{CLOSE_MARK}\n")}}}),
            encoding="utf-8")
        (self.home / "watch.json").write_text(json.dumps({
            "interval_s": 10, "board_port": self.port,
            "projects": [{"path": str(self.root), "name": "proj"}]}), encoding="utf-8")
        self.env = dict(os.environ, ATTA_HOME=str(self.home), ATTA_CLAUDE=str(FAKE),
                        FAKECLAUDE_PLAN=str(self.plan),
                        PYTHONPATH=os.pathsep.join(p for p in (str(REPO_ROOT),
                                                               os.environ.get("PYTHONPATH")) if p))
        self.procs = []

    def tearDown(self):
        self.cleanup_processes()  # before the temp folder goes away
        super().tearDown()

    def cleanup_processes(self):
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        work = self.root / "atta" / "jobs" / ".work"
        try:
            work.mkdir(parents=True, exist_ok=True)
            (work / "stop").write_text("", encoding="utf-8")
        except OSError:
            pass
        # Children the supervisor left (it was killed, or a test failed): their pids are in the
        # heartbeat. On Windows os.kill is TerminateProcess; the open log files must be released
        # before the temp folder is removed.
        hb = self.heartbeat()
        pids = [(hb.get("board") or {}).get("pid")]
        pids += [p.get("pid") for p in (hb.get("projects") or {}).values()]
        for pid in pids:
            if isinstance(pid, int) and pid > 0:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        if os.name == "nt":
            time.sleep(1)  # let Windows release the handles of the killed children
            return
        patterns = (f"atta.spine.board --machine --port {self.port}", f"spine.cli --project {self.root} work")

        def alive():
            pids = []
            for pattern in patterns:
                found = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
                pids += [int(p) for p in found.stdout.split()]
            return pids

        for pid in alive():
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        wait_for(lambda: not alive(), 30)
        for pid in alive():  # last resort so no test leaves processes behind
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def supervisor(self, *args, env=None, cmd=None):
        proc = subprocess.Popen(
            cmd or [sys.executable, "-m", "atta.spine.cli", "watch", "run", *args],
            env=env or self.env, cwd=str(self.tmp), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.procs.append(proc)
        return proc

    def heartbeat(self):
        try:
            return json.loads((self.home / "watch-status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    @property
    def calls(self):
        return Path(str(self.plan) + ".calls")

    @property
    def intake(self):
        return self.root / "atta" / "jobs" / JID / "intake.md"

    def test_stop_file_waits_for_the_running_agent(self):  # S5: portable, no signals
        sup = self.supervisor()
        self.assertTrue(wait_for(self.calls.exists), "the agent never started")
        time.sleep(0.5)
        (self.home / "watch.stop").write_text("", encoding="utf-8")
        out, err = sup.communicate(timeout=90)
        self.assertEqual(sup.returncode, 0, out + err)
        self.assertTrue(self.intake.exists(), "the agent finished before the conductor stopped")
        status = json.loads((self.root / "atta" / "jobs" / ".work" / "status.json")
                            .read_text(encoding="utf-8"))
        self.assertFalse(status["running"])
        self.assertTrue(self.heartbeat()["stopped"])

    @unittest.skipIf(os.name == "nt", "uses os.kill probes")
    def test_killed_supervisor_leaves_the_conductor_and_the_next_does_not_duplicate(self):
        sup = self.supervisor()
        self.assertTrue(wait_for(self.calls.exists), "the agent never started")
        holder = self.root / "atta" / "jobs" / ".work" / "holder.json"
        before = json.loads(holder.read_text(encoding="utf-8"))["pid"]
        sup.kill()
        sup.communicate()
        os.kill(before, 0)  # the conductor survived (own session)
        second = self.supervisor("--once")
        second.communicate(timeout=60)
        self.assertEqual(second.returncode, 0)
        info = self.heartbeat()["projects"]["proj"]
        self.assertEqual(info["state"], "corriendo")
        self.assertEqual(json.loads(holder.read_text(encoding="utf-8"))["pid"], before)
        os.kill(before, 0)

    def test_checkout_entry_point_without_pythonpath_starts_the_conductor(self):  # B1
        env = {k: v for k, v in self.env.items() if k != "PYTHONPATH"}
        sup = self.supervisor("--once", env=env,
                              cmd=[sys.executable, str(REPO_ROOT / "atta" / "bin" / "atta.py"),
                                   "watch", "run", "--once"])
        sup.communicate(timeout=60)
        self.assertEqual(sup.returncode, 0)
        info = self.heartbeat()["projects"]["proj"]
        log = self.home / "logs" / "work-proj.log"
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        self.assertNotIn("No module named", text)
        self.assertIn(info["state"], ("arrancado", "corriendo"), info)
        self.assertTrue(wait_for(self.calls.exists), "the conductor never ran an agent")
        # `--once` leaves its children running: stop the conductor gracefully (portable stop
        # file) so nothing keeps the project folder open on Windows when the test cleans up.
        work = self.root / "atta" / "jobs" / ".work"
        (work / "stop").write_text("", encoding="utf-8")

        def stopped():
            try:
                return not json.loads((work / "status.json").read_text(encoding="utf-8"))["running"]
            except (OSError, ValueError, KeyError):
                return False
        self.assertTrue(wait_for(stopped, 60), "the conductor did not stop on its stop file")
        time.sleep(1)  # the conductor process exits right after writing running: false


if __name__ == "__main__":
    unittest.main()
