"""U14: the main checkout up to date before an agent reads it.

The Exploradora, the Guía and the Vigía read the main checkout (`Repository root`), never the job
worktree (which is cut from a fresh `origin/<integration_branch>`). A checkout that was never
updated after merges makes them read old code (atta-video #21). `refresh_main` is the one step
that fixes it, shared by the conductor (start of every pass) and `atta queue` (not `--plan`):

    git fetch origin  →  git merge --ff-only origin/<integration_branch>

Never forced, never reset, never stashed, never another branch. The one thing it does remove
(M2 J2) is an UNTRACKED spine file the incoming commits add: `atta/journal/**`,
`atta/memory/lessons/**` or the legacy `atta/memory/lessons.md`. Those are derived files (the
J3 local copy of a journal, a legacy lessons file) and the versioned one that arrives in a PR is
spine-owned, so the copy must not make git refuse the fast-forward. Uncommitted changes do not stop
the attempt: git decides (S2) — a fast-forward that does not touch what the person edited
advances and the edits survive; one that would overwrite them is refused by git and nothing
changes. Outside a git repo or without an `origin` remote there is nothing to refresh (ok, silent).

The outcome is recorded in `<jobs>/.work/fresh.json` ({ok, kind, message, from, to, at}); `atta
next` reads it (`wait_reason`) before it spawns a stage that reads the main checkout. `atta next`
never touches the network: it checks the LOCAL ref `origin/<integration_branch>` (so a job driven
by hand without any refresh still waits when the checkout is behind) and uses the record only for
what the local refs cannot show (a failed fetch, the files git refused to overwrite).

`kind`: skip | same | ahead | updated | fetch | branch | dirty | diverged | failed.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import baseline, gate, project
from .lock import GIT_LOCK_WAIT_S, LockTimeout, git_lock
from .timeutil import to_iso, utcnow

FRESH_FILE = "fresh.json"
WORK_DIR = ".work"          # the conductor's folder inside the jobs dir
MERGE_TIMEOUT_S = 60
ROOT_READERS = ("atta-exploradora", "atta-guia", "atta-vigia")   # agents that read the root


def _git(root, *args: str):
    env = dict(gate._git_env(), GIT_TERMINAL_PROMPT="0", LC_ALL="C", LANG="C")
    try:
        return subprocess.run(["git", "--no-replace-objects", "-C", str(root), *args],
                              capture_output=True, stdin=subprocess.DEVNULL, env=env,
                              timeout=MERGE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None


def _out(proc) -> str:
    return proc.stdout.decode("utf-8", "replace").strip() if proc is not None else ""


def _head(root) -> str:
    proc = _git(root, "rev-parse", "--verify", "-q", "HEAD")
    return _out(proc) if proc is not None and proc.returncode == 0 else ""


def _is_ancestor(root, a: str, b: str) -> bool:
    proc = _git(root, "merge-base", "--is-ancestor", a, b)
    return proc is not None and proc.returncode == 0


def _result(ok: bool, kind: str, message: str = "", **extra) -> dict:
    return {"ok": ok, "kind": kind, "message": message, "at": to_iso(utcnow()), **extra}


def _spine_owned(path: str) -> bool:
    return gate.is_spine_path(path) or path.casefold() == "atta/memory/lessons.md"


MIGRATED_SUFFIX = ".migrated"


def clear_spine_collisions(root, remote: str) -> list[str]:
    """Clear the UNTRACKED spine files that the fast-forward to `remote` would overwrite: files
    the incoming commits ADD, matched by their exact path, under `atta/journal/**`,
    `atta/memory/lessons/**` or the legacy `atta/memory/lessons.md`. Returns the paths handled.

    A J3 journal copy or a lesson file is derived (the spine regenerates it), so it is deleted;
    the legacy `lessons.md` holds lessons that may not be anywhere else, so it is renamed
    `lessons.md.migrated` (never deleted). If the fast-forward then fails for another reason, a
    deleted journal copy stays deleted: acceptable, `atta journal write <job>` regenerates it.
    Tracked or modified files, a local directory sitting at an added path and anything outside
    the spine are never touched: git decides about those."""
    proc = _git(root, "diff", "--name-only", "-z", "--diff-filter=A", "HEAD", remote)
    if proc is None or proc.returncode != 0:
        return []
    added = {p for p in proc.stdout.decode("utf-8", "replace").split("\0")
             if p and _spine_owned(p)}
    if not added:
        return []
    proc = _git(root, "--literal-pathspecs", "ls-files", "--others", "-z", "--", *sorted(added))
    if proc is None or proc.returncode != 0:
        return []
    done = []
    for rel in (p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p):
        if rel not in added:  # a file inside a local directory at an added path: not ours
            continue
        path = Path(root) / rel
        try:
            if rel.casefold() == "atta/memory/lessons.md":
                target, n = path.with_name(path.name + MIGRATED_SUFFIX), 1
                while target.exists():
                    n += 1
                    target = path.with_name(f"{path.name}{MIGRATED_SUFFIX}-{n}")
                os.replace(path, target)
            else:
                path.unlink()
            done.append(rel)
        except OSError:
            pass  # git will refuse and name it
    return done


def _fix_hint(branch: str) -> str:
    return f"git fetch origin && git merge --ff-only origin/{branch}"


def _behind_message(branch: str) -> str:
    return (f"El checkout principal ({branch}) está atrás de origin/{branch}: los agentes que lo "
            f"leen verían código viejo. Pon al día el checkout principal: {_fix_hint(branch)} "
            "(o corre atta queue).")


def _diverged_message(branch: str, detail: str = "") -> str:
    return (f"El checkout principal ({branch}) divergió de origin/{branch}: tiene commits que "
            f"origin no tiene y origin tiene otros que él no.{detail} Atta no fuerza nada: "
            f"revisa tus commits locales (por ejemplo git log origin/{branch}..{branch}) y "
            f"déjalo alineado con origin (rebase o reset a origin/{branch}, tú decides).")


def _refused_files(stderr: str) -> list[str]:
    """The files git lists (indented lines) in «would be overwritten by merge»."""
    return [ln.strip() for ln in stderr.splitlines() if ln[:1] in ("\t", " ") and ln.strip()]


def _branch(root) -> str:
    proc = _git(root, "symbolic-ref", "--short", "-q", "HEAD")
    return _out(proc) if proc is not None and proc.returncode == 0 else ""


def refresh_main(root, cfg, jobs_dir=None) -> dict:
    """`_refresh` plus the HEAD and branch at record time (`at_head`, `at_branch`): a record
    only speaks for the checkout state it was made in."""
    notes: dict = {}
    try:
        result = _refresh(root, cfg, jobs_dir, notes)
        if notes.get("pin_warning"):
            result["pin_warning"] = notes["pin_warning"]
    except LockTimeout as exc:  # another session holds the git lock: report, never raise
        result = _result(False, "failed", f"No pude poner al día el checkout principal: {exc}")
    result["at_head"], result["at_branch"] = _head(root), _branch(root)
    return result


def _refresh(root, cfg, jobs_dir=None, notes: dict | None = None) -> dict:
    """Fetch and fast-forward the main checkout; the result dict (`ok`, `kind`, `message`, and
    `from`/`to` when it moved). Network only through `baseline.fetch_origin` (and the pin's
    `git ls-remote`). Off the integration branch it still fetches and re-pins, then reports
    `branch`."""
    branch = cfg["integration_branch"]
    remote = f"origin/{branch}"
    got = _git(root, "remote", "get-url", "origin")
    if got is None or got.returncode != 0:
        return _result(True, "skip")  # no git repo or no origin: nothing to keep fresh
    problem = gate.main_branch_problem(Path(root), branch)
    # B3: fetch never touches the working tree, so it runs (and re-pins the config sha the Filtro
    # reads) even when the checkout is off the integration branch; the merge below does not.
    why = baseline.fetch_origin(root, jobs_dir=jobs_dir)
    if not why:
        # A8: the sha the Filtro reads its config from. A-6: a failed re-pin is reported (the old
        # pin stays, so the Filtro would judge by stale checks), never ignored.
        pin, pin_why = gate.record_config_pin_detail(
            jobs_dir if jobs_dir is not None else project.jobs_dir(root), Path(root), branch)
        if pin is None and notes is not None:
            notes["pin_warning"] = pin_why or "no pude fijar el commit de origin"
    if problem:
        return _result(False, "branch", problem)
    if why:
        return _result(False, "fetch", (
            f"No pude traer origin ({why}); no sé si el checkout principal ({branch}) está al "
            f"día. Revisa la red y corre atta queue, o corre a mano: {_fix_hint(branch)}"))
    target = baseline.resolve_sha(root, cfg)
    head = _head(root)
    if not target or not head:
        return _result(True, "skip")
    if head == target:
        return _result(True, "same")
    if _is_ancestor(root, head, target):
        with git_lock(jobs_dir if jobs_dir is not None else project.jobs_dir(root),
                      timeout=GIT_LOCK_WAIT_S):  # C7: one git command on the main checkout
            clear_spine_collisions(root, remote)
            proc = _git(root, "merge", "--ff-only", "--no-autostash", "--quiet", remote)
        if proc is not None and proc.returncode == 0:
            now = _head(root)
            return _result(True, "updated", (
                f"checkout principal al día: {head[:7]} → {now[:7]}"), **{"from": head, "to": now})
        err = (proc.stderr.decode("utf-8", "replace") if proc is not None else "")
        files = _refused_files(err)
        if "would be overwritten" in err or "overwritten by merge" in err:
            named = f" ({', '.join(files)})" if files else ""
            return _result(False, "dirty", (
                f"No pude poner al día el checkout principal ({branch}): git se niega porque "
                f"entrarían cambios sobre archivos que editaste sin commit{named}. Haz commit o "
                f"stash de esos cambios, o revierte los archivos, y corre atta queue."))
        tail = err.strip().splitlines()[-1] if err.strip() else "git merge falló"
        return _result(False, "failed", (
            f"No pude poner al día el checkout principal ({branch}): {tail}. Corre a mano: "
            f"{_fix_hint(branch)}"))
    if _is_ancestor(root, target, head):
        return _result(True, "ahead")  # local commits on top of origin: nothing to do
    return _result(False, "diverged", _diverged_message(branch))


def local_problem(root, cfg) -> str | None:
    """Why the main checkout is stale by the LOCAL refs (no network), else None."""
    branch = cfg["integration_branch"]
    target = baseline.resolve_sha(root, cfg)
    if not target:
        return None  # not a repo, or no origin ref: nothing to compare with
    problem = gate.main_branch_problem(Path(root), branch)
    if problem:
        return problem
    head = _head(root)
    if not head or head == target or _is_ancestor(root, target, head):
        return None
    if _is_ancestor(root, head, target):
        return _behind_message(branch)
    return _diverged_message(branch)


# ------------------------------------------------------------------ the record

def record_path(jobs_root) -> Path:
    return Path(jobs_root) / WORK_DIR / FRESH_FILE


def record(jobs_root, result: dict) -> None:
    path = record_path(jobs_root)
    if result["ok"] and result["kind"] != "updated" and not path.exists():
        return  # nothing to say and nothing stale to replace: leave the jobs dir untouched
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    except OSError:
        pass  # best effort: the local-ref check in `wait_reason` does not need it


def read_record(jobs_root) -> dict | None:
    try:
        data = json.loads(record_path(jobs_root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def wait_reason(root, cfg, jobs_root) -> str | None:
    """The reason a stage that reads the main checkout must wait, else None. No network."""
    rec = read_record(jobs_root) or {}
    if ("at_head" in rec and rec["at_head"] != _head(root)) or (
            "at_branch" in rec and rec["at_branch"] != _branch(root)):
        rec = {}  # the checkout changed since the record (a fix, another branch): it is stale
    local = local_problem(root, cfg)
    if local:
        return rec["message"] if rec.get("kind") == "dirty" and rec.get("message") else local
    if rec.get("ok") is False and rec.get("kind") == "fetch":
        return rec.get("message")
    return None


def announce(result: dict, previous: dict | None) -> str | None:
    """The one line worth logging for `result` (None when nothing changed or all is as before):
    an update, or a failure that differs from the previous failure."""
    warn = result.get("pin_warning")
    pin_line = None
    if warn and warn != (previous or {}).get("pin_warning"):
        pin_line = (f"no pude fijar la configuración de origin (el Filtro sigue con el pin "
                    f"anterior): {warn}")
    if result["ok"]:
        line = result["message"] if result["kind"] == "updated" else None
    elif previous and previous.get("ok") is False and previous.get("message") == result["message"]:
        line = None
    else:
        line = f"no pude actualizar el checkout principal: {result['message']}"
    return "; ".join(x for x in (line, pin_line) if x) or None
