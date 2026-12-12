"""`atta feedback <job> <texto>`: the human's answer to a job that waits for a person (S2).

It does what `/atta <text>` used to make the LLM do by hand: write the text, unchanged, to
`atta/jobs/<job>/feedback-<k>.md` (k = next free number, 1, 2, …) and move the job to `build`
like `atta advance <job> build`. Only `needs-human` takes feedback: `needs-info` waits for the
issue author (answer on the issue) and `awaiting-merge` waits for the PR review/merge.

S1 (approval): an answer that approves without changes does not go back to build. The job goes
`needs-human → approve` when it escalated from review, approve, merging or awaiting-merge and has a
PR (machine.human_approvable); `decision.md` is written as `APPROVE` (by a person, with the answer),
so the usual delivery follows (`atta merge`, or `atta handoff` above `delivery.auto_merge_up_to`).
What counts as approval is `is_approval`: an explicit first line `APPROVE`, or a clear approval
phrase with no change request (see there). Anything else, and any other escalation point, is a
change request: build, as before.

The text is stored byte for byte: no newline is added or removed (a heredoc on stdin already
ends with one). The text is read as UTF-8; anything else is refused.

Ordering: the number is taken and the file created exclusively under the job lock, after the
stage check; the lock is released and `machine.advance` runs (it takes the same lock, which is
not re-entrant). If the advance is refused or fails, the file this call created is removed, so
a failed feedback never leaves a `feedback-<k>.md` for a job that did not move. Two concurrent
calls never share a `k`; the second one then finds the job already in `build` and is refused.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from . import events, github, machine
from .ids import sanitize_id
from .lock import LockTimeout, job_lock
from .timeutil import from_iso

OK, REFUSED = 0, 2
TARGET = "build"
# Per-job lock dir that serialises whole submissions (see `submit`).
GATE_DIR = ".feedback"
ACCEPTS = ("needs-human",)
# Ids of the issue/PR comments already applied as feedback (S5), so none is applied twice.
COMMENTS_FILE = "human-comments.json"
_FILE = re.compile(r"feedback-([0-9]+)\.md\Z")

_INSTEAD = {
    "needs-info": "El job {jid} espera a quien abrió el issue: responde en el issue de GitHub "
                  "y luego corre `atta refresh {jid}`.",
    "awaiting-merge": "El job {jid} espera que una persona revise y mergee el PR; "
                      "`atta feedback` no aplica en awaiting-merge.",
}


# S1 — what counts as «apruebo, fusiónalo sin cambios». Matching is on the answer lowercased, without
# accents, minus its `PREVENTION:` lines. Conservative: any doubt is a change request (build).
_PREVENTION_LINE = re.compile(r"^\s*PREVENTION:.*$", re.IGNORECASE | re.MULTILINE)
# The explicit command: the first non-blank line is `APPROVE` (any case), alone or `APPROVE: nota`.
_COMMAND = re.compile(r"\s*approve\s*(?::.*)?\Z", re.IGNORECASE)
# «No hace falta otra ronda», «sin cambios»…: they say no change is wanted, so they are not requests.
_NO_CHANGE = re.compile(
    r"\bno (?:hace|hacen|hay) falta (?:otra ronda|otra vuelta|mas rondas|mas vueltas|cambios|"
    r"ajustes|nada mas)\b|\bsin (?:mas )?(?:cambios|ajustes|correcciones)\b|"
    r"\bno (?:requiere|necesita|pide|hay)\w* (?:mas )?(?:cambios|ajustes|correcciones)\b")
# Strong phrases: enough on their own, whatever the length.
_APPROVAL = re.compile(
    r"\b(?:confirmo|apruebo|aprobad[oa]|apruebalo|lgtm|tal cual|(?:fusionalo|fusionala|mergealo)"
    r"(?: asi)?)\b")
# Weak: an «ok/sí/listo» with a merge word, only in an answer of at most _SHORT characters.
_OK = re.compile(r"\b(?:ok|okay|si|dale|listo|vale|perfecto|bien)\b")
_MERGE = re.compile(r"\b(?:merge|mergea\w*|fusion\w*)\b")
_SHORT = 60
# An explicit «merge it as it is» («se fusiona tal cual», «fusiónalo así»…). With it, change words
# that only describe what happens later («se les quita la marca», «deben pasar») are not requests.
_DECISIVE = re.compile(
    r"\b(?:se (?:fusiona|mergea)|fusionalo|fusionala|mergealo)\s+(?:tal cual|asi|como esta)\b")
# …unless the answer also refuses or delays the merge.
_REFUSE_MERGE = re.compile(
    r"\b(?:no|nunca|todavia no|aun no)\s+(?:lo |la |se )?(?:fusion|merge)\w*|"
    r"\bantes de (?:fusion|merge)\w*")
_DESCRIPTIVE_MODAL = frozenset({"debe", "deben", "deberia", "deberian"})
# Any of these is a change request, a doubt or a refusal: never an approval.
_CHANGE = re.compile(
    r"\b(?:cambi\w*|corrig\w*|ajust\w*|agreg\w*|anad\w*|quit\w*|elimin\w*|borr\w*|"
    r"arregl\w*|modific\w*|renombr\w*|rehaz\w*|reescrib\w*|falta\w*|pero|aunque|"
    r"sin embargo|antes de|todavia|aun no|no|nunca|rechaz\w*|deten\w*|espera\w*|"
    r"bloque\w*|error\w*|fall[ao]\w*|roto|rota|rojo|roja|bug|problema\w*|revis\w*|"
    r"otra|vuelve|haz|necesit\w*|debe\w*|deberia\w*|por favor|ademas|tambien|falla\w*)\b")


def _plain(text: str) -> str:
    lowered = unicodedata.normalize("NFD", text.lower())
    # Accents and box-drawing glyphs out: answers pasted from a terminal carry «│» line wraps.
    stripped = "".join(ch for ch in lowered if unicodedata.category(ch) not in ("Mn", "So"))
    return " ".join(stripped.split())


def is_approval(text: str) -> bool:
    """S1: True when a person's answer approves the job as it is (merge it, no changes).

    Recognised, and nothing else:
    - the explicit command: the first non-blank line is `APPROVE` or `APPROVE: <nota>` (any case);
      what follows is a note, never a request;
    - a clear approval phrase («confirmo», «apruebo», «aprobado/a», «apruébalo», «lgtm», «tal
      cual», «fusiónalo», «fusiónalo así», «mergéalo») in an answer with no change request
      and no question; or, in an answer of at most 60 characters, «ok/sí/dale/listo/vale/
      perfecto/bien» plus «merge/fusiona…» (e.g. «ok, merge»).
    A change request is any of: cambia, corrige, ajusta, agrega, quita, falta, pero, aunque, antes
    de, no, otra, haz, por favor, error, falla, un «?»… («no hace falta otra ronda», «sin cambios»
    do not count as one). `PREVENTION:` lines are ignored. When unsure it is not an approval."""
    body = _PREVENTION_LINE.sub("", text)
    first = next((line for line in body.splitlines() if line.strip()), "")
    if _COMMAND.match(first):
        return True
    if "?" in body or "¿" in body:
        return False
    plain = _NO_CHANGE.sub(" ", _plain(body))
    if _DECISIVE.search(plain) and not _REFUSE_MERGE.search(plain):
        return not any(_imperative(plain, m) for m in _CHANGE.finditer(plain))
    if _CHANGE.search(plain):
        return False
    if _APPROVAL.search(plain):
        return True
    return len(plain) <= _SHORT and bool(_OK.search(plain) and _MERGE.search(plain))


def _imperative(plain: str, match) -> bool:
    """A change word that asks for something: not a modal («deben pasar») nor a reflexive
    description of what happens later («se les quita la marca»)."""
    if match.group(0) in _DESCRIPTIVE_MODAL:
        return False
    before = plain[:match.start()]
    return not (before.endswith("se ") or before.endswith("les "))


def _decision_text(text: str, who) -> str:
    by = f"@{who}" if isinstance(who, str) and who else "una persona"
    return ("APPROVE\n\n## Summary\n\n"
            f"Aprobado por {by} sin cambios; la Reina no vuelve a decidir. Su respuesta:\n\n"
            + "".join(f"> {line}\n" for line in text.strip().splitlines()))


def _target(job: dict, text: str) -> str:
    """The stage a person's answer sends a needs-human job to: approve (S1) or build."""
    if is_approval(text) and machine.human_approvable(job):
        return "approve"
    return TARGET


