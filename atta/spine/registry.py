"""The machine's list of Atta projects: `watch.json`, outside every repository.

It describes the machine, not a project: which checkouts the supervisor (`atta watch run`) keeps
working and the unified board (`atta-board --machine`) shows. Its folder is `$ATTA_HOME`, else
`%APPDATA%\\atta` on Windows and `$XDG_CONFIG_HOME/atta` (or `~/.config/atta`) elsewhere.

Format (a bare path string is also accepted as a project; its name is the folder's):

    {"interval_s": 60, "board_port": 8765,
     "projects": [{"path": "/abs/checkout", "name": "checkout"}],
     "notify": {"system": true, "webhook": null, "remind_hours": 4,
                "mentions": {"ana": "U0123"}}}

`notify` (U11) says how a job waiting for a person is announced; `webhook` may hold a secret URL,
so watch.json is written readable by its owner only (0600 on POSIX). `notify.mentions` is optional:
{github login: Slack member ID}; the webhook text then writes `<@ID>` for that author.

Names are unique: they identify a project on the board and in `atta watch`.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .lock import LockTimeout, job_lock

ENV_HOME = "ATTA_HOME"
WATCH_NAME = "watch.json"
DEFAULT_INTERVAL_S = 60
MIN_INTERVAL_S = 10
DEFAULT_BOARD_PORT = 8765
DEFAULT_REMIND_HOURS = 4
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
LOCAL_HOSTS = ("127.0.0.1", "localhost")


class RegistryError(ValueError):
    """watch.json is unreadable or invalid, or the requested change is refused."""


def home() -> Path:
    """Machine-level folder of Atta (watch.json, the supervisor's heartbeat and logs)."""
    env = (os.environ.get(ENV_HOME) or "").strip()
    if env:
        return Path(env).expanduser()
    if os.name == "nt":
        base = (os.environ.get("APPDATA") or "").strip()
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / "atta"
    xdg = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
    return (Path(xdg) if xdg else Path.home() / ".config") / "atta"


def watch_file() -> Path:
    return home() / WATCH_NAME


def _key(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def default_name(path: str | Path) -> str:
    """The checkout's folder name, made safe for a project name."""
    raw = Path(path).expanduser().resolve().name or "proyecto"
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-._") or "proyecto"
    return name[:64]


def _check_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise RegistryError(
            f"Nombre de proyecto inválido: «{name}». Usa letras, números, «.», «_» o «-» "
            "(empieza con letra o número, máximo 64).")
    return name


def _int(data: dict, field: str, default: int, low: int, high: int, where: Path) -> int:
    value = data.get(field, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise RegistryError(f"{where}: «{field}» debe ser un entero entre {low} y {high}.")
    return value


def default_notify() -> dict:
    return {"system": True, "webhook": None, "remind_hours": DEFAULT_REMIND_HOURS}


def check_mentions(data, where) -> dict:
    """`notify.mentions`: {github_login: slack_member_id}, both non-empty strings."""
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise RegistryError(f"{where}: «notify.mentions» debe ser un objeto {{login de GitHub: "
                            "ID de miembro de Slack}.")
    for login, member in data.items():
        if not isinstance(login, str) or not login.strip() or not isinstance(member, str) \
                or not member.strip() or any(c.isspace() for c in member):
            raise RegistryError(f"{where}: «notify.mentions» necesita textos no vacíos "
                                f"(login de GitHub y ID de Slack, sin espacios); revisa «{login}».")
    return dict(data)


def check_webhook(url, where) -> str | None:
    """The URL when it is a valid webhook (https, or http on this machine), None for none."""
    if url is None:
        return None
    parts = host = None
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        host = parts.hostname if parts else None
    except ValueError:                 # e.g. «https://[::1/x»
        parts = host = None
    ok = parts is not None and host and not any(c.isspace() for c in url) and (
        parts.scheme == "https" or (parts.scheme == "http" and host in LOCAL_HOSTS))
    if not ok:
        raise RegistryError(f"{where}: «notify.webhook» debe ser una URL https:// (o null para "
                            "apagarlo).")
    return url


def parse_notify(data, where: Path) -> dict:
    """Normalized `notify` block; defaults when absent, RegistryError when invalid."""
    if data is None:
        return default_notify()
    if not isinstance(data, dict):
        raise RegistryError(f"{where}: «notify» debe ser un objeto.")
    unknown = sorted(set(data) - {"system", "webhook", "remind_hours", "mentions"})
    if unknown:
        raise RegistryError(f"{where}: «notify» no conoce «{unknown[0]}».")
    system = data.get("system", True)
    if not isinstance(system, bool):
        raise RegistryError(f"{where}: «notify.system» debe ser true o false.")
    hours = data.get("remind_hours", DEFAULT_REMIND_HOURS)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) \
            or not math.isfinite(hours) or hours < 0:
        raise RegistryError(f"{where}: «notify.remind_hours» debe ser un número de horas "
                            "mayor o igual a 0 (0 = no repetir).")
    out = {"system": system, "webhook": check_webhook(data.get("webhook"), where),
           "remind_hours": hours}
    mentions = check_mentions(data.get("mentions"), where)
    if mentions:                       # optional: absent (not {}) when nobody is mapped
        out["mentions"] = mentions
    return out


def parse(data, where: Path | None = None) -> dict:
    """Normalized registry from the decoded JSON; RegistryError when invalid."""
    where = where or watch_file()
    if not isinstance(data, dict):
        raise RegistryError(f"{where}: debe ser un objeto JSON.")
    raw = data.get("projects", [])
    if not isinstance(raw, list):
        raise RegistryError(f"{where}: «projects» debe ser una lista.")
    projects, names, paths = [], set(), set()
    for item in raw:
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict) or not isinstance(item.get("path"), str) \
                or not item["path"].strip():
            raise RegistryError(f"{where}: cada proyecto necesita «path» (una ruta absoluta).")
        path = Path(item["path"]).expanduser()
        if not path.is_absolute():
            raise RegistryError(f"{where}: la ruta «{item['path']}» no es absoluta.")
        name = item.get("name")
        name = _check_name(name) if name is not None else default_name(path)
        if name.lower() in names:
            raise RegistryError(f"{where}: el nombre «{name}» está repetido.")
        if _key(path) in paths:
            raise RegistryError(f"{where}: la ruta {path} está repetida.")
        names.add(name.lower())
        paths.add(_key(path))
        projects.append({"path": str(path), "name": name})
    return {
        "interval_s": _int(data, "interval_s", DEFAULT_INTERVAL_S, MIN_INTERVAL_S, 86400, where),
        "board_port": _int(data, "board_port", DEFAULT_BOARD_PORT, 1, 65535, where),
        "projects": projects,
        "notify": parse_notify(data.get("notify"), where),
    }


def load() -> dict:
    """The registry; an empty one when watch.json does not exist."""
    path = watch_file()
    try:
        text = path.read_text(encoding="utf-8-sig")  # tolerates the BOM Notepad adds
    except FileNotFoundError:
        return parse({}, path)
    except UnicodeDecodeError:
        raise RegistryError(
            f"{path} no está en UTF-8 (PowerShell suele guardar en UTF-16). Guárdalo como "
            "UTF-8 y vuelve a intentar.") from None
    except OSError as exc:
        raise RegistryError(f"No pude leer {path}: {exc.strerror or exc}.") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegistryError(f"{path} no es JSON válido (línea {exc.lineno}).") from None
    return parse(data, path)


def _save(reg: dict) -> None:
    path = watch_file()
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    text = json.dumps(reg, ensure_ascii=False, indent=2) + "\n"
    # The webhook URL is a secret: the file is born readable by its owner only (POSIX).
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:  # newlines as write_text did
        fh.write(text)
    os.replace(tmp, path)


def _locked(change):
    """Run change(reg) -> result under the machine lock; save when it returns changed=True."""
    folder = home()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with job_lock(folder, timeout=10):
            reg = load()
            result, changed = change(reg)
            if changed:
                _save(reg)
            return result
    except LockTimeout:
        raise RegistryError(f"{watch_file()} está ocupado por otro proceso; intenta de nuevo.") \
            from None
    except OSError as exc:
        raise RegistryError(f"No pude escribir {watch_file()}: {exc.strerror or exc}.") from exc


def find(reg: dict, ref: str) -> dict | None:
    """Project by name (case-insensitive) or by path."""
    for p in reg["projects"]:
        if p["name"].lower() == ref.lower():
            return p
    try:
        key = _key(ref)
    except (OSError, RuntimeError):
        return None
    return next((p for p in reg["projects"] if _key(p["path"]) == key), None)


def add(path: str | Path, name: str | None = None) -> tuple[dict, str]:
    """Register `path`; returns (entry, outcome) with outcome «added», «renamed» or «unchanged».
    Without `name`, a new project takes its folder name, with -2, -3… when taken."""
    path = Path(path).expanduser().resolve()
    if name is not None:
        _check_name(name)

    def change(reg):
        taken = {p["name"].lower(): p for p in reg["projects"]}
        current = next((p for p in reg["projects"] if _key(p["path"]) == _key(path)), None)
        if current is not None:
            if name is None or name == current["name"]:
                return (current, "unchanged"), False
            other = taken.get(name.lower())
            if other is not None and other is not current:
                raise RegistryError(f"El nombre «{name}» ya es de {other['path']}.")
            current["name"] = name
            return (current, "renamed"), True
        if name is not None:
            if name.lower() in taken:
                raise RegistryError(f"El nombre «{name}» ya es de {taken[name.lower()]['path']}.")
            chosen = name
        else:
            base, chosen, n = default_name(path), default_name(path), 2
            while chosen.lower() in taken:
                suffix = f"-{n}"
                chosen, n = base[:64 - len(suffix)] + suffix, n + 1
        entry = {"path": str(path), "name": chosen}
        reg["projects"].append(entry)
        return (entry, "added"), True

    return _locked(change)


def update_notify(*, system: bool | None = None, webhook: str | None = None,
                  clear_webhook: bool = False, remind_hours: float | None = None,
                  mention: dict | None = None, unmention: tuple = ()) -> dict:
    """Change the `notify` settings under the machine lock; returns the new block. A refused
    value raises RegistryError and changes nothing."""
    where = watch_file()

    def change(reg):
        new = dict(reg["notify"])
        if system is not None:
            new["system"] = system
        if clear_webhook:
            new["webhook"] = None
        if webhook is not None:
            new["webhook"] = webhook
        if remind_hours is not None:
            new["remind_hours"] = int(remind_hours) if float(remind_hours).is_integer() \
                else remind_hours
        if mention or unmention:
            mentions = dict(new.get("mentions") or {})
            for login in unmention:
                for key in [k for k in mentions if k.casefold() == login.casefold()]:
                    del mentions[key]
            for login, member in (mention or {}).items():
                for key in [k for k in mentions if k.casefold() == login.casefold()]:
                    del mentions[key]
                mentions[login] = member
            new["mentions"] = mentions
        reg["notify"] = parse_notify(new, where)
        return reg["notify"], True

    return _locked(change)


def remove(ref: str) -> dict:
    """Unregister a project by name or path; returns its entry."""
    def change(reg):
        entry = find(reg, ref)
        if entry is None:
            raise RegistryError(f"«{ref}» no está registrado en {watch_file()}.")
        reg["projects"].remove(entry)
        return entry, True

    return _locked(change)


if __name__ == "__main__":  # pragma: no cover - debugging aid
    json.dump(load(), sys.stdout, indent=2)
