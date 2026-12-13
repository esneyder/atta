"""El Filtro: deterministic gate run on a job worktree.

`atta/checks.json` (always read from the MAIN checkout, never from the worktree; S6: when the main
checkout is NOT on the integration branch and `origin/<integration_branch>` exists, from that ref
via `git show`, as are sgconfig.yml and its rule folders, so the checked-out branch does not stop
the gate; on the integration branch itself the working tree is read) has this shape::

    {
      "checks": [
        {"name": "tests", "run": "python -m unittest", "shell": {"windows": "pwsh", "default": "bash"}},
        {"name": "lint", "run": "ruff check .", "shell": "bash", "timeout_s": 120}
      ],
      "timeout_s": 900
    }

- `checks`: ordered list; they run in this order with the worktree as cwd and the gate stops at the
  first failure (fail-fast). An empty list makes the gate FAIL: a project without real checks never
  passes silently.
- `name`: non-empty text shown in the report. `run`: the command, passed as ONE argument to the
  shell's command flag (`bash -c`, `sh -c`, `pwsh -Command`, `powershell -Command`, `cmd /c`).
- `shell`: a shell name or a map by OS with keys `windows`, `macos`, `linux` and `default`.
  Optional; when missing the first shell found on PATH is used: `pwsh`, `powershell`, `cmd` on
  Windows; `bash`, `sh` elsewhere. An explicit shell is never swapped silently.
- `timeout_s`: per-check limit in seconds (global value, overridable per check). Default 900.
  It holds even if a background child keeps the output open: output goes to a temp file, the
  whole process tree is killed on timeout.
- `when` (S2, tiered checks): `always` (default) or `risk>=medium`. In a `checks` round whose
  effective risk (risk.evaluate: max of intake, rules on the diff and previous) is low, the
  `risk>=medium` checks are skipped and checks.md says so; when that would leave no check, all
  run. `merge-checks` always runs every check.

- `junit` (S1, optional): path relative to the worktree of the JUnit XML the check writes. The
  baseline records the failing test ids per check and the gate compares test by test (see
  `_base_failure`); without it, or without the file, only the whole check is compared.
- `heavy` (S3, optional bool) with config `gate.heavy_slots`: at most that many heavy checks run at
  once on the machine (lock.heavy_slot). Every check gets `ATTA_CHANGED_FILES` (paths the job
  changed vs the base, newline separated, deleted files excluded) and `ATTA_CHANGED_FILES_LIST`
  (UTF-8 file outside the worktree, one path per line); the baseline sets neither.
- A failing check is rerun once before it is classified (S2) unless the base already has that
  failure; passing on the rerun is `flaky` (report `## Flaky`, a `flaky` event in the job's
  events.jsonl, `GateResult.flaky`).

Before the checks the gate validates `base_ref`: it must not be empty nor start with `-`, it must
resolve to a commit different from HEAD, share history with HEAD (a merge-base exists) and not
already contain HEAD. Otherwise GateError: a base can never hide the diff. Every git command runs
with `--no-replace-objects` (and `GIT_NO_REPLACE_OBJECTS=1`), so `git replace` cannot disguise it.

The gate FAILS without running checks when:
- the diff `<base>...HEAD` adds, modifies, deletes, renames, copies or retypes ANY file whose path
  (original or new) matches `protected_paths` from config.json (globs with `**`, compared without
  case, backslashes and a leading `./` normalised);
- the worktree has uncommitted changes (`git status --porcelain` not empty, or index entries
  hidden with skip-worktree / assume-unchanged).

Failure kinds (T9, S2): every FAIL is `config`, `code`, `base` or `env`, written as the third line of the report
(`KIND: config|code`) and in `GateResult.kind`. `config` is what a person fixes in the main
checkout and the Cortadora never can: no checks in checks.json, checks.json unreadable or invalid,
a check's shell or the ast-grep binary missing, the first command of a check missing (T6: a bare
name not on the PATH, PATHEXT on Windows; a path like `./scripts/x.sh` in neither the main
checkout nor the worktree; builtins, `VAR=value` prefixes and words with expansions are never
flagged), ast-grep rules failing their own tests, or the main
checking out another branch than `integration_branch` (only checked when that branch exists in
the main checkout locally and there is no origin/<branch> to read the configuration from (S6);
message: «El checkout principal está en «main»;
Atta lee checks.json y las reglas desde develop. Corre: git switch develop»). Those are checked
first (`## Configuración`) and run nothing else. Everything else is `code`: protected paths,
dirty worktree, scope enforce, ast-grep error findings or bad output, a failing or timed-out
check. S2: a check that timed out or exited 127 again on its rerun is the fourth kind, `env`
(`KIND: env`, `## Entorno`): it goes to needs-human without spending a round like `config` and
`base`, and only a person retries it (a script the diff itself deleted from the worktree stays
`code`).
A third kind, `base` (U8), is a FAIL where every failing check also failed on the cached baseline
(baseline.py) of the base SHA the job started from (job.json `base_sha`): it is the base's, not
the code's. The report says so under `## Base en rojo` (checks, SHA, what to do) and `atta next`
sends it to needs-human like `config`, without spending a round (job.json
`gate_failure: {kind: base, reason}`; unlike `config` it is never retried by itself). A check that
failed on the job while the base had it green stays `code`; when a base-red check fails next to a
new failure the report lists the base-red ones under `## Ya fallaban en la base`
(`report_base_failing`). The run only goes past a base-red failure to look for a new one; with an
unknown base (no cache, `gate.baseline: off`, another SHA, a cache without per-check results) the
gate is fail-fast and writes exactly what it always did. S1: with `junit` on both sides the failing
tests decide instead of the check's name.
A report without `KIND:` (older Atta) counts as `code` (`report_kind`). `atta next`
sends a `config` FAIL to needs-human without spending a round and retries the gate in the same
round once `config_problems` finds nothing (next.py). A `checks` run records the outcome in
job.json (`gate_failure: {kind: config, reason}`, removed by any other outcome) when
`<round_dir>/..` is a job folder.

For misconfiguration of Atta itself (bad base_ref, bad protected_paths, bad risk_rules) it raises
GateError and writes no report.

Then, in this order (checks.md gets one section each):
- `## Frescura` (K14, `checks` only): `git ls-remote` (never a fetch) tells whether the main
  checkout's integration branch is behind origin: a warning, never a failure.
- `## Alcance` (K8, G5, `checks` only; see scope.py): the diff against the spec's `FILES:`, the
  diff size against `scope.max_files`, and from round 2 on the round's own changes against the
  previous round's findings. Warnings; `scope.enforce: true` makes the first and third FAIL
  (no checks run).
- `## ast-grep` (K4, both kinds): without a sgconfig.yml (or with empty ruleDirs) in the MAIN
  checkout the step is skipped. With rules and no `ast-grep`/`sg` binary it FAILS. With
  `testConfigs`, `ast-grep test --skip-snapshot-tests` runs first and its failure FAILS. Then
  `ast-grep scan --config <main>/sgconfig.yml --json=stream -- <files>` over the diff's
  added/modified files only (rules always from the main checkout: a branch cannot weaken
  them); only `severity: error` matches block, warnings are listed; a non-JSON output or a
  non-zero exit without error matches also FAILS (the exit code alone is never trusted).
  A FAIL here runs no checks; `failed_check` is `ast-grep`.
Warnings of a passing gate are appended to the summary («Avisos en checks.md: alcance.»).

Riesgo por reglas (G3, see risk.py): when `checks` passes, the diff is classified with the
config's `risk_rules`; checks.md gets a `## Riesgo` section and, when `<round_dir>/..` is a job
folder, job.json gets `risk_rules` and `risk_effective` (never lower than before). An effective
risk above the routed one re-plans the review and is appended to the summary
(«El Filtro subió el riesgo a alto: migrations/0003.sql (datos).»). `merge-checks` and a FAIL
never touch the risk.

RED against the base (P1, `gate.red_base` off|warn|enforce, default warn): once the checks of a
`checks` round passed, the test files the diff adds or changes (pure R100 renames aside) must
fail on the job's base (`baseline.red_on_base`: the checks' `red` commands, which get the files in
ATTA_TEST_FILES / ATTA_TEST_FILES_LIST, or else every check on the overlaid base minus those
already red there). If they all pass, `warn` writes `## RED contra la base` in the report and
`red_base` in a `gate` event, `enforce` is a `code` failure. A bug job under `gate.bugfix_red:
enforce` is judged by that older rule only; jobs without test files are skipped.

The report goes to `<round_dir>/<kind>.md` (first line `GATE: PASS|FAIL`, second `COMMIT: <sha>`,
on a FAIL a third `KIND: config|code`) and the combined output of the checks to
`<round_dir>/<kind>.log`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .config import label as config_label
from .lock import LockBusy
from . import ids, risk as risk_rules, scope as scope_rules, voice

CHECKS_RELPATH = Path("atta") / "checks.json"
KINDS = ("checks", "merge-checks")
BASE_RED_SECTION = "## Base en rojo"
BASE_SECTION = "## Ya fallaban en la base"
CHANGED_ENV, CHANGED_LIST_ENV = "ATTA_CHANGED_FILES", "ATTA_CHANGED_FILES_LIST"
CHANGED_TRUNCATED_ENV = "ATTA_CHANGED_FILES_TRUNCATED"
CHANGED_ENV_MAX = 32 * 1024  # A4: bytes of ATTA_CHANGED_FILES; more would risk E2BIG at launch
MERGE_HEAVY_WAIT_S = 120.0  # A6: merge-checks hold the base lock: a short wait for a heavy slot
ENV_SECTION = "## Entorno"
FLAKY_SECTION = "## Flaky"
BUGFIX_RED_SECTION = "## Bugfix en rojo"
BUGFIX_NO_TESTS = ("El issue es un bug y el job no agrega ni cambia tests: un bugfix empieza con "
                   "un test que falla sin el arreglo.")
BUGFIX_GREEN_ON_BASE = ("El test nuevo pasa también en la base ({sha7}): no reproduce el bug. Un "
                        "bugfix empieza con un test que falla sin el arreglo.")
RED_BASE_SECTION = "## RED contra la base"
RED_BASE_GREEN = ("Los tests nuevos del job pasan también en la base ({sha7}): no prueban el "
                  "cambio. Al menos uno de los tests que el job agrega o cambia tiene que fallar "
                  "sin el cambio.")
RED_BASE_WARN = ("Aviso (gate.red_base: warn, no gasta ronda): " + RED_BASE_GREEN)
RED_BASE_DEFAULT = "warn"
DEFAULT_TIMEOUT_S = 900
# Default shell candidates by platform, in order of preference (first one found on PATH wins).
DEFAULT_SHELLS = {"windows": ("pwsh", "powershell", "cmd"), "default": ("bash", "sh")}
KILL_GRACE_S = 2
TAIL_LINES = 80
DIRTY_SUMMARY = "El Filtro no pasó: el worktree tiene cambios sin commitear."
# Environment that could point git at another repository/index; dropped for gate git calls.
_GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                 "GIT_REPLACE_REF_BASE", "GIT_GRAFT_FILE")
PLATFORM_KEYS = ("windows", "macos", "linux")

# Shell name -> flags placed between the executable and the `run` string.
SHELLS = {
    "bash": ["-c"],
    "sh": ["-c"],
    "pwsh": ["-NoProfile", "-NonInteractive", "-Command"],
    "powershell": ["-NoProfile", "-NonInteractive", "-Command"],
    "cmd": ["/d", "/s", "/c"],
}

PLACEHOLDER_HINT = "Agrega los checks reales del proyecto en atta/checks.json."

# Tiered checks (S2, L4): `when` of a check; `risk>=medium` is skipped on an effective low risk.
WHEN_ALWAYS, WHEN_MEDIUM = "always", "risk>=medium"
WHENS = (WHEN_ALWAYS, WHEN_MEDIUM)

# ast-grep (K4): rules come only from the MAIN checkout's sgconfig.yml.
SGCONFIG_NAMES = ("sgconfig.yml", "sgconfig.yaml")
AST_GREP_BINARIES = ("ast-grep", "sg")
AST_GREP_STEP = "ast-grep"
AST_GREP_HINT = ("Instala ast-grep (npm i -g @ast-grep/cli, pip install ast-grep-cli o cargo "
                 "install ast-grep) o quita sgconfig.yml del checkout principal.")
AST_GREP_BATCH = 100
# cmd.exe re-parses the arguments of a .cmd/.bat launcher: these characters could run commands.
_CMD_UNSAFE = frozenset('&|<>^%!"\r\n')
_which = shutil.which  # patched in tests
_command_which = shutil.which  # the first command of a check (T6); patched in tests

# T6 (S6): the first command of every check must exist before anything runs. Words that are not
# programs (shell builtins, keywords, PowerShell aliases) are never looked up, and a first word
# that cannot be read with certainty (expansions, substitutions, grouping) is never flagged.
_POSIX_BUILTINS = frozenset(
    ": . ! [ alias bg bind break builtin caller case cd command compgen complete compopt "
    "continue coproc declare dirs disown do done echo elif else enable esac eval exec exit "
    "export false fc fg fi for function getopts hash help history if in jobs kill let local "
    "logout mapfile popd printf pushd pwd read readarray readonly return select set shift "
    "shopt source suspend test then time times trap true type typeset ulimit umask unalias "
    "unset until wait while".split())
_CMD_BUILTINS = frozenset(
    "assoc break call cd chdir cls color copy date del dir echo endlocal erase exit for ftype "
    "goto if md mkdir mklink move path pause popd prompt pushd rd rem ren rename rmdir set "
    "setlocal shift start time title type ver verify vol".split())
_PWSH_WORDS = frozenset(
    ". % ? begin break catch class continue data do dynamicparam else elseif end enum exit "
    "filter finally for foreach function if param process return switch throw trap try until "
    "using while ac cat cd chdir clc clear clhy cli clp cls clv cnsn compare copy cp cpi cpp "
    "curl cvpa dbp del diff dir dnsn ebp echo epal epcsv epsn erase etsn exsn fc fhx fl ft fw "
    "gal gbp gc gcb gci gcm gcs gdr ghy gi gin gjb gl gm gmo gp gps gpv group gsn gsnp gsv gtz "
    "gu gv gwmi h history icm iex ihy ii ipal ipcsv ipmo ipsn irm ise iwmi iwr kill lp ls man "
    "md measure mi mount move mp mv nal ndr ni nmo npssc nsn nv ogv oh popd ps pushd pwd r rbp "
    "rcjb rcsn rd rdr ren ri rjb rm rmdir rmo rni rnp rp rsn rsnp rujb rv rvpa rwmi sajb sal "
    "saps sasv sbp sc scb select set shcm si sl sleep sls sort sp spjb spps spsv start stz "
    "sujb sv swmi tee trcm type wget where wjb write".split())
# Characters that make a word an expansion, a pattern or shell grammar (never flagged).
_COMMAND_META = {"posix": frozenset("$`\\(){}[]<>|&;*?~#!"),
                 "cmd": frozenset('%!^&|<>()/'),
                 "pwsh": frozenset("$`(){}[]<>|&;@#,")}
# Characters that expand even inside double quotes.
_QUOTED_META = {"posix": frozenset("$`\\"), "cmd": frozenset("%!"), "pwsh": frozenset("$`")}
_QUOTES = {"posix": "'\"", "cmd": '"', "pwsh": "'\""}
_ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=")

# Freshness preflight (K14): `git ls-remote` never waits longer than this.
FRESHNESS_TIMEOUT_S = 15

# Failure kinds (T9): `config` is for a person (never spends a round), `code` for the Cortadora.
KIND_CONFIG, KIND_CODE, KIND_BASE = "config", "code", "base"
# S2: `env` is a check that timed out or exited 127 again on the rerun: the machine, not the code.
KIND_ENV = "env"
FAILURE_KINDS = (KIND_CONFIG, KIND_CODE, KIND_BASE, KIND_ENV)
ENV_EXIT = 127
CONFIG_NOTE = ("Esto lo corrige una persona en el checkout principal, nunca la Cortadora: no "
               "gasta ronda.")
AST_GREP_MISSING = ("hay reglas de ast-grep (sgconfig.yml) y no encontré el binario ast-grep "
                    "(ni sg) en el PATH.")


class GateError(RuntimeError):
    """The gate is misconfigured (never raised for a failing check)."""


class BaseContainsHead(GateError):
    """The base already contains HEAD, so the diff would be empty (S2: it is also what a PR merged
    by hand looks like from the worktree)."""


class BaseSameAsHead(BaseContainsHead):
    """The base points at the very same commit as HEAD (what a fast-forward hand merge looks like);
    it closes the job like BaseContainsHead when the PR is merged, else it is a plain GateError."""


@dataclass
class GateResult:
    passed: bool
    commit: str
    failed_check: str | None
    duration_s: float
    summary: str
    report: Path
    log: Path
    risk: dict | None = None  # {risk, categories, reasons} when `checks` passed
    kind: str | None = None  # on a FAIL: `config` (for a person) or `code` (for the Cortadora)
    red_base: str | None = None  # P1: `red`, `green_on_base` or `skipped`; None when it did not run
    flaky: list = field(default_factory=list)  # S2: checks that failed and passed on the rerun


@dataclass
class _CheckRun:
    name: str
    exit_code: int | None
    duration_s: float
    timed_out: bool
    output: str
    # S1: ids of the failing tests the check's JUnit file lists (sorted); None when the check has
    # no `junit`, passed, or the file is missing/unreadable (then only the check is compared).
    failed_tests: list | None = None
    # S2: the first run of a check that was rerun (it failed; this run is the rerun)
    first: "_CheckRun | None" = None

    @property
    def flaky(self) -> bool:
        return self.first is not None and self.ok

    @property
    def env(self) -> bool:
        """A timeout or exit 127: what a saturated or broken machine does, not what code does."""
        return not self.ok and (self.timed_out or self.exit_code == ENV_EXIT)

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.exit_code == 0


# ---------------------------------------------------------------- platform and shells

def platform_key() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _find_shell(name: str, which=shutil.which) -> str | None:
    exe = which(name)
    if exe is None and name == "cmd":
        exe = os.environ.get("COMSPEC")
    return exe or None


def default_shell(key: str | None = None, which=shutil.which) -> str:
    """First shell of DEFAULT_SHELLS[key] found on PATH (the last candidate if none is found)."""
    key = key or platform_key()
    candidates = DEFAULT_SHELLS.get(key, DEFAULT_SHELLS["default"])
    for name in candidates:
        if _find_shell(name, which):
            return name
    return candidates[-1]


def select_shell(spec, key: str | None = None, *, which=shutil.which) -> str:
    """Shell name for platform `key` from a name or a {windows|macos|linux|default: name} map.

    With no `spec` the platform default is picked from what is installed (see DEFAULT_SHELLS).
    """
    key = key or platform_key()
    if spec is None:
        return default_shell(key, which)
    if isinstance(spec, str):
        name = spec
    elif isinstance(spec, dict):
        name = spec.get(key, spec.get("darwin") if key == "macos" else None) or spec.get("default")
        if not name:
            raise GateError(f"checks.json: shell no define «{key}» ni «default».")
    else:
        raise GateError("checks.json: shell debe ser un texto o un objeto por sistema operativo.")
    if name not in SHELLS:
        raise GateError(f"checks.json: shell «{name}» no soportado (usa: {', '.join(SHELLS)}).")
    return name


def shell_command(shell: str, run: str, *, platform_key: str | None = None,
                  which=shutil.which) -> list[str]:
    """Argument list that runs `run` as a single argument of the shell's command flag."""
    if shell not in SHELLS:
        raise GateError(f"checks.json: shell «{shell}» no soportado.")
    exe = _find_shell(shell, which)
    if not exe:
        raise GateError(f"No se encontró el shell «{shell}» en el PATH de este equipo.")
    return [exe, *SHELLS[shell], run]


