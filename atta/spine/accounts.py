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
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

from . import github, registry
from .lock import LockTimeout, job_lock

ACCOUNTS_NAME = "accounts.json"
VERSION = 1
PROBE_TIMEOUT_S = 30
# GitHub's login syntax (also the EMU `user_company` form); never starts with a dash.
LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}")
# Variables `gh` reads a token from; the linked account replaces them, never joins them.
GITHUB_TOKEN_VARS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# Non-secret markers: which account and project this environment was prepared for, and how many
# GIT_CONFIG_* entries the process had before Atta appended its own.
MARK_ACCOUNT, MARK_ROOT, MARK_GITCFG = "ATTA_GITHUB_ACCOUNT", "ATTA_GITHUB_ROOT", "ATTA_GITHUB_GITCFG"
MARK_AT = "ATTA_GITHUB_TOKEN_AT"   # when the token in GH_TOKEN was asked (epoch seconds)
# A token lives this long in memory and in a prepared environment: a long-lived process (board,
# conductor) then picks up a renewed `gh auth login`.
TOKEN_TTL_S = 300


def _clock() -> float:
    return time.time()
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
    gh = data.get("github", {})
    if not isinstance(gh, dict):
        raise AccountsError(f"{path}: «github» debe ser un objeto {{\"<proyecto>\": {{...}}}}.")
    for root, link in gh.items():
        if not isinstance(root, str) or not os.path.isabs(root):
            raise AccountsError(f"{path}: el enlace de GitHub «{root}» no usa una ruta absoluta.")
        login = link.get("login") if isinstance(link, dict) else None
        if not isinstance(login, str) or not LOGIN_RE.fullmatch(login):
            raise AccountsError(f"{path}: el enlace de GitHub de {root} no tiene un usuario "
                                "válido.")
    return data


def load() -> dict:
    """The links ({} when accounts.json is missing). AccountsError when it cannot be trusted."""
    path = accounts_file()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"version": VERSION, "links": {}, "github": {}}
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
    data.setdefault("github", {})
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
            result = mutate(data)
            data["version"] = VERSION
            _save(data)
            return result
    except LockTimeout as exc:
        raise AccountsError(f"Otro proceso de Atta está usando {folder}; reintenta.") from exc


