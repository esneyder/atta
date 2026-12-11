"""H3: is the base already red? Run the project's checks on the base commit before spending rounds.

`check(root, cfg, sha)` runs the very same `atta/checks.json` checks as the Filtro (gate's own
`_run_check`, shells and timeouts) on a clean, temporary, detached worktree of `sha`
(`git worktree add --detach`), so the job's worktree is never touched. The worktree is removed at
the end (`git worktree remove --force` + prune; if Windows keeps a file open the leftover is
cleaned the next time that sha runs, under the same lock).

The result is cached by sha in `<jobs>/.baseline/<sha>.json` (atta/jobs is gitignored): a second
call with the same sha runs nothing. Two processes asking for the same sha serialize on
`<jobs>/.baseline/<sha>/.lock` (lock.job_lock) and the second one reads the first one's result.
A red base is retried once (flaky tests): a pass on the retry is a pass with `attempts: 2` and
`flaky` (the checks that failed on an earlier attempt and passed on the last; also in the event).
A configuration problem (no checks, missing command or shell, wrong branch) is not a red base:
the result is `config`, it is never cached and the next call tries again.

Result: {sha, result: pass|fail|config, failed_check, exit_code, timed_out, tail, duration_s,
attempts, ts, checks, artifacts (S2: untracked files the checks left in the temporary worktree,
a warning in `atta queue`/`start`/`doctor`, never a failure), problems (config only), cached (True when read from the cache)}.
`checks` ({name: "pass"|"fail"}, U8) is the per-check outcome of the last attempt, in run order;
S1: every check runs, a red one does not stop the next (a cache from an older Atta may lack some).
`tests` ({check: [failing test ids]}, S1) comes from the `junit` file of the checks that declare it,
the union over attempts. A cache file written by an older Atta has no `checks`:
`failing_checks` treats it as unknown; `failing_tests` gives {} for it.
Every run appends an event `{"ts", "event": "baseline", "sha", "result", "duration_s",
"attempts"}` to `<jobs>/.baseline/events.jsonl`; `atta start` also copies it to the job's
events.jsonl and keeps `baseline` ({sha, result, failed_check}) in job.json.

Config `gate.baseline`: `off` (nothing runs), `warn` (default: warn, never stop) or `enforce`
(`atta queue` and `atta start` do not begin new jobs on a red base; jobs in progress go on).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import gate, project
from .events import append_event, read_events
from .lock import BUSY_EXIT, GIT_LOCK_WAIT_S, LockBusy, LockTimeout, git_lock, job_lock
from .store import _replace
from .timeutil import to_iso, utcnow

MODES = ("off", "warn", "enforce")
DEFAULT_MODE = "warn"
BASELINE_DIR = ".baseline"
EVENT = "baseline"
LOCK_TIMEOUT_S = 3600.0  # another process may be running a long suite on the same sha
FETCH_TIMEOUT_S = 30
MARKER_FRESH_S = 30  # a `.running` marker younger than this means a background run was just spawned
TAIL_CHARS = 4000
PASS, FAIL, CONFIG = "pass", "fail", "config"
PENDING, BUSY = "pending", "busy"  # not results: the check is running elsewhere
ATTEMPTS = 2


def mode_of(cfg: dict | None) -> str:
    value = ((cfg or {}).get("gate") or {}).get("baseline", DEFAULT_MODE)
    return value if value in MODES else DEFAULT_MODE


def base_dir(root, jobs_dir=None) -> Path:
    return Path(jobs_dir if jobs_dir is not None else project.jobs_dir(root)) / BASELINE_DIR


# ---------------------------------------------------------------- the cache

def _cache_path(base: Path, sha: str) -> Path:
    return base / f"{sha}.json"


def read_cache(base: Path, sha: str) -> dict | None:
    try:
        data = json.loads(_cache_path(base, sha).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("result") in (PASS, FAIL) else None


def _write_cache(base: Path, sha: str, result: dict) -> None:
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / f".{sha}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                   newline="\n")
    _replace(str(tmp), _cache_path(base, sha))


def failing_checks(root, cfg: dict, sha: str | None, *, jobs_dir=None) -> list[str] | None:
    """U8: the names of the checks that failed on the cached baseline of `sha`, or None when
    that is unknown: `gate.baseline` off, no `sha`, nothing cached, or a cache file from an
    older Atta without per-check results. [] is a known base where no check failed."""
    if not sha or mode_of(cfg) == "off":
        return None
    cached = read_cache(base_dir(root, jobs_dir), sha)
    outcome = cached.get("checks") if cached else None
    if not isinstance(outcome, dict):
        return None
    return [name for name, state in outcome.items() if state == FAIL]


def failing_tests(root, cfg: dict, sha: str | None, *, jobs_dir=None) -> dict | None:
    """S1: {check: [ids of the tests that failed on the base]} for the checks with a `junit`
    file, or None when the base is unknown (see `failing_checks`). A cache from an older Atta, or
    checks without `junit`, give {}: only the check as a whole can be compared."""
    if not sha or mode_of(cfg) == "off":
        return None
    cached = read_cache(base_dir(root, jobs_dir), sha)
    if cached is None:
        return None
    tests = cached.get("tests")
    return {k: list(v) for k, v in tests.items() if isinstance(v, list)} \
        if isinstance(tests, dict) else {}


def clear(root, sha: str, *, jobs_dir=None) -> bool:
    """Forget the cached result of `sha`; True when there was one."""
    try:
        _cache_path(base_dir(root, jobs_dir), sha).unlink()
    except FileNotFoundError:
        return False
    return True


# ---------------------------------------------------------------- git helpers

def _git_locked(root, jobs_dir=None):
    """C7: the short repo-wide lock around one git command on the main checkout."""
    return git_lock(jobs_dir if jobs_dir is not None else project.jobs_dir(root),
                    timeout=GIT_LOCK_WAIT_S)


def fetch_origin(root, jobs_dir=None) -> str | None:
    """Best-effort `git fetch origin` (FETCH_TIMEOUT_S); None on success, else why it failed.
    Fetches: `atta baseline --refresh`, `atta queue` and the conductor pass (through
    `fresh.refresh_main`); `atta start` and `atta next` use the local ref. A8: the callers that fetch then pin `origin/<branch>` with
    `pin_config_ref` (the commit the Filtro reads its configuration from, taken from
    `git ls-remote origin`). A plain `git fetch origin` by hand does NOT refresh that pin."""
    try:
        with _git_locked(root, jobs_dir):
            proc = subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin"],
                                  capture_output=True, stdin=subprocess.DEVNULL,
                                  timeout=FETCH_TIMEOUT_S,
                                  env=dict(gate._git_env(), LC_ALL="C", LANG="C"))
    except LockTimeout:
        return (f"otra operación de git tiene el checkout principal ocupado (esperé "
                f"{GIT_LOCK_WAIT_S:g} s)")
    except subprocess.TimeoutExpired:
        return f"pasaron {FETCH_TIMEOUT_S} s"
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc)
    if proc.returncode != 0:
        lines = [ln.strip() for ln in proc.stderr.decode("utf-8", "replace").splitlines()
                 if ln.strip()]
        first = next((ln for ln in lines if ln.startswith(("fatal:", "error:"))), None)
        return first or (lines[0] if lines else "git fetch falló")
    return None


def pin_config_ref(root, cfg: dict, jobs_dir=None) -> str | None:
    """A8: after a successful `fetch_origin`, remember the sha `git ls-remote origin` reports for
    `<integration>` (its object fetched when missing); the Filtro reads `checks.json` and the
    rules from that sha, not from the shared local ref by name. None when it could not be fixed."""
    return gate.record_config_pin(jobs_dir if jobs_dir is not None else project.jobs_dir(root),
                                  Path(root), cfg["integration_branch"])


def resolve_sha(root, cfg: dict) -> str | None:
    """The commit of the local ref `origin/<integration_branch>`, or None when it does not
    exist. Never fetches."""
    try:
        proc = gate._git_run(Path(root), "rev-parse", "--verify", "--quiet",
                             f"origin/{cfg['integration_branch']}^{{commit}}")
    except gate.GateError:
        return None
    sha = gate._sha(proc.stdout)
    return sha if proc.returncode == 0 and sha else None


def _remove_worktree(root: Path, path: Path, jobs_dir=None) -> None:
    try:
        with _git_locked(root, jobs_dir):
            gate._git_run(root, "worktree", "remove", "--force", str(path))
    except (gate.GateError, LockTimeout):
        pass
    for attempt in range(3):
        if not path.exists():
            break
        shutil.rmtree(path, ignore_errors=True)
        if path.exists() and attempt < 2:
            time.sleep(0.3)  # Windows: a process may still hold a file open
    try:
        with _git_locked(root, jobs_dir):
            gate._git_run(root, "worktree", "prune")
    except (gate.GateError, LockTimeout):
        pass


def sweep_orphans(root: Path, base: Path) -> None:
    """B1: remove every `wt-*` worktree under `base` whose per-sha lock is not held (what a
    killed run, or Windows keeping a file open, left behind), whatever its sha."""
    try:
        entries = sorted(p for p in base.iterdir() if p.is_dir())
    except OSError:
        return
    for wt in (p for p in entries if p.name.startswith("wt-")):
        suffix = wt.name[3:]
        locks = [d for d in entries if not d.name.startswith("wt-") and d.name.startswith(suffix)]
        try:
            with ExitStack() as stack:
                for d in locks:
                    stack.enter_context(job_lock(d, timeout=0))
                _remove_worktree(root, wt, base.parent)
        except LockTimeout:
            continue  # a run on that sha is alive: not an orphan
        except OSError:
            continue


@contextmanager
def _clean_worktree(root: Path, base: Path, sha: str, jobs_dir=None):
    """A detached worktree of `sha`, removed on exit (also when the checks raise)."""
    path = base / f"wt-{sha[:12]}"
    base.mkdir(parents=True, exist_ok=True)
    if path.exists():  # an orphan of an earlier run (Windows kept a file open)
        _remove_worktree(root, path, jobs_dir)
    with _git_locked(root, jobs_dir):
        gate._git_run(root, "worktree", "prune")
        proc = gate._git_run(root, "worktree", "add", "--detach", str(path), sha)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise gate.GateError(f"No pude crear el worktree temporal de {sha[:7]}: {err}")
    try:
        yield path
    finally:
        _remove_worktree(root, path, jobs_dir)


# ---------------------------------------------------------------- running

def _tail(text: str) -> str:
    tail = gate._tail(text)
    return tail[-TAIL_CHARS:]


def _attempt(spec: dict, worktree: Path, cfg: dict | None = None, jobs_dir=None, *,
             fail_fast: bool = False) -> tuple[dict | None, dict, dict]:
    """Run EVERY check in order on `worktree` (S1: a red check does not hide the ones after it;
    `fail_fast` stops at the first red one, for callers that only ask «does everything pass?»):
    (None or the first failure, {name: pass|fail}, {name: failing test ids} of the red checks
    that wrote a readable JUnit file)."""
    outcome: dict = {}
    tests: dict = {}
    failure = None
    for chk in spec["checks"]:
        run = gate.run_check_limited(chk, worktree, slots=gate.heavy_slots(cfg),
                                     jobs_root=jobs_dir)
        outcome[run.name] = PASS if run.ok else FAIL
        if not run.ok:
            if run.failed_tests is not None:
                tests[run.name] = run.failed_tests
            if failure is None:
                failure = {"failed_check": run.name, "exit_code": run.exit_code,
                           "timed_out": run.timed_out, "tail": _tail(run.output)}
            if fail_fast:
                break
    return failure, outcome, tests


# ---------------------------------------------------------------- bugfix starts red (S4)

TEST_DIRS = ("tests", "test", "__tests__")
TEST_NAMES = (r"test_.*\.py", r".*_test\.py", r".*_test\.go", r".*\.(test|spec)\.[^.]+",
              r".*_(test|spec)\.rb", r".*(Test|Tests)\.(java|kt|cs)")
_TEST_NAME = re.compile("|".join(f"(?:{n})" for n in TEST_NAMES))


def is_test_file(path: str) -> bool:
    """True for the generic test-file names of several languages (test_*.py, *_test.go,
    *.test.js, *.spec.ts, *Test.java, ...) and any file under tests/, test/ or __tests__/."""
    parts = path.replace("\\", "/").split("/")
    return bool(_TEST_NAME.fullmatch(parts[-1])) or any(d in TEST_DIRS for d in parts[:-1])


def job_test_files(entries) -> list[str]:
    """The test files a diff adds or changes (`gate.changed_entries` entries; deletions and the
    old side of a rename do not count), sorted."""
    return sorted({paths[-1] for letter, paths in entries
                   if letter[:1] != "D" and is_test_file(paths[-1])})


def _overlay(wt: Path, job_worktree: Path, files: list[str]) -> None:
    """Lay `files` (regular files of `job_worktree`) over the worktree `wt`."""
    for rel in files:
        src = Path(job_worktree) / rel
        if src.is_symlink() or not src.is_file():
            continue  # only regular files are laid over (a symlink or gitlink is not a test)
        dest = wt / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)  # keeps the exec bit of a test script


def passes_on_base(root: Path, spec: dict, base_sha: str, job_worktree: Path,
                   files: list[str], jobs_dir=None, cfg: dict | None = None) -> bool:
    """True when every check of `spec` passes on a temporary detached worktree of `base_sha`
    with `files` (taken from `job_worktree`) laid over it. The worktree is always removed.
    A6: with `cfg` (`gate.heavy_slots`) the heavy checks queue for a slot like in the Filtro. No
    lock is held while one waits: `_clean_worktree` takes the git lock only to create the
    worktree, and the slot is a leaf held around one check."""
    scratch = Path(tempfile.mkdtemp(prefix="atta-bugfix-red-"))
    try:
        with _clean_worktree(Path(root), scratch, base_sha, jobs_dir) as wt:
            _overlay(wt, job_worktree, files)
            failure, _, _ = _attempt(
                spec, wt, cfg, jobs_dir if jobs_dir is not None else project.jobs_dir(root),
                fail_fast=True)
            return failure is None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------- RED against the base (P1)

RED_BASE_DIR = ".red-base"
RED, GREEN_ON_BASE = "red", "green_on_base"
ENV_FILES, ENV_LIST = "ATTA_TEST_FILES", "ATTA_TEST_FILES_LIST"


def new_test_files(entries, pure_renames=()) -> list[str]:
    """The test files P1 asks to fail on the base: `job_test_files` minus pure renames (R100: the
    same content under another name proves nothing; `pure_renames` are their new paths, see
    `gate.pure_renames`), sorted."""
    return [f for f in job_test_files([e for e in entries if e[0] != "R100"])
            if f not in set(pure_renames)]


def _red_key(base_sha: str, spec: dict, job_worktree: Path, files: list[str],
             failing: list[str]) -> str:
    """Cache key: the base sha, the contents of the overlaid files and the red configuration (the
    `red` commands, or the checks plus the base-red ones the fallback subtracts)."""
    blobs = []
    for rel in files:
        src = Path(job_worktree) / rel
        if not src.is_symlink() and src.is_file():
            blobs.append([rel, hashlib.sha256(src.read_bytes()).hexdigest()])
    reds = [c["red"] for c in spec["checks"] if c.get("red")]
    conf = reds or {"checks": [[c["name"], c["run"], c["shell"], c["timeout_s"]]
                               for c in spec["checks"]], "failing": sorted(failing)}
    blob = json.dumps([base_sha, blobs, conf], sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _red_cache(root, jobs_dir) -> Path:
    return Path(jobs_dir if jobs_dir is not None else project.jobs_dir(root)) / RED_BASE_DIR


def _run_red(spec: dict, wt: Path, env: dict, failing: list[str]) -> str:
    """RED when a red command exits nonzero (or, without any, a check that was green on the base
    fails with the tests laid over it); SKIPPED when nothing could run; else GREEN_ON_BASE. A
    check that cannot launch (a config failure) is neither."""
    reds = [c["red"] for c in spec["checks"] if c.get("red")]
    eligible = reds or [c for c in spec["checks"] if c["name"] not in failing]
    if not eligible:  # every check is red on the base: nothing can tell (a job repairing it)
        return "skipped"
    unrun = False
    for cmd in eligible:
        try:
            run = gate._run_check(cmd, wt, env if reds else None)
        except gate.GateError:
            unrun = True
            continue
        if not run.ok:
            return RED
    return "skipped" if unrun else GREEN_ON_BASE


def red_on_base(root, cfg: dict, spec: dict, base_sha: str, job_worktree: Path,
                files: list[str], jobs_dir=None) -> str:
    """P1: `red`, `green_on_base` or `skipped` for the job's test `files` on `base_sha`: the
    `red` commands of checks.json get the files in ATTA_TEST_FILES (newline separated) and
    ATTA_TEST_FILES_LIST (a UTF-8 file, one path per line, outside the worktree); a nonzero exit
    is red. With none, every check runs on the overlaid base and one that the cached baseline
    had green must fail. Cached by (base sha, contents of the files, red configuration) in
    `<jobs>/.red-base/`; `skipped` is never cached."""
    failing = failing_checks(root, cfg, base_sha, jobs_dir=jobs_dir) or []
    key = _red_key(base_sha, spec, job_worktree, files, failing)
    path = _red_cache(root, jobs_dir) / f"{key}.json"
    try:
        cached = json.loads(path.read_text(encoding="utf-8")).get("result")
        if cached in (RED, GREEN_ON_BASE):
            return cached
    except (OSError, ValueError, AttributeError):
        pass
    scratch = Path(tempfile.mkdtemp(prefix="atta-red-base-"))
    try:
        listing = scratch / "test-files.txt"
        listing.write_text("".join(f"{f}\n" for f in files), encoding="utf-8", newline="\n")
        env = {ENV_FILES: "\n".join(files), ENV_LIST: str(listing)}
        with _clean_worktree(Path(root), scratch, base_sha, jobs_dir) as wt:
            _overlay(wt, job_worktree, files)
            result = _run_red(spec, wt, env, failing)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if result != "skipped":
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{key}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"result": result, "base_sha": base_sha,
                                       "files": files, "ts": to_iso(utcnow())}) + "\n",
                           encoding="utf-8", newline="\n")
            _replace(str(tmp), path)
        except OSError:
            pass  # a cache that cannot be written only costs a rerun
    return result


def _event(sha: str, result: dict) -> dict:
    return {"ts": result["ts"], "event": EVENT, "sha": sha, "result": result["result"],
            "duration_s": result["duration_s"], "attempts": result["attempts"],
            **({"flaky": result["flaky"]} if result.get("flaky") else {})}


def _config_result(base: Path, sha: str, problems: list[str]) -> dict:
    """A `config` result (never cached). Its event is appended once per sha and problem."""
    result = {"sha": sha, "result": CONFIG, "kind": gate.KIND_CONFIG, "problems": problems,
              "failed_check": None, "tail": "", "duration_s": 0, "attempts": 0,
              "ts": to_iso(utcnow())}
    try:
        seen = any(e.get("sha") == sha and e.get("result") == CONFIG
                   and e.get("problem") == problems[0] for e in read_events(base))
    except (OSError, ValueError):
        seen = False
    if not seen:
        append_event(_ensure(base), {**_event(sha, result), "problem": problems[0]})
    return result


def check(root, cfg: dict, sha: str, *, jobs_dir=None, refresh: bool = False) -> dict:
    """The baseline result of `sha`: from the cache, or by running the project's checks on a
    clean temporary worktree (see the module docstring). `refresh` forgets the cache first."""
    root = Path(root)
    base = base_dir(root, jobs_dir)
    if refresh:
        clear(root, sha, jobs_dir=jobs_dir)
    cached = read_cache(base, sha)
    if cached is not None:
        return {**cached, "cached": True}
    problems = gate.config_problems(root, cfg, base.parent)
    if problems:
        return _config_result(base, sha, problems)
    sweep_orphans(root, base)
    lock_dir = _ensure(base / sha)
    with job_lock(lock_dir, timeout=LOCK_TIMEOUT_S):
        cached = read_cache(base, sha)  # another process may have finished meanwhile
        if cached is not None:
            return {**cached, "cached": True}
        try:
            spec = gate.load_checks(root, (cfg or {}).get("integration_branch") or "develop",
                                   base.parent)
            start = time.monotonic()
            failure, attempts, outcome = None, 0, {}
            red_before: set = set()  # checks red on any attempt
            tests: dict = {}  # failing ids over all attempts: a flaky base test is not the job's
            with _clean_worktree(root, base, sha, base.parent) as worktree:
                for attempts in range(1, ATTEMPTS + 1):
                    failure, outcome, found = _attempt(spec, worktree, cfg, base.parent)
                    red_before |= {n for n, state in outcome.items() if state == FAIL}
                    for name, ids in found.items():
                        tests[name] = sorted(set(tests.get(name, ())) | set(ids))
                    if failure is None:
                        break
                artifacts = gate.untracked_paths(worktree)  # S2: what the checks left behind
        except gate.GateError as exc:
            return _config_result(base, sha, [str(exc)])
        result = {"sha": sha, "result": FAIL if failure else PASS,
                  "failed_check": failure["failed_check"] if failure else None,
                  "exit_code": failure["exit_code"] if failure else 0,
                  "timed_out": failure["timed_out"] if failure else False,
                  "tail": failure["tail"] if failure else "",
                  "duration_s": round(time.monotonic() - start, 3), "attempts": attempts,
                  "ts": to_iso(utcnow()), "checks": outcome,
                  # S1: checks red on an earlier attempt and green on the last one (a flaky
                  # base is never silently green) and the failing test ids of `junit` checks
                  "flaky": [n for n in outcome if n in red_before and outcome[n] == PASS],
                  "tests": tests, "artifacts": artifacts}
        _write_cache(base, sha, result)
        append_event(base, _event(sha, result))
        return result


def _ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _running(base: Path, sha: str) -> bool:
    """True when a run for `sha` is alive or was spawned a moment ago (no second one then)."""
    try:
        if time.time() - (base / f"{sha}.running").stat().st_mtime < MARKER_FRESH_S:
            return True
    except OSError:
        pass
    if (base / sha).is_dir():
        try:
            with job_lock(base / sha, timeout=0):
                return False
        except LockTimeout:
            return True
    return False


WINDOWS_FLAGS = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                 | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


def _claim_marker(marker: Path) -> bool:
    """Create `marker` atomically (O_EXCL); a stale one (older than MARKER_FRESH_S) is taken
    over. False when another call just claimed it: it spawns, this one does not."""
    for _ in range(2):
        try:
            fd = os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - marker.stat().st_mtime < MARKER_FRESH_S:
                    return False
                marker.unlink()
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{os.getpid()}\n")
        return True
    return False


def spawn_background(root, cfg: dict, sha: str, *, jobs_dir=None):
    """Start the baseline of `sha` in a detached process (new session; on Windows a new
    process group, detached and without a console) so queue and start never wait for the
    checks. Its output goes to `<jobs>/.baseline/<sha>.log`; a `<sha>.running` marker, created
    atomically, covers the instant before it takes the lock and makes concurrent calls spawn
    once. If the spawn fails nothing is lost: the next call tries again.

    The child is made importable with `-c` (the package root goes into its sys.path), never
    through PYTHONPATH: the project's checks must see exactly the environment of the caller."""
    base = _ensure(base_dir(root, jobs_dir))
    marker = base / f"{sha}.running"
    if not _claim_marker(marker):
        return
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = WINDOWS_FLAGS
    else:
        kwargs["start_new_session"] = True
    package_root = str(Path(__file__).resolve().parents[2])
    boot = (f"import sys; sys.path.insert(0, {package_root!r}); "
            "from atta.spine import baseline; sys.exit(baseline.main())")
    # -I: the project root (the child's cwd) must not shadow the stdlib or atta; the checks still
    # get the caller's environment, because the child passes os.environ through unchanged.
    argv = [sys.executable, "-I", "-c", boot, "--root", str(root), "--sha", sha, "--base", str(base)]
    try:
        with open(base / f"{sha}.log", "ab") as log:
            return subprocess.Popen(argv, cwd=str(root), stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, **kwargs)
    except OSError:
        marker.unlink(missing_ok=True)
    return None  # nothing was started (another run holds the marker, or the spawn failed)


