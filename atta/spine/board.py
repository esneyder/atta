"""El hormiguero: an HTTP board over the job store, read-only but for the reply and the buttons of a
needs-human job (§4.1, T7).

Run it as the `atta-board` console script or `python atta/bin/board.py`. Jobs and config come
from the project (spine/project.py: `--project`, $ATTA_PROJECT, git top level or cwd); the static
view always comes from the installed package.

Serves the static view in `atta/board/` and a JSON API built from `job.json`,
`events.jsonl` and the first line / `## Summary` of each Markdown artifact:

    GET /                                   index.html
    GET /<asset>                            files directly inside atta/board/ (allowlist)
    GET /api/jobs                           {jobs, stats, conductor, warnings, ...}
    GET /api/jobs/<id>/files                [{path, first_line, summary}]
    GET /api/jobs/<id>/file?path=<rel.md>   text of one .md artifact of that job

    POST /api/jobs/<id>/reply               {"text": "..."} + header X-Atta-Token
    POST /api/jobs/<id>/reject              {"confirm": true} + header X-Atta-Token
    POST /api/jobs/<id>/retry-gate          {"confirm": true} + header X-Atta-Token
    POST /api/jobs/<id>/retry-handoff       {"confirm": true} + header X-Atta-Token

    atta-board --machine: the same routes for every project of the machine registry
    (watch.json). /api/jobs adds "project" to each job and a top-level "projects" list
    [{name, path, ok, error, conductor}] (no top-level "conductor"); every job route takes
    `?project=<name>` (missing or unknown -> 404). In single-project mode that parameter is
    refused with 404.

Those four are the only writes. `reject`, `retry-gate` and `retry-handoff` are the buttons of a
needs-human job (T7, S9): reject (needs-human -> rejected), retry-gate (needs-human -> gate when
the Filtro stopped on configuration or a red base; the conductor runs it) and retry-handoff
(`atta handoff <job>` in a background subprocess). They share the guards of the reply below and
refuse a job that is no longer in needs-human (409).

The reply is the person's answer to a job that waits for them: `needs-human` -> the text goes to
`feedback-<k>.md` and the job returns to `build` (what `atta feedback` does); `needs-info` ->
the text is posted as a comment on the job's issue with `gh`. Any other stage is refused (409).
It is guarded like a local admin endpoint: loopback listener with the Host check, a random token
generated at start that only the served index.html carries (`<meta name="atta-token">`, never
an API response or a log line), exact same-origin `Origin` (and `Sec-Fetch-Site` when sent),
`Content-Type: application/json`, a body cap, and no CORS headers (the custom header also forces
a preflight nobody answers). Every other POST/PUT/DELETE/PATCH is 405.

Every response carries `Cache-Control: no-store`. Paths are
matched against fixed patterns and allowlists, never joined from raw input.
Every job dir, round dir and file must resolve to exactly where it was found
(no symlink, NTFS junction or hardlink leads outside the job); anything else is
skipped with a warning and never read.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from . import branches, deps, feedback, github, machine, overlap, project, registry, stall, voice, work
from .ids import InvalidId, sanitize_id
from .lock import LockTimeout
from .store import JobStore, StoreError, same_dir
from .timeutil import from_iso, to_iso, utcnow

ATTA_DIR = project.PACKAGE_DIR
STATIC_DIR = project.BOARD_DIR
DEFAULT_JOBS_DIR = ATTA_DIR / "jobs"
CONFIG_FILE = ATTA_DIR / "config.json"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

MAX_MD_BYTES = 1_000_000
REQUEST_TIMEOUT_S = 10
# Host header values accepted on a loopback server (plus the literal address it listens on).
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "[::1]"})
_HOST = re.compile(r"(\[[0-9a-f:.]+\]|[0-9a-z.-]+)(?::[0-9]{1,5})?\Z", re.IGNORECASE | re.ASCII)

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

# Board column for each pipeline stage. needs-human and awaiting-merge (S13: the PR waits for
# your merge) live in the alert banner.
WAITING_YOU = ("needs-human", "awaiting-merge")
COLUMNS = {
    "awaiting-merge": "human",
    "intake": "intake", "needs-info": "intake",
    "spec": "spec", "spec-review": "spec",
    "build": "build", "gate": "gate", "review": "review",
    "approve": "approve", "merging": "approve",
    "merged": "closed", "rejected": "closed",
    "needs-human": "human",
}
P50_STAGES = ("intake", "spec", "spec-review", "build", "gate", "review", "approve", "merging")
ENV_REPORT_CHARS = 200
ROOT_ORDER = ("issue.md", "intake.md", "spec.md", "spec-review.md")

_ROUND_DIR = re.compile(r"round-([1-9][0-9]{0,3})\Z")
_REVIEW_FILE = re.compile(r"review-([0-9a-z][0-9a-z-]*)\.md\Z")
_TOKEN = re.compile(r"(?:(GATE|VERDICT|STATUS|DECISION):\s*)?([A-Z][A-Z-]*)\b")
_COMMIT = re.compile(r"COMMIT:\s*([0-9A-Za-z]{1,64})\s*\Z")
_SAFE_MD = re.compile(r"(?:round-[1-9][0-9]{0,3}/)?[0-9A-Za-z][0-9A-Za-z._-]*\.md\Z")
_ID = r"([0-9a-z][0-9a-z-]*)"
_ROUTE_FILES = re.compile(rf"/api/jobs/{_ID}/files\Z")
_ROUTE_FILE = re.compile(rf"/api/jobs/{_ID}/file\Z")
_ROUTE_REPLY = re.compile(rf"/api/jobs/{_ID}/reply\Z")
_ROUTE_ACTION = re.compile(rf"/api/jobs/{_ID}/(reject|retry-gate|retry-handoff)\Z")

MAX_REPLY_BYTES = 64 * 1024
TOKEN_HEADER = "X-Atta-Token"
TOKEN_META = b'<meta name="atta-token" content="">'
MAX_ERROR_CHARS = 300

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")


# --- confinement -------------------------------------------------------------

def _inside(path: Path, directory: Path) -> bool:
    """True when `path` really is the entry `path.name` of `directory`.

    Resolving catches symlinks and NTFS junctions alike (`is_symlink()` misses junctions on
    Python 3.10/3.11), including links to a sibling inside the same directory.
    """
    try:
        real = path.resolve(strict=True)
        expected = directory.resolve(strict=True) / path.name
    except (OSError, RuntimeError):
        return False
    return os.path.normcase(str(real)) == os.path.normcase(str(expected))


def _warn(warnings: list | None, message: str) -> None:
    if warnings is not None:
        warnings.append(message)


def _entry_ok(path: Path, label: str, warnings: list | None = None, *, is_dir: bool) -> bool:
    """True for a real directory / regular file of its own parent; links are skipped with a
    warning that names only `label`, never the target or its content."""
    try:
        path.lstat()
    except OSError:
        return False
    if not _inside(path, path.parent):
        kind = "Carpeta ignorada" if is_dir else "Archivo ignorado"
        _warn(warnings, f"{kind}: {label} es un enlace.")
        return False
    try:
        info = path.stat()
    except OSError:
        return False
    if is_dir:
        return stat.S_ISDIR(info.st_mode)
    if not stat.S_ISREG(info.st_mode):
        return False
    if info.st_nlink > 1:
        _warn(warnings, f"Archivo ignorado: {label} tiene enlaces duros.")
        return False
    return True


# --- reading artifacts -------------------------------------------------------

def _read_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_MD_BYTES:
            return None
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def first_line(text: str | None) -> str | None:
    if not text:
        return None
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


def summary(text: str | None) -> str | None:
    """Text of the `## Summary` section (up to the next heading), joined into one paragraph."""
    if not text:
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower() == "## summary":
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("#"):
                    break
                body.append(nxt.strip())
            joined = " ".join(" ".join(body).split())
            return joined or None
    return None


def verdict(text: str | None) -> str | None:
    """Contract token of an artifact's first line: `GATE: PASS` -> PASS, `ESCALATE` -> ESCALATE."""
    line = first_line(text)
    if not line:
        return None
    match = _TOKEN.match(line)
    return match.group(2) if match else None


def _commit(text: str | None) -> str | None:
    for line in (text or "").splitlines()[:3]:
        match = _COMMIT.match(line.strip())
        if match:
            return match.group(1)
    return None


def _round_dirs(job_dir: Path, warnings: list | None = None) -> list[tuple[int, Path]]:
    found = []
    try:
        children = list(job_dir.iterdir())
    except OSError:
        return []
    for child in children:
        match = _ROUND_DIR.match(child.name)
        if match and _entry_ok(child, child.name, warnings, is_dir=True):
            found.append((int(match.group(1)), child))
    return sorted(found)


def _md_files(directory: Path, warnings: list | None = None, prefix: str = "") -> list[Path]:
    try:
        children = sorted(p for p in directory.iterdir() if p.suffix == ".md")
    except OSError:
        return []
    return [p for p in children if _entry_ok(p, prefix + p.name, warnings, is_dir=False)]