def _popen_args(shell: str, argv: list[str]):
    # cmd.exe does not follow the MS C argv quoting rules: build its command line verbatim.
    # `/s /c "<run>"` strips only the outer quotes, so `run` reaches cmd unchanged.
    if shell == "cmd" and os.name == "nt":
        return f'"{argv[0]}" {" ".join(SHELLS["cmd"])} "{argv[-1]}"'
    return argv


# ---------------------------------------------------------------- checks.json

PIN_DIR = ".baseline"  # under the jobs folder, next to the baseline cache (conductor-owned)


def _pin_file(jobs_dir, branch: str) -> Path:
    return Path(jobs_dir) / PIN_DIR / ("config-ref-" + re.sub(r"[^A-Za-z0-9._-]", "_", branch)
                                       + ".sha")


PIN_TIMEOUT_S = 60  # ls-remote / fetch that fix the pin (the network may be slow)
_PIN_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


_STDERR_NOISE = ("please make sure", "and the repository exists", "hint:")


def _stderr_summary(raw, default: str, limit: int = 240) -> str:
    """A-10: a short, informative excerpt of a git stderr: the first non-empty lines without
    git's boilerplate («Please make sure you have the correct access rights…»), joined and cut.
    `default` when nothing informative is left."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else (raw or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    useful = [ln for ln in lines if not ln.lower().startswith(_STDERR_NOISE)] or lines
    if not useful:
        return default
    out = " | ".join(useful[:2])
    return out if len(out) <= limit else out[:limit - 1] + "…"


def _remote_branch_sha(main_checkout: Path, branch: str) -> tuple[str | None, str]:
    """(sha, why): the commit `git ls-remote origin refs/heads/<branch>` reports; sha is None and
    `why` says so when origin is unreachable, has no such branch or answers nonsense."""
    env = dict(_git_env(), GIT_TERMINAL_PROMPT="0", LC_ALL="C", LANG="C")
    ref = f"refs/heads/{branch}"
    try:
        proc = subprocess.run(["git", "--no-replace-objects", "-C", str(main_checkout),
                               "ls-remote", "origin", ref], capture_output=True,
                              stdin=subprocess.DEVNULL, env=env, timeout=PIN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return None, f"git ls-remote tardó más de {PIN_TIMEOUT_S} s"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    if proc.returncode != 0:
        return None, _stderr_summary(proc.stderr, "git ls-remote falló")
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        sha, _, name = line.partition("\t")
        if name.strip() == ref and _PIN_RE.fullmatch(sha.strip()):
            return sha.strip(), ""
    return None, f"origin no tiene la rama {branch}"


def _has_commit(main_checkout: Path, sha: str) -> bool:
    proc = _git_quick(Path(main_checkout), "cat-file", "-e", f"{sha}^{{commit}}")
    return proc is not None and proc.returncode == 0


def record_config_pin(jobs_dir, main_checkout: Path, branch: str) -> str | None:
    """The sha pinned (see `record_config_pin_detail`), None when it could not be."""
    return record_config_pin_detail(jobs_dir, main_checkout, branch)[0]


def record_config_pin_detail(jobs_dir, main_checkout: Path, branch: str) -> tuple[str | None, str]:
    """A8: remember the commit `origin` has for `<branch>` right now. The gate reads the
    configuration from this sha, never from the ref by name: the local ref is shared with every
    job worktree, so a `git update-ref` or `git fetch . x:refs/remotes/origin/<branch>` from one
    of them would otherwise choose the checks that judge that job. The sha comes from
    `git ls-remote origin` (not from the shared ref); when its object is not here yet it is
    fetched first, and the pin is only written once the object is present. None (nothing
    written, an older pin stays) when origin cannot be asked, the branch is missing or the
    object cannot be had. Returns `(sha, why)`: `why` says what failed when `sha` is None (A-6,
    A-8: callers report it without asking origin a second time)."""
    main_checkout = Path(main_checkout)
    sha, why = _remote_branch_sha(main_checkout, branch)
    if sha is None:
        return None, why
    if not _has_commit(main_checkout, sha):
        env = dict(_git_env(), GIT_TERMINAL_PROMPT="0", LC_ALL="C", LANG="C")
        try:
            subprocess.run(["git", "--no-replace-objects", "-C", str(main_checkout), "fetch",
                            "-q", "origin", f"refs/heads/{branch}"], capture_output=True,
                           stdin=subprocess.DEVNULL, env=env, timeout=PIN_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"no pude traer {sha[:12]}: {exc}"
        if not _has_commit(main_checkout, sha):
            return None, f"no pude traer el commit {sha[:12]} de origin"
    path = _pin_file(jobs_dir, branch)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(sha + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        return None, f"no pude escribir el pin: {getattr(exc, 'strerror', None) or exc}"
    return sha, ""


def _read_pin(jobs_dir, branch: str) -> str | None:
    """The recorded pin: None when there is none (or no `jobs_dir`). A pin file that exists but is
    not a full lowercase hex sha is a GateError: it is never skipped for the shared ref."""
    if jobs_dir is None:
        return None
    path = _pin_file(jobs_dir, branch)
    try:
        value = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise GateError(f"No pude leer el pin de la configuración ({path}): "
                        f"{getattr(exc, 'strerror', None) or exc}. {PIN_REMEDY}") from exc
    if not _PIN_RE.fullmatch(value):
        raise GateError(f"El pin de la configuración de origin/{branch} ({path.name}) no es un "
                        f"sha válido; el Filtro no lo reemplaza por el ref local. {PIN_REMEDY}")
    return value


PIN_REMEDY = ("Corre `atta baseline --refresh` (o espera la vuelta del conductor) para volver a "
              "fijarlo.")


def config_ref(main_checkout: Path, branch: str | None, jobs_dir=None) -> str | None:
    """S6: what to read the configuration from when the main checkout is NOT on `<branch>`: the
    sha pinned for `origin/<branch>` (A8). Without a recorded pin it is fixed on the spot from
    `git ls-remote origin` (the shared local ref is never trusted); a pin that exists but is not
    valid, whose object is missing, or an origin that cannot be asked, is a GateError (config
    stop), never a fallback to the shared ref. None (callers read the working tree as before)
    when on the branch, without an `origin` remote, or outside a git repo. Without `jobs_dir`
    (no place for a pin) the local ref `refs/remotes/origin/<branch>` is used when it exists."""
    if not branch:
        return None
    main_checkout = Path(main_checkout)
    # On the integration branch itself the working tree IS the configuration a person edits and
    # retries (config_hash, `atta next`); only another branch (or a detached HEAD) reads the ref.
    here = _git_quick(main_checkout, "symbolic-ref", "--short", "-q", "HEAD")
    if here is not None and here.returncode == 0 and here.stdout.decode(
            "utf-8", "replace").strip() == branch:
        return None
    if jobs_dir is None:
        ref = f"refs/remotes/origin/{branch}"
        proc = _git_quick(main_checkout, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
        return ref if proc is not None and proc.returncode == 0 else None
    pin = _read_pin(jobs_dir, branch)
    if pin is not None:
        if not _has_commit(main_checkout, pin):
            raise GateError(f"El pin de la configuración de origin/{branch} apunta a un commit "
                            f"que este repositorio no tiene ({pin[:12]}). {PIN_REMEDY}")
        return pin
    remote = _git_quick(main_checkout, "remote", "get-url", "origin")
    if remote is None or remote.returncode != 0:
        return None  # no git repo or no origin: nothing to read a configuration from
    pin, why = record_config_pin_detail(jobs_dir, main_checkout, branch)
    if pin is None:
        raise GateError(f"No hay pin de la configuración de origin/{branch} y no pude fijarlo "
                        f"({why or 'no pude traer el commit'}); el Filtro no lee el ref local "
                        f"compartido. {PIN_REMEDY}")
    return pin


def _ref_failure(label: str, relpath: str, proc) -> GateError:
    why = ("git no respondió a tiempo" if proc is None else
           _stderr_summary(proc.stderr, "git falló"))
    return GateError(f"No pude leer {relpath} de {label} ({why}); el Filtro no usa el checkout "
                     "principal cuando lee de ese ref. Revisa el repositorio y corre "
                     "`atta baseline --refresh` (o espera la vuelta del conductor).")


def _ref_file(main_checkout: Path, ref: str, relpath: str, label: str) -> bytes | None:
    """The bytes of `relpath` in `ref`, None when the ref does not have it; GateError when git
    failed or timed out (absent and unreadable are different problems)."""
    listing = _git_quick(Path(main_checkout), "ls-tree", "--name-only", ref, "--", relpath)
    if listing is None or listing.returncode != 0:
        raise _ref_failure(label, relpath, listing)
    if not listing.stdout.strip():
        return None
    proc = _git_quick(Path(main_checkout), "show", f"{ref}:{relpath}")
    if proc is None or proc.returncode != 0:
        raise _ref_failure(label, relpath, proc)
    return proc.stdout


def _ref_tree(main_checkout: Path, ref: str, relpath: str, dest: Path, label: str = "") -> bool:
    """Extract the directory `relpath` of `ref` into `dest` (regular files only). False when the
    ref has no such directory (or the path is unsafe); GateError when git failed."""
    import io
    import tarfile
    relpath = relpath.strip().strip("/")
    if not relpath or ".." in relpath.replace("\\", "/").split("/") or Path(relpath).is_absolute():
        return False
    listing = _git_quick(Path(main_checkout), "ls-tree", "--name-only", ref, "--", relpath)
    if listing is None or listing.returncode != 0:
        raise _ref_failure(label or ref, relpath, listing)
    if not listing.stdout.strip():
        return False
    try:
        proc = subprocess.run(["git", "--no-replace-objects", "-C", str(main_checkout), "archive",
                               "--format=tar", ref, "--", relpath], capture_output=True,
                              stdin=subprocess.DEVNULL, env=_git_env(),
                              timeout=FRESHNESS_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is None or proc.returncode != 0:
        raise _ref_failure(label or ref, relpath, proc)
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        for member in tar.getmembers():
            target = (dest / member.name).resolve()
            if not member.isfile() or not target.is_relative_to(dest.resolve()):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            data = tar.extractfile(member)
            if data is not None:
                target.write_bytes(data.read())
    return True


def _rule_paths(text: str) -> list[str]:
    """Directories a sgconfig.yml points at: ruleDirs, utilDirs and each testConfigs
    testDir/snapshotDir."""
    keys = _sgconfig_keys(text)
    out = [d for k in ("ruleDirs", "utilDirs") for d in keys.get(k, []) if d]
    for item in keys.get("testConfigs", []):
        m = re.search(r"(?:testDir|snapshotDir)\s*:\s*(\S+)", item)
        if m:
            out.append(_unquote(m.group(1)))
    return out


@contextmanager
def config_view(main_checkout: Path, branch: str | None, jobs_dir=None):
    """S6: `(root, ref)`: a folder to read the Filtro's configuration from. With the ref in use
    (`config_ref`) it is a temporary copy of `atta/checks.json`, the sgconfig.yml and its rule
    folders exactly as that ref has them (git show/archive); NOTHING comes from the working tree
    of the branch checked out in the main checkout, so a file the ref lacks stays absent (B2).
    GateError when git cannot read the ref. Without the ref it is the main checkout itself and
    `ref` is None."""
    main_checkout = Path(main_checkout)
    ref = config_ref(main_checkout, branch, jobs_dir)
    if ref is None:
        yield main_checkout, None
        return
    label = f"origin/{branch}"
    with tempfile.TemporaryDirectory(prefix="atta-config-") as tmp:
        view = Path(tmp)
        rel = CHECKS_RELPATH.as_posix()
        data = _ref_file(main_checkout, ref, rel, label)
        if data is not None:
            (view / rel).parent.mkdir(parents=True, exist_ok=True)
            (view / rel).write_bytes(data)
        for name in SGCONFIG_NAMES:
            data = _ref_file(main_checkout, ref, name, label)
            if data is not None:
                (view / name).write_bytes(data)
                for d in _rule_paths(data.decode("utf-8", "replace")):
                    _ref_tree(main_checkout, ref, d, view, label)
                break
        yield view, ref


def load_checks(main_checkout: Path, branch: str | None = None, jobs_dir=None) -> dict:
    """The validated checks.json of the main checkout; S6: with `branch`, the one in
    `origin/<branch>` when that ref is in use (B2: a ref without it is a GateError, never the
    working tree's file)."""
    with config_view(main_checkout, branch, jobs_dir) as (view, ref):
        if ref is not None and not (view / CHECKS_RELPATH).is_file():
            raise GateError(f"atta/checks.json no existe en origin/{branch}; el Filtro lee la "
                            "configuración de ese ref y no del checkout principal. Súbelo a "
                            f"{branch} y corre `atta baseline --refresh` (o espera la vuelta "
                            "del conductor) para que el Filtro lo vea.")
        return _load_checks(view)


def _load_checks(main_checkout: Path) -> dict:
    path = Path(main_checkout) / CHECKS_RELPATH
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GateError(f"No se pudo leer {path}: {exc.strerror or exc}.") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GateError(f"checks.json no es JSON válido: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise GateError("checks.json debe ser un objeto con una lista «checks».")
    default_timeout = _timeout(data.get("timeout_s", DEFAULT_TIMEOUT_S), "timeout_s")
    checks = []
    for i, item in enumerate(data["checks"]):
        if not isinstance(item, dict):
            raise GateError(f"checks.json: checks[{i}] debe ser un objeto.")
        name, run = item.get("name"), item.get("run")
        if not isinstance(name, str) or not name.strip():
            raise GateError(f"checks.json: checks[{i}].name debe ser un texto no vacío.")
        if not isinstance(run, str) or not run.strip():
            raise GateError(f"checks.json: checks[{i}].run debe ser un texto no vacío.")
        when = item.get("when", WHEN_ALWAYS)
        if when not in WHENS:
            raise GateError(f"checks.json: checks[{i}].when debe ser «{WHEN_ALWAYS}» o "
                            f"«{WHEN_MEDIUM}».")
        entry = {
            "name": name,
            "run": run,
            "shell": select_shell(item.get("shell")),
            "timeout_s": _timeout(item.get("timeout_s", default_timeout), f"checks[{i}].timeout_s"),
            "when": when,
        }
        if "heavy" in item:
            if not isinstance(item["heavy"], bool):
                raise GateError(f"checks.json: checks[{i}].heavy debe ser true o false.")
            entry["heavy"] = item["heavy"]
        if "junit" in item:
            entry["junit"] = _junit_path(item["junit"], f"checks[{i}].junit")
        if "red" in item:
            entry["red"] = _red_command(item["red"], i, entry, default_timeout)
        checks.append(entry)
    return {"checks": checks, "timeout_s": default_timeout}


def _junit_path(value, label: str) -> str:
    """S1: `junit` is a path relative to the worktree (never absolute, never leaving it)."""
    bad = (not isinstance(value, str) or not value.strip()
           or re.match(r"[A-Za-z]:", value.strip()) is not None)
    if not bad:
        norm = value.strip().replace("\\", "/")
        bad = norm.startswith("/") or ".." in norm.split("/")
    if bad:
        raise GateError(f"checks.json: {label} debe ser una ruta relativa al worktree (sin «..»).")
    return value.strip()


def junit_failures(path) -> list[str] | None:
    """S1: the sorted ids (`classname.name`, or `name`) of the failed or errored test cases of a
    JUnit XML file; None when the file is missing, unreadable or not XML."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(str(path)).getroot()
    except (OSError, ET.ParseError):
        return None
    out = set()
    for case in root.iter("testcase"):
        if any(child.tag in ("failure", "error") for child in case):
            cls, name = case.get("classname"), case.get("name") or "?"
            out.add(f"{cls}.{name}" if cls else name)
    return sorted(out)


def _red_command(value, i: int, parent: dict, default_timeout) -> dict:
    """P1: the optional `red` of checks[i]: {run, shell, timeout_s} like a check (shell and timeout
    default to the check's own)."""
    label = f"checks[{i}].red"
    if not isinstance(value, dict):
        raise GateError(f"checks.json: {label} debe ser un objeto con «run».")
    run = value.get("run")
    if not isinstance(run, str) or not run.strip():
        raise GateError(f"checks.json: {label}.run debe ser un texto no vacío.")
    shell = select_shell(value["shell"]) if "shell" in value else parent["shell"]
    timeout = _timeout(value.get("timeout_s", parent["timeout_s"]), f"{label}.timeout_s")
    return {"name": parent["name"], "run": run, "shell": shell, "timeout_s": timeout}


def _timeout(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise GateError(f"checks.json: {label} debe ser un número mayor que 0.")
    return value


# ---------------------------------------------------------------- protected paths

def _glob_regex(pattern: str) -> re.Pattern:
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _norm_path(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path.casefold()


def matches_protected(path: str, globs) -> bool:
    """True when repo-relative `path` matches any glob, ignoring case (`ATTA/x` matches `atta/**`).

    Both sides are case-folded and normalised (backslashes -> `/`, leading `./` removed): on
    Windows/macOS a case variant lands on the same file when merged.
    """
    path = _norm_path(path)
    return any(_glob_regex(_norm_path(g)).match(path) for g in globs)


def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_ENV_DROP}
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    return env


def _git_run(worktree: Path, *args: str) -> subprocess.CompletedProcess:
    # --no-replace-objects: `git replace` must never change what the gate sees.
    # core.fsmonitor=false: a configured fsmonitor hook could make `status` lie.
    argv = ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(worktree),
            *args]
    try:
        return subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, env=_git_env())
    except OSError as exc:
        raise GateError(f"No se pudo ejecutar git: {exc}.") from exc


def _git(worktree: Path, *args: str) -> bytes:
    proc = _git_run(worktree, *args)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise GateError(f"git {' '.join(args)} falló en {worktree}: {err}")
    return proc.stdout


def _sha(raw: bytes) -> str:
    return raw.decode("ascii", "replace").strip()


def resolve_base(worktree: Path, base_ref, head: str) -> str:
    """Validate `base_ref` and return its commit sha; GateError when it could hide the diff."""
    if not isinstance(base_ref, str) or not base_ref.strip():
        raise GateError("base_ref vacío: el Filtro necesita la rama base para comparar el diff.")
    if base_ref.lstrip().startswith("-"):
        raise GateError(f"base_ref «{base_ref}» no es válido: no puede empezar con «-».")
    proc = _git_run(worktree, "rev-parse", "--verify", "--quiet", "--end-of-options",
                    f"{base_ref}^{{commit}}")
    base = _sha(proc.stdout)
    if proc.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", base):
        raise GateError(f"base_ref «{base_ref}» no existe como commit en {worktree}.")
    if base == head:
        raise BaseSameAsHead(f"base_ref «{base_ref}» apunta al mismo commit que HEAD: "
                        "el diff quedaría vacío.")
    proc = _git_run(worktree, "merge-base", "--end-of-options", base, head)
    merge_base = _sha(proc.stdout)
    if proc.returncode != 0 or not merge_base:
        raise GateError(f"base_ref «{base_ref}» no comparte historia con HEAD (no hay merge-base).")
    if merge_base == head:
        raise BaseContainsHead(f"base_ref «{base_ref}» ya contiene HEAD: el diff quedaría vacío.")
    return base


SPINE_TRAILER = "Atta-Spine: journal"
# What the spine's own commit may touch (M2 J2): the job's journal and the lesson files.
SPINE_GLOBS = ("atta/journal/**", "atta/memory/lessons/**")
# Paths that count as the spine's own (also the bare folders: a symlink or file AT the folder).
_SPINE_VALID = SPINE_GLOBS + ("atta/journal", "atta/memory", "atta/memory/lessons")
# Always protected from agents and people, whatever `protected_paths` says (the exemption of the
# spine's own commit is the only way in).
PROTECTED_SPINE = ("atta/journal", "atta/journal/**", "atta/memory", "atta/memory/**")
_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def is_spine_path(path: str) -> bool:
    """True for a path only the spine writes: `atta/journal/**` and `atta/memory/lessons/**`."""
    return matches_protected(path, _SPINE_VALID)


def _blob(worktree: Path, rev: str, path: str) -> str:
    proc = _git_run(worktree, "--literal-pathspecs", "rev-parse", "--verify", "-q",
                    f"{rev}:{path}")
    return _sha(proc.stdout) if proc.returncode == 0 else ""


def _valid_spine_commit(worktree: Path, sha: str, head: str, merge_base: str) -> set[str] | None:
    """The paths of `sha` when it is a spine commit that counts for the exemption, else None.

    It must be a single-parent commit that is part of the job's diff (ancestor of `head`, not of
    the merge base), carry the trailer as a line of its message AND touch only SPINE_GLOBS. The
    caller has already checked that the spine itself recorded `sha` in job.json."""
    if _git_run(worktree, "merge-base", "--is-ancestor", sha, head).returncode != 0:
        return None
    if _git_run(worktree, "merge-base", "--is-ancestor", sha, merge_base).returncode == 0:
        return None
    parents = _git_run(worktree, "rev-list", "--parents", "-n", "1", sha)
    if parents.returncode != 0 or len(parents.stdout.split()) != 2:
        return None
    message = _git_run(worktree, "show", "-s", "--format=%B", sha)
    if message.returncode != 0 or SPINE_TRAILER not in [
            line.strip() for line in message.stdout.decode("utf-8", "replace").splitlines()]:
        return None
    listing = _git_run(worktree, "diff-tree", "--raw", "--no-commit-id", "-r", "--no-renames",
                       "-z", sha)
    if listing.returncode != 0:
        return None
    fields = listing.stdout.decode("utf-8", "replace").split("\0")
    paths: set[str] = set()
    for meta, path in zip(fields[0::2], fields[1::2]):
        parts = meta.lstrip(":").split()
        # only added or modified REGULAR files (100644): never a symlink, executable or submodule
        if len(parts) < 5 or parts[1] != "100644" or parts[4] not in ("A", "M"):
            return None
        paths.add(path)
    return paths if paths and all(is_spine_path(p) for p in paths) else None


def spine_exempt_paths(worktree: Path, base: str, head: str, recorded) -> set[str]:
    """Paths of the diff `<base>...<head>` that only the spine's own commit changed (J2, S8).

    A commit exempts its paths only when ALL of this holds: its sha is in `recorded` (the shas
    the spine wrote to job.json), it carries the `Atta-Spine: journal` trailer and it touches only
    SPINE_GLOBS. The trailer alone never exempts: an agent can write it. A path is exempt only if
    every commit of the job that changes it is such a commit and its final content is the one
    the last of them wrote (so a later agent edit, or an agent edit before the spine's, keeps
    the path in the diff). Anything else goes through the gate as always."""
    shas = [s for s in (recorded or []) if isinstance(s, str) and _SHA_RE.fullmatch(s)]
    if not shas:
        return set()
    worktree = Path(worktree)
    mb = _git_run(worktree, "merge-base", "--end-of-options", base, head)
    merge_base = _sha(mb.stdout)
    if mb.returncode != 0 or not merge_base:
        return set()
    valid: dict[str, set[str]] = {}
    for sha in shas:
        paths = _valid_spine_commit(worktree, sha, head, merge_base)
        if paths is not None:
            valid[sha] = paths
    exempt: set[str] = set()
    for path in sorted(set().union(*valid.values())) if valid else []:
        log = _git_run(worktree, "--literal-pathspecs", "rev-list", f"{merge_base}..{head}",
                       "--", path)
        touching = log.stdout.decode("ascii", "replace").split()
        if log.returncode != 0 or not touching or any(t not in valid for t in touching):
            continue
        if _blob(worktree, head, path) == _blob(worktree, touching[0], path):
            exempt.add(path)
    return exempt


def without_exempt(entries, exempt) -> list[tuple[str, tuple[str, ...]]]:
    """`entries` (status, paths) minus those whose every path is in `exempt`."""
    if not exempt:
        return list(entries)
    return [(letter, paths) for letter, paths in entries
            if not all(p in exempt for p in paths)]


def protected_violations(worktree: Path, base: str, globs, head: str = "HEAD",
                         exempt=()) -> list[tuple[str, tuple[str, ...]]]:
    """(status letter, paths) of every diff entry `<base>...<head>` touching a protected path.

    Any status counts (A, M, D, R, C, T, U, ...); renames and copies are checked on BOTH paths.
    `base` and `head` should be resolved shas (see resolve_base). `exempt` (spine_exempt_paths)
    are the paths only the spine's own commit changed (J2); entries made only of them are skipped.
    """
    return [(letter, paths) for letter, paths in without_exempt(
                changed_entries(worktree, f"{base}...{head}"), exempt)
            if any(matches_protected(p, globs) for p in paths)]


def changed_entries(worktree: Path, span: str) -> list[tuple[str, tuple[str, ...]]]:
    """(status letter, paths) of every entry of `git diff --name-status -M <span>`; renames and
    copies carry (old, new). `span` is `<a>...<b>` or `<a>..<b>` of resolved shas."""
    raw = _git(Path(worktree), "diff", "--no-ext-diff", "--ignore-submodules=none",
               "--name-status", "-z", "-M", "--end-of-options", span, "--")
    return risk_rules._parse_name_status(raw)


def pure_renames(worktree: Path, span: str) -> set[str]:
    """New paths of the entries of `git diff -M <span>` that are R100 renames (same content under
    another name). `changed_entries` keeps only the letter, so the score is read here."""
    raw = _git(Path(worktree), "diff", "--no-ext-diff", "--ignore-submodules=none",
               "--name-status", "-z", "-M", "--end-of-options", span, "--")
    fields = raw.decode("utf-8", "surrogateescape").split("\0")
    out, i = set(), 0
    while i < len(fields) and fields[i]:
        npaths = 2 if fields[i][0] in "RC" else 1
        if fields[i] == "R100" and i + 2 < len(fields):
            out.add(fields[i + 2])
        i += 1 + npaths
    return out


# Agents' scratch folder inside each job worktree (scripts, temp files). Atta owns the name and
# excludes it from git through the common `.git/info/exclude`, so no tracked file changes; the
# checks below also skip its UNTRACKED entries for worktrees created before the exclusion existed.
# Anything tracked, staged, modified, renamed or deleted under it still counts as a change.
SCRATCH_DIR = ".atta-tmp"
_SCRATCH_EXCLUDE = f"/{SCRATCH_DIR}/"


def _is_scratch(path: str) -> bool:
    return path == SCRATCH_DIR or path.startswith(SCRATCH_DIR + "/")


def ensure_scratch(worktree: Path) -> Path | None:
    """Create the scratch folder in `worktree` and add it to the common `info/exclude` once
    (idempotent). Returns the folder, or None when the project tracks a file with that name
    (nothing is created; the caller says so)."""
    wt = Path(worktree)
    common = _git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir"
                  ).decode("utf-8", "replace").strip()
    exclude = Path(common) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8", errors="replace") if exclude.exists() else ""
    if _SCRATCH_EXCLUDE not in text.splitlines():
        with open(exclude, "a", encoding="utf-8") as fh:
            fh.write(("" if not text or text.endswith("\n") else "\n") + _SCRATCH_EXCLUDE + "\n")
    scratch = wt / SCRATCH_DIR
    if scratch.exists() and not scratch.is_dir():
        return None
    scratch.mkdir(exist_ok=True)
    return scratch


def dirty_entries(worktree: Path) -> list[str]:
    """Uncommitted changes in the worktree, including index entries hidden from `status`."""
    status = _git(worktree, "status", "--porcelain=v1", "--untracked-files=normal",
                  "--ignore-submodules=none").decode("utf-8", "replace")
    out = [line for line in status.splitlines()
           if line.strip() and not (line.startswith("?? ") and _is_scratch(line[3:].strip('"')))]
    # `ls-files -v`: lowercase tag = assume-unchanged, `S` = skip-worktree; both hide edits.
    listing = _git(worktree, "ls-files", "-v", "-z").decode("utf-8", "replace")
    for entry in listing.split("\0"):
        if len(entry) > 2 and (entry[0].islower() or entry[0] == "S"):
            out.append(f"{entry[0]} {entry[2:]} (oculto del status)")
    return out


def _untracked_files(worktree: Path) -> list[str]:
    """Untracked, not ignored FILES (file level: a directory holding only ignored files, or
    nothing, is never listed). A nested repository comes as one `dir/` entry. Names are decoded
    with surrogateescape so any byte name round-trips through the filesystem calls."""
    raw = _git(Path(worktree), "ls-files", "--others", "--exclude-standard", "-z")
    return [os.fsdecode(e) for e in raw.split(b"\0") if e and not _is_scratch(os.fsdecode(e))]


def _tracked_dirs(worktree: Path) -> set[str]:
    raw = _git(Path(worktree), "ls-files", "-z")
    dirs: set[str] = set()
    for e in raw.split(b"\0"):
        parts = os.fsdecode(e).split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))
    return dirs