def save_link(provider: str, link: dict) -> None:
    link = {**link, "linked_at": link.get("linked_at") or
            datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    _check({"links": {provider: link}}, accounts_file())
    _change(lambda data: data["links"].__setitem__(provider, link))


def remove_link(provider: str) -> dict | None:
    return _change(lambda data: data["links"].pop(provider, None))


def canonical_root(root) -> str:
    return str(Path(root).expanduser().resolve())


def _same_folder(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _stored_key(root, links: Mapping) -> str | None:
    """The key of `links` that names the folder `root`: the exact canonical path, else a stored
    root that is the same directory (another casing on macOS/Windows, a symlink). A stored root
    that no longer exists never matches."""
    key = canonical_root(root)
    if key in links:
        return key
    if not os.path.exists(key):
        return None
    return next((stored for stored in links if _same_folder(stored, key)), None)


def _find_github(root) -> tuple[str, dict | None]:
    """(key the project is stored under or its canonical path, its link or None)."""
    links = load()["github"]
    stored = _stored_key(root, links)
    return (stored, links[stored]) if stored else (canonical_root(root), None)


def github_link(root) -> dict | None:
    """The GitHub account linked to the project at `root` ({"login", "linked_at"}) or None."""
    return _find_github(root)[1]


def save_github_link(root, login: str) -> None:
    link = {"login": login,
            "linked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    _check({"github": {canonical_root(root): link}}, accounts_file())

    def put(data):
        key = _stored_key(root, data["github"]) or canonical_root(root)
        data["github"][key] = link
    _change(put)


def remove_github_link(root) -> dict | None:
    def drop(data):
        key = _stored_key(root, data["github"])
        return data["github"].pop(key, None) if key else None
    return _change(drop)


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


# ---------------------------------------------------------------- GitHub environment

_TOKENS: dict[tuple[str, str], tuple[str, float]] = {}   # (root, login) -> (token, asked at);
#                                                           memory only, never disk


def _gh_run(args, env, cwd=None) -> subprocess.CompletedProcess:
    argv = [*github.command(), *args]
    try:
        return subprocess.run(argv, env=dict(env), cwd=None if cwd is None else str(cwd),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=PROBE_TIMEOUT_S)
    except FileNotFoundError:
        raise AccountsError(f"No encontré gh ({argv[0]}). Instala GitHub CLI "
                            "(https://cli.github.com).") from None
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AccountsError(f"gh {' '.join(args[:2])} falló: {exc}.") from None


def _no_session(login: str, why: str = "", linking: bool = False) -> AccountsError:
    detail = f" ({why})" if why else ""
    if linking:
        return AccountsError(
            f"La cuenta de GitHub «{login}» no tiene sesión en gh{detail}. Corre `gh auth login` "
            "con esa cuenta en tu terminal (gh auth status lista las cuentas con sesión) y vuelve "
            "a intentar.")
    return AccountsError(
        f"La cuenta de GitHub «{login}» enlazada a este proyecto no tiene sesión en gh{detail}. "
        f"Corre `gh auth login` con esa cuenta en tu terminal (gh auth status lista las cuentas) "
        "o quita el enlace con `atta account unlink github`. Atta no usa otra cuenta en su lugar.")


def resolve_token(login: str, base: Mapping[str, str] | None = None, *,
                  linking: bool = False) -> str:
    """The token gh holds for `login` (`gh auth token --user`), asked with every token variable
    removed so an inherited one cannot answer for it. AccountsError when there is none."""
    env = {k: v for k, v in (os.environ if base is None else base).items()
           if k not in GITHUB_TOKEN_VARS}
    proc = _gh_run(["auth", "token", "--user", login], env)
    token = (proc.stdout or "").strip()
    if proc.returncode != 0 or not token:
        # stderr only: stdout is the token.
        lines = (proc.stderr or "").strip().splitlines()
        raise _no_session(login, lines[-1] if lines else "", linking)
    return token


def _helper_command() -> str:
    argv = github.command()
    if os.name == "nt":  # git runs the helper through its own sh: forward slashes
        argv = [a.replace("\\", "/") for a in argv]
    return " ".join(shlex.quote(a) for a in argv) + " auth git-credential"


def _count(env: Mapping[str, str]) -> int:
    try:
        return max(0, int(env.get("GIT_CONFIG_COUNT") or 0))
    except ValueError:
        return 0


def _unapply(env: dict) -> dict:
    """Undo what github_env added (markers, GH_TOKEN, its GIT_CONFIG entries); `env` as is when
    Atta never applied an account to it."""
    if MARK_ROOT not in env and MARK_ACCOUNT not in env:
        return env
    try:
        before = int(env.get(MARK_GITCFG, ""))
    except ValueError:
        before = None
    if before is not None:
        for i in range(before, _count(env)):
            env.pop(f"GIT_CONFIG_KEY_{i}", None)
            env.pop(f"GIT_CONFIG_VALUE_{i}", None)
        if before:
            env["GIT_CONFIG_COUNT"] = str(before)
        else:
            env.pop("GIT_CONFIG_COUNT", None)
    for var in ("GH_TOKEN", MARK_ACCOUNT, MARK_ROOT, MARK_GITCFG, MARK_AT):
        env.pop(var, None)
    return env


def github_env(base: Mapping[str, str], root) -> dict:
    """`base` with the GitHub account linked to the project at `root` applied to `gh` and `git`.

    No link: `base` unchanged (today's behaviour: gh's active account). With a link: the inherited
    token variables go, GH_TOKEN is the linked account's, and a credential helper
    (`gh auth git-credential`, reset first so no other helper answers) is added through
    GIT_CONFIG_* for this process only. A missing session raises AccountsError (never a fallback).
    An environment already prepared for this account and project is reused as is."""
    key, link = _find_github(root)
    now = _clock()
    if link and base.get(MARK_ROOT) == key and base.get(MARK_ACCOUNT) == link["login"] \
            and base.get("GH_TOKEN") and _fresh(base.get(MARK_AT), now):
        return dict(base)
    env = _unapply(dict(base))
    if link is None:
        return env
    login = link["login"]
    cached = _TOKENS.get((key, login))
    if cached is None or not _fresh(cached[1], now):
        cached = _TOKENS[(key, login)] = (resolve_token(login, base), now)
    token, asked = cached
    for var in GITHUB_TOKEN_VARS:
        env.pop(var, None)
    env["GH_TOKEN"] = token
    env[MARK_ACCOUNT], env[MARK_ROOT], env[MARK_AT] = login, key, str(asked)
    n = _count(env)
    env[MARK_GITCFG] = str(n)
    helper = "!" + _helper_command()
    entries = [(name, value) for name in ("credential.helper", "credential.https://github.com.helper")
               for value in ("", helper)]
    for i, (name, value) in enumerate(entries, start=n):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = name, value
    env["GIT_CONFIG_COUNT"] = str(n + len(entries))
    return env


def _fresh(asked, now: float) -> bool:
    try:
        return 0 <= now - float(asked) < TOKEN_TTL_S
    except (TypeError, ValueError):
        return False


def forget_token(root, login) -> None:
    """Drop what is remembered about a token that gh rejected: the memory cache and, when this
    process was prepared for that account, its prepared environment (so the next call asks gh)."""
    _TOKENS.pop((root, login), None)
    if os.environ.get(MARK_ROOT) == root and os.environ.get(MARK_ACCOUNT) == login \
            and MARK_AT in os.environ:
        os.environ[MARK_AT] = "0"


def _root_of(directory, links) -> str:
    """The project root of a directory: a stored root (the same folder), the root a job worktree
    belongs to (<root>/.worktrees/<id>/...), else what project.find_root says. A repository nested
    under a linked root is its own project, never the parent's."""
    here = Path(directory).expanduser().resolve()
    stored = _stored_key(here, links)
    if stored:
        return stored
    for parent in here.parents:
        if parent.name == ".worktrees":
            return canonical_root(parent.parent)
    from . import project  # project imports gate, which imports this package
    return canonical_root(project.find_root(None, cwd=here, environ={}))


def github_env_for_dir(base: Mapping[str, str], directory) -> dict | None:
    """github_env for the project that owns `directory` (a multi-project process such as the
    board); None when nothing applies (no links and nothing applied: the caller keeps `base`)."""
    data = load()
    if not data["github"] and MARK_ROOT not in base and MARK_ACCOUNT not in base:
        return None
    return github_env(base, _root_of(directory, data["github"]))


def apply_environ(env: Mapping[str, str]) -> None:
    """Make os.environ equal to `env` (touching only what differs)."""
    for key in [k for k in os.environ if k not in env]:
        del os.environ[key]
    for key, value in env.items():
        if os.environ.get(key) != value:
            os.environ[key] = value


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
    gh_view = None
    if args.provider in (None, "github"):
        gh_view = _github_view(args.root)
    if args.json:
        out = dict(views)
        if gh_view is not None:
            out["github"] = gh_view
        print(json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for view in views.values():
            print(_render(view))
        if gh_view is not None:
            print(_render_github(gh_view))
    broken = any(v["linked"] and not v["logged_in"] for v in views.values())
    broken = broken or bool(gh_view and gh_view["linked"] and not gh_view["logged_in"])
    return NEGATIVE if broken else OK


def _github_view(root) -> dict:
    """The GitHub link of the project at `root` and whether gh still holds a session for it.
    Never carries the token."""
    key = canonical_root(root)
    link = github_link(key)
    view = {"provider": "github", "project": key, "linked": link is not None, "login": None,
            "logged_in": False, "error": None}
    if link is not None:
        view.update(login=link["login"], linked_at=link.get("linked_at"))
        try:
            resolve_token(link["login"])
            view["logged_in"] = True
        except AccountsError as exc:
            view["error"] = str(exc)
    return view


def _render_github(v: dict) -> str:
    if not v["linked"]:
        return (f"Cuenta de GitHub de este proyecto ({v['project']}): sin enlace; usa la cuenta "
                "activa de gh.\n  Para fijarle una: atta account link github <usuario>")
    lines = [f"Cuenta de GitHub de este proyecto ({v['project']}): enlazada a {v['login']}."]
    if v["logged_in"]:
        lines.append("  sesión: gh tiene la sesión de esa cuenta")
    else:
        lines.append(f"  sesión: {v['error']}")
    return "\n".join(lines)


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


def _origin_is_ssh(root) -> bool:
    try:
        proc = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(root),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=PROBE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    url = proc.stdout.strip()
    return proc.returncode == 0 and (url.startswith("ssh://") or
                                     re.match(r"^[\w.-]+@[\w.-]+:", url) is not None)


def link_github(root, login: str, *, say=print) -> None:
    """Link the project at `root` to the gh account `login` after checking it through gh: the
    account has a session, that session is really `login`, and it sees the repository (the last
    one only warns: a project may not have its remote yet). AccountsError refuses, linking
    nothing."""
    if not isinstance(login, str) or not LOGIN_RE.fullmatch(login):
        raise AccountsError(f"«{login}» no es un usuario de GitHub válido.")
    key = canonical_root(root)
    token = resolve_token(login, linking=True)
    env = {k: v for k, v in os.environ.items() if k not in GITHUB_TOKEN_VARS}
    env["GH_TOKEN"] = token
    who = _gh_run(["api", "user", "--jq", ".login"], env, key if os.path.isdir(key) else None)
    actual = (who.stdout or "").strip()
    if who.returncode != 0 or not actual:
        lines = (who.stderr or "").strip().splitlines()
        raise AccountsError(f"La sesión de gh para «{login}» no sirve contra GitHub"
                            f"{': ' + lines[-1] if lines else ''}. Corre `gh auth login` con esa "
                            "cuenta.")
    if actual.casefold() != login.casefold():
        raise AccountsError(f"gh devolvió la cuenta «{actual}» para `gh auth token --user "
                            f"{login}`, no «{login}». Revisa gh auth status y vuelve a entrar con "
                            "esa cuenta.")
    seen = _gh_run(["repo", "view", "--json", "name"], env, key if os.path.isdir(key) else None)
    previous = github_link(key)
    save_github_link(key, actual)
    if previous:
        say(f"Reemplacé el enlace anterior ({previous['login']}).")
    say(f"Listo: en {key} la fábrica trabaja con la cuenta de GitHub {actual}; tu cuenta activa "
        "de gh no cambia.")
    if seen.returncode != 0:
        say(f"  ⚠ {actual} no ve el repositorio de este proyecto (gh repo view falló); da acceso "
            "a esa cuenta en GitHub o enlaza otra antes de lanzar jobs.")
    if _origin_is_ssh(key):
        say("  ⚠ origin usa SSH: git empujará con tu llave SSH, no con la cuenta enlazada. Para "
            "que el push use la cuenta, cambia el remoto a HTTPS (git remote set-url origin "
            "https://github.com/<dueño>/<repo>.git).")
    say("  El token no se guarda: Atta lo pide a gh en cada uso (gh auth token --user).")


def _github_root(args) -> Path:
    return Path(getattr(args, "project_dir", None) or args.root)


def _link_github(args) -> int:
    if not args.login:
        raise AccountsError("Falta el usuario: atta account link github <usuario>.")
    if args.method or args.config_dir or args.console or args.email or args.relogin \
            or args.secret_stdin or args.allow_same:
        raise AccountsError("Las opciones de claude no se usan con github.")
    root = _github_root(args)
    if not root.is_dir():
        raise AccountsError(f"La carpeta del proyecto no existe: {root}.")
    link_github(root, args.login)
    return OK


def _unlink_github(args) -> int:
    if args.logout:
        raise AccountsError("--logout solo se usa con claude: la sesión de GitHub es de gh (gh auth "
                            "logout). No quité el enlace.")
    root = _github_root(args)
    previous = remove_github_link(root)
    if previous is None:
        raise AccountsError(f"El proyecto {canonical_root(root)} no tiene cuenta de GitHub "
                            "enlazada.")
    print(f"Quité el enlace de GitHub ({previous['login']}): este proyecto vuelve a la cuenta "
          "activa de gh.")
    return OK


def _link(args) -> int:
    if args.provider == "github":
        return _link_github(args)
    if args.login:
        raise AccountsError("El usuario solo se usa con github: atta account link github "
                            "<usuario>.")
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
    if args.provider == "github":
        return _unlink_github(args)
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
    every = [*names, "github"]
    p = subparsers.add_parser(
        "account", help="Enlaza la fábrica a su propia cuenta (por defecto usa tu sesión activa).",
        description="Sin acción o con status, dice qué cuenta usa la fábrica y si tiene sesión "
                    "(sale 1 si hay enlace sin sesión), y la cuenta de GitHub del proyecto. link "
                    "la enlaza a otra cuenta y unlink vuelve a la sesión activa. El enlace es de "
                    f"la máquina: vive en $ATTA_HOME/{ACCOUNTS_NAME} (solo legible por ti), no en "
                    "el repo.",
        epilog="Proveedores: " + ", ".join(names) + ". Métodos de claude: login (claude auth "
               "login en una carpeta propia), token (claude setup-token) y api-key. "
               "github es por proyecto: atta account link github <usuario> [--project <carpeta>] "
               "fija la cuenta de GitHub con la que ese proyecto usa gh y git (se guarda solo el "
               "usuario; el token se pide a gh en cada uso). Sin enlace se usa la cuenta activa "
               "de gh. Con origin por SSH, git empuja con la llave SSH, no con la cuenta.")
    p.add_argument("--json", action="store_true",
                   help="imprime el estado en JSON (sin secretos); no escribe nada")
    p.set_defaults(func=cmd_account, account_action=None, tolerates_bad_config=True)
    sub = p.add_subparsers(dest="account_action", metavar="<acción>")
    s = sub.add_parser("status", help="Qué cuenta usa la fábrica y si tiene sesión.")
    s.add_argument("provider", nargs="?", choices=every, metavar="<proveedor>")
    # SUPPRESS: `atta account --json status` keeps the parent's --json instead of resetting it.
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="imprime en JSON (sin secretos)")
    lk = sub.add_parser(
        "link", help="Enlaza la fábrica a otra cuenta del proveedor.",
        description="login (por defecto) abre el login del proveedor con una carpeta propia "
                    "($ATTA_HOME/accounts/<proveedor>) y comprueba la sesión; token y api-key "
                    "piden el secreto sin mostrarlo. Rechaza la misma cuenta que tu sesión "
                    "activa salvo con --allow-same. Si algo falla, no enlaza nada.")
    lk.add_argument("provider", choices=every, metavar="<proveedor>")
    lk.add_argument("login", nargs="?", metavar="<usuario>",
                    help="github: la cuenta de GitHub de este proyecto")
    lk.add_argument("--project", dest="project_dir", metavar="<carpeta>",
                    help="github: el proyecto al que se enlaza (por defecto el actual)")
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
    u.add_argument("provider", choices=every, metavar="<proveedor>")
    u.add_argument("--project", dest="project_dir", metavar="<carpeta>",
                   help="github: el proyecto del que se quita el enlace (por defecto el actual)")
    u.add_argument("--logout", action="store_true",
                   help="cierra también la sesión de la carpeta de la fábrica")