def read_rounds(job_dir: Path, warnings: list | None = None) -> list[dict]:
    rounds = []
    for n, rdir in _round_dirs(job_dir, warnings):
        files = _md_files(rdir, warnings, rdir.name + "/")
        by_name = {p.name: p for p in files}
        checks = _read_text(by_name["checks.md"]) if "checks.md" in by_name else None
        build = _read_text(by_name["build.md"]) if "build.md" in by_name else None
        reviews = []
        for path in files:
            match = _REVIEW_FILE.match(path.name)
            if match:
                reviews.append({"lens": match.group(1), "verdict": verdict(_read_text(path))})
        rounds.append({
            "n": n,
            "build": verdict(build),
            "gate": {"verdict": verdict(checks), "commit": _commit(checks)} if checks else None,
            "reviews": reviews,
        })
    return rounds


def list_artifacts(job_dir: Path, warnings: list | None = None) -> list[str]:
    """Relative POSIX paths of the job's .md artifacts: root and `round-N/` only."""
    def key(rel: str):
        if "/" in rel:
            n = int(_ROUND_DIR.match(rel.split("/")[0]).group(1))
            name = rel.split("/")[1]
            order = {"build.md": 0, "checks.md": 1}.get(name, 2)
            return (1, n, order, name)
        if rel in ROOT_ORDER:
            return (0, ROOT_ORDER.index(rel), 0, rel)
        if rel == "decision.md":
            return (2, 0, 0, rel)
        return (0, len(ROOT_ORDER), 0, rel)

    rels = [p.name for p in _md_files(job_dir, warnings)]
    for n, rdir in _round_dirs(job_dir, warnings):
        rels += [f"{rdir.name}/{p.name}" for p in _md_files(rdir, warnings, rdir.name + "/")]
    return sorted((r for r in rels if _SAFE_MD.match(r)), key=key)


# --- events ------------------------------------------------------------------

def read_events(job_dir: Path) -> tuple[list[dict], list[str]]:
    path = job_dir / "events.jsonl"
    events, warnings = [], []
    if not _entry_ok(path, "events.jsonl", warnings, is_dir=False):
        return events, warnings
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return events, ["No pude leer events.jsonl."]
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            warnings.append(f"events.jsonl: línea {number} no es JSON; la salto.")
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            warnings.append(f"events.jsonl: línea {number} no es un objeto; la salto.")
    return events, warnings


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _clean(value: float) -> float | int:
    value = round(value, 3)
    return int(value) if value == int(value) else value


def durations(events: list[dict]) -> dict:
    totals: dict[str, float] = {}
    for event in events:
        stage, secs = event.get("from"), _number(event.get("duration_s"))
        if isinstance(stage, str) and secs is not None:
            totals[stage] = totals.get(stage, 0) + secs
    return {stage: _clean(secs) for stage, secs in totals.items()}


def blocked(events: list[dict]) -> dict:
    """Seconds waited for a BLOCKED-BY blocker per stage (event `blocked_s`, F4.x T3, S3); that
    time is already out of `duration_s`, so the stage p50 stays clean."""
    totals: dict[str, float] = {}
    for event in events:
        stage, secs = event.get("from"), _number(event.get("blocked_s"))
        if isinstance(stage, str) and secs is not None:
            totals[stage] = totals.get(stage, 0) + secs
    return {stage: _clean(secs) for stage, secs in totals.items()}


# --- jobs --------------------------------------------------------------------

def _str(value) -> str | None:
    return value if isinstance(value, str) else None


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _pr_url(value) -> str | None:
    """The PR link for the board: only an https URL without spaces or quotes."""
    if isinstance(value, str) and re.fullmatch(r"https://[^\s\"'<>]+", value):
        return value
    return None


def _state(stage: str, rounds: list[dict]) -> str:
    if stage == "merged":
        return "ok"
    if stage == "rejected":
        return "off"
    if stage in WAITING_YOU:
        return "human"
    if stage == "needs-info":
        return "wait"
    if stage == "build" and rounds:
        last = rounds[-1]
        gate = (last["gate"] or {}).get("verdict")
        if gate == "FAIL" or any(r["verdict"] == "CHANGES" for r in last["reviews"]):
            return "retry"
    return "run"


def _elapsed(job: dict, now: datetime) -> float | int | None:
    try:
        start = from_iso(job["started"])
        end = from_iso(job["ended"]) if job.get("ended") else now
    except (KeyError, TypeError, ValueError):
        return None
    return _clean(max((end - start).total_seconds(), 0.0))


# --- needs-human: what is asked and why (T7, S9) ----------------------------------------------

HUMAN_QUOTE_MAX = 1500
FRESH_SLACK_S = 2   # an artifact of this episode may be a hair older than the stage-entry event
HANDOFF_TIMEOUT_S = 600

_REPLY_BUILD = ("Tu respuesta se guarda como feedback y el job vuelve a la Cortadora (build); "
                "abre una ronda propia que no gasta el tope de rondas.")
_REPLY_BUILD_PLAIN = "Tu respuesta se guarda como feedback y el job vuelve a la Cortadora (build)."
_REPLY_SPEC = ("Tu respuesta se guarda como feedback y el job sigue a la Cortadora (build) con el "
               "spec tal como está: si quieres cambiarlo, edita spec.md antes.")
_REPLY_DELIVERY = ("Tu respuesta vuelve a la Cortadora (build) como feedback y el flujo repite "
                   "Filtro, revisión y entrega.")
_REPLY_DELIVERY_RETRY = (" Si solo falló la entrega, usa «Reintentar la entrega».")
_WHY_NO_RETRY = ("Desde el tablero no se puede reintentar sin más: corrige la causa y responde "
                 "para que la Cortadora lo retome (se repiten Filtro, revisión y entrega), o "
                 "rechaza el job.")

_ACTION_TEXT = {
    "reject": ("Rechazar el job",
               "El job pasa a rejected y se cierra: desde el tablero no tiene vuelta atrás "
               "(para volver a hacerlo hay que crear un job nuevo con la CLI). ¿Lo rechazas?"),
    "retry-gate": ("Reintentar el Filtro",
                   "El job vuelve a gate y el Filtro corre otra vez en la misma ronda, sin gastar "
                   "ronda. Hazlo solo si ya corregiste la configuración o la base. ¿Lo "
                   "reintentas?"),
    "retry-handoff": ("Reintentar la entrega",
                      "Corre `atta handoff` en segundo plano (hasta 10 min): empuja el commit que "
                      "pasó el Filtro y deja el PR listo para tu merge. Solo aplica si nada "
                      "cambió desde el Filtro. ¿Lo reintentas?"),
}

_HANDOFF_RUNS: dict[str, dict] = {}
_HANDOFF_LOCK = threading.Lock()


def _run_key(job_dir: Path) -> str:
    return os.path.normcase(os.path.realpath(job_dir))


def _quote(text: str | None) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    return text if len(text) <= HUMAN_QUOTE_MAX else text[:HUMAN_QUOTE_MAX - 1].rstrip() + "…"


def _section(text: str | None, name: str) -> str | None:
    """Body of the `## <name>` section (up to the next heading), as written, or None."""
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower() == f"## {name.lower()}":
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("#"):
                    break
                body.append(nxt)
            return "\n".join(body).strip() or None
    return None


def _human_origin(events: list[dict]) -> tuple[str | None, float | None]:
    """(stage the job left for needs-human, when it entered that stage) from the last entry into
    needs-human. Artifacts older than the second belong to an earlier episode."""
    last = next((i for i in range(len(events) - 1, -1, -1)
                 if events[i].get("to") == "needs-human"), None)
    if last is None:
        return None, None
    origin = _str(events[last].get("from"))
    since = None
    for event in reversed(events[:last]):
        if origin and event.get("to") == origin:
            try:
                since = from_iso(event["ts"]).timestamp()
            except (KeyError, TypeError, ValueError):
                pass
            break
    return origin, since


class _Episode:
    """Reads the artifacts written since the job entered the stage that sent it to a person."""

    def __init__(self, job_dir: Path, since: float | None):
        self.job_dir, self.since = job_dir, since
        self.rounds = sorted((n for n, _ in _round_dirs(job_dir)), reverse=True)

    def mtime(self, rel: str) -> float | None:
        path = self.job_dir / rel
        if not _entry_ok(path, rel, is_dir=False):
            return None
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    def read(self, rel: str) -> str | None:
        mtime = self.mtime(rel)
        if mtime is None or (self.since is not None and mtime < self.since - FRESH_SLACK_S):
            return None
        return _read_text(self.job_dir / rel)

    def latest(self, name: str) -> tuple[str | None, str | None]:
        """(relative path, text) of `round-N/<name>` of this episode, newest round first."""
        for n in self.rounds:
            rel = f"round-{n}/{name}"
            text = self.read(rel)
            if text is not None:
                return rel, text
        return None, None


def _action(jid: str, action: str, available: bool = True, reason: str | None = None) -> dict:
    label, confirm = _ACTION_TEXT[action]
    item = {"id": action, "label": label, "confirm": confirm, "available": available}
    if reason:
        item["reason"] = reason
    return item


