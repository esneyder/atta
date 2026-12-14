"""`atta init` (S2): prepares the resolved project for the colony.

What it does, on the project root:

- `.claude/agents/atta-*.md` from the packaged templates, with `{{model:Tn}}` resolved per role by
  models.py with the project's config (S5 defaults T1 haiku, T2 sonnet, T3 opus; S12 overrides
  from `models` in atta/config.json survive `--force`; the Vigía avoids the Guía's model), and
  `.claude/skills/atta/SKILL.md`, `.claude/commands/atta.md` and the `/atta:*` menus
  (`.claude/commands/atta/config.md`, `models.md`, `profiles.md`, `delivery.md`, `rounds.md`,
  `risk.md`, `labels.md`: models.DRIVER_FILES) when those templates exist, with
  their `{{model:T0}}` resolved to the project's T0 model (F4 S5: the `/atta` orchestrator runs
  on the cheap tier; `atta models` keeps that line in sync).
- `.claude/settings.json`: created from the template, or the template hooks are appended to the
  user's file when missing (idempotent; user entries are never removed or reordered).
- `atta/config.json` and `atta/checks.json` from the packaged defaults, only when missing. A new
  config.json also gets `"delivery": {"auto_merge_up_to": "none"}` (S13: «pr, más seguro», Atta
  never merges by itself until you enable it) and `"scope": {"enforce": true}` (S3/D2: a diff
  outside FILES: fails the Filtro); an existing one is never modified.
  A fresh checks.json also gets, in its `_comment`, a suggested lint check for the detected
  language (S5: pyproject.toml/setup.py, package.json, go.mod, Cargo.toml), never an active one.
- `AGENTS.md` at the project root from `atta/templates/AGENTS.md` (J5: neutral, ≤1,500 characters,
  points agents to `atta journal related <paths>`), only when missing: an existing one is kept
  even with `--force`.
- Only with `--ci` (S8 / D4): `.github/workflows/atta-checks.yml` from `templates/ci/`, a workflow
  that runs atta/checks.json (read when the CI runs, no Atta needed) on pull requests to and
  pushes on the integration branch. Never replaced, not even with `--force`. Without `--ci`,
  init never touches `.github/`.
- `/atta/jobs/` and `/.worktrees/` in `.gitignore` (appended, no duplicates).
- Unless `--no-github`: checks `origin/<integration_branch>` with `git ls-remote` and creates the
  config labels with `gh label create ... --force` (`gh` is `github.command()`, like every other
  command: $ATTA_GH, where a `.py` runs with this Python, or `gh` from the PATH). Never touches
  main.

Existing files that differ are kept (reported «ya existe, la dejé igual») unless `--force`, which
replaces only the agents and the skill. Every check runs before the first write: an invalid
`.claude/settings.json` exits 2 and changes nothing. Exit codes: 0 ok, 1 GitHub warning
(missing develop, label not created), 2 refused (also outside a git work tree unless
`--allow-no-git`: the refusal lives in `cmd_init`, `run()` does not check). With GitHub, a
queue that already carries another factory's marks is not registered in watch (U22: `_other_factory`).

`atta init --check` (F3 G2) writes nothing and uses no network: it plans exactly what init would
write (same `_plan`) and lists the Claude Code files that differ from it or are missing (agents
with their resolved models, skill, command, the settings hook). Exit 0 «al día», 1 when something
differs, 2 refused (e.g. invalid settings.json). `outdated()` is the pure comparison that
`atta doctor` reuses.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from . import accounts, config, factory, github, models, project

OK, WARNING, REFUSED = 0, 1, 2
RUNTIMES = models.RUNTIMES
GH_ENV = github.ENV_VAR
GITIGNORE_ENTRIES = ("/atta/jobs/", "/.worktrees/")
NET_TIMEOUT_S = 60
QUEUE_LIMIT = 100  # open queue issues read to look for another factory (as `atta doctor`)
# Label key in config["labels"] → (color, description) for `gh label create`.
LABEL_STYLE = {
    "queue": ("0e8a16", "Atta: issue en la cola de la colonia"),
    "needs_info": ("fbca04", "Atta: falta información del autor del issue"),
    "needs_human": ("d93f0b", "Atta: necesita una decisión humana"),
    "needs_review": ("1d76db", "Atta: PR listo para que lo revises y lo mergees"),
    "ratchet": ("5319e7", "Atta: lección mecanizable para convertir en regla ast-grep o test"),
}
# S13: what a new project's atta/config.json says about delivery (never merges by itself).
NEW_PROJECT_DELIVERY = {"auto_merge_up_to": "none"}
# S3 / D2: a new project blocks changes outside FILES: (existing projects keep the default).
NEW_PROJECT_SCOPE = {"enforce": True}


class InitError(Exception):
    """A refused init: message to stderr, exit 2, nothing written."""


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _read_json(path: Path, label: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InitError(f"No se pudo leer {label}: {exc.strerror or exc}. No cambié nada.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InitError(f"{label} no es JSON válido ({exc}). Corrígelo y vuelve a correr "
                        "`atta init`; no cambié nada.") from exc


def _table(templates: Path, runtime: str, cfg: dict | None) -> "models.Table":
    try:
        return models.table(cfg, runtime, templates)
    except models.ModelsError as exc:
        raise InitError(f"{exc} No cambié nada.") from None


def _resolve(text: str, table: "models.Table", name: str) -> str:
    """`{{model:Tn}}` → the role's model (models.py) for a colony role, else the tier model."""
    role = name[len("atta-"):-len(".md")] if name.endswith(".md") else ""

    def sub(match) -> str:
        tier = match.group(1)
        model = table.tiers.get(tier)
        if not isinstance(model, str) or not model:
            raise InitError(f"La plantilla {name} pide {{{{model:{tier}}}}}, que models.json no "
                            "define. No cambié nada.")
        if role in models.ROLES and table.defaults.get(role) == tier:
            return table.agent_model(role)
        return model
    return models.PLACEHOLDER.sub(sub, text)