def _display(p: str) -> str:
    return p.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _collapse(files: list[str], tracked: set[str], existing: set[str] = frozenset()) -> list[str]:
    """Report entries: a file under a directory that holds no tracked file (and did not exist
    before the run) is shown as that topmost directory with a trailing slash."""
    out: list[str] = []
    for f in files:
        if f.endswith("/"):
            entry = f
        else:
            parts = f.split("/")
            entry = f
            for i in range(1, len(parts)):
                d = "/".join(parts[:i])
                if d not in tracked and d not in existing:
                    entry = d + "/"
                    break
        entry = _display(entry)
        if entry not in out:
            out.append(entry)
    return out


def untracked_paths(worktree: Path) -> list[str]:
    """Untracked, not ignored paths as the report shows them (files grouped under the topmost
    untracked directory, with a trailing slash)."""
    return _collapse(_untracked_files(worktree), _tracked_dirs(worktree))


def _dir_snapshot(worktree: Path) -> set[str]:
    """Relative paths of every directory now in the worktree (never `.git`, never inside a
    nested repository): what a later prune must not remove."""
    root = Path(worktree)
    dirs: set[str] = set()
    for cur, names, _files in os.walk(root):
        names[:] = [n for n in names if n != ".git"
                    and not os.path.islink(os.path.join(cur, n))]
        rel = os.path.relpath(cur, root).replace(os.sep, "/")
        if rel != ".":
            dirs.add(rel)
        if rel != "." and os.path.exists(os.path.join(cur, ".git")):
            names[:] = []
    return dirs


