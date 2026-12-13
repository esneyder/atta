"""The factory's own account: `atta account` and the environment the conductor gives its agents.

Without a link the factory inherits the session you are logged into (unchanged behaviour). With
one, `runner.run_agent` first drops every inherited credential variable of the provider and then
sets the link's, so a variable left in your shell never wins without you noticing.

The links describe the machine, not a project (the agents read `atta/config.json` and it travels
through git): `$ATTA_HOME/accounts.json`, next to `watch.json`, written readable by its owner only
(0600 on POSIX) because a token or API key may live there:

    {"version": 1,
     "links": {"claude": {"method": "login", "config_dir": "/abs/accounts/claude",
                          "account": "fabrica@empresa.co", "linked_at": "2026-...Z"}}}

`method` is login (the provider's own login, kept in `config_dir`), token or api-key (`secret`).
Every method uses its own `config_dir`, so your personal login is never a silent fallback.

Providers live in PROVIDERS; only `claude` exists today. A new one whose CLI can log in, log out
and report its session as JSON is one more Provider entry: methods, the variables it scrubs, the
variables a link sets, and those three commands. A provider without them needs its own flow, and
the runner that launches it (today `runner.run_agent`, Claude only) applies factory_env for it.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

from . import registry
from .lock import LockTimeout, job_lock

ACCOUNTS_NAME = "accounts.json"
VERSION = 1
PROBE_TIMEOUT_S = 30
OK, NEGATIVE, REFUSED = 0, 1, 2


class AccountsError(ValueError):
    """accounts.json is unreadable or invalid, or the requested change is refused."""


@dataclass(frozen=True)
class Provider:
    name: str
    label: str                                   # how a person calls it
    methods: tuple[str, ...]                     # first is the default
    scrub: tuple[str, ...]                       # inherited variables dropped when linked
    secret_vars: Mapping[str, str]               # method -> variable that carries `secret`
    folder_var: str                              # variable that names the link's config_dir
    command: Callable[[], list[str]]             # argv prefix of the provider's CLI
    status_args: tuple[str, ...]                 # prints the session as JSON
    logout_args: tuple[str, ...]
    login_args: Callable[[bool, str | None], list[str]]   # (console, email) -> args
    read_status: Callable[[dict], tuple[bool, str | None, str | None]]  # logged in, account, how
    secret_hint: Mapping[str, str] = field(default_factory=dict)

    def env(self, link: Mapping) -> dict:
        env = {self.folder_var: str(link["config_dir"])}
        var = self.secret_vars.get(link["method"])
        if var:
            env[var] = str(link["secret"])
        return env


def _claude_command() -> list[str]:
    from . import runner  # runner imports this module
    return runner.command()


def _claude_login(console: bool, email: str | None) -> list[str]:
    return ["auth", "login", *(["--console"] if console else []),
            *(["--email", email] if email else [])]


def _claude_status(data: dict) -> tuple[bool, str | None, str | None]:
    return bool(data.get("loggedIn")), data.get("email") or None, data.get("authMethod") or None


CLAUDE = Provider(
    name="claude",
    label="Claude Code",
    methods=("login", "token", "api-key"),
    scrub=("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
           "CLAUDE_CONFIG_DIR"),
    secret_vars={"token": "CLAUDE_CODE_OAUTH_TOKEN", "api-key": "ANTHROPIC_API_KEY"},
    folder_var="CLAUDE_CONFIG_DIR",
    command=_claude_command,
    status_args=("auth", "status", "--json"),
    logout_args=("auth", "logout"),
    login_args=_claude_login,
    read_status=_claude_status,
    secret_hint={"token": "Pega el token que imprimió `claude setup-token` (con la cuenta de la "
                          "fábrica): ",
                 "api-key": "Pega la API key de Anthropic Console para la fábrica: "},
)
PROVIDERS = {CLAUDE.name: CLAUDE}


# ---------------------------------------------------------------- storage

def accounts_file() -> Path:
    return registry.home() / ACCOUNTS_NAME


def default_config_dir(provider: str) -> Path:
    return registry.home() / "accounts" / provider


def _check(data, path) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("links", {}), dict):
        raise AccountsError(f"{path} no tiene la forma esperada ({{\"links\": {{...}}}}).")
    for name, link in data.get("links", {}).items():
        provider = PROVIDERS.get(name)
        if provider is None:
            raise AccountsError(f"{path}: proveedor desconocido «{name}».")
        if not isinstance(link, dict) or link.get("method") not in provider.methods:
            raise AccountsError(f"{path}: el enlace de {name} no tiene un método válido "
                                f"({', '.join(provider.methods)}).")
        folder = link.get("config_dir")
        if not isinstance(folder, str) or not folder or not os.path.isabs(folder):
            raise AccountsError(f"{path}: el enlace de {name} no tiene un config_dir absoluto.")
        if link["method"] in provider.secret_vars and not (
                isinstance(link.get("secret"), str) and link["secret"]):
            raise AccountsError(f"{path}: el enlace de {name} ({link['method']}) no tiene "
                                "secreto.")
    return data


def load() -> dict:
    """The links ({} when accounts.json is missing). AccountsError when it cannot be trusted."""
    path = accounts_file()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": VERSION, "links": {}}
    except UnicodeDecodeError:
        raise AccountsError(f"{path} no está en UTF-8.") from None
    except OSError as exc:
        raise AccountsError(f"No pude leer {path}: {exc.strerror or exc}.") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AccountsError(f"{path} no es JSON válido (línea {exc.lineno}).") from None
    data = _check(data, path)
    data.setdefault("links", {})
    return data


def link_for(provider: str) -> dict | None:
    return load()["links"].get(provider)


def _save(data: dict) -> None:
    path = accounts_file()
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # A token or API key may live here: born readable by its owner only (POSIX). A leftover tmp
    # would keep its old mode, so it goes first; on any failure the tmp (with the secret) goes too.
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise



def _change(mutate) -> object:
    folder = registry.home()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with job_lock(folder, timeout=10):
            data = load()
            result = mutate(data["links"])
            data["version"] = VERSION
            _save(data)
            return result
    except LockTimeout as exc:
        raise AccountsError(f"Otro proceso de Atta está usando {folder}; reintenta.") from exc


def save_link(provider: str, link: dict) -> None:
    link = {**link, "linked_at": link.get("linked_at") or
            datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    _check({"links": {provider: link}}, accounts_file())
    _change(lambda links: links.__setitem__(provider, link))


def remove_link(provider: str) -> dict | None:
    return _change(lambda links: links.pop(provider, None))


# ---------------------------------------------------------------- environment

def factory_env(base: Mapping[str, str], provider: str = "claude") -> dict:
    """`base` with the provider's linked account applied; `base` as is when there is no link."""
    env = dict(base)
    link = link_for(provider)
    if link is None:
        return env
    spec = PROVIDERS[provider]
    for var in spec.scrub:
        env.pop(var, None)
    env.update(spec.env(link))
    return env