def _handoff_recovery(raw: dict, job_dir: Path) -> tuple[str | None, str | None]:
    """(sha, None) when `atta handoff` may retake this job, else (None, why not)."""
    from . import flow  # lazy: flow imports this module
    try:
        return flow.handoff_recovery(raw, job_dir, raw.get("worktree"))
    except Exception:  # a half-written job never breaks the listing
        return None, "No pude comprobar si la entrega se puede retomar."


def _review_form_ok(text: str) -> bool:
    from . import next as nxt  # lazy: next imports flow
    first = first_line(text)
    return first == "VERDICT: PASS" or (first == "VERDICT: CHANGES" and bool(
        nxt._FINDING.search(text) and nxt._PREVENTION.search(text)))


def build_human(jid: str, job_dir: Path, raw: dict, events: list[dict],
                integration_branch: str = "develop") -> dict:
    """What a needs-human job asks, why, and which actions fit (T7, S9). One of 13 causes,
    decided from the stage the job left, job.json and the artifacts of that episode only."""
    origin, since = _human_origin(events)
    ep = _Episode(job_dir, since)
    failure = raw.get("gate_failure") if isinstance(raw.get("gate_failure"), dict) else {}
    kind = _str(failure.get("kind"))
    reject = _action(jid, "reject")

    # the answer opens a round of its own only when machine.human_round says so
    opens_round = machine.human_round({"stage": "needs-human", **raw}, "build")

    def done(cause, title, question, *, why=None, artifact=None, reply=None,
             reply_ok=True, actions=(), short=None):
        if reply is None:
            reply = _REPLY_BUILD if opens_round else _REPLY_BUILD_PLAIN
        out = {"cause": cause, "title": title,
               "question": _quote(question) or title, "why": _quote(why),
               "artifact": artifact, "reply": {"ok": reply_ok, "label": reply},
               "actions": [*actions, reject], "_reason": short}
        run = _HANDOFF_RUNS.get(_run_key(job_dir))
        # A result from before this episode began belongs to an earlier one.
        if run and (since is None or run.get("at", 0) >= since - FRESH_SLACK_S):
            out["handoff_run"] = {k: v for k, v in run.items() if k != "at"}
        return out

    def timeout():
        text = ep.read("stage-timeout.md")
        if text is None:
            return None
        return done("stage_timeout", "Un agente no terminó a tiempo", text,
                    artifact="stage-timeout.md")

    def spec_review():
        text = ep.read("spec-review.md")
        return done("spec_revise_cap", "La Vigía pidió demasiados cambios al spec",
                    summary(text) or first_line(text) or "La Vigía sigue pidiendo cambios al spec.",
                    why=voice.vigia_revise_cap(int(raw.get("spec_reviews") or 0)),
                    artifact="spec-review.md" if text is not None else None, reply=_REPLY_SPEC)

    def build():
        text = ep.read("build-missing.md")
        if text is not None:
            return done("build_missing", "La Cortadora terminó sin escribir su informe", text,
                        artifact="build-missing.md")
        rel, text = ep.latest("build.md")
        if text is None:
            return None
        first = first_line(text) or ""
        if first == "STATUS: BLOCKED":
            blocked = _section(text, "Blocked")
            return done("build_blocked", "La Cortadora está bloqueada",
                        blocked or summary(text) or first,
                        why=summary(text) if blocked and summary(text) != blocked else None,
                        artifact=rel)
        from . import next as nxt
        problems, open_items = [], []
        if first == "STATUS: DONE":
            spec = _read_text(job_dir / "spec.md") or ""
            try:
                problems, open_items = nxt.check_build(text, spec)
            except Exception:
                problems = []
        found = [*problems, *[f"Criterio sin cumplir: {item}" for item in open_items]]
        reason = "\n".join(f"- {item}" for item in found) if found else (
            "La primera línea debe ser STATUS: DONE o STATUS: BLOCKED; "
            f"encontré «{first[:80]}».")
        return done("build_malformed", "El informe de la Cortadora no cumple el formato", reason,
                    artifact=rel)

    def gate():
        rel, text = ep.latest("checks.md")
        if kind in ("config", "base", "env"):
            # the report that stopped the job says KIND: config|base; a newer round's report (a
            # PASS, or one copied later) must not hide it
            for n in ep.rounds:
                cand = ep.read(f"round-{n}/checks.md")
                if cand is not None and f"KIND: {kind}" in cand.splitlines()[:6]:
                    rel, text = f"round-{n}/checks.md", cand
                    break
        said = summary(text) or _str(failure.get("reason")) or first_line(text)
        if kind == "config":
            return done("gate_config", "El Filtro está mal configurado", said,
                        why=voice.gate_config_stopped(), artifact=rel, reply_ok=False,
                        reply=("Responder no aplica: la Cortadora no corrige la configuración. "
                               "Arréglala en el checkout principal y usa «Reintentar el Filtro»."),
                        actions=[_action(jid, "retry-gate")])
        if kind == "env":
            return done("gate_env", "El entorno impidió correr el Filtro", said,
                        why=voice.gate_env_stopped(), artifact=rel, reply_ok=False,
                        reply=("Responder no aplica: la Cortadora no arregla la máquina. "
                               "Revisa el entorno y usa «Reintentar el Filtro»."),
                        actions=[_action(jid, "retry-gate")])
        if kind == "base":
            return done("gate_base", "La base está en rojo", said,
                        why=voice.gate_base_stopped(_str(failure.get("reason")),
                                                    dict(raw, id=jid), integration_branch),
                        artifact=rel, reply_ok=False,
                        reply=("Responder no aplica: la base la arregla una persona en un PR "
                               "aparte. Después usa «Reintentar el Filtro»."),
                        actions=[_action(jid, "retry-gate")])
        if text is None:
            return None
        rounds = _int(raw.get("gate_rounds"))
        return done("rounds_exhausted", "Se acabaron las rondas", said,
                    why=voice.rounds_exhausted(rounds) if rounds else None, artifact=rel)

    def review():
        text = ep.read("review-missing.md")
        if text is not None:
            return done("review_missing", "Una revisora no escribió su revisión", text,
                        artifact="review-missing.md")
        for n in ep.rounds:
            names = sorted({m.group(1) for p in _md_files(job_dir / f"round-{n}")
                            if (m := _REVIEW_FILE.match(p.name))
                            and not m.group(1).endswith("-retry")})
            if not names:
                continue
            changes = None
            for lens in names:
                rel = f"round-{n}/review-{lens}.md"
                used = f"round-{n}/review-{lens}-retry.md"
                body = ep.read(used)
                if body is None:
                    used, body = rel, ep.read(rel)
                if body is None:
                    continue
                if not _review_form_ok(body):
                    return done("review_malformed", f"La revisión de {lens} no sigue el formato",
                                "La primera línea debe ser `VERDICT: PASS` o `VERDICT: CHANGES` "
                                "(esta con hallazgos y su prevención); encontré «"
                                f"{(first_line(body) or '')[:80]}».", artifact=used)
                if first_line(body) == "VERDICT: CHANGES" and changes is None:
                    changes = (used, body)
            from . import next as nxt
            serious = {}
            for lens in names:
                retry_rel = f"round-{n}/review-{lens}-retry.md"
                rel = retry_rel if ep.read(retry_rel) is not None else f"round-{n}/review-{lens}.md"
                if found := nxt._serious_findings(job_dir / rel):
                    serious[lens] = found
            for name in ("refute-retry.md", "refute.md"):
                body = ep.read(f"round-{n}/{name}")
                if body is not None:
                    if name == "refute-retry.md" and nxt._refute_outcome(
                            job_dir / f"round-{n}/{name}", serious) is None:
                        return done("refute_malformed", "El Refutador no siguió el formato",
                                    "La primera línea debe ser `REFUTE: UPHELD|REFUTED|PARTIAL` "
                                    f"con un veredicto por hallazgo; encontré «"
                                    f"{(first_line(body) or '')[:80]}».",
                                    artifact=f"round-{n}/{name}")
                    changes = (f"round-{n}/{name}", body)
                    break
            if changes:
                used, body = changes
                total, cap = _int(raw.get("total_rounds")), _int(raw.get("max_total_rounds"))
                human = machine.human_rounds(raw)
                theirs = (f", más {human} que abrieron tus respuestas" if human else "")
                spent = (f"Las revisiones siguen pidiendo cambios y la espina ya no abre otra "
                         f"ronda ({max(total - human, 0)} de {cap} rondas totales{theirs})."
                         if total is not None and cap is not None else None)
                return done("rounds_exhausted", "Se acabaron las rondas",
                            summary(body) or first_line(body), why=spent, artifact=used)
            return None
        return None

    def approve():
        decision = ep.read("decision.md")
        if decision is not None and verdict(decision) == "ESCALATE":
            ask = _section(decision, "Question")
            why = _section(decision, "Why")
            head = summary(decision)
            return done("reina_escalates", "La Reina necesita una decisión",
                        ask or head or first_line(decision),
                        why="\n\n".join(p for p in ((head if ask else None), why) if p) or None,
                        artifact="decision.md", short=head or (first_line(ask) if ask else None))
        if decision is not None and verdict(decision) != "APPROVE":
            return done("reina_declined", "La Reina no aprobó el cambio",
                        summary(decision) or first_line(decision),
                        why=("La Reina no aprobó ni escaló: el flujo deja el job en tus manos. "
                             "Lee el detalle y responde para que la Cortadora lo retome, o "
                             "rechaza el job."),
                        artifact="decision.md", short=summary(decision) or None)
        found = []
        for name, token, cause, title in (
                ("merge.md", "MERGE: FAIL", "merge_failed", "El merge falló"),
                ("handoff.md", "HANDOFF: FAIL", "handoff_failed", "La entrega al PR falló")):
            text = ep.read(name)
            if text is not None and first_line(text) == token:
                found.append((ep.mtime(name) or 0, name, text, cause, title))
        if not found:
            return None
        by_name = {item[1]: item for item in found}
        # `atta handoff` writes handoff.md and then _escalate writes merge.md right after it:
        # a merge.md within a hair of a handoff.md is the same failure, not a merge one.
        if "handoff.md" in by_name and ("merge.md" not in by_name or
                                        by_name["merge.md"][0] - by_name["handoff.md"][0]
                                        <= FRESH_SLACK_S):
            _, name, text, cause, title = by_name["handoff.md"]
        else:
            _, name, text, cause, title = max(found)
        sha, reason = _handoff_recovery(raw, job_dir)
        actions = []
        if sha:
            actions.append(_action(jid, "retry-handoff"))
        elif cause == "handoff_failed":
            actions.append(_action(jid, "retry-handoff", False, reason))
        retry = any(a["id"] == "retry-handoff" and a["available"] for a in actions)
        return done(cause, title, summary(text) or first_line(text), artifact=name,
                    why=None if retry else _WHY_NO_RETRY,
                    reply=_REPLY_DELIVERY + (_REPLY_DELIVERY_RETRY if retry else ""),
                    actions=actions)

    resolvers = {"spec-review": [spec_review], "build": [build], "gate": [gate],
                 "review": [review], "approve": [approve], "merging": [approve],
                 "awaiting-merge": [approve]}
    order = resolvers.get(origin) or [gate, review, build, approve]
    for resolver in [timeout, *order]:
        found = resolver()
        if found:
            return found
    return done("unknown", "La colonia necesita una decisión",
                "No encontré el motivo en los artefactos de este job; abre el detalle y decide "
                "cómo seguir.")


