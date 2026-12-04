"""`atta watch`: the machine's projects (watch.json) and, later, the supervisor that keeps them working.

Subcommands: `add [ruta] [--name X]`, `remove <nombre|ruta>`, `list`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import registry

OK, NEGATIVE, REFUSED = 0, 1, 2


def _err(msg: str) -> int:
    print(msg, file=sys.stderr)
    return REFUSED


def cmd_add(args, cfg, jobs) -> int:
    path = Path(args.path).expanduser() if args.path else Path(args.root)
    if not path.is_dir():
        return _err(f"No existe la carpeta {path}.")
    try:
        entry, outcome = registry.add(path, args.name)
    except registry.RegistryError as exc:
        return _err(str(exc))
    text = {
        "added": f"Registré «{entry['name']}» ({entry['path']}) en {registry.watch_file()}.",
        "renamed": f"Ahora {entry['path']} se llama «{entry['name']}».",
        "unchanged": f"«{entry['name']}» ({entry['path']}) ya estaba registrado; no cambié nada.",
    }[outcome]
    print(f"{text}\n— Atta")
    return OK


def cmd_remove(args, cfg, jobs) -> int:
    try:
        entry = registry.remove(args.ref)
    except registry.RegistryError as exc:
        return _err(str(exc))
    print(f"Quité «{entry['name']}» ({entry['path']}) de {registry.watch_file()}. "
          "No toqué el proyecto.\n— Atta")
    return OK


def cmd_list(args, cfg, jobs) -> int:
    try:
        reg = registry.load()
    except registry.RegistryError as exc:
        return _err(str(exc))
    if not reg["projects"]:
        print(f"No hay proyectos registrados en {registry.watch_file()}. Regístralos con "
              "`atta init` o `atta watch add`.\n— Atta")
        return OK
    width = max(len(p["name"]) for p in reg["projects"])
    lines = [f"Proyectos de esta máquina ({registry.watch_file()}):"]
    for p in reg["projects"]:
        missing = "" if Path(p["path"]).is_dir() else "  (no existe)"
        lines.append(f"  {p['name']:<{width}}  {p['path']}{missing}")
    print("\n".join(lines + ["— Atta"]))
    return OK


def register(subparsers) -> None:
    """Add `atta watch` to the `atta` subparsers."""
    p = subparsers.add_parser(
        "watch", help="Proyectos de esta máquina (watch.json) y su supervisor.",
        description="Gestiona la lista de proyectos de esta máquina (watch.json, fuera de los "
                    "repositorios; carpeta: $ATTA_HOME o la de configuración del usuario).",
        epilog="Códigos de salida: 0 ok, 2 rechazado.")
    p.set_defaults(tolerates_bad_config=True)
    sub = p.add_subparsers(dest="watch_command", metavar="<subcomando>", required=True)

    a = sub.add_parser("add", help="Registra un proyecto (por defecto, el actual).",
                       description="Registra un checkout en watch.json. Sin --name usa el nombre "
                                   "de la carpeta (con -2, -3… si ya está tomado); con --name, "
                                   "a un proyecto ya registrado le cambia el nombre.")
    a.add_argument("path", nargs="?", help="carpeta del proyecto (por defecto, el actual)")
    a.add_argument("--name", help="nombre del proyecto en el hormiguero y en `atta watch`")
    a.set_defaults(func=cmd_add, tolerates_bad_config=True)

    r = sub.add_parser("remove", help="Quita un proyecto de la lista (no toca el proyecto).")
    r.add_argument("ref", metavar="nombre|ruta")
    r.set_defaults(func=cmd_remove, tolerates_bad_config=True)

    lst = sub.add_parser("list", help="Muestra los proyectos registrados.")
    lst.set_defaults(func=cmd_list, tolerates_bad_config=True)
