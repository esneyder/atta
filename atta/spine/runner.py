"""Headless agent runner for `atta work` (A3 T2, S2-S4). Stdlib only; does not decide the pipeline.

`run_agent` runs `claude -p --agent <agent> --model <model> [--allowedTools Bash] --output-format json
--permission-mode acceptEdits --no-session-persistence <prompt>` in `root` (stdin closed, with a
timeout; never `--bare`, which skips the hooks and with them the guard). `claude` is
`$ATTA_CLAUDE` when set (a path; a `.py` runs with this Python, how tests inject a fake) or
`claude` from the PATH; with `atta account link` it runs with the factory's own account
(accounts.py). `run_group` runs several in parallel and returns the results in order.

The outcome is one of STATUSES, read from the JSON `claude` prints (spike L4: `result`, `is_error`,
`subtype`, `terminal_reason`, `api_error_status`, `permission_denials`, `total_cost_usd`), the exit
code and the timeout:
  ok           ran to the end (the agent may still have refused: read the artifacts, not only this);
  model-failed `reason` is quota | rate-limit | network, exactly what `atta model-failed` accepts;
  guard-deny   the guard itself denies a denied tool call (see below); the job must stop;
  timeout      killed after `timeout_s`;
  error        anything else: missing agent, malformed or empty JSON, non-zero exit, API error.
Order: timeout, model-failed, guard-deny, error, ok.

model-failed (S4: never for other errors) needs `terminal_reason == "api_error"`. Anything else
(max_turns, a plain error, clean JSON with a non-zero exit, stderr warnings, missing/malformed
JSON even with connection wording in stderr) is `error`: wording is never scanned outside an
api_error. Then `api_error_status` (an int, or a string of digits) decides: 429 rate-limit, 402
quota, 500-599 network, anything else (404, 400, 401, 403, bool, float, junk) `error`. With no
status, only explicit wording in `result`/stderr counts: usage/quota limit or credit balance
(quota), rate limit / too many requests (rate-limit), overloaded or connection-level failures
(network); context-length and auth wording, and anything unmatched, are `error`, not network.
(Statuses other than 404 are not measured live, L4: revisit with a real capture.)

Guard denies: live `permission_denials` entries carry only `tool_name`, `tool_use_id` and
`tool_input` (L7), never the hook's reason. So each denied entry is re-evaluated through the guard
(`guard.decide`, root resolved from cwd as the hook does) with the payload the hook got (cwd = root, `agent_type` = the agent, mode
acceptEdits, no `agent_id`); a deny (or ask) is a guard deny and keeps the guard's message in
`Result.detail`. A denial the guard allows is Claude's own and stays in
`Result.permission_denials` with status `ok`. If the guard evaluation raises, the result is `error`.
The reply (`Result.reply`) is the JSON `result` text.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from . import accounts, guard

ENV_VAR = "ATTA_CLAUDE"
STATUSES = ("ok", "model-failed", "guard-deny", "timeout", "error")
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_KILL_GRACE_S = 5

_QUOTA = re.compile(r"usage limit|quota|credit balance|insufficient (?:credit|fund)", re.I)
_RATE = re.compile(r"rate[ _-]?limit|too many requests", re.I)
_NETWORK = re.compile(r"overloaded|connection (?:error|refused|reset|closed|timed out|failed)|"
                      r"econn\w+|enotfound|etimedout|network (?:error|unreachable)|fetch failed|"
                      r"socket hang up|request timed out|unable to connect|service unavailable",
                      re.I)
_NOT_MODEL = re.compile(r"too long|context|api key|/login|authenticat|unauthori[sz]ed|"
                        r"invalid x-api-key", re.I)


class Spawn(NamedTuple):
    agent: str
    model: str
    prompt: str


@dataclass(frozen=True)
class Result:
    agent: str
    status: str
    reason: str | None = None  # quota | rate-limit | network, only when status is model-failed
    reply: str = ""            # the JSON `result` text (the Exploradora's reply)
    detail: str = ""           # why, for error / timeout / guard-deny / model-failed
    returncode: int | None = None
    cost_usd: float | None = None
    permission_denials: tuple = ()
    guard: str = ""           # the guard's message when it denied something on a run that failed


def command() -> list[str]:
    """argv prefix that runs claude: $ATTA_CLAUDE (a .py runs with this interpreter) or `claude`."""
    exe = (os.environ.get(ENV_VAR) or "").strip() or "claude"
    if exe.lower().endswith(".py"):
        return [sys.executable, exe]
    return [exe]


_AGENT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*\Z")


def declares_bash(root, agent: str) -> bool:
    """Whether the installed agent `<root>/.claude/agents/<agent>.md` lists Bash in the `tools:`
    line of its front matter. Only a plain agent name is looked up (never a path)."""
    if not isinstance(agent, str) or not _AGENT_NAME.match(agent):
        return False
    try:
        text = (Path(root) / ".claude" / "agents" / f"{agent}.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, _, value = line.partition(":")
        if key.strip() == "tools":
            return "Bash" in [t.strip() for t in value.split(",")]
    return False


def build_argv(agent: str, model: str, prompt: str, bash: bool = False) -> list[str]:
    """`--permission-mode acceptEdits` only approves file edits: a headless run has nobody to
    approve a shell command, so an agent that declares Bash also gets `--allowedTools Bash`.
    The guard's PreToolUse hooks still run and deny what Atta forbids. The flag goes before
    another option because `--allowedTools` takes a variadic list."""
    if prompt.startswith("-"):  # never argv-interpretable as a flag
        prompt = " " + prompt
    allowed = ["--allowedTools", "Bash"] if bash else []
    return [*command(), "-p", "--agent", agent, "--model", model, *allowed,
            "--output-format", "json", "--permission-mode", "acceptEdits",
            "--no-session-persistence", prompt]


def _is_windows() -> bool:
    return os.name == "nt"


def own_group_kwargs() -> dict:
    """Popen options that put a child in its own session (POSIX) / process group (Windows), so a
    terminal's Ctrl+C (SIGINT to the foreground group) does not reach it."""
    if _is_windows():
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP",
                                         _CREATE_NEW_PROCESS_GROUP)}
    return {"start_new_session": True}


