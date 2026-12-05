"""The machine's user service for `atta watch run`: LaunchAgent (macOS), systemd --user (Linux),
Task Scheduler task (Windows).

The `render_*` and `plan_*` functions are pure (they only read their arguments), so every OS is
testable anywhere. Running commands goes through one injectable runner: `runner(argv) ->
(returncode, stdout, stderr)`.
"""

from __future__ import annotations

import os
import plistlib
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from . import registry

LAUNCHD_LABEL = "dev.atta.watch"
SYSTEMD_UNIT = "atta-watch.service"
WINDOWS_TASK = "AttaWatch"
WATCH_ARGS = ["-m", "atta.spine.cli", "watch", "run"]


@dataclass
class Spec:
    """Everything a definition needs, gathered once from the environment."""
    python: str
    pythonpath: str
    path: str
    atta_home: str | None
    log_dir: str
    home: str                 # registry.home(): where wrappers and logs live
    user: str = ""            # Windows: DOMAIN\user
    uid: int = 0              # macOS: gui/<uid>
    config_home: str = ""     # Linux: XDG_CONFIG_HOME or ~/.config
    user_home: str = ""       # macOS: ~


def current_spec(environ=None) -> Spec:
    env = os.environ if environ is None else environ
    home = registry.home()
    xdg = (env.get("XDG_CONFIG_HOME") or "").strip()
    domain, user = env.get("USERDOMAIN", ""), env.get("USERNAME") or env.get("USER") or ""
    return Spec(
        python=sys.executable,
        pythonpath=str(Path(__file__).resolve().parents[2]),
        path=env.get("PATH", ""),
        atta_home=(env.get("ATTA_HOME") or "").strip() or None,
        log_dir=str(home / "logs"), home=str(home),
        user=f"{domain}\\{user}" if domain and user else user,
        uid=os.getuid() if hasattr(os, "getuid") else 0,
        config_home=xdg or str(Path.home() / ".config"),
        user_home=str(Path.home()),
    )


def os_family(platform: str | None = None) -> str:
    platform = platform or sys.platform
    if platform == "darwin":
        return "macos"
    if platform.startswith("win"):
        return "windows"
    return "linux"


# ------------------------------------------------------------------ render (pure)

def render_launchd(spec: Spec) -> str:
    env = {"PATH": spec.path, "PYTHONPATH": spec.pythonpath}
    if spec.atta_home:
        env["ATTA_HOME"] = spec.atta_home
    data = {
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [spec.python, *WATCH_ARGS],
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        # Restart after a crash, but not after a clean exit (the stop file ends it on purpose).
        "KeepAlive": {"SuccessfulExit": False},
        # Conductors run in their own session; never let launchd kill them mid-agent when the
        # supervisor stops: the supervisor already asks them to stop gracefully.
        "AbandonProcessGroup": True,
        "StandardOutPath": str(Path(spec.log_dir) / "service.out.log"),
        "StandardErrorPath": str(Path(spec.log_dir) / "service.err.log"),
    }
    return plistlib.dumps(data, sort_keys=False).decode("utf-8")


def _systemd_quote(value: str) -> str:
    return '"' + (value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
                  .replace("$", "$$")) + '"'


def render_systemd(spec: Spec) -> str:
    env = {"PATH": spec.path, "PYTHONPATH": spec.pythonpath}
    if spec.atta_home:
        env["ATTA_HOME"] = spec.atta_home
    lines = [
        "[Unit]",
        "Description=Atta: supervisor de proyectos de esta máquina (atta watch run)",
        "",
        "[Service]",
        "ExecStart=" + " ".join(_systemd_quote(a) for a in [spec.python, *WATCH_ARGS]),
        "Restart=on-failure",
        "RestartSec=10",
        # Only the supervisor: it asks its conductors to stop gracefully, and the default
        # control-group kill would cut them mid-agent after TimeoutStopSec.
        "KillMode=process",
    ]
    lines += [f"Environment={_systemd_quote(f'{k}={v}')}" for k, v in env.items()]
    lines += ["", "[Install]", "WantedBy=default.target", ""]
    return "\n".join(lines)


