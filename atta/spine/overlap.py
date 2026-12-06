"""C3: jobs that share files do not build at the same time. Pure except `verdicts`.

When a job is about to start building, its spec's `FILES:` is compared with the `FILES:` of the
jobs that already have open work (partners). A shared file makes it wait, like BLOCKED-BY, until
the partner is merged or rejected; `scope.overlap` (`wait` default, `warn`, `off`) decides.

Partners of a job: non-terminal jobs in build, gate, review, approve, merging or awaiting-merge,
and needs-human ones that escalated from build or later (their PR is still open). A partner in
build that has not started building yields to the lower issue number (a tie goes to the first
one); a job that already started building is never held, so a rework round never gets stuck.
Test files count and so does every other shared file (no hub exception, S5).

    verdict = overlap.check(job, job_list, files_of)   # None: free to build
    # else {"action": "wait", "reason": "<Spanish>", "blockers": [issue numbers], "files": [...]}
"""

from __future__ import annotations

from pathlib import Path

from . import deps, machine, risk, scope
from .paths import WORKTREES_DIR

BUILD = "build"
CLAIM = "build_claimed_at"  # job.json: `atta next` decided this job builds (see next._overlap)
PARTNER_STAGES = frozenset({"build", "gate", "review", "approve", "merging", "awaiting-merge"})


def mode_of(cfg: dict) -> str:
    """`scope.overlap` of the config (wait, warn or off)."""
    return (cfg.get("scope") or {}).get("overlap", "wait")


def started(job: dict, has_worktree: bool = False) -> bool:
    """True when the job already began building: it has a worktree, the Cortadora was launched,
    or a build round already ran (rework or human return to build). A claim (`build_claimed_at`,
    written by `atta next` in the same critical section that approved the start, before it hands
    out the worktree step) counts too: the worktree may not exist yet."""
    if has_worktree or job.get("worktree") or job.get(CLAIM):
        return True
    rounds = job.get("total_rounds")
    if isinstance(rounds, int) and not isinstance(rounds, bool) and rounds > 0:
        return True
    pending = job.get("pending_agent")
    return any(isinstance(e, dict) and e.get("stage") == BUILD
               for e in (pending if isinstance(pending, list) else [pending]))


def _order(job: dict) -> tuple:
    issue = job.get("issue")
    return (issue if isinstance(issue, int) and not isinstance(issue, bool) else float("inf"),
            job.get("id") or "")


def _waits_on(partner: dict, job: dict, index: dict) -> bool:
    """True when `partner` waits (BLOCKED-BY, directly or through other pending jobs) for `job`:
    holding `job` back for it would be a wait in both directions."""
    target, seen, todo = job.get("issue"), set(), [partner]
    while todo:
        for n in deps.blocked_by(todo.pop()):
            if n == target:
                return True
            nxt = index.get(n)
            if n not in seen and nxt is not None and deps.state(n, index) == deps.PENDING:
                seen.add(n)
                todo.append(nxt)
    return False


def is_partner(job: dict, partner: dict, partner_started: bool, index: dict | None = None) -> bool:
    """True when `partner`'s open work stops `job` (see the module doc). An unstarted partner in
    build that waits for `job` itself through BLOCKED-BY never does (no mutual wait)."""
    if partner.get("id") == job.get("id"):
        return False
    stage = partner.get("stage")
    if stage == "needs-human":
        return partner.get(machine.ESCALATED_FROM, BUILD) in machine.HUMAN_ROUND_FROM
    if stage not in PARTNER_STAGES:
        return False
    if stage == BUILD and not partner_started:
        # two unstarted jobs: the lower issue goes first, unless it waits for this one
        return _order(partner) < _order(job) and not _waits_on(partner, job, index or {})
    return True


def _both(mine: str, other: str) -> str | None:
    """The file named by both entries (the more specific one), None when they do not meet."""
    if mine == other or scope.matches(mine, [other]):
        return mine
    if scope.matches(other, [mine]):
        return other
    return None


def shared(files, other_files) -> list[str]:
    """Entries of `files` (in order, no repeats) that meet an entry of `other_files`: equal
    paths, or a glob or `folder/` on either side (conservative)."""
    out: list[str] = []
    for mine in files or []:
        mine = mine.strip()
        for other in other_files or []:
            other = other.strip()
            hit = _both(mine, other)
            if hit and hit not in out:
                out.append(hit)
                break
    return out


def _issues(numbers: list[int]) -> str:
    refs = [f"#{n}" for n in numbers]
    return refs[0] if len(refs) == 1 else f"{', '.join(refs[:-1])} y {refs[-1]}"


def reason(blockers: list[int], files: list[str]) -> str:
    """«espera a #61: comparte calc.py, tests/test_calc.py.»"""
    verb = "comparte" if len(blockers) == 1 else "comparten"
    return f"espera a {_issues(blockers)}: {verb} {', '.join(files)}."


def warning(job: dict, blockers: list[int], files: list[str]) -> str:
    """The one-time stderr line of `scope.overlap: warn`."""
    verb = "tiene" if len(blockers) == 1 else "tienen"
    return (f"Aviso: el issue #{job.get('issue')} comparte {', '.join(files)} con "
            f"{_issues(blockers)}, que {verb} trabajo abierto; con scope.overlap en warn "
            "no espera y puede haber conflicto al sincronizar.")


def check(job: dict, job_list: list[dict], files_of: dict, worktrees=frozenset()) -> dict | None:
    """The verdict for `job` (None: free). `files_of`: {job id: FILES entries}; `worktrees`: ids
    of jobs with a worktree folder. Only a job in build that has not started can be held."""
    if job.get("stage") != BUILD or started(job, job.get("id") in worktrees):
        return None
    mine = files_of.get(job.get("id")) or []
    if not mine:
        return None
    blockers: list[int] = []
    found: list[str] = []
    index = deps.by_issue(job_list)
    for partner in sorted(job_list, key=_order):
        if not is_partner(job, partner, started(partner, partner.get("id") in worktrees), index):
            continue
        hit = shared(mine, files_of.get(partner.get("id")) or [])
        if not hit:
            continue
        if isinstance(partner.get("issue"), int) and partner["issue"] not in blockers:
            blockers.append(partner["issue"])
        found += [f for f in hit if f not in found]
    if not found or not blockers:
        return None
    ordered = [f for f in mine if f in found] + [f for f in found if f not in mine]
    return {"action": "wait", "reason": reason(blockers, ordered), "blockers": blockers,
            "files": ordered}


def verdicts(jobs_root, job_list: list[dict], project_root, only=None) -> dict[str, dict]:
    """{job id: verdict} for the jobs in build that are held (`only`: just these ids). Reads
    every job's spec `FILES:` (risk.load_history; fail-open) and the worktree folders."""
    candidates = [j for j in job_list if j.get("stage") == BUILD and (only is None or j["id"] in only)]
    if not candidates:
        return {}
    history = risk.load_history(jobs_root)
    files_of = {e["id"]: e["files"] for e in history}
    base = Path(project_root) / WORKTREES_DIR
    trees = frozenset(j["id"] for j in job_list if (base / j["id"]).is_dir())
    out = {}
    for job in candidates:
        verdict = check(job, job_list, files_of, trees)
        if verdict is not None:
            out[job["id"]] = verdict
    return out
