"""The machine supervisor (`atta watch run`): one per machine, what the system service runs.

Each pass it re-reads watch.json and keeps one `atta work` conductor per registered project plus
one unified board (`atta-board --machine`). A broken project is skipped with a warning and never
stops the others. Nothing in the loop needs POSIX signals: the stop switch is the file
`<home>/watch.stop` (SIGINT/SIGTERM are honoured too when available). A conductor is never cut
mid-agent: removed projects and shutdown use the conductor's own graceful stop, its stop file
(`<jobs>/.work/stop`, the same on every OS, also under pythonw), and then wait for it. The board
has no agents: it is terminated normally.

Heartbeat: `<home>/watch-status.json`, rewritten atomically every pass; log: `<home>/watch.log`.
The loop is testable: spawner, stopper, clock, sleep and the lock probe are injectable.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import notify, registry, runner
from .lock import LockTimeout, job_lock

STATUS_NAME = "watch-status.json"
STOP_NAME = "watch.stop"
LOG_NAME = "watch.log"
LOGS_DIR = "logs"
LOCK_DIR = "supervisor"

FAST_EXIT_S = 30.0       # a child that dies sooner than this with non-zero "failed fast"
MAX_FAILS = 3            # consecutive fast failures before «falla»
RETRY_EVERY_PASSES = 10  # back-off: one retry per this many passes while «falla»
STARTUP_CHECK_S = 1.5    # a child that is gone after this long never really started
TICK_S = 1.0             # granularity of the wait between passes (stop file, signals)
GRACE_S = 60 * 60 * 6    # how long shutdown waits for a conductor to finish its agents

RUNNING, STARTED, PAUSED, MISSING, FAILED = "corriendo", "arrancado", "pausado", "falta", "falla"


class SupervisorBusy(RuntimeError):
    """Another supervisor already holds the machine's supervisor lock."""


def status_file() -> Path:
    return registry.home() / STATUS_NAME


def stop_file() -> Path:
    return registry.home() / STOP_NAME


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ process helpers

def pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFO
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


PACKAGE_PARENT = str(Path(__file__).resolve().parents[2])


def child_env() -> dict:
    """The environment of a child: the folder that holds the `atta` package comes first on
    PYTHONPATH, because cwd = the project would otherwise shadow it (checkout installs)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (PACKAGE_PARENT, env.get("PYTHONPATH")) if p)
    return env


def default_spawn(argv, cwd, log_path, env=None):
    """Start `argv` in its own session/process group, output appended to `log_path`."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        return subprocess.Popen(argv, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, env=env, **runner.own_group_kwargs())


def default_stop(child, work_dir=None) -> None:
    """Ask a child to stop without cutting anything. A conductor (`work_dir` = its `.work`
    folder) gets its stop file: it finishes the running agents and exits, on every OS. The board
    (no `work_dir`) has no agents and is terminated."""
    try:
        if work_dir is not None:
            from . import work
            work._write_stop_request(Path(work_dir))
        else:
            child.terminate()
    except (OSError, ValueError):
        pass


def work_dir_of(project_path: Path) -> Path:
    from . import project, work
    return work.work_dir(project.jobs_dir(project_path))


def log_tail(path: Path, lines: int = 8, limit: int = 1500) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])[-limit:]


def default_lock_held(project_path: Path) -> bool:
    from . import project, work
    return work._lock_held(work.work_dir(project.jobs_dir(project_path)))


def default_paused(project_path: Path) -> bool:
    from . import project, work
    return work.is_paused(project.jobs_dir(project_path))


def _is_atta_project(path: Path) -> bool:
    return path.is_dir() and (path / "atta").is_dir()


# ------------------------------------------------------------------ the supervisor

class _Slot:
    """What the supervisor knows about one child it keeps (a conductor or the board)."""

    def __init__(self):
        self.child = None
        self.started = 0.0
        self.fails = 0
        self.retry_at = 0       # pass number at which a «falla» slot may try again
        self.name = ""
        self.work_dir = None    # a conductor's `.work` folder (None for the board)
        self.log_path = None
        self.exit_detail = ""   # why the last child died, for the report
        self.last_state = None  # to log transitions only


