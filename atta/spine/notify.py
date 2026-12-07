"""U11: tell a person when a job waits for them (S1-S7).

Three kinds of wait notify: `needs-human`, `needs-info` (the Exploradora asks) and
`awaiting-merge` (a PR ready for the person's merge). One notice when the wait starts, then a
reminder every `remind_hours` while it lasts (0 = never repeat). A job that leaves the wait and
comes back is a new wait.

Channels (watch.json `notify`): the system notification (macOS `osascript`, Linux `notify-send`,
Windows PowerShell toast; text always travels as argv or environment variables, never inside a
script) and a webhook (Slack-compatible JSON POST). Nothing but one line, the issue/PR link and the
board URL leaves the machine; never job files, never the webhook URL in logs or output.

Dedupe: `<jobs>/.notify/state.json` per project, guarded by `job_lock` on `<jobs>/.notify`, so the
supervisor and a conductor calling at once never double-send: the state is re-read inside the
lock; the send itself happens outside it. Each (job, channel) is tracked on its own and handled
one at a time: claim it (an in-flight attempt stamped when the send starts), send, record the
result at once.
A failed channel is not marked as sent and is retried at most every `RETRY_S` (also with
remind_hours 0), without repeating the channels that did deliver. A claim left in flight by a
crashed caller counts as failed after `CLAIM_STALE_S`.

Everything that touches the world (runner, HTTP opener, clock, platform) is injectable.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import registry
from .lock import LockTimeout, job_lock
from .timeutil import utcnow

STATE_DIR = ".notify"
STATE_NAME = "state.json"
RETRY_S = 600           # a failed send is retried at most this often
CLAIM_STALE_S = 120     # an in-flight claim older than this counts as failed
WEBHOOK_TIMEOUT_S = 10
RUNNER_TIMEOUT_S = 15
LOCK_WAIT_S = 30
TITLE = "Atta"
WAITING_STAGES = ("needs-human", "needs-info", "awaiting-merge")
MAX_CAUSE = 200

_WINDOWS_TOAST = (
    "$ErrorActionPreference='Stop';"
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
    "ContentType = WindowsRuntime] | Out-Null;"
    "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
    "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
    "$n=$x.GetElementsByTagName('text');"
    "$n.Item(0).AppendChild($x.CreateTextNode($env:ATTA_NOTIFY_TITLE)) | Out-Null;"
    "$n.Item(1).AppendChild($x.CreateTextNode($env:ATTA_NOTIFY_BODY)) | Out-Null;"
    "$t=[Windows.UI.Notifications.ToastNotification]::new($x);"
    "$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show($t)")


# ------------------------------------------------------------------ what waits

def clean(text) -> str:
    """One line without control characters (NUL included): safe as argv, env and JSON text."""
    return " ".join("".join(" " if ord(c) < 32 or ord(c) == 127 else c
                            for c in str(text or "")).split())


def _one_line(text, limit: int = MAX_CAUSE) -> str:
    line = clean(text)
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def _question(job_dir: Path) -> str | None:
    """What the Exploradora asks: the Summary of intake.md, else the first line of its body
    (the text after the KEY: value header)."""
    from . import board
    text = board._read_text(job_dir / "intake.md")
    if not text:
        return None
    found = board.summary(text)
    if found:
        return found
    body = text.split("\n\n", 1)[1] if "\n\n" in text else ""
    for line in body.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return None


def cause_line(job: dict, job_dir: Path) -> str:
    """One line about why the job waits; the needs-human one is the board's «te necesita» line."""
    stage = job["stage"]
    if stage == "needs-human":
        reason = _one_line(job.get("human_reason"))
        return f"te necesita: {reason}" if reason else "te necesita una decisión"
    if stage == "needs-info":
        ask = _one_line(_question(job_dir))
        return f"la Exploradora pregunta: {ask}" if ask else "la Exploradora pregunta"
    return "PR listo para tu merge"