def _gate_failure(raw: dict) -> dict | None:
    failure = raw.get("gate_failure")
    if not isinstance(failure, dict) or not _str(failure.get("kind")):
        return None
    return {"kind": failure["kind"], "reason": _str(failure.get("reason"))}


def _env_reports(root_md: dict[str, Path]) -> list[str]:
    """One warning per `env-*.md`: an agent's report of a broken environment (unhobbling S3),
    with its first non-blank line cut to ENV_REPORT_CHARS."""
    out = []
    for name in sorted(n for n in root_md if n.lower().startswith("env-")):
        line = next((ln.strip() for ln in (_read_text(root_md[name]) or "").splitlines()
                     if ln.strip()), "(vacío)")
        if len(line) > ENV_REPORT_CHARS:
            line = line[:ENV_REPORT_CHARS - 1] + "…"
        out.append(f"Reporte del entorno ({name}): {line}")
    return out


def build_job(jid: str, job_dir: Path, raw: dict, now: datetime, cfg: dict | None = None) -> dict:
    stage = _str(raw.get("stage")) or "intake"
    intake = raw.get("intake") if isinstance(raw.get("intake"), dict) else {}
    warnings: list[str] = []
    root_md = {p.name: p for p in _md_files(job_dir, warnings)}
    intake_text = _read_text(root_md["intake.md"]) if "intake.md" in root_md else None
    decision_text = _read_text(root_md["decision.md"]) if "decision.md" in root_md else None
    rounds = read_rounds(job_dir, warnings)
    events, event_warnings = read_events(job_dir)
    warnings += event_warnings
    warnings += _env_reports(root_md)
    models = [{"stage": e.get("from"), "model": e["model"], "tier": _str(e.get("tier"))}
              for e in events if _str(e.get("model"))]
    tiers = [e["tier"] for e in events if _str(e.get("tier"))]
    # Where a job that now waits on a person came from (the view puts it in that stage's lane).
    entered = [_str(e.get("from")) for e in events if e.get("to") == stage and _str(e.get("from"))]
    decision = verdict(decision_text)
    cost = _number(raw.get("cost_usd"))
    surfaces = intake.get("surfaces")
    job = {
        "id": jid,
        "issue": _int(raw.get("issue")),
        "title": _str(raw.get("title")) or jid,
        "pr": _int(raw.get("pr")),
        "pr_url": _pr_url(raw.get("pr_url")),
        "issue_url": _pr_url(raw.get("issue_url")),
        "author": _str(raw.get("author")) or None,
        "branch": _str(raw.get("branch")),
        "stage": stage,
        "stage_since": _str(raw.get("stage_since")),
        "from_stage": entered[-1] if entered else None,
        "started": _str(raw.get("started")),
        "ended": _str(raw.get("ended")),
        "column": COLUMNS.get(stage, "intake"),
        "state": _state(stage, rounds),
        "risk": _str(intake.get("risk")),
        "surfaces": [s for s in surfaces if isinstance(s, str)] if isinstance(surfaces, list) else [],
        "intake_decision": _str(intake.get("decision")) or verdict(intake_text),
        "decision": decision,
        "human_reason": None,
        "human": None,
        "gate_failure": _gate_failure(raw),
        "counters": {k: _int(raw.get(k)) for k in ("review_rounds", "gate_rounds",
                                                   "sync_attempts", "total_rounds",
                                                   "max_total_rounds")}
                    | {"human_rounds": machine.human_rounds(raw)},
        "escalated_from": _str(raw.get(machine.ESCALATED_FROM)),
        # S1: `APPROVE` as the reply goes to approve (not build) only for this job; the reply
        # box shows the hint (feedback.APPROVE_HINT, in the payload) only when it is true.
        "approvable": stage == "needs-human" and machine.human_approvable(raw),
        "human_round": machine.human_round({"stage": "needs-human", **raw}, "build"),
        "round": rounds[-1]["n"] if rounds else 0,
        "rounds": rounds,
        "latest": rounds[-1] if rounds else None,
        "durations": durations(events),
        "blocked": blocked(events),
        "elapsed_s": _elapsed(raw, now),
        "cost_usd": cost,
        "tier": tiers[-1] if tiers else None,
        "models": models,
        "warnings": warnings,
    }
    if job["author"] and raw.get("author_is_bot") is True:
        job["author_is_bot"] = True
    if stage == "needs-human":
        branch = (cfg or {}).get("integration_branch")
        job["human"] = build_human(jid, job_dir, raw, events,
                                   branch if isinstance(branch, str) and branch else "develop")
        job["human_reason"] = job["human"].pop("_reason", None) or job["human"]["title"]
    found = stall.check(raw, cfg or {}, now)  # A1 (S7): only a stalled job gets the key
    if found:
        job["stall"] = dict(found, message=stall.message(found))
    return job


def _job_dir(root: Path, jid: str) -> Path | None:
    """The job directory for a sanitized id, or None when it is not a job."""
    try:
        jid = sanitize_id(jid)
    except InvalidId:
        return None
    directory = Path(root) / jid
    if not _entry_ok(directory, jid, is_dir=True):
        return None
    if not _entry_ok(directory / "job.json", f"{jid}/job.json", is_dir=False):
        return None
    return directory