def _linked_env(spec: Provider, link: Mapping) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in spec.scrub}
    env.update(spec.env(link))
    return env


def probe(spec: Provider, env: Mapping[str, str]) -> dict:
    """The provider's own session report (`claude auth status --json`) for `env`.

    {"logged_in": bool, "account": str|None, "auth_method": str|None, "error": str|None}."""
    argv = [*spec.command(), *spec.status_args]
    out = {"logged_in": False, "account": None, "auth_method": None, "error": None}
    try:
        done = subprocess.run(argv, env=dict(env), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=PROBE_TIMEOUT_S)
    except FileNotFoundError:
        out["error"] = f"no encontré {argv[0]}"
        return out
    except (OSError, subprocess.TimeoutExpired) as exc:
        out["error"] = f"{argv[0]} auth status falló: {exc}"
        return out
    try:
        data = json.loads(done.stdout or "")
    except json.JSONDecodeError:
        out["error"] = (done.stderr or done.stdout or "respuesta vacía").strip()[:200]
        return out
    if not isinstance(data, dict):
        out["error"] = "respuesta inesperada"
        return out
    out["logged_in"], out["account"], out["auth_method"] = spec.read_status(data)
    return out


# ---------------------------------------------------------------- command

def _mask(secret: str) -> str:
    return "…" + secret[-4:] if len(secret) >= 8 else "…"