def waiting(jobs_dir, project_name: str, now: datetime | None = None) -> list[dict]:
    """The jobs of a project that wait for a person: needs-human, needs-info, awaiting-merge."""
    from . import board
    now = now or utcnow()
    jobs, _warnings = board.collect(Path(jobs_dir), now)
    found = []
    for job in jobs:
        if job["stage"] not in WAITING_STAGES:
            continue
        job_dir = Path(jobs_dir) / job["id"]
        url = job.get("pr_url") if job["stage"] == "awaiting-merge" and job.get("pr_url") \
            else job.get("issue_url") or job.get("pr_url")
        found.append({
            "project": project_name, "job": job["id"], "issue": job.get("issue"),
            "title": job.get("title"), "stage": job["stage"],
            "author": None if job.get("author_is_bot") else job.get("author") or None,
            "since": job.get("stage_since"), "cause": cause_line(job, job_dir),
            "url": url, "issue_url": job.get("issue_url"), "pr_url": job.get("pr_url"),
        })
    return found


def board_url(port) -> str:
    return f"http://127.0.0.1:{port}/"


def who(wait: dict, mentions: dict | None = None) -> str:
    """` @login` of the ticket's author, or ` <@ID>` (Slack) when `notify.mentions` maps it
    (logins compare case-insensitively); empty without an author."""
    author = wait.get("author")
    if not author:
        return ""
    for login, member in (mentions or {}).items():
        if login.casefold() == author.casefold():
            return f" <@{member}>"
    return f" @{author}"


def message(wait: dict, board_link: str, mentions: dict | None = None) -> str:
    """The notice as one line: «atta-video #21 @ana: la Exploradora pregunta: …» + links."""
    ref = f"#{wait['issue']}" if wait.get("issue") is not None else wait["job"]
    parts = [f"{wait['project']} {ref}{who(wait, mentions)}: {wait['cause']}"]
    if wait.get("url"):
        parts.append(wait["url"])
    parts.append(f"Hormiguero: {board_link}")
    return " — ".join(parts)


def payload(wait: dict, board_link: str, mentions: dict | None = None) -> dict:
    """Webhook body (Slack shows `text`). Only metadata: no file content, no secrets."""
    return {"text": message(wait, board_link, mentions),
            "atta": {"project": wait["project"], "job": wait["job"], "issue": wait.get("issue"),
                     "author": wait.get("author"), "stage": wait["stage"], "cause": wait["cause"], "url": wait.get("url"),
                     "board_url": board_link}}


# ------------------------------------------------------------------ channels

def mask_url(url: str | None) -> str:
    """scheme://host…: enough to recognise the webhook, never the secret path."""
    if not url:
        return "—"
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname or '?'}…"


def _text(text) -> str:
    """Control characters out, but keep the newline that separates the cause from the link."""
    return "\n".join(clean(part) for part in str(text or "").split("\n"))