def collect(root: Path, now: datetime, cfg: dict | None = None) -> tuple[list[dict], list[str]]:
    jobs, warnings = [], []
    try:
        children = sorted(p for p in Path(root).iterdir() if p.is_dir())
    except OSError:
        return jobs, warnings
    for child in children:
        if not (child / "job.json").is_file():
            continue
        try:
            jid = sanitize_id(child.name)
        except InvalidId:
            warnings.append(f"Carpeta ignorada: «{child.name}» no es un id de job válido.")
            continue
        if not _entry_ok(child, jid, warnings, is_dir=True):
            continue
        if not _entry_ok(child / "job.json", f"{jid}/job.json", warnings, is_dir=False):
            continue
        try:
            raw = json.loads((child / "job.json").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            warnings.append(f"Job ignorado: no pude leer {jid}/job.json.")
            continue
        if not isinstance(raw, dict):
            warnings.append(f"Job ignorado: {jid}/job.json no es un objeto.")
            continue
        jobs.append(build_job(jid, child, raw, now, cfg))
    jobs.sort(key=lambda j: (j["issue"] is None, j["issue"] or 0, j["id"]))
    return jobs, warnings


def stats(jobs: list[dict]) -> dict:
    merged = sum(1 for j in jobs if j["stage"] == "merged")
    closed = sum(1 for j in jobs if j["stage"] in ("merged", "rejected"))
    # S3: a job the conductor stopped waits for a person too («Te necesitan»).
    human = sum(1 for j in jobs if j["stage"] in WAITING_YOU
                or (j["stage"] not in ("merged", "rejected")
                    and (j.get("conductor_note") or {}).get("kind") == "stopped"))
    costs = [j["cost_usd"] for j in jobs if j["cost_usd"] is not None]
    p50 = {}
    for stage in P50_STAGES:
        values = [j["durations"][stage] for j in jobs if stage in j["durations"]]
        if values:
            p50[stage] = _clean(statistics.median(values))
    # S3: «bloqueado» is its own figure: p50 of the BLOCKED-BY wait among the jobs that waited.
    waits = {}
    for stage in P50_STAGES:
        values = [j["blocked"][stage] for j in jobs if stage in j.get("blocked", {})]
        if values:
            waits[stage] = _clean(statistics.median(values))
    return {
        "active": len(jobs) - closed - human,
        "needs_human": human,
        "merged": merged,
        "closed": closed,
        "merge_rate": round(100 * merged / closed) if closed else None,
        "cost_usd": round(sum(costs), 6) if costs else None,
        "p50": p50,
        "blocked": waits,
    }


def _config(path: str | Path | None = None) -> dict:
    """Display-only reads of atta/config.json; the spine validates it elsewhere."""
    try:
        cfg = json.loads(Path(path or CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def conductor(root: Path) -> dict:
    """State of `atta work` for the banner, decided like `atta work --status` (S7): running only
    when status.json says so AND another process holds the conductor lock (work._lock_held, a
    non-blocking probe that never creates the lock file). Read-only; a missing or unreadable
    status file is a stopped conductor."""
    wdir = work.work_dir(root)
    status = work._read_json(wdir / work.STATUS_FILE) or {}
    running = bool(status.get("running") and work._lock_held(wdir))
    last = status.get("last_pass_at")
    pid = status.get("pid")
    out = {
        "state": "stopped",
        "last_pass_at": last if isinstance(last, str) else None,
    }
    if running:
        out["state"] = "paused" if (wdir / work.PAUSE_FILE).exists() else "running"
        if isinstance(pid, int) and not isinstance(pid, bool):
            out["pid"] = pid
    return out


NOTE_MAX = 600   # a conductor note is display text: bounded, never trusted as long


def _note_text(value) -> str | None:
    return value.strip()[:NOTE_MAX] if isinstance(value, str) and value.strip() else None


def conductor_notes(root: Path) -> dict[str, dict]:
    """U7: per job, why the conductor stopped it or the last guard warning, from status.json
    (same safe, read-only reading as `conductor`). A stopped job wins over a guard warning.
    {job: {"kind": "stopped"|"guard", "text", "at"}}; jobs with neither are absent."""
    status = work._read_json(work.work_dir(root) / work.STATUS_FILE) or {}
    notes: dict[str, dict] = {}
    guard = status.get("guard")
    for jid, items in (guard.items() if isinstance(guard, dict) else ()):
        last = items[-1] if isinstance(items, list) and items else None
        text = _note_text(last.get("text")) if isinstance(last, dict) else None
        if text:
            at = last.get("at")
            agent = _note_text(last.get("agent"))
            notes[jid] = {"kind": "guard", "text": text, "at": at if isinstance(at, str) else None}
            if agent:
                notes[jid]["agent"] = agent
    stopped = status.get("stopped")
    for jid, item in (stopped.items() if isinstance(stopped, dict) else ()):
        text = _note_text(item.get("text")) if isinstance(item, dict) else None
        if text:
            at = item.get("at")
            notes[jid] = {"kind": "stopped", "text": text, "at": at if isinstance(at, str) else None}
            if isinstance(item.get("stage"), str):
                notes[jid]["stage"] = item["stage"]
    return notes


def waiting_notes(root: Path, cfg: dict | None = None,
                  project_root: Path | None = None) -> dict[str, dict]:
    """C3 (S6): per job in build that waits now, who for: {job: {"reason", "blockers"}} with the
    same verdicts as `atta next` (BLOCKED-BY first, then the FILES: overlap unless
    `scope.overlap` is warn or off). Read-only and fail-open: an unreadable job or spec is skipped.
    The board never asks GitHub, so a BLOCKED-BY blocker with no job counts as resolved (it may be
    a closed issue, which `atta next` lets through): only waits that are certain are shown.
    `project_root` (default: two levels above the jobs folder) holds the `.worktrees/` folders."""
    raws = []
    try:
        folders = sorted(p for p in Path(root).iterdir() if p.is_dir())
    except OSError:
        return {}
    for folder in folders:
        try:
            data = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("id"), str) and \
                isinstance(data.get("stage"), str):
            raws.append(data)
    scope_cfg = (cfg or {}).get("scope")
    mode = scope_cfg.get("overlap", "wait") if isinstance(scope_cfg, dict) else "wait"
    out: dict[str, dict] = {}
    held = {}
    if mode == "wait":
        try:
            held = overlap.verdicts(Path(root), raws, project_root or Path(root).parent.parent)
        except Exception:  # display only: never break the board
            held = {}
    index = deps.by_issue([j for j in raws if isinstance(j.get("issue"), int)])
    no_job = lambda number: number not in index  # noqa: E731 — see the docstring
    for job in raws:
        if job["stage"] != "build":
            continue
        verdict = deps.check(job, index, no_job) if isinstance(job.get("issue"), int) else None
        if verdict is None:
            verdict = held.get(job["id"])
        if verdict is not None:
            out[job["id"]] = {"reason": verdict["reason"], "blockers": list(verdict["blockers"])}
    return out


def jobs_payload(root: Path, now: datetime, config_file: str | Path | None = None,
                 project_root: Path | None = None) -> dict:
    cfg = _config(config_file)
    jobs, warnings = collect(root, now, cfg)
    notes = conductor_notes(root)
    for job in jobs:
        note = notes.get(job["id"])
        if note is None:
            continue
        # S3: a stop belongs to the stage it happened in: once the job moved (a person acted, or
        # the conductor has not yet noticed) it no longer waits for anyone.
        if note["kind"] == "stopped" and note.get("stage", job["stage"]) != job["stage"]:
            continue
        job["conductor_note"] = note
    waits = waiting_notes(root, cfg, project_root)
    for job in jobs:
        if job["id"] in waits:
            job["waiting"] = waits[job["id"]]
    branch = cfg.get("integration_branch")
    max_rounds = _int(cfg.get("max_rounds"))
    return {
        "generated": to_iso(now),
        "integration_branch": branch if isinstance(branch, str) and branch else "develop",
        "max_rounds": max_rounds if max_rounds and max_rounds > 0 else 3,
        "approve_hint": feedback.APPROVE_HINT,
        "jobs": jobs,
        "stats": stats(jobs),
        "conductor": conductor(root),
        "warnings": warnings,
    }


class _Unhealthy(Exception):
    """A registered project that cannot be shown; the message is the user-facing reason."""


def machine_payload(now: datetime) -> dict:
    """The unified board's /api/jobs: every project of watch.json, re-read on each call so a
    project added or removed shows up without a restart. Each job carries its "project"; a
    project that cannot be read is listed with ok=false and an error, and never hides the rest."""
    warnings: list[str] = []
    try:
        entries = registry.load()["projects"]
    except registry.RegistryError as exc:
        entries = []
        warnings.append(str(exc))
    jobs: list[dict] = []
    projects: list[dict] = []
    for entry in entries:
        name, root = entry["name"], Path(entry["path"])
        item = {"name": name, "path": str(root), "ok": True, "error": None, "conductor": None}
        projects.append(item)
        try:
            if not root.is_dir():
                raise _Unhealthy("La carpeta del proyecto no existe.")
            if not (root / project.PROJECT_SUBDIR).is_dir():
                raise _Unhealthy("La carpeta no es un proyecto de Atta: falta atta/.")
            cfg_file = project.config_path(root)
            if cfg_file.exists():
                try:
                    ok_cfg = isinstance(json.loads(cfg_file.read_text(encoding="utf-8-sig")), dict)
                except (OSError, ValueError):
                    ok_cfg = False
                if not ok_cfg:
                    raise _Unhealthy("atta/config.json no es JSON válido.")
            payload = jobs_payload(project.jobs_dir(root), now, project.config_path(root), root)
        except Exception as exc:  # one broken project must never break the others
            detail = (exc.args[0] if isinstance(exc, _Unhealthy)
                      else f"No pude leer el proyecto ({type(exc).__name__}).")
            item.update(ok=False, error=detail)
            continue
        # Each project has its own integration branch, round limit and figures; the UI picks
        # them by the job's "project" (there is no single answer for the whole machine).
        item.update(conductor=payload["conductor"], stats=payload["stats"],
                    integration_branch=payload["integration_branch"],
                    max_rounds=payload["max_rounds"])
        for job in payload["jobs"]:
            job["project"] = name
            jobs.append(job)
        warnings.extend(f"[{name}] {w}" for w in payload["warnings"])
    return {
        "generated": to_iso(now),
        "approve_hint": feedback.APPROVE_HINT,
        "jobs": jobs,
        "stats": stats(jobs),
        "projects": projects,
        "warnings": warnings,
    }


JOBS_BUDGET_S = 4.0   # S3: how long /api/jobs waits for the payload before answering from cache


class _PayloadCache:
    """S3: the last good /api/jobs payload and the computation in flight. A request waits at most
    JOBS_BUDGET_S for the payload; on a timeout (a slow disk, gh or git under load) it gets the
    last good one, marked `stale` with its age, or a «sin datos» one when there is none. The slow
    computation keeps running in its own thread (one at a time) and refreshes the cache when it
    ends, so the next request is fresh again."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.value: dict | None = None
        self.at = 0.0
        self.running: tuple[threading.Event, list] | None = None

    def _start(self, compute: Callable[[], dict]) -> tuple[threading.Event, list]:
        with self.lock:
            if self.running is not None and not self.running[0].is_set():
                return self.running
            done, box = threading.Event(), []

            def work_() -> None:
                try:
                    payload = compute()
                    with self.lock:
                        self.value, self.at = payload, time.monotonic()
                    box.append(payload)
                except Exception as exc:  # the board answers; the reason goes in a warning
                    box.append(exc)
                finally:
                    done.set()
            self.running = (done, box)
            threading.Thread(target=work_, daemon=True, name="atta-board-jobs").start()
            return self.running

    def get(self, compute: Callable[[], dict], now: datetime, machine: bool = False) -> dict:
        done, box = self._start(compute)
        if done.wait(JOBS_BUDGET_S) and box and isinstance(box[0], dict):
            return dict(box[0], stale=False, age_s=0)
        failure = box[0] if done.is_set() and box and isinstance(box[0], Exception) else None
        with self.lock:
            value, at = self.value, self.at
        if value is not None:
            out = dict(value, stale=True, age_s=round(time.monotonic() - at, 1))
            if failure is not None:  # A7: the cache hides the error; say it (never mutate the cache)
                out["warnings"] = [*value.get("warnings", []),
                                   f"La lectura de los jobs falló ({type(failure).__name__}: "
                                   f"{failure}); muestro el último resultado bueno."]
            return out
        if failure is not None:
            reason = f"La lectura de los jobs falló ({type(failure).__name__}: {failure})"
        else:
            reason = "La lectura de los jobs tarda demasiado"
        out = {"generated": to_iso(now), "approve_hint": feedback.APPROVE_HINT, "jobs": [],
               "stats": stats([]), "stale": True, "age_s": None,
               "warnings": [f"{reason}: sin datos todavía; reintento en la próxima vuelta."]}
        if machine:
            out["projects"] = []
        else:  # the project-mode shape of jobs_payload, with neutral values (no "projects" key)
            out.update(integration_branch="develop", max_rounds=3,
                       conductor={"state": "stopped", "last_pass_at": None})
        return out


def files_payload(job_dir: Path) -> dict:
    files, warnings = [], []
    for rel in list_artifacts(job_dir, warnings):
        text = _read_text(job_dir / rel)
        files.append({"path": rel, "first_line": first_line(text), "summary": summary(text)})
    return {"job": job_dir.name, "files": files, "warnings": warnings}


def resolve_artifact(job_dir: Path, requested: str) -> Path | None:
    """The artifact for `requested` only if it is one of the listed .md files of this job."""
    if requested not in list_artifacts(job_dir):
        return None
    path = job_dir / requested
    # Checked again right before opening: still a regular, single-link file of its own dir.
    return path if _entry_ok(path, requested, is_dir=False) else None


# --- HTTP --------------------------------------------------------------------

def static_files(directory: Path = STATIC_DIR) -> dict[str, Path]:
    try:
        return {p.name: p for p in directory.iterdir()
                if p.is_file() and p.suffix in CONTENT_TYPES and not p.name.startswith(".")}
    except OSError:
        return {}


def is_loopback(host: str) -> bool:
    """`localhost`, any 127.0.0.0/8 address or ::1 (bracketed or not)."""
    if not isinstance(host, str) or not host:
        return False
    if host.lower() == "localhost":
        return True
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_names(host: str) -> frozenset:
    """Host header names accepted by a server listening on `host`."""
    own = f"[{host.lower()}]" if ":" in host else host.lower()
    return LOOPBACK_NAMES | {own}


# --- the reply ---------------------------------------------------------------

def _reply_text(raw: bytes):
    """The `text` of a reply body, or a one-item tuple (Spanish error) when it is not valid."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return ("El cuerpo no es JSON UTF-8 válido.",)
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        return ("Escribe una respuesta: el texto no puede estar vacío.",)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return ("El texto no es UTF-8 válido.",)
    if github.is_atta(text):
        return ("El texto no puede incluir la marca interna de Atta.",)
    return text


def _gh_error(exc: Exception) -> str:
    detail = " ".join(str(exc).split())[:MAX_ERROR_CHARS]
    return f"No pude hablar con GitHub: {detail}"


def reply_to_job(jobs: JobStore, jid: str, text: str, *,
                 cwd: Path | None = None) -> tuple[int, object]:
    """Act on a person's answer by the job's stage, read now. (200, payload) or (status, message).

    needs-human: the same steps as `atta feedback` (feedback.write_next under the job lock, then
    machine.advance), rolling the file back when the advance fails. needs-info: a plain comment
    on the issue through gh, run outside any lock and never signed as Atta.
    """
    try:
        stage = jobs.load(jid).get("stage")
    except StoreError:
        return 404, "No existe ese job."
    if stage == "needs-human":
        return _reply_needs_human(jobs, jid, text)
    if stage == "needs-info":
        return _reply_needs_info(jobs, jid, text, cwd)
    return 409, (f"El job no espera una respuesta tuya (etapa {stage}): solo needs-human "
                 "y needs-info.")


def _reply_needs_human(jobs: JobStore, jid: str, text: str) -> tuple[int, object]:
    try:
        path, _, new = feedback.submit(jobs, jid, text, feedback.LOOKUP)  # same path as `atta feedback`
    except feedback.NotWaiting:
        return 409, "El job ya no espera una respuesta tuya: recarga la página."
    except LockTimeout:
        return 409, "El job está ocupado por otro proceso: intenta de nuevo en un momento."
    except (machine.Refused, StoreError):
        return 409, "El job no pudo volver a build: recarga la página."
    return 200, {"ok": True, "file": path.name, "stage": new["stage"]}


def _reply_needs_info(jobs: JobStore, jid: str, text: str,
                      cwd: Path | None = None) -> tuple[int, object]:
    job = jobs.load(jid)
    number = _int(job.get("issue"))
    if number is None or number < 1:
        return 409, "El job no tiene un issue de GitHub donde publicar la respuesta."
    expected_url = _pr_url(job.get("issue_url"))
    if not expected_url:
        # gh resolves the repository from the server's directory: without the job's own issue
        # URL there is no way to check the comment lands on the right repository.
        return 409, ("El job no tiene la URL de su issue: responde directamente en GitHub y "
                     "luego corre atta refresh.")
    # Machine mode: gh runs in the project's own checkout, so it picks that project's repository.
    kw = {} if cwd is None else {"cwd": cwd}
    try:
        operator = github.operator(**kw)
        data = github.view_issue(number, **kw)
        # gh resolves the repository from the server's directory: never post to another one.
        if data.get("url") != expected_url:
            return 502, "El issue de GitHub que ve gh no es el del job: no publiqué nada."
        author = github.login_of(data.get("author"))
        github.comment("issue", number, text, **kw)
    except github.GhError as exc:
        return 502, _gh_error(exc)
    if author and operator and author.lower() == operator.lower():
        return 200, {"ok": True, "issue": number, "stage": "needs-info"}
    return 200, {"ok": True, "issue": number, "stage": "needs-info", "note": (
        "Publiqué tu comentario, pero la Exploradora espera la respuesta de quien abrió el "
        "issue: no la toma hasta que esa persona conteste.")}


# --- the buttons of a needs-human job (T7, S9) -------------------------------------------------

def run_handoff(project_root: Path, jobs_dir: Path, jid: str,
                timeout: float = HANDOFF_TIMEOUT_S) -> tuple[bool, str]:
    """Run `atta handoff <jid>` in a child process of the project; (ok, last output lines)."""
    code = "import sys; from atta.spine.cli import main; sys.exit(main(sys.argv[1:]))"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(ATTA_DIR.parent), *([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])])
    argv = [sys.executable, "-c", code, "--project", str(project_root), "--jobs-dir",
            str(jobs_dir), "handoff", jid]
    try:
        proc = subprocess.run(argv, cwd=str(project_root), env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"atta handoff no terminó en {int(timeout)} s y lo detuve."
    except OSError as exc:
        return False, f"No pude correr atta handoff: {exc.strerror or exc}."
    lines = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
    return proc.returncode == 0, " ".join(" ".join(lines[-3:]).split())[:MAX_ERROR_CHARS]


def _start_handoff(job_dir: Path, jid: str, runner: Callable, project_root: Path,
                   jobs_dir: Path) -> bool:
    """Start the background `atta handoff`; False when one already runs for this job."""
    key = _run_key(job_dir)
    with _HANDOFF_LOCK:
        if _HANDOFF_RUNS.get(key, {}).get("state") == "running":
            return False
        _HANDOFF_RUNS[key] = {"at": time.time(), "state": "running",
                              "message": "La entrega está en marcha."}

    def work_() -> None:
        try:
            ok, message = runner(project_root, jobs_dir, jid)
        except Exception as exc:  # the thread must always leave a final state
            ok, message = False, f"La entrega falló: {type(exc).__name__}."
        with _HANDOFF_LOCK:
            _HANDOFF_RUNS[key] = {"at": time.time(), "state": "ok" if ok else "failed",
                                  "message": message or ("La entrega terminó." if ok else
                                                         "La entrega falló sin mensaje.")}

    threading.Thread(target=work_, name=f"handoff-{jid}", daemon=True).start()
    return True


def _next_pass_hint(jobs_dir: Path, jid: str) -> str:
    state = conductor(jobs_dir)["state"]
    if state == "running":
        return "El Filtro vuelve a correr en la próxima vuelta del conductor."
    if state == "paused":
        return ("El Filtro vuelve a correr cuando reanudes el conductor (atta work --resume) "
                f"o corras `atta next {jid}`.")
    return ("El conductor está detenido: el Filtro corre cuando lo arranques (atta work) o "
            f"corras `atta next {jid}`.")


def _own_root(root, jobs_dir) -> Path | None:
    """The project root for the journal hook (J3), only when `jobs_dir` is that project's own
    `atta/jobs`: a board that serves another jobs folder must not write or comment for it."""
    if root is None or not same_dir(jobs_dir, project.jobs_dir(root)):
        return None
    return Path(root)


def act_on_job(jobs: JobStore, jobs_dir: Path, jid: str, action: str, *,
               project_root: Path | None = None,
               runner: Callable = run_handoff) -> tuple[int, object]:
    """Run one button of a needs-human job. (200|202, payload) or (status, message).

    Every action re-reads the stage under the job lock (`expect_from`), so a job that moved is a
    409 and nothing is written. reject and retry-gate are plain `machine.advance` calls (the same
    event `atta advance` writes); the Filtro itself never runs inside the HTTP handler.
    """
    try:
        job = jobs.load(jid)
    except StoreError:
        return 404, "No existe ese job."
    if job.get("stage") != "needs-human":
        return 409, f"El job ya no está en needs-human (etapa {job.get('stage')}): recarga la página."
    try:
        if action == "reject":
            machine.advance(jobs, jid, "rejected", expect_from="needs-human")
            return 200, {"ok": True, "stage": "rejected",
                         "message": "Job rechazado: queda cerrado en rejected."}
        if action == "retry-gate":
            if not machine.gate_retryable(job):
                return 409, ("El Filtro no se detuvo por configuración ni por una base en rojo: "
                             "no hay nada que reintentar. Responde al job o recházalo.")
            machine.advance(jobs, jid, "gate", expect_from="needs-human")
            return 200, {"ok": True, "stage": "gate", "message": _next_pass_hint(jobs_dir, jid)}
        if action == "retry-handoff":
            job_dir = jobs.job_dir(jid)
            sha, reason = _handoff_recovery(job, job_dir)
            if not sha:
                return 409, reason or "La entrega no se puede retomar."
            if project_root is None:
                return 409, ("El tablero no sabe en qué proyecto correr la entrega: córrela tú "
                             f"con `atta handoff {jid}`.")
            if not _start_handoff(job_dir, jid, runner, Path(project_root), jobs_dir):
                return 409, "La entrega de este job ya está en marcha."
            return 202, {"ok": True, "stage": "needs-human", "message": (
                f"Corro `atta handoff {jid}` en segundo plano; el job pasa a awaiting-merge si "
                "sale bien. Recarga en un momento.")}
    except LockTimeout:
        return 409, "El job está ocupado por otro proceso: intenta de nuevo en un momento."
    except (machine.Refused, StoreError):
        return 409, "El job ya no está en needs-human: recarga la página."
    return 404, "No existe esa acción."


class BoardHandler(BaseHTTPRequestHandler):
    server_version = "AttaBoard"
    sys_version = ""
    # A connection that never sends its headers is closed instead of holding a thread.
    timeout = REQUEST_TIMEOUT_S

    # Set by make_server.
    jobs_dir: Path = DEFAULT_JOBS_DIR
    config_file: Path | None = None
    static: dict = {}
    now: Callable[[], datetime] = staticmethod(utcnow)
    quiet = False
    check_host = True
    host_names = LOOPBACK_NAMES
    token = ""
    project_root: Path | None = None
    scope: tuple | None = None   # set per write request by _checked_post
    handoff_runner: Callable = staticmethod(run_handoff)
    machine = False   # --machine: serve every project of the registry

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        if not self.quiet:
            sys.stderr.write(f"hormiguero: {self.address_string()} {format % args}\n")

    # --- responses ---

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str, extra: dict | None = None) -> None:
        body = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra)

    # --- routing ---

    def _host_ok(self) -> bool:
        if not self.check_host:
            return True
        values = self.headers.get_all("Host") or []
        if len(values) != 1:
            return False
        match = _HOST.match(values[0])
        return bool(match) and match.group(1).lower() in self.host_names

    def do_GET(self):  # noqa: N802 - stdlib naming
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # never leak a traceback to the client
            self.log_message("error interno en %s", self.command)
            self._error(500, "Error interno del hormiguero.")

    do_HEAD = do_GET

    def _refuse_write(self):
        self._error(405, "El hormiguero solo acepta responder a un job que espera a una persona.",
                    {"Allow": "GET, HEAD"})

    do_PUT = do_DELETE = do_PATCH = _refuse_write

    def do_POST(self):  # noqa: N802 - stdlib naming
        path = urlsplit(self.path).path
        reply, action = _ROUTE_REPLY.match(path), _ROUTE_ACTION.match(path)
        if reply is None and action is None:
            self._refuse_write()
            return
        try:
            if reply:
                self._reply(reply.group(1))
            else:
                self._action(action.group(1), action.group(2))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:  # never leak a traceback (or the token) to the client
            self.log_message("error interno en %s", self.command)
            self._error(500, "Error interno del hormiguero.")

    # --- the one write: POST /api/jobs/<id>/reply ---

    def _length(self) -> int | None:
        values = self.headers.get_all("Content-Length") or []
        if len(values) == 1 and values[0].isascii() and values[0].isdigit():
            return int(values[0])
        return None

    def _drain(self) -> None:
        """Read (a bounded part of) the unread body so an early refusal is not a connection reset."""
        length = self._length()
        if not length:
            return
        try:
            self.rfile.read(min(length, 2 * MAX_REPLY_BYTES))
        except OSError:
            pass

    def _refuse_reply(self, status: int, message: str) -> None:
        self._drain()
        self._error(status, message)

    def _same_origin(self, host: str) -> bool:
        """`Origin` is the one origin this server is reached at: http://<validated Host>."""
        origins = self.headers.get_all("Origin") or []
        if len(origins) != 1 or origins[0].lower() != f"http://{host}".lower():
            return False
        site = self.headers.get_all("Sec-Fetch-Site")
        return site is None or (len(site) == 1 and site[0].strip().lower() == "same-origin")

    def _token_ok(self) -> bool:
        values = self.headers.get_all(TOKEN_HEADER) or []
        if len(values) != 1 or not self.token:
            return False
        return hmac.compare_digest(values[0].encode("utf-8"), self.token.encode("utf-8"))

    def _scope(self, query: str):
        """(project root, jobs dir, config file) the request is about, or None.

        Single-project mode: the server's own project, and a `project` parameter is refused
        (never silently act on another project). Machine mode: the registry project named by
        `?project=`, looked up now; missing, repeated or unknown is None."""
        values = parse_qs(query, keep_blank_values=True).get("project")
        if not self.machine:
            return None if values is not None else (self.project_root, self.jobs_dir,
                                                    self.config_file)
        if values is None or len(values) != 1:
            return None
        try:
            entries = registry.load()["projects"]
        except registry.RegistryError:
            return None
        for entry in entries:
            if entry["name"] == values[0]:
                root = Path(entry["path"])
                return root, project.jobs_dir(root), project.config_path(root)
        return None

    def _checked_post(self, jid: str, denied: str):
        """The guards every write shares (reply and the three buttons): loopback listener, Host,
        exact same-origin Origin, token, JSON content type, bounded body, an existing job.
        Returns (job_dir, raw body) or None after answering the refusal."""
        if not self.check_host:
            self._refuse_reply(403, denied)
            return None
        if not self._host_ok():
            self._refuse_reply(400, "Host no permitido.")
            return None
        if not self._same_origin(self.headers["Host"]):
            self._refuse_reply(403, "Origen no permitido.")
            return None
        if not self._token_ok():
            self._refuse_reply(403, "Falta el token del hormiguero: recarga la página.")
            return None
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json" or len(self.headers.get_all("Content-Type") or []) != 1:
            self._refuse_reply(415, "El cuerpo debe ser application/json.")
            return None
        length = self._length()
        if length is None or "Transfer-Encoding" in self.headers:
            self._refuse_reply(400, "Falta un Content-Length válido.")
            return None
        if length > MAX_REPLY_BYTES:
            self._refuse_reply(413, "La respuesta es demasiado larga (máximo 64 KiB).")
            return None
        scope = self._scope(urlsplit(self.path).query)
        if scope is None:
            self._refuse_reply(404, "No existe ese proyecto." if self.machine
                               else "No existe ese job.")
            return None
        job_dir = _job_dir(scope[1], jid)
        if job_dir is None:
            self._refuse_reply(404, "No existe ese job.")
            return None
        self.scope = scope
        return job_dir, self.rfile.read(length)

    def _reply(self, jid: str) -> None:
        checked = self._checked_post(jid, "Responder solo está disponible cuando el hormiguero "
                                          "escucha en esta máquina.")
        if checked is None:
            return
        job_dir, raw = checked
        text = _reply_text(raw)
        if isinstance(text, tuple):
            self._error(400, text[0])
            return
        root, jobs_dir, _ = self.scope
        # The project's own GitHub account for every gh call of the answer, in both modes.
        with github.project_scope(root):
            status, payload = reply_to_job(JobStore(jobs_dir), job_dir.name, text,
                                           cwd=root if self.machine else None)
        if status == 200:
            self._json(200, payload)
        else:
            self._error(status, payload)

    def _action(self, jid: str, action: str) -> None:
        checked = self._checked_post(jid, "Las acciones solo están disponibles cuando el "
                                          "hormiguero escucha en esta máquina.")
        if checked is None:
            return
        job_dir, raw = checked
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            data = None
        if not isinstance(data, dict) or data.get("confirm") is not True:
            self._error(400, "Falta la confirmación: el cuerpo debe ser {\"confirm\": true}.")
            return
        root, jobs_dir, _ = self.scope
        status, payload = act_on_job(JobStore(jobs_dir, project_root=_own_root(root, jobs_dir)),
                                     jobs_dir, job_dir.name,
                                     action, project_root=root,
                                     runner=self.handoff_runner)
        if isinstance(payload, dict):
            self._json(status, payload)
        else:
            self._error(status, payload)

    def _route(self) -> None:
        if not self._host_ok():
            self._error(400, "Host no permitido.")
            return
        parts = urlsplit(self.path)
        raw = parts.path
        if raw in ("/", "/index.html"):
            self._static("index.html", inject_token=True)
        elif raw == "/api/jobs":
            now = self.now()
            if self.machine:
                compute = lambda: machine_payload(now)  # noqa: E731
            else:
                compute = lambda: jobs_payload(self.jobs_dir, now, self.config_file,  # noqa: E731
                                               self.project_root)
            self._json(200, self.payloads.get(compute, now, self.machine))
        elif raw.startswith("/api/"):
            self._api(raw, parts.query)
        elif raw.startswith("/") and raw[1:] in self.static:
            self._static(raw[1:])
        else:
            self._error(404, "No existe.")

    def _static(self, name: str, inject_token: bool = False) -> None:
        path = self.static.get(name)
        if path is None:
            self._error(404, "No existe.")
            return
        body = path.read_bytes()
        if inject_token and self.token:
            # The only place the token is ever written: the page's own meta tag.
            body = body.replace(TOKEN_META, TOKEN_META.replace(
                b'content=""', b'content="' + self.token.encode("ascii") + b'"'), 1)
        self._send(200, body, CONTENT_TYPES[path.suffix])

    def _api(self, raw: str, query: str) -> None:
        match = _ROUTE_FILES.match(raw) or _ROUTE_FILE.match(raw)
        scope = self._scope(query) if match else None
        job_dir = _job_dir(scope[1], match.group(1)) if scope else None
        if job_dir is None:
            self._error(404, "No existe ese proyecto." if match and scope is None and self.machine
                        else "No existe ese job.")
            return
        if raw.endswith("/files"):
            self._json(200, files_payload(job_dir))
            return
        values = parse_qs(query, keep_blank_values=True).get("path", [])
        if len(values) != 1 or not values[0]:
            self._error(400, "Falta el parámetro path.")
            return
        requested = values[0]
        if not requested.lower().endswith(".md"):
            self._error(400, "Solo se leen artefactos .md.")
            return
        path = resolve_artifact(job_dir, requested)
        if path is None:
            self._error(404, "No existe ese artefacto.")
            return
        self._send(200, path.read_bytes(), "text/plain; charset=utf-8")


