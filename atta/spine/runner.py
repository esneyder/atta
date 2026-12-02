"""Headless agent runner for `atta work` (A3 T2, S2-S4). Stdlib only; does not decide the pipeline.

`run_agent` runs `claude -p --agent <agent> --model <model> --output-format json
--permission-mode acceptEdits --no-session-persistence <prompt>` in `root` (stdin closed, with a
timeout; never `--bare`, which skips the hooks and with them the guard). `claude` is
`$ATTA_CLAUDE` when set (a path; a `.py` runs with this Python, how tests inject a fake) or
`claude` from the PATH. `run_group` runs several in parallel and returns the results in order.

The outcome is one of STATUSES, read from the JSON `claude` prints (spike L4: `result`, `is_error`,
`subtype`, `terminal_reason`, `api_error_status`, `permission_denials`, `total_cost_usd`), the exit
code and the timeout:
  ok           ran to the end (the agent may still have refused: read the artifacts, not only this);
  model-failed `reason` is quota | rate-limit | network, exactly what `atta model-failed` accepts;
  guard-deny   a permission denial carries the guard's signature «Atta» (the guard signs every
               reason «Atta», see guard.SIGNATURE); the job must stop;
  timeout      killed after `timeout_s`;
  error        anything else: missing agent, malformed or empty JSON, non-zero exit, API error.
Order: timeout, model-failed, guard-deny, error, ok.

ASSUMPTIONS (L4 could not trigger these errors; revisit with a real capture): an API error
(`is_error` or non-zero exit, or `terminal_reason` api_error) is a model failure when
`api_error_status` is 429 (rate-limit), 402 (quota) or 500-599 (network), or, whatever the status,
when `result`/stderr read like quota / usage limit / credit balance (quota), rate limit / too many
requests (rate-limit) or connection / network / timeout / overloaded (network); with
`terminal_reason` api_error and no status at all it is network. Any other status (404 model not
found, 400, 401, 403) is `error`, never a model failure. A guard deny leaves rc 0 and
`is_error` false, so it is read from `permission_denials`; any other denial stays `ok` and is
exposed in `Result.permission_denials`. The reply (`Result.reply`) is the JSON `result` text.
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

ENV_VAR = "ATTA_CLAUDE"
STATUSES = ("ok", "model-failed", "guard-deny", "timeout", "error")
GUARD_SIGNATURE = "«Atta»"
_KILL_GRACE_S = 5

_QUOTA = re.compile(r"quota|usage limit|credit balance|billing|insufficient (?:credit|fund)",
                    re.I)
_RATE = re.compile(r"rate[ _-]?limit|too many requests|\b429\b", re.I)
_NETWORK = re.compile(r"connection|network|econn|enotfound|etimedout|timed? ?out|socket|"
                      r"fetch failed|overloaded|unreachable|service unavailable", re.I)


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


def command() -> list[str]:
    """argv prefix that runs claude: $ATTA_CLAUDE (a .py runs with this interpreter) or `claude`."""
    exe = (os.environ.get(ENV_VAR) or "").strip() or "claude"
    if exe.lower().endswith(".py"):
        return [sys.executable, exe]
    return [exe]


def build_argv(agent: str, model: str, prompt: str) -> list[str]:
    return [*command(), "-p", "--agent", agent, "--model", model, "--output-format", "json",
            "--permission-mode", "acceptEdits", "--no-session-persistence", prompt]


def _kill(proc: subprocess.Popen) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        pass


def _model_failure(data: dict, stderr: str) -> str | None:
    status = data.get("api_error_status")
    status = status if isinstance(status, int) and not isinstance(status, bool) else None
    if status == 429:
        return "rate-limit"
    if status == 402:
        return "quota"
    if status is not None and 500 <= status <= 599:
        return "network"
    if status is not None:
        return None
    text = f"{data.get('result') or ''}\n{stderr}"
    for reason, pattern in (("quota", _QUOTA), ("rate-limit", _RATE), ("network", _NETWORK)):
        if pattern.search(text):
            return reason
    return "network" if data.get("terminal_reason") == "api_error" else None


def _guard_denials(denials) -> bool:
    return any(GUARD_SIGNATURE in json.dumps(d, ensure_ascii=False) for d in denials)


def classify(agent: str, returncode: int, stdout: str, stderr: str) -> Result:
    """Result of a finished run (see module docstring for the rules)."""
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
    if _guard_denials(denials):
        return Result(agent, "guard-deny", detail="el guard de Atta negó una acción", **common)
    if failed:
        return Result(agent, "error", detail=(reply or stderr.strip()
                                              or f"claude salió con código {returncode}"), **common)
    return Result(agent, "ok", **common)


def run_agent(root, agent: str, model: str, prompt: str, timeout_s: float) -> Result:
    argv = build_argv(agent, model, prompt)
    popen_kw = {"start_new_session": True} if os.name == "posix" else {}
    try:
        proc = subprocess.Popen(argv, cwd=str(Path(root)), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", **popen_kw)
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
    return classify(agent, proc.returncode, stdout or "", stderr or "")


def run_group(root, agents, timeout_s: float) -> list[Result]:
    """Run every `(agent, model, prompt)` in parallel; wait for all; results in the same order."""
    spawns = [Spawn(*a) for a in agents]
    if not spawns:
        return []
    with ThreadPoolExecutor(max_workers=len(spawns)) as pool:
        futures = [pool.submit(run_agent, root, s.agent, s.model, s.prompt, timeout_s)
                   for s in spawns]
        return [f.result() for f in futures]