def _markup(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def system_command(title: str, body: str, platform: str | None = None):
    """(argv, extra env) of the system notification for this OS; the text is never part of a
    script string. None for an unsupported system."""
    platform = platform or sys.platform
    title, body = _text(title), _text(body)
    if platform == "darwin":
        return ["osascript", "-e", "on run argv",
                "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
                "-e", "end run", body, title], {}
    if platform.startswith("linux"):
        # notify-send renders a small markup language: escape it
        return ["notify-send", "--app-name=Atta", "--", _markup(title), _markup(body)], {}
    if platform in ("win32", "cygwin"):
        return (["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_TOAST],
                {"ATTA_NOTIFY_TITLE": title, "ATTA_NOTIFY_BODY": body})
    return None


def send_system(title: str, body: str, *, runner=subprocess.run, which=shutil.which,
                platform: str | None = None) -> tuple[bool, str]:
    command = system_command(title, body, platform)
    if command is None:
        return False, "este sistema no tiene notificaciones que Atta conozca"
    argv, extra = command
    if which(argv[0]) is None:
        return False, f"no encontré «{argv[0]}» para mostrar la notificación"
    env = {**os.environ, **extra} if extra else None
    try:
        done = runner(argv, env=env, capture_output=True, timeout=RUNNER_TIMEOUT_S)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}"
    if getattr(done, "returncode", 1) != 0:
        return False, f"{argv[0]} salió con código {done.returncode}"
    return True, ""


def send_webhook(url: str, data: dict, *, opener=urllib.request.urlopen) -> tuple[bool, str]:
    """POST `data` as JSON. The detail never contains the URL."""
    try:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json; charset=utf-8", "User-Agent": "atta-notify"})
        with opener(req, timeout=WEBHOOK_TIMEOUT_S) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
    except urllib.error.HTTPError as exc:
        return False, f"el webhook respondió {exc.code}"
    except Exception as exc:  # never let a channel stop the caller; the URL may be in str(exc)
        return False, type(exc).__name__
    if not isinstance(code, int) or not 200 <= code < 300:
        return False, f"el webhook respondió {code}"
    return True, ""


class Channels:
    """The enabled channels of a notify config, with injectable world access."""

    def __init__(self, settings: dict, *, runner=subprocess.run, opener=urllib.request.urlopen,
                 which=shutil.which, platform: str | None = None):
        self.settings = settings
        self._runner, self._opener, self._which, self._platform = runner, opener, which, platform

    def names(self) -> list[str]:
        out = []
        if self.settings.get("system"):
            out.append("sistema")
        if self.settings.get("webhook"):
            out.append("webhook")
        return out

    def send_one(self, channel: str, wait: dict, board_link: str) -> tuple[bool, str]:
        """Send through one channel; never raises."""
        try:
            if channel == "sistema":
                ref = f"#{wait['issue']}" if wait.get("issue") is not None else wait["job"]
                body = f"{wait['project']} {ref}{who(wait)}: {wait['cause']}"
                if wait.get("url"):
                    body += f"\n{wait['url']}"
                return send_system(TITLE, body, runner=self._runner, which=self._which,
                                   platform=self._platform)
            return send_webhook(self.settings["webhook"], payload(wait, board_link, self.settings.get("mentions")),
                                opener=self._opener)
        except Exception as exc:
            return False, type(exc).__name__

    def send(self, wait: dict, board_link: str) -> dict[str, tuple[bool, str]]:
        """{channel: (ok, detail)} for every enabled channel."""
        return {name: self.send_one(name, wait, board_link) for name in self.names()}


def send_test(settings: dict, project: str, board_link: str, **world) -> dict[str, tuple[bool, str]]:
    """A test notice through every enabled channel (`atta watch notify --test`)."""
    wait = {"project": project, "job": "prueba", "issue": None, "stage": "test",
            "cause": "esto es una prueba de aviso de Atta", "url": None}
    return Channels(settings, **world).send(wait, board_link)


# ------------------------------------------------------------------ dedupe state

def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return {k: v for k, v in jobs.items() if isinstance(v, dict)} if isinstance(jobs, dict) else {}


def _save_state(path: Path, jobs: dict) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"jobs": jobs}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _due(entry: dict | None, now: float, remind_hours: float) -> bool:
    """Whether one channel's record asks for a send now (entry None: never tried)."""
    if not entry:
        return True
    attempt = entry.get("attempt_at")
    if isinstance(attempt, (int, float)):
        gap = CLAIM_STALE_S if entry.get("inflight") else RETRY_S
        if now - attempt < gap:
            return False             # someone is sending, or a failure is too recent
    sent = entry.get("sent_at")
    if not isinstance(sent, (int, float)):
        return True                  # never delivered: retry
    return remind_hours > 0 and now - sent >= remind_hours * 3600


def _channel_entries(entry: dict | None, episode: str) -> dict:
    if not entry or entry.get("episode") != episode or not isinstance(entry.get("channels"), dict):
        return {}                    # a new wait resets every channel
    return {k: dict(v) for k, v in entry["channels"].items() if isinstance(v, dict)}