def _describe(spec: Provider, link: Mapping | None, live: dict) -> dict:
    view = {"provider": spec.name, "linked": link is not None, "method": None,
            "config_dir": None, "account": live.get("account"), "logged_in": live["logged_in"],
            "auth_method": live.get("auth_method"), "error": live.get("error")}
    if link is not None:
        view.update(method=link["method"], config_dir=link["config_dir"],
                    linked_at=link.get("linked_at"))
        view["account"] = live.get("account") or link.get("account")
        if link["method"] in spec.secret_vars:
            view["secret"] = _mask(link["secret"])
    return view


def _status(args) -> int:
    links = load()["links"]
    views = {}
    for name, spec in PROVIDERS.items():
        if args.provider and name != args.provider:
            continue
        link = links.get(name)
        env = _linked_env(spec, link) if link else dict(os.environ)
        views[name] = _describe(spec, link, probe(spec, env))
    if args.json:
        print(json.dumps(views, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for view in views.values():
            print(_render(view))
    broken = any(v["linked"] and not v["logged_in"] for v in views.values())
    return NEGATIVE if broken else OK


def _render(v: dict) -> str:
    who = v["account"] or v["auth_method"] or "sin datos de la cuenta"
    if not v["linked"]:
        active = who if v["logged_in"] else "sin sesión"
        return (f"Cuenta de la fábrica ({v['provider']}): sin enlace; usa la sesión activa de "
                f"{PROVIDERS[v['provider']].label} ({active}).\n"
                f"  Para darle su propia cuenta: atta account link {v['provider']}")
    lines = [f"Cuenta de la fábrica ({v['provider']}): enlazada por {v['method']} ({who})."]
    lines.append(f"  carpeta: {v['config_dir']}")
    if v.get("secret"):
        lines.append(f"  secreto: {v['secret']}")
    if v["logged_in"]:
        lines.append(f"  sesión: activa ({v['auth_method'] or 'desconocido'})")
    else:
        why = f": {v['error']}" if v.get("error") else ""
        lines.append(f"  sesión: la carpeta enlazada no tiene sesión{why}. Los jobs fallarán; "
                     f"vuelve a enlazar con atta account link {v['provider']} --relogin")
    return "\n".join(lines)


def _read_secret(spec: Provider, method: str, from_stdin: bool) -> str:
    if from_stdin:
        secret = sys.stdin.readline()
    elif sys.stdin is not None and sys.stdin.isatty():
        secret = getpass.getpass(spec.secret_hint.get(method, "Secreto: "))
    else:
        raise AccountsError("No hay terminal para pedir el secreto; pásalo con --secret-stdin.")
    secret = secret.strip()
    if not secret or any(ch.isspace() for ch in secret):
        raise AccountsError("El secreto está vacío o tiene espacios.")
    return secret


def _run_interactive(argv: list[str], env: Mapping[str, str]) -> int:
    try:
        return subprocess.run(argv, env=dict(env)).returncode
    except FileNotFoundError:
        raise AccountsError(f"No encontré {argv[0]}.") from None


def _link(args) -> int:
    spec = PROVIDERS[args.provider]
    method = args.method or spec.methods[0]
    if method not in spec.methods:
        raise AccountsError(f"{spec.name} no admite el método {method} "
                            f"({', '.join(spec.methods)}).")
    secret_method = method in spec.secret_vars
    if args.secret_stdin and not secret_method:
        raise AccountsError("--secret-stdin solo se usa con --method token o api-key.")
    if secret_method and (args.console or args.email or args.relogin):
        raise AccountsError("--console, --email y --relogin solo se usan con --method login.")
    folder = Path(args.config_dir).expanduser().resolve() if args.config_dir \
        else default_config_dir(spec.name)
    link = {"method": method, "config_dir": str(folder)}
    if secret_method:
        link["secret"] = _read_secret(spec, method, args.secret_stdin)
    if not folder.is_dir():
        # Only a folder Atta creates is narrowed to its owner: never chmod one you named.
        folder.mkdir(parents=True)
        if os.name != "nt":
            os.chmod(folder, 0o700)
    env = _linked_env(spec, link)
    personal = probe(spec, dict(os.environ))
    if not secret_method:
        live = probe(spec, env)
        if live["logged_in"] and args.relogin:
            if _run_interactive([*spec.command(), *spec.logout_args], env) != 0:
                raise AccountsError("No pude cerrar la sesión que ya tenía la carpeta.")
            live = probe(spec, env)
            if live["logged_in"]:
                raise AccountsError("La carpeta sigue con sesión después del logout.")
        if live["logged_in"]:
            print(f"La carpeta {folder} ya tiene sesión ({live['account'] or 'sin correo'}); "
                  "la reutilizo.")
        else:
            argv = [*spec.command(), *spec.login_args(args.console, args.email)]
            print(f"Abriendo el login de {spec.label} para la fábrica (carpeta {folder}). "
                  "Entra con la cuenta que quieres para la fábrica, no con la tuya.")
            sys.stdout.flush()
            if _run_interactive(argv, env) != 0:
                raise AccountsError("El login no terminó bien.")
    live = probe(spec, env)
    if not live["logged_in"]:
        why = f" ({live['error']})" if live.get("error") else ""
        raise AccountsError(f"{spec.label} no reconoce la cuenta de la fábrica{why}.")
    same = (live["account"] and personal["logged_in"]
            and live["account"].lower() == (personal["account"] or "").lower())
    if same and not args.allow_same:
        raise AccountsError(
            f"{live['account']} es la misma cuenta que tu sesión activa. Vuelve a correr con "
            "--relogin y entra con la otra cuenta, o usa --allow-same si es lo que quieres.")
    link["account"] = live["account"]
    previous = link_for(spec.name)
    save_link(spec.name, link)
    who = live["account"] or live["auth_method"] or "cuenta sin correo"
    if previous:
        print(f"Reemplacé el enlace anterior ({previous['method']}).")
    print(f"Listo: la fábrica usa {who} en {spec.label} ({method}"
          + (f", {_mask(link['secret'])}" if secret_method else "") + ").")
    print(f"  carpeta: {folder}")
    print("  Los jobs que arranquen desde ahora la usan; tu sesión personal no cambia.")
    if secret_method:
        print(f"  {spec.label} acepta el secreto sin probarlo contra el servidor: si es inválido, "
              "lo verás en el primer job.")
    return OK


def _unlink(args) -> int:
    spec = PROVIDERS[args.provider]
    link = link_for(spec.name)
    if link is None:
        raise AccountsError(f"La fábrica no tiene cuenta enlazada para {spec.name}.")
    if args.logout:
        if _run_interactive([*spec.command(), *spec.logout_args], _linked_env(spec, link)) != 0:
            raise AccountsError("No pude cerrar la sesión de la carpeta; no quité el enlace.")
    remove_link(spec.name)
    print(f"Quité el enlace de {spec.name}: la fábrica vuelve a usar la sesión activa de "
          f"{spec.label}.")
    if not args.logout:
        print(f"  La carpeta {link['config_dir']} sigue ahí; bórrala si ya no la necesitas.")
    return OK


def cmd_account(args, cfg, jobs) -> int:
    action = getattr(args, "account_action", None) or "status"
    try:
        if action == "status":
            if not hasattr(args, "provider"):
                args.provider = None
            return _status(args)
        if action == "link":
            return _link(args)
        return _unlink(args)
    except AccountsError as exc:
        tail = " No enlacé nada." if action == "link" else ""
        print(f"{exc}{tail}", file=sys.stderr)
        return REFUSED
    except OSError as exc:
        print(f"No pude leer o escribir en {registry.home()}: {exc.strerror or exc}.",
              file=sys.stderr)
        return REFUSED


def register(subparsers) -> None:
    """Add `atta account` (status / link / unlink) to the `atta` CLI."""
    names = sorted(PROVIDERS)
    p = subparsers.add_parser(
        "account", help="Enlaza la fábrica a su propia cuenta (por defecto usa tu sesión activa).",
        description="Sin acción o con status, dice qué cuenta usa la fábrica y si tiene sesión "
                    "(sale 1 si hay enlace sin sesión). link la enlaza a otra cuenta y unlink "
                    "vuelve a la sesión activa. El enlace es de la máquina: vive en "
                    f"$ATTA_HOME/{ACCOUNTS_NAME} (solo legible por ti), no en el repo.",
        epilog="Proveedores: " + ", ".join(names) + ". Métodos de claude: login (claude auth "
               "login en una carpeta propia), token (claude setup-token) y api-key.")
    p.add_argument("--json", action="store_true",
                   help="imprime el estado en JSON (sin secretos); no escribe nada")
    p.set_defaults(func=cmd_account, account_action=None, tolerates_bad_config=True)
    sub = p.add_subparsers(dest="account_action", metavar="<acción>")
    s = sub.add_parser("status", help="Qué cuenta usa la fábrica y si tiene sesión.")
    s.add_argument("provider", nargs="?", choices=names, metavar="<proveedor>")
    # SUPPRESS: `atta account --json status` keeps the parent's --json instead of resetting it.
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="imprime en JSON (sin secretos)")
    lk = sub.add_parser(
        "link", help="Enlaza la fábrica a otra cuenta del proveedor.",
        description="login (por defecto) abre el login del proveedor con una carpeta propia "
                    "($ATTA_HOME/accounts/<proveedor>) y comprueba la sesión; token y api-key "
                    "piden el secreto sin mostrarlo. Rechaza la misma cuenta que tu sesión "
                    "activa salvo con --allow-same. Si algo falla, no enlaza nada.")
    lk.add_argument("provider", choices=names, metavar="<proveedor>")
    lk.add_argument("--method", choices=sorted({m for s_ in PROVIDERS.values()
                                                for m in s_.methods}),
                    help="login (por defecto), token o api-key")
    lk.add_argument("--config-dir", metavar="<carpeta>",
                    help="carpeta de configuración de la fábrica (por defecto "
                         "$ATTA_HOME/accounts/<proveedor>)")
    lk.add_argument("--console", action="store_true",
                    help="login: usa Anthropic Console (facturación por API) en vez de la "
                         "suscripción")
    lk.add_argument("--email", metavar="<correo>", help="login: correo sugerido en la página")
    lk.add_argument("--relogin", action="store_true",
                    help="login: cierra la sesión que ya tenga la carpeta y vuelve a entrar")
    lk.add_argument("--secret-stdin", action="store_true",
                    help="token/api-key: lee el secreto de la entrada estándar")
    lk.add_argument("--allow-same", action="store_true",
                    help="acepta la misma cuenta que tu sesión activa")
    u = sub.add_parser("unlink", help="Quita el enlace; la fábrica vuelve a tu sesión activa.")
    u.add_argument("provider", choices=names, metavar="<proveedor>")
    u.add_argument("--logout", action="store_true",
                   help="cierra también la sesión de la carpeta de la fábrica")
