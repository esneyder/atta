"""The machine's list of Atta projects: `watch.json`, outside every repository.

It describes the machine, not a project: which checkouts the supervisor (`atta watch run`) keeps
working and the unified board (`atta-board --machine`) shows. Its folder is `$ATTA_HOME`, else
`%APPDATA%\\atta` on Windows and `$XDG_CONFIG_HOME/atta` (or `~/.config/atta`) elsewhere.

Format (a bare path string is also accepted as a project; its name is the folder's):

    {"interval_s": 60, "board_port": 8765,
     "projects": [{"path": "/abs/checkout", "name": "checkout"}]}

Names are unique: they identify a project on the board and in `atta watch`.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from .lock import LockTimeout, job_lock

ENV_HOME = "ATTA_HOME"
WATCH_NAME = "watch.json"
DEFAULT_INTERVAL_S = 60
MIN_INTERVAL_S = 10
DEFAULT_BOARD_PORT = 8765
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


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
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