class _BoardServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets another process bind the same port; never use it there.
    allow_reuse_address = sys.platform != "win32"


class _BoardServer6(_BoardServer):
    address_family = socket.AF_INET6


def make_server(jobs_dir: str | Path = DEFAULT_JOBS_DIR, host: str = DEFAULT_HOST,
                port: int = DEFAULT_PORT, *, now: Callable[[], datetime] | None = None,
                quiet: bool = False, static_dir: str | Path = STATIC_DIR,
                request_timeout: float = REQUEST_TIMEOUT_S,
                config_file: str | Path | None = None,
                project_root: str | Path | None = None,
                machine: bool = False) -> ThreadingHTTPServer:
    handler = type("Handler", (BoardHandler,), {
        "jobs_dir": Path(jobs_dir),
        "config_file": Path(config_file) if config_file else None,
        "project_root": Path(project_root) if project_root else None,
        "machine": machine,
        "payloads": _PayloadCache(),
        "static": static_files(Path(static_dir)),
        "now": staticmethod(now or utcnow),
        "quiet": quiet,
        "timeout": request_timeout,
        # A foreign Host header on a loopback server means DNS rebinding: refuse it.
        "check_host": is_loopback(host),
        "host_names": _host_names(host),
        # Random per server start; known only to the index.html this server serves.
        "token": secrets.token_urlsafe(32),
    })
    server_cls = _BoardServer6 if ":" in host else _BoardServer
    return server_cls((host, port), handler)


