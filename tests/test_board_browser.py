"""Browser tests for the hormiguero (real board server + headless Chrome over CDP).

Skipped when Chrome or Node >= 22 is missing. Set ATTA_CHROME to a Chrome binary
to override detection (a nonexistent path forces the skip).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE / "browser"))
import fixture  # noqa: E402


def find_chrome():
    env = os.environ.get("ATTA_CHROME")
    if env:
        return env if os.path.isfile(env) else None
    cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for c in cands:
        if os.path.isfile(c):
            return c
    for name in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p
    return None


def node_ok():
    node = shutil.which("node")
    if not node:
        return None
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout
        return node if int(out.strip().lstrip("v").split(".")[0]) >= 22 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def stop(p):
    if p is None or p.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.kill()
        p.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


# Loopback only: never through a proxy from the environment or the system settings.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def wait_http(url, timeout=60, proc=None):
    """True once `url` answers 200; False on timeout or when `proc` exits first (CI runners can be
    slow to start a process, so the budget is generous)."""
    end = time.time() + timeout
    while time.time() < end:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with _DIRECT.open(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.2)
    return False


def _tail(path, limit=2000):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")[-limit:]
    except OSError:
        return ""


CHROME = find_chrome()
NODE = node_ok()
SKIP = None if (CHROME and NODE) else (
    "browser tests need Chrome (set ATTA_CHROME) and Node >= 22; missing: "
    + ", ".join(n for n, v in (("Chrome", CHROME), ("Node >= 22", NODE)) if not v))


@unittest.skipIf(SKIP, SKIP or "")
class BoardBrowserTest(unittest.TestCase):
    results = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="atta-browser-")
        cls.procs = []
        try:
            scratch = Path(cls.tmp.name)
            jobs = fixture.build(scratch)
            sport, cport = free_port(), free_port()
            env = dict(os.environ, ATTA_GH=str(REPO / "tests/fakegh/fakegh.py"),
                       FAKEGH_STATE=str(scratch / "gh.json"))
            cls.err = open(scratch / "board.err", "w", encoding="utf-8")
            srv = subprocess.Popen(
                [sys.executable, str(REPO / "atta/bin/board.py"), "--jobs-dir", str(jobs),
                 "--port", str(sport), "--quiet"],
                cwd=str(REPO), env=env, stdout=subprocess.DEVNULL,
                stderr=cls.err)
            cls.procs.append(srv)
            args = [CHROME, "--headless=new", f"--remote-debugging-port={cport}",
                    f"--user-data-dir={scratch / 'chrome'}", "--no-first-run",
                    "--no-default-browser-check", "--disable-gpu", "about:blank"]
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                args.insert(1, "--no-sandbox")
            cls.procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            if not wait_http(f"http://127.0.0.1:{sport}/api/jobs", proc=srv):
                raise RuntimeError(f"board server did not start (exit {srv.poll()}): "
                                   + _tail(scratch / "board.err"))
            if not wait_http(f"http://127.0.0.1:{cport}/json/version"):
                raise RuntimeError("Chrome did not expose its debugging port")
            node_env = dict(os.environ, ATTA_URL=f"http://127.0.0.1:{sport}/",
                            ATTA_CDP_PORT=str(cport), ATTA_JOBS=str(jobs), ATTA_SERVER_PID=str(srv.pid))
            if os.environ.get("ATTA_SHOTS"):  # optional: panel screenshots, outside the repo
                node_env["ATTA_SHOTS"] = os.environ["ATTA_SHOTS"]
            out = subprocess.run([NODE, str(HERE / "browser" / "checks.mjs")], env=node_env,
                                 capture_output=True, text=True, timeout=150)
            line = next((l for l in out.stdout.splitlines() if l.startswith("RESULT:")), None)
            if line is None:
                raise RuntimeError(f"no result from node (rc={out.returncode}): {out.stdout[-500:]} {out.stderr[-500:]}")
            cls.results = json.loads(line[len("RESULT:"):])
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.procs):
            stop(p)
        cls.procs = []
        if getattr(cls, "err", None):
            cls.err.close()
        try:
            cls.tmp.cleanup()
        except OSError:
            pass  # Windows may still hold Chrome profile files briefly

    def test_browser_checks(self):
        self.assertTrue(self.results, "no browser checks ran")
        for r in self.results:
            with self.subTest(check=r["name"]):
                self.assertTrue(r["ok"], json.dumps(r.get("detail"), ensure_ascii=False))


@unittest.skipIf(SKIP, SKIP or "")
class BoardMachineBrowserTest(unittest.TestCase):
    """`python -m atta.spine.board --machine` over two registered projects with the same jobs."""
    results = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="atta-browser-machine-")
        cls.procs = []
        try:
            scratch = Path(cls.tmp.name)
            dirs = {}
            # «all» is a valid project name: it must not be mistaken for the «Todos» filter.
            for name in ("alfa", "beta", "all"):
                dirs[name] = fixture.build(scratch / name / "atta")   # <project>/atta/jobs
            (scratch / "beta" / "atta" / "config.json").write_text(
                json.dumps({"integration_branch": "trunk", "max_rounds": 5}), encoding="utf-8")
            home = scratch / "home"
            home.mkdir()
            (home / "watch.json").write_text(json.dumps({"projects": [
                {"path": str(scratch / n), "name": n} for n in ("alfa", "beta", "all")]}), encoding="utf-8")
            sport, cport = free_port(), free_port()
            env = dict(os.environ, ATTA_HOME=str(home),
                       ATTA_GH=str(REPO / "tests/fakegh/fakegh.py"),
                       FAKEGH_STATE=str(scratch / "alfa" / "atta" / "gh.json"))
            cls.err = open(scratch / "board.err", "w", encoding="utf-8")
            srv = subprocess.Popen(
                [sys.executable, "-m", "atta.spine.board", "--machine", "--port", str(sport),
                 "--quiet"], cwd=str(REPO), env=env, stdout=subprocess.DEVNULL, stderr=cls.err)
            cls.procs.append(srv)
            args = [CHROME, "--headless=new", f"--remote-debugging-port={cport}",
                    f"--user-data-dir={scratch / 'chrome'}", "--no-first-run",
                    "--no-default-browser-check", "--disable-gpu", "about:blank"]
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                args.insert(1, "--no-sandbox")
            cls.procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            if not wait_http(f"http://127.0.0.1:{sport}/api/jobs", proc=srv):
                raise RuntimeError(f"machine board did not start (exit {srv.poll()}): "
                                   + _tail(scratch / "board.err"))
            if not wait_http(f"http://127.0.0.1:{cport}/json/version"):
                raise RuntimeError("Chrome did not expose its debugging port")
            node_env = dict(os.environ, ATTA_URL=f"http://127.0.0.1:{sport}/",
                            ATTA_CDP_PORT=str(cport), ATTA_JOBS=str(dirs["alfa"]),
                            ATTA_SERVER_PID=str(srv.pid), ATTA_MACHINE="1",
                            ATTA_JOBS_ALFA=str(dirs["alfa"]), ATTA_JOBS_BETA=str(dirs["beta"]))
            out = subprocess.run([NODE, str(HERE / "browser" / "checks.mjs")], env=node_env,
                                 capture_output=True, text=True, timeout=150)
            line = next((l for l in out.stdout.splitlines() if l.startswith("RESULT:")), None)
            if line is None:
                raise RuntimeError(f"no result from node (rc={out.returncode}): {out.stdout[-500:]} {out.stderr[-500:]}")
            cls.results = json.loads(line[len("RESULT:"):])
        except BaseException:
            cls.tearDownClass()
            raise

    tearDownClass = classmethod(BoardBrowserTest.tearDownClass.__func__)

    def test_machine_browser_checks(self):
        self.assertTrue(self.results, "no browser checks ran")
        self.assertGreaterEqual(len(self.results), 12)
        for r in self.results:
            with self.subTest(check=r["name"]):
                self.assertTrue(r["ok"], json.dumps(r.get("detail"), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
