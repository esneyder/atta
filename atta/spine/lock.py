"""Portable file locks (msvcrt on Windows, fcntl elsewhere): per job, per base branch, git.

C7 lock order, the only one allowed (a lower rank is never taken while holding a higher one):
    1. base lock  `<jobs>/.locks/base-<branch>.lock`  merges, rework and the sync with the base
    2. job lock   `<job_dir>/.lock`                   job.json / events.jsonl writes
    3. git lock   `<jobs>/.locks/git.lock`            fetch / worktree add|remove on the main checkout
    4. heavy slot `<jobs>/.locks/heavy-<i>.lock`      one of `gate.heavy_slots` slots, held only
                                                       around ONE heavy check (S3); a leaf: nothing
                                                       else is taken inside it
The git lock is a leaf: held only around the git command, never while waiting for anything else.
Never hold the base lock while waiting for a person or an LLM. The base and git locks are reentrant per thread
(a flow that already holds the base lock may call a helper that takes it again); job_lock is NOT
reentrant (taking the same job lock twice in a thread waits for itself). Breaking the
order raises LockOrderError (a bug in the caller), never a silent deadlock.
"""

from __future__ import annotations

import errno
import hashlib
import os
import re
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

LOCK_NAME = ".lock"
LOCKS_DIR = ".locks"
GIT_LOCK_NAME = "git.lock"
MAX_NAME = 100   # sanitized branch name cap in the lock file name (plus a hash)
GIT_LOCK_WAIT_S = 60.0

# "Somebody else holds it" (flock: EWOULDBLOCK/EAGAIN; msvcrt: EACCES, EDEADLOCK = 36). Any other
# OSError (I/O error, ENOLCK on a network disk) is a real problem: raise it, do not wait for it.
_BUSY_ERRNOS = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK, 36})

if os.name == "nt":
    import msvcrt

    def _try_lock(fh) -> bool:
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError as exc:
            if exc.errno in _BUSY_ERRNOS:
                return False
            raise

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fh) -> bool:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as exc:
            if exc.errno in _BUSY_ERRNOS:
                return False
            raise

    def _unlock(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class LockTimeout(TimeoutError):
    """The lock is held by someone else."""


class LockBusy(LockTimeout):
    """The base-branch or git lock stayed busy for the whole wait. Not a failure of the job:
    nothing was written and the command can simply be repeated. `flow._guarded` turns it into
    BUSY_EXIT so the conductor waits for the next pass instead of stopping the job."""


BUSY_EXIT = 3   # exit code of `atta merge|handoff|worktree|...` when a base or git lock stayed busy


class LockOrderError(RuntimeError):
    """A lock was requested against the documented order (base → job → git)."""


RANK_BASE, RANK_JOB, RANK_GIT, RANK_HEAVY = 1, 2, 3, 4
_local = threading.local()


def _held() -> list:
    stack = getattr(_local, "stack", None)
    if stack is None:
        stack = _local.stack = []
    return stack


@contextmanager
def _locked(path: Path, rank: int, timeout: float, poll: float, message: str, reentrant: bool,
            timeout_error: type = LockTimeout):
    stack = _held()
    key = os.path.abspath(path)
    if reentrant and any(k == key for _, k in stack):
        yield
        return
    if stack and max(r for r, _ in stack) > rank:
        raise LockOrderError(f"Orden de locks roto: {path.name} (rango {rank}) con un lock de "
                             f"rango {max(r for r, _ in stack)} tomado (orden: base, job, git).")
    fh = open(path, "a+b")
    try:
        deadline = time.monotonic() + timeout
        while not _try_lock(fh):
            if time.monotonic() >= deadline:
                raise timeout_error(message)
            time.sleep(poll)
        stack.append((rank, key))
        try:
            yield
        finally:
            stack.remove((rank, key))
            _unlock(fh)
    finally:
        fh.close()


@contextmanager
def job_lock(job_dir: str | Path, timeout: float = 30.0, poll: float = 0.05):
    """Hold an exclusive lock on `<job_dir>/.lock` for the duration of the block."""
    path = Path(job_dir) / LOCK_NAME
    with _locked(path, RANK_JOB, timeout, poll,
                 f"No se pudo bloquear el job en {Path(job_dir)} (ocupado por otro proceso).",
                 reentrant=False):
        yield


def base_lock_path(jobs_root: str | Path, branch: str) -> Path:
    """`<jobs>/.locks/base-<branch>.lock`; the name is sanitized and, when sanitizing changed it,
    suffixed with a short hash so `feat/x` and `feat_x` never share a lock."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", branch).strip(".") or "base"
    if len(safe) > MAX_NAME:
        safe = safe[:MAX_NAME]
        branch_changed = True
    else:
        branch_changed = safe != branch
    if branch_changed:
        safe += "-" + hashlib.sha1(branch.encode("utf-8")).hexdigest()[:8]
    return Path(jobs_root) / LOCKS_DIR / f"base-{safe}.lock"


@contextmanager
def base_lock(jobs_root: str | Path, branch: str, timeout: float = 300.0, poll: float = 0.05,
              message: str | None = None):
    """One lock per base branch (merges, rework and the sync with the base run one at a time)."""
    path = base_lock_path(jobs_root, branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path, RANK_BASE, timeout, poll, message or (
            f"Otra sesión está mergeando o sincronizando hacia «{branch}» (lock {path}). "
            f"Esperé {timeout:g} s; vuelve a intentarlo cuando termine."), reentrant=True, timeout_error=LockBusy):
        yield


@contextmanager
def git_lock(jobs_root: str | Path, timeout: float = GIT_LOCK_WAIT_S, poll: float = 0.05):
    """Short repo-wide lock around git commands on the main checkout (fetch, worktree add/remove)."""
    path = Path(jobs_root) / LOCKS_DIR / GIT_LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locked(path, RANK_GIT, timeout, poll,
                 f"El checkout principal está ocupado por otra operación de git (lock {path}). "
                 f"Esperé {timeout:g} s; vuelve a intentarlo.", reentrant=True,
                 timeout_error=LockBusy):
        yield


HEAVY_WAIT_S = 3 * 3600.0  # a heavy check ahead of us may take long; then LockBusy (retry later)


@contextmanager
def heavy_slot(jobs_root: str | Path, slots: int, timeout: float = HEAVY_WAIT_S,
               poll: float = 0.2):
    """S3: hold one of `slots` machine-wide slots (`<jobs>/.locks/heavy-<i>.lock`) while a heavy
    check runs, so at most `slots` of them run at once across every job and process. Waits up to
    `timeout` for a free slot, then LockBusy (nothing was run; the command can be repeated)."""
    if isinstance(slots, bool) or not isinstance(slots, int) or slots < 1:
        raise ValueError("heavy_slot: slots debe ser un entero mayor que 0.")
    locks = Path(jobs_root) / LOCKS_DIR
    locks.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            for i in range(slots):
                path = locks / f"heavy-{i}.lock"
                try:
                    stack.enter_context(_locked(path, RANK_HEAVY, 0, poll, "", reentrant=False,
                                                timeout_error=LockBusy))
                except LockBusy:
                    continue
                break
            else:
                if time.monotonic() >= deadline:
                    raise LockBusy(f"Los {slots} huecos de checks pesados siguen ocupados "
                                   f"(locks en {locks}). Esperé {timeout:g} s; vuelve a "
                                   "intentarlo cuando termine otro.")
                time.sleep(poll)
                continue
            break
        yield
