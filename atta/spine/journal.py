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

J2: for a job that is merged the entry travels in the PR: the spine writes it into the job's
worktree (`write(..., dest=<worktree>)`) and commits it with the lessons (`flow._spine_commit`).
The J3 local copy of a job that is NOT merged stays untracked in the main checkout; if that job
is merged later, `fresh.refresh_main` removes the untracked copy before the fast-forward that
brings the versioned one (the copy is derived, the versioned file is spine-owned).

J3 (jobs that are not merged): `publish(store, job, frm, to)` is the post-advance hook that
`machine.advance` calls after it released the job lock, when a job enters `needs-human` or
`rejected`. It refreshes the local copy and publishes the journal as ONE marked comment on the
job's issue, edited (not duplicated) while the episode lasts. Episode = one stay in `needs-human`,
named by the `stage_since` of its entry; `rejected` reached from `needs-human` closes that same
episode (the comment is edited), `rejected` from anywhere else (Exploradora) is its own episode,
and a new entry into `needs-human` is a new episode with a new comment. The comment id, episode
and last outcome live in `journal-comment.json` of the job folder (never in events.jsonl: `atta
handoff` reads the last event as the transition). A failing `gh` or write never blocks the
transition: it is recorded there (`ok: false`, `error`) and the move stands. The comment only
quotes the journal (title and summary of the issue, S4). `"journal_comment": false` in
atta/config.json turns the comment off; the local copy is always written.

CLI (wired by cli.py): `atta journal show <job>` prints it; `atta journal write <job>` writes it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from . import github, lock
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


PUBLISH_STAGES = ("needs-human", "rejected")
COMMENT_FILE = "journal-comment.json"
ERROR_CHARS = 300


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


def write(root, jobs_dir, job: str, dest=None) -> Path:
    """Write the entry of `job` to `<root>/atta/journal/<job>.md` (atomic, `\\n` newlines).

    J2: `dest` is another project tree to write into (the job's worktree, where the spine
    commits it); `root` stays the project the paths in the text are relative to."""
    jid = sanitize_id(job)
    job_dir = Path(jobs_dir) / jid
    if not (job_dir / "job.json").is_file():
        raise JournalError(f"No existe el job {jid}.")
    text = render(job_dir, root)
    target = path_for(dest if dest is not None else root, jid)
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


# ---------------------------------------------------------------- J3: publish

def _comment_state(job_dir: Path) -> dict:
    try:
        data = json.loads(_read(job_dir / COMMENT_FILE) or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _save_state(job_dir: Path, state: dict) -> None:
    target = job_dir / COMMENT_FILE
    fd, tmp = tempfile.mkstemp(prefix=".journal-comment.", suffix=".tmp", dir=job_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _episode(prev: dict, frm: str, to: str, job: dict) -> str:
    """The episode this entry belongs to (see the module docstring)."""
    if to == "rejected" and frm == "needs-human" and prev.get("episode"):
        return str(prev["episode"])
    return str(job.get("stage_since") or "")


def _body(jid: str, episode: str, to: str, text: str) -> str:
    head = f"{github.JOURNAL_MARKER} job={jid} episode={episode} -->\n**Bitácora de `{jid}`** · {to}"
    return github.sign("espina", f"{head}\n\n{text}")


LOCK_NAME = ".journal.lock"
LOCK_TIMEOUT_S = 60.0


@contextlib.contextmanager
def _publish_lock(job_dir: Path, timeout: float | None = None):
    """One publisher per job at a time (state read, post/edit, state write). A file of its own,
    never the job's `.lock`: the job lock is not held while talking to GitHub."""
    timeout = LOCK_TIMEOUT_S if timeout is None else timeout
    fh = open(job_dir / LOCK_NAME, "a+b")
    try:
        deadline = time.monotonic() + timeout
        while not lock._try_lock(fh):
            if time.monotonic() >= deadline:
                raise lock.LockTimeout("la bitácora de este job se está publicando en otro proceso")
            time.sleep(0.05)
        try:
            yield
        finally:
            lock._unlock(fh)
    finally:
        fh.close()


def _deleted(exc: Exception) -> bool:
    """gh reports a missing comment as `HTTP 404` / `Not Found` (never match the id's digits)."""
    text = str(exc)
    return "HTTP 404" in text or "Not Found" in text


def _post_or_edit(prev: dict, episode: str, body: str, number: int, root,
                  repo: str | None = None) -> tuple[str, object]:
    """(action, comment id): edit the episode's comment, or post a new one."""
    if prev.get("episode") == episode and prev.get("id"):
        try:
            github.edit_comment(prev["id"], body, cwd=root, repo=repo)
            return "updated", prev["id"]
        except github.GhError as exc:
            if not _deleted(exc):
                raise  # not a deleted comment: do not risk a duplicate
    return "created", github.post_comment("issue", number, body, cwd=root)


def _comment_enabled(root) -> bool:
    from . import project  # lazy: project imports config
    try:
        return project.load_config(root).get("journal_comment", True) is not False
    except Exception:  # an unreadable config must not stop the local copy or the move
        return True


def publish(store, job: dict, frm: str, to: str) -> None:
    """Post-advance hook (J3): local copy in atta/journal/ and ONE issue comment per episode.
    Needs `store.project_root` (set by cli.main and the board); without it, nothing happens.
    Never raises: a failure is recorded in the job's journal-comment.json and the move stands."""
    root = getattr(store, "project_root", None)
    if root is None or to not in PUBLISH_STAGES:
        return
    jid = job["id"]
    job_dir = Path(store.job_dir(jid))
    try:
        with _publish_lock(job_dir):
            _publish_locked(store, job, frm, to, root, jid, job_dir)
    except Exception as exc:  # lock timeout or anything else: record it, never raise
        try:
            _save_state(job_dir, {**_comment_state(job_dir), "ok": False,
                                  "error": _field(f"comentario: {exc}", ERROR_CHARS)})
        except Exception:
            pass


def _publish_locked(store, job: dict, frm: str, to: str, root, jid: str, job_dir: Path) -> None:
    try:
        if store.load(jid).get("stage") != to:
            return  # the job moved on while this hook waited: the later transition publishes
    except Exception:
        pass
    state = _comment_state(job_dir)
    problems = []
    try:
        write(root, store.root, jid)
    except Exception as exc:
        problems.append(f"copia local: {exc}")
    number = job.get("issue")
    posted = None
    if isinstance(number, int) and not isinstance(number, bool) and _comment_enabled(root):
        episode = _episode(state, frm, to, job)
        try:
            body = _body(jid, episode, to, render(job_dir, root))
            action, cid = _post_or_edit(state, episode, body, number, root,
                                        github.repo_of(job.get("issue_url")))
            posted = {"id": cid, "episode": episode, "stage": to, "action": action}
        except Exception as exc:
            problems.append(f"comentario: {exc}")
            if state.get("episode") != episode:  # never keep the previous episode's comment
                state = {**state, "episode": episode, "id": None}
    if posted is None and not problems:
        return
    result = {**state, **(posted or {})}
    result["ok"] = not problems
    result["error"] = _field("; ".join(problems), ERROR_CHARS) if problems else None
    try:
        _save_state(job_dir, result)
    except OSError:
        pass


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
