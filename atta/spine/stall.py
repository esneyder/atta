"""Jobs sin avance (A1, S7): a running stage whose agent outlived its limit, read-only.

`atta status`, `atta queue`, the board and `atta doctor` show the same message for a job whose
current stage has run longer than the limit of that stage (`timeouts.limits`: the defaults and
`stage_timeouts_s` of atta/config.json). The clock starts when its pending agent started
(job.json `pending_agent[].at`, an entry of the current stage written at or after `stage_since`)
and, with no such entry, at `stage_since`. Exactly at the limit is not stalled (`timeouts.expired`
also uses `>`). Terminal stages, the stages that wait for a person and the stages without a limit
(gate, merging) are never stalled. Nothing here writes a job file; the caller passes `now`
(timeutil.utcnow in the commands, a fixed clock in tests).
"""

from __future__ import annotations

from datetime import datetime

from . import machine, timeouts
from .timeutil import from_iso, seconds_between

WAITING = frozenset({"needs-info", "needs-human", "awaiting-merge"})


def format_seconds(secs) -> str:
    """The duration format of `atta status` (TIEMPO): `45 s`, `3 min 5 s`, `2 h 4 min`."""
    secs = max(int(secs), 0)
    if secs < 60:
        return f"{secs} s"
    if secs < 3600:
        return f"{secs // 60} min {secs % 60} s"
    return f"{secs // 3600} h {secs % 3600 // 60} min"


def _since(job: dict) -> str | None:
    """The ISO instant the running stage's work started, None when the job has no usable one."""
    try:
        stage_since = job["stage_since"]
        floor = from_iso(stage_since)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    starts = []
    for entry in timeouts._entries(job):
        try:
            if from_iso(entry["at"]) >= floor:
                starts.append((from_iso(entry["at"]), entry["at"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return min(starts)[1] if starts else stage_since


def check(job: dict, cfg: dict, now: datetime) -> dict | None:
    """{"elapsed_s", "limit_s"} when the job is stalled, else None. Pure."""
    stage = job.get("stage")
    if not isinstance(stage, str) or stage in machine.TERMINAL or stage in WAITING:
        return None
    limit = timeouts.limits(cfg).get(stage)
    if not isinstance(limit, int) or isinstance(limit, bool):
        return None
    since = _since(job)
    if since is None:
        return None
    elapsed = int(seconds_between(since, now))  # whole seconds, like the message shows
    if elapsed <= limit:
        return None
    return {"elapsed_s": elapsed, "limit_s": limit}


def message(stall: dict) -> str:
    return (f"sin avance hace {format_seconds(stall['elapsed_s'])} "
            f"(límite {format_seconds(stall['limit_s'])}): retómalo con /atta run o atta work")
