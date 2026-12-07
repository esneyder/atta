"""Job store under `atta/jobs/<id>/`. The only writer of job.json (atomic: temp file + os.replace)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

from .ids import job_id as make_job_id, sanitize_id
from .lock import job_lock
from .timeutil import to_iso, utcnow

JOBS_DIR = Path(__file__).resolve().parents[1] / "jobs"
JOB_FILE = "job.json"


class StoreError(RuntimeError):
    """Job missing, duplicated or unreadable."""


def new_job(issue: int, title: str, issue_url: str | None, cfg: dict, now: datetime,
            job_id: str | None = None) -> dict:
    jid = sanitize_id(job_id) if job_id else make_job_id(issue, title)
    stamp = to_iso(now)
    return {
        "id": jid,
        "issue": issue,
        "title": title,
        "issue_url": issue_url,
        "pr": None,
        "pr_url": None,
        "branch": f"{cfg['branch_prefix']}{jid}",
        "worktree": None,
        "stage": "intake",
        "stage_since": stamp,
        "review_rounds": 0,
        "gate_rounds": 0,
        "sync_attempts": 0,
        "total_rounds": 0,
        "max_total_rounds": cfg["max_total_rounds"],
        "intake": {"risk": None, "surfaces": [], "decision": None},
        "agents": {},
        "started": stamp,
        "ended": None,
        "cost_usd": None,
    }


def same_dir(a, b) -> bool:
    """Same folder: `samefile` when both exist (case-insensitive file systems), else resolved."""
    try:
        if Path(a).exists() and Path(b).exists():
            return os.path.samefile(a, b)
    except OSError:
        pass
    return Path(a).resolve() == Path(b).resolve()


class JobStore:
    def __init__(self, root: str | Path = JOBS_DIR, project_root: str | Path | None = None):
        self.root = Path(root)
        # The project this store serves, when the caller knows it (cli.main, the board): the
        # post-advance journal hook (J3) only acts with it. Never guessed from `root`.
        self.project_root = None if project_root is None else Path(project_root)

    def job_dir(self, jid: str) -> Path:
        return self.root / sanitize_id(jid)

    def exists(self, jid: str) -> bool:
        return (self.job_dir(jid) / JOB_FILE).exists()

    def list_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.parent.name for p in self.root.glob(f"*/{JOB_FILE}"))

    def load(self, jid: str) -> dict:
        path = self.job_dir(jid) / JOB_FILE
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise StoreError(f"No existe el job {jid}.") from None
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise StoreError(f"job.json de {jid} está dañado: {exc}") from exc

    def create(self, issue: int, title: str, issue_url: str | None, cfg: dict,
               now: datetime | None = None, labels: list[str] | None = None,
               depends_on: list[int] | None = None, job_id: str | None = None,
               author: str | None = None, author_is_bot: bool = False) -> dict:
        """`job_id` overrides the id derived from issue + title (`atta reopen`: a free id)."""
        job = new_job(issue, title, issue_url, cfg, now or utcnow(), job_id)
        if labels is not None:  # S4: the issue's labels at start; a job without them is not a bug
            job["labels"] = [lb for lb in labels if isinstance(lb, str)]
        if author:  # T1: who asked for the ticket (absent when GitHub does not say)
            job["author"] = author
            if author_is_bot:
                job["author_is_bot"] = True
        if depends_on:  # U4 S4: «Depende de #n» read from the issue body at start
            job["depends_on"] = list(depends_on)
        directory = self.job_dir(job["id"])
        directory.mkdir(parents=True, exist_ok=True)
        with job_lock(directory):
            if (directory / JOB_FILE).exists():
                raise StoreError(f"El job {job['id']} ya existe.")
            self.save(job)
        return job

    def save(self, job: dict) -> None:
        """Atomically replace job.json. Callers mutating state must hold the job lock."""
        directory = self.job_dir(job["id"])
        data = json.dumps(job, ensure_ascii=False, indent=2) + "\n"
        fd, tmp = tempfile.mkstemp(prefix=".job.", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            _replace(tmp, directory / JOB_FILE)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def _replace(src: str, dst: Path, attempts: int = 5) -> None:
    # On Windows a concurrent reader can briefly hold dst open; retry only that case.
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))