def build_parser():
    import argparse

    parser = argparse.ArgumentParser(
        prog="atta-board",
        description="El hormiguero: tablero de los jobs de Atta; solo lee, salvo responder, rechazar o "
                    "reintentar un job que espera a una persona.",
    )
    parser.add_argument("--project", metavar="<carpeta>",
                        help=f"raíz del proyecto (por defecto ${project.ENV_VAR}, la raíz git de "
                             "la carpeta actual o la carpeta actual)")
    parser.add_argument("--jobs-dir",
                        help="carpeta de jobs (por defecto atta/jobs del proyecto)")
    parser.add_argument("--machine", action="store_true",
                        help="el hormiguero de la máquina: todos los proyectos de watch.json, cada "
                             "job con su proyecto (no se combina con --project ni --jobs-dir)")
    parser.add_argument("--port", type=int, default=None,
                        help=f"puerto (por defecto {DEFAULT_PORT}; con --machine, el board_port "
                             "de watch.json)")
    parser.add_argument("--host", default=DEFAULT_HOST,
                        help=f"interfaz (por defecto {DEFAULT_HOST}, solo esta máquina)")
    parser.add_argument("--quiet", action="store_true", help="no registrar cada petición")
    return parser


def resolve_paths(args) -> tuple[Path, Path]:
    """(jobs dir, config file) of the project; `--jobs-dir` overrides the jobs dir."""
    root = project.find_root(args.project)
    jobs_dir = Path(args.jobs_dir) if args.jobs_dir else project.jobs_dir(root)
    return jobs_dir, project.config_path(root)


