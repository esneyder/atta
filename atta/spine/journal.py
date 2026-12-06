"""Bitácora determinista del job (M2 J1, PLAN §6.4.1 y su presupuesto de contexto).

`render(job_dir, root)` writes, without an LLM, the journal entry of one job from `job.json`,
`events.jsonl` and the job's artifacts: issue (title and quoted summary only), state, risk,
rounds, cost, models, the spec's approach and FILES:, confirmed and refuted findings, the
Reina's decision, why it escalated and what the person answered. It never copies logs or
check output (`checks.log`, `checks.md`).

Context budget: fixed sections (always present, `—` when empty), every field collapsed to one
line (quoted text cannot open a section or a list), summaries cut to SUMMARY_CHARS, findings to
MAX_FINDINGS of FINDING_CHARS, files to MAX_FILES then `+N más`, and the whole entry to
MAX_CHARS; when it does not fit, lists and summaries shrink step by step.

`write(root, jobs_dir, job)` stores it in `<root>/atta/journal/<job>.md`, outside the job folder
(so the Reina's whole-folder read and the Cortadora's earlier rounds never pull it in).

CLI (wired by cli.py): `atta journal show <job>` prints it; `atta journal write <job>` writes it.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

from .ids import sanitize_id
from .paths import project_rel
from .scope import parse_files

JOURNAL_RELPATH = Path("atta") / "journal"
MAX_CHARS = 2000
SUMMARY_CHARS = 300
FINDING_CHARS = 160
MAX_FINDINGS = 5
MAX_FILES = 10
TITLE_CHARS = 120
URL_CHARS = 200
PATH_CHARS = 100
MAX_MODELS = 5
EMPTY = "—"
OK, REFUSED = 0, 2

# (findings, files, summary chars): tried in order until the entry fits in MAX_CHARS.
_STEPS = ((MAX_FINDINGS, MAX_FILES, SUMMARY_CHARS), (3, 5, SUMMARY_CHARS), (2, 3, 200),
          (1, 2, 150), (0, 0, 100))
_SEVERITY = {"blocker": 0, "major": 1, "minor": 2}

_ROUND = re.compile(r"round-(\d+)\Z")
_REVIEW = re.compile(r"review-(.+)\.md\Z")
_FINDING = re.compile(r"^- \[(blocker|major|minor)\] `?([^\s`]+)`?[ \t]*(?:[—–-][ \t]*)?(.*)$",
                      re.M)
_REFUTE_LINE = re.compile(r"^- (UPHELD|REFUTED) `?([^\s`]+)`? `?([^\s`]+)`?(?:\s|$)", re.M)
_FEEDBACK = re.compile(r"feedback-([0-9]+)\.md\Z")


class JournalError(RuntimeError):
    """The job to write does not exist or its job.json is unreadable."""


# ---------------------------------------------------------------- text helpers

def _one_line(text) -> str:
    return " ".join(str(text or "").split())


def _cut(text: str, size: int) -> str:
    return text if len(text) <= size else text[:size - 1] + "…"


def _field(text, size: int) -> str:
    return _cut(_one_line(text), size) or EMPTY


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _section(text: str, name: str) -> str:
    """Body of the `## <name>` section (case-insensitive) up to the next heading, or ""."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower() == f"## {name.lower()}":
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("#"):
                    break
                body.append(nxt)
            return "\n".join(body).strip()
    return ""


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def _unquote(text: str) -> str:
    return "\n".join(re.sub(r"^\s*>\s?", "", line) for line in text.splitlines())


# ---------------------------------------------------------------- inputs

