"""`atta work`: the autonomous conductor (A3 T3, S1, S4, S5, S6). Deterministic; no LLM orchestrator.

It reproduces in code the loop `/atta run` follows in the skill (templates/claude/skills/atta/
SKILL.md): `atta queue --json` → `atta start` / `atta refresh` → for every active job
`atta next` → execute the one action → `atta next` again, until `wait`, `done` or the job is
stopped. It only calls existing spine commands (as subprocesses, never touching job files) and
`atta.spine.runner` for the agents.

One pass (`run_pass`):
  0. U14: `fresh.refresh_main` (git fetch origin + merge --ff-only origin/<integration>) on the
     main checkout, before any worker exists. Logged only when it updated («checkout principal al
     día: abc1234 → def5678») or failed with a new reason («no pude actualizar el checkout
     principal: …»); status.json `fresh` keeps the last update/failure. While it fails (other
     branch, divergence, git refusing over local edits, fetch error) `atta next` makes the stages
     that read the checkout (intake, spec, spec-review) `wait`; the rest of the pass goes on.
  1. queue: each `new` row → `atta start <issue>`; each `resume` row in `needs-info` →
     `atta refresh <job>` (non-zero: logged, the job is left alone). Lines «Aviso:» on stderr are
     logged as warnings. `wait`, `hold` and `skip` rows are untouched.
  2. active jobs = the job store minus `merged`/`rejected` (read only).
  3. one worker thread per active job; at most `concurrency` (config) of them hold a slot at
     once (jobs in a waiting stage need no slot). S4: the main thread hands the slots out before
     starting workers, without waiting: a job outside a waiting stage takes its slot before
     `atta next` and, with none free, is `diferido` (never asked) to the next pass, where the
     deferred jobs go first; so a lowered `concurrency` cannot stall the pass. The main thread only waits for the workers.

Rules per job (`drive`), the same as the skill (S4):
  - `spawn` / `spawn-group` → `runner.run_agent` / `run_group` in the main checkout with the stage
    limit of `timeouts.limits(cfg)`. `ok` from the Exploradora → `atta save-artifact <job> intake
    --from-reply <temp file>` (exit 2: stop). `model-failed` → `atta model-failed` once per failed
    agent (exit 2: stop), also when the same result carries a guard denial.
    `guard-deny` (U7) is a warning, not a stop: one line «aviso del guard: <message>» per denied
    agent (the guard's message verbatim, also kept in status.json for the board), then the run is
    handled as `ok` (the Exploradora's reply is saved) and `atta next` is asked again; the
    repeated-spawn rule below stops the job only if the agent wrote nothing. `error` → stop. `timeout` → just ask
    `atta next` (the spine's `timeouts.handle` decides the retry; not counted as a repeated spawn).
  - the same spawn / spawn-group asked again right after those agents finished, with nothing in
    between, means they wrote nothing → stop. A different model or prompt is a new action.
  - `run` → argv, then each `then` command in order; `atta ...` runs as
    `python -m atta.spine.cli ...`. Exit 0 ok, 1 negative verdict (keep going, `then` included),
    2 or anything else stops the job and skips the remaining `then`.
  - A reply of an agent that ended ok is kept in `<jobs>/.work/replies/<job>/<UTC>-<agent>.txt`
    (the last 20 per job; never in the job folder) and its path goes on the agent's log line.
  - `wait` → logged, the job is left for this pass; `done` → finished.
  - `awaiting-merge`: `atta merge` at most once per pass; when it prints «sigue esperando tu
    revisión» the job is not asked again this pass.

Integrity of the guard wiring: when the conductor starts it records the content hashes of
`.claude/settings.json`, `.claude/settings.local.json` (it can disable hooks), every `.md` under
`.claude/agents/` and `atta/config.json` of the main
checkout (a missing file counts as «missing»). Before every spawn and after every agent run it
recomputes them; any difference stops that job with a message naming the changed paths and, from
then on, no job of this conductor launches another agent until it is restarted (the wiring is
shared). A person editing those files while the conductor runs trips it too: restart it.

A stopped job is skipped for the rest of this process's life and retried only when its stage
changes (a person moved it) or after a restart of the conductor. Pause: marker file; status: a
small JSON written each pass: the per-job outcome (`summary`), the reason of every stopped job
(`stopped`: {job: {text, at}}) and the last `GUARD_KEEP` guard warnings per job (`guard`: {job:
[{at, agent, text}]}), which the board shows. One conductor per checkout: lock on `<jobs>/.work/.lock`.
Stopping: SIGINT/SIGTERM (POSIX) only set a flag; workers finish their current step (the `then`
of a `run` included), start no new `atta next`, and the main thread waits on per-worker Events
(never `join`: CPython <= 3.12 loses a live thread when a signal lands in it), then writes the
status. A second signal exits at once: spine children run in their own session (a terminal's Ctrl+C does
not reach them), so the forced exit calls `kill_inflight`, which kills their trees and refuses any
new spawn. On Windows Ctrl+C is caught around the wait the same way.
`/atta run` is kept out (S5): `atta queue`/`atta start` refuse while this lock is held, except for
the conductor's own children (`ATTA_CONDUCTOR` = its pid) or while paused with no pass in flight.
There is no cost cap (S6); the cost `claude -p` reports for each run is added to the job's
`cost_usd` (U6), which the board and `atta status` show.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import fresh, machine, overlap, project, runner, stall, timeouts
from . import lock
from .lock import LOCK_NAME, LockTimeout, job_lock
from .store import StoreError
from .timeutil import to_iso, utcnow

WORK_DIR = ".work"
REPLIES_DIR = "replies"
KEEP_REPLIES = 20
LOG_FILE = "work.log"
STATUS_FILE = "status.json"
HOLDER_FILE = "holder.json"
PAUSE_FILE = "paused"
STOP_FILE = "stop"  # a request to stop gracefully, portable (no signals): see `atta work --stop`
GUARD_KEEP = 5                      # guard warnings kept per job in status.json
MIN_INTERVAL_S = 10
DEFAULT_INTERVAL_S = 60
SPINE_TIMEOUT_S = 3600
WAIT_PHRASE = "sigue esperando tu revisión"
OK, REFUSED = 0, 2
CONDUCTOR_ENV = "ATTA_CONDUCTOR"   # set by the conductor for its `atta` children: its own pid

_PACKAGE_PARENT = str(Path(__file__).resolve().parents[2])


# ---------------------------------------------------------------- processes

# C7: commands that exit BUSY_EXIT when another session holds the base or git lock.
BUSY_COMMANDS = (['atta', 'merge'], ['atta', 'handoff'], ['atta', 'worktree'], ['atta', 'gate'])


class Proc:
    def __init__(self, code, out="", err=""):
        self.code, self.out, self.err = code, out, err


_INFLIGHT: set = set()          # spine children launched by this process (any thread)
_INFLIGHT_LOCK = threading.Lock()
_CLOSING = False                # set by kill_inflight: nothing new may be spawned or survive


def _reset_closing() -> None:
    """A new conductor run starts open; in production the process exits after kill_inflight."""
    global _CLOSING
    with _INFLIGHT_LOCK:
        _CLOSING = False


def kill_inflight() -> None:
    """Kill the process tree of every spine child still running and refuse any new one. They live
    in their own session, so a terminal's Ctrl+C no longer reaches them: a forced exit must stop
    them itself."""
    global _CLOSING
    with _INFLIGHT_LOCK:
        _CLOSING = True
        procs = list(_INFLIGHT)
    for proc in procs:
        runner._kill(proc)


def _run(argv, cwd, env=None, timeout=SPINE_TIMEOUT_S) -> Proc:
    """Run `argv` in its own session/process group (U10): the first Ctrl+C lets it finish."""
    if _CLOSING:
        return Proc(None, "", "el conductor se está deteniendo")
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", env=env,
                                **runner.own_group_kwargs())
    except OSError as exc:
        return Proc(None, "", f"No se pudo ejecutar {argv[0]}: {exc}.")
    with _INFLIGHT_LOCK:
        _INFLIGHT.add(proc)
        closing = _CLOSING
    try:
        if closing:  # kill_inflight ran between the spawn and the registration
            runner._kill(proc)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            runner._kill(proc)  # the whole tree, not just the direct child
            try:
                proc.communicate(timeout=runner._KILL_GRACE_S)
            except (subprocess.TimeoutExpired, OSError):
                pass
            return Proc(None, "", f"{argv[0]} no terminó en {timeout:g} s.")
        except BaseException:  # a forced exit (second signal): leave nothing orphaned
            runner._kill(proc)
            raise
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.discard(proc)
    return Proc(proc.returncode, out or "", err or "")


def run_spine(root, jobs_dir, rest, timeout=SPINE_TIMEOUT_S) -> Proc:
    """`atta <rest>` as `python -m atta.spine.cli` (never PATH), cwd = root, stdin closed."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (_PACKAGE_PARENT, env.get("PYTHONPATH")) if p)
    env[CONDUCTOR_ENV] = str(os.getpid())  # S5: lets queue/start tell the conductor from /atta run
    argv = [sys.executable, "-m", "atta.spine.cli", "--project", str(root),
            "--jobs-dir", str(jobs_dir), *rest]
    return _run(argv, root, env, timeout)