def project_root_of(args) -> Path:
    return project.find_root(args.project)


def main(argv: list[str] | None = None) -> int:
    # Pipes get UTF-8 (Windows would print «m?quina»); consoles never crash on «·» or tildes.
    project.utf8_streams()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if args.machine and (args.project or args.jobs_dir):
        print("--machine no se combina con --project ni --jobs-dir: sirve todos los proyectos "
              "de watch.json.", file=sys.stderr)
        return 2
    if args.machine:
        try:
            if args.port is None:
                args.port = registry.load()["board_port"]
        except registry.RegistryError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        make = lambda: make_server(DEFAULT_JOBS_DIR, args.host, args.port,  # noqa: E731
                                   quiet=args.quiet, machine=True)
    else:
        if args.port is None:
            args.port = DEFAULT_PORT
        try:
            jobs_dir, config_file = resolve_paths(args)
            root = project_root_of(args)
        except project.ProjectError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        make = lambda: make_server(jobs_dir, args.host, args.port,  # noqa: E731
                                   quiet=args.quiet, config_file=config_file, project_root=root)
    try:
        server = make()
    except OSError as exc:
        print(f"El hormiguero no pudo abrir {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    host, port = server.server_address[:2]
    shown = f"[{host}]" if ":" in str(host) else host
    print(f"El hormiguero está abierto en http://{shown}:{port}/ · Ctrl+C para cerrarlo.",
          flush=True)
    if not is_loopback(args.host):
        print("Aviso: escucha fuera de esta máquina; el tablero no tiene autenticación.",
              file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("El hormiguero se cerró.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