def _retry_writable(fn, path: Path) -> None:
    """Run `fn(path)`; on a permission error make the file and its directory writable and
    retry once (read-only artifacts, Windows read-only attribute)."""
    import stat
    try:
        fn(path)
        return
    except PermissionError:
        pass
    parent = path.parent
    for item in (parent, path):
        try:
            if not item.is_symlink():
                os.chmod(item, os.stat(item).st_mode | stat.S_IWRITE | stat.S_IRUSR
                         | (stat.S_IXUSR if item.is_dir() else 0))
        except OSError:
            pass
    fn(path)


def _remove_untracked(worktree: Path, rels: list[str],
                      keep_dirs: set[str] = frozenset()) -> list[str]:
    """Delete exactly the given untracked FILES inside `worktree` (never anything outside it,
    never `.git`, never anything in a nested repository), then prune the directories that
    became empty unless they are in `keep_dirs` (they existed before the run). Returns the
    entries that could not be removed."""
    root = Path(worktree).resolve()
    left = []
    pruned: set[str] = set()
    for rel in rels:
        parts = [x for x in rel.split("/") if x]
        try:
            if rel.endswith("/") or ".git" in parts or not parts:
                left.append(rel)  # nested repository entry or a `.git` component
                continue
            target = root.joinpath(*parts)
            parent = target.parent.resolve()
            inside = parent == root or root in parent.parents
            nested = any((root.joinpath(*parts[:i]) / ".git").exists()
                         for i in range(1, len(parts)))
            if not inside or nested:
                left.append(rel)
            elif target.is_symlink() or target.is_file():
                _retry_writable(lambda t: t.unlink(), target)
                pruned.update("/".join(parts[:i]) for i in range(1, len(parts)))
            elif target.exists():
                left.append(rel)
        except OSError:
            left.append(rel)
    for d in sorted(pruned, key=lambda x: x.count("/"), reverse=True):
        if d in keep_dirs:
            continue
        path = root.joinpath(*d.split("/"))
        try:
            if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
                _retry_writable(lambda t: t.rmdir(), path)
        except OSError:
            left.append(d + "/")
    return left


def config_hash(main_checkout: Path, branch: str | None = None, jobs_dir=None) -> str:
    """Hash of what the Filtro reads as configuration in the main checkout: atta/checks.json,
    sgconfig.yml and the ast-grep rule files (S3). Missing files count as empty. S6: with
    `branch`, what `origin/<branch>` has when that ref exists."""
    try:
        with config_view(main_checkout, branch, jobs_dir) as (view, _ref):
            return _config_hash(view)
    except GateError as exc:  # B2: an unreadable ref hashes as that error, not as «empty»
        import hashlib
        return hashlib.sha256(f"error:{exc}".encode("utf-8")).hexdigest()


