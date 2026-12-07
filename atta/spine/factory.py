"""Factory identity (D6, S7): one factory per repository.

`factory_id` is a random 12-hex id, stable per checkout, created once in `<jobs dir>/.factory`
(`atta/jobs/` is gitignored). Atta's comments carry it inside the marker
(`<!-- atta factory=<id> -->`); `foreign()` finds the id of another factory in an issue's comments.
Detection happens after the other factory's first comment: it is not an atomic lock.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

from . import github

FILE = ".factory"
_ID = re.compile(r"\A[0-9a-f]{12}\Z")


def read_id(jobs_root) -> str | None:
    """This checkout's id, or None when none was created yet. Writes nothing."""
    try:
        text = (Path(jobs_root) / FILE).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return None
    return text if _ID.match(text) else None


RECOVERY = ("Si ese id era de esta fábrica (perdiste atta/jobs/.factory), escríbelo en "
            "atta/jobs/.factory y vuelve a intentar.")


def new_id() -> str:
    return secrets.token_hex(6)


def get_id(jobs_root) -> str:
    """This checkout's id, created on first use. Race-safe: the candidate is written to a private
    temp file and published with an exclusive hard link, so only one process wins; everyone then
    re-reads the file and returns what it holds."""
    root = Path(jobs_root)
    found = read_id(root)
    if found:
        return found
    target = root / FILE
    try:
        target.read_text(encoding="utf-8")
    except FileNotFoundError:
        pass
    except ValueError:
        pass  # garbage bytes: a damaged file, replaced below
    except OSError as exc:
        raise RuntimeError(f"No pude leer la identidad de la fábrica en {target} ({exc}); no la "
                           "reemplazo con una nueva. Arregla el archivo o escribe ahí el id de "
                           "esta fábrica.") from exc
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".factory.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    tmp.write_text(new_id() + "\n", encoding="utf-8")
    try:
        try:
            os.link(tmp, target)
        except FileExistsError:
            if read_id(root) is None:  # damaged file: replace it atomically
                os.replace(tmp, target)
        except OSError:  # no hard links on this filesystem: exclusive create instead
            try:
                fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if read_id(root) is None:  # damaged file: replace it atomically
                    os.replace(tmp, target)
            else:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(tmp.read_text(encoding="utf-8"))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    found = read_id(root)
    if found is None:
        # lost a race against the exclusive-create fallback while it was still writing
        import time
        for _ in range(50):
            time.sleep(0.02)
            found = read_id(root)
            if found:
                break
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


def foreign_by_issue(rows, own_id: str | None, **kw) -> dict[str, list[int]]:
    """{other factory id: [issue numbers]} over `gh issue list --json number,comments` rows."""
    out: dict[str, list[int]] = {}
    for row in rows or ():
        other = foreign(row.get("comments"), own_id, **kw) if isinstance(row, dict) else None
        if other and isinstance(row.get("number"), int):
            out.setdefault(other, []).append(row["number"])
    return {k: sorted(v) for k, v in out.items()}