def _kill(proc: subprocess.Popen) -> None:
    """Kill `proc` and its children: the process group on POSIX, `taskkill /T /F` on Windows
    (falling back to killing only the direct process)."""
    try:
        if _is_windows():
            try:
                done = subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                      capture_output=True, timeout=_KILL_GRACE_S)
                if done.returncode == 0:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def _status(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        return int(value.strip())
    return None


def _model_failure(data: dict, stderr: str) -> str | None:
    """quota | rate-limit | network, only for an `api_error` run (see module docstring)."""
    if data.get("terminal_reason") != "api_error":
        return None
    raw = data.get("api_error_status")
    if raw is not None:
        status = _status(raw)
        if status == 429:
            return "rate-limit"
        if status == 402:
            return "quota"
        if status is not None and 500 <= status <= 599:
            return "network"
        return None
    text = f"{data.get('result') or ''}\n{stderr}"
    if _NOT_MODEL.search(text):
        return None
    for reason, pattern in (("quota", _QUOTA), ("rate-limit", _RATE), ("network", _NETWORK)):
        if pattern.search(text):
            return reason
    return None


def _guard_denial(root, agent: str, denials, job_id=None) -> str | None:
    """The guard's message when it denies any denied entry (re-evaluated as the hook saw it,
    with the agent's ATTA_JOB_ID when it was bound to a job: C5)."""
    kw = {"environ": dict(os.environ, **{guard.JOB_ENV: job_id})} if job_id else {}
    for entry in denials:
        if not isinstance(entry, dict):
            continue
        hook = {"hook_event_name": "PreToolUse", "tool_name": entry.get("tool_name"),
                "tool_input": entry.get("tool_input"), "cwd": str(root), "agent_type": agent,
                "permission_mode": "acceptEdits"}
        # No explicit root: the guard resolves it from cwd exactly as the live hook does
        # (a job worktree climbs to the main checkout's config; $ATTA_PROJECT is honoured).
        got = guard.decide(hook, **kw)
        if got:
            return got[1]
    return None


def classify(agent: str, returncode: int, stdout: str, stderr: str, root=None,
             job_id=None) -> Result:
    """Result of a finished run (see module docstring for the rules)."""
    root = Path(root) if root is not None else Path.cwd()
    try:
        data = json.loads(stdout)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        why = (stderr or stdout or "").strip()
        return Result(agent, "error", returncode=returncode,
                      detail=f"claude (exit {returncode}) no devolvió JSON: {why[:500]}".rstrip(": "))
    reply = data.get("result") if isinstance(data.get("result"), str) else ""
    denials = data.get("permission_denials")
    denials = tuple(denials) if isinstance(denials, list) else ()
    cost = data.get("total_cost_usd")
    cost = float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None
    common = dict(reply=reply, returncode=returncode, cost_usd=cost, permission_denials=denials)
    failed = bool(data.get("is_error")) or returncode != 0 or data.get("terminal_reason") == "api_error"
    if failed:
        reason = _model_failure(data, stderr)
        if reason:
            return Result(agent, "model-failed", reason=reason, detail=reply or stderr.strip(),
                          **common)
    try:
        denied = _guard_denial(root, agent, denials, job_id)
    except Exception as exc:  # never `ok` when the guard could not be asked
        return Result(agent, "error", detail=f"No se pudo consultar el guard sobre una "
                      f"denegación ({type(exc).__name__}: {exc}).", **common)
    if failed:  # a crashed run stays an error; the denial rides along (never `ok`, never a pass)
        return Result(agent, "error", detail=(reply or stderr.strip()
                                              or f"claude salió con código {returncode}"),
                      guard=denied or "", **common)
    if denied:
        return Result(agent, "guard-deny", detail=denied, **common)
    return Result(agent, "ok", **common)


def run_agent(root, agent: str, model: str, prompt: str, timeout_s: float,
              job_id=None) -> Result:
    argv = build_argv(agent, model, prompt, bash=declares_bash(root, agent))
    popen_kw = own_group_kwargs()
    # U9: only the conductor launches agents; its pid lets their `atta next`/`save-artifact` calls
    # pass the single-conductor refusal (work.CONDUCTOR_ENV).
    env = dict(os.environ, ATTA_CONDUCTOR=str(os.getpid()))
    # C5: the guard lets an agent bound to a job write only that job's worktree and artifacts.
    env.pop(guard.JOB_ENV, None)
    if job_id:
        env[guard.JOB_ENV] = str(job_id)
    # The factory's own account (`atta account link`); without a link the env is unchanged. An
    # accounts.json that cannot be read fails the run instead of falling back to your session.
    try:
        env = accounts.factory_env(env, "claude")
    except accounts.AccountsError as exc:
        return Result(agent, "error", detail=f"Cuenta de la fábrica: {exc}")
    try:
        proc = subprocess.Popen(argv, cwd=str(Path(root)), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", env=env, **popen_kw)
    except FileNotFoundError:
        return Result(agent, "error", detail=f"No se encontró claude ({argv[0]}).")
    except OSError as exc:
        return Result(agent, "error", detail=f"No se pudo ejecutar claude: {exc}.")
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            proc.communicate(timeout=_KILL_GRACE_S)
        except (subprocess.TimeoutExpired, OSError):
            pass
        return Result(agent, "timeout", detail=f"{agent} no terminó en {timeout_s:g} s.")
    return classify(agent, proc.returncode, stdout or "", stderr or "", root, job_id)


def run_group(root, agents, timeout_s: float, job_id=None) -> list[Result]:
    """Run every `(agent, model, prompt)` in parallel; wait for all; results in the same order."""
    spawns = [Spawn(*a) for a in agents]
    if not spawns:
        return []
    with ThreadPoolExecutor(max_workers=len(spawns)) as pool:
        futures = [pool.submit(run_agent, root, s.agent, s.model, s.prompt, timeout_s,
                               job_id=job_id)
                   for s in spawns]
        return [f.result() for f in futures]
