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


def wait_http(url, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.1)
    return False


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
            srv = subprocess.Popen(
                [sys.executable, str(REPO / "atta/bin/board.py"), "--jobs-dir", str(jobs),
                 "--port", str(sport), "--quiet"],
                cwd=str(REPO), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cls.procs.append(srv)
            args = [CHROME, "--headless=new", f"--remote-debugging-port={cport}",
                    f"--user-data-dir={scratch / 'chrome'}", "--no-first-run",
                    "--no-default-browser-check", "--disable-gpu", "about:blank"]
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                args.insert(1, "--no-sandbox")
            cls.procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            if not wait_http(f"http://127.0.0.1:{sport}/api/jobs"):
                raise RuntimeError("board server did not start")
            if not wait_http(f"http://127.0.0.1:{cport}/json/version"):
                raise RuntimeError("Chrome did not expose its debugging port")
            node_env = dict(os.environ, ATTA_URL=f"http://127.0.0.1:{sport}/",
                            ATTA_CDP_PORT=str(cport), ATTA_JOBS=str(jobs), ATTA_SERVER_PID=str(srv.pid))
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
        try:
            cls.tmp.cleanup()
        except OSError:
            pass  # Windows may still hold Chrome profile files briefly

    def test_browser_checks(self):
        self.assertTrue(self.results, "no browser checks ran")
        for r in self.results:
            with self.subTest(check=r["name"]):
                self.assertTrue(r["ok"], json.dumps(r.get("detail"), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