def _job(job_dir: Path) -> dict:
    try:
        data = json.loads(_read(job_dir / "job.json") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _events(job_dir: Path) -> list[dict]:
    out = []
    for line in _read(job_dir / "events.jsonl").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            out.append(event)
    return out


def _models(events: list[dict]) -> list[str]:
    seen: list[str] = []
    for event in events:
        names = [event.get("model")]
        names += [m.get("model") for m in event.get("models") or [] if isinstance(m, dict)]
        for name in names:
            if isinstance(name, str) and name.strip() and name.strip() not in seen:
                seen.append(name.strip())
    return seen


def _round_dirs(job_dir: Path) -> list[Path]:
    found = []
    for p in job_dir.iterdir() if job_dir.is_dir() else []:
        m = _ROUND.match(p.name)
        if m and p.is_dir():
            found.append((int(m.group(1)), p))
    return [p for _, p in sorted(found)]


def _reviewer(token: str) -> str:
    """`code`, `review-code.md` or `atta-jardinera-code` → `code` (as memory/next read it)."""
    name = token.strip("`")
    for suffix in ("-retry.md", ".md"):
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    for prefix in ("review-", "atta-jardinera-", "atta-"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return "security" if name == "soldado" else name


def _findings(job_dir: Path, root) -> tuple[list[str], list[str]]:
    """(confirmed, refuted) findings of every round, one line each, severity first.

    A finding is refuted when every verdict the Refutador gave it is REFUTED (as memory.collect
    and next.py read it); its path is made relative to the project."""
    confirmed: list[tuple[int, str]] = []
    refuted: list[tuple[int, str]] = []
    for rd in _round_dirs(job_dir):
        verdicts: dict[tuple[str, str], set[str]] = {}
        for ref in sorted(rd.glob("refute*.md")):
            for m in _REFUTE_LINE.finditer(_read(ref)):
                verdicts.setdefault((_reviewer(m.group(2)), m.group(3)), set()).add(m.group(1))
        for rev in sorted(rd.glob("review-*.md")):
            name = _REVIEW.match(rev.name)
            text = _read(rev)
            if not name or _first_line(text) not in ("VERDICT: CHANGES", "VERDICT: PASS"):
                continue
            reviewer = name.group(1)
            for m in _FINDING.finditer(text):
                sev, where, what = m.group(1), m.group(2), _one_line(m.group(3))
                path = _cut(project_rel(where, root), PATH_CHARS)
                entry = _cut(f"[{sev}] {path}" + (f" — {what}" if what else ""), FINDING_CHARS)
                bucket = refuted if verdicts.get((reviewer, where)) == {"REFUTED"} else confirmed
                if all(entry != e for _, e in bucket):
                    bucket.append((_SEVERITY[sev], entry))
    return ([e for _, e in sorted(confirmed, key=lambda x: x[0])],
            [e for _, e in sorted(refuted, key=lambda x: x[0])])


def _latest_feedback(job_dir: Path) -> str:
    found = []
    for p in job_dir.glob("feedback-*.md") if job_dir.is_dir() else []:
        m = _FEEDBACK.match(p.name)
        if m:
            found.append((int(m.group(1)), p))
    return _read(max(found)[1]) if found else ""


# ---------------------------------------------------------------- render

def _listed(items: list[str], limit: int) -> list[str]:
    if not items:
        return [EMPTY]
    lines = [f"- {item}" for item in items[:limit]]
    more = len(items) - limit
    return lines + ([f"- +{more} más"] if more > 0 else [])


def _render(job_dir: Path, root, findings_cap: int, files_cap: int, size: int) -> str:
    job = _job(job_dir)
    events = _events(job_dir)
    jid = job_dir.name
    intake = job.get("intake") if isinstance(job.get("intake"), dict) else {}

    title = _cut(_one_line(job.get("title")) or _one_line(_unquote(_section(
        _read(job_dir / "issue.md"), "Título"))), TITLE_CHARS)
    number = job.get("issue")
    issue = f"#{number} «{title}»" if number else (f"«{title}»" if title else EMPTY)
    cost = job.get("cost_usd")
    cost_text = f"USD {cost:.2f}" if isinstance(cost, (int, float)) else EMPTY
    risk = job.get("risk_effective") or intake.get("risk") or EMPTY
    rounds = job.get("total_rounds")
    head = [f"# {jid}", f"Issue: {issue}"]
    if job.get("issue_url"):
        head.append(f"Enlace: {_field(job['issue_url'], URL_CHARS)}")
    if job.get("pr_url"):
        head.append(f"PR: {_field(job['pr_url'], URL_CHARS)}")
    head.append(f"Estado: {_field(job.get('stage'), 40)} · Riesgo: {_field(risk, 20)} · "
                f"Rondas: {rounds if isinstance(rounds, int) else EMPTY} · Costo: {cost_text}")
    models = _models(events)
    if models:
        shown = ", ".join(models[:MAX_MODELS])
        more = len(models) - MAX_MODELS
        head.append(_cut(f"Modelos: {shown}" + (f" +{more} más" if more > 0 else ""), size))

    body = _one_line(_unquote(_section(_read(job_dir / "issue.md"), "Cuerpo")))
    spec = _read(job_dir / "spec.md")
    approach = _section(spec, "Summary") or _section(spec, "Goal")
    files = [_cut(_one_line(f), PATH_CHARS) for f in parse_files(spec) or [] if _one_line(f)]
    confirmed, refuted = _findings(job_dir, root)

    decision_text = _read(job_dir / "decision.md")
    verdict = _first_line(decision_text).split()[0] if _first_line(decision_text) else ""
    decision = []
    if verdict:
        # An ESCALATE's summary is the «Por qué» of the escalation: written once, not twice.
        why = "" if verdict == "ESCALATE" else _one_line(_section(decision_text, "Summary"))
        decision.append(_cut(f"{verdict}: {why}" if why else verdict, size))
    for name, label in (("merge.md", "Merge"), ("handoff.md", "Handoff")):
        summary = _one_line(_section(_read(job_dir / name), "Summary"))
        if summary:
            decision.append(_cut(f"{label}: {summary}", size))

    escalation = []
    origin = next((e.get("from") for e in reversed(events) if e.get("to") == "needs-human"), None)
    if origin:
        escalation.append(f"Desde: {_field(origin, 40)}")
        if verdict == "ESCALATE":
            why = _one_line(_section(decision_text, "Summary"))
            if why:
                escalation.append(_cut(f"Por qué: {why}", size))
        answer = _one_line(_latest_feedback(job_dir))
        if answer:
            escalation.append(_cut(f"Respuesta: {answer}", size))

    sections = [
        ("Issue", [f"> {_cut(body, size)}"] if body else [EMPTY]),
        ("Enfoque", [_field(approach, size)]),
        ("Archivos", _listed(files, files_cap)),
        ("Hallazgos confirmados", _listed(confirmed, findings_cap)),
        ("Hallazgos refutados", _listed(refuted, findings_cap)),
        ("Decisión", decision or [EMPTY]),
        ("Escalado", escalation or [EMPTY]),
    ]
    lines = head
    for name, content in sections:
        lines += ["", f"## {name}", *content]
    return "\n".join(lines) + "\n"


def render(job_dir: str | Path, root=None) -> str:
    """The journal entry of one job, at most MAX_CHARS characters."""
    job_dir = Path(job_dir)
    text = ""
    for findings_cap, files_cap, size in _STEPS:
        text = _render(job_dir, root, findings_cap, files_cap, size)
        if len(text) <= MAX_CHARS:
            return text
    return text[:MAX_CHARS - 2] + "…\n"


def path_for(root, job: str) -> Path:
    return Path(root) / JOURNAL_RELPATH / f"{sanitize_id(job)}.md"


def write(root, jobs_dir, job: str) -> Path:
    """Write the entry of `job` to `<root>/atta/journal/<job>.md` (atomic, `\\n` newlines)."""
    jid = sanitize_id(job)
    job_dir = Path(jobs_dir) / jid
    if not (job_dir / "job.json").is_file():
        raise JournalError(f"No existe el job {jid}.")
    text = render(job_dir, root)
    target = path_for(root, jid)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{jid}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


# ---------------------------------------------------------------- CLI

def cmd_journal(args, cfg, jobs) -> int:
    jid = sanitize_id(args.job)
    if not (Path(jobs.root) / jid / "job.json").is_file():
        print(f"No existe el job {jid}.", file=sys.stderr)
        return REFUSED
    if args.journal_command == "write":
        target = write(args.root, jobs.root, jid)
        print(target.relative_to(Path(args.root)).as_posix())
        return OK
    sys.stdout.write(render(Path(jobs.root) / jid, args.root))
    return OK


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "journal", help="Bitácora determinista de un job (atta/journal/<job>.md).",
        description="Resumen del job sin LLM, a lo sumo 2.000 caracteres: issue (título y resumen "
                    "citado), estado, riesgo, rondas, costo, modelos, enfoque y FILES: del spec, "
                    "hallazgos confirmados y refutados, decisión de la Reina, por qué escaló y qué "
                    "respondió la persona. Nunca copia logs ni salida de checks.",
        epilog="Códigos de salida: 0 ok, 2 job inexistente o id inválido.")
    sub = p.add_subparsers(dest="journal_command", metavar="<subcomando>", required=True)
    s = sub.add_parser("show", help="Muestra la bitácora de un job sin escribir nada.",
                       description="Imprime la bitácora de un job; no escribe nada.")
    s.add_argument("job", help="id del job")
    w = sub.add_parser("write", help="Escribe atta/journal/<job>.md.",
                       description="Escribe la bitácora en atta/journal/<job>.md, fuera de la "
                                   "carpeta del job, e imprime la ruta.")
    w.add_argument("job", help="id del job")
    p.set_defaults(func=cmd_journal)
