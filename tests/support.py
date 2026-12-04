"""Shared helpers for spine tests: put the repo root on sys.path (package `atta`) and build temp job stores."""

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ATTA_DIR = REPO_ROOT / "atta"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Never touch the real machine registry (watch.json) from tests: `atta init` registers projects.
# Subprocesses inherit it. Tests that need their own folder set ATTA_HOME themselves.
import os  # noqa: E402

if not os.environ.get("ATTA_TEST_HOME_SET"):
    os.environ["ATTA_HOME"] = tempfile.mkdtemp(prefix="atta-home-")
    os.environ["ATTA_TEST_HOME_SET"] = "1"

T0 = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def at(seconds):
    """A fixed UTC instant `seconds` after T0."""
    return T0 + timedelta(seconds=seconds)


class TempDirMixin:
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()


def snapshot(path):
    """Bytes of a file, or None when it does not exist."""
    p = Path(path)
    return p.read_bytes() if p.exists() else None