def _config_hash(main_checkout: Path) -> str:
    import hashlib
    main_checkout = Path(main_checkout)
    files = [main_checkout / CHECKS_RELPATH]
    try:
        info = ast_grep_rules(main_checkout)
    except GateError:
        info = {"config": None}
    if info.get("config") is not None:
        files.append(Path(info["config"]))
        try:
            keys = _sgconfig_keys(Path(info["config"]).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            keys = {}
        for d in keys.get("ruleDirs", []):
            if d and (main_checkout / d).is_dir():
                files += sorted(f for f in (main_checkout / d).rglob("*") if f.is_file())
    digest = hashlib.sha256()
    for f in files:
        try:
            data = f.read_bytes()
        except OSError:
            data = b""
        try:
            name = f.relative_to(main_checkout).as_posix()
        except ValueError:
            name = f.name
        digest.update(name.encode() + b"\0" + data + b"\0")
    return digest.hexdigest()


def _entry_text(paths) -> str:
    return " → ".join(f"`{p}`" for p in paths)


# ---------------------------------------------------------------- running checks

def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_check(check: dict, worktree: Path, env: dict | None = None) -> _CheckRun:
    """Run one check in `worktree`; `env` (P1) adds variables to the caller's environment."""
    argv = shell_command(check["shell"], check["run"])
    kwargs = {}
    if env:
        kwargs["env"] = {**os.environ, **env}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    # Output goes to a temp file, not a pipe: a background child that keeps the handle open can
    # never make the gate wait past the timeout for an EOF.
    started = time.time()
    with tempfile.TemporaryFile() as sink:
        start = time.monotonic()
        try:
            proc = subprocess.Popen(_popen_args(check["shell"], argv), cwd=str(worktree),
                                    stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.STDOUT, **kwargs)
        except OSError as exc:
            raise GateError(f"No se pudo lanzar el check «{check['name']}»: {exc}.") from exc
        timed_out = False
        try:
            proc.wait(timeout=check["timeout_s"])
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            try:
                proc.wait(timeout=KILL_GRACE_S)
            except subprocess.TimeoutExpired:
                pass
        duration = round(time.monotonic() - start, 3)
        sink.seek(0)
        out = sink.read()
    run = _CheckRun(check["name"], None if timed_out else proc.returncode, duration, timed_out,
                    out.decode("utf-8", "replace"))
    if check.get("junit") and not run.ok:
        run.failed_tests = _junit_after(Path(worktree) / check["junit"], started)
    return run


def heavy_slots(config) -> int | None:
    """S3: `gate.heavy_slots` of the config (a validated integer), None = no limit."""
    gate_cfg = (config or {}).get("gate") if isinstance((config or {}).get("gate"), dict) else {}
    value = gate_cfg.get("heavy_slots")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


def _changed_env(changed: list[str], listing) -> dict:
    """S3/A4: the variables with the files the job changed. `ATTA_CHANGED_FILES` (newline
    separated) only when it fits CHANGED_ENV_MAX bytes: a bigger value would make the launch fail
    with «Argument list too long». Then it is left out, `ATTA_CHANGED_FILES_TRUNCATED=1` is set and
    `ATTA_CHANGED_FILES_LIST` (the file with every path) is always there."""
    joined = "\n".join(changed)
    env = {CHANGED_LIST_ENV: str(listing)}
    if len(joined.encode("utf-8")) <= CHANGED_ENV_MAX:
        env[CHANGED_ENV] = joined
    else:
        env[CHANGED_TRUNCATED_ENV] = "1"
    return env


def run_check_limited(check: dict, worktree: Path, env: dict | None = None, *,
                      slots: int | None = None, jobs_root=None,
                      heavy_wait: float | None = None) -> _CheckRun:
    """`_run_check`, holding a heavy slot first when the check is `heavy` and `slots` is set
    (S3). A LockBusy (every slot taken for the whole wait, `heavy_wait` seconds or the default)
    propagates: nothing was run."""
    if check.get("heavy") and slots and jobs_root is not None:
        from . import lock
        extra = {} if heavy_wait is None else {"timeout": heavy_wait}
        with lock.heavy_slot(jobs_root, slots, **extra):
            return _run_check(check, worktree, env)
    return _run_check(check, worktree, env)


def _junit_after(path: Path, started: float) -> list[str] | None:
    """The failing tests of `path`, only when this run wrote it (a stale file means unknown)."""
    try:
        if path.stat().st_mtime < started - 1:
            return None
    except OSError:
        return None
    return junit_failures(path)


# ---------------------------------------------------------------- report

def _secs(value: float) -> str:
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return text or "0"


def _tail(text: str, n: int = TAIL_LINES) -> str:
    lines = text.splitlines()
    return "\n".join(lines[-n:])


def _job_id(job) -> str:
    value = job.get("id") if isinstance(job, dict) else job
    return ids.sanitize_id(value)


# ---------------------------------------------------------------- ast-grep (K4)

def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def _sgconfig_keys(text: str) -> dict[str, list[str]]:
    """Top-level keys of a sgconfig.yml with their list items (the small YAML subset ast-grep
    configs use: `key:` + `- item` lines, or an inline `[a, b]`)."""
    out: dict[str, list[str]] = {}
    key = None
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).rstrip()
        if not line.strip():
            continue
        if not line[0].isspace():
            m = re.match(r"([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
            key = m.group(1) if m else None
            if key is None:
                continue
            value = m.group(2).strip()
            if value.startswith("[") and value.endswith("]"):
                out[key] = [_unquote(v) for v in value[1:-1].split(",") if v.strip()]
            else:
                out[key] = [_unquote(value)] if value else []
            continue
        if key is None:
            continue
        m = re.match(r"\s*-\s*(.*)$", line)
        out[key].append(_unquote(m.group(1)) if m else line.strip())
    return out


def ast_grep_rules(main_checkout: Path) -> dict:
    """{config, rule_dirs, has_rules, has_tests, reason} of the main checkout's sgconfig.yml."""
    main_checkout = Path(main_checkout)
    path = next((main_checkout / n for n in SGCONFIG_NAMES if (main_checkout / n).is_file()),
                None)
    if path is None:
        return {"config": None, "has_rules": False, "has_tests": False,
                "reason": "Salteado: no hay sgconfig.yml en el checkout principal."}
    try:
        keys = _sgconfig_keys(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise GateError(f"No se pudo leer {path}: {exc}.") from exc
    dirs = [d for d in keys.get("ruleDirs", []) if d]
    has_rules = any(f.is_file() and f.suffix.lower() in (".yml", ".yaml")
                    for d in dirs if (main_checkout / d).is_dir()
                    for f in (main_checkout / d).rglob("*"))
    has_tests = any("testDir" in item for item in keys.get("testConfigs", []))
    reason = None if has_rules else "Salteado: sgconfig.yml no tiene reglas (ruleDirs vacío)."
    return {"config": path, "has_rules": has_rules, "has_tests": has_tests, "reason": reason}


def ast_grep_binary() -> str | None:
    """`ast-grep` from the PATH, else `sg` when it really is ast-grep (on Linux `sg` is often
    the setgid tool of shadow-utils)."""
    exe = _which(AST_GREP_BINARIES[0])
    if exe:
        return exe
    exe = _which(AST_GREP_BINARIES[1])
    if not exe:
        return None
    try:
        proc = subprocess.run([exe, "--version"], capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=FRESHNESS_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    return exe if b"ast-grep" in (proc.stdout + proc.stderr).lower() else None


def _tool(argv: list[str], cwd: Path, timeout: float) -> tuple[int | None, str, str]:
    """(exit code or None on timeout/launch failure, stdout, stderr) of a tool run (no shell)."""
    try:
        proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", f"superó el tiempo límite ({_secs(timeout)} s)"
    except OSError as exc:
        return None, "", f"no se pudo lanzar: {exc}"
    return (proc.returncode, proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"))


def _plural_error(n: int) -> str:
    return f"{n} error" if n == 1 else f"{n} errores"


def run_ast_grep(main_checkout: Path, worktree: Path, files: list[str], timeout: float,
                 branch: str | None = None, jobs_dir=None) -> dict:
    """The ast-grep step with the rules of `origin/<branch>` when it exists (S6), else of the
    main checkout; see `_run_ast_grep`."""
    with config_view(main_checkout, branch, jobs_dir) as (view, _ref):
        return _run_ast_grep(view, worktree, files, timeout)


def _run_ast_grep(main_checkout: Path, worktree: Path, files: list[str], timeout: float) -> dict:
    """The ast-grep step: {status: skipped|pass|fail, summary, lines, output}.

    Rules come from the main checkout's sgconfig.yml (`--config`), so a branch can never weaken
    them; only `files` (the diff's added/modified files, relative to `worktree`) are scanned.
    Only `severity: error` blocks; the JSON stream decides, never the exit code alone."""
    rules = ast_grep_rules(main_checkout)
    if not rules["has_rules"]:
        return {"status": "skipped", "summary": None, "lines": [rules["reason"]], "output": ""}
    exe = ast_grep_binary()
    if exe is None:
        summary = f"El Filtro no pasó: {AST_GREP_MISSING}"
        return {"status": "fail", "summary": summary, "lines": [summary, AST_GREP_HINT],
                "output": "", "kind": KIND_CONFIG}
    config_path = str(rules["config"].resolve())
    output = []
    if rules["has_tests"]:
        code, out, err = _tool([exe, "test", "--config", config_path, "--skip-snapshot-tests"],
                               Path(main_checkout), timeout)
        output.append(f"$ ast-grep test (exit {code})\n{out}{err}")
        if code != 0:
            summary = "El Filtro no pasó: las reglas de ast-grep no pasan sus propios tests."
            return {"status": "fail", "summary": summary,
                    "lines": ["Las reglas no pasan sus propios tests (ast-grep test):", "",
                              "```", _tail(out + err), "```"], "output": "\n".join(output),
                    "kind": KIND_CONFIG}
    if not files:
        return {"status": "pass", "summary": None, "output": "\n".join(output),
                "lines": ["El diff no agrega ni modifica archivos: nada que revisar."]}
    if exe.lower().endswith((".cmd", ".bat")):
        unsafe = [f for f in files if _CMD_UNSAFE & set(f)]
        if unsafe:
            summary = (f"El Filtro no pasó: ast-grep es un lanzador .cmd y estas rutas tienen "
                       f"caracteres que cmd interpreta: {', '.join(f'`{f}`' for f in unsafe)}.")
            return {"status": "fail", "summary": summary, "lines": [summary], "output": ""}
    errors, warnings, bad, failures = [], [], [], []
    for i in range(0, len(files), AST_GREP_BATCH):
        batch = files[i:i + AST_GREP_BATCH]
        code, out, err = _tool([exe, "scan", "--config", config_path, "--json=stream", "--",
                                *batch], Path(worktree), timeout)
        output.append(f"$ ast-grep scan (exit {code})\n{out}{err}")
        found_error = False
        for line in out.splitlines():
            if not line.strip():
                continue
            try:
                match = json.loads(line)
            except json.JSONDecodeError:
                bad.append(line)
                continue
            if not isinstance(match, dict):
                bad.append(line)
                continue
            if match.get("severity") == "error":
                errors.append(match)
                found_error = True
            else:
                warnings.append(match)
        if code is None or (code != 0 and not found_error):
            failures.append((code, err))
    lines = []
    for mark, matches in (("✗", errors), ("⚠", warnings)):
        lines += [f"- {mark} {_sg_where(m)} {m.get('ruleId', '?')} ({m.get('severity', '?')}): "
                  f"{_sg_message(m)}" for m in matches]
    if bad:
        summary = "El Filtro no pasó: ast-grep devolvió una salida que no es JSON."
        lines = [summary, "", "```", _tail("\n".join(bad)), "```"] + lines
    elif errors:
        first = errors[0]
        summary = (f"El Filtro no pasó: ast-grep encontró {_plural_error(len(errors))} "
                   f"({first.get('ruleId', '?')} en {_sg_where(first).strip('`')}).")
    elif failures:
        code, err = failures[0]
        summary = (f"El Filtro no pasó: ast-grep terminó con exit {code} sin reportar errores."
                   if code is not None else f"El Filtro no pasó: ast-grep {err}.")
        lines = [summary, "", "```", _tail(err), "```"] + lines
    else:
        summary = None
        if not lines:
            noun = "archivo" if len(files) == 1 else "archivos"
            lines = [f"Sin hallazgos en {len(files)} {noun} del diff."]
    return {"status": "fail" if summary else "pass", "summary": summary, "lines": lines,
            "output": "\n".join(output)}


def _sg_where(match: dict) -> str:
    path = str(match.get("file") or "?").replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    start = ((match.get("range") or {}).get("start") or {}).get("line")
    line = start + 1 if isinstance(start, int) and not isinstance(start, bool) else "?"
    return f"`{path}:{line}`"


def _sg_message(match: dict) -> str:
    return " ".join(str(match.get("message") or "").split()) or "(sin mensaje)"


def _scan_files(entries) -> list[str]:
    """Added/modified (also renamed/copied) files of the diff, in diff order."""
    return [paths[-1] for letter, paths in entries if letter in "AMRC"]


# ---------------------------------------------------------------- freshness (K14)

def _git_quick(cwd: Path, *args: str) -> subprocess.CompletedProcess | None:
    env = dict(_git_env(), GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(["git", "--no-replace-objects", "-C", str(cwd), *args],
                              capture_output=True, stdin=subprocess.DEVNULL, env=env,
                              timeout=FRESHNESS_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None


def freshness(main_checkout: Path, branch: str) -> tuple[list[str], bool]:
    """(lines of `## Frescura`, warned): is the main checkout's `branch` behind origin?

    Read-only and never blocking: `git ls-remote` (no fetch) against the local ref."""
    lines = ["## Frescura", ""]
    remote = f"origin/{branch}"
    proc = _git_quick(main_checkout, "remote", "get-url", "origin")
    if proc is None or proc.returncode != 0:
        return lines + ["No hay remoto origin: no se revisó la frescura."], False
    proc = _git_quick(main_checkout, "ls-remote", "--heads", "origin", branch)
    if proc is None or proc.returncode != 0:
        return lines + [f"No pude consultar {remote}: no se revisó la frescura."], False
    ref = f"refs/heads/{branch}"
    sha = next((ln.split()[0] for ln in proc.stdout.decode("utf-8", "replace").splitlines()
                if ln.split()[-1:] == [ref]), None)
    if sha is None:
        return lines + [f"No existe {remote}: no se revisó la frescura."], False
    local = _git_quick(main_checkout, "rev-parse", "--verify", "-q", ref)
    local_sha = _sha(local.stdout) if local is not None and local.returncode == 0 else ""
    if not local_sha:
        return lines + [f"El checkout principal no tiene la rama {branch}: no se revisó la "
                        "frescura."], False
    if local_sha != sha:
        ahead = _git_quick(main_checkout, "merge-base", "--is-ancestor", sha, local_sha)
        if ahead is None or ahead.returncode != 0:
            return lines + [f"⚠ El checkout principal ({branch}) está atrás de {remote}: el "
                            "Filtro usa su atta/checks.json y sus reglas. Ponlo al día con "
                            f"git pull --ff-only origin {branch}."], True
    return lines + [f"El checkout principal ({branch}) está al día con {remote}."], False


# ---------------------------------------------------------------- configuration (T9)

def branch_hint(branch: str) -> str:
    return f"Atta lee checks.json y las reglas desde {branch}. Corre: git switch {branch}"


def branch_problem(current: str, branch: str) -> str:
    """The message when the main checkout is on `current` instead of `branch`."""
    return f"El checkout principal está en «{current}»; {branch_hint(branch)}"


def main_branch_problem(main_checkout: Path, branch: str) -> str | None:
    """branch_problem when the main checkout is not on `branch`, else None.

    Only checked when `branch` exists in the main checkout (refs/heads/<branch> or
    refs/remotes/origin/<branch>): without it there is nothing to switch to (and outside a git
    repo nothing to check). A detached HEAD counts as «HEAD suelto»."""
    main_checkout = Path(main_checkout)
    known = False
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        proc = _git_quick(main_checkout, "rev-parse", "--verify", "-q", ref)
        if proc is not None and proc.returncode == 0:
            known = True
            break
    if not known:
        return None
    proc = _git_quick(main_checkout, "symbolic-ref", "--short", "-q", "HEAD")
    current = (proc.stdout.decode("utf-8", "replace").strip()
               if proc is not None and proc.returncode == 0 else "")
    return None if current == branch else branch_problem(current or "HEAD suelto", branch)


def _shell_family(shell: str) -> str:
    return "cmd" if shell == "cmd" else "pwsh" if shell in ("pwsh", "powershell") else "posix"


def _next_word(text: str, i: int, family: str) -> tuple[str | None, str, bool, int]:
    """(value without quotes or None at the end, raw text, uncertain, next index) of the word
    of `text` starting at `i` (after blanks). A newline ends the first command."""
    n = len(text)
    while i < n and text[i] in " \t":
        i += 1
    if i >= n or text[i] in "\r\n":
        return None, "", False, i
    start, value, uncertain = i, [], False
    while i < n and text[i] not in " \t\r\n":
        ch = text[i]
        if ch in _QUOTES[family]:
            end = text.find(ch, i + 1)
            if end < 0:
                return None, text[start:], True, n
            part = text[i + 1:end]
            if ch == '"' and _QUOTED_META[family] & set(part):
                uncertain = True
            value.append(part)
            i = end + 1
            continue
        if ch in _COMMAND_META[family]:
            uncertain = True
        value.append(ch)
        i += 1
    return "".join(value), text[start:i], uncertain, i


def first_command(shell: str, run: str) -> str | None:
    """The program the shell runs first for `run`, or None when it is not a program (a builtin,
    a keyword, a PowerShell cmdlet or alias) or cannot be told for sure (expansions,
    substitutions, grouping, a PATH assignment). POSIX `VAR=value` prefixes are skipped."""
    family = _shell_family(shell)
    text = run.strip()
    if family == "cmd":
        text = text.lstrip("@").lstrip()
    i = 0
    while True:
        word, raw, uncertain, i = _next_word(text, i, family)
        if not word or uncertain:
            return None
        assignment = _ASSIGNMENT.match(raw) if family == "posix" else None
        if assignment is None:
            break
        if assignment.group(1) == "PATH" or set(raw) & _QUOTED_META["posix"]:
            return None
    folded = word.casefold()
    if family == "posix" and word in _POSIX_BUILTINS:
        return None
    if family == "cmd" and folded in _CMD_BUILTINS:
        return None
    if family == "pwsh" and (folded in _PWSH_WORDS or
                             re.fullmatch(r"[A-Za-z]+-[A-Za-z0-9]+", word)):
        return None
    return word


def _missing_command(check: dict, main_checkout: Path, worktree: Path | None) -> str | None:
    """The config problem when the first command of `check` does not exist, else None.

    A bare name is looked up on this process's PATH (the one the check inherits; PATHEXT on
    Windows, and the check's folder too under cmd). A path-like word (`./x.sh`, `scripts\\x.cmd`)
    is resolved against the main checkout and the worktree and is only missing when it is in
    neither: if the worktree alone lost it, running it fails as `code` (the Cortadora's diff)."""
    family = _shell_family(check["shell"])
    word = first_command(check["shell"], check["run"])
    if word is None:
        return None
    name = check["name"]
    dirs = [Path(main_checkout)] + ([Path(worktree)] if worktree is not None else [])
    seps = "/" if family == "posix" else "\\/"
    if any(s in word for s in seps) or (family != "posix" and re.match(r"[A-Za-z]:", word)):
        path = Path(word)
        candidates = [path] if path.is_absolute() else [d / path for d in dirs]
        if any(c.exists() or _command_which(str(c)) for c in candidates):
            return None
        where = "en este equipo" if path.is_absolute() else "en el checkout principal"
        hint = "Instálalo" if path.is_absolute() else "Agrégalo"
        return (f"No se encontró «{word}» (check «{name}») {where}. {hint} o corrige "
                "atta/checks.json en el checkout principal.")
    if _command_which(word):
        return None
    if family == "cmd" and any(_command_which(word, path=str(d)) for d in dirs):
        return None
    return (f"No se encontró el comando «{word}» en el PATH de este equipo (check «{name}»). "
            "Instálalo o corrige atta/checks.json en el checkout principal.")


def _red_unit(check: dict) -> list[dict]:
    """The `red` command of `check` shaped like a check for the PATH preflight, or []."""
    red = check.get("red")
    return [{"name": f"{check['name']} (red)", "run": red["run"], "shell": red["shell"]}] if red else []


def _preflight(main_checkout: Path, config: dict, worktree: Path | None = None,
               jobs_dir=None) -> tuple[list[str], dict | None]:
    """(config problems found before running anything, loaded checks.json or None).

    Order: main checkout branch (a wrong branch explains every other problem), checks.json
    readable and valid, at least one check, the shell of every check on the PATH, the first
    command of every check (T6: on the PATH, or a script in the main checkout or `worktree`).
    A check whose command exists and still exits 127 is a `code` failure: nothing is
    reclassified after running."""
    problems = []
    branch = config.get("integration_branch") or "develop"
    # S6: with origin/<branch> the configuration is read from it, whatever the main checkout has
    # checked out; the branch only matters (a config problem) when there is no such ref to read.
    try:
        in_use = config_ref(main_checkout, branch, jobs_dir) is not None
    except GateError as exc:  # A8: an invalid or missing pin is a config stop, never the shared ref
        problems.append(str(exc))
        if hint := main_branch_problem(main_checkout, branch):
            problems.append(hint)
        return problems, None
    wrong = None if in_use else main_branch_problem(main_checkout, branch)
    if wrong:
        problems.append(wrong)
    try:
        spec = load_checks(main_checkout, branch, jobs_dir)
    except GateError as exc:
        problems.append(str(exc))
        if in_use and (hint := main_branch_problem(main_checkout, branch)):
            problems.append(hint)  # B2: the ref lacks the file; the checkout is also off-branch
        return problems, None
    if not spec["checks"]:
        problems.append(f"atta/checks.json no tiene checks. {PLACEHOLDER_HINT}")
    # P1: a `red` command is judged like a check (its shell and first command on the PATH)
    units = [u for c in spec["checks"] for u in (c, *_red_unit(c))]
    missing = []
    for check in units:
        if check["shell"] not in missing and not _find_shell(check["shell"]):
            missing.append(check["shell"])
            problems.append(f"No se encontró el shell «{check['shell']}» en el PATH de este "
                            f"equipo (check «{check['name']}»).")
    seen = set()
    for check in units:
        if check["shell"] in missing:
            continue  # without its shell the command cannot be judged
        problem = _missing_command(check, main_checkout, worktree)
        word = first_command(check["shell"], check["run"])
        if problem and word not in seen:
            seen.add(word)
            problems.append(problem)
    return problems, spec


def config_problems(main_checkout: Path, config: dict, jobs_dir=None) -> list[str]:
    """What would make the gate FAIL with kind `config` right now (cheap, read-only, no diff):
    the preflight plus ast-grep rules without the binary. Empty when the config is ready.

    Without a worktree a check's script is looked up in the main checkout only; the gate never
    reports a missing script this would not (it needs it missing from the main checkout too)."""
    main_checkout = Path(main_checkout)
    problems, _spec = _preflight(main_checkout, config, jobs_dir=jobs_dir)
    try:
        with config_view(main_checkout, config.get("integration_branch") or "develop",
                         jobs_dir) as (view, _ref):
            rules = ast_grep_rules(view)
    except GateError as exc:
        return problems if str(exc) in problems else problems + [str(exc)]
    if rules["has_rules"] and ast_grep_binary() is None:
        problems.append(f"{_sentence(AST_GREP_MISSING)} {AST_GREP_HINT}")
    return problems


def report_kind(path: Path) -> str | None:
    """`config` or `code` for a FAIL report, None for a PASS or a missing file. A FAIL without
    a `KIND:` line (written by an older Atta) counts as `code`."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[:3]
    except OSError:
        return None
    if not lines or lines[0].strip() != "GATE: FAIL":
        return None
    for line in lines[1:]:
        m = re.fullmatch(r"KIND:\s*(\S+)\s*", line)
        if m and m.group(1) in FAILURE_KINDS:
            return m.group(1)
    return KIND_CODE


def report_base_failing(path: Path) -> list[str]:
    """The checks a FAIL report lists under `## Ya fallaban en la base`, [] when it has none."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    names, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line == BASE_SECTION or line == BASE_RED_SECTION
        elif inside:
            m = re.fullmatch(r"- `(.+)`", line.strip())
            if m:
                names.append(m.group(1))
    return names


def _job_base_sha(job, round_dir: Path) -> str | None:
    """The base sha the job started from: job.json (the freshest copy) or the job dict given."""
    value = job.get("base_sha") if isinstance(job, dict) else None
    try:
        data = json.loads((round_dir.parent / "job.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("base_sha"):
            value = data["base_sha"]
    except (OSError, ValueError):
        pass
    return value if isinstance(value, str) and value else None


def _job_spine_commits(job, round_dir: Path) -> list[str]:
    """The shas of the spine's own commits as recorded in job.json (the freshest copy first,
    then the job dict given): `spine_commits` and the latest `spine_commit`."""
    values: list = []
    sources = [job] if isinstance(job, dict) else []
    try:
        data = json.loads((round_dir.parent / "job.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            sources.insert(0, data)
    except (OSError, ValueError):
        pass
    for src in sources[:1]:
        listed = src.get("spine_commits")
        values += listed if isinstance(listed, list) else []
        values.append(src.get("spine_commit"))
    return [v for v in dict.fromkeys(values) if isinstance(v, str) and v]


def _job_labels(job, round_dir: Path) -> list[str]:
    """The issue labels `atta start` stored on the job (job.json first); none for an older job."""
    value = job.get("labels") if isinstance(job, dict) else None
    try:
        data = json.loads((round_dir.parent / "job.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and "labels" in data:
            value = data["labels"]
    except (OSError, ValueError):
        pass
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _bugfix_red_failure(main_checkout: Path, worktree: Path, job, round_dir: Path, config: dict,
                        spec: dict, entries, base: str) -> str | None:
    """S4: the message when a bug-labelled job (gate.bugfix_red = enforce) does not start red:
    no test added or changed, or those tests pass on the base too. None otherwise."""
    from . import baseline  # lazy: baseline imports gate
    files = baseline.job_test_files(entries)
    if not files:
        return BUGFIX_NO_TESTS
    base_sha = _job_base_sha(job, round_dir) or base
    if baseline.passes_on_base(main_checkout, spec, base_sha, worktree, files,
                               jobs_dir=round_dir.parent.parent, cfg=config):
        return BUGFIX_GREEN_ON_BASE.format(sha7=base_sha[:7])
    return None


def _red_base_check(main_checkout: Path, worktree: Path, job, round_dir: Path, config: dict,
                    spec: dict, entries, base: str, commit: str) -> tuple[str, str]:
    """P1: (`red` | `green_on_base` | `skipped`, base sha) of the job's tests on the base."""
    from . import baseline  # lazy: baseline imports gate
    files = baseline.new_test_files(entries, pure_renames(worktree, f"{base}...{commit}"))
    base_sha = _job_base_sha(job, round_dir) or base
    if not files:
        return "skipped", base_sha
    result = baseline.red_on_base(main_checkout, config, spec, base_sha, worktree, files,
                                  jobs_dir=round_dir.parent.parent)
    return result, base_sha


def _sentence(text: str) -> str:
    """`text` starting with a capital letter (for a standalone sentence)."""
    return text[:1].upper() + text[1:]


def _after_colon(text: str) -> str:
    """`text` after «El Filtro no pasó:»: a leading capital of a plain word is lowered."""
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def _record_failure(job_dir: Path, jid: str, kind: str | None, reason: str | None,
                    cfg_hash: str | None = None, extra: dict | None = None) -> None:
    """job.json `gate_failure` = {kind, reason} of a config, base or env FAIL (`config_hash` for
    config; A3: `check` and `commit` for env, `extra`); any other outcome removes it (job.json
    is only written when it changes)."""
    from .lock import job_lock
    from .store import JobStore, StoreError
    if not (job_dir / "job.json").is_file():
        return
    jobs = JobStore(job_dir.parent)
    try:
        with job_lock(job_dir):
            job = jobs.load(jid)
            value = {"kind": kind, "reason": reason} if kind else None
            if value is not None and kind == KIND_CONFIG and cfg_hash:
                value["config_hash"] = cfg_hash
            if value is not None and extra:
                value.update(extra)
            if job.get("gate_failure") == value:
                return
            if value is None:
                job.pop("gate_failure", None)
            else:
                job["gate_failure"] = value
            jobs.save(job)
    except StoreError as exc:
        raise GateError(str(exc)) from None


# ---------------------------------------------------------------- the gate

def _prior_env_stop(job_dir: Path, check: str, commit: str) -> bool:
    """A3: job.json already records an `env` stop on this check at this commit, i.e. a person
    retried the gate and the check hangs or is missing again."""
    try:
        data = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    prior = data.get("gate_failure") if isinstance(data, dict) else None
    return (isinstance(prior, dict) and prior.get("kind") == KIND_ENV
            and prior.get("check") == check and prior.get("commit") == commit)


def _script_lost(check: dict, run: _CheckRun, worktree: Path) -> bool:
    """True when `run` exited 127 because the check's own relative script is missing from the
    job's worktree (the diff deleted it): that is the Cortadora's `code`, not the machine."""
    if run.timed_out:
        return False
    word = first_command(check["shell"], check["run"])
    if not word or not any(sep in word for sep in "/\\") or Path(word).is_absolute():
        return False
    return not (Path(worktree) / word).exists()


def _shell_quote(path) -> str:
    return f'"{path}"'


def _needs_rerun(run: _CheckRun, base_red, base_tests) -> bool:
    """S2/A1: the failing `run` gets its one rerun unless the base is red on that very check in
    its final outcome. A check that failed on the base only in an earlier attempt (flaky there:
    its test ids are in `base_tests` but the check is not in `base_red`) is rerun before it is
    called the base's."""
    return not (run.name in (base_red or ()) and _base_failure(run, base_red, base_tests))


def _base_failure(run: _CheckRun, base_red, base_tests) -> bool:
    """True when the failing `run` is the base's. S1: with JUnit data on both sides the failing
    tests decide (all of them red on the base too); otherwise the check as a whole (red there)."""
    if run.failed_tests and base_tests is not None and run.name in base_tests:
        return set(run.failed_tests) <= set(base_tests[run.name])
    return run.name in (base_red or ())


def _effective_risk(assessed: dict | None) -> str | None:
    return assessed["outcome"]["effective"] if assessed is not None else None


def _closed_as_merged(main_checkout: Path, job, round_dir: Path, kind: str, commit: str,
                      config: dict) -> "GateResult | None":
    """S2: the base already contains HEAD. If the job's PR is merged (flow.merged_pr_state, the
    S5 identity check) and the job is in build, gate or review, close it as merged and return a
    non-passing result that says so; None (the caller keeps raising) otherwise. Never in the
    merge steps: only the stages where `atta gate` runs for a job."""
    if not isinstance(job, dict) or job.get("stage") not in ("build", "gate", "review"):
        return None
    from . import flow  # lazy: flow imports this module
    from .store import JobStore
    closed = flow.close_if_merged(main_checkout, config, JobStore(round_dir.parent.parent), job)
    if not closed:
        return None
    summary = (f"El PR #{job['pr']} ya está fusionado en {config.get('integration_branch', 'develop')}: "
               "la base ya contiene HEAD y el job se cerró como merged.")
    return GateResult(False, commit, None, 0.0, summary, round_dir / f"{kind}.md",
                      round_dir / f"{kind}.log", kind="merged")


def run_gate(main_checkout: Path, worktree: Path, job, round_dir: Path, *, base_ref: str,
             config: dict, kind: str = "checks") -> GateResult:
    """Run El Filtro on `worktree` and write `<round_dir>/<kind>.md` and `.log`.

    Returns a GateResult; raises GateError only for misconfiguration.
    """
    if kind not in KINDS:
        raise GateError(f"Tipo de filtro desconocido «{kind}» (usa: {', '.join(KINDS)}).")
    job_id = _job_id(job)
    main_checkout, worktree, round_dir = Path(main_checkout), Path(worktree), Path(round_dir)
    globs = config.get("protected_paths")
    if not isinstance(globs, list) or not all(isinstance(g, str) and g for g in globs):
        raise GateError("config.json: protected_paths debe ser una lista de textos.")
    globs = list(globs) + [g for g in PROTECTED_SPINE if g not in globs]  # J2: never narrowed away
    commit = _sha(_git(worktree, "rev-parse", "--verify", "HEAD^{commit}"))
    try:
        base = resolve_base(worktree, base_ref, commit)
    except BaseContainsHead:
        merged = _closed_as_merged(main_checkout, job, round_dir, kind, commit, config)
        if merged is None:
            raise
        return merged
    # T9: configuration first; a config FAIL is for a person and runs nothing else.
    jobs_root = round_dir.parent.parent  # the conductor's jobs folder (A8 pin, S3 slots)
    problems, spec = _preflight(main_checkout, config, worktree, jobs_root)
    spec = spec or {"checks": [], "timeout_s": DEFAULT_TIMEOUT_S}
    exempt = spine_exempt_paths(worktree, base, commit, _job_spine_commits(job, round_dir))
    violations = protected_violations(worktree, base, globs, commit, exempt=exempt)
    dirty = dirty_entries(worktree)
    checks = spec["checks"]
    build = kind == "checks"
    blocked = bool(problems or violations or dirty)

    # Everything below reads the diff; nothing is written before the report.
    entries = (without_exempt(changed_entries(worktree, f"{base}...{commit}"), exempt)
               if not blocked else [])
    assessed = None
    fresh_lines, fresh_warn = [], False
    scope = None
    if not blocked and build:
        assessed = _assess_risk(worktree, base, commit, job, round_dir, config)
        fresh_lines, fresh_warn = freshness(main_checkout, config.get("integration_branch")
                                            or "develop")
        scope = scope_rules.assess(worktree, commit, round_dir, config, entries,
                                   risk_rules.rules_of(config).get("tests") or [],
                                   exempt_paths=exempt)

    # Tiered checks (S2): an effective low risk skips `risk>=medium` (never in merge-checks,
    # never all of them: a gate that runs nothing never passes).
    to_run, skipped = list(checks), []
    if build and _effective_risk(assessed) == "low":
        quick = [c for c in checks if c["when"] != WHEN_MEDIUM]
        if quick:
            to_run, skipped = quick, [c for c in checks if c["when"] == WHEN_MEDIUM]

    start = time.monotonic()
    runs: list[_CheckRun] = []
    failed: _CheckRun | None = None
    busy = None  # a LockBusy of the heavy slots or the git lock (A5, C7): raised before any report
    sg = None
    base_sha = base_red = base_tests = None
    if build and not blocked:
        from . import baseline  # lazy: baseline imports gate
        base_sha = _job_base_sha(job, round_dir)
        base_red = baseline.failing_checks(main_checkout, config, base_sha,
                                           jobs_dir=round_dir.parent.parent) or None
        base_tests = baseline.failing_tests(main_checkout, config, base_sha,
                                            jobs_dir=round_dir.parent.parent) or None
    failures: list[_CheckRun] = []
    untracked_before = _untracked_files(worktree) if not blocked else []
    dirs_before = _dir_snapshot(worktree) if not blocked else set()
    scope_fail = scope["fail"] if scope is not None else None
    if not blocked and not scope_fail:
        sg = run_ast_grep(main_checkout, worktree, _scan_files(entries), spec["timeout_s"],
                          config.get("integration_branch") or "develop", jobs_root)
        if sg["status"] != "fail":
            changed = [paths[-1] for letter, paths in entries if letter[:1] != "D"]
            slots = heavy_slots(config)
            with tempfile.TemporaryDirectory(prefix="atta-changed-") as tmp:
                # S3: the files the job changed, for checks that only run the related tests
                listing = Path(tmp) / "changed-files.txt"
                listing.write_text("".join(f"{p}\n" for p in changed), encoding="utf-8",
                                   newline="\n")
                env = _changed_env(changed, listing)
                # A6: merge-checks run under the base lock: never wait long for a heavy slot there
                wait = MERGE_HEAVY_WAIT_S if kind == "merge-checks" else None
                try:
                    for check in to_run:
                        run = run_check_limited(check, worktree, env, slots=slots,
                                                jobs_root=jobs_root, heavy_wait=wait)
                        if not run.ok and _needs_rerun(run, base_red, base_tests):
                            # S2: one rerun before classifying; a pass is flaky, not a failure
                            again = run_check_limited(check, worktree, env, slots=slots,
                                                      jobs_root=jobs_root, heavy_wait=wait)
                            again.first = run
                            run = again
                        runs.append(run)
                        if not run.ok:
                            failures.append(run)
                            if not _base_failure(run, base_red, base_tests):
                                break  # a new failure (or an unknown base): fail-fast as always
                except LockBusy as exc:
                    # A5: every heavy slot stayed taken. Not a verdict: clean what the checks
                    # left and raise below before any report, like a busy git lock.
                    busy = exc
    new_failures = [r for r in failures if not _base_failure(r, base_red, base_tests)]
    failed = new_failures[0] if new_failures else (failures[0] if failures else None)
    base_failed = [r.name for r in failures if _base_failure(r, base_red, base_tests)]
    duration = round(time.monotonic() - start, 3)
    sg_fail = sg["summary"] if sg is not None and sg["status"] == "fail" else None

    failed_name = None
    if problems:
        summary = f"El Filtro no pasó: {_after_colon(problems[0])}"
    elif violations:
        listed = ", ".join(_entry_text(paths) for _, paths in violations)
        summary = f"El Filtro no pasó: el diff toca rutas protegidas ({listed})."
    elif dirty:
        summary = DIRTY_SUMMARY
    elif scope_fail:
        summary = scope_fail
    elif sg_fail:
        summary = sg_fail
        failed_name = AST_GREP_STEP
    elif failed is not None and failed.timed_out:
        limit = next(c["timeout_s"] for c in checks if c["name"] == failed.name)
        summary = f"El Filtro no pasó: `{failed.name}` superó el tiempo límite ({_secs(limit)} s)."
        failed_name = failed.name
    elif failed is not None:
        summary = f"El Filtro no pasó: falló `{failed.name}` (exit {failed.exit_code})."
        failed_name = failed.name
    else:
        noun = "check" if len(to_run) == 1 else "checks"
        summary = f"El Filtro pasó: {len(to_run)} {noun} en {_secs(duration)} s"
        if skipped:
            plural = "" if len(skipped) == 1 else "s"
            summary += f" ({len(skipped)} salteado{plural} por riesgo bajo)"
        summary += "."
    passed = not blocked and not scope_fail and not sg_fail and failed is None
    bugfix_msg = None
    red_base = red_msg = None
    gate_cfg = config.get("gate") if isinstance(config.get("gate"), dict) else {}
    bugfix_rule = (gate_cfg.get("bugfix_red") == "enforce"
                   and config_label(config, "bug") in _job_labels(job, round_dir))
    red_mode = gate_cfg.get("red_base", RED_BASE_DEFAULT)
    if passed and build and busy is None and (bugfix_rule or red_mode in ("warn", "enforce")):
        try:
            if bugfix_rule:  # the older rule for bug jobs; it covers what red_base would check
                bugfix_msg = _bugfix_red_failure(main_checkout, worktree, job, round_dir, config,
                                                 spec, entries, base)
            else:
                red_base, red_sha = _red_base_check(main_checkout, worktree, job, round_dir,
                                                    config, spec, entries, base, commit)
                if red_base == "green_on_base":
                    red_msg = RED_BASE_GREEN.format(sha7=red_sha[:7])
        except LockBusy as exc:
            # C7: the git lock stayed busy. Not a verdict: clean what the checks left, then
            # raise below before any report is written, so `atta gate` can simply be re-run.
            busy, bugfix_msg = exc, ""
        if bugfix_msg:
            passed = False
            summary = f"El Filtro no pasó: {_after_colon(bugfix_msg)}"
        elif red_msg and red_mode == "enforce":
            passed = False
            summary = f"El Filtro no pasó: {_after_colon(red_msg)}"
    artifacts, left_over, modified = [], [], []
    if runs or busy is not None or bugfix_msg is not None or red_base is not None or (
            build and not blocked and passed):
        after = dirty_entries(worktree)
        new_files = [p for p in _untracked_files(worktree) if p not in untracked_before]
        artifacts = _collapse(new_files, _tracked_dirs(worktree), dirs_before)
        modified = [e for e in after if e not in dirty and not e.startswith("?? ")]
        if artifacts:
            left_over = [_display(p) for p in _remove_untracked(worktree, new_files, dirs_before)]
            if left_over:
                shown = ", ".join(f"`{p}`" for p in left_over[:3])
                summary += (f" Aviso: no pude borrar archivos generados por los checks "
                            f"({shown}); bórralos a mano.")
        if modified and passed:
            passed = False
            shown = ", ".join(f"`{e[3:] if e[2:3] == ' ' else e}`" for e in modified[:5])
            summary = ("El Filtro no pasó: los checks modificaron archivos rastreados por git "
                       f"({shown}); un check reescribe archivos del repo, haz que no lo haga.")
    if busy is not None:
        raise busy
    flaky = [r.name for r in runs if r.flaky]
    failure_kind = None
    if not passed:
        config_fail = bool(problems) or (sg_fail is not None and sg.get("kind") == KIND_CONFIG)
        failure_kind = KIND_CONFIG if config_fail else KIND_CODE
        if (not config_fail and failed is not None and new_failures and failed.env
                and failed.name == new_failures[0].name
                and not _script_lost(next(c for c in checks if c["name"] == failed.name),
                                     failed, worktree)):
            if _prior_env_stop(round_dir.parent, failed.name, commit):
                # A3: the same env stop again after a person's retry: the job's own hang or
                # missing command. It spends a round and the Cortadora gets the report.
                summary += (" Ya había fallado igual en este commit y se reintentó el Filtro: "
                            "no es el entorno; arregla el check o el cuelgue.")
            else:
                failure_kind = KIND_ENV
        if failed is not None and not new_failures:
            failure_kind = KIND_BASE
            names = ", ".join(f"`{n}`" for n in base_failed)
            verb = "ya fallaba" if len(base_failed) == 1 else "ya fallaban"
            summary = (f"El Filtro no pasó: {names} {verb} en la base {base_sha[:7]}, no por "
                       "este job.")

    warned = ((scope["warnings"] if scope is not None else [])
              + (["frescura"] if fresh_warn else [])
              + (["flaky"] if flaky else [])
              + ([RED_BASE_SECTION[3:]] if red_msg and passed else []))
    if passed and warned:
        summary = f"{summary} Avisos en checks.md: {', '.join(warned)}."
    if not passed:
        assessed = None
    elif assessed is not None and assessed["outcome"]["message"]:
        summary = f"{summary} {assessed['outcome']['message']}"

    round_dir.mkdir(parents=True, exist_ok=True)
    log_path = round_dir / f"{kind}.log"
    log = [f"# {kind} · job {job_id} · commit {commit}\n"]
    if sg is not None and sg["output"]:
        log.append(f"\n== {AST_GREP_STEP} ==\n{sg['output']}")
    for run in runs:
        if run.first is not None:  # S2: the attempt before the rerun
            first = run.first
            status = "timeout" if first.timed_out else f"exit {first.exit_code}"
            log.append(f"\n== {run.name} (intento 1, {status}, {_secs(first.duration_s)} s) "
                       f"==\n{first.output}")
        status = "timeout" if run.timed_out else f"exit {run.exit_code}"
        log.append(f"\n== {run.name} ({status}, {_secs(run.duration_s)} s) ==\n{run.output}")
    log_path.write_text("".join(log), encoding="utf-8")

    md = [f"GATE: {'PASS' if passed else 'FAIL'}", f"COMMIT: {commit}"]
    if failure_kind:
        md.append(f"KIND: {failure_kind}")
    md += ["", "## Summary", "", summary, ""]
    if failure_kind == KIND_BASE:
        md += [BASE_RED_SECTION, "", f"Base `{base_sha[:7]}`: " + ", ".join(
            f"`{n}`" for n in base_failed) + f" {verb} en ella antes de que este job tocara "
            "nada.", "", *[f"- `{n}`" for n in base_failed], "",
            "Arregla la base en un PR aparte y mézclalo en la rama de integración; después, "
            "en este orden (el worktree del job aún trae la base en rojo, y un Filtro que pasa "
            "con el job en needs-human ya no se puede avanzar):", "",
            "```", *voice.base_red_steps(job_id, worktree, base_ref), "```", ""]
    elif failure_kind == KIND_CODE and base_failed:
        md += [BASE_SECTION, "", f"Base `{base_sha[:7]}`: estos checks ya fallaban en ella; "
               "arregla solo los fallos nuevos y no toques archivos fuera del alcance para "
               "que pasen.", "", *[f"- `{n}`" for n in base_failed], ""]
    elif failure_kind == KIND_ENV:
        how = ("superó el tiempo límite" if failed.timed_out
               else f"salió con exit {failed.exit_code} (comando no encontrado)")
        md += [ENV_SECTION, "", f"`{failed.name}` {how} también al reintentarlo: parece el "
               "entorno (máquina saturada, comando o red ausentes), no el código del job. No "
               "gasta ronda: una persona revisa el entorno y, cuando esté listo, corre:", "",
               "```", f"atta advance {job_id} gate", "atta gate "
               f"{job_id} --worktree {_shell_quote(worktree)} --base {base_ref}", "```", ""]
    if flaky:
        md += [FLAKY_SECTION, "", "Estos checks fallaron y pasaron al reintentarlos (inestables, "
               "no cuentan como fallo):", "", *[f"- `{n}`" for n in flaky], ""]
    if bugfix_msg:
        md += [BUGFIX_RED_SECTION, "", bugfix_msg, ""]
    if red_msg:
        md += [RED_BASE_SECTION, "", red_msg if red_mode == "enforce"
               else RED_BASE_WARN.format(sha7=red_sha[:7]), ""]
    if problems:
        md += ["## Configuración", "", *[f"- {p}" for p in problems], "", CONFIG_NOTE, ""]
    md += ["## Protected paths", "", f"Base: `{base}`", ""]
    if violations:
        md += [f"- {letter} {_entry_text(paths)}" for letter, paths in violations]
    else:
        md.append("Ninguna ruta protegida tocada.")
    md += ["", "## Worktree", ""]
    if dirty:
        md.append("Cambios sin commitear:")
        md += [f"- `{line}`" for line in dirty[:TAIL_LINES]]
    else:
        md.append("Limpio.")
    if modified:
        md += ["", "## Archivos modificados por los checks", "",
               "Los checks cambiaron archivos rastreados por git (esto es una falla real):", "",
               *[f"- `{line}`" for line in modified[:TAIL_LINES]]]
    if artifacts:
        md += ["", "## Archivos generados por los checks", "",
               "Los checks crearon estos archivos sin seguimiento; no cuentan como cambios "
               "sin commitear" + (" y se borraron:" if not left_over else
                                   " (no se pudieron borrar todos):"), "",
               *[f"- `{p}`" for p in artifacts[:TAIL_LINES]], "",
               "Agrégalos al .gitignore para que no aparezcan."]
    if fresh_lines:
        md += ["", *fresh_lines]
    if scope is not None:
        md += ["", *scope["lines"]]
    if sg is not None:
        md += ["", f"## {AST_GREP_STEP}", "", *sg["lines"]]
    md += ["", "## Checks", ""]
    if problems:
        empty = any(p.startswith("atta/checks.json no tiene checks") for p in problems)
        md.append(f"No hay checks configurados. {PLACEHOLDER_HINT}" if empty
                  else "No se corrieron: la configuración del Filtro no está lista.")
    elif violations:
        md.append("No se corrieron: el diff toca rutas protegidas.")
    elif dirty:
        md.append("No se corrieron: el worktree tiene cambios sin commitear.")
    elif scope_fail:
        md.append("No se corrieron: el diff sale del alcance.")
    elif sg_fail:
        md.append("No se corrieron: ast-grep no pasó.")
    else:
        if skipped:
            md += ["Riesgo efectivo bajo: corren solo los checks sin «when: risk>=medium».", ""]
        ran = {r.name: r for r in runs}
        for check in checks:
            if check in skipped:
                md.append(f"- `{check['name']}`: salteado (riesgo bajo: corre con riesgo medio "
                          "o alto).")
                continue
            run = ran.get(check["name"])
            if run is None:
                md.append(f"- `{check['name']}`: no se corrió (fail-fast).")
                continue
            status = "timeout" if run.timed_out else f"exit {run.exit_code}"
            note = " (flaky: falló antes y pasó al reintentar)" if run.flaky else (
                " (tras reintentar)" if run.first is not None else "")
            md.append(f"- `{run.name}`: {status}, {_secs(run.duration_s)} s{note}")
        if failed is not None:
            if failed.failed_tests:  # S1: the ids a JUnit file names, minus the base's own
                known = set((base_tests or {}).get(failed.name, ()))
                fresh = [t for t in failed.failed_tests if t not in known]
                md += ["", f"Tests que fallan en `{failed.name}`"
                       + (" (nuevos respecto a la base):" if known else ":"), "",
                       *[f"- `{t}`" for t in fresh[:TAIL_LINES]]]
            md += ["", f"Últimas {TAIL_LINES} líneas de `{failed.name}`:", "", "```",
                   _tail(failed.output), "```"]
    if assessed is not None:
        md += ["", *risk_rules.report_lines(assessed["job"], assessed["found"],
                                            assessed["outcome"])]
    (round_dir / f"{kind}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    if assessed is not None:
        risk_rules.record(round_dir.parent, job_id, assessed["found"], assessed["outcome"])
    if red_base in ("red", "green_on_base"):
        _record_gate_event(round_dir, job_id, red_base, red_mode, passed)
    for run in runs:
        if run.flaky:
            _record_flaky_event(round_dir, job_id, run)
    if build:
        reason = None
        if failure_kind == KIND_CONFIG:
            reason = (problems[0] if problems else
                      _sentence(summary.removeprefix("El Filtro no pasó: ")))
        elif failure_kind in (KIND_BASE, KIND_ENV):
            reason = _sentence(summary.removeprefix("El Filtro no pasó: "))
            if failure_kind == KIND_ENV:
                reason += " Parece el entorno, no el código: no gasta ronda."
        _record_failure(round_dir.parent, job_id, failure_kind if reason else None, reason,
                        config_hash(main_checkout, config.get("integration_branch") or "develop",
                                    jobs_root)
                        if failure_kind == KIND_CONFIG else None,
                        {"check": failed.name, "commit": commit}
                        if failure_kind == KIND_ENV else None)

    return GateResult(passed, commit, failed_name, duration, summary,
                      round_dir / f"{kind}.md", log_path,
                      assessed["found"] if assessed is not None else None, failure_kind, red_base,
                      flaky)


def _record_flaky_event(round_dir: Path, job_id: str, run: _CheckRun) -> None:
    """S2: the `flaky` event in the job's events.jsonl for a check that passed on the rerun.
    Best effort, like `_record_gate_event`."""
    from .events import append_event
    from .timeutil import to_iso, utcnow
    first = run.first
    try:
        append_event(round_dir.parent, {
            "ts": to_iso(utcnow()), "job": job_id, "event": "flaky", "round": round_dir.name,
            "check": run.name,
            "first": "timeout" if first.timed_out else f"exit {first.exit_code}"})
    except OSError:
        pass


def _record_gate_event(round_dir: Path, job_id: str, red_base: str, mode: str,
                       passed: bool) -> None:
    """P1: the `gate` event in the job's events.jsonl with the `red_base` outcome. Best effort:
    a job directory that cannot be written never changes the verdict."""
    from .events import append_event
    from .timeutil import to_iso, utcnow
    try:
        append_event(round_dir.parent, {"ts": to_iso(utcnow()), "job": job_id, "event": "gate",
                                        "round": round_dir.name, "passed": passed,
                                        "red_base": red_base, "red_base_mode": mode})
    except OSError:
        pass


def _assess_risk(worktree: Path, base: str, commit: str, job, round_dir: Path,
                 config: dict) -> dict:
    """Classify the diff and evaluate the effective risk (pure: nothing is written here).

    The job is read from `<round_dir>/../job.json` when it exists (the freshest copy), else
    the `job` dict given (or nothing: an unmeasured intake)."""
    from .router import RoutingError
    from .store import JobStore, StoreError
    rules = risk_rules.rules_of(config)
    problem = risk_rules.rules_error(rules)
    if problem:
        raise GateError(f"config.json: {problem}")
    current = job if isinstance(job, dict) else {}
    job_dir = round_dir.parent
    if (job_dir / "job.json").is_file():
        try:
            current = JobStore(job_dir.parent).load(_job_id(job))
        except StoreError as exc:
            raise GateError(str(exc)) from None
    diff = risk_rules.changes(worktree, base, commit)
    found, hits = risk_rules.assess(diff, rules)
    # Rework history (S2): the diff's files, tests and lockfiles aside, against sibling jobs.
    tests = rules.get("tests") or []
    paths = [ch["paths"][-1] for ch in diff
             if ch["status"] != "D" and not scope_rules.exempt(ch["paths"][-1], tests)]
    try:
        outcome = risk_rules.evaluate(current, found, hits, config, jobs_dir=job_dir.parent,
                                      paths=paths)
    except RoutingError as exc:
        raise GateError(str(exc)) from None
    return {"job": current, "found": found, "outcome": outcome}