# ---------------------------------------------------------------- guard wiring

def wiring_fingerprint(root) -> dict[str, str]:
    """Content hash (or «missing» / «unreadable») of every file the guard depends on, keyed by
    its path relative to `root` with `/` separators."""
    root = Path(root)
    # settings.local.json counts too: it can disable the hooks (and with them the guard).
    paths = [root / ".claude" / "settings.json", root / ".claude" / "settings.local.json",
             root / "atta" / "config.json"]
    try:
        agents = root / ".claude" / "agents"
        # Only agent definitions: a stray file (.DS_Store) must not stop the conductor.
        paths += [p for p in agents.rglob("*.md") if not p.is_dir()]
    except OSError:
        pass
    found = {}
    for path in paths:
        key = path.relative_to(root).as_posix()
        try:
            found[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            found[key] = "missing"
        except OSError:
            found[key] = "unreadable"
    return found


def _changed(before: dict, after: dict) -> list[str]:
    return sorted(k for k in set(before) | set(after)
                  if before.get(k, "missing") != after.get(k, "missing"))


# ---------------------------------------------------------------- status files

def _safe_name(text) -> str:
    """A file-name part: letters, digits, `.`, `_` and `-` only, never only dots (`.`, `..`
    would point at the folder itself or its parent)."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", str(text))
    return "_" if set(name) <= {"."} else name


RETRIES_FILE = "retries.json"   # U24: the artifact re-spawns already spent (never granted twice)
RETRY_REMINDER = (
    "\n\nREMINDER: your previous run left no valid artifact. Your reply must contain exactly one "
    "block between a line `<<<ATTA-ARTIFACT` and a line `ATTA-ARTIFACT>>>` (open the block once, "
    "close it once, nothing repeated), or, if your role writes a file, the artifact file must be "
    "written at the exact path given above.")


def work_dir(jobs_root) -> Path:
    return Path(jobs_root) / WORK_DIR


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".w.", suffix=".tmp", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _lock_held(work: Path) -> bool:
    """True when another open file holds the conductor lock (non-blocking attempt; the lock file
    is never created here: no file, no conductor)."""
    if not (work / LOCK_NAME).exists():
        return False
    try:
        with job_lock(work, timeout=0):
            return False
    except LockTimeout:
        return True
    except OSError:
        return False


def is_paused(jobs_root) -> bool:
    return (work_dir(jobs_root) / PAUSE_FILE).exists()


def active_conductor(jobs_root):
    """The holder of a running conductor that `/atta run` must not race (S5), else None.

    None when no process holds the lock, when the caller is the conductor's own child
    (`ATTA_CONDUCTOR` = the holder's pid), or when the conductor is paused with no pass in flight.
    """
    work = work_dir(jobs_root)
    if not _lock_held(work):
        return None
    holder = _read_json(work / HOLDER_FILE) or {}
    if str(holder.get("pid")) == os.environ.get(CONDUCTOR_ENV):
        return None
    status = _read_json(work / STATUS_FILE) or {}
    if (work / PAUSE_FILE).exists() and not status.get("pass_active"):
        return None
    return holder


# ---------------------------------------------------------------- conductor

class Conductor:
    def __init__(self, root, jobs, cfg_loader=None, out=None):
        self.root = Path(root)
        self.jobs = jobs
        self.dir = work_dir(jobs.root)
        self._cfg_loader = cfg_loader or (lambda: project.load_config(self.root))
        self._cfg = self._cfg_loader()
        self.stop = threading.Event()
        self.signalled = False              # set by the signal handler (no locks there)
        # deferred by the last pass: first in the next one. Persisted in status.json ("deferred")
        # so a restart or `--once` does not forget who was waiting for a slot (A9).
        self._deferred: list[str] = self._load_deferred()
        self._held: dict[str, dict] = {}    # job id → {"slots": Semaphore, "held": bool}
        self.stopped: dict[str, str] = {}   # job id → stage it was stopped in
        self.stop_notes: dict[str, dict] = {}   # job id → {text, at} (why it was stopped)
        self.guard_notes: dict[str, list] = {}  # job id → last GUARD_KEEP {at, agent, text}
        self._log_lock = threading.Lock()
        self.passes = 0
        self._fresh_last: dict | None = None   # last refresh result (logs only changes)
        self.fresh_note: dict | None = None    # what status.json shows (last update / failure)
        self._wiring = wiring_fingerprint(self.root)
        self._tampered: str | None = None   # sticky: set once the guard wiring changed
        self._wiring_lock = threading.Lock()
        self._retry_lock = threading.Lock()

    def _load_deferred(self) -> list[str]:
        saved = (_read_json(self.dir / STATUS_FILE) or {}).get("deferred")
        if not isinstance(saved, list):
            return []
        return list(dict.fromkeys(j for j in saved if isinstance(j, str)))   # A-1: no repeats

    def _wiring_changed(self) -> str | None:
        """The stop message when the guard wiring differs from the start (and for ever after
        in this conductor), else None."""
        with self._wiring_lock:
            if self._tampered is None:
                changed = _changed(self._wiring, wiring_fingerprint(self.root))
                if changed:
                    self._tampered = ("La configuración del guard cambió durante el trabajo de un "
                                      f"agente ({', '.join(changed)}): detengo el job. Revisa el "
                                      "cambio y reinicia atta work.")
            return self._tampered

    # -- logging
    def log(self, job, action, outcome) -> None:
        line = f"{to_iso(utcnow())} {job or '-'} {action} {outcome}".rstrip()
        with self._log_lock:
            print(line, flush=True)
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                with open(self.dir / LOG_FILE, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    def _warnings(self, job, text) -> None:
        for line in (text or "").splitlines():
            if line.startswith("Aviso:"):
                self.log(job, "aviso", line)

    # -- spine access
    def spine(self, rest, timeout=SPINE_TIMEOUT_S) -> Proc:
        return run_spine(self.root, self.jobs.root, rest, timeout)

    def _exec(self, argv) -> Proc:
        if argv and argv[0] == "atta":
            return self.spine(list(argv[1:]))
        return _run(list(argv), self.root)

    def _stage(self, jid) -> str | None:
        try:
            return self.jobs.load(jid)["stage"]
        except Exception:  # noqa: BLE001 - a vanished or broken job.json is just "unknown"
            return None

    def _limit(self, jid) -> float:
        table = timeouts.limits(self._cfg)
        return float(table.get(self._stage(jid), max(table.values())))

    # -- one pass
    def paused(self) -> bool:
        return (self.dir / PAUSE_FILE).exists()

    def _reload_cfg(self) -> None:
        try:
            self._cfg = self._cfg_loader()
        except Exception as exc:  # noqa: BLE001 - keep the last good config
            self.log(None, "config", f"no se pudo releer la configuración: {exc}")

    def _refresh_main(self) -> None:
        """U14 (S1, S4): fetch + fast-forward the main checkout once per pass; log (and keep for
        status.json) only an update or a failure that differs from the last one."""
        try:
            result = fresh.refresh_main(self.root, self._cfg, jobs_dir=self.jobs.root)
        except Exception as exc:  # noqa: BLE001 - never stop the conductor over this
            result = fresh._result(False, "failed", str(exc))
        fresh.record(self.jobs.root, result)
        line = fresh.announce(result, self._fresh_last)
        if line:
            self.log(None, "checkout", line)
        if not result["ok"] or result["kind"] == "updated":
            self.fresh_note = {k: v for k, v in result.items() if k != "kind"}
        elif self.fresh_note and not self.fresh_note["ok"]:
            self.fresh_note = None   # the failure is over
        self._fresh_last = result

    def run_pass(self) -> dict:
        """One pass; returns {job id: outcome text} (also written to status.json)."""
        self._reload_cfg()
        # U14: no worker is alive here (the previous pass waited for every one of them), so the
        # fast-forward never races an agent reading the checkout.
        self._refresh_main()
        self.passes += 1
        summary: dict[str, str] = {}
        # The pass is active from its first command: a pause during the queue phase must keep
        # refusing /atta run (S5).
        self._mark_pass(True)
        self._queue(summary)
        if self.signalled or self.stop.is_set():
            # A signal during the queue phase: start no worker (S5).
            self.request_stop()
            self._record(summary)
            return summary
        active = []
        for jid in self.jobs.list_ids():
            stage = self._stage(jid)
            if stage is None or stage in machine.TERMINAL:
                continue
            if jid in self.stopped:
                if self.stopped[jid] == stage:
                    summary[jid] = "detenido (misma etapa): reinicia el conductor o mueve el job"
                    continue
                del self.stopped[jid]
                self.stop_notes.pop(jid, None)
                self.log(jid, "reintento", f"la etapa cambió a {stage}")
            active.append(jid)
        cap = max(int(self._cfg.get("concurrency") or 1), 1)
        slots = threading.Semaphore(cap)
        # S4 (A1): slots are handed out here, in the main thread, in rotated order (the jobs
        # deferred by the previous pass first; the rest keep the store order), never by whichever
        # `atta next` answers first. A job that is not in a waiting stage takes its slot BEFORE
        # `atta next` (as before the S4 change): `next` records a spawn (`pending_agent`,
        # `build_missing_retry`, timeouts), so a job without a slot must not be asked at all (B1).
        # Waiting stages (needs-info, needs-human, awaiting-merge) take theirs lazily, only if
        # `next` returns something other than a merge, EXCEPT a waiting job that the previous
        # pass deferred: it gets a pre-assigned slot while one is free (B6), else it starves
        # behind jobs that always hold the slots (the worker releases the slot if unused).
        # The deferred list keeps its order across passes (oldest deferral first, A9). A slot freed during the pass is left for
        # the next pass on purpose (A2): handing it to a deferred job would chain the queue into
        # one pass, and a pass must end when the running jobs end so `concurrency` is re-read.
        before = [j for j in self._deferred if j in active]
        old_before = list(before)
        active = before + [j for j in active if j not in before]
        self._deferred = []
        events = []
        for jid in active:
            has_slot = False
            stage = self._stage(jid)
            # A terminal or unreadable job never takes a slot: `next` reports done or the error.
            if (stage is not None and stage not in machine.TERMINAL
                    and not self._lazy_slot(jid, stage)):
                if self.stop.is_set() or not slots.acquire(blocking=False):
                    kind, text = self._no_slot()
                    summary[jid] = f"{kind}: {text}"
                    if kind == "diferido":
                        self._deferred.append(jid)
                        self.log(jid, "diferido", text)
                    continue
                has_slot = True
            elif (jid in old_before and not self.stop.is_set()
                  and not self._overlap_blocked(jid, stage)):
                has_slot = slots.acquire(blocking=False)   # B6; none free: lazy, as any waiter
            done = threading.Event()
            events.append(done)
            threading.Thread(target=self._worker, args=(jid, slots, summary, done, has_slot),
                             daemon=True).start()
        try:
            self._wait_for(events)
        finally:
            fresh_def = list(self._deferred)
            self._deferred = ([j for j in old_before if j in fresh_def]
                              + [j for j in fresh_def if j not in old_before])
            self._record(summary)
        return summary

    def request_stop(self) -> None:
        """Stop starting new work; what is running finishes (main thread only: it logs)."""
        if not self.stop.is_set():
            self.stop.set()
            self.log(None, "detener", "espero a los agentes en curso (otra señal no los espera)")

    def _wait_for(self, events) -> None:
        """Wait on each worker's own Event, never on `join`: in CPython <= 3.12 a signal landing
        in `Thread.join` marks a live thread as stopped. An interrupt only requests the stop;
        a second one (stop already requested) leaves at once."""
        while True:
            try:
                for done in events:
                    while not done.wait(0.1):
                        if self.signalled:
                            self.request_stop()
                if self.signalled:
                    self.request_stop()
                return
            except KeyboardInterrupt:
                if self.stop.is_set():
                    raise
                self.signalled = True
                self.request_stop()

    def _mark_pass(self, active) -> None:
        status = _read_json(self.dir / STATUS_FILE) or {}
        status.update(pass_active=active)
        try:
            _write_json(self.dir / STATUS_FILE, status)
        except OSError:
            pass

    def _record(self, summary) -> None:
        status = _read_json(self.dir / STATUS_FILE) or {}
        status.update(last_pass_at=to_iso(utcnow()), passes=self.passes, summary=summary,
                      deferred=list(self._deferred),
                      pass_active=False,
                      stopped={j: {**n, "stage": self.stopped[j]} for j, n in self.stop_notes.items()
                               if j in self.stopped},
                      guard={j: list(n) for j, n in self.guard_notes.items()},
                      fresh=self.fresh_note)
        try:
            _write_json(self.dir / STATUS_FILE, status)
        except OSError:
            pass

    def _queue(self, summary) -> None:
        done = self.spine(["queue", "--json"])
        self._warnings(None, done.err)
        if done.code != 0:
            self.log(None, "queue", f"falló (exit {done.code}): {done.err.strip()}")
            return
        try:
            rows = json.loads(done.out)
            assert isinstance(rows, list)
        except (ValueError, AssertionError):
            self.log(None, "queue", "respuesta ilegible de atta queue --json")
            return
        # D5 (S4): the table is in issue order; the `new` rows start in `turn` order, each in
        # the position of a `new` row.
        news = sorted((r for r in rows if isinstance(r, dict) and r.get("action") == "new"),
                      key=lambda r: r.get("turn") if isinstance(r.get("turn"), int) else 0)
        pending = iter(news)
        rows = [next(pending) if isinstance(r, dict) and r.get("action") == "new" else r
                for r in rows]
        for row in rows:
            if self.signalled or self.stop.is_set():
                return
            if not isinstance(row, dict):
                continue
            if row.get("action") == "new":
                got = self.spine(["start", str(row.get("issue"))])
                self._warnings(None, got.err)
                self.log(None, f"start #{row.get('issue')}", "ok" if got.code == 0 else
                         f"falló (exit {got.code}): {got.err.strip()}")
            elif row.get("action") == "resume" and row.get("stage") == "needs-info":
                got = self.spine(["refresh", str(row.get("job"))])
                self._warnings(row.get("job"), got.err)
                self.log(row.get("job"), "refresh", "ok" if got.code == 0 else
                         f"falló (exit {got.code}): {got.err.strip()}; el job queda como está")

    # -- one job
    def _worker(self, jid, slots, summary, finished, has_slot=False) -> None:
        state = {"slots": slots, "held": has_slot}
        self._held[jid] = state
        try:
            try:
                kind, text = self.drive(jid)
            except Exception as exc:  # noqa: BLE001 - one job never takes the conductor down
                kind, text = "stopped", f"error inesperado: {type(exc).__name__}: {exc}"
            if kind == "stopped":
                self.stopped[jid] = self._stage(jid) or ""
                self.stop_notes[jid] = {"text": text, "at": to_iso(utcnow())}
                self.log(jid, "detenido", text)
            summary[jid] = f"{kind}: {text}" if text else kind
            if kind == "diferido":
                self._deferred.append(jid)
                self.log(jid, "diferido", text)
        finally:
            if state["held"]:
                state["held"] = False
                slots.release()
            self._held.pop(jid, None)
            finished.set()

    def _guard_warning(self, jid, agent, message) -> None:
        """U7: a guard denial is a warning: logged verbatim and kept (bounded) for the board."""
        self.log(jid, agent, f"aviso del guard: {message}")
        note = {"at": to_iso(utcnow()), "agent": agent, "text": message}
        with self._log_lock:
            self.guard_notes[jid] = (self.guard_notes.get(jid, []) + [note])[-GUARD_KEEP:]

    def _add_costs(self, jid, results) -> None:
        """U6: what each run cost (`claude -p` reports it) goes to the job's `cost_usd`, which the
        board and `atta status` show. A failure to record it is logged, never stops the job."""
        for r in results:
            if r.cost_usd is None:
                continue
            try:
                machine.add_cost(self.jobs, jid, r.cost_usd)
            except (LockTimeout, OSError, ValueError, StoreError) as exc:
                self.log(jid, "costo", f"no pude registrar el costo de {r.agent}: {exc}")

    def _overlap_blocked(self, jid, stage) -> bool:
        """S4: the job is in build and `scope.overlap` (mode `wait`) holds it behind a partner
        with open work: `atta next` would only answer «espera a #n: comparte …». Same verdict
        as `next._overlap` (overlap.verdicts, same jobs and specs), read without calling `next`.
        Fail-open: any read error means "not blocked" (the job then takes its slot as before)."""
        if stage != "build" or overlap.mode_of(self._cfg) != "wait":
            return False
        try:
            everyone = []
            for other in self.jobs.list_ids():
                try:
                    everyone.append(self.jobs.load(other))
                except (StoreError, OSError, ValueError):   # an unreadable job is no partner
                    continue
            return jid in overlap.verdicts(self.jobs.root, everyone, self.root, only={jid})
        except Exception:  # noqa: BLE001 - a read problem must never stop the hand-out
            return False

    def _lazy_slot(self, jid, stage) -> bool:
        """A job that takes its slot only if `next` returns work: a waiting stage, or a job
        held by overlap (S4: it would burn the only slot on a `wait`)."""
        return stage in stall.WAITING or self._overlap_blocked(jid, stage)

    def _ensure_slot(self, jid) -> bool:
        """Hold one of the `concurrency` slots; False when none is free right now (S4) or the
        conductor is stopping. Never blocks: a job that finds no slot is deferred to the next
        pass (`_no_slot`), so a lowered `concurrency` cannot make the pass wait. A job needs a
        slot only before an agent or a non-merge command (S5, B2); `wait`, `done` and
        `atta merge` never take one."""
        state = self._held.get(jid)
        if state is None or state["held"]:
            return True
        if self.stop.is_set() or not state["slots"].acquire(blocking=False):
            return False
        state["held"] = True
        return True

    def _no_slot(self) -> tuple[str, str]:
        if self.stop.is_set():
            return "interrumpido", "el conductor se está deteniendo"
        return "diferido", "sin hueco libre (concurrency): sigue en la próxima vuelta"

    def drive(self, jid) -> tuple[str, str]:
        previous = None        # (agent, model, prompt) of the spawn that just finished
        merge_asked = False
        while True:
            if self.stop.is_set():
                return "interrumpido", "el conductor se está deteniendo"
            # B5: a job that holds no slot and is not in a waiting stage (e.g. it started the
            # pass in awaiting-merge and `atta merge` sent it back to build) must not be asked:
            # `next` records a spawn. Take a slot now or defer without calling it.
            # B10: a terminal job (merged or rejected by hand) never needs a slot: `next` only
            # reports `done`. An unreadable job (None) is not asked for one either: `next` fails
            # on it and reports the real error; any agent or command still takes its slot below.
            stage = self._stage(jid)
            if (stage is not None and not self._lazy_slot(jid, stage)
                    and stage not in machine.TERMINAL and not self._ensure_slot(jid)):
                return self._no_slot()
            got = self.spine(["next", jid])
            self._warnings(jid, got.err)
            if got.code != 0:
                return "stopped", f"atta next salió {got.code}: {got.err.strip()}"
            try:
                action = json.loads(got.out)
                kind = action["action"]
            except (ValueError, KeyError, TypeError):
                return "stopped", f"atta next no devolvió una acción: {got.out.strip()[:200]}"
            if kind == "wait":
                self.log(jid, "wait", action.get("reason", ""))
                return "wait", str(action.get("reason", ""))
            if kind == "done":
                self.log(jid, "done", str(action.get("stage", "")))
                return "done", str(action.get("stage", ""))
            if kind in ("spawn", "spawn-group"):
                try:
                    spawns = ([action] if kind == "spawn" else list(action["agents"]))
                    key = tuple((s["agent"], s["model"], s["prompt"]) for s in spawns)
                except (KeyError, TypeError):
                    return "stopped", "atta next devolvió un spawn incompleto"
                # Slot first: a deferred job must not consume its one U24 re-spawn.
                if not self._ensure_slot(jid):
                    return self._no_slot()
                retry = False
                if key == previous and self._take_retry(jid, key):
                    # U24: one re-spawn with a format reminder before giving up.
                    retry = True
                elif key == previous:
                    names = ", ".join(a for a, _, _ in key)
                    return "stopped", (f"atta next repite el mismo spawn ({names}, mismo modelo y "
                                       "mismo prompt) justo después de que terminó: no escribió "
                                       "su artefacto")
                reason = self._spawn(jid, kind, key, retry)
                if reason == "timeout":
                    previous = None
                elif reason:
                    return "stopped", reason
                else:
                    previous = key
                continue
            previous = None
            if kind == "run":
                try:
                    commands = [list(action["argv"])] + [list(c) for c in action.get("then") or []]
                except (KeyError, TypeError):
                    return "stopped", "atta next devolvió un run incompleto"
                if commands[0][:2] != ["atta", "merge"] and not self._ensure_slot(jid):
                    return self._no_slot()
                for n, argv in enumerate(commands):
                    if argv[:2] == ["atta", "merge"]:
                        if merge_asked:
                            return "wait", "atta merge ya se consultó en esta vuelta"
                        merge_asked = True
                    done = self._exec(argv)
                    self._warnings(jid, done.err)
                    shown = " ".join(argv)
                    if done.code == lock.BUSY_EXIT and argv[:2] in BUSY_COMMANDS:
                        # C7: another session holds the base or git lock; nothing was written.
                        # Wait for the next pass instead of stopping the job.
                        self.log(jid, f"run {shown}", f"exit {done.code} (lock ocupado)")
                        return "wait", (f"espera: {done.err.strip() or done.out.strip()}")
                    if done.code not in (0, 1):
                        self.log(jid, f"run {shown}", f"exit {done.code}")
                        return "stopped", (f"`{shown}` salió con código {done.code}: "
                                           f"{done.err.strip() or done.out.strip()}")
                    self.log(jid, f"run {shown}", f"exit {done.code}")
                    if argv[:2] == ["atta", "merge"] and done.code == 0 and WAIT_PHRASE in done.out:
                        return "wait", done.out.strip()
                continue
            return "stopped", f"acción desconocida de atta next: {kind}"

    def _take_retry(self, jid, key) -> bool:
        """U24: grant the one re-spawn of (job, stage entry, agents) after a missing or malformed
        artifact. The grant is persisted (RETRIES_FILE under the conductor dir) before it is
        used, so restarting the conductor never gives a second one. False = already spent."""
        stage_since = ""
        try:
            stage_since = str(self.jobs.load(jid).get("stage_since", ""))
        except Exception:  # noqa: BLE001 - an unreadable job.json just keys on the stage alone
            pass
        mark = "|".join([jid, str(self._stage(jid)), stage_since] + [a for a, _, _ in key])
        with self._retry_lock:
            used = _read_json(self.dir / RETRIES_FILE) or {}
            if mark in used:
                return False
            used[mark] = to_iso(utcnow())
            try:
                _write_json(self.dir / RETRIES_FILE, used)
            except OSError:
                return False  # cannot persist the grant: never retry without the record
        self.log(jid, "reintento", "el agente no dejó su artefacto: lo lanzo una vez más con el "
                                   "recordatorio de formato")
        return True

    def _spawn(self, jid, kind, key, retry=False) -> str | None:
        """Run the agents; None = ask `atta next` again, "timeout" = the same, else a stop reason.
        `retry` appends RETRY_REMINDER to every prompt (the one re-spawn, U24)."""
        reason = self._wiring_changed()
        if reason:
            return reason
        if retry:
            key = tuple((a, m, p + RETRY_REMINDER) for a, m, p in key)
        limit = self._limit(jid)
        names = ", ".join(a for a, _, _ in key)
        self.log(jid, f"spawn {names}", f"modelo {', '.join(m for _, m, _ in key)}")
        if kind == "spawn":
            results = [runner.run_agent(self.root, *key[0], limit, job_id=jid)]
        else:
            results = runner.run_group(self.root, list(key), limit, job_id=jid)
        for r in results:
            line = r.status + (f" ({r.reason})" if r.reason else "")
            if r.status == "ok" and r.reply.strip():
                line += self._save_reply(jid, r)
            self.log(jid, f"{r.agent}", line)
        self._add_costs(jid, results)
        reason = self._wiring_changed()
        if reason:
            return reason
        for r in results:
            denial = (r.detail if r.status == "guard-deny" else r.guard) or None
            if r.status == "model-failed" and r.permission_denials:
                try:
                    denial = runner._guard_denial(self.root, r.agent, r.permission_denials,
                                                   job_id=jid)
                except Exception as exc:  # noqa: BLE001
                    return f"No se pudo consultar el guard sobre {r.agent}: {exc}"
            if denial:
                self._guard_warning(jid, r.agent, denial)
        for r in results:
            if r.status == "error":
                return f"{r.agent} falló: {r.detail}"
        timed_out = False
        for r in results:
            if r.agent == "atta-exploradora" and (r.status == "ok"
                                                  or (r.status == "guard-deny" and r.reply)):
                reason = self._save_intake(jid, r.reply)
                if reason and not retry and kind == "spawn" and self._take_retry(jid, key):
                    return self._spawn(jid, kind, key, True)  # U24: the one retry
                if reason:
                    return reason
            elif r.status == "model-failed":
                got = self.spine(["model-failed", jid, "--agent", r.agent, "--reason", r.reason])
                self._warnings(jid, got.err)
                if got.code != 0:
                    return (f"atta model-failed {r.agent} salió con código {got.code}: "
                            f"{got.err.strip()}")
            elif r.status == "timeout":
                timed_out = True
        return "timeout" if timed_out else None

    def _save_reply(self, jid, r) -> str:
        """Keep the reply of an agent that ended ok under the conductor's own dir (never the job
        dir), the last KEEP_REPLIES per job. Returns the text to add to the log line; a failure
        to save is logged and never stops the job."""
        try:
            folder = self.dir / REPLIES_DIR / _safe_name(jid)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = utcnow().strftime("%Y%m%dT%H%M%S%fZ")
            path = folder / f"{stamp}-{_safe_name(r.agent)}.txt"
            # errors="replace": a lone surrogate (a cut emoji in the JSON) must not stop the job.
            with open(path, "w", encoding="utf-8", errors="replace", newline="\n") as fh:
                fh.write(r.reply)
            for old in sorted(p for p in folder.iterdir() if p.suffix == ".txt")[:-KEEP_REPLIES]:
                try:
                    old.unlink()
                except OSError:
                    pass
            return f" respuesta guardada en {path}"
        except (OSError, ValueError) as exc:  # saving a reply never stops the job
            self.log(jid, "respuesta", f"no pude guardar la respuesta de {r.agent}: {exc}")
            return ""

    def _save_intake(self, jid, reply) -> str | None:
        fd, name = tempfile.mkstemp(prefix=f"atta-reply-{jid}-", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(reply)
            got = self.spine(["save-artifact", jid, "intake", "--from-reply", name])
        finally:
            try:
                os.unlink(name)
            except OSError:
                pass
        self._warnings(jid, got.err)
        if got.code != 0:
            return f"atta save-artifact salió con código {got.code}: {got.err.strip()}"
        self.log(jid, "save-artifact", "intake guardado")
        return None


# ---------------------------------------------------------------- command

def _holder_text(work) -> str:
    h = _read_json(work / HOLDER_FILE) or {}
    return (f"pid {h.get('pid', '?')}, host {h.get('host', '?')}, desde {h.get('since', '?')}")


def _print_status(work) -> int:
    status = _read_json(work / STATUS_FILE)
    holder = _read_json(work / HOLDER_FILE)
    # liveness from the lock (a crash leaves `running: true` behind, and pids get reused)
    running = bool(status and status.get("running") and _lock_held(work))
    paused = (work / PAUSE_FILE).exists()
    print(f"Conductor: {'en marcha' if running else 'detenido'}"
          f"{' (pid ' + str(status.get('pid')) + ')' if running else ''}")
    print(f"Pausa: {'sí' if paused else 'no'}")
    if status and status.get("last_pass_at"):
        print(f"Última vuelta: {status['last_pass_at']} (vuelta {status.get('passes', '?')})")
        summary = status.get("summary") or {}
        if not summary:
            print("Resumen: sin jobs activos.")
        else:
            print("Resumen:")
            for jid, outcome in sorted(summary.items()):
                print(f"  {jid}: {outcome}")
    else:
        print("Última vuelta: ninguna todavía.")
    return OK


def cmd_work(args, cfg, jobs) -> int:
    work = work_dir(jobs.root)
    if args.pause or args.resume:
        work.mkdir(parents=True, exist_ok=True)
        marker = work / PAUSE_FILE
        if args.pause:
            marker.write_text("", encoding="utf-8")
            print("Conductor en pausa: no empieza vueltas nuevas hasta `atta work --resume`.")
        else:
            try:
                marker.unlink()
            except FileNotFoundError:
                pass
            print("Conductor reanudado.")
        return OK
    if args.stop:
        if not _lock_held(work):
            print("No hay un conductor corriendo en este checkout; no hice nada.")
            return OK
        _write_stop_request(work)
        print("Pedí al conductor que se detenga: termina los agentes en curso y sale.")
        return OK
    if args.status:
        return _print_status(work)
    if not math.isfinite(args.interval) or args.interval < MIN_INTERVAL_S:
        print(f"El intervalo mínimo es de {MIN_INTERVAL_S} segundos.", file=sys.stderr)
        return REFUSED
    work.mkdir(parents=True, exist_ok=True)
    try:
        with job_lock(work, timeout=0):
            return _serve(args, jobs, work)
    except LockTimeout:
        print(f"Ya hay un conductor trabajando en este checkout ({_holder_text(work)}). "
              "Solo puede haber uno por checkout.", file=sys.stderr)
        return REFUSED


def _write_stop_request(work: Path) -> None:
    """Never creates folders: a checkout moved or deleted under its conductor must not reappear
    (the conductor that holds the lock always has its `.work` folder)."""
    if work.is_dir():
        (work / STOP_FILE).write_text("", encoding="utf-8")


def _clear_stop_request(work: Path) -> None:
    try:
        (work / STOP_FILE).unlink()
    except OSError:
        pass


def _watch_stop_file(work: Path, conductor, done: threading.Event) -> None:
    """Same effect as the first signal: a stop file makes the conductor finish what runs and exit.
    A thread polls it so the wait loops need no change (they already poll `signalled`)."""
    while not done.wait(0.2):
        if (work / STOP_FILE).exists():
            conductor.signalled = True
            return


def _notify_pass(conductor) -> None:
    """U11 (S5): announce the jobs of this project that wait for a person, once per pass, only
    when no machine supervisor is alive (it announces for every project). The notify state lock
    stops a double notice even if both run. A failure is logged, never raised."""
    from . import notify, registry, supervisor
    try:
        if supervisor.read_status()[0]:
            return
        reg = registry.load()
        entry = registry.find(reg, str(conductor.root))
        name = entry["name"] if entry else registry.default_name(conductor.root)
        notify.notify_project(conductor.jobs.root, name, settings=reg["notify"],
                              board_port=reg["board_port"],
                              log=lambda msg: conductor.log(None, "aviso", msg))
    except Exception as exc:
        conductor.log(None, "aviso", f"no pude avisar ({type(exc).__name__})")


def _serve(args, jobs, work) -> int:
    _reset_closing()  # a new serve is a new lifecycle (tests run several in one process)
    started = to_iso(utcnow())
    _write_json(work / HOLDER_FILE, {"pid": os.getpid(), "host": socket.gethostname(),
                                     "since": started})
    prior = _read_json(work / STATUS_FILE) or {}
    _write_json(work / STATUS_FILE, {**prior, "running": True, "pid": os.getpid(),
                                     "started": started,
                                     # a SIGKILLed predecessor may have left it stuck
                                     "pass_active": False})
    conductor = Conductor(args.root, jobs)
    _clear_stop_request(work)  # a request left by a dead conductor must not stop this one
    watching_done = threading.Event()
    threading.Thread(target=_watch_stop_file, args=(work, conductor, watching_done),
                     daemon=True).start()
    old = []
    if threading.current_thread() is threading.main_thread():
        def _signal(signum, frame):
            # Only a flag: no locks, no logging here. The first signal asks for a graceful stop,
            # a second one leaves at once (KeyboardInterrupt).
            if conductor.signalled:
                raise KeyboardInterrupt
            conductor.signalled = True
        # Windows has no SIGTERM: Ctrl+C is caught around the wait loops there as a
        # KeyboardInterrupt, and Ctrl+Break (how `atta watch run` stops a conductor it started)
        # arrives as SIGBREAK, whose default handler would end the process mid-agent.
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is not None and not (name == "SIGTERM" and os.name == "nt"):
                try:
                    old.append((sig, signal.signal(sig, _signal)))
                except (ValueError, OSError):
                    pass
    conductor.log(None, "work", f"conductor iniciado (pid {os.getpid()})")
    was_paused = False
    try:
        while not conductor.stop.is_set() and not conductor.signalled:
            if conductor.paused():
                if not was_paused:
                    conductor.log(None, "pausa", "en pausa: no hago vueltas (atta work --resume)")
                was_paused = True
            else:
                was_paused = False
                conductor.run_pass()
                _notify_pass(conductor)
            if args.once:
                break
            deadline = time.monotonic() + args.interval
            while time.monotonic() < deadline and not conductor.signalled:
                time.sleep(min(0.2, max(deadline - time.monotonic(), 0)))
    except KeyboardInterrupt:  # a second signal (or Ctrl+C while idle on Windows)
        pass
    finally:
        watching_done.set()
        _clear_stop_request(work)
        kill_inflight()  # spine children no longer get the terminal's SIGINT (own session)
        for sig, previous in old:
            try:
                signal.signal(sig, previous)
            except (ValueError, OSError):
                pass
        final = _read_json(work / STATUS_FILE) or {}
        final.update(running=False, pass_active=False)
        try:
            _write_json(work / STATUS_FILE, final)
        except OSError:
            pass
    if conductor.signalled or conductor.stop.is_set():
        conductor.log(None, "work", "conductor detenido")
    return OK


def register(subparsers) -> None:
    w = subparsers.add_parser(
        "work", help="Conductor autónomo: trabaja la cola y los jobs sin que llames a /atta run.",
        description="Repite atta queue → start/refresh → next y ejecuta cada acción con las reglas "
                    "de /atta run, sin LLM orquestador. Un conductor por checkout (lock en "
                    "atta/jobs/.work/). Ctrl+C o SIGTERM lo detienen tras los agentes en "
                    "curso y a los pasos de la espina (una segunda señal sale ya y los termina). "
                    "`atta work --stop` lo detiene igual, sin señales (espera a los agentes en curso). "
                    "Antes de detenerlo, conviene `atta work --pause`. "
                    "Un job detenido no se reintenta hasta que cambie de etapa o reinicies el "
                    "conductor. No limita el costo: suma al job lo que reporta cada corrida. "
                    "Sale 0 ok, 2 si ya hay otro conductor "
                    "o los argumentos no valen.")
    w.add_argument("--once", action="store_true", help="hace una sola vuelta y termina")
    w.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S, metavar="<segundos>",
                   help=f"pausa entre vueltas (por defecto {DEFAULT_INTERVAL_S}, mínimo "
                        f"{MIN_INTERVAL_S})")
    mode = w.add_mutually_exclusive_group()
    mode.add_argument("--pause", action="store_true", help="pausa el conductor (marca en disco)")
    mode.add_argument("--resume", action="store_true", help="quita la pausa")
    mode.add_argument("--stop", action="store_true",
                      help="pide al conductor que se detenga: termina los agentes en curso y sale "
                           "(archivo atta/jobs/.work/stop; funciona igual en todos los sistemas)")
    mode.add_argument("--status", action="store_true",
                      help="muestra si corre, si está en pausa y el resumen de la última vuelta")
    w.set_defaults(func=cmd_work)
