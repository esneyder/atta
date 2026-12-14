"""`atta doctor [--no-github]` (F3 S3, G1): is this machine and project ready to run the colony?

Read-only. One line per check, ✓ ok / ⚠ warning / ✗ failure (ASCII `[ok]` / `[!]` / `[x]` when
stdout cannot encode them or with ATTA_ASCII=1), a short Spanish fix hint under every ⚠ and ✗,
and a summary signed «— Atta». Exit 0 when nothing failed, 1 when any check is ✗ (⚠ never fails).

Checks, in order (each one catches a stumble of the real runs, odd/tasks/f2-colonia.md):

- `atta` and `atta-board` on the PATH (L13: Scripts folder of the Python missing from the PATH;
  without `atta` the guard hook blocks nothing) and the Python of Atta has pip (⚠, to update);
- the project root is a git repo, `atta/config.json` loads and validates (missing: ⚠, defaults),
  and without `routing_matrix` a ⚠ says the default routing changed (F4 T3, S9; `true` accepts
  the stage×risk model matrix, `false` keeps the old routing; never edited by doctor),
  `atta/checks.json` has at least one check (without checks the Filtro always fails), and
  the shell and first command of every check exist (⚠, F4.x T6: the Filtro stops as a
  configuration failure, needs-human without a round; same lookup as the Filtro's preflight);
- with a `sgconfig.yml`, the `ast-grep` (or `sg`) binary on the PATH (⚠: the Filtro fails);
- the Filtro without lint (S5): ⚠ when no check name or command looks like a linter (ruff, flake8,
  pylint, eslint, biome, golangci, clippy, rubocop, lint) and the sgconfig.yml has no rule files;
- ⚠ when `atta/checks.json` or `atta/config.json` is modified or untracked in the main checkout
  (`git status --porcelain`): jobs run the files of `origin/<integration_branch>`, not these;
- no CI (S8 / D4): ⚠ without `.github/workflows/*.yml|*.yaml` («atta init --ci» generates one);
- the audit (S8): ⚠ when, of the last AUDIT_COMMITS first-parent commits of
  `origin/<integration_branch>` (root commit ignored), some are not a merge of a
  `<branch_prefix>*` branch (`Merge pull request #n from <owner>/atta/<job>`, or
  `Merge branch 'atta/<job>'`): work done outside Atta. One `git log`; silent without the branch.
  A squash or rebase merge leaves no branch name, so it counts as outside (default is `merge`);
- remote `origin`, `origin/<integration_branch>` (`git ls-remote --heads`), the main checkout is
  on that branch (✗ otherwise, T9: on `main` the Filtro reads an empty checks.json; same hint as
  the Filtro: «Atta lee checks.json y las reglas desde develop. Corre: git switch develop») and
  not behind it (⚠; L31: the Filtro reads checks.json from this checkout);
- one ⚠ per job whose running stage outlived its limit (A1, S7: `stall.py`; reads jobs only);
- `gate.baseline` (H3): the mode and the cached result of the checks on the current
  `origin/<integration_branch>` (⚠ when it is red; never runs the checks, see baseline.py);
- the lessons (S4): one ⚠ when `atta/memory/lessons.md` has near-duplicate lessons (the harvest
  groups new ones; the old ones are merged by hand) and one ⚠ when some lesson was seen
  REPEATED_TIMES or more (it should become a check or an ast-grep rule); a damaged file is a ⚠;
- gh (`github.command()`, so $ATTA_GH works): installed, logged in, the active account sees the
  repository (`gh repo view --json name`), and every Atta label of the config exists
  (`gh label list`; L31: a missing `atta:needs-review`). `--no-github` skips them (⚠);
- Claude Code: one agent per role of `models.ROLES` (12), the skill, `.claude/commands/atta.md` (L16: «Unknown command:
  /atta»), the `atta guard` PreToolUse hook, `claude --version` (⚠ when missing), the factory's
  account (`atta account`: silent without a link, ✓ with a live one, ✗ without a session or with a
  broken accounts.json), and the
  project files up to date with this Atta (the comparison of `atta init --check`, ⚠).

Doctor is the agent-safe entry point (L29): it never writes; every fix it suggests that changes
configuration is a command for the human in their terminal.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import accounts, baseline, config, factory, gate, github, initcmd, memory, models, project, stall
from .store import JobStore, StoreError
from .timeutil import utcnow

OK, FAILED = 0, 1
TIMEOUT_S = 60
SIGN = "— Atta"
UNICODE = {"ok": "✓", "warn": "⚠", "fail": "✗", "arrow": "→", "sign": SIGN}
ASCII = {"ok": "[ok]", "warn": "[!]", "fail": "[x]", "arrow": "->", "sign": "-- Atta"}
RUN_INIT = "Corre atta init en tu terminal."
# S5: a check counts as lint when its name or command mentions one of these tools.
LINT_LIKE = re.compile(r"ruff|flake8|pylint|eslint|biome|golangci|clippy|rubocop|lint", re.I)
AUDIT_COMMITS = 50
LOCAL_FILES = ("atta/checks.json", "atta/config.json")
PATH_HINT = ("Agrega al PATH la carpeta Scripts del Python donde instalaste Atta "
             "(p. ej. …\\Python311\\Scripts) o corre pipx ensurepath, y abre una terminal nueva.")


# ---------------------------------------------------------------- probes (patched in tests)

def _which(name: str) -> str | None:
    # Absolute, so a match in the current folder (Windows searches it first, e.g. the `atta.cmd`
    # launcher of an Atta checkout) is visible as such.
    found = shutil.which(name)
    return os.path.abspath(found) if found else None


def _proc(argv: list[str], cwd: Path | None = None,
          env: dict | None = None) -> subprocess.CompletedProcess | None:
    """Run argv (never a shell); None when it cannot start or times out. `env` replaces
    os.environ (the project's GitHub account, see _github_env)."""
    env = dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(argv, cwd=str(cwd) if cwd else None, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=env,
                              stdin=subprocess.DEVNULL, timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None


def _pip_version() -> str | None:
    proc = _proc([sys.executable, "-m", "pip", "--version"])
    if proc is None or proc.returncode != 0:
        return None
    parts = proc.stdout.split()
    return parts[1] if len(parts) > 1 else "?"


def _claude_version() -> str | None:
    exe = shutil.which("claude")
    proc = _proc([exe, "--version"]) if exe else None
    if proc is None or proc.returncode != 0:
        return None
    return (proc.stdout.strip().splitlines() or ["?"])[0]


def _last_line(proc: subprocess.CompletedProcess | None) -> str:
    if proc is None:
        return "no respondió"
    lines = (proc.stderr or proc.stdout or "").strip().splitlines()
    return lines[-1] if lines else f"código {proc.returncode}"


# ---------------------------------------------------------------- report

class Report:
    def __init__(self):
        self.rows: list[tuple[str, str, str | None]] = []

    def ok(self, text: str) -> None:
        self.rows.append(("ok", text, None))

    def warn(self, text: str, hint: str | None = None) -> None:
        self.rows.append(("warn", text, hint))

    def fail(self, text: str, hint: str) -> None:
        self.rows.append(("fail", text, hint))

    def skip(self, what: str, why: str) -> None:
        self.warn(f"{what}: salteado ({why})")

    def count(self, kind: str) -> int:
        return sum(1 for row in self.rows if row[0] == kind)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _marks(stream) -> dict:
    if os.environ.get("ATTA_ASCII", "") not in ("", "0"):
        return ASCII
    encoding = getattr(stream, "encoding", None)
    if not encoding:
        return UNICODE
    try:
        "".join(UNICODE.values()).encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return ASCII
    return UNICODE


def render(root: Path, report: Report, marks: dict) -> str:
    out = [f"Atta doctor: {root}"]
    for kind, text, hint in report.rows:
        out.append(f"{marks[kind]} {text}")
        if hint:
            out.append(f"    {marks['arrow']} {hint}")
    ok, warn, fail = report.count("ok"), report.count("warn"), report.count("fail")
    out.append(f"Resumen: {ok} bien, {_plural(warn, 'aviso')}, {_plural(fail, 'falla')}.")
    if fail:
        out.append(f"Corrige lo marcado con {marks['fail']} antes de correr /atta.")
    elif warn:
        out.append("Listo para correr /atta; revisa los avisos.")
    else:
        out.append("Todo listo para correr /atta.")
    out.append(marks["sign"])
    return "\n".join(out)


# ---------------------------------------------------------------- checks

def _tools(r: Report) -> None:
    for name in ("atta", "atta-board"):
        path = _which(name)
        if path:
            r.ok(f"{name} está en el PATH ({path})")
        else:
            hint = PATH_HINT
            if name == "atta":
                hint += " Sin atta en el PATH el hook del guard no bloquea nada."
            r.fail(f"{name} no está en el PATH", hint)
    pip = _pip_version()
    if pip:
        r.ok(f"Python {platform.python_version()} con pip {pip} ({sys.executable})")
    else:
        r.warn(f"el Python de Atta ({sys.executable}) no tiene pip",
               "Para actualizar Atta usa pipx o un Python con pip (en Windows: py -m pip "
               "install --force-reinstall git+https://github.com/esneyder/atta).")


def _project(r: Report, root: Path) -> tuple[bool, dict]:
    """(is a git repo, config to use: the project's, or the defaults when invalid/missing)."""
    top = project.git_toplevel(root)
    is_repo = top is not None
    if is_repo:
        r.ok(f"proyecto: {root} (repo git)")
    else:
        r.fail(f"{root} no es un repo git",
               "Corre atta doctor dentro del proyecto o pásale --project <carpeta>.")
    cfg = config.with_defaults({})
    if not project.config_path(root).exists():
        r.warn("no existe atta/config.json: uso los valores por defecto", RUN_INIT)
    else:
        try:
            cfg = project.load_config(root)
        except config.ConfigError as exc:
            r.fail(f"atta/config.json no es válido: {exc.reason}",
                   exc.hint or "Corrígelo a mano en tu terminal (atta settings muestra cada "
                               "clave).")
        else:
            r.ok("atta/config.json es válido")
            _routing(r, cfg)
            _matrix(r, cfg)
            _scope(r, cfg)
    try:
        checks = gate.load_checks(root)["checks"]
    except gate.GateError as exc:
        r.fail(f"atta/checks.json: {exc}",
               "Corre atta init y llena atta/checks.json (docs/GUIA.md, sección 4.2).")
    else:
        if checks:
            r.ok(f"atta/checks.json tiene {_plural(len(checks), 'check')}")
            _commands(r, root, cfg)
            _lint(r, root, checks)
        else:
            r.fail("atta/checks.json no tiene checks: el Filtro siempre falla",
                   "Agrega los checks reales del proyecto (docs/GUIA.md, sección 4.2).")
    _ast_grep(r, root)
    return is_repo, cfg


def _routing(r: Report, cfg: dict) -> None:
    """F3 upgrade: a routing copied into config.json before the Rastreador existed keeps
    working but never gets it; say so instead of changing a human-owned file."""
    if cfg.get("routing") == config.DEFAULT_ROUTING:
        return
    high = (cfg.get("routing") or {}).get("risk", {}).get("high", {}).get("reviewers", [])
    if not any(isinstance(x, dict) and x.get("reviewer") == "rastreador" for x in high):
        r.warn("tu routing propio no incluye al Rastreador en riesgo alto",
               "Si nunca editaste «routing», bórralo de atta/config.json para usar el de "
               "fábrica; si es tuyo, agrega el reviewer rastreador (T3) a «high».")


def _matrix(r: Report, cfg: dict) -> None:
    """F4 upgrade (S9, F3 L18): the models of the stages now depend on the job's risk. A config
    without `routing_matrix` gets the new default (on); say so, never touching the file."""
    if "routing_matrix" in cfg:
        return
    r.warn("el routing por defecto cambió: los modelos ahora dependen del riesgo del job "
           "(bajo: la Guía y la Jardinera UX bajan un tier; alto: la Cortadora, la Reina y el "
           "revisor de seguridad suben a T3; la Cortadora sube a T3 desde la ronda 2)",
           "Mira el efecto con `atta models`. Para aceptarlo, agrega \"routing_matrix\": true "
           "a atta/config.json; para volver al routing de antes, agrega \"routing_matrix\": "
           "false (solo una persona edita ese archivo).")


def _scope(r: Report, cfg: dict) -> None:
    """S3 / D2: `atta init` turns FILES: enforcement on for new projects; an existing project
    keeps the default (off), so suggest it, never changing the file."""
    if (cfg.get("scope") or {}).get("enforce"):
        return
    r.warn("El alcance FILES: solo avisa: los cambios fuera del spec llegan al merge.",
           "Actívalo con atta settings set scope.enforce true.")


def _commands(r: Report, root: Path, cfg: dict) -> None:
    """F4.x T6 (S8): a check whose shell or first command is not on the PATH makes the Filtro
    stop as a configuration failure. Reuses the Filtro's own lookup (`gate.config_problems`);
    its other problems (branch, empty checks, ast-grep) have their own lines here."""
    for problem in gate.config_problems(root, cfg):
        if not problem.startswith("No se encontró"):
            continue
        head, _, tail = problem.partition(". ")
        r.warn(f"{head.rstrip('.')}: el Filtro no va a correr (needs-human)",
               tail or "Instálalo o corrige atta/checks.json en el checkout principal.")


def _ast_grep(r: Report, root: Path) -> None:
    """With a sgconfig.yml the Filtro runs ast-grep and fails without the binary (K4)."""
    if not any((root / name).is_file() for name in gate.SGCONFIG_NAMES):
        return
    exe = next((p for p in (_which(n) for n in gate.AST_GREP_BINARIES) if p), None)
    if exe:
        r.ok(f"ast-grep para las reglas de sgconfig.yml ({exe})")
    else:
        r.warn("hay sgconfig.yml y no encontré ast-grep (ni sg) en el PATH: el Filtro va a "
               "fallar", gate.AST_GREP_HINT)


def _lint(r: Report, root: Path, checks: list) -> None:
    """S5: a Filtro that only runs tests (no lint-like check, no ast-grep rules) misses what a
    linter or a rule would catch. Rules count like the Filtro sees them (`ast_grep_rules`)."""
    for check in checks:
        if isinstance(check, dict) and LINT_LIKE.search(
                f"{check.get('name', '')} {check.get('run', '')}"):
            return
    try:
        if gate.ast_grep_rules(root)["has_rules"]:
            return
    except gate.GateError:
        pass
    r.warn("El Filtro solo corre tests: no hay lint ni reglas ast-grep.",
           "Agrega un check de lint en atta/checks.json (por ejemplo, ruff check .) o reglas "
           "ast-grep en sgconfig.yml (ruleDirs).")


def _uncommitted(r: Report, root: Path, is_repo: bool, branch: str) -> None:
    """S5: jobs run the checks and config of origin/<integration_branch>; local edits of
    atta/checks.json or atta/config.json (modified or untracked) never reach them."""
    if not is_repo:
        return
    proc = _proc(["git", "status", "--porcelain", "--", *LOCAL_FILES], root)
    if proc is None or proc.returncode != 0:
        return
    dirty = {line[3:].strip().strip('"') for line in proc.stdout.splitlines() if line.strip()}
    for rel in LOCAL_FILES:
        if rel not in dirty:
            continue
        what = "los checks" if rel.endswith("checks.json") else "la configuración"
        mine = "los tuyos" if rel.endswith("checks.json") else "la tuya"
        r.warn(f"{rel} tiene cambios sin commitear: los jobs corren {what} de origin/{branch}, "
               f"no {mine}.",
               f"Commitéalo en {branch} (o descarta el cambio) para que todos los jobs usen "
               "los mismos checks.")


def _ci(r: Report, root: Path) -> None:
    """S8 / D4: without a workflow, quality depends only on the local Filtro."""
    folder = root / ".github" / "workflows"
    try:
        found = any(p.is_file() for pattern in ("*.yml", "*.yaml") for p in folder.glob(pattern))
    except OSError:
        found = False
    if not found:
        r.warn("No hay CI: la calidad depende solo del Filtro local.",
               "Genera uno con atta init --ci.")


def _outside(root: Path, branch: str, prefix: str) -> list[str] | None:
    """`<sha7>\t<subject>` of the recent first-parent commits of origin/<branch> that are not
    merges of a `prefix*` branch, newest first; None when the log cannot be read."""
    proc = _proc(["git", "log", "--first-parent", "--format=%h%x09%P%x09%s",
                  "-n", str(AUDIT_COMMITS), f"refs/remotes/origin/{branch}", "--"], root)
    if proc is None or proc.returncode != 0:
        return None
    job = re.compile(rf"(?:from [^/\s]+/|Merge branch '(?:[^/\s']+/)?){re.escape(prefix)}\S")
    rows = []
    for line in proc.stdout.splitlines():
        sha, _, rest = line.partition("\t")
        parents, _, subject = rest.partition("\t")
        if parents.strip() and not job.search(subject):  # no parents: the root commit
            rows.append(f"{sha}\t{subject}")
    return rows


def _audit(r: Report, root: Path, is_repo: bool, cfg: dict) -> None:
    """S8: commits on the integration branch that no Atta job made (work done by hand)."""
    if not is_repo:
        return
    branch = cfg["integration_branch"]
    rows = _outside(root, branch, str(cfg.get("branch_prefix") or "atta/"))
    if not rows:
        return
    sha, _, subject = rows[0].partition("\t")
    many = len(rows) != 1
    r.warn(f"{len(rows)} commit{'s' if many else ''} en {branch} no "
           f"{'vienen' if many else 'viene'} de un job de Atta (el último: {sha} {subject}).",
           "Pasa los cambios por un issue con la etiqueta atta para que la colonia los revise.")


def _github_env(root: Path) -> tuple[dict | None, str | None]:
    """(environment of the project's GitHub account, why it cannot be built). (None, None): no
    link, gh and git keep the environment as it is."""
    try:
        if accounts.github_link(root) is None:
            return None, None
        return accounts.github_env(os.environ, root), None
    except accounts.AccountsError as exc:
        return None, str(exc)


def _git(r: Report, root: Path, is_repo: bool, branch: str, genv: dict | None = None) -> None:
    remote = f"origin/{branch}"
    checkout = "checkout principal"
    if not is_repo:
        for what in ("remoto origin", remote, checkout):
            r.skip(what, "no es un repo git")
        return
    proc = _proc(["git", "remote", "get-url", "origin"], root)
    url = proc.stdout.strip() if proc is not None and proc.returncode == 0 else ""
    if not url:
        r.fail("no hay remoto origin", "Agrega el remoto de GitHub: git remote add origin <url>.")
        r.skip(remote, "no hay remoto origin")
        r.skip(checkout, "no hay remoto origin")
        return
    r.ok(f"remoto origin: {url}")
    proc = _proc(["git", "ls-remote", "--heads", "origin", branch], root, genv)
    if proc is None or proc.returncode != 0:
        r.fail(f"no pude consultar origin: {_last_line(proc)}",
               "Revisa tu conexión y el acceso al remoto (git ls-remote origin).")
        r.skip(checkout, f"no pude consultar {remote}")
        return
    sha = next((line.split()[0] for line in proc.stdout.splitlines()
                if line.split()[-1:] == [f"refs/heads/{branch}"]), None)
    if sha is None:
        r.fail(f"no encontré la rama {branch} en origin",
               f"Atta integra solo en {branch} (nunca en main): créala en origin, "
               f"p. ej. git push origin HEAD:{branch}.")
        r.skip(checkout, f"falta {remote}")
        return
    r.ok(f"{remote} existe: ahí integra Atta")
    head = _proc(["git", "rev-parse", "--abbrev-ref", "HEAD"], root)
    current = head.stdout.strip() if head is not None and head.returncode == 0 else "HEAD"
    if current != branch:
        shown = "HEAD suelto" if current == "HEAD" else current
        r.fail(f"el checkout principal está en «{shown}», no en {branch}",
               gate.branch_hint(branch))
        return
    known = _proc(["git", "cat-file", "-e", f"{sha}^{{commit}}"], root)
    ancestor = None
    if known is not None and known.returncode == 0:
        ancestor = _proc(["git", "merge-base", "--is-ancestor", sha, "HEAD"], root)
    if ancestor is not None and ancestor.returncode == 0:
        r.ok(f"el checkout principal ({current}) está al día con {remote}")
    else:
        r.warn(f"el checkout principal ({current}) está atrás de {remote}",
               f"Ponlo al día: git pull --ff-only origin {branch} (el Filtro lee "
               "atta/checks.json de este checkout).")


def _baseline(r: Report, root: Path, cfg: dict, is_repo: bool, jobs_dir=None) -> None:
    """H3: announce `gate.baseline` (mode and cached result of the current origin/<integration>);
    never runs the checks and never touches the network."""
    if not is_repo:
        return
    status, text = baseline.describe(root, cfg, jobs_dir=jobs_dir)
    if status == "ok":
        r.ok(text)
    else:
        if "dejan archivos sin seguimiento" in text:
            r.warn(text, "Agrega esos archivos al .gitignore y corre atta baseline --refresh.")
        else:
            r.warn(text, f"Pon {cfg['integration_branch']} en verde y corre atta baseline "
                         "--refresh (con enforce, Atta no empieza jobs nuevos sobre una base "
                         "en rojo).")


def _red_base(r: Report, cfg: dict, is_repo: bool) -> None:
    """P1: announce `gate.red_base` and, when the config never set it, that its default is `warn`
    (a project that predates the key); never touches the file."""
    if not is_repo:
        return
    gate_cfg = cfg.get("gate") if isinstance(cfg.get("gate"), dict) else {}
    mode = gate_cfg.get("red_base", "warn")
    what = {"off": "no comprueba que los tests nuevos del job fallen en la base",
            "warn": "avisa si los tests nuevos del job pasan también en la base, sin gastar ronda",
            "enforce": "devuelve una ronda a la Cortadora si los tests nuevos del job pasan "
                       "también en la base"}[mode]
    note = ("" if "red_base" in gate_cfg else
            "; es el valor por defecto, nuevo: para cambiarlo, atta settings set gate.red_base "
            "off|enforce")
    r.ok(f"gate.red_base: {mode} ({what}{note})")


def _stalled(r: Report, root: Path, cfg: dict, jobs_dir=None) -> None:
    """A1 (S7): one ⚠ per job whose running stage outlived its limit; reads job files only."""
    store = JobStore(jobs_dir if jobs_dir is not None else project.jobs_dir(root))
    now = utcnow()
    for jid in store.list_ids():
        try:
            job = store.load(jid)
        except StoreError:
            continue
        found = stall.check(job, cfg, now)
        if found:
            r.warn(f"{jid}: {stall.message(found)}")


def _lessons(r: Report, root: Path) -> None:
    """S4: near-duplicate lessons and lessons repeated enough to become a check (read-only)."""
    try:
        lessons = memory.Lessons(root).load()
    except memory.LessonsError as exc:
        r.warn(str(exc))
        return
    extra = sum(len(g) - 1 for g in memory.near_duplicate_groups(lessons))
    if extra:
        if extra == 1:
            r.warn(f"Hay 1 lección casi repetida en {memory.LESSONS_LABEL}: la cosecha ya la "
                   "agrupa; revísala y únela con la vieja.")
        else:
            r.warn(f"Hay {extra} lecciones casi repetidas en {memory.LESSONS_LABEL}: la cosecha "
                   "ya las agrupa; revisa y une las viejas.")
    repeated = sum(1 for l in lessons if l.times >= memory.REPEATED_TIMES)
    if repeated:
        what = ("1 lección se repitió", "conviértela") if repeated == 1 else (
            f"{repeated} lecciones se repitieron", "conviértelas")
        r.warn(f"{what[0]} {memory.REPEATED_TIMES} veces o más: {what[1]} en un check o una "
               "regla ast-grep (atta/checks.json).")


OTHER_FACTORY = "otras fábricas en la cola"
LIST_LIMIT = 100


def _github_account(r: Report, root: Path, genv: dict | None, why: str | None) -> str | None:
    """The row of the project's GitHub account. Returns the linked login ("" when there is none,
    None when the link cannot be used: the caller skips the checks that need it)."""
    try:
        link = accounts.github_link(root)
    except accounts.AccountsError as exc:
        r.fail(f"cuenta de GitHub del proyecto: {exc}",
               f"Corrige o borra {accounts.accounts_file()} y enlaza de nuevo con atta account "
               "link github <usuario> en tu terminal.")
        return None
    if link is None:
        return ""
    login = link["login"]
    if why is not None:
        r.fail(f"cuenta de GitHub del proyecto: {login} (enlazada) no tiene sesión en gh",
               f"Corre gh auth login con la cuenta {login} en tu terminal, o quita el enlace con "
               f"atta account unlink github. {why}")
        return None
    r.ok(f"cuenta de GitHub del proyecto: {login} (enlazada)")
    return login


def _ssh_origin(r: Report, root: Path, login: str, genv: dict | None) -> None:
    proc = _proc(["git", "remote", "get-url", "origin"], root, genv)
    url = proc.stdout.strip() if proc is not None and proc.returncode == 0 else ""
    if url.startswith("ssh://") or re.match(r"^[\w.-]+@[\w.-]+:", url):
        r.warn(f"origin usa SSH ({url}): git empuja con tu llave SSH, no con la cuenta enlazada "
               f"({login}); gh sí usa esa cuenta",
               "Para que el push use la cuenta enlazada, cambia el remoto a HTTPS: git remote "
               "set-url origin https://github.com/<dueño>/<repo>.git (o usa una llave SSH de "
               f"{login}).")


def _gh(r: Report, root: Path, cfg: dict, jobs_dir=None, genv: dict | None = None,
        why: str | None = None) -> None:
    argv = github.command()
    repo, labels = "repo en gh", "labels de Atta"
    others = OTHER_FACTORY
    proc = _proc([*argv, "--version"], root)
    if proc is None:
        r.fail(f"no encontré gh ({argv[-1]})",
               f"Instala GitHub CLI (https://cli.github.com) o define {github.ENV_VAR}.")
        r.skip("sesión de gh", "gh no está listo")
        r.skip(repo, "gh no está listo")
        r.skip(labels, "gh no está listo")
        r.skip(others, "gh no está listo")
        return
    if proc.returncode != 0:
        r.fail(f"gh no responde: {_last_line(proc)}",
               f"Reinstala GitHub CLI (https://cli.github.com) o revisa {github.ENV_VAR}.")
        r.skip("sesión de gh", "gh no está listo")
        r.skip(repo, "gh no está listo")
        r.skip(labels, "gh no está listo")
        r.skip(others, "gh no está listo")
        return
    r.ok(f"gh instalado ({(proc.stdout.strip().splitlines() or ['gh'])[0]})")
    linked = _github_account(r, root, genv, why)
    if linked is None:
        for what in ("sesión de gh", repo, labels, others):
            r.skip(what, "la cuenta enlazada no tiene sesión")
        return
    if linked:
        _ssh_origin(r, root, linked, genv)
    proc = _proc([*argv, "auth", "status"], root, genv)
    if proc is None or proc.returncode != 0:
        r.fail("gh no tiene una sesión iniciada", "Corre gh auth login.")
        r.skip(repo, "gh no está listo")
        r.skip(labels, "gh no está listo")
        r.skip(others, "gh no está listo")
        return
    r.ok("gh tiene una sesión iniciada")
    who = _proc([*argv, "api", "user", "--jq", ".login"], root, genv)
    login = who.stdout.strip() if who is not None and who.returncode == 0 else ""
    login = login or "?"
    proc = _proc([*argv, "repo", "view", "--json",
                  "name,viewerPermission" if linked else "name"], root, genv)
    name = permission = None
    if proc is not None and proc.returncode == 0:
        try:
            data = json.loads(proc.stdout)
            name = data.get("name") if isinstance(data, dict) else None
            permission = data.get("viewerPermission") if isinstance(data, dict) else None
        except json.JSONDecodeError:
            name = None
    if not name:
        if linked:
            r.fail(f"la cuenta enlazada ({linked}) no ve el repo",
                   f"Dale acceso a {linked} en GitHub, o enlaza otra cuenta que lo vea: atta "
                   "account link github <usuario> (gh auth status lista las cuentas con sesión).")
        else:
            r.fail(f"la cuenta activa de gh ({login}) no ve el repo",
                   "Cambia a una cuenta con acceso: gh auth switch -u <usuario> (gh auth status "
                   "lista tus cuentas), o fija la cuenta de este proyecto: atta account link "
                   "github <usuario>.")
        r.skip(labels, "gh no ve el repo")
        r.skip(others, "gh no ve el repo")
        return
    if linked and permission and permission not in ("ADMIN", "MAINTAIN", "WRITE"):
        r.fail(f"la cuenta enlazada ({linked}) ve el repo {name} pero no puede escribir "
               f"(permiso {permission})",
               f"Dale permiso de escritura a {linked} en el repo, o enlaza otra cuenta: atta "
               "account link github <usuario>.")
        r.skip(labels, "la cuenta enlazada no puede escribir")
        r.skip(others, "la cuenta enlazada no puede escribir")
        return
    r.ok(f"la cuenta {login} de gh ve el repo {name}")
    wanted = [config.label(cfg, key) for key in initcmd.LABEL_STYLE]
    proc = _proc([*argv, "label", "list", "--json", "name", "--limit", "500"], root, genv)
    names = None
    if proc is not None and proc.returncode == 0:
        try:
            rows = json.loads(proc.stdout)
            names = {row.get("name") for row in rows if isinstance(row, dict)}
        except (json.JSONDecodeError, TypeError, AttributeError):
            names = None
    if names is None:
        r.fail(f"no pude listar las labels con gh: {_last_line(proc)}",
               "Revisa gh label list en el proyecto.")
        return
    missing = [w for w in wanted if w not in names]
    if missing:
        r.fail(f"faltan labels de Atta en el repo: {', '.join(missing)}",
               "Corre atta init en tu terminal: crea las labels que faltan.")
    else:
        r.ok(f"labels de Atta en el repo: {', '.join(wanted)}")
    _other_factory(r, root, cfg, jobs_dir, operator=None if login == "?" else login, genv=genv)


def _other_factory(r: Report, root: Path, cfg: dict, jobs_dir=None, operator=None,
                   genv: dict | None = None) -> None:
    """D6 (S7): Atta's comments of another factory on the open queue issues. Reads only; the id of
    this checkout is read, never created (a checkout that never commented owns no id)."""
    proc = _proc([*github.command(), "issue", "list", "--label", cfg["labels"]["queue"],
                  "--state", "open", "--json", "number,comments", "--limit", str(LIST_LIMIT)], root,
                 genv)
    own = factory.read_id(jobs_dir if jobs_dir is not None else project.jobs_dir(root))
    scanned = factory.scan_queue(proc, own, operator=operator, cwd=root)
    if scanned is None:
        r.warn(f"no pude revisar si otra fábrica comenta en la cola: {_last_line(proc)}",
               "Revisa gh issue list en el proyecto.")
        return
    rows, found, unverified = scanned
    seen = f" (revisé los primeros {LIST_LIMIT} issues de la cola)" if len(rows) >= LIST_LIMIT else ""
    if not found:
        r.ok(f"ninguna otra fábrica comenta en los issues de la cola{seen}")
    for other, numbers in sorted(found.items()):
        note = (" No pude verificar los permisos de quien comenta: cuento su marca."
                if other in unverified else "")
        r.warn(f"otra fábrica ({other}) comenta en {', '.join(f'#{n}' for n in numbers)}: en un "
               f"repositorio corre una sola fábrica.{note}{seen}",
               "Apaga la otra fábrica (atta watch/work en otra máquina o checkout): dos fábricas "
               "sobre el mismo repositorio se pisan los issues. "
               + factory.recovery(jobs_dir if jobs_dir is not None else project.jobs_dir(root),
                                  root))


def _has_guard_hook(settings) -> bool:
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    entries = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    for entry in entries if isinstance(entries, list) else ():
        for hook in (entry.get("hooks") or []) if isinstance(entry, dict) else ():
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str) and command.split()[:2] == ["atta", "guard"]:
                return True
    return False


def _factory_account(r: Report) -> None:
    """Which Claude account the factory's agents use (`atta account`); silent without a link."""
    try:
        link = accounts.link_for("claude")
    except accounts.AccountsError as exc:
        r.fail(f"cuenta de la fábrica: {exc} Los jobs fallan hasta corregirlo.",
               f"Corrige o borra {accounts.accounts_file()} (sin él, la fábrica usa tu sesión "
               "activa) y corre atta account link claude en tu terminal.")
        return
    if link is None:  # the factory inherits your session, as always: nothing to report
        return
    spec = accounts.PROVIDERS["claude"]
    live = accounts.probe(spec, accounts.factory_env(os.environ, "claude"))
    who = live["account"] or link.get("account") or live["auth_method"] or "sin correo"
    if live["logged_in"]:
        r.ok(f"cuenta de la fábrica: {who} ({link['method']}, {link['config_dir']})")
    else:
        why = f" ({live['error']})" if live.get("error") else ""
        r.fail(f"cuenta de la fábrica: el enlace ({link['method']}) no tiene sesión{why}; los "
               "jobs fallarán",
               "Corre atta account link claude --relogin en tu terminal (o atta account unlink "
               "claude para volver a tu sesión).")


def _claude(r: Report, root: Path, cfg: dict) -> None:
    agents = root / ".claude" / "agents"
    missing = [f"atta-{role}.md" for role in models.ROLES
               if not (agents / f"atta-{role}.md").is_file()]
    if missing:
        r.fail(f"faltan agentes en .claude/agents: {', '.join(missing)}", RUN_INIT)
    else:
        r.ok(f".claude/agents: los {len(models.ROLES)} agentes de Atta")
    if (root / ".claude" / "skills" / "atta" / "SKILL.md").is_file():
        r.ok(".claude/skills/atta/SKILL.md existe")
    else:
        r.fail("falta .claude/skills/atta/SKILL.md", RUN_INIT)
    if (root / ".claude" / "commands" / "atta.md").is_file():
        r.ok("/atta registrado (.claude/commands/atta.md)")
    else:
        r.fail("falta .claude/commands/atta.md: /atta no aparece en Claude Code", RUN_INIT)
    path = root / ".claude" / "settings.json"
    no_hook = ".claude/settings.json no tiene el hook «atta guard»: el guard no bloquea nada"
    hook_hint = "Corre atta init en tu terminal (agrega el hook sin tocar lo tuyo)."
    if not path.is_file():
        r.fail("falta .claude/settings.json: el guard no bloquea nada", hook_hint)
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            r.fail(f".claude/settings.json no es JSON válido ({exc})",
                   "Corrígelo a mano y corre atta init en tu terminal.")
        else:
            if _has_guard_hook(data):
                r.ok("hook del guard instalado (.claude/settings.json)")
            else:
                r.fail(no_hook, hook_hint)
    version = _claude_version()
    if version:
        r.ok(f"Claude Code {version}")
    else:
        r.warn("no encontré claude en el PATH", "Instala Claude Code para correr /atta.")
    _factory_account(r)
    try:
        diff, _ = initcmd.outdated(root, cfg=cfg)
    except (initcmd.InitError, config.ConfigError) as exc:
        r.warn(f"no pude comparar los archivos de Atta: {exc}")
        return
    if diff:
        r.warn(f"archivos de Atta desactualizados: {', '.join(rel for rel, _ in diff)}",
               "Corre atta init --force en tu terminal (atta init --check muestra la lista).")
    else:
        r.ok("archivos de Claude Code al día con esta versión de Atta")
    _agents_md(r, root)


def _agents_md(r: Report, root: Path) -> None:
    """J5: the neutral AGENTS.md at the project root (a warning, never a failure)."""
    if not (root / "AGENTS.md").is_file():  # present: no line, the report stays as it was
        r.warn("falta AGENTS.md en la raíz del proyecto: los agentes no saben consultar la "
               "bitácora", "Corre atta init en tu terminal (lo crea sin tocar lo tuyo).")


def _tracked(root: Path, rel: str) -> bool:
    proc = _proc(["git", "-C", str(root), "ls-files", "--error-unmatch", "--", rel])
    return proc is not None and proc.returncode == 0


def _legacy_lessons(r: Report, root: Path) -> None:
    """J2: the old `atta/memory/lessons.md` (a warning, never a failure; no line when it does not
    exist, so the report stays as it was). Tracked by git it cannot be renamed by the spine:
    the fix is `git rm`."""
    if not (root / "atta" / "memory" / "lessons.md").is_file():
        return
    if _tracked(root, "atta/memory/lessons.md"):
        r.warn("atta/memory/lessons.md es el formato viejo de las lecciones y está versionado: "
               "ahora van una por archivo en atta/memory/lessons/<nombre>.md",
               "Deja que el próximo atta merge o atta handoff convierta sus lecciones (commit de "
               "la espina) y después quítalo con git rm atta/memory/lessons.md y commitea; Atta "
               "no renombra un archivo versionado.")
        return
    r.warn("atta/memory/lessons.md es el formato viejo de las lecciones (sin versionar): ahora "
           "van una por archivo en atta/memory/lessons/<nombre>.md y viajan en el PR de cada job",
           "No hace falta convertirlo a mano: el próximo atta merge o atta handoff lo convierte en "
           "atta/memory/lessons/<nombre>.md dentro del commit de la espina (Atta-Spine: "
           "journal) y, ya mergeado, lo renombra a lessons.md.migrated. Si ya lo convertiste, "
           "mueve o borra el viejo.")


def _spine_ignored(r: Report, root: Path, is_repo: bool) -> None:
    """J2: a .gitignore that ignores atta/journal or atta/memory/lessons stops the spine from
    committing the job's memory (a warning; no line when they are not ignored)."""
    if not is_repo:
        return
    probes = ("atta/journal/", "atta/memory/lessons/", "atta/journal/x.md",
              "atta/memory/lessons/x.md")
    procs = [_proc(["git", "-C", str(root), "check-ignore", "-q", "--", probe])
             for probe in probes]  # (`-q` takes one path at a time)
    if any(p is not None and p.returncode == 0 for p in procs):
        r.warn(".gitignore ignora atta/journal o atta/memory/lessons: la espina no puede "
               "commitear la bitácora y las lecciones del job (no viajan en el PR)",
               "Quita esa línea de .gitignore: solo /atta/jobs/ y /.worktrees/ deben ignorarse.")


def collect(root: str | Path, *, no_github: bool = False, jobs_dir=None) -> Report:
    root = Path(root).resolve()
    r = Report()
    _tools(r)
    is_repo, cfg = _project(r, root)
    genv, why = (None, None) if no_github else _github_env(root)
    _git(r, root, is_repo, cfg["integration_branch"], genv)
    _uncommitted(r, root, is_repo, cfg["integration_branch"])
    _ci(r, root)
    _audit(r, root, is_repo, cfg)
    _baseline(r, root, cfg, is_repo, jobs_dir)
    _red_base(r, cfg, is_repo)
    _stalled(r, root, cfg, jobs_dir)
    _legacy_lessons(r, root)
    _spine_ignored(r, root, is_repo)
    _lessons(r, root)
    if no_github:
        r.skip("GitHub (gh y labels)", "--no-github")
    else:
        _gh(r, root, cfg, jobs_dir, genv, why)
    _claude(r, root, cfg)
    return r


def run(root: str | Path, *, no_github: bool = False, jobs_dir=None) -> int:
    """Run every check on `root`, print the report and return 0 (no ✗) or 1."""
    root = Path(root).resolve()
    report = collect(root, no_github=no_github, jobs_dir=jobs_dir)
    print(render(root, report, _marks(sys.stdout)))
    return FAILED if report.count("fail") else OK


def cmd_doctor(args, cfg, jobs) -> int:
    """Entry point for cli.py; reads the config itself so an invalid one is a ✗, not exit 2."""
    return run(args.root, no_github=args.no_github, jobs_dir=jobs.root)


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "doctor", help="Revisa si la máquina y el proyecto están listos para correr Atta.",
        description="Revisa, sin escribir nada: atta y atta-board en el PATH, Python con pip, "
                    "repo git, atta/config.json (avisa si tu routing propio no tiene al "
                    "Rastreador en riesgo alto o si no define routing_matrix: el routing por "
                    "defecto ahora depende del riesgo), atta/checks.json con checks (avisa si el "
                    "shell o el primer comando de un check no está en el PATH), ast-grep si hay "
                    "sgconfig.yml, origin y origin/develop, que el checkout principal esté en "
                    "develop (falla si no) y al día, gate.baseline (el modo y el último "
                    "resultado guardado de la base; no corre los checks), gh (instalado, con "
                    "sesión, con acceso al repo), las labels de Atta, los agentes, el skill, el "
                    "comando /atta, el hook del guard, Claude Code y que los archivos estén al "
                    "día (como atta init --check).",
        epilog="Códigos de salida: 0 sin fallas (los avisos ⚠ no fallan), 1 hay al menos una "
               "falla ✗.")
    p.add_argument("--no-github", action="store_true",
                   help="no consulta gh (cuenta, repo y labels)")
    p.set_defaults(func=cmd_doctor, tolerates_bad_config=True)