def _refuse(message: str):
    from .cli import Refusal
    return Refusal(message)


def _read_text(args) -> str:
    if args.from_file is not None:
        if args.texto:
            raise _refuse("Usa el texto o --from-file, no los dos.")
        path = Path(args.from_file)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise _refuse(f"No se pudo leer {path}: {exc.strerror or exc}.") from exc
    elif args.texto == ["-"]:
        stream = sys.stdin
        raw = stream.buffer.read() if hasattr(stream, "buffer") else stream.read().encode("utf-8")
    elif args.texto:
        raw = " ".join(args.texto).encode("utf-8")
    else:
        raise _refuse("Falta el texto: pásalo como argumento, con `-` (stdin) o con --from-file.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _refuse("El texto no es UTF-8 válido.") from None
    if not text.strip():
        raise _refuse("El texto está vacío: no hay nada que registrar.")
    return text


def _next_free(job_dir: Path) -> int:
    used = [int(m.group(1)) for p in job_dir.glob("feedback-*.md")
            if (m := _FILE.match(p.name))]
    return max(used, default=0) + 1


def write_next(job_dir: Path, text: str) -> Path:
    """Create `feedback-<k>.md` (k next free) with `text` unchanged, exclusively; return it."""
    k = _next_free(job_dir)
    while True:
        path = job_dir / f"feedback-{k}.md"
        try:
            with open(path, "xb") as fh:
                fh.write(text.encode("utf-8"))
            return path
        except FileExistsError:
            k += 1


class NotWaiting(Exception):
    """The job is not in a stage that takes a person's feedback; nothing was written."""


LOOKUP = object()  # answered_by: read the operator's login once the job is known to be waiting
OPERATOR_TIMEOUT_S = 15


def submit(jobs, jid: str, text: str, answered_by=None) -> tuple[Path, str, dict]:
    """Write `text` to the next `feedback-<k>.md` of a `needs-human` job and move it to
    `TARGET`; return (file, previous stage, new job). The single path for the CLI and the board.

    `machine.advance` takes the same (non re-entrant) job lock, so the lock is released before
    it; if the advance fails, the file this call wrote is removed. Raises NotWaiting (wrong
    stage, nothing written), and lets LockTimeout, machine.Refused and StoreError through."""
    job_dir = jobs.job_dir(jid)
    with job_lock(job_dir):
        _waiting(jobs.load(jid), jid)  # refuse early: a wrong stage leaves the job dir untouched
    if answered_by is LOOKUP:  # only now: a job that does not wait never costs a `gh api user`
        answered_by = operator_login()
    # One submission at a time per job, from check to advance: the job lock is released before
    # `machine.advance` (it takes it again), so without this gate two concurrent answers could
    # both pass the stage check and race on which one moves the job.
    gate = job_dir / GATE_DIR
    gate.mkdir(exist_ok=True)
    with job_lock(gate):
        with job_lock(job_dir):
            job = jobs.load(jid)
            stage = _waiting(job, jid)
            target = _target(job, text)
            machine.check(job, target)
            path = write_next(job_dir, text)
        try:
            new = machine.advance(jobs, jid, target, expect_from=stage,
                                  answered_by=answered_by)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        if target == "approve":
            # After the move: decision.md must be newer than the stage entry to count as fresh.
            # If it cannot be written the Reina decides in approve, as for any approve job.
            try:
                (job_dir / "decision.md").write_text(_decision_text(text, answered_by),
                                                     encoding="utf-8", newline="\n")
            except OSError:
                pass
    return path, stage, new


def operator_login() -> str | None:
    """The operator's login for `answered_by` of CLI/board answers; None when it cannot be read
    cheaply (cached per process): the journal then shows the old, unsigned format."""
    try:
        return github.operator_cached(timeout=OPERATOR_TIMEOUT_S)
    except Exception:  # noqa: BLE001 - audit courtesy, never blocks an answer
        return None


def escalated_at(job_dir: Path):
    """When the job last entered needs-human (its last transition event), or None."""
    try:
        stamps = [e.get("ts") for e in events.read_events(job_dir) if e.get("to") == "needs-human"]
        return from_iso(stamps[-1]) if stamps and stamps[-1] else None
    except (TypeError, ValueError, AttributeError, OSError):
        return None  # damaged or unreadable log: fail closed, nothing is applied


def consumed_comments(job_dir: Path) -> list[str] | None:
    """Ids already applied; [] when there is no file, None when it exists but is unreadable or
    damaged (callers fail closed: nothing is applied or overwritten)."""
    try:
        data = json.loads((job_dir / COMMENTS_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None
    return [str(i) for i in data] if isinstance(data, list) else None


def _answerers(job: dict | None, operator_login: str) -> list[str]:
    """Logins whose comment answers the job: the operator and, when the job's author is not a
    bot and has write access to the repo, the author. A failed permission lookup leaves only the
    operator (fail closed) and warns."""
    allowed = [operator_login]
    author = (job or {}).get("author")
    if (not isinstance(author, str) or not author or (job or {}).get("author_is_bot")
            or github.is_bot_author(author) or github.same_login(author, operator_login)):
        return allowed
    try:
        if github.can_write(author):
            allowed.append(author)
    except github.GhError as exc:
        print(f"Aviso: no pude consultar el permiso de @{author} en GitHub ({exc}): solo cuenta "
              "la respuesta del operador.", file=sys.stderr)
    return allowed


def operator_answer(job_dir: Path, operator_login: str | None, comments,
                    job: dict | None = None) -> dict | None:
    """S5/T2: the oldest comment that counts as the answer to a needs-human job, or None.

    It counts only when its API author login is the operator's or, given the `job`, its
    author's with write permission on the repo (case-insensitive; no operator login, no answer),
    it was created after the escalation, it carries no Atta marker, it has an id not yet
    consumed and a non-empty body. The claimed identity is never read from the body."""
    since = escalated_at(job_dir)
    if not operator_login or since is None:
        return None
    consumed = consumed_comments(job_dir)
    if consumed is None:
        print(f"Aviso: {COMMENTS_FILE} de {job_dir.name} está dañado: no aplico comentarios "
              "hasta que lo revises (bórralo o corrígelo).", file=sys.stderr)
        return None
    seen = set(consumed)
    allowed = None  # resolved lazily: the permission lookup only runs if a comment could count
    found = []
    for c in comments or ():
        if not isinstance(c, dict):
            continue
        login = github.login_of(c.get("author"))
        body = c.get("body")
        cid = c.get("id")
        if (not login or not cid or str(cid) in seen or not isinstance(body, str)
                or not body.strip() or github.is_atta(body)):
            continue
        if allowed is None:
            allowed = {x.casefold() for x in _answerers(job, operator_login)}
        if login.casefold() not in allowed:
            continue
        try:
            created = from_iso(c.get("createdAt"))
        except (TypeError, ValueError, AttributeError):
            continue
        if created > since:
            found.append((created, c))
    return min(found, key=lambda pair: pair[0])[1] if found else None


def submit_comment(jobs, jid: str, comment: dict) -> tuple[Path, str, dict]:
    """Apply an operator or author comment exactly like `atta feedback <jid> "<body>"`
    (`submit`), recording who answered, then record its id. Same errors as `submit`."""
    done = submit(jobs, jid, comment["body"], github.login_of(comment.get("author")))
    job_dir = jobs.job_dir(jid)
    try:
        with job_lock(job_dir):
            ids = consumed_comments(job_dir)
            if ids is None:
                print(f"Aviso: {COMMENTS_FILE} de {jid} está dañado: no registré el comentario "
                      f"{comment['id']}.", file=sys.stderr)
                return done
            target = job_dir / COMMENTS_FILE
            tmp = job_dir / (COMMENTS_FILE + ".tmp")
            tmp.write_text(json.dumps(ids + [str(comment["id"])]), encoding="utf-8", newline="\n")
            os.replace(tmp, target)
    except (OSError, LockTimeout) as exc:
        # The job already moved: warn, never crash; escalation time keeps it from reapplying.
        print(f"Aviso: apliqué el comentario {comment['id']} a {jid} pero no pude registrarlo: "
              f"{exc}", file=sys.stderr)
    return done


def _waiting(job, jid) -> str:
    stage = job["stage"]
    if stage not in ACCEPTS:
        note = _INSTEAD.get(stage)
        raise NotWaiting(note.format(jid=jid) if note else
                         f"El job {jid} está en {stage}: no espera feedback de una persona "
                         "(solo needs-human).")
    return stage


def cmd_feedback(args, cfg, jobs) -> int:
    from .cli import _voice_line
    jid = sanitize_id(args.job)
    jobs.load(jid)  # unknown job: StoreError → exit 2
    text = _read_text(args)
    try:
        path, stage, new = submit(jobs, jid, text, LOOKUP)
    except NotWaiting as exc:
        raise _refuse(str(exc))
    print(f"Feedback guardado en {path.name}. {_voice_line(new, stage, new['stage'], cfg)}")
    return OK


def register(subparsers) -> None:
    p = subparsers.add_parser(
        "feedback", help="Responde a un job que espera a una persona (needs-human).",
        description="Guarda el texto, sin cambios, en atta/jobs/<job>/feedback-<k>.md (k es el "
                    "siguiente número libre) y mueve el job a build, igual que "
                    "`atta advance <job> build`; si la respuesta aprueba sin cambios (primera línea `APPROVE`, o una frase clara como «aprobado», «fusiónalo así», «ok, merge», sin pedir nada) y el job escaló desde review, approve, merging o awaiting-merge con un PR, va a approve para fusionar (o entregar, según el riesgo) en vez de a build. Solo vale para jobs en needs-human, también con un "
                    "conductor `atta work` en marcha (toma el candado del job); needs-info "
                    "se responde en el issue. El texto va como argumento, con `-` (stdin) o con "
                    "--from-file <archivo>; debe ser UTF-8 y no estar vacío. Si quieres que tu "
                    "respuesta quede como lección para los jobs futuros, agrega una línea que "
                    "empiece con `PREVENTION: <regla>`: al cerrar el job, `atta memory harvest` la "
                    "guarda; el resto del texto nunca es una lección.",
        epilog="Códigos de salida: 0 ok, 2 rechazado (etapa, texto vacío, job inexistente o id "
               "inválido).")
    p.add_argument("job", help="id del job")
    p.add_argument("texto", nargs="*", help="texto del feedback, o `-` para leerlo de stdin")
    p.add_argument("--from-file", metavar="<archivo>", help="lee el texto de un archivo UTF-8")
    p.set_defaults(func=cmd_feedback)