def notify_project(jobs_dir, project_name: str, *, settings: dict | None = None,
                   board_port: int | None = None, now: datetime | None = None,
                   channels: Channels | None = None, log: Callable[[str], None] | None = None,
                   clock: Callable[[], datetime] | None = None) -> list[dict]:
    """Send the notices that are due for one project; returns the waits delivered through at
    least one channel. Never raises for a channel or state failure: it is logged.

    One (job, channel) at a time: claim it under the lock (an in-flight record stamped with the
    clock at that moment, after re-reading the state), send outside the lock, record the result
    under the lock. So a stale claim can only ever cover the single send that was in progress.
    `now` is when the pass started (what `waiting` sees); `clock` stamps claims and results
    (default: `now` when given, else the real clock)."""
    log = log or (lambda _msg: None)
    jobs_dir = Path(jobs_dir)
    if settings is None or board_port is None:
        reg = registry.load()
        settings = reg["notify"] if settings is None else settings
        board_port = reg["board_port"] if board_port is None else board_port
    channels = channels or Channels(settings)
    enabled = channels.names()
    if not enabled or not jobs_dir.is_dir():
        return []                  # nothing recorded while off: enabling later notifies once
    start = now or utcnow()
    clock = clock or ((lambda: now) if now is not None else utcnow)
    link = board_url(board_port)
    remind = settings.get("remind_hours", registry.DEFAULT_REMIND_HOURS)
    state_dir = jobs_dir / STATE_DIR
    state_path = state_dir / STATE_NAME
    delivered: dict[str, dict] = {}

    def failed(what: str, exc) -> list[dict]:
        log(f"aviso: no pude {what} el estado de avisos de {project_name} "
            f"({type(exc).__name__}); no mando avisos en esta vuelta")
        return list(delivered.values())

    try:
        state_dir.mkdir(exist_ok=True)
        with job_lock(state_dir, timeout=LOCK_WAIT_S):
            waits = waiting(jobs_dir, project_name, start)
            keep = {w["job"] for w in waits}
            state = {j: e for j, e in _load_state(state_path).items() if j in keep}
            _save_state(state_path, state)             # drop jobs that no longer wait
    except LockTimeout:
        log(f"aviso: el estado de avisos de {project_name} está ocupado; lo intento en la "
            "próxima vuelta")
        return []
    except OSError as exc:
        return failed("preparar", exc)

    for wait in waits:
        episode = f"{wait['stage']}@{wait['since'] or ''}"
        for channel in enabled:
            try:
                with job_lock(state_dir, timeout=LOCK_WAIT_S):       # 1. claim
                    state = _load_state(state_path)                  # fresh view of the others
                    entry = state.get(wait["job"])
                    records = _channel_entries(entry, episode)
                    stamp = clock().timestamp()
                    if not _due(records.get(channel), stamp, remind):
                        continue
                    record = records.get(channel) or {"sent_at": None, "count": 0}
                    records[channel] = dict(record, attempt_at=stamp, inflight=True)
                    state[wait["job"]] = {"episode": episode, "channels": records}
                    _save_state(state_path, state)
            except LockTimeout:
                log(f"aviso: el estado de avisos de {project_name} está ocupado; lo intento "
                    "en la próxima vuelta")
                return list(delivered.values())
            except OSError as exc:
                return failed("anotar", exc)
            ok, detail = channels.send_one(channel, wait, link)      # 2. send, no lock held
            if ok:
                log(f"aviso enviado: canal {channel}, proyecto {project_name}, "
                    f"job {wait['job']}")
            else:
                log(f"aviso: canal {channel} falló ({detail}); proyecto {project_name}, "
                    f"job {wait['job']}")
            if ok:
                delivered[wait["job"]] = wait
            try:
                with job_lock(state_dir, timeout=LOCK_WAIT_S):       # 3. record
                    state = _load_state(state_path)
                    entry = state.get(wait["job"])
                    record = (entry or {}).get("channels", {}).get(channel) \
                        if entry and entry.get("episode") == episode else None
                    if record is not None:                # else the wait ended meanwhile
                        record["inflight"] = False
                        if ok:
                            record.update(sent_at=clock().timestamp(),
                                          count=int(record.get("count") or 0) + 1)
                        _save_state(state_path, state)
            except LockTimeout:
                log(f"aviso: no pude anotar el resultado de {project_name}; si el intento "
                    "queda sin cerrar, se reintenta pasados 2 min")
                return list(delivered.values())
            except OSError as exc:
                return failed("anotar", exc)
    return list(delivered.values())
