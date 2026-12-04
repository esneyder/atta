"""`atta watch`: the machine's projects (watch.json) and the supervisor that keeps them working.

Subcommands: `add [ruta] [--name X]`, `remove <nombre|ruta>`, `list`, `run [--once]` (the
supervisor, what the service runs), `status`, `install [--no-start] [--dry-run]`,
`uninstall [--dry-run]`, `print-service`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import registry, service, supervisor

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


def cmd_run(args, cfg, jobs) -> int:
    return supervisor.run(once=args.once, echo=None if args.once else _echo)


def _echo(line: str) -> None:
    print(line, flush=True)


def cmd_status(args, cfg, jobs) -> int:
    alive, data, reason = supervisor.read_status()
    if data is None:
        print(f"El supervisor está detenido: {reason}. Instálalo con `atta watch install`.\n— Atta")
        return NEGATIVE
    lines = []
    if alive and data.get("stopping"):
        lines.append(f"El supervisor se está deteniendo (pid {data.get('pid')}): espera a que los "
                     "conductores terminen sus agentes.")
    elif alive:
        lines.append(f"El supervisor está vivo (pid {data.get('pid')}, vuelta {data.get('passes')}, "
                     f"última a las {data.get('last_pass_at')}, cada {data.get('interval_s')} s).")
    else:
        lines.append(f"El supervisor está detenido: {reason} (última vuelta: "
                     f"{data.get('last_pass_at') or 'ninguna'}).")
    projects = data.get("projects") or {}
    if projects:
        width = max(len(n) for n in projects)
        lines.append("Proyectos:" if alive else "Proyectos (último estado conocido):")
        for name, info in projects.items():
            detail = f"  — {info.get('detail')}" if info.get("detail") else ""
            lines.append(f"  {name:<{width}}  {info.get('state')}{detail}  ({info.get('path')})")
    else:
        lines.append("No hay proyectos registrados (`atta watch add`).")
    board = data.get("board") or {}
    if board.get("url"):
        lines.append(f"Hormiguero: {board.get('state')} en {board['url']}")
    print("\n".join(lines + ["— Atta"]))
    return OK if alive else NEGATIVE


def _register_current(root: Path) -> str:
    if not (Path(root) / "atta").is_dir():
        return f"{root} no es un proyecto Atta (no tiene atta/); no lo registré."
    try:
        entry, outcome = registry.add(root)
    except registry.RegistryError as exc:
        return f"No pude registrar {root}: {exc}"
    verb = "ya estaba registrado" if outcome == "unchanged" else "registrado"
    return f"Proyecto «{entry['name']}» {verb} en {registry.watch_file()}."


def cmd_install(args, cfg, jobs, runner=None, spec=None, platform=None) -> int:
    spec = spec or service.current_spec()
    plan = service.plan_install(service.os_family(platform), spec, start=not args.no_start)
    if args.dry_run:
        has = (Path(args.root) / "atta").is_dir()
        print("\n".join(["Simulación: no escribí ni ejecuté nada.",
                         *service.describe(plan),
                         "Registraría el proyecto actual en watch.json." if has else
                         "El directorio actual no es un proyecto Atta: no registraría nada.",
                         "— Atta"]))
        return OK
    registered = _register_current(args.root)
    try:
        service.execute_install(plan, runner or service.default_runner, log_dir=spec.log_dir)
    except service.ServiceError as exc:
        left = [str(path) for path, _t, _e in plan.files if path.exists()]
        extra = (f"\nQuedó escrito {', '.join(left)}. Para quitarlo: `atta watch uninstall`."
                 if left else "")
        return _err(f"{exc}{extra}\n— Atta")
    started = "No lo arranqué (--no-start)." if args.no_start else "Servicio arrancado."
    print("\n".join([f"Instalé el servicio de Atta en {plan.main_file}. {started}", registered,
                     *plan.hints, "Mira el estado con `atta watch status`.", "— Atta"]))
    return OK


def cmd_uninstall(args, cfg, jobs, runner=None, spec=None, platform=None) -> int:
    spec = spec or service.current_spec()
    plan = service.plan_uninstall(service.os_family(platform), spec)
    if args.dry_run:
        print("\n".join(["Simulación: no borré ni ejecuté nada.", *service.describe(plan),
                         "— Atta"]))
        return OK
    try:
        service.execute_uninstall(plan, runner or service.default_runner)
    except service.ServiceError as exc:
        return _err(f"{exc}\n— Atta")
    print(f"Quité el servicio de Atta ({plan.main_file}). No toqué watch.json ni los proyectos.\n— Atta")
    return OK


def cmd_print_service(args, cfg, jobs, spec=None, platform=None) -> int:
    spec = spec or service.current_spec()
    family = service.os_family(platform)
    plan = service.plan_install(family, spec, start=True)
    lines = [f"Definición del servicio para este sistema ({family}); instálala a mano o con "
             "`atta watch install`.", *service.describe(plan)]
    print("\n".join(lines + ["— Atta"]))
    return OK


def register(subparsers) -> None:
    """Add `atta watch` to the `atta` subparsers."""
    p = subparsers.add_parser(
        "watch", help="Proyectos de esta máquina (watch.json), su supervisor y su servicio.",
        description="Gestiona la lista de proyectos de esta máquina (watch.json, fuera de los "
                    "repositorios; carpeta: $ATTA_HOME o la de configuración del usuario) y el "
                    "supervisor que mantiene un `atta work` por proyecto y el hormiguero "
                    "unificado (`atta-board --machine`). Primer uso: `atta init` y luego "
                    "`atta watch install`.",
        epilog="Subcomandos: add, remove, list (la lista); run (el supervisor, lo que corre el "
               "servicio), status (latido), install, uninstall, print-service (servicio de "
               "usuario: LaunchAgent, systemd --user o tarea de Windows). "
               "Códigos de salida: 0 ok, 1 `status`: supervisor detenido, 2 rechazado.")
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

    run = sub.add_parser(
        "run", help="Supervisor en primer plano (lo que corre el servicio).",
        description="Un supervisor por máquina: en cada vuelta relee watch.json, mantiene un "
                    "`atta work` por proyecto y el hormiguero unificado, y escribe el latido "
                    "(watch-status.json) y el registro (watch.log) en la carpeta de Atta. Para "
                    "detenerlo: Ctrl+C, SIGTERM o crear el archivo watch.stop en esa carpeta; "
                    "espera a que los conductores terminen sus agentes. Sale 2 si ya hay otro.")
    run.add_argument("--once", action="store_true",
                     help="una sola vuelta y salir (los hijos siguen corriendo)")
    run.set_defaults(func=cmd_run, tolerates_bad_config=True)

    st = sub.add_parser("status", help="Dice si el supervisor está vivo y qué hace cada proyecto.",
                        description="Lee el latido. Sale 0 si el supervisor está vivo, 1 si está "
                                    "detenido (sin latido, latido viejo de más de 3 intervalos o "
                                    "proceso inexistente).")
    st.set_defaults(func=cmd_status, tolerates_bad_config=True)

    ins = sub.add_parser("install", help="Instala y arranca el servicio de usuario.",
                         description="Crea el servicio de usuario (macOS LaunchAgent, Linux "
                                     "systemd --user, Windows tarea al iniciar sesión), lo arranca "
                                     "y registra el proyecto actual si es un proyecto Atta. Se "
                                     "puede repetir: reescribe la definición y recarga.")
    ins.add_argument("--no-start", action="store_true", help="escribe la definición sin cargarla")
    ins.add_argument("--dry-run", action="store_true",
                     help="muestra archivo, contenido y comandos sin escribir ni ejecutar")
    ins.set_defaults(func=cmd_install, tolerates_bad_config=True)

    un = sub.add_parser("uninstall", help="Detiene y quita el servicio de usuario.",
                        description="Detiene el servicio y borra su definición. No toca "
                                    "watch.json ni los proyectos.")
    un.add_argument("--dry-run", action="store_true", help="muestra qué haría sin hacerlo")
    un.set_defaults(func=cmd_uninstall, tolerates_bad_config=True)

    ps = sub.add_parser("print-service", help="Imprime la definición del servicio de este sistema.",
                        description="Imprime la definición del servicio para este sistema con las "
                                    "rutas de esta máquina y los comandos para instalarla a mano.")
    ps.set_defaults(func=cmd_print_service, tolerates_bad_config=True)