class Supervisor:
    def __init__(self, spawner=default_spawn, stopper=default_stop, clock=time.time,
                 sleep=time.sleep, lock_held=default_lock_held, paused=default_paused,
                 log_echo=None, notifier=notify.notify_project):
        self.notifier = notifier
        self.spawn, self.stop_child, self.clock, self.sleep = spawner, stopper, clock, sleep
        self.lock_held, self.paused = lock_held, paused
        self.log_echo = log_echo
        self.started = clock()
        self.passes = 0
        self.last_pass_at = None
        self.interval_s = registry.DEFAULT_INTERVAL_S
        self.board_port = registry.DEFAULT_BOARD_PORT
        self._good = None            # last valid registry
        self._bad_config = None      # last invalid-config message already logged
        self.slots: dict[str, _Slot] = {}
        self.retiring: list[tuple[str, object]] = []
        self.board = _Slot()
        self.board.name = "hormiguero"
        self.board_port_running = None
        self.signalled = False
        self.report: dict = {}
        self._fresh: list = []   # children spawned in this pass, checked after STARTUP_CHECK_S
        self.stopping = False
        self._retired_dirs: dict = {}

    # -- logging
    def log(self, msg: str) -> None:
        line = f"{_iso(self.clock())} {msg}"
        try:
            registry.home().mkdir(parents=True, exist_ok=True)
            with open(registry.home() / LOG_NAME, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        if self.log_echo:
            self.log_echo(line)

    def _transition(self, slot: _Slot, label: str, state: str, detail: str = "") -> None:
        if slot.last_state != state:
            slot.last_state = state
            self.log(f"{label}: {state}" + (f" ({detail})" if detail else ""))

    # -- configuration
    def _config(self) -> dict:
        try:
            reg = registry.load()
        except registry.RegistryError as exc:
            if self._good is None:
                reg = registry.parse({}, registry.watch_file())
                self._good = reg
            if self._bad_config != str(exc):
                self._bad_config = str(exc)
                self.log(f"aviso: watch.json inválido, sigo con la última configuración buena: {exc}")
            return self._good
        self._bad_config = None
        self._good = reg
        return reg

    # -- children
    def _collect(self, slot: _Slot, label: str) -> None:
        """Account for a child that has exited since the last pass."""
        child = slot.child
        if child is None:
            return
        code = child.poll()
        if code is None:
            return
        slot.child = None
        fast = self.clock() - slot.started < FAST_EXIT_S
        slot.exit_detail = f"terminó con código {code}"
        if code != 0 and fast:
            slot.fails += 1
            slot.exit_detail = f"terminó al arrancar con código {code} (revisa {slot.log_path})"
            self.log(f"{label}: terminó enseguida con código {code} (fallo {slot.fails} seguido)")
            tail = log_tail(slot.log_path) if slot.log_path else ""
            if tail:
                self.log(f"{label}: final de su registro:\n{tail}")
            if slot.fails >= MAX_FAILS:
                slot.retry_at = self.passes + RETRY_EVERY_PASSES
        else:
            slot.fails = 0
            self.log(f"{label}: terminó con código {code}")

    def _start(self, slot: _Slot, label: str, argv, cwd, log_name: str) -> bool:
        log_path = registry.home() / LOGS_DIR / log_name
        slot.log_path = log_path
        try:
            slot.child = self.spawn(argv, cwd, log_path, child_env())
        except OSError as exc:
            slot.child = None
            slot.fails += 1
            self.log(f"{label}: no pude arrancar ({exc}); fallo {slot.fails} seguido")
            if slot.fails >= MAX_FAILS:
                slot.retry_at = self.passes + RETRY_EVERY_PASSES
            return False
        slot.started = self.clock()
        self._fresh.append((slot, label))
        self.log(f"{label}: arrancado (pid {getattr(slot.child, 'pid', None)})")
        return True

    def _backing_off(self, slot: _Slot) -> bool:
        """True while a slot with MAX_FAILS failures waits for its next retry pass."""
        if slot.fails < MAX_FAILS:
            return False
        if self.passes < slot.retry_at:
            return True
        slot.fails = MAX_FAILS - 1  # one more fast failure puts it back to «falla» at once
        return False

    def _project_pass(self, entry: dict, slot: _Slot) -> dict:
        path = Path(entry["path"])
        name = entry["name"]
        label = f"proyecto {name}"
        slot.name, slot.work_dir = name, work_dir_of(path)
        if not _is_atta_project(path):
            if slot.child is not None:  # the folder went away under a conductor we started
                self._retired_dirs[name] = slot.work_dir
                self.retiring.append((name, slot.child))
                self.stop_child(slot.child, slot.work_dir)
                slot.child = None
            detail = "la carpeta no existe" if not path.is_dir() else "no es un proyecto Atta (falta atta/)"
            if slot.last_state != MISSING:
                self.log(f"aviso: {name}: {detail}; lo salto ({path})")
            slot.last_state = MISSING
            return {"path": str(path), "state": MISSING, "detail": detail, "pid": None}

        self._collect(slot, label)
        pid = getattr(slot.child, "pid", None)
        if slot.child is not None:
            state, detail = RUNNING, "conductor del supervisor"
        elif self.lock_held(path):
            slot.fails = 0
            state, detail, pid = RUNNING, "conductor iniciado por otra persona", None
        elif self._backing_off(slot):
            state = FAILED
            detail = (f"el conductor falló {MAX_FAILS} veces seguidas al arrancar; "
                      f"reintento en {slot.retry_at - self.passes} vueltas (revisa logs/work-{name}.log)")
        else:
            argv = [sys.executable, "-m", "atta.spine.cli", "--project", str(path), "work"]
            if self._start(slot, label, argv, path, f"work-{name}.log"):
                state, detail, pid = STARTED, "conductor arrancado en esta vuelta", slot.child.pid
            else:
                state, detail = FAILED, "no pude arrancar el conductor"
        if state in (RUNNING, STARTED) and self.paused(path):
            state, detail = PAUSED, "conductor en pausa (atta work --resume)"
        self._transition(slot, label, state, detail)
        return {"path": str(path), "state": state, "detail": detail, "pid": pid}

    def _board_pass(self) -> dict:
        port = self.board_port
        slot = self.board
        if slot.child is not None and self.board_port_running != port:
            self.log(f"hormiguero: el puerto cambió a {port}; lo reinicio")
            self.stop_child(slot.child, None)
            self._wait_one(slot.child, 30)
            slot.child = None
            slot.fails = 0
        self._collect(slot, "hormiguero")
        if slot.child is not None:
            state, detail = RUNNING, ""
        elif self._backing_off(slot):
            state, detail = FAILED, "el hormiguero falló varias veces seguidas; reintento más adelante"
        else:
            argv = [sys.executable, "-m", "atta.spine.board", "--machine", "--port", str(port),
                    "--quiet"]
            if self._start(slot, "hormiguero", argv, registry.home(), "board.log"):
                self.board_port_running = port
                state, detail = STARTED, ""
            else:
                state, detail = FAILED, "no pude arrancar el hormiguero"
        self._transition(slot, "hormiguero", state, detail)
        return {"pid": getattr(slot.child, "pid", None), "port": port,
                "url": f"http://127.0.0.1:{port}/", "state": state, "detail": detail}

    @staticmethod
    def _key(path) -> str:
        return os.path.normcase(str(Path(path).expanduser().resolve()))

    def run_pass(self) -> dict:
        """One pass: re-read watch.json, keep every child, write the heartbeat."""
        self.passes += 1
        cfg = self._config()
        self.interval_s, self.board_port = cfg["interval_s"], cfg["board_port"]
        wanted = {self._key(p["path"]): p for p in cfg["projects"]}

        # Projects removed from watch.json: ask their conductor for its own graceful stop.
        for key in [k for k in self.slots if k not in wanted]:
            slot = self.slots.pop(key)
            if slot.child is not None and slot.child.poll() is None:
                self.log(f"proyecto {slot.name or key}: quitado de watch.json; pido al conductor "
                         "que termine")
                self.stop_child(slot.child, slot.work_dir)
                self._retired_dirs[slot.name or key] = slot.work_dir
                self.retiring.append((slot.name or key, slot.child))
        self.retiring = [(k, c) for k, c in self.retiring if c.poll() is None]

        projects = {}
        self._fresh = []
        for key, entry in wanted.items():
            projects[entry["name"]] = self._project_pass(entry, self.slots.setdefault(key, _Slot()))
        board = self._board_pass()
        self._notify_pass(cfg, projects)
        self._check_startup(projects, board, wanted)
        self.last_pass_at = self.clock()
        self.report = {"projects": projects, "board": board}
        self.write_heartbeat()
        return self.report

    def _notify_pass(self, cfg: dict, projects: dict) -> None:
        """U11 (S5): announce the jobs that wait for a person, in every healthy project. A failure
        is logged (never the webhook URL) and never stops the pass."""
        from . import project
        for entry in cfg["projects"]:
            info = projects.get(entry["name"]) or {}
            if info.get("state") == MISSING:
                continue
            try:
                self.notifier(project.jobs_dir(entry["path"]), entry["name"],
                              settings=cfg["notify"], board_port=cfg["board_port"],
                              now=datetime.fromtimestamp(self.clock(), timezone.utc),
                              clock=lambda: datetime.fromtimestamp(self.clock(), timezone.utc),
                              log=self.log)
            except Exception as exc:  # a broken project or channel never stops the others
                self.log(f"aviso: no pude avisar de {entry['name']} ({type(exc).__name__})")

    def _check_startup(self, projects: dict, board: dict, wanted: dict) -> None:
        """Children spawned in this pass that are already gone did not start: say so."""
        if not self._fresh:
            return
        self.sleep(STARTUP_CHECK_S)
        by_slot = {id(self.slots.get(k)): e["name"] for k, e in wanted.items()}
        for slot, label in self._fresh:
            if slot.child is None or slot.child.poll() is None:
                continue
            self._collect(slot, label)
            if slot is self.board:
                board.update(state=FAILED, pid=None, detail=slot.exit_detail)
                self._transition(slot, label, FAILED, slot.exit_detail)
                continue
            name = by_slot.get(id(slot))
            if name in projects:
                projects[name].update(state=FAILED, pid=None, detail=slot.exit_detail)
                self._transition(slot, label, FAILED, slot.exit_detail)

    def write_heartbeat(self, stopped: bool = False) -> None:
        data = {
            "pid": os.getpid(), "started": _iso(self.started),
            "last_pass_at": _iso(self.last_pass_at) if self.last_pass_at else None,
            "last_pass_ts": self.last_pass_at, "passes": self.passes,
            "interval_s": self.interval_s, "stopped": stopped,
            "stopping": self.stopping and not stopped, "updated_ts": self.clock(),
            "projects": self.report.get("projects", {}),
            "board": self.report.get("board", {}),
        }
        path = status_file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".s.", suffix=".tmp", dir=path.parent)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except OSError as exc:
            self.log(f"aviso: no pude escribir el latido: {exc}")

    # -- loop and shutdown
    def should_stop(self) -> bool:
        return self.signalled or stop_file().exists()

    def _wait_one(self, child, seconds: float) -> None:
        deadline = self.clock() + seconds
        while child.poll() is None and self.clock() < deadline:
            self.sleep(0.2)

    def shutdown(self) -> None:
        """Gracefully stop every child and wait for each (agents finish first), refreshing the
        heartbeat as «deteniéndose» so `atta watch status` never calls a live supervisor stopped."""
        self.stopping = True
        children = [(s.name or k, s.child, s.work_dir) for k, s in self.slots.items()
                    if s.child is not None]
        children += [(k, c, self._retiring_dir(k)) for k, c in self.retiring]
        if self.board.child is not None:
            children.append(("hormiguero", self.board.child, None))
        live = [(k, c, w) for k, c, w in children if c.poll() is None]
        self.write_heartbeat()
        for key, child, work_dir in live:
            self.log(f"apagado: pido parar a {key}")
            self.stop_child(child, work_dir)
        deadline = self.clock() + GRACE_S
        while any(c.poll() is None for _k, c, _w in live) and self.clock() < deadline:
            self.sleep(TICK_S)
            # A conductor still starting clears a stale stop file once it takes its lock: ask
            # again on every tick so the request is never lost.
            for _key, child, work_dir in live:
                if work_dir is not None and child.poll() is None:
                    self.stop_child(child, work_dir)
            self.write_heartbeat()
        for key, child, _w in live:
            if child.poll() is None:
                self.log(f"apagado: {key} sigue corriendo tras la espera; lo dejo")
        self.write_heartbeat(stopped=True)
        self.log("supervisor detenido")

    def _retiring_dir(self, name: str):
        return self._retired_dirs.get(name)

    def serve(self, once: bool = False) -> None:
        self.log(f"supervisor iniciado (pid {os.getpid()}, home {registry.home()})")
        try:
            while True:
                if self.should_stop():
                    break
                self.run_pass()
                if once:
                    return  # tests with fakes: leave the children as they are
                waited = 0.0
                while waited < self.interval_s and not self.should_stop():
                    self.sleep(TICK_S)
                    waited += TICK_S
        except KeyboardInterrupt:
            pass
        self.shutdown()