def ensure(root, cfg: dict, *, jobs_dir=None, refresh: bool = False) -> tuple[str, dict] | None:
    """(sha, result) of the local `origin/<integration>`, or None when `gate.baseline` is off or
    there is no such ref.

    `warn` never waits: the cache, or `{"result": "pending"}` after starting a detached run
    (unless one is already running). `enforce` (and `refresh`) wait for the checks and may
    raise LockTimeout when another process keeps running them."""
    mode = mode_of(cfg)
    if mode == "off":
        return None
    sha = resolve_sha(root, cfg)
    if sha is None:
        return None
    if mode == "warn" and not refresh:
        base = base_dir(root, jobs_dir)
        cached = read_cache(base, sha)
        if cached is not None:
            return sha, {**cached, "cached": True}
        problems = gate.config_problems(Path(root), cfg, jobs_dir)
        if problems:  # cheap: nothing runs, so say it now
            return sha, _config_result(base, sha, problems)
        if not _running(base, sha):
            spawn_background(root, cfg, sha, jobs_dir=jobs_dir)
        return sha, {"sha": sha, "result": PENDING}
    return sha, check(root, cfg, sha, jobs_dir=jobs_dir, refresh=refresh)


def main(argv: list[str] | None = None) -> int:
    """Entry of the detached run: compute and cache the baseline of one sha."""
    import argparse
    import traceback
    p = argparse.ArgumentParser(prog="python -m atta.spine.baseline")
    p.add_argument("--root", required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--base", required=True)
    args = p.parse_args(argv)
    base = Path(args.base)
    code = 0
    try:
        cfg = project.load_config(args.root)
        result = check(args.root, cfg, args.sha, jobs_dir=base.parent)
        print(f"{result['ts']} base {args.sha[:7]}: {result['result']}"
              f" (intentos {result['attempts']}, {result['duration_s']} s)", flush=True)
    except BaseException:  # the log is the only place to say it
        traceback.print_exc()
        code = 1
    finally:
        (base / f"{args.sha}.running").unlink(missing_ok=True)
    return code


# ---------------------------------------------------------------- messages (Atta's voice)

def _what_failed(result: dict) -> str:
    name = result.get("failed_check") or "los checks"
    if result.get("timed_out"):
        return f"`{name}` superó el tiempo límite"
    return f"falla `{name}`" + (f" (exit {result['exit_code']})"
                                if result.get("exit_code") is not None else "")


def _where(cfg: dict, sha: str) -> str:
    return f"origin/{cfg['integration_branch']} ({sha[:7]})"


def red_text(cfg: dict, sha: str, result: dict) -> str:
    return f"la base {_where(cfg, sha)} está en rojo: {_what_failed(result)}"


def artifacts_text(result: dict) -> str | None:
    """S2: «Los checks dejan archivos sin seguimiento: …», None when they left none (or the
    cache file is from an older Atta, without `artifacts`)."""
    raw = result.get("artifacts")
    paths = [p for p in raw if isinstance(p, str)] if isinstance(raw, list) else []
    if not paths:
        return None
    shown = ", ".join(f"`{p}`" for p in paths[:5]) + (", …" if len(paths) > 5 else "")
    return f"Los checks dejan archivos sin seguimiento: {shown}. Agrégalos al .gitignore."


def warning(cfg: dict, sha: str, result: dict) -> str | None:
    """The «Aviso:» line for a result in `warn` mode (also used by enforce for config), or None.
    A result whose checks left untracked files (S2) warns too; it is never a failure."""
    extra = artifacts_text(result) if result["result"] in (PASS, FAIL) else None
    if result["result"] == FAIL:
        return (f"Aviso: {red_text(cfg, sha, result)}. El job sigue, pero sus rondas pueden "
                "gastarse en un fallo que no es suyo." + (f" {extra}" if extra else ""))
    if result["result"] == PASS and extra:
        return f"Aviso: {extra}"
    if result["result"] == CONFIG:
        problem = (result.get("problems") or ["configuración incompleta"])[0]
        return (f"Aviso: no pude chequear la base {_where(cfg, sha)}: {problem} "
                "(esto no cuenta como base en rojo).")
    return None


def busy_text(cfg: dict, sha: str) -> str:
    return f"el chequeo de la base {_where(cfg, sha)} sigue corriendo en otro proceso"


def busy_refusal(cfg: dict, sha: str) -> str:
    return (f"{busy_text(cfg, sha)}. Con gate.baseline en enforce Atta no empieza jobs nuevos "
            "hasta tener el resultado; intenta de nuevo en unos minutos.")


def refusal(cfg: dict, sha: str, result: dict) -> str:
    """Why `enforce` does not start a new job on a red base, and how to go on."""
    return (f"{red_text(cfg, sha, result)}. Con gate.baseline en enforce Atta no empieza jobs "
            f"nuevos sobre ella; los que ya están en curso siguen. Deja {cfg['integration_branch']} "
            "en verde y corre `atta baseline --refresh` (o espera un commit nuevo).")


def summary(sha: str, result: dict) -> dict:
    return {"sha": sha, "result": result["result"], "failed_check": result.get("failed_check")}


def record_job(jobs, jid: str, sha: str, result: dict) -> None:
    """Event `baseline` in the job's events.jsonl and `baseline` in job.json, once: a job that
    already has its record (a concurrent backfill got there first) is left alone."""
    event = {**_event(sha, {**result, "ts": to_iso(utcnow())}), "job": jid}
    event["cached"] = bool(result.get("cached"))
    with job_lock(jobs.job_dir(jid)):
        job = jobs.load(jid)
        if "baseline" in job:
            return
        append_event(jobs.job_dir(jid), event)
        job["base_sha"] = sha
        job["baseline"] = summary(sha, result)
        jobs.save(job)


def record_base(jobs, jid: str, sha: str) -> None:
    """Remember the base sha a job started from (even when its result is still pending)."""
    with job_lock(jobs.job_dir(jid)):
        job = jobs.load(jid)
        job["base_sha"] = sha
        jobs.save(job)


def backfill(jobs, *, jobs_dir=None) -> None:
    """B2: a job started while the background result was pending has `base_sha` and no
    `baseline`. Once the cache has that sha, record it in the job (job.json and one event), for
    every job not yet merged or rejected. Idempotent, and cheap when there is nothing to do."""
    from . import machine
    base = base_dir(None, jobs.root if jobs_dir is None else jobs_dir)
    for jid in jobs.list_ids():
        try:
            job = jobs.load(jid)
        except Exception:  # a damaged job is somebody else's problem here
            continue
        sha = job.get("base_sha")
        if not sha or "baseline" in job or job.get("stage") in machine.TERMINAL:
            continue
        cached = read_cache(base, sha)
        if cached is not None:
            try:
                record_job(jobs, jid, sha, {**cached, "cached": True})
            except (LockTimeout, OSError):
                continue  # another process holds the job; the next queue/status records it


# ---------------------------------------------------------------- doctor and CLI

def describe(root, cfg: dict, *, jobs_dir=None) -> tuple[str, str]:
    """("ok"|"warn", text) for `atta doctor`: the mode and the cached result of the current
    origin/<integration> sha. Never runs the checks and never touches the network."""
    mode = mode_of(cfg)
    if mode == "off":
        return "ok", "gate.baseline: off (Atta no chequea la base antes de trabajar)"
    where = f"origin/{cfg['integration_branch']}"
    sha = resolve_sha(root, cfg)
    cached = read_cache(base_dir(root, jobs_dir), sha) if sha else None
    head = f"gate.baseline: {mode}"
    if sha is None:
        return "ok", f"{head} (sin {where} local: aún no hay base que chequear)"
    if cached is None:
        return "ok", f"{head} ({where} {sha[:7]} sin chequear; corre atta baseline)"
    if cached["result"] == PASS:
        extra = artifacts_text(cached)
        if extra:
            return "warn", f"{head} ({where} {sha[:7]} en verde). {extra}"
        return "ok", f"{head} ({where} {sha[:7]} en verde)"
    return "warn", f"{head} ({where} {sha[:7]} en rojo: {_what_failed(cached)})"


def _verdict_line(cfg: dict, sha: str, result: dict) -> str:
    where = _where(cfg, sha)
    if result["result"] == PASS:
        extra = " (pasó al reintento: puede haber tests inestables)" if result["attempts"] > 1 \
            else ""
        return (f"La base {where} está en verde: los checks pasaron en {result['duration_s']:g} s"
                f"{extra}.")
    return f"La base {where} está en rojo: {_what_failed(result)} ({result['attempts']} intentos)."


def cmd_baseline(args, cfg, jobs) -> int:
    """`atta baseline [--refresh | --clear]`: the cached result for the current base."""
    if mode_of(cfg) == "off":
        print("gate.baseline está en off: Atta no chequea la base antes de trabajar.")
        return 0
    jobs_dir = jobs.root
    if args.refresh:
        problem = fetch_origin(args.root, jobs_dir=jobs_dir)
        if not problem and pin_config_ref(args.root, cfg, jobs_dir) is None:
            print("Aviso: traje origin pero no pude fijar la configuración del Filtro "
                  f"(git ls-remote origin refs/heads/{cfg['integration_branch']}); si el pin "
                  "anterior sigue ahí, el Filtro lo usa.", file=sys.stderr)
        if problem:
            print(f"Aviso: no pude hacer fetch de origin ({problem}); uso la referencia "
                  f"origin/{cfg['integration_branch']} que ya tenía.", file=sys.stderr)
    sha = resolve_sha(args.root, cfg)
    if sha is None:
        print(f"No encontré origin/{cfg['integration_branch']}: no hay base que chequear.",
              file=sys.stderr)
        return 2
    if args.clear:
        gone = clear(args.root, sha, jobs_dir=jobs_dir)
        print(f"Olvidé el resultado de la base {_where(cfg, sha)}: el próximo job la vuelve a "
              "chequear." if gone else
              f"La base {_where(cfg, sha)} no tenía resultado guardado.")
        return 0
    if args.refresh:
        busy = (f"El chequeo de la base {_where(cfg, sha)} ya está corriendo; espera a que "
                "termine y mira el resultado con `atta baseline`.")
        if _running(base_dir(args.root, jobs_dir), sha):
            print(busy, file=sys.stderr)
            return 2
        try:
            result = check(args.root, cfg, sha, jobs_dir=jobs_dir, refresh=True)
        except LockBusy as exc:  # the git lock, not the baseline lock: retry later
            print(str(exc), file=sys.stderr)
            return BUSY_EXIT
        except LockTimeout:
            print(busy, file=sys.stderr)
            return 2
    else:
        result = read_cache(base_dir(args.root, jobs_dir), sha)
        if result is None:
            print(f"La base {_where(cfg, sha)} aún no se chequeó; "
                  "corre `atta baseline --refresh`.")
            return 0
    if result["result"] == CONFIG:
        print(warning(cfg, sha, result), file=sys.stderr)
        return 2
    print(_verdict_line(cfg, sha, result))
    if artifacts_text(result):
        print(artifacts_text(result), file=sys.stderr)
    if result["result"] == FAIL and result.get("tail"):
        print(result["tail"])
    return 0 if result["result"] == PASS else 1


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "baseline", help="Resultado de los checks sobre la base (origin/develop).",
        description="Muestra el resultado guardado de los checks sobre el commit de "
                    "origin/<integración>, la base de los jobs nuevos. Con --refresh vuelve a "
                    "correrlos (worktree temporal, un reintento si fallan) y guarda el "
                    "resultado; con --clear lo olvida. La clave gate.baseline (off, warn o "
                    "enforce) decide qué hace Atta con una base en rojo.",
        epilog="Códigos de salida: 0 base en verde o sin chequear, 1 base en rojo, 2 no se pudo "
               "chequear (configuración o sin origin).")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true",
                      help="vuelve a correr los checks sobre la base ahora")
    mode.add_argument("--clear", action="store_true",
                      help="olvida el resultado guardado de la base actual")
    p.set_defaults(func=cmd_baseline)


if __name__ == "__main__":
    sys.exit(main())
