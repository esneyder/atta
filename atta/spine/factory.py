"""Factory identity (D6, S7): one factory per repository.

`factory_id` is a random 12-hex id, stable per checkout, created once in `<jobs dir>/.factory`
(`atta/jobs/` is gitignored). Atta's comments carry it inside the marker
(`<!-- atta factory=<id> -->`); `foreign()` finds the id of another factory in an issue's comments.
Detection happens after the other factory's first comment: it is not an atomic lock.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path

from . import github, lock

FILE = ".factory"
_ID = re.compile(r"\A[0-9a-f]{12}\Z")
_WINDOWS = os.name == "nt"
_RETRY_S = 10.0  # Windows only: how long a transient sharing violation is retried


def read_id(jobs_root) -> str | None:
    """This checkout's id, or None when none was created yet. Writes nothing."""
    try:
        text = (Path(jobs_root) / FILE).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return text if _ID.match(text) else None


def display_path(jobs_root, root=None) -> str:
    """The `.factory` path as the person should type it: relative to the project root (with `/`)
    when the jobs dir is inside it, absolute otherwise."""
    target = Path(jobs_root) / FILE
    if root is not None:
        try:
            return target.resolve().relative_to(Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            pass
    return str(target)


def recovery(jobs_root, root=None) -> str:
    """The hint that follows a «lo tomó otra fábrica» message; names the real file in use."""
    path = display_path(jobs_root, root)
    return (f"Si ese id era de esta fábrica (perdiste {path}), escríbelo en {path} y vuelve a "
            "intentar.")


def unreadable_message(target, exc) -> str:
    return (f"No pude leer la identidad de la fábrica en {target} ({exc}): el archivo existe pero "
            "no se puede leer, y no lo reemplazo con un id nuevo. Arregla los permisos (por "
            "ejemplo `chmod u+r`) o escribe ahí el id de esta fábrica.")


def existing_id(jobs_root, root=None) -> str | None:
    """Like `read_id`, but a `.factory` that exists and cannot be read raises RuntimeError
    instead of looking like «no id». Missing or damaged content is None. Writes nothing."""
    target = Path(jobs_root) / FILE
    try:
        text = target.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except ValueError:
        return None  # garbage bytes: a damaged file
    except OSError as exc:
        raise RuntimeError(unreadable_message(display_path(jobs_root, root), exc)) from exc
    return text if _ID.match(text) else None


def _transient(exc) -> bool:
    """Windows denies opening or replacing a file while another process has it open (a reader of
    `.factory` blocks `os.replace`, a replace blocks readers): PermissionError, or WinError 183 for
    FileExistsError. Never transient on POSIX, where rename over an open file just works."""
    return _WINDOWS and isinstance(exc, (PermissionError, FileExistsError))


def _retrying(fn, *args):
    """`fn(*args)`, retried for a bounded time on a transient Windows sharing violation."""
    deadline = time.monotonic() + _RETRY_S
    while True:
        try:
            return fn(*args)
        except (OSError, RuntimeError) as exc:
            cause = exc if isinstance(exc, OSError) else exc.__cause__
            if not _transient(cause) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


def new_id() -> str:
    return secrets.token_hex(6)


def _id_lock(root: Path):
    """The lock that serialises the replacement of a damaged `.factory`. Its file lives in the
    system temp dir (keyed by the jobs dir), so the jobs dir keeps holding only `.factory`."""
    key = hashlib.sha1(os.path.abspath(root).encode("utf-8")).hexdigest()[:16]
    uid = os.getuid() if hasattr(os, "getuid") else 0
    path = Path(tempfile.gettempdir()) / f"atta-factory-{uid}-{key}.lock"
    return lock._locked(path, lock.RANK_GIT, 30.0, 0.02,
                        f"Otro proceso está creando la identidad de la fábrica (lock {path}).",
                        reentrant=True)


def get_id(jobs_root) -> str:
    """This checkout's id, created on first use. Race-safe: the candidate is written to a private
    temp file and published with an exclusive hard link, so only one process wins. A damaged file
    is replaced under a lock, re-reading it there, so every caller returns the persisted id."""
    root = Path(jobs_root)
    found = read_id(root)
    if found:
        return found
    _retrying(existing_id, root)  # raises when the file exists but cannot be read
    target = root / FILE
    root.mkdir(parents=True, exist_ok=True)
    with _id_lock(root):
        found = _retrying(existing_id, root)  # another process may have fixed it while we waited
        if found:
            return found
        tmp = root / f".factory.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        tmp.write_text(new_id() + "\n", encoding="utf-8")
        try:
            try:
                os.link(tmp, target)
            except FileExistsError:
                _retrying(os.replace, tmp, target)  # damaged (we hold the lock and just re-read it)
            except OSError:  # no hard links on this filesystem: exclusive create instead
                try:
                    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except FileExistsError:
                    _retrying(os.replace, tmp, target)
                else:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(tmp.read_text(encoding="utf-8"))
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        found = _retrying(existing_id, root)
    if found is None:
        raise RuntimeError(f"No pude leer la identidad de la fábrica en {target}.")
    return found


def id_or_warn(jobs_root) -> str | None:
    """`get_id`, but a failure to read or create the id never breaks a flow: warn on stderr and
    return None (the comment is signed with the old marker)."""
    try:
        return get_id(jobs_root)
    except (OSError, RuntimeError) as exc:
        print(f"Aviso: no pude leer el id de la fábrica ({exc}): firmé sin él.", file=sys.stderr)
        return None


def foreign(comments, own_id: str | None, *, operator: str | None = None, check_write=False,
            unverified: list | None = None, cwd=None) -> str | None:
    """The id of another factory in comments that carry Atta's signed marker, or None. Old markers
    without an id, `own_id`, and markers not at the signed position never count. With
    `check_write`, the author must be `operator` or have write access (`github.can_write`); a
    failed lookup counts the marker (fail toward refusing) and appends the login to `unverified`."""
    for c in comments or ():
        found = github.signed_factory_of(c.get("body")) if isinstance(c, dict) else None
        if not found or found == own_id:
            continue
        if check_write:
            login = github.login_of(c.get("author"))
            if login and not github.same_login(login, operator):
                try:
                    if not github.can_write(login, cwd=cwd):
                        continue
                except github.GhError:
                    if unverified is not None:
                        unverified.append(login)
        return found
    return None


def foreign_by_issue(rows, own_id: str | None, *, unverified: list | None = None,
                     **kw) -> dict[str, list[int]]:
    """{other factory id: [issue numbers]} over `gh issue list --json number,comments` rows.
    `unverified` collects the other-factory ids whose marker counted only because the author's
    permission could not be checked."""
    out: dict[str, list[int]] = {}
    for row in rows or ():
        mine: list = []
        other = foreign(row.get("comments"), own_id, unverified=mine, **kw) \
            if isinstance(row, dict) else None
        if other and isinstance(row.get("number"), int):
            out.setdefault(other, []).append(row["number"])
            if mine and unverified is not None and other not in unverified:
                unverified.append(other)
    return {k: sorted(v) for k, v in out.items()}


def scan_queue(proc, own_id: str | None, *, operator: str | None = None, cwd=None):
    """Parse a finished `gh issue list --json number,comments` (`proc`, None when it did not run)
    and look for other factories: `(rows, {other id: [issue numbers]}, unverified ids)`, or None
    when the list could not be read. Shared by `atta doctor` and `atta init` (U21, U22)."""
    try:
        rows = json.loads(proc.stdout) if proc is not None and proc.returncode == 0 else None
    except json.JSONDecodeError:
        rows = None
    if not isinstance(rows, list):
        return None
    unverified: list[str] = []
    found = foreign_by_issue(rows, own_id, operator=operator, check_write=True,
                             unverified=unverified, cwd=cwd)
    return rows, found, unverified