def _read_text(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _hooks_of(data, label: str) -> dict:
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise InitError(f"{label}: «hooks» debe ser un objeto de listas. Corrígelo y vuelve a "
                        "correr `atta init`; no cambié nada.")
    return hooks


def _merge_settings(user, template) -> tuple[dict, bool]:
    """User settings plus every template hook entry it lacks (appended in template order)."""
    changed = False
    hooks = user.setdefault("hooks", {})
    for event, entries in _hooks_of(template, "La plantilla settings.json").items():
        current = hooks.get(event)
        if current is None:
            current = hooks[event] = []
        for entry in entries:
            if entry not in current:
                current.append(entry)
                changed = True
    return user, changed


def _gitignore(path: Path) -> tuple[bytes | None, bool]:
    """New .gitignore bytes and whether the file is new; (None, False) when nothing is missing."""
    if not path.exists():
        return ("\n".join(GITIGNORE_ENTRIES) + "\n").encode("utf-8"), True
    try:
        text = _read_text(path)
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError(f"No se pudo leer .gitignore: {exc}. No cambié nada.") from exc
    present = {line.strip() for line in text.splitlines()}
    missing = [e for e in GITIGNORE_ENTRIES if e not in present]
    if not missing:
        return None, False
    nl = "\r\n" if "\r\n" in text else "\n"
    if text and not text.endswith(("\n", "\r")):
        text += nl
    return (text + nl.join(missing) + nl).encode("utf-8"), False


# S5: language marker files → (language, lint command). Suggested in a fresh checks.json, never
# written as a check: the Filtro fails as a config problem when the tool is not installed.
LINT_SUGGESTIONS = (
    (("pyproject.toml", "setup.py"), "Python", "ruff check ."),
    (("package.json",), "Node", "npx --no-install eslint ."),
    (("go.mod",), "Go", "go vet ./..."),
    (("Cargo.toml",), "Rust", "cargo clippy -- -D warnings"),
)


def lint_suggestion(root: Path) -> tuple[str, str, str] | None:
    """(marker file, language, command) of the first language detected in `root`, or None."""
    for markers, language, command in LINT_SUGGESTIONS:
        for marker in markers:
            if (root / marker).is_file():
                return marker, language, command
    return None


def new_checks_bytes(root: Path) -> bytes:
    """The packaged checks.json; with a detected language its `_comment` also carries a suggested
    lint check (still no active check). No language: the packaged bytes, untouched."""
    data = project.CHECKS_TEMPLATE.read_bytes()
    found = lint_suggestion(root)
    if found is None:
        return data
    marker, language, command = found
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return data
    entry = json.dumps({"name": "lint", "run": command}, ensure_ascii=False)
    obj["_comment"] = (f"{obj.get('_comment', '')} Sugerencia para {language} ({marker}): "
                       f"{entry} (instala la herramienta antes de agregarlo: el Filtro falla si "
                       "el comando no existe).").strip()
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


CI_WORKFLOW = ".github/workflows/atta-checks.yml"
CI_TEMPLATE = "atta-checks.yml"

MISSING, DIFFERS = "falta", "distinto"


class _Plan:
    def __init__(self, root: Path, force: bool):
        self.root, self.force = root, force
        self.writes: list[tuple[Path, bytes]] = []
        self.lines: list[str] = []
        self.unchanged = 0
        self.suggestion: str | None = None  # S5: lint suggestion for a fresh checks.json
        # `--check`: (rel path, None | MISSING | DIFFERS) of every Claude Code file init owns
        # (agents, skill, command and the settings hook), in plan order.
        self.owned: list[tuple[str, str | None]] = []

    def file(self, path: Path, data: bytes, *, replaceable: bool) -> None:
        rel = _rel(self.root, path)
        if not path.exists():
            state = MISSING
            self.writes.append((path, data))
            self.lines.append(f"creé: {rel}")
        elif path.read_bytes() == data:
            state = None
            self.unchanged += 1
        elif replaceable and self.force:
            state = DIFFERS
            self.writes.append((path, data))
            self.lines.append(f"reemplacé: {rel}")
        else:
            state = DIFFERS
            self.lines.append(f"ya existe, la dejé igual: {rel}")
        if replaceable:
            self.owned.append((rel, state))

    def update(self, path: Path, data: bytes | None, created: bool, *,
               owned: bool = False) -> None:
        rel = _rel(self.root, path)
        if owned:
            self.owned.append((rel, None if data is None else MISSING if created else DIFFERS))
        if data is None:
            self.unchanged += 1
            return
        self.writes.append((path, data))
        self.lines.append(f"{'creé' if created else 'actualicé'}: {rel}")


def ci_workflow_bytes(templates: Path, cfg: dict) -> bytes:
    """The CI workflow template with `{{integration_branch}}` filled in (a quoted YAML scalar)."""
    src = templates / "ci" / CI_TEMPLATE
    try:
        text = _read_text(src)
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError(f"No se pudo leer la plantilla de CI {src.name}: {exc}. "
                        "No cambié nada.") from exc
    branch = json.dumps(cfg["integration_branch"], ensure_ascii=False)
    return text.replace("{{integration_branch}}", branch).encode("utf-8")


def _plan(root: Path, templates: Path, runtime: str, force: bool,
          cfg: dict | None = None, ci: bool = False) -> _Plan:
    plan = _Plan(root, force)
    claude_t = templates / "claude"
    table = _table(templates, runtime, cfg)
    agents_dst = root / ".claude" / "agents"
    for src in sorted((claude_t / "agents").glob("atta-*.md")):
        text = _resolve(_read_text(src), table, src.name)
        plan.file(agents_dst / src.name, text.encode("utf-8"), replaceable=True)
    # The /atta driver: the skill, plus a slash command that points to it so `/atta` works
    # even on Claude Code versions where skills are not registered as slash commands. Both
    # carry `{{model:T0}}` (F4 S5), resolved like the agents' placeholders.
    for rel in models.DRIVER_FILES:
        src = claude_t / Path(rel).relative_to(".claude")
        if src.is_file():
            text = _resolve(_read_text(src), table, src.name)
            plan.file(root / rel, text.encode("utf-8"), replaceable=True)

    settings_t = claude_t / "settings.json"
    if settings_t.is_file():
        template = _read_json(settings_t, "La plantilla settings.json")
        if not isinstance(template, dict):
            raise InitError("La plantilla settings.json debe ser un objeto JSON. No cambié nada.")
        _hooks_of(template, "La plantilla settings.json")
        dst = root / ".claude" / "settings.json"
        if not dst.exists():
            plan.update(dst, settings_t.read_bytes(), True, owned=True)
        else:
            label = ".claude/settings.json"
            user = _read_json(dst, label)
            if not isinstance(user, dict):
                raise InitError(f"{label} debe ser un objeto JSON. Corrígelo y vuelve a correr "
                                "`atta init`; no cambié nada.")
            _hooks_of(user, label)
            merged, changed = _merge_settings(user, template)
            data = (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            plan.update(dst, data if changed else None, False, owned=True)

    # J5: a neutral AGENTS.md for any agent; never replaced (not even with --force) and not
    # part of `--check`/doctor's "outdated" list: the project owns it once it exists.
    agents_md = templates / "AGENTS.md"
    if agents_md.is_file():
        plan.file(root / "AGENTS.md", agents_md.read_bytes(), replaceable=False)

    plan.file(project.config_path(root), new_config_bytes(), replaceable=False)
    plan.file(project.checks_path(root), new_checks_bytes(root), replaceable=False)
    found = None if project.checks_path(root).exists() else lint_suggestion(root)
    plan.suggestion = None if found is None else f"Sugerencia de lint para {found[1]}: {found[2]}"
    if ci:
        plan.file(root / CI_WORKFLOW, ci_workflow_bytes(templates, cfg or project.load_config(root)),
                  replaceable=False)
    gi = root / ".gitignore"
    plan.update(gi, *_gitignore(gi))
    return plan


def new_config_bytes() -> bytes:
    """The packaged config.json plus `delivery` and `routing_matrix` (F4 T3, S8a: new projects
    start on the stage×risk matrix) for new projects, keeping its formatting."""
    text = config.CONFIG_PATH.read_text(encoding="utf-8").rstrip()
    if not text.endswith("}"):
        raise InitError("La plantilla config.json no es un objeto JSON. No cambié nada.")
    entry = json.dumps(NEW_PROJECT_DELIVERY, ensure_ascii=False)
    scope = json.dumps(NEW_PROJECT_SCOPE, ensure_ascii=False)
    text = (f'{text[:-1].rstrip()},\n  "delivery": {entry},\n  "routing_matrix": true,\n'
            f'  "scope": {scope}\n}}\n')
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        raise InitError(f"La plantilla config.json no es JSON válido ({exc}). No cambié "
                        "nada.") from None
    return text.encode("utf-8")


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".atta-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _run(argv: list[str], cwd: Path, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, timeout=NET_TIMEOUT_S,
                          env=env)


def _last_line(proc: subprocess.CompletedProcess) -> str:
    lines = (proc.stderr or proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"código {proc.returncode}"


def _github(root: Path, cfg: dict) -> tuple[list[str], list[str]]:
    """(summary lines, warnings). Checks origin/<integration branch> and creates the labels."""
    lines, warnings = [], []
    branch = cfg["integration_branch"]
    try:  # the project's own GitHub account, for git and gh alike
        env = accounts.github_env(os.environ, root)
        link = accounts.github_link(root)
    except accounts.AccountsError as exc:
        return lines, [f"Atta: {exc} No verifiqué origin ni creé las labels."]
    try:
        proc = _run(["git", "ls-remote", "--heads", "origin", branch], root, env)
        found = proc.returncode == 0 and any(
            line.split()[-1:] == [f"refs/heads/{branch}"] for line in proc.stdout.splitlines())
    except (OSError, subprocess.SubprocessError):
        found = False
    if found:
        lines.append(f"origin/{branch} existe: ahí integra Atta.")
    else:
        warnings.append(
            f"Atta: no encontré la rama {branch} en origin. Atta integra solo en {branch} "
            f"(nunca en main): crea {branch} en origin y vuelve a correr `atta init`.")

    gh_argv = github.command()
    gh = gh_argv[-1]
    if link:
        lines.append(f"cuenta de GitHub: {link['login']} (enlazada a este proyecto). Para "
                     "cambiarla: atta account link github <usuario>.")
    else:
        active = github.operator_cached(cwd=root)
        lines.append(f"cuenta de GitHub: {active or 'la que tenga activa gh'} (la cuenta activa "
                     "de gh). Para fijar otra a este proyecto: atta account link github "
                     "<usuario>.")
    for key, (color, description) in LABEL_STYLE.items():
        name = config.label(cfg, key) if key in config.OPTIONAL_LABELS else cfg["labels"][key]
        try:
            proc = _run([*gh_argv, "label", "create", name, "--color", color,
                         "--description", description, "--force"], root, env)
        except (OSError, subprocess.SubprocessError) as exc:
            warnings.append(f"Atta: no encontré gh ({gh}): instala GitHub CLI o define "
                            f"{GH_ENV}; no creé las labels ({exc}).")
            break
        if proc.returncode == 0:
            lines.append(f"label lista: {name}")
        else:
            warnings.append(f"Atta: no pude crear la label «{name}» con gh: {_last_line(proc)}")
    return lines, warnings


def _other_factory(root: Path, cfg: dict, warnings: list[str]) -> str | None:
    """U22 (S4): the line that explains why the project is not registered in watch when the open
    queue issues carry another factory's marks (the U21 detection); None when there are none or
    the check could not run (then a warning is added and the project is registered as always)."""
    argv = [*github.command(), "issue", "list", "--label", cfg["labels"]["queue"], "--state",
            "open", "--json", "number,comments", "--limit", str(QUEUE_LIMIT)]
    try:
        proc = _run(argv, root, accounts.github_env(os.environ, root))
    except (OSError, subprocess.SubprocessError, accounts.AccountsError):
        proc = None
    own = factory.read_id(project.jobs_dir(root))
    try:
        operator = github.operator(cwd=root)
    except github.GhError:
        operator = None  # authors are then checked by permission; a failed lookup counts the mark
    scanned = factory.scan_queue(proc, own, operator=operator, cwd=root)
    if scanned is None:
        detail = _last_line(proc) if proc is not None else "gh no respondió"
        warnings.append(f"Atta: no pude revisar si otra fábrica comenta en la cola ({detail}); "
                        "registré el proyecto en la máquina sin esa revisión.")
        return None
    found = scanned[1]
    if not found:
        return None
    seen = ", ".join(f"{other} en {', '.join(f'#{n}' for n in nums)}"
                     for other, nums in sorted(found.items()))
    return (f"máquina: NO registré el proyecto en watch: la cola ya tiene marcas de otra fábrica "
            f"({seen}) y el supervisor levantaría una segunda. Si de verdad quieres otra fábrica "
            f"aquí, corre `atta watch add {root}`.")


def run(root: str | Path, *, force: bool = False, no_github: bool = False,
        runtime: str = "claude-code", cfg: dict | None = None,
        templates_dir: str | Path | None = None, register_watch: bool = False,
        ci: bool = False) -> int:
    """Prepare `root`; print the summary (stdout) and warnings/errors (stderr); return exit code.
    With `register_watch`, also list the project in the machine's watch.json (S2 of U1)."""
    root = Path(root).resolve()
    templates = Path(templates_dir) if templates_dir is not None else project.TEMPLATES_DIR
    try:
        cfg = cfg if cfg is not None else project.load_config(root)
        plan = _plan(root, templates, runtime, force, cfg, ci)
        for path, data in plan.writes:
            _write(path, data)
    except InitError as exc:
        print(str(exc), file=sys.stderr)
        return REFUSED
    except config.ConfigError as exc:
        print(f"{exc} No cambié nada.", file=sys.stderr)
        return REFUSED
    except OSError as exc:
        print(f"No se pudo escribir en {root}: {exc.strerror or exc}.", file=sys.stderr)
        return REFUSED

    gh_lines, warnings = ([], []) if no_github else _github(root, cfg)
    watch_line = None
    if register_watch:
        from . import registry
        other = None if no_github else _other_factory(root, cfg, warnings)
        if other:
            register_watch = False
            watch_line = other
    if register_watch:
        try:
            entry, outcome = registry.add(root)
            watch_line = (f"máquina: registrado como «{entry['name']}» en {registry.watch_file()}"
                          if outcome == "added" else
                          f"máquina: ya estaba registrado como «{entry['name']}»")
        except registry.RegistryError as exc:
            warnings.append(f"Atta: no pude registrar el proyecto en la máquina: {exc} "
                            "Corre `atta watch add` cuando lo corrijas.")
    for w in warnings:
        print(w, file=sys.stderr)

    out = [f"Atta preparó {root}:"]
    out += [f"  {line}" for line in plan.lines]
    if plan.unchanged:
        out.append(f"  sin cambios: {plan.unchanged} archivo{'s' if plan.unchanged != 1 else ''}")
    if no_github:
        out.append("  GitHub: lo salté (--no-github).")
    else:
        out += [f"  {line}" for line in gh_lines]
        if warnings:
            out.append("  GitHub: hay avisos arriba; revísalos.")
    if watch_line:
        out.append(f"  {watch_line}")
    queue = cfg["labels"]["queue"]
    ci_note = ("" if not ci else
               f" El CI ({CI_WORKFLOW}) corre estos checks en cada PR y push a "
               f"{cfg['integration_branch']}; ábrelo y agrega los pasos de instalación que "
               "necesiten.")
    out += [
        "Siguientes pasos:",
        "  1. Llena atta/checks.json con los checks reales del proyecto "
        "(sin checks el Filtro siempre falla)."
        + (f" {plan.suggestion}" if plan.suggestion else "") + ci_note,
        f"  2. Ponle la label «{queue}» a un issue.",
        "  3. En Claude Code, corre /atta run.",
        "— Atta",
    ]
    print("\n".join(out))
    return WARNING if warnings else OK


def outdated(root: str | Path, *, runtime: str = "claude-code", cfg: dict | None = None,
             templates_dir: str | Path | None = None) -> tuple[list[tuple[str, str]], int]:
    """([(rel path, MISSING | DIFFERS)], number of files compared) for the Claude Code files
    `atta init` owns, against what init would write now. Pure: reads only. Raises InitError
    (e.g. invalid settings.json, invalid models) or config.ConfigError."""
    root = Path(root).resolve()
    templates = Path(templates_dir) if templates_dir is not None else project.TEMPLATES_DIR
    cfg = cfg if cfg is not None else project.load_config(root)
    plan = _plan(root, templates, runtime, False, cfg)
    return [(rel, state) for rel, state in plan.owned if state], len(plan.owned)


def check(root: str | Path, *, runtime: str = "claude-code", cfg: dict | None = None,
          templates_dir: str | Path | None = None) -> int:
    """`atta init --check`: print «al día» (0) or the files that differ (1); 2 when refused."""
    root = Path(root).resolve()
    try:
        diff, total = outdated(root, runtime=runtime, cfg=cfg, templates_dir=templates_dir)
    except InitError as exc:
        print(str(exc), file=sys.stderr)
        return REFUSED
    except config.ConfigError as exc:
        print(f"{exc} No cambié nada.", file=sys.stderr)
        return REFUSED
    if not diff:
        print(f"Atta revisó {root}: al día ({total} archivo{'' if total == 1 else 's'}).\n"
              "— Atta")
        return OK
    n = len(diff)
    out = [f"Atta revisó {root}: {n} archivo"
           f"{' no coincide' if n == 1 else 's no coinciden'} con esta versión de Atta:"]
    out += [f"  {state}: {rel}" for rel, state in diff]
    out += ["Ponlos al día en tu terminal con `atta init --force` (nunca toca config.json, "
            "checks.json ni tus entradas de settings.json).", "— Atta"]
    print("\n".join(out))
    return WARNING


def cmd_init(args, cfg, jobs) -> int:
    """Entry point for cli.py (`atta init`); `jobs` is unused."""
    if getattr(args, "check", False):
        if getattr(args, "github_account", None):
            print("atta init: --check no escribe nada, así que no se combina con "
                  "--github-account.", file=sys.stderr)
            return REFUSED
        if getattr(args, "ci", False):
            print("atta init: --check no escribe nada, así que no se combina con --ci.",
                  file=sys.stderr)
            return REFUSED
        return check(args.root, runtime=args.runtime, cfg=cfg)
    root = Path(args.root).resolve()
    login = getattr(args, "github_account", None)
    if login and args.no_github:
        print("atta init: --github-account necesita GitHub; no se combina con --no-github.",
              file=sys.stderr)
        return REFUSED
    if not getattr(args, "allow_no_git", False) and project.git_toplevel(root) is None:
        print(f"atta init: {root} no es un repositorio git y Atta no escribió nada. Corre "
              "`git init` ahí o pasa --allow-no-git si de verdad quieres preparar esta carpeta.",
              file=sys.stderr)
        return REFUSED
    if login:  # before the labels, so they are created with that account
        try:
            accounts.link_github(root, login)
        except accounts.AccountsError as exc:
            print(f"{exc} No enlacé nada ni preparé el proyecto.", file=sys.stderr)
            return REFUSED
    return run(args.root, force=args.force, no_github=args.no_github, runtime=args.runtime,
               cfg=cfg, register_watch=not args.no_watch, ci=getattr(args, "ci", False))


def register(subparsers) -> None:
    """Add `atta init` to the `atta` subparsers."""
    p = subparsers.add_parser(
        "init", help="Prepara el proyecto para Atta (agentes, skill, config, labels).",
        description="Prepara el proyecto: agentes y skill de Claude Code, hooks en "
                    ".claude/settings.json, atta/config.json y atta/checks.json si faltan, "
                    ".gitignore, con --ci también el workflow de CI, verifica develop en origin y las labels con gh, y registra el "
                    "proyecto en la lista de la máquina (watch.json; --no-watch lo evita). Nunca "
                    "sobrescribe archivos existentes sin --force.",
        epilog="Códigos de salida: 0 ok, 1 aviso de GitHub (falta develop o una label), "
               "2 rechazado (p. ej. fuera de un repo git sin --allow-no-git, o .claude/settings.json inválido; no cambia nada). Con "
               "--check: 0 al día, 1 hay archivos distintos o faltantes, 2 rechazado.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true",
                      help="reemplaza los agentes y el skill existentes (nunca config.json, "
                           "checks.json ni settings.json)")
    mode.add_argument("--check", action="store_true",
                      help="no escribe nada ni usa la red: dice si los agentes, el skill, el "
                           "comando /atta y el hook están al día con esta versión de Atta")
    p.add_argument("--no-github", action="store_true",
                   help="no verifica origin/develop ni crea labels (sin red)")
    p.add_argument("--no-watch", action="store_true",
                   help="no registra el proyecto en la lista de la máquina (watch.json)")
    p.add_argument("--allow-no-git", action="store_true",
                   help="permite preparar una carpeta que no es un repositorio git (sin esto, "
                        "init se niega ahí y no escribe nada; --check no lo necesita)")
    p.add_argument("--github-account", metavar="<usuario>",
                   help="enlaza este proyecto a esa cuenta de GitHub (atta account link github) "
                        "antes de crear las labels; sin esto, init dice qué cuenta de gh usará y "
                        "cómo cambiarla")
    p.add_argument("--ci", action="store_true",
                   help="crea .github/workflows/atta-checks.yml: un workflow de GitHub Actions que "
                        "corre atta/checks.json en cada PR y push a la rama de integración "
                        "(nunca reemplaza uno existente; sin esta opción init no toca .github/)")
    p.add_argument("--runtime", choices=RUNTIMES, default="claude-code",
                   help="runtime de los agentes (por defecto: claude-code)")
    p.set_defaults(func=cmd_init)