def windows_python(python: str) -> str:
    """pythonw.exe (no console window) when it sits next to the interpreter, else python."""
    candidate = Path(python).with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else python


def _cmd_value(value: str) -> str:
    return value.replace("%", "%%")  # cmd expands %VAR% even inside quotes


def render_windows_wrapper(spec: Spec, python: str) -> str:
    """The .cmd the task runs. Written as UTF-8 (no BOM) with `chcp 65001` so non-ASCII paths
    survive; every value has its `%` doubled."""
    lines = ["@echo off", "chcp 65001 >nul",
             f'set "PATH={_cmd_value(spec.path)}"',
             f'set "PYTHONPATH={_cmd_value(spec.pythonpath)}"']
    if spec.atta_home:
        lines.append(f'set "ATTA_HOME={_cmd_value(spec.atta_home)}"')
    lines.append(f'"{_cmd_value(python)}" {" ".join(WATCH_ARGS)}')
    return "\r\n".join(lines) + "\r\n"


def render_windows_xml(spec: Spec, wrapper: str) -> str:
    user = escape(spec.user)
    user_id = f"      <UserId>{user}</UserId>\n" if user else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Atta: supervisor de proyectos de esta máquina (atta watch run)</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
{user_id}    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
{user_id}      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>cmd.exe</Command>
      <Arguments>/c ""{escape(wrapper)}""</Arguments>
    </Exec>
  </Actions>