# ------------------------------------------------------------------ entry points

def acquire(home: Path):
    """The supervisor lock context; SupervisorBusy when another one holds it."""
    folder = home / LOCK_DIR
    folder.mkdir(parents=True, exist_ok=True)
    ctx = job_lock(folder, timeout=0)
    try:
        ctx.__enter__()
    except LockTimeout:
        raise SupervisorBusy() from None
    return ctx


def run(once: bool = False, supervisor: Supervisor | None = None, echo=None) -> int:
    """`atta watch run`: 0 after a clean stop, 2 when another supervisor already runs."""
    home = registry.home()
    try:
        home.mkdir(parents=True, exist_ok=True)
        ctx = acquire(home)
    except SupervisorBusy:
        print(f"Ya hay un supervisor corriendo en esta máquina (lock en {home / LOCK_DIR}). "
              "No arranqué otro.\n— Atta", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"No pude preparar {home}: {exc.strerror or exc}.\n— Atta", file=sys.stderr)
        return 2
    try:
        try:
            stop_file().unlink()
        except OSError:
            pass
        sup = supervisor or Supervisor(log_echo=echo)
        old = []
        if supervisor is None:
            import threading
            if threading.current_thread() is threading.main_thread():
                def _flag(signum, frame):
                    sup.signalled = True
                for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
                    sig = getattr(signal, name, None)
                    if sig is not None:
                        try:
                            old.append((sig, signal.signal(sig, _flag)))
                        except (ValueError, OSError):
                            pass
        try:
            sup.serve(once=once)
        finally:
            for sig, previous in old:
                try:
                    signal.signal(sig, previous)
                except (ValueError, OSError):
                    pass
    finally:
        ctx.__exit__(None, None, None)
    return 0


# ------------------------------------------------------------------ status

def read_status(now: float | None = None, alive=pid_alive) -> tuple[bool, dict | None, str]:
    """(alive, heartbeat, reason). Alive = fresh heartbeat (<= 3 × interval) of a live pid."""
    now = time.time() if now is None else now
    try:
        data = json.loads(status_file().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except FileNotFoundError:
        return False, None, "no hay latido (el supervisor nunca corrió en esta máquina)"
    except (OSError, ValueError):
        return False, None, "el latido no se puede leer"
    if data.get("stopped"):
        return False, data, "se detuvo limpiamente"
    interval = data.get("interval_s") if isinstance(data.get("interval_s"), (int, float)) else 60
    last = data.get("updated_ts") if data.get("stopping") else data.get("last_pass_ts")
    if not isinstance(last, (int, float)) or now - last > 3 * interval:
        return False, data, f"la última vuelta fue hace más de {3 * interval:g} s"
    if not alive(data.get("pid")):
        return False, data, f"el proceso {data.get('pid')} ya no existe"
    return True, data, ""