</Task>
"""


# ------------------------------------------------------------------ plans (pure)

@dataclass
class Command:
    argv: list[str]
    ignore_failure: bool = False


@dataclass
class Plan:
    family: str
    files: list[tuple[Path, str, str]] = field(default_factory=list)  # (path, text, encoding)
    commands: list[Command] = field(default_factory=list)
    delete: list[Path] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)

    @property
    def main_file(self) -> Path:
        return self.files[0][0] if self.files else self.delete[0]


def definition_path(family: str, spec: Spec) -> Path:
    if family == "macos":
        return Path(spec.user_home) / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    if family == "linux":
        return Path(spec.config_home) / "systemd" / "user" / SYSTEMD_UNIT
    return Path(spec.home) / "atta-watch-task.xml"


def _wrapper_path(spec: Spec) -> Path:
    return Path(spec.home) / "atta-watch.cmd"


def plan_install(family: str, spec: Spec, start: bool = True) -> Plan:
    plan = Plan(family)
    target = definition_path(family, spec)
    if family == "macos":
        plan.files.append((target, render_launchd(spec), "utf-8"))
        domain = f"gui/{spec.uid}"
        if start:
            plan.commands = [Command(["launchctl", "bootout", f"{domain}/{LAUNCHD_LABEL}"], True),
                             Command(["launchctl", "bootstrap", domain, str(target)])]
        else:
            plan.hints.append(f"Para arrancarlo: launchctl bootstrap {domain} {target}")
    elif family == "linux":
        plan.files.append((target, render_systemd(spec), "utf-8"))
        if start:
            plan.commands = [Command(["systemctl", "--user", "daemon-reload"]),
                             Command(["systemctl", "--user", "enable", "--now", SYSTEMD_UNIT])]
        else:
            plan.hints.append(f"Para arrancarlo: systemctl --user daemon-reload && "
                              f"systemctl --user enable --now {SYSTEMD_UNIT}")
        plan.hints.append("Para que siga corriendo sin sesión abierta: loginctl enable-linger $USER")
    else:
        wrapper = _wrapper_path(spec)
        python = windows_python(spec.python)
        plan.files.append((target, render_windows_xml(spec, str(wrapper)), "utf-16"))
        plan.files.append((wrapper, render_windows_wrapper(spec, python), "utf-8"))
        create = Command(["schtasks", "/Create", "/TN", WINDOWS_TASK, "/XML", str(target), "/F"])
        if start:
            plan.commands = [create, Command(["schtasks", "/Run", "/TN", WINDOWS_TASK])]
        else:  # --no-start: the task is not created at all, so nothing runs at the next logon
            plan.hints.append(
                f"No registré la tarea {WINDOWS_TASK} en el Programador de tareas (--no-start): "
                "no correrá al iniciar sesión hasta que la registres. Para registrarla y "
                f"arrancarla: {_fmt(create.argv)} && schtasks /Run /TN {WINDOWS_TASK}")
    return plan


def plan_uninstall(family: str, spec: Spec) -> Plan:
    plan = Plan(family)
    target = definition_path(family, spec)
    plan.delete.append(target)
    if family == "macos":
        plan.commands = [Command(["launchctl", "bootout", f"gui/{spec.uid}/{LAUNCHD_LABEL}"], True)]
    elif family == "linux":
        plan.commands = [
            Command(["systemctl", "--user", "disable", "--now", SYSTEMD_UNIT], True),
            Command(["systemctl", "--user", "daemon-reload"], True)]
        # daemon-reload must run after the unit file is gone: see uninstall order in `execute`.
    else:
        plan.delete.append(_wrapper_path(spec))
        # No `schtasks /End`: it kills the supervisor at once. The stop file (written by
        # execute_uninstall) makes it stop its conductors gracefully and exit on its own.
        plan.commands = [Command(["schtasks", "/Delete", "/TN", WINDOWS_TASK, "/F"], True)]
        plan.hints.append("El supervisor termina lo que está corriendo y se detiene solo.")
    return plan


# ------------------------------------------------------------------ execution

def default_runner(argv: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return proc.returncode, proc.stdout or "", proc.stderr or ""


class ServiceError(RuntimeError):
    """A command failed or a file could not be written."""


def _fmt(argv: list[str]) -> str:
    return " ".join(shlex.quote(a) if os.name != "nt" else (f'"{a}"' if " " in a else a)
                    for a in argv)


def _run(command: Command, run) -> None:
    code, _out, err = run(command.argv)
    if code != 0 and not command.ignore_failure:
        raise ServiceError(f"Falló el comando: {_fmt(command.argv)}\n"
                           f"{(err or _out).strip() or '(sin mensaje)'}\nSalió con código {code}.")


def execute_install(plan: Plan, run=default_runner, log_dir: str | None = None) -> None:
    if log_dir:  # launchd/systemd do not create the folder of their log files
        try:
            Path(log_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ServiceError(f"No pude crear {log_dir}: {exc.strerror or exc}.") from exc
    for path, text, encoding in plan.files:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding=encoding, newline="") as fh:
                fh.write(text)
            if plan.family == "linux" or plan.family == "macos":
                os.chmod(path, 0o644)
        except OSError as exc:
            raise ServiceError(f"No pude escribir {path}: {exc.strerror or exc}.") from exc
    for command in plan.commands:
        _run(command, run)


def execute_uninstall(plan: Plan, run=default_runner) -> None:
    if plan.family == "windows":
        from . import supervisor
        try:
            supervisor.stop_file().parent.mkdir(parents=True, exist_ok=True)
            supervisor.stop_file().touch()
        except OSError as exc:
            raise ServiceError(f"No pude escribir {supervisor.stop_file()}: "
                               f"{exc.strerror or exc}.") from exc
    stop = [c for c in plan.commands if "daemon-reload" not in c.argv]
    reload_ = [c for c in plan.commands if "daemon-reload" in c.argv]
    for command in stop:
        _run(command, run)
    for path in plan.delete:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ServiceError(f"No pude borrar {path}: {exc.strerror or exc}.") from exc
    for command in reload_:
        _run(command, run)


def describe(plan: Plan) -> list[str]:
    """Human-readable lines: the files with their content, then the commands."""
    lines = []
    for path, text, _enc in plan.files:
        lines += [f"Archivo: {path}", "-----", text.rstrip("\n"), "-----"]
    for path in plan.delete:
        lines.append(f"Borraría: {path}")
    if plan.commands:
        lines.append("Comandos:")
        lines += [f"  {_fmt(c.argv)}" for c in plan.commands]
    lines += plan.hints
    return lines
