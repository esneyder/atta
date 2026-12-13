"""GitHub flow of a job (F2 T3): queue, start, refresh, worktree, publish, comment, label and safe
merge.

Commands are exposed through `register(subparsers)`; cli.py wires them. Each handler takes
`(args, cfg, jobs)` like the F1 commands and returns the exit code: 0 ok, 1 negative verdict
(merge did not go through: conflict, Filtro, gh), 2 refused or usage error. Errors are printed
in Spanish to stderr by the handler itself.

Branch policy (arquitectura §12, D3): every push goes through branches.check_push_target with an
explicit `refs/heads/<b>:refs/heads/<b>` refspec and never `--force` or `+refspec`. The only
exception (S3) is the spine pushing a job's own work branch `atta/<id>` (`branches.work_branch`)
from merge, handoff and their resumes when the Cortadora rebased over the spine's own last push:
origin's tip (freshly fetched) is not an ancestor of the local branch and equals the job's
`pushed_sha` (job.json, set after every spine push of the branch):
`--force-with-lease=refs/heads/<b>:<pushed_sha>`, recorded as a `force_push` event (branch, old,
new). Any commit the spine did not push (origin ahead, a different tip, a job without
`pushed_sha`) is never overwritten: `push_lease_rejected` event and needs-human, no push. If
someone pushes after the fetch the lease fails the same way, no retry. The integration
branch, forbidden branches, any other branch and `publish` keep the plain fast-forward push, and
agents never force (the guard denies `--force*`). Every PR create/merge goes
through branches.check_pr_base with the PR's real `baseRefName`; `gh pr merge` uses
`--match-head-commit` with the sha that passed `merge-checks` after syncing with develop.

Closing the loop on GitHub (T11): `publish` announces a new PR on the issue (Cortadora), and a
successful `merge` closes the issue with the Reina's comment (GitHub only honours «Closes #n» on
the default branch), removes the queue label, deletes the remote `atta/<id>` through
`delete_remote_branch` (the one deletion Atta runs; agents never can, the guard denies it) and
removes the local worktree and branch when clean. Those post-merge steps only warn: the merge
already happened, so they exit 0 and are listed under `## Avisos` in merge.md. Each step is
isolated (any exception is a warning, never a traceback) and runs after merge.md and the
`merging → merged` advance, which happen as soon as GitHub confirms the merge.

PR body (K16, T7b): a new PR's body is the packaged `templates/pr-body.md` filled from the round's
build.md: `## Summary`, `## Changes` (cross-checked with `git diff --name-only
<origin/integration>...HEAD`, the file list of `git diff --stat`: files missing from either side
are listed under a warning line), `## Tests`, `## Acceptance` and `Closes #<issue>`. Without
build.md, with any of those sections empty or missing, or without the template, the body is the
previous one-line text. An existing PR is never edited.

Memory travels in the PR (M2 J2, S8): after the Reina's APPROVE and before the Filtro of the merge
(`_sync_gate_push`, so it also covers `handoff` and the resume of an interrupted merge) the spine
harvests the job's `PREVENTION:` lines into `atta/memory/lessons/<slug>.md`, writes the journal
`atta/journal/<job>.md` INSIDE the job worktree and makes ONE commit on `atta/<id>` with the trailer
`Atta-Spine: journal`, touching only those two folders (`_spine_commit`). Its sha goes to job.json
(`spine_commit`, and `spine_commits` for every one the job made). The Filtro excludes it from
protected_paths, FILES: (K8) and the K7 «diff changed» comparison only when the sha is recorded,
the trailer is there and it touches nothing else (gate.spine_exempt_paths); merge-checks run on that
final sha and the merge stays at it (K6). Idempotent: nothing to commit means no commit (a commit
the spine made but could not record before dying is adopted through `spine_pending`). A harvest or
git failure is a warning (`## Avisos`), never a block, and leaves the worktree as it was. A legacy
untracked `atta/memory/lessons.md` of the main checkout is converted inside that same commit. When
the sync with the base conflicts ONLY in spine files, the spine takes the base's version and its
own commit regenerates them on top (event `sync_spine_regen`), without sending the job to build.
Once the job is merged, the post-merge tail refreshes the main checkout, retires the legacy file
(renamed `lessons.md.migrated`) when the base already has every lesson, and runs the ratchet.

Safe sync (F3.x, K7/S4/S2): `_sync_gate_push` captures the job's own diff
(`git diff origin/<integration>...HEAD`, per file, hunk numbers and `index` ids stripped, context
lines kept) before the fetch and after a clean merge. Same diff → merge-checks, push, merge or
handoff as always. Different → the sync commit is pushed, decision.md is retired, a `sync_diff`
event (before/after ids, paths, via) is appended and the job goes back to `review`. A conflict
aborts the merge, writes `feedback-<k>.md` for the Cortadora, appends `sync_conflict` and the job
goes to `build`. In `awaiting-merge`, GitHub's `mergeable: CONFLICTING` does the same (UNKNOWN keeps
waiting). All of it is bounded by `sync_attempts` (machine.py); with no room left a conflict or a
changed diff fails like any merge failure (needs-human). Exit 0: it is progress, not a failure.

Resumable merge (L22): `atta merge` on a job in `merging` asks GitHub. MERGED at the sha recorded
in this stage's merge-checks.md → merge.md, merged and the post-merge steps; OPEN → continue
from the merge step (sync and Filtro again only if HEAD moved); CLOSED or another sha →
needs-human. On a merged job it is a no-op. `atta next` in `merging` runs it again.

Delivery by risk (S13): above `delivery.auto_merge_up_to` `atta next` runs `atta handoff` instead
of `atta merge`: the same identity checks, sync with develop, `merge-checks` and push as a merge
(so the person reviews exactly what lands), then the PR leaves draft and the job goes
`approve → awaiting-merge`; a failure in any of those essential steps → needs-human (handoff.md
`HANDOFF: FAIL` plus merge.md FAIL, as before). Then, non-essential (L31): the Reina comments on
the PR and the issue gets `labels.needs_review`; their failures are warnings (stderr and
`## Avisos` in handoff.md `HANDOFF: READY`), never an escalation. Every Atta label add creates the
label when the repository lacks it (init's LABEL_STYLE) and retries once.

Handoff recovery (L31): `atta handoff` on a needs-human job retakes it only when
`next.handoff_recovery` accepts it (a handoff escalated it, the latest archived decision is an
APPROVE newer than the last entry into approve, HEAD is the commit that passed merge-checks) and
the PR is open from atta/<id> into the integration branch: then the gated sha is pushed (a no-op
when origin has it), the PR leaves draft if needed, the job goes `needs-human → awaiting-merge`
and the non-essential steps run again, removing `labels.needs_human`. Otherwise exit 2 and
nothing changes. `atta merge` on `awaiting-merge` asks GitHub: OPEN → keeps waiting (exit 0, no
change); MERGED into the integration branch → merge.md DONE with the merged head sha (not
necessarily the Filtro's: the person may push fixes) and the same post-merge steps, also removing
`labels.needs_review`; CLOSED, another base or another head → needs-human. `awaiting-merge` holds
no `concurrency` slot; `atta queue` lists it as `resume` so `/atta run` checks it each pass.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import contextlib
import os
import re
import shutil
import subprocess
import sys
import threading
import tempfile
from pathlib import Path

from . import baseline, branches, config, deps, factory, feedback, fresh, gate, github, intake, issue, journal, machine, memory, overlap, project, stall, voice
from .board import summary as artifact_summary
from .github import GhError
from .ids import InvalidId, job_id as make_job_id
from .events import append_event
from .initcmd import LABEL_STYLE
from . import lock
from .lock import BUSY_EXIT, LockBusy, LockTimeout, base_lock, git_lock, job_lock
from .next import _fresh, build_section_map, handoff_recovery
from .store import JOB_FILE, JobStore, StoreError, _replace
from .timeutil import to_iso, utcnow

OK, NEGATIVE, REFUSED = 0, 1, 2

# C7: waits (seconds) for the lock per base branch and for the short git lock. Lock order, always:
# base lock → job lock → git lock (see lock.py). The base lock is never held while waiting for a
# person or an LLM: merge, handoff, rework and the sync with the base do neither.
BASE_LOCK_WAIT_S = 300.0
GIT_LOCK_WAIT_S = lock.GIT_LOCK_WAIT_S


_post = threading.local()   # `deferred`: post-merge tail queued while the base lock is held;
#                             `warnings`: spine-commit warnings of this command (J2)


def _spine_warn(message: str) -> None:
    if getattr(_post, "warnings", None) is None:
        _post.warnings = []
    _post.warnings.append(message)


def _take_spine_warnings() -> list[str]:
    taken, _post.warnings = list(getattr(_post, "warnings", None) or []), []
    return taken


def _base_lock(jobs: JobStore, cfg: dict):
    """Merges, rework and the sync toward one base branch (integration_branch) go one at a time.
    Waits up to BASE_LOCK_WAIT_S, then LockBusy (exit 3, nothing written by this command)."""
    return base_lock(jobs.root, cfg["integration_branch"], timeout=BASE_LOCK_WAIT_S)


def _git_lock(jobs: JobStore):
    """Short lock around git commands that touch the main checkout (fetch, worktree, branch)."""
    return git_lock(jobs.root, timeout=GIT_LOCK_WAIT_S)
GIT_TIMEOUT_S = 600
WORKTREES_DIR = ".worktrees"
DECISION_FILE = "decision.md"
MERGE_FILE = "merge.md"
HANDOFF_FILE = "handoff.md"
DEFAULT_MERGE_METHOD = "merge"  # local fallback for config key `merge_method`
WAITING_HUMAN = frozenset({"needs-info", "needs-human"})
AWAITING_MERGE = "awaiting-merge"
# Stages that do not hold a `concurrency` slot: a person has the next move.
NO_SLOT = WAITING_HUMAN | {AWAITING_MERGE}
RUNNING = frozenset(machine.STAGES) - machine.TERMINAL - NO_SLOT
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
PR_BODY_TEMPLATE = "pr-body.md"
PR_BODY_SECTIONS = ("Summary", "Changes", "Tests", "Acceptance")
_TEMPLATE_COMMENT = re.compile(r"\A\s*<!--.*?-->\s*", re.S)
_CHANGE_PATH = re.compile(r"^\s*[-*]\s+`?([^\s`]+)`?")


class FlowError(RuntimeError):
    """A refused flow command (exit 2) or a failed git step."""


def _fork_message(number) -> str:
    return (f"El PR #{number} viene de otro repositorio (fork); Atta solo trabaja con ramas de "
            "este repositorio.")


class _MergeFailure(Exception):
    def __init__(self, reason: str, code: int = NEGATIVE):
        super().__init__(reason)
        self.reason, self.code = reason, code


def _err(message: str) -> None:
    print(message, file=sys.stderr)


# ---------------------------------------------------------------- git

def git(cwd, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """Run `git -C <cwd> <args>` (argument list, no prompts); FlowError on failure if `check`."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                              env=env, timeout=GIT_TIMEOUT_S)
    except FileNotFoundError:
        raise FlowError("No se encontró git en el PATH.") from None
    except subprocess.TimeoutExpired:
        raise FlowError(f"git {args[0]} no terminó en {GIT_TIMEOUT_S} s.") from None
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
        raise FlowError(f"git {args[0]} falló: {detail}")
    return proc


def _push(worktree: Path, branch: str, cfg: dict, *, job: dict | None = None,
          jobs: JobStore | None = None, lease: bool = True) -> None:
    """Push `branch` to origin under the branch policy: explicit refspec, never `--force`.

    With `job` and `jobs` and the job's own work branch (S3) the spine records `pushed_sha` in
    job.json after every push and, unless `lease` is False (publish), decides from origin's
    freshly fetched tip R, the local tip L and the recorded `pushed_sha` P:
    R == L: nothing to push. R ancestor of L: plain fast-forward push. L ancestor of R, or
    diverged with R != P (or no P): origin holds commits the spine did not push, so never force,
    needs-human. Diverged with R == P (the Cortadora rebased over our own last push): leased push
    on P. Any other branch, or no job, keeps the plain push.
    """
    branches.check_push_target(branch, cfg)
    spec = f"refs/heads/{branch}:refs/heads/{branch}"
    owned = (job is not None and jobs is not None
             and branches.owns_work_branch(branch, job["id"], cfg))
    if owned and lease:
        remote = git(worktree, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
        if remote:
            with (_git_lock(jobs) if jobs is not None else contextlib.nullcontext()):
                git(worktree, "fetch", "origin",
                    f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
            tip = git(worktree, "rev-parse", "--verify",
                      f"refs/remotes/origin/{branch}").stdout.strip()
            local = git(worktree, "rev-parse", "--verify", f"refs/heads/{branch}").stdout.strip()
            if tip == local:
                return
            behind = git(worktree, "merge-base", "--is-ancestor", tip, local, check=False)
            if behind.returncode == 1:  # origin's tip is not an ancestor of the local branch
                pushed = jobs.load(job["id"]).get("pushed_sha")
                ahead = git(worktree, "merge-base", "--is-ancestor", local, tip,
                            check=False).returncode == 0
                if ahead or not pushed or pushed != tip:
                    _foreign_commits(branch, pushed, tip, local, job, jobs)
                _push_leased(worktree, branch, spec, pushed, local, job, jobs)
                return
    git(worktree, "push", "origin", spec)
    if owned:
        _record_pushed(jobs, job["id"], git(worktree, "rev-parse", "--verify",
                                            f"refs/heads/{branch}").stdout.strip())


def _record_pushed(jobs: JobStore, jid: str, sha: str) -> None:
    """Remember the sha the spine last pushed to the job's branch (the basis of a later lease)."""
    _update(jobs, jid, pushed_sha=sha)


def _foreign_commits(branch: str, pushed: str | None, tip: str, local: str, job: dict,
                     jobs: JobStore):
    """Origin's branch holds something the spine did not push: record it and stop, no push."""
    append_event(jobs.job_dir(job["id"]), {
        "ts": to_iso(utcnow()), "job": job["id"], "event": "push_lease_rejected",
        "branch": branch, "expected": pushed, "actual": tip, "local": local})
    raise _MergeFailure(voice.push_foreign_commits(branch, pushed, tip, local))


def _push_leased(worktree: Path, branch: str, spec: str, expected: str, local: str,
                 job: dict, jobs: JobStore) -> None:
    """The Cortadora rebased over the spine's own last push (`expected`, also origin's tip):
    `--force-with-lease=<ref>:<that sha>`. Never a bare force and never a fresher lease: if
    someone pushed after the fetch the push fails and the job escalates."""
    job_dir = jobs.job_dir(job["id"])
    proc = git(worktree, "push", f"--force-with-lease=refs/heads/{branch}:{expected}", "origin",
               spec, check=False)
    if proc.returncode != 0:
        now = git(worktree, "ls-remote", "origin", f"refs/heads/{branch}",
                  check=False).stdout.split()
        actual = now[0] if now else None
        if actual == expected:
            detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
            raise FlowError(f"git push falló: {detail}")
        append_event(job_dir, {"ts": to_iso(utcnow()), "job": job["id"],
                               "event": "push_lease_rejected", "branch": branch,
                               "expected": expected, "actual": actual, "local": local})
        raise _MergeFailure(voice.push_lease_rejected(branch, expected, actual, local))
    append_event(job_dir, {"ts": to_iso(utcnow()), "job": job["id"], "event": "force_push",
                           "branch": branch, "old": expected, "new": local})
    _record_pushed(jobs, job["id"], local)


def push_after_gate(cfg: dict, jobs: JobStore, job: dict, wt, commit: str) -> str | None:
    """S2 (bucle-revision): a passing gate of a job whose PR is still OPEN pushes the job's own
    branch so the PR and its CI show the commit that passed. One `gh pr view` (cheap next to a
    gate run; `job.pr` stays set after a merge or close, so it is the only way to know the PR is
    open). Plain push of `atta/<id>` only (never the integration or a forbidden branch, never
    force, never another branch). A non-fast-forward or any failure never stops the job: it
    records `gate_push_failed` and returns the warning text. None when nothing was pushed or the
    push worked (`gate_push` event)."""
    if not job.get("pr"):
        return None
    jid, branch = job["id"], job.get("branch")
    job_dir = jobs.job_dir(jid)

    def failed(reason: str) -> str:
        message = f"Aviso: no pude subir la rama {branch} al PR #{job['pr']}: {reason}"
        append_event(job_dir, {"ts": to_iso(utcnow()), "job": jid, "event": "gate_push_failed",
                               "branch": branch, "sha": commit, "reason": reason})
        return message

    try:
        if not (isinstance(branch, str) and branches.owns_work_branch(branch, jid, cfg)):
            return None
        state = github.merge_state(job["pr"])
        _check_pr(state, branch, cfg)
    except GhError as exc:  # A4: not silent, the PR on GitHub may be behind
        reason = (str(exc).strip().splitlines() or ["gh falló"])[0]
        message = f"Aviso: no pude comprobar el PR #{job['pr']}: {reason}; la rama no se subió."
        _safe_event(job_dir, {"ts": to_iso(utcnow()), "job": jid, "event": "gate_push_failed",
                              "branch": branch, "sha": commit, "reason": message})
        return message
    except (_MergeFailure, branches.BranchRefused):
        return None  # not an open PR of this job's branch (merged, closed, other): no push
    try:
        tip = git(wt, "rev-parse", "--verify", "-q", f"refs/heads/{branch}",
                  check=False).stdout.strip()
        if tip != commit:
            return failed(f"la rama no apunta al commit que pasó el Filtro ({commit[:7]}).")
        proc = git(wt, "push", "origin", f"refs/heads/{branch}:refs/heads/{branch}", check=False)
    except FlowError as exc:
        return failed(str(exc))
    if proc.returncode != 0:
        return failed(_push_reason(proc))
    # A5: the branch is already on GitHub; a failure recording it is a warning, never a failed gate.
    try:
        _record_pushed(jobs, jid, commit)
        append_event(job_dir, {"ts": to_iso(utcnow()), "job": jid, "event": "gate_push",
                               "branch": branch, "sha": commit})
    except (LockTimeout, OSError, StoreError) as exc:
        return (f"Aviso: la rama {branch} se subió al PR #{job['pr']}, pero no pude registrarlo "
                f"({exc}).")
    return None


def _safe_event(job_dir, event: dict) -> None:
    try:
        append_event(job_dir, event)
    except (LockTimeout, OSError):
        pass


def _push_reason(proc) -> str:
    """The line of git's output that says why the push failed: `! [rejected]`, `error:` or
    `fatal:` before any hint; the last line when none of them is there."""
    lines = [ln.strip() for ln in (proc.stderr or proc.stdout or "").splitlines() if ln.strip()]
    for prefix in ("! [", "error:", "fatal:"):
        for line in lines:
            if line.startswith(prefix):
                return line
    return lines[-1] if lines else f"git push salió con {proc.returncode}"


def delete_remote_branch(cwd, jid: str, branch: str, cfg: dict) -> None:
    """Delete origin's `atta/<jid>` after its merge: only this job's work branch, never the
    integration or a forbidden branch (same policy as a push), by its full ref."""
    expected = branches.work_branch(jid, cfg)
    if branch != expected:
        raise FlowError(f"La rama {branch} no es la rama de trabajo de {jid}; no la borro.")
    branches.check_push_target(branch, cfg)
    git(cwd, "push", "origin", "--delete", f"refs/heads/{branch}")


# ---------------------------------------------------------------- job helpers

def _update(jobs: JobStore, jid: str, **fields) -> dict:
    """Set job fields under the job lock (reload, change, atomic save)."""
    with job_lock(jobs.job_dir(jid)):
        job = jobs.load(jid)
        job.update(fields)
        jobs.save(job)
        return job


def _worktree(job: dict) -> Path:
    path = job.get("worktree")
    if not path or not Path(path).is_dir():
        raise FlowError(f"El job {job['id']} no tiene worktree; corre `atta worktree {job['id']}`.")
    return Path(path)


def _all_jobs(jobs: JobStore) -> list[dict]:
    return [jobs.load(jid) for jid in jobs.list_ids()]


def _job_for_issue(job_list: list[dict], number: int) -> dict | None:
    """The job of an issue: a non-terminal one first, else the most recent."""
    return deps.job_for_issue(job_list, number)


# ---------------------------------------------------------------- queue

def _running(job_list: list[dict], blocked=()) -> int:
    """Jobs holding a `concurrency` slot: not terminal, not waiting for a person and not
    stopped by BLOCKED-BY (`blocked`: job ids, see `_blocked`)."""
    return sum(1 for j in job_list if j["stage"] in RUNNING and j["id"] not in blocked)


def _blocked(job_list: list[dict], closed=None) -> dict[str, dict]:
    """{job id: deps verdict} for running jobs whose BLOCKED-BY stops them (F4 S7)."""
    index = deps.by_issue(job_list)
    out = {}
    for j in job_list:
        if j["stage"] in RUNNING:
            verdict = deps.check(j, index, closed)
            if verdict is not None:
                out[j["id"]] = verdict
    return out


def _overlaps(args, cfg: dict, jobs: JobStore, job_list: list[dict]) -> dict[str, dict]:
    """C3: {job id: verdict} of the jobs in build held for sharing FILES: with a job that has open
    work; {} unless `scope.overlap` is wait."""
    if overlap.mode_of(cfg) != "wait":
        return {}
    return overlap.verdicts(jobs.root, job_list, args.root)


def _issue_closed(open_numbers=()):
    """closed(number) for deps: open queue issues need no call; others ask gh once each. An
    issue gh cannot read counts as open, so its dependents keep waiting."""
    known = {n: False for n in open_numbers}

    def closed(number: int) -> bool:
        if number not in known:
            try:
                data = github.view_issue(number)
            except GhError:
                known[number] = False
            else:
                known[number] = str(data.get("state", "OPEN")).upper() != "OPEN"
        return known[number]

    return closed


def author_answered(data: dict, operator_login: str | None) -> bool:
    """True when the issue author commented after the last Atta comment (the Exploradora's
    question: the operator's comment with the marker). No Atta comment means no question yet."""
    author = github.login_of(data.get("author"))
    kept = github.filter_comments(data.get("comments"), author, operator_login)
    asked = [i for i, c in enumerate(kept) if c["author"] == github.ATTA_AUTHOR]
    if not asked or not author:
        return False
    return any(c["author"] == author for c in kept[asked[-1] + 1:])


def plan_queue(issues: list[dict], job_list: list[dict], cfg: dict,
               answered=None, closed=None, overlaps=None) -> list[dict]:
    """Rows {action, issue, title, job, stage, reason}; action is new|resume|wait|hold|skip.

    Jobs in running stages (not terminal, not waiting for a human) hold the `concurrency` slots,
    even when their issue left the queue; each `new` takes one. A needs-info job is `resume`
    (and takes a slot) only when `answered(number)` says the author answered the Exploradora;
    otherwise it is `wait`. needs-human jobs are `hold`. awaiting-merge jobs are `resume` without
    taking a slot: `atta merge` checks whether the person merged the PR (S13). A running job
    whose BLOCKED-BY is not merged is `wait` (a rejected blocker or a cycle: `hold`) and frees
    its slot; `closed(number)` says whether a blocker's issue is closed (F4 S7, `deps`). An issue
    with no job whose body says «Depende de #n» gets the same `wait`/`hold` (U4 S4), takes no slot
    and creates no job; the order stays the issue number (S1). `overlaps` ({job id: verdict},
    `overlap.verdicts`, C3) holds a job in build that shares FILES: with a job that has open work:
    the same `wait`, no slot. D5 (S4): when the issues that could start belong to more than one
    author, the free slots go round-robin by author (`_turn_order`) and the `new` rows come in that
    order (rows keep the issue-number order; each `new` row carries `turn`, its 1-based start
    order); with one author the turn is the issue-number order. Each row carries `author`.
    """
    cap = cfg["concurrency"]
    blocked = {**(overlaps or {}), **_blocked(job_list, closed)}
    running = _running(job_list, blocked)
    index = deps.with_candidates(issues, deps.by_issue(job_list))  # U4: body dependencies
    hold_labels = [cfg["labels"]["needs_human"], cfg["labels"]["needs_info"]]
    rows = []
    candidates = []  # D5: (number, author) of the issues that could start but for the cupo
    resumed = []  # D5: authors of answered needs-info jobs that take a slot
    granted = 0
    for it in sorted(issues, key=lambda i: i["number"]):
        number = it["number"]
        job = _job_for_issue(job_list, number)
        row = {"issue": number, "title": it.get("title"), "job": None, "stage": None,
               "author": github.login_of(it.get("author")) or
               (github.login_of(job.get("author")) if job else None)}
        if job is not None:
            stage = job["stage"]
            row.update(job=job["id"], stage=stage)
            if stage in machine.TERMINAL:
                row.update(action="skip", reason=f"el job ya terminó ({stage}).")
            elif stage == "needs-info":
                if not (answered and answered(number)):
                    row.update(action="wait",
                               reason="espera la respuesta del autor del issue (needs-info).")
                elif running < cap:
                    row.update(action="resume",
                               reason="el autor respondió (needs-info): toca atta refresh.")
                    running += 1
                    resumed.append(row["author"] or "")
                else:
                    row.update(action="wait", reason=f"el autor respondió, pero sin cupo: "
                                                     f"{running} de {cap} jobs corriendo.")
            elif stage == AWAITING_MERGE:
                row.update(action="resume", reason=f"espera que mergees el PR #{job.get('pr')}: "
                                                   "toca atta merge.")
            elif stage in WAITING_HUMAN:
                row.update(action="hold", reason=f"espera a una persona ({stage}).")
            elif job["id"] in blocked:
                verdict = blocked[job["id"]]
                row.update(action=verdict["action"], reason=verdict["reason"])
            else:
                row.update(action="resume", reason=f"en curso en la etapa {stage}.")
        else:
            labels = github.labels_of(it)
            held = next((lb for lb in hold_labels if lb in labels), None)
            if held:
                row.update(action="hold", reason=f"tiene la label {held}.")
            elif (verdict := deps.check(index[number], index, closed)) is not None:
                # U4 (S4): «Depende de #n» of the body: no job, no slot.
                row.update(action=verdict["action"], reason=verdict["reason"])
            else:
                candidates.append((number, row["author"] or ""))
                if running < cap:
                    row.update(action="new",
                               reason=f"sin job; hay cupo ({running} de {cap} corriendo).")
                    running += 1
                    granted += 1
                else:
                    row.update(action="wait",
                               reason=f"sin cupo: {running} de {cap} jobs corriendo.")
        rows.append(row)
    return _author_turns(rows, candidates, granted, _busy(job_list, blocked, rows, resumed))


def _busy(job_list: list[dict], blocked, rows: list[dict], extra=()) -> dict[str, int]:
    """D5: running jobs per author (case-folded). A job without `author` counts for the author of
    its issue row, so `--plan` (no backfill) and `queue` agree; `extra` are the authors of the
    answered needs-info jobs that resume."""
    issue_author = {r["issue"]: r["author"] for r in rows}
    busy: dict[str, int] = {}
    for j in job_list:
        if j["stage"] in RUNNING and j["id"] not in blocked:
            who = j.get("author") or issue_author.get(j.get("issue"))
            key = _author_key(who)
            busy[key] = busy.get(key, 0) + 1
    for who in extra:
        key = _author_key(who)
        busy[key] = busy.get(key, 0) + 1
    return busy


def _author_key(author) -> str:
    return (github.login_of(author) or "").casefold()


def _turn_order(candidates: list[tuple[int, str]], busy: dict[str, int]) -> list[int]:
    """D5 (S4): issue numbers in round-robin order by author: the author with fewest jobs running
    first (each pick counts as running), a tie to the one whose oldest candidate is lowest; inside
    an author, ascending number. One author (or none) gives plain ascending order."""
    groups: dict[str, list[int]] = {}
    for number, author in sorted(candidates):
        groups.setdefault(_author_key(author), []).append(number)
    count = {a: busy.get(a, 0) for a in groups}
    order = []
    while any(groups.values()):
        pick = min((a for a in groups if groups[a]), key=lambda a: (count[a], groups[a][0]))
        order.append(groups[pick].pop(0))
        count[pick] += 1
    return order


def _author_turns(rows: list[dict], candidates: list[tuple[int, str]], granted: int,
                  busy: dict[str, int]) -> list[dict]:
    """D5: the free slots (`granted`, as counted in issue order) go to the first candidates of the
    turn order. Rows stay in issue order; the `new` ones carry `turn` (1-based start order).
    Dependencies, overlap and cupo are untouched."""
    by_number = {r["issue"]: r for r in rows}
    new_reasons = [r["reason"] for r in rows if r["action"] == "new"]
    if len({_author_key(a) for _, a in candidates}) < 2:
        for turn, row in enumerate((r for r in rows if r["action"] == "new"), 1):
            row["turn"] = turn
        return rows
    chosen = _turn_order(candidates, busy)[:granted]
    wait_reasons = [by_number[n]["reason"] for n, _ in candidates
                    if by_number[n]["action"] == "wait"]
    for n, _ in candidates:
        row = by_number[n]
        if n in chosen:
            row.update(action="new", reason=new_reasons[chosen.index(n)], turn=chosen.index(n) + 1)
        else:
            row.update(action="wait", reason=wait_reasons[0])
    return rows


def _check_base(args, cfg, jobs: JobStore):
    """H3: (sha, result) of the base a new job would start from, from the cache or by running
    the checks (baseline.py); None when `gate.baseline` is off or there is no base to check.
    A failure of the check itself is a warning, never a reason to stop."""
    try:
        return baseline.ensure(args.root, cfg, jobs_dir=jobs.root)
    except LockBusy as exc:
        # The git lock (not the baseline lock) stayed busy: say so; `enforce` still fails closed.
        print(f"Aviso: no pude chequear la base: {exc}", file=sys.stderr)
        sha = baseline.resolve_sha(args.root, cfg)
        if baseline.mode_of(cfg) == "enforce" and sha:
            return sha, {"sha": sha, "result": baseline.BUSY}
        return None
    except LockTimeout:
        # Only `enforce` (or a refresh) waits for the lock. Fail closed: no new job without
        # the result, and say the check is still running.
        sha = baseline.resolve_sha(args.root, cfg)
        if baseline.mode_of(cfg) == "enforce" and sha:
            return sha, {"sha": sha, "result": baseline.BUSY}
        print("Aviso: no pude chequear la base: otro proceso sigue corriendo el chequeo.",
              file=sys.stderr)
        return None
    except (gate.GateError, OSError) as exc:
        print(f"Aviso: no pude chequear la base: {exc}", file=sys.stderr)
        return None


def _hold_on_red_base(args, cfg, jobs: JobStore, rows: list[dict]) -> None:
    """H3 (S4, S5): before offering new jobs, check the base. `warn` prints the warning on
    stderr and goes on; `enforce` turns every `new` row into `hold` (jobs in progress keep
    their rows: their own Filtro decides)."""
    if not any(r["action"] == "new" for r in rows):
        return
    got = _check_base(args, cfg, jobs)
    if got is None:
        return
    sha, result = got
    if result["result"] == baseline.BUSY:
        reason = (f"{baseline.busy_text(cfg, sha)}; con gate.baseline en enforce no empiezan "
                  "jobs nuevos hasta tener el resultado.")
        for row in rows:
            if row["action"] == "new":
                row.update(action="hold", reason=reason)
                row.pop("turn", None)  # a held row never starts: no turn (T5)
        return
    if result["result"] == baseline.FAIL and baseline.mode_of(cfg) == "enforce":
        reason = (f"{baseline.red_text(cfg, sha, result)}; con gate.baseline en enforce no "
                  "empiezan jobs nuevos (corrige la base y corre atta baseline --refresh).")
        for row in rows:
            if row["action"] == "new":
                row.update(action="hold", reason=reason)
                row.pop("turn", None)  # a held row never starts: no turn (T5)
        return
    line = baseline.warning(cfg, sha, result)
    if line:
        print(line, file=sys.stderr)


# S4 (T2): stages where a person is the one who moves the job; the conductor only asks `atta next`
# (a `wait`) and never spawns or runs anything for them. `awaiting-merge` is not here: the conductor
# polls `atta merge` on it.
WAITING_ON_PERSON = frozenset({"needs-human", "needs-info"})
# Commands that may run beside a conductor on a job waiting on a person, and the stages each one
# accepts. feedback/advance answer the job (both re-check the stage under the job lock); refresh is
# what the conductor itself does for needs-info; label/comment only touch GitHub.
_BESIDE_CONDUCTOR = {
    "feedback": WAITING_ON_PERSON, "advance": WAITING_ON_PERSON, "refresh": frozenset({"needs-info"}),
    "label": WAITING_ON_PERSON, "comment": WAITING_ON_PERSON,
}


def _refuse_beside_conductor(jobs: JobStore, job_id: str | None = None,
                             command: str | None = None) -> None:
    """S5: `/atta run` (queue, start) must not race a running `atta work` on this checkout.

    T2 (S4): with `job_id` and `command`, a job waiting on a person may be answered or touched
    (see `_BESIDE_CONDUCTOR`): the conductor never drives it and the commands lock the job."""
    from . import work  # lazy: work pulls in the runner, which the flow commands do not need
    holder = work.active_conductor(jobs.root)
    if holder is None:
        return
    who = f"(pid {holder.get('pid', '?')}, desde {holder.get('since', '?')})"
    stage = None
    if job_id is not None:
        try:
            stage = jobs.load(job_id)["stage"]
        except (StoreError, InvalidId, OSError, KeyError, ValueError):
            stage = None  # unknown job: the command itself reports it
    if stage is not None and stage in _BESIDE_CONDUCTOR.get(command, ()):
        return
    if work.is_paused(jobs.root):  # still refused, so a pass is in flight
        raise FlowError(f"El conductor `atta work` {who} está en pausa pero termina una vuelta en "
                        "curso: espera a que termine (`atta work --status`) y repite el comando, "
                        "o detenlo.")
    if stage is not None and command in ("feedback", "advance"):
        raise FlowError(f"El conductor `atta work` {who} está llevando el job {job_id} (etapa "
                        f"{stage}): no lo muevas a la vez. Si te espera, pasará a needs-human y "
                        "entonces lo respondes con `atta feedback` o desde el tablero "
                        "(«Responder»); para moverlo ya, pausa con `atta work --pause`, espera a "
                        "que termine la vuelta en curso y repite el comando.")
    raise FlowError(f"Hay un conductor `atta work` en marcha en este checkout (pid "
                    f"{holder.get('pid', '?')}, desde {holder.get('since', '?')}): no corras "
                    "/atta run a la vez. Páusalo con `atta work --pause` o detenlo.")


def _mark_stalled(rows: list[dict], job_list: list[dict], cfg: dict) -> None:
    """A1 (S7): a `resume` row of a job whose stage outlived its limit carries the message in its
    reason and, for --json, `stalled` {elapsed_s, limit_s}. Rows of other jobs are untouched."""
    by_id = {j["id"]: j for j in job_list}
    now = utcnow()
    for row in rows:
        job = by_id.get(row["job"])
        if row["action"] != "resume" or job is None or row["stage"] != job["stage"]:
            continue
        found = stall.check(job, cfg, now)
        if found:
            row.update(reason=f"en curso en la etapa {row['stage']}: {stall.message(found)}.",
                       stalled=found)


def plan_waves(rows: list[dict], issues: list[dict], job_list: list[dict], cfg: dict,
               closed=None) -> dict:
    """U4 (S5): the queue as waves, pure. A wave with `now` true is exactly the rows `atta queue`
    marks `new` («arranca ya»); every later wave takes, up to `concurrency`, the issues whose
    unresolved blockers sit in earlier waves or run (a running job counts as placed). Inside it,
    issues held only by capacity (no pending blocker) form their own wave with `after` [] («cuando
    haya cupo») so they never borrow another issue's blockers; the others carry `after`, the
    blockers of their wave. Also `running` (jobs in flight), `human` (non-terminal jobs that are
    not running: needs-human, needs-info, held by a rejected blocker), `waiting` (blocked by
    something outside the plan) and `held` (cycle, rejected blocker, label)."""
    cap = cfg["concurrency"]
    titles = {i["number"]: i.get("title") or "" for i in issues}
    authors = {r["issue"]: r.get("author") for r in rows}
    index = deps.with_candidates(issues, deps.by_issue(job_list))
    placed = {r["issue"] for r in rows if r["job"] is not None and r["action"] in ("resume", "wait")
              and r["stage"] not in machine.TERMINAL and r["stage"] != "needs-info"}
    running = [{"issue": r["issue"], "title": titles.get(r["issue"], ""), "stage": r["stage"]}
               for r in rows if r["issue"] in placed]
    human = [{"issue": r["issue"], "title": titles.get(r["issue"], ""), "stage": r["stage"]}
             for r in rows if r["job"] is not None and r["issue"] not in placed
             and r["stage"] not in machine.TERMINAL
             and not (r["stage"] == "needs-info" and r["action"] == "resume")]
    running += [{"issue": r["issue"], "title": titles.get(r["issue"], ""), "stage": r["stage"]}
                for r in rows if r["stage"] == "needs-info" and r["action"] == "resume"]
    finished = [{"issue": r["issue"], "title": titles.get(r["issue"], ""), "stage": r["stage"]}
                for r in rows if r["stage"] in machine.TERMINAL]
    first = [r["issue"] for r in sorted((r for r in rows if r["action"] == "new"),
                                        key=lambda r: r.get("turn") or 0)]
    # D5: jobs already running keep their slots in every later wave; the free slots of a wave go
    # by turns, counting them (and nothing else) as running.
    busy: dict[str, int] = {}
    for r in rows:
        if r["issue"] in placed or (r["stage"] == "needs-info" and r["action"] == "resume"):
            key = _author_key(authors.get(r["issue"]))
            busy[key] = busy.get(key, 0) + 1
    waves = [{"wave": 1, "now": True, "issues": first, "after": []}] if first else []
    placed |= set(first)
    held = [{"issue": r["issue"], "reason": r["reason"]} for r in rows
            if r["action"] == "hold" and r["job"] is None]
    stopped = {h["issue"] for h in held}
    rest = [r["issue"] for r in rows if r["job"] is None and r["action"] == "wait"
            and r["issue"] not in stopped]
    while rest:
        ready = []
        for n in rest:
            pending = deps.unresolved(index[n], index, closed)
            if all(b in placed for b in pending):
                ready.append((n, pending))
        pending_of = dict(ready)
        picked = _turn_order([(n, authors.get(n) or "") for n, _ in ready], busy)[:cap]
        ready = [(n, pending_of[n]) for n in picked]
        if not ready:
            break
        free = [n for n, pending in ready if not pending]
        tied = [(n, pending) for n, pending in ready if pending]
        if free:
            waves.append({"wave": len(waves) + 1, "now": False, "issues": free, "after": []})
        if tied:
            after = sorted({b for _, pending in tied for b in pending})
            waves.append({"wave": len(waves) + 1, "now": False, "issues": [n for n, _ in tied],
                          "after": after})
        placed |= {n for n, _ in ready}
        rest = [n for n in rest if n not in placed]
    waiting = []
    for n in rest:
        verdict = deps.check(index[n], index, closed)
        waiting.append({"issue": n, "reason": verdict["reason"] if verdict else
                        next(r["reason"] for r in rows if r["issue"] == n)})
    for w in waves:
        w["issues"] = [{"issue": n, "title": titles.get(n, ""), "author": authors.get(n)}
                       for n in w["issues"]]
    for entry in held + waiting:
        entry["title"] = titles.get(entry["issue"], "")
    return {"waves": waves, "running": running, "human": human, "finished": finished,
            "waiting": waiting, "held": held}


def _print_plan(plan: dict) -> None:
    def ref(i):
        who = f" @{i['author']}" if i.get("author") else ""
        return f"#{i['issue']}{who} {i['title']}".rstrip()

    for r in plan["running"]:
        print(f"En curso: {ref(r)} ({r['stage']})")
    for r in plan["human"]:
        print(f"Esperando a una persona: {ref(r)} ({r['stage']})")
    for r in plan["finished"]:
        print(f"Terminado: {ref(r)} ({r['stage']})")
    for w in plan["waves"]:
        when = ("arranca ya" if w["now"] else
                f"después de {deps._issues(w['after'])}" if w["after"] else "cuando haya cupo")
        print(f"Tanda {w['wave']} ({when}): {', '.join(ref(i) for i in w['issues'])}")
    for h in plan["held"]:
        print(f"Detenido: #{h['issue']} {h['reason']}")
    for h in plan["waiting"]:
        print(f"En espera: #{h['issue']} {h['reason']}")


def _refresh_main_checkout(args, cfg, jobs: JobStore) -> None:
    """U14 (S1): fetch and fast-forward the main checkout before the queue offers work, once per
    `atta queue`. The conductor does it itself at the start of its pass (its `atta queue` child
    carries ATTA_CONDUCTOR and skips it). Notes go to stderr, so `--json` stays clean."""
    if os.environ.get("ATTA_CONDUCTOR"):
        return
    result = fresh.refresh_main(Path(args.root), cfg, jobs_dir=jobs.root)
    fresh.record(jobs.root, result)
    if not result["ok"]:
        print(f"Aviso: no pude actualizar el checkout principal: {result['message']}",
              file=sys.stderr)
    elif result["kind"] == "updated":
        print(f"Aviso: {result['message']}", file=sys.stderr)


def _apply_operator_answers(jobs: JobStore, job_list: list[dict], issue_data=None,
                            stream=None, queue_label: str | None = None) -> None:
    """S5: a needs-human job whose issue or PR has a new comment of the operator is answered
    like `atta feedback` (feedback.submit_comment). Bounded: only needs-human jobs read comments
    (`issue_data` is an issue already read, for `atta refresh`); `gh api user` once; if the
    operator is unknown nothing is applied. Notes go to `stream` (stderr, so `queue --json` stays
    clean; `refresh` passes stdout); failures only warn."""
    stream = stream or sys.stderr
    waiting = [j for j in job_list if j["stage"] == "needs-human"]
    if not waiting:
        return
    try:
        login = github.operator()
    except GhError as exc:
        print(f"Aviso: no sé quién opera Atta, no leo comentarios de needs-human: {exc}",
              file=stream)
        return
    for job in waiting:
        jid = job["id"]
        pick = None
        try:
            data = issue_data if issue_data is not None else github.view_issue(job["issue"])
            # Same rule as `atta refresh`: a closed issue or one out of the queue is not answered.
            if str(data.get("state", "OPEN")).upper() != "OPEN" or (
                    queue_label and queue_label not in github.labels_of(data)):
                print(f"Aviso: el issue #{job['issue']} está cerrado o salió de la cola; no "
                      f"apliqué comentarios del operador a {jid}.", file=stream)
                continue
            found = [("issue", job["issue"], c) for c in data.get("comments") or ()]
            if job.get("pr"):
                found += [("PR", job["pr"], c) for c in github.pr_comments(job["pr"])]
            pick = feedback.operator_answer(jobs.job_dir(jid), login, [c for _, _, c in found],
                                            job)
            if pick is None:
                continue
            where = next((k, n) for k, n, c in found if c is pick)
            path, _, new = feedback.submit_comment(jobs, jid, pick)
        except (GhError, feedback.NotWaiting, machine.Refused, StoreError, LockTimeout,
                OSError) as exc:
            who = f"de @{github.login_of(pick.get('author'))} " if pick else "de respuesta "
            print(f"Aviso: no apliqué el comentario {who}a {jid}: {exc}", file=stream)
            continue
        who = github.login_of(pick.get("author"))
        print(f"Aviso: el comentario de @{who} en el {where[0]} #{where[1]} es la respuesta de {jid}: "
              f"guardado en {path.name}; el job {'va a approve para fusionar' if new['stage'] == 'approve' else 'vuelve a build'}.", file=stream)


def cmd_queue(args, cfg, jobs: JobStore) -> int:
    if not args.plan:
        _refuse_beside_conductor(jobs)
        _refresh_main_checkout(args, cfg, jobs)
    label = cfg["labels"]["queue"]
    operator_login: list[str] = []

    def answered(number: int) -> bool:
        # Only needs-info jobs need the comments: one `gh issue view` each, `gh api user` once.
        if not operator_login:
            operator_login.append(github.operator())
        return author_answered(github.view_issue(number), operator_login[0])

    if baseline.mode_of(cfg) != "off" and not args.plan:
        baseline.backfill(jobs)  # B2: results that arrived since the jobs started
    issues = github.list_issues(label)
    closed = _issue_closed(i["number"] for i in issues)
    job_list = _all_jobs(jobs)
    if not args.plan:
        _backfill_author(jobs, job_list, issues)  # T1: jobs from before `author` existed
        job_list = _all_jobs(jobs)
    if not args.plan:  # S5: answers to needs-human jobs written as comments
        _apply_operator_answers(jobs, job_list, queue_label=label)
        job_list = _all_jobs(jobs)
    rows = plan_queue(issues, job_list, cfg, answered, closed, _overlaps(args, cfg, jobs, job_list))
    if args.plan:  # U4 (S5): read-only preview, no stall marks, no base check, no writes
        if args.json:
            print(json.dumps(plan_waves(rows, issues, job_list, cfg, closed), ensure_ascii=False))
        elif not rows:
            print(f"No hay issues abiertos con la label {label}.")
        else:
            _print_plan(plan_waves(rows, issues, job_list, cfg, closed))
        return OK
    _mark_stalled(rows, job_list, cfg)
    _hold_on_red_base(args, cfg, jobs, rows)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return OK
    if not rows:
        print(f"No hay issues abiertos con la label {label}.")
        return OK
    table = [("ACCIÓN", "ISSUE", "AUTOR", "JOB", "ETAPA", "MOTIVO")]
    table += [(r["action"], f"#{r['issue']}", f"@{r['author']}" if r.get("author") else "-",
               r["job"] or "-", r["stage"] or "-", r["reason"]) for r in rows]
    widths = [max(len(r[i]) for r in table) for i in range(5)]
    for r in table:
        print("  ".join([*(c.ljust(w) for c, w in zip(r, widths)), r[5]]).rstrip())
    return OK


# ---------------------------------------------------------------- start / worktree / publish

def _start_prepare(args, cfg, jobs: JobStore, job_list: list[dict]) -> dict:
    """Every check `start` makes before a job exists; raises FlowError when it must refuse and
    writes nothing. Returns what `_start_create` needs (the issue as read from gh now)."""
    number = args.issue
    held = {**_overlaps(args, cfg, jobs, job_list), **_blocked(job_list, _issue_closed())}
    running, cap = _running(job_list, held), cfg["concurrency"]
    if running >= cap:
        raise FlowError(f"El issue #{number} espera: sin cupo ({running} de {cap} jobs "
                        "corriendo).")
    data = github.view_issue(number)
    if str(data.get("state", "OPEN")).upper() != "OPEN":
        raise FlowError(f"El issue #{number} está cerrado.")
    unverified: list[str] = []
    try:
        own_id = factory.existing_id(jobs.root, args.root)  # an unreadable .factory is an error, not «no id»
    except RuntimeError as exc:
        raise FlowError(str(exc)) from exc
    other = factory.foreign(data.get("comments"), own_id,
                            operator=github.operator_cached(), check_write=True,
                            unverified=unverified)
    if other:  # D6 (S7): detected after the other factory's first comment; nothing is written
        why = (f" No pude verificar los permisos de @{unverified[0]}: cuento su marca."
               if unverified else "")
        raise FlowError(f"#{number}: lo tomó otra fábrica ({other}); en un repositorio corre "
                        f"una sola fábrica.{why} {factory.recovery(jobs.root, args.root)}")
    labels = github.labels_of(data)
    queue_label = cfg["labels"]["queue"]
    if queue_label not in labels:
        raise FlowError(f"El issue #{number} no tiene la label {queue_label}: Atta solo toma "
                        "issues de la cola.")
    for held in (cfg["labels"]["needs_info"], cfg["labels"]["needs_human"]):
        if held in labels:
            raise FlowError(f"El issue #{number} tiene la label {held}: espera a una persona; "
                            "quítala para empezar.")
    depends_on = deps.parse_depends(data.get("body"), number)
    if depends_on:  # U4 (S4): a blocker that is not merged (or closed) stops the start
        index = deps.by_issue(job_list)
        index[number] = {"issue": number, "stage": "new", "depends_on": depends_on}
        verdict = deps.check(index[number], index, _issue_closed())
        if verdict is not None and verdict["action"] == "wait":
            # A cycle among issues without jobs only shows with their bodies: read (`issue view`)
            # those blockers, transitively. A blocker gh cannot read stays a plain wait.
            todo = list(verdict["blockers"])
            while todo:
                n = todo.pop()
                if n in index:
                    continue
                try:
                    body = github.view_issue(n).get("body")
                except GhError:
                    continue
                index[n] = deps.candidate(n, body)
                todo += deps.blocked_by(index[n])
            verdict = deps.check(index[number], index, _issue_closed())
        if verdict is not None:
            if verdict["action"] == "wait":
                many = len(verdict["blockers"]) > 1
                raise FlowError(f"#{number} depende de {deps._issues(verdict['blockers'])}, que "
                                f"todavía no {'están mergeados' if many else 'está mergeado'}: "
                                "no lo arranco.")
            raise FlowError(f"#{number}: {verdict['reason']}")
    comments = github.drop_journal(github.filter_comments(
        data.get("comments"), github.login_of(data.get("author")),
        github.operator_cached() or github.operator()))
    title = data.get("title") or ""
    # H3: the base is checked before a NEW job exists (nothing is stored when `enforce` refuses).
    base = _check_base(args, cfg, jobs)
    if base is not None:
        sha, result = base
        if result["result"] == baseline.BUSY:
            raise FlowError(f"El issue #{number} espera: {baseline.busy_refusal(cfg, sha)}")
        if result["result"] == baseline.FAIL and baseline.mode_of(cfg) == "enforce":
            raise FlowError(f"El issue #{number} espera: {baseline.refusal(cfg, sha, result)}")
        line = baseline.warning(cfg, sha, result)
        if line:
            print(line, file=sys.stderr)
    return {"number": number, "title": title, "data": data, "labels": labels,
            "author": github.login_of(data.get("author")),
            "author_is_bot": github.is_bot_author(data.get("author")),
            "depends_on": depends_on, "comments": comments, "base": base}


AUTHOR_LABEL_COLOR = "ededed"


def _label_author(cfg, number: int, login: str | None, is_bot: bool) -> None:
    """T1: label the issue `<labels.author_prefix><login>`; a failure is a notice, not an error."""
    name = None if is_bot else config.author_label(cfg, login)
    if name is None:
        return
    try:
        github.edit_label(number, "add", name,
                          create=(AUTHOR_LABEL_COLOR, f"Ticket pedido por @{login} (Atta)"))
    except GhError as exc:
        print(f"Aviso: no pude poner la label {name} en el issue #{number}: {exc}",
              file=sys.stderr)


def _backfill_author(jobs: JobStore, job_list: list[dict], items) -> None:
    """T1: set `author` on jobs that lack it, from issues already read (no extra gh call)."""
    authors = {}
    for item in items:
        login = github.login_of(item.get("author"))
        if login and isinstance(item.get("number"), int):
            authors[item["number"]] = (login, github.is_bot_author(item.get("author")))
    for job in job_list:
        found = authors.get(job.get("issue"))
        if job.get("author") or found is None:
            continue
        with job_lock(jobs.job_dir(job["id"])):
            fresh = jobs.load(job["id"])
            if fresh.get("author"):
                continue
            fresh["author"] = found[0]
            if found[1]:
                fresh["author_is_bot"] = True
            jobs.save(fresh)


def _start_create(cfg, jobs: JobStore, prep: dict, job_id: str | None = None) -> dict:
    number, title, data, base = prep["number"], prep["title"], prep["data"], prep["base"]
    job = jobs.create(number, title, data.get("url"), cfg, labels=prep["labels"],
                      depends_on=prep["depends_on"], job_id=job_id, author=prep["author"],
                      author_is_bot=prep["author_is_bot"])
    _label_author(cfg, number, prep["author"], prep["author_is_bot"])
    comments = prep["comments"]
    issue.write_issue_md(jobs.job_dir(job["id"]), number, title, data.get("body"), comments,
                         allowed_authors={c["author"] for c in comments})
    if base is not None:
        if base[1]["result"] == baseline.PENDING:  # B2: a later queue/status backfills it
            baseline.record_base(jobs, job["id"], base[0])
        else:
            baseline.record_job(jobs, job["id"], *base)
    return job


def cmd_start(args, cfg, jobs: JobStore) -> int:
    _refuse_beside_conductor(jobs)
    number = args.issue
    job_list = _all_jobs(jobs)
    existing = _job_for_issue(job_list, number)
    if existing is not None:
        # Resume path: the issue already has a job (also while it waits with a hold label).
        raise FlowError(f"El issue #{number} ya tiene el job {existing['id']}.")
    job = _start_create(cfg, jobs, _start_prepare(args, cfg, jobs, job_list))
    print(job["id"])
    return OK


_ARCHIVE_DIR = ".archive"


def _git_ref_exists(root, ref: str) -> bool:
    return git(root, "rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0


def _remote_branch_exists(root, branch: str) -> bool:
    """One bounded `git ls-remote --heads origin <branch>`; any failure counts as "not found"."""
    try:
        res = git(root, "ls-remote", "--heads", "origin", branch, check=False)
    except Exception:  # noqa: BLE001 - network trouble must not stop a reopen
        return False
    return res.returncode == 0 and bool(res.stdout.strip())


def _free_job_id(args, cfg, jobs: JobStore, old: dict, title: str) -> str:
    """The id of the reopened job: the usual one, or `<id>-rN` while the old job's branch or
    worktree (or any later one's) still exist, so `atta worktree` never collides with them and
    nothing of the old job has to be deleted."""
    base = make_job_id(old["issue"], title)
    n, candidate = 1, base
    while True:
        branch = branches.work_branch(candidate, cfg)
        taken = ((jobs.job_dir(candidate).exists() and candidate != old["id"])
                 or _git_ref_exists(args.root, f"refs/heads/{branch}")
                 or _git_ref_exists(args.root, f"refs/remotes/origin/{branch}")
                 or (Path(args.root) / WORKTREES_DIR / candidate).exists()
                 or (candidate == old["id"] and (old.get("worktree") or old.get("pr")))
                 or _remote_branch_exists(args.root, branch))
        if not taken:
            return candidate
        n += 1
        candidate = f"{base}-r{n}"


def _archive_job(jobs: JobStore, jid: str) -> Path:
    """Move the whole job folder to `<jobs>/.archive/<id>-<UTC stamp>/` (same filesystem:
    one os.replace). Never deletes; never overwrites an earlier archive."""
    root = jobs.root / _ARCHIVE_DIR
    root.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    target, n = root / f"{jid}-{stamp}", 1
    while target.exists():
        n += 1
        target = root / f"{jid}-{stamp}-{n}"
    os.replace(jobs.job_dir(jid), target)
    return target


def cmd_reopen(args, cfg, jobs: JobStore) -> int:
    """S6: archive the rejected job of an issue and create a fresh one exactly as `start` would.
    Every check of `start` runs first: if it would refuse, nothing is moved."""
    _refuse_beside_conductor(jobs)
    number = args.issue
    job_list = _all_jobs(jobs)
    old = _job_for_issue(job_list, number)
    if old is None:
        raise FlowError(f"El issue #{number} no tiene ningún job: usa `atta start {number}`.")
    if old["stage"] == "merged":
        raise FlowError(f"El job {old['id']} del issue #{number} ya está mergeado: no se reabre.")
    if old["stage"] != "rejected":
        raise FlowError(f"El job {old['id']} del issue #{number} está en {old['stage']}, no "
                        "rechazado: `atta reopen` solo reabre jobs rechazados. Para responderle "
                        "usa `atta feedback` o `atta advance`.")
    prep = _start_prepare(args, cfg, jobs, job_list)
    new_id = _free_job_id(args, cfg, jobs, old, prep["title"])
    archive = _archive_job(jobs, old["id"])
    # Only a folder that did not exist before `_start_create` is ours to remove on failure.
    created_dir = not jobs.job_dir(new_id).exists()
    try:
        new = _start_create(cfg, jobs, prep, new_id)
    except BaseException:
        # Put the job back: a failed reopen leaves the issue as it was. The new id had no folder
        # before (`_free_job_id`), so what is there now is only this attempt's partial job.
        if created_dir:
            shutil.rmtree(jobs.job_dir(new_id), ignore_errors=True)
        os.replace(archive, jobs.job_dir(old["id"]))
        raise
    now = to_iso(utcnow())
    append_event(archive, {"ts": now, "job": old["id"], "event": "reopened", "to_job": new["id"],
                           "archive": str(archive)})
    append_event(jobs.job_dir(new["id"]), {"ts": now, "job": new["id"],
                                           "event": "reopened_from", "from_job": old["id"],
                                           "archive": str(archive)})
    print(f"Reabrí #{number}: archivé el job anterior en {archive} y creé {new['id']}.")
    return OK


def _write_issue_md_atomic(job_dir: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".issue.", suffix=".tmp", dir=job_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, job_dir / issue.ISSUE_FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cmd_refresh(args, cfg, jobs: JobStore) -> int:
    """Re-read the issue into issue.md; a needs-info job goes back to intake without the label."""
    job = jobs.load(args.job)
    jid, number = job["id"], job["issue"]
    data = github.view_issue(number)
    if str(data.get("state", "OPEN")).upper() != "OPEN":
        raise FlowError(f"El issue #{number} está cerrado; no actualicé {jid}.")
    queue_label = cfg["labels"]["queue"]
    if queue_label not in github.labels_of(data):
        raise FlowError(f"El issue #{number} ya no tiene la label {queue_label}: salió de la "
                        f"cola; no actualicé {jid}.")
    _backfill_author(jobs, [job], [{**data, "number": number}])
    job = jobs.load(jid)  # the author may have just been filled in: the answer path needs it
    comments = github.drop_journal(github.filter_comments(
        data.get("comments"), github.login_of(data.get("author")),
        github.operator_cached() or github.operator()))
    text = issue.render(number, data.get("title") or job.get("title") or "", data.get("body"),
                        comments, allowed_authors={c["author"] for c in comments})
    job_dir = jobs.job_dir(jid)
    with job_lock(job_dir):
        _write_issue_md_atomic(job_dir, text)
    print(f"issue.md de {jid} actualizado desde el issue #{number}.")
    if job["stage"] == "needs-human":
        _apply_operator_answers(jobs, [job], data, sys.stdout, queue_label)
    if job["stage"] == "needs-info":
        machine.check(job, "intake")
        held = cfg["labels"]["needs_info"]
        # Label first: if advance fails, running refresh again redoes both.
        github.edit_label(number, "remove", held)
        machine.advance(jobs, jid, "intake")
        print(f"{jid} vuelve a intake: la Exploradora lee la respuesta. Label {held} quitada "
              f"del issue #{number}.")
    return OK


def _say_no_scratch(scratch) -> None:
    if scratch is None:
        print(f"Aviso: el proyecto tiene un archivo `{gate.SCRATCH_DIR}`; no creo la carpeta de "
              "borrador. Los agentes no tendrán dónde escribir scripts dentro del worktree.")


def cmd_worktree(args, cfg, jobs: JobStore) -> int:
    job = jobs.load(args.job)
    jid = job["id"]
    if job.get("worktree") and Path(job["worktree"]).is_dir():
        scratch = gate.ensure_scratch(Path(job["worktree"]))
        print(f"El worktree ya existe: {job['worktree']}.")
        _say_no_scratch(scratch)
        return OK
    branch = branches.work_branch(jid, cfg)
    integration = cfg["integration_branch"]
    # Absolute: `atta next` and the guard read job["worktree"] from any cwd.
    path = Path(os.path.abspath(Path(args.root) / WORKTREES_DIR / jid))
    with _git_lock(jobs):
        git(args.root, "fetch", "origin")
        git(args.root, "worktree", "add", "--no-track", "-b", branch, str(path),
            f"origin/{integration}")
    scratch = gate.ensure_scratch(path)  # borrador de los agentes: fuera de git y de los controles
    _update(jobs, jid, worktree=str(path), branch=branch)
    print(f"Worktree listo en {path} (rama {branch}, desde origin/{integration}).")
    _say_no_scratch(scratch)
    return OK


def _fallback_body(job: dict, integration: str) -> str:
    return (f"La Cortadora abre este PR para el issue #{job['issue']}. Se integra solo en "
            f"{integration}, cuando la Reina lo apruebe.\n\nCloses #{job['issue']}")


def _listed_paths(changes: str) -> list[str]:
    """The file of each `- path — what` line of build.md `## Changes`, in order."""
    out: list[str] = []
    for line in changes.splitlines():
        m = _CHANGE_PATH.match(line)
        if m:
            path = m.group(1).replace("\\", "/")
            if path not in out:
                out.append(path)
    return out


def _changes_check(wt: Path, base: str, changes: str) -> str:
    """The warning lines when build.md `## Changes` and the real diff list other files."""
    diff = git(wt, "diff", "--name-only", f"{base}...HEAD", check=False)
    if diff.returncode != 0:
        detail = (diff.stderr or diff.stdout).strip() or f"exit {diff.returncode}"
        return f"⚠️ No se pudo comparar con `git diff --stat {base}...HEAD`: {detail}"
    actual = [p.strip() for p in diff.stdout.splitlines() if p.strip()]
    listed = _listed_paths(changes)
    missing = [p for p in actual if p not in listed]
    extra = [p for p in listed if p not in actual]
    if not missing and not extra:
        return ""
    lines = [f"⚠️ La lista de cambios de build.md no coincide con "
             f"`git diff --stat {base}...HEAD`:"]
    if missing:
        lines.append("- En el diff pero no en build.md: " + ", ".join(f"`{p}`" for p in missing))
    if extra:
        lines.append("- En build.md pero no en el diff: " + ", ".join(f"`{p}`" for p in extra))
    return "\n".join(lines)


def _pr_body(job: dict, jobs: JobStore, wt: Path, integration: str) -> str:
    """K16: the PR body from pr-body.md and the round's build.md; the old text as fallback."""
    fallback = _fallback_body(job, integration)
    build = jobs.job_dir(job["id"]) / f"round-{job['total_rounds'] + 1}" / "build.md"
    try:
        sections = build_section_map(build.read_text(encoding="utf-8", errors="replace"))
        template = (project.TEMPLATES_DIR / PR_BODY_TEMPLATE).read_text(encoding="utf-8")
    except OSError:
        return fallback
    if any(not sections.get(name) for name in PR_BODY_SECTIONS):
        return fallback
    changes = sections["Changes"]
    warning = _changes_check(wt, f"origin/{integration}", changes)
    if warning:
        changes = f"{changes}\n\n{warning}"
    values = {"summary": sections["Summary"], "changes": changes, "tests": sections["Tests"],
              "acceptance": sections["Acceptance"], "issue": str(job["issue"])}
    body = _TEMPLATE_COMMENT.sub("", template, count=1)
    # One pass, so a value that contains `{{...}}` is never filled again.
    return re.sub(r"\{\{(summary|changes|tests|acceptance|issue)\}\}",
                  lambda m: values[m.group(1)], body).strip()


def cmd_publish(args, cfg, jobs: JobStore) -> int:
    job = jobs.load(args.job)
    jid = job["id"]
    branch = job.get("branch") or ""
    branches.check_push_target(branch, cfg)
    expected = branches.work_branch(jid, cfg)
    if branch != expected:
        raise FlowError(f"La rama del job {jid} debe ser {expected}; job.json dice «{branch}».")
    wt = _worktree(job)
    current = git(wt, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    if current != branch:
        raise FlowError(f"El worktree de {jid} está en «{current or 'HEAD suelto'}», no en {branch}.")
    integration = cfg["integration_branch"]
    pr = github.find_pr(branch)
    if pr is not None:
        if pr.get("isCrossRepository"):
            raise FlowError(_fork_message(pr.get("number")))
        branches.check_pr_base(pr.get("baseRefName") or "", cfg)
    _push(wt, branch, cfg, job=job, jobs=jobs, lease=False)
    if pr is None:
        branches.check_pr_base(integration, cfg)
        body = github.sign("cortadora", _pr_body(job, jobs, wt, integration),
                           factory_id=factory.id_or_warn(jobs.root))
        url = github.create_pr(branch, integration, job["title"], body)
        pr = github.view_pr(url)
        if pr.get("isCrossRepository"):
            raise FlowError(_fork_message(pr.get("number")))
        branches.check_pr_base(pr.get("baseRefName") or "", cfg)
        message = f"PR #{pr['number']} abierto en borrador contra {integration}: {pr['url']}"
        opened = True
    else:
        message = f"PR #{pr['number']} ya existe contra {integration}: {pr['url']}"
        opened = False
    _update(jobs, jid, pr=int(pr["number"]), pr_url=pr["url"])
    print(message)
    if opened:
        try:
            github.comment("issue", job["issue"], github.sign(
                "cortadora", voice.pr_opened(int(pr["number"]), integration),
                factory_id=factory.id_or_warn(jobs.root)))
        except GhError as exc:
            _err(f"Aviso: no se pudo comentar en el issue #{job['issue']}: {exc}")
    return OK


# ---------------------------------------------------------------- comment / label

def _intake_accepted_text(job: dict, jobs: JobStore) -> str:
    """The Exploradora's ACCEPT comment, built from intake.md (risk and `## Summary`)."""
    path = jobs.job_dir(job["id"]) / "intake.md"
    try:
        header = intake.parse_file(path)
    except intake.IntakeError as exc:
        raise FlowError(str(exc)) from None
    if header["decision"] != "ACCEPT":
        raise FlowError(f"intake.md de {job['id']} no es ACCEPT ({header['decision']}): no "
                        "publico la aceptación.")
    text = path.read_text(encoding="utf-8", errors="replace")
    return voice.intake_accepted_comment(job["issue"], header["risk"], artifact_summary(text))


VOICES = {"intake-accepted": _intake_accepted_text}


def cmd_comment(args, cfg, jobs: JobStore) -> int:
    job = jobs.load(args.job)
    if args.voice:
        text = VOICES[args.voice](job, jobs)
    else:
        text = _read_comment_file(Path(args.file))
    # S6: a `--file` note is the waiting/rejection note of a stage change; the voices are not.
    body = github.sign(args.role, text, "" if args.voice else github.mention_for(job),
                       factory_id=factory.id_or_warn(jobs.root))
    target = args.on or ("pr" if job.get("pr") else "issue")
    number = job.get("pr") if target == "pr" else job["issue"]
    if not number:
        raise FlowError(f"El job {job['id']} no tiene PR todavía.")
    github.comment(target, number, body)
    print(f"Comentario publicado en el {'PR' if target == 'pr' else 'issue'} #{number}.")
    return OK


def _read_comment_file(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise FlowError(f"No se pudo leer {path}: {exc.strerror or exc}.") from exc
    try:
        # utf-8-sig drops the BOM of PowerShell's `-Encoding utf8`; a NUL means UTF-16 text.
        text = raw.decode("utf-8-sig")
        if "\x00" in text:
            raise UnicodeDecodeError("utf-8", raw, 0, 1, "NUL")
    except UnicodeDecodeError:
        raise FlowError(f"{path} no es texto UTF-8; guárdalo en UTF-8 (en PowerShell 5: "
                        "Set-Content -Encoding utf8).") from None
    if not text.strip():
        raise FlowError(f"{path} está vacío: no se publica un comentario vacío.")
    return text


def _label_style(cfg: dict, name: str) -> tuple[str, str] | None:
    """(color, description) of an Atta label by its configured name, as `atta init` creates it;
    None for any other label."""
    for key, style in LABEL_STYLE.items():
        configured = (config.label(cfg, key) if key in config.OPTIONAL_LABELS
                      else (cfg.get("labels") or {}).get(key))
        if configured == name:
            return style
    return None


def _add_label(cfg: dict, number: int, name: str) -> None:
    """Add a label to the issue; an Atta label the repository lacks is created first (L31)."""
    github.edit_label(number, "add", name, create=_label_style(cfg, name))


def cmd_label(args, cfg, jobs: JobStore) -> int:
    job = jobs.load(args.job)
    if args.action == "add":
        _add_label(cfg, job["issue"], args.name)
    else:
        github.edit_label(job["issue"], args.action, args.name)
    verb = "agregada al" if args.action == "add" else "quitada del"
    print(f"Label {args.name} {verb} issue #{job['issue']}.")
    return OK


# ---------------------------------------------------------------- merge

def _merge_method(cfg: dict) -> str:
    method = cfg.get("merge_method", DEFAULT_MERGE_METHOD)
    if method not in github.MERGE_METHODS:
        raise FlowError(f"config.json: merge_method «{method}» no es válido "
                        f"(usa: {', '.join(github.MERGE_METHODS)}).")
    return method


def _decision_approved(job_dir: Path) -> bool:
    try:
        with open(job_dir / DECISION_FILE, encoding="utf-8") as fh:
            first = fh.readline()
    except OSError:
        return False
    return first.strip() == "APPROVE"


def _check_pr_identity(pr: dict, branch: str, cfg: dict) -> None:
    """The PR is this repository's `branch` into the integration branch (any state)."""
    if pr.get("isCrossRepository"):
        raise _MergeFailure(_fork_message(pr.get("number")), REFUSED)
    try:
        branches.check_pr_base(pr.get("baseRefName") or "", cfg)
    except branches.BranchRefused as exc:
        raise _MergeFailure(str(exc), REFUSED) from None
    if pr.get("headRefName") != branch:
        raise _MergeFailure(f"El PR #{pr.get('number')} sale de «{pr.get('headRefName')}», "
                            f"no de {branch}.", REFUSED)


def _check_pr(pr: dict, branch: str, cfg: dict) -> None:
    _check_pr_identity(pr, branch, cfg)
    if str(pr.get("state", "OPEN")).upper() != "OPEN":
        raise _MergeFailure(f"El PR #{pr.get('number')} no está abierto ({pr.get('state')}).")


def _write_merge_md(job_dir: Path, verdict: str, summary: str, commit: str | None = None,
                    warnings: list[str] | None = None) -> None:
    lines = [f"MERGE: {verdict}"]
    if commit:
        lines.append(f"COMMIT: {commit}")
    lines += ["", "## Summary", "", summary, ""]
    if warnings:
        lines += ["## Avisos", "", *(f"- {w}" for w in warnings), ""]
    with open(job_dir / MERGE_FILE, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


def _retire_decision(job_dir: Path) -> None:
    """Rename decision.md to the first free decision-<k>.md: a new approval needs a new one."""
    current = job_dir / DECISION_FILE
    if not current.exists():
        return
    k = 1
    while (job_dir / f"decision-{k}.md").exists():
        k += 1
    os.replace(current, job_dir / f"decision-{k}.md")


def _escalate(jobs: JobStore, job: dict, reason: str, code: int, cfg: dict,
              warnings: list[str] | None = None) -> int:
    """Any merge failure: reason to merge.md (with the spine commit's warnings, if any),
    decision.md retired, job to needs-human, Reina comment, label."""
    jid = job["id"]
    spine = _take_spine_warnings() if warnings is None else list(warnings)
    _write_merge_md(jobs.job_dir(jid), "FAIL", reason, warnings=spine or None)
    _retire_decision(jobs.job_dir(jid))
    machine.advance(jobs, jid, "needs-human")
    try:
        github.comment("pr", job["pr"], github.sign(
            "reina", voice.reina_escalates(reason) + "\n\n" + voice.needs_human_reply(),
            github.mention_for(job), factory_id=factory.id_or_warn(jobs.root)))
    except GhError as exc:
        _err(f"Aviso: no se pudo comentar en el PR #{job['pr']}: {exc}")
    try:
        _add_label(cfg, job["issue"], cfg["labels"]["needs_human"])
    except GhError as exc:
        _err(f"Aviso: no se pudo poner la label en el issue #{job['issue']}: {exc}")
    _err(reason)
    for warning in spine:
        _err(f"Aviso: {warning}")
    return code


class _SyncRework(Exception):
    """The sync found the job needs another pass (F3.x): `to` is `review` (the clean merge
    changed the job's own diff, K7) or `build` (conflict, S4). Carries what to record."""

    def __init__(self, to: str, event: dict, message: str, feedback: str | None = None):
        super().__init__(message)
        self.to, self.event, self.message, self.feedback = to, event, message, feedback


def _sync_budget_left(job: dict, cfg: dict, *, counted: bool) -> bool:
    """True when, after this attempt, another sync attempt would still fit in `sync_attempts`
    (`max_rounds`): a rework whose next attempt is already refused would only waste a round.
    `counted`: the job is in `merging`, so this attempt is already in `sync_attempts`."""
    used = job["sync_attempts"] + (0 if counted else 1)
    return used < cfg["max_rounds"]


_DIFF_FILE = re.compile(r"^diff --git a/(.*) b/(.*)$")
_HUNK = re.compile(r"^@@ .*? @@.*$")


def _job_diff(wt: Path, integration: str, spine=None) -> dict[str, str]:
    """The job's own diff against origin/<integration> (`git diff origin/<integration>...HEAD`,
    from the merge base) as {path: digest}.

    K7 compares this before and after a sync. The digest covers the file's header and every
    changed and context line, but not the line numbers of the hunk headers, the function name
    after them nor the `index` blob ids (they move whenever the base moves and say nothing about
    what the job changes; the `index` line is kept for binary files, where it is the content).
    Context lines stay in: when the integration branch edits next to the job's hunks the
    reviewers saw different code, which `git patch-id` (changed lines only) would miss.

    `spine` (J2): the shas job.json records for the spine's own journal/lessons commits; the
    paths only those commits changed (gate.spine_exempt_paths) are left out, so adding or
    regenerating them never counts as «the diff changed».
    """
    exempt: set[str] = set()
    if spine:
        base = git(wt, "rev-parse", "--verify", "-q", f"origin/{integration}",
                   check=False).stdout.strip()
        head = git(wt, "rev-parse", "--verify", "-q", "HEAD", check=False).stdout.strip()
        if base and head:
            exempt = gate.spine_exempt_paths(wt, base, head, spine)
    text = git(wt, "diff", "--no-color", "--no-ext-diff", "--no-renames",
               f"origin/{integration}...HEAD").stdout
    sections: dict[str, list[str]] = {}
    path = None
    for line in text.splitlines():
        match = _DIFF_FILE.match(line)
        if match:
            path = match.group(2)
            if path in exempt and match.group(1) == path:
                path = None
                continue
            sections[path] = []
        if path is None:
            continue
        sections[path].append("@@" if _HUNK.match(line) else line)
    digests = {}
    for path, lines in sections.items():
        binary = any(l.startswith(("Binary files", "GIT binary patch")) for l in lines)
        kept = [l for l in lines if binary or not l.startswith("index ")]
        digests[path] = hashlib.sha256("\n".join(kept).encode("utf-8", "replace")).hexdigest()
    return digests


def _diff_id(digests: dict[str, str]) -> str:
    """One short identifier for a `_job_diff` (sha256 of its sorted path/digest pairs)."""
    blob = "\n".join(f"{p}\t{d}" for p, d in sorted(digests.items()))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _diff_changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """Paths whose part of the job diff differs (or exists on one side only), sorted."""
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


def _sync_gate_push(args, cfg, jobs: JobStore, job: dict, wt: Path, via: str = "merge") -> str:
    with _base_lock(jobs, cfg):  # reentrant: callers already hold it
        return _sync_gate_push_locked(args, cfg, jobs, job, wt, via)


def _sync_gate_push_locked(args, cfg, jobs: JobStore, job: dict, wt: Path,
                           via: str = "merge") -> str:
    """Sync with origin/<integration>, run merge-checks, push; return the sha that passed.

    K7 (S1): the job's own diff is captured before the fetch and again after a clean merge. If
    it changed, the sync commit is pushed (reviewers see the new diff) and _SyncRework("review")
    is raised instead of continuing; a conflict raises _SyncRework("build") (S4). Both only while
    `sync_attempts` leaves room for another attempt; otherwise they fail like any merge failure
    (→ needs-human). `via` (merge, handoff) is recorded in the events.
    """
    integration = cfg["integration_branch"]
    branch, number = job["branch"], job["pr"]
    current = git(wt, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    if current != branch:
        raise _MergeFailure(f"El worktree de {job['id']} está en «{current or 'HEAD suelto'}», "
                            f"no en {branch}.")
    _check_pr(github.view_pr(number), branch, cfg)
    before = _job_diff(wt, integration, _spine_shas(jobs, job["id"]))
    with _git_lock(jobs):  # refs/remotes/origin/* are shared with the main checkout
        git(wt, "fetch", "origin")
    merged = git(wt, "merge", "--no-edit", f"origin/{integration}", check=False)
    room = _sync_budget_left(job, cfg, counted=job["stage"] == "merging")
    if merged.returncode != 0:
        conflicts = git(wt, "diff", "--name-only", "--diff-filter=U", check=False).stdout.split()
        if conflicts and all(gate.is_spine_path(c) for c in conflicts) \
                and _resolve_spine_conflicts(wt, conflicts):
            with job_lock(jobs.job_dir(job["id"])):
                append_event(jobs.job_dir(job["id"]), {
                    "ts": to_iso(utcnow()), "job": job["id"], "event": "sync_spine_regen",
                    "files": conflicts, "via": via})
            merged = subprocess.CompletedProcess([], 0, "", "")
    if merged.returncode != 0:
        git(wt, "merge", "--abort", check=False)
        if conflicts:
            if room:
                raise _SyncRework(
                    "build", {"event": "sync_conflict", "files": conflicts, "via": via},
                    voice.sync_conflict_build(number, integration, conflicts),
                    voice.sync_conflict_feedback(branch, integration, conflicts, number))
            raise _MergeFailure(f"Conflicto al sincronizar con origin/{integration} en "
                                f"{', '.join(conflicts)}.")
        detail = (merged.stderr or merged.stdout).strip()
        raise _MergeFailure(f"No se pudo sincronizar con origin/{integration}: {detail}")
    after = _job_diff(wt, integration, _spine_shas(jobs, job["id"]))
    if after != before:
        paths = _diff_changes(before, after)
        if not room:
            raise _MergeFailure(
                f"El diff del PR cambió al sincronizar con origin/{integration} "
                f"({', '.join(paths)}) y ya no quedan sincronizaciones: sync_attempts llegó a "
                f"{job['sync_attempts'] + (0 if job['stage'] == 'merging' else 1)} de "
                f"{cfg['max_rounds']}.")
        try:
            _push(wt, branch, cfg, job=job, jobs=jobs)
        except branches.BranchRefused as exc:
            raise _MergeFailure(str(exc), REFUSED) from None
        raise _SyncRework(
            "review", {"event": "sync_diff", "before": _diff_id(before),
                       "after": _diff_id(after), "paths": paths, "via": via},
            voice.sync_diff_review(number, integration, paths))
    _spine_commit(args, cfg, jobs, job, wt)  # J2: memory travels in the PR; the Filtro runs on it
    round_dir = jobs.job_dir(job["id"]) / f"round-{job['total_rounds'] + 1}"
    try:
        result = gate.run_gate(Path(args.root), wt, job, round_dir,
                               base_ref=f"origin/{integration}", config=cfg, kind="merge-checks")
    except gate.GateError as exc:
        raise _MergeFailure(str(exc)) from None
    if not result.passed:
        raise _MergeFailure(result.summary)
    head = git(wt, "rev-parse", "HEAD").stdout.strip()
    if head != result.commit:
        raise _MergeFailure("El worktree cambió mientras corría el Filtro.")
    tip = git(wt, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).stdout.strip()
    if tip != result.commit:
        raise _MergeFailure(f"La rama {branch} no apunta al commit que pasó el Filtro "
                            f"({result.commit}); no se empuja.")
    try:
        _push(wt, branch, cfg, job=job, jobs=jobs)
    except branches.BranchRefused as exc:
        raise _MergeFailure(str(exc), REFUSED) from None
    return result.commit


# ---------------------------------------------------------------- J2: the spine commit

SPINE_PATHS = ("atta/journal", "atta/memory/lessons")   # git pathspecs of what the commit may touch
SPINE_SUBJECT = "chore(atta): bitácora y lecciones de {jid}"


def _spine_shas(jobs: JobStore, jid: str) -> list[str]:
    """The shas job.json records for the spine's own commits (empty when none)."""
    try:
        job = jobs.load(jid)
    except StoreError:
        return []
    shas = list(job.get("spine_commits") or [])
    if job.get("spine_commit") and job["spine_commit"] not in shas:
        shas.append(job["spine_commit"])
    return [s for s in shas if isinstance(s, str)]


def _ident(wt: Path) -> list[str]:
    """`-c` options giving the commit an identity when git has none configured."""
    if git(wt, "config", "user.email", check=False).stdout.strip():
        return ["-c", "commit.gpgsign=false"]
    return ["-c", "user.name=Atta", "-c", "user.email=atta@users.noreply.github.com",
            "-c", "commit.gpgsign=false"]


def _resolve_spine_conflicts(wt: Path, conflicts: list[str]) -> bool:
    """A sync merge in progress conflicts ONLY in spine files: take the base's version of each
    (`--theirs` is origin/<integration> in this merge) and finish the merge; the spine commit then
    regenerates them on top, without an LLM. False (merge aborted) when any step fails."""
    for path in conflicts:
        if git(wt, "checkout", "--theirs", "--", path, check=False).returncode == 0:
            ok = git(wt, "add", "--", path, check=False).returncode == 0
        else:  # deleted on the base
            ok = git(wt, "rm", "-q", "--", path, check=False).returncode == 0
        if not ok:
            git(wt, "merge", "--abort", check=False)
            return False
    done = git(wt, *_ident(wt), "commit", "--no-edit", "--no-verify", "-q", check=False)
    if done.returncode != 0:
        git(wt, "merge", "--abort", check=False)
        return False
    return True


class _SpineRefused(Exception):
    """The spine must not commit now (something it did not write is in its folders). Nothing is
    rolled back: whatever is there stays, and the Filtro's dirty and protected checks decide."""


def _spine_rollback(wt: Path, files: list[str]) -> None:
    """Undo what a failed step wrote: only the explicit `files` it touched, back to HEAD (or gone
    when they were new). Never a directory sweep."""
    for path in files:
        git(wt, "reset", "-q", "--", path, check=False)
        git(wt, "checkout", "-q", "--", path, check=False)
        git(wt, "clean", "-fq", "--", path, check=False)


def _spine_files(wt: Path, lessons: memory.Lessons, jid: str) -> list[str]:
    """Repo-relative paths the spine wrote: the lesson files it changed and the journal."""
    rel = [f"{memory.MEMORY_RELPATH.as_posix()}/{memory.LESSONS_DIR}/{slug}.md"
           for slug in lessons.written]
    return rel + [(journal.JOURNAL_RELPATH / f"{jid}.md").as_posix()]


def _spine_commit(args, cfg, jobs: JobStore, job: dict, wt: Path) -> None:
    """After the Reina's APPROVE and before the Filtro of the merge (merge, handoff, resume): write
    the job's lessons and journal into the worktree and commit them once (module docstring).
    Never raises: a failure is a warning, the files it wrote are rolled back and the merge goes
    on."""
    jid = job["id"]
    lessons = memory.Lessons(wt, lock=False)
    try:
        _spine_commit_locked(args, cfg, jobs, job, wt, lessons)
    except _SpineRefused as exc:
        _spine_clear_pending(jobs, jid, wt)
        _spine_warn(f"No se commiteó la bitácora ni las lecciones de {jid}: {exc}")
    except (memory.LessonsError, LockTimeout) as exc:
        _spine_failed(jobs, jid, wt, lessons)
        _spine_warn(f"No se pudieron cosechar las lecciones de {jid}: {exc}")
    except Exception as exc:  # noqa: BLE001 - the memory never stops a merge
        _spine_failed(jobs, jid, wt, lessons)
        _spine_warn(f"No se pudo commitear la bitácora y las lecciones de {jid}: "
                    f"{type(exc).__name__}: {exc}")


def _spine_failed(jobs: JobStore, jid: str, wt: Path, lessons: memory.Lessons) -> None:
    try:
        _spine_rollback(wt, _spine_files(wt, lessons, jid))
    except Exception:  # noqa: BLE001
        pass
    _spine_clear_pending(jobs, jid, wt)


def _spine_clear_pending(jobs: JobStore, jid: str, wt: Path) -> None:
    """Drop `spine_pending` unless the commit it announced exists (then it is for the next run)."""
    try:
        mark = jobs.load(jid).get("spine_pending")
        if not mark:
            return
        head = git(wt, "rev-parse", "--verify", "-q", "HEAD", check=False).stdout.strip()
        if isinstance(mark, dict) and mark.get("parent") != head:
            return
        _update(jobs, jid, spine_pending=False)
    except Exception:  # noqa: BLE001
        pass


def _spine_dirs_problem(wt: Path) -> str | None:
    """Why the spine must not commit now, or None: a symlinked folder, or anything uncommitted
    (tracked edits, planted untracked files) under atta/journal or atta/memory."""
    for rel in ("atta", "atta/journal", "atta/memory", "atta/memory/lessons"):
        if (wt / rel).is_symlink():
            return f"{rel} es un enlace simbólico; no escribo a través de él."
    dirty = git(wt, "status", "--porcelain", "--untracked-files=all", "--",
                "atta/journal", "atta/memory").stdout.strip()
    if dirty:
        first = dirty.splitlines()[0].strip()
        return ("hay cambios sin commitear en atta/journal o atta/memory que la espina no "
                f"escribió ({first}); revísalos: el Filtro no deja pasar un worktree sucio.")
    return None


def _spine_ignored(wt: Path, jid: str) -> str | None:
    """Why the spine cannot add its files (the project's .gitignore ignores them), or None."""
    jdir = journal.JOURNAL_RELPATH.as_posix()
    ldir = f"{memory.MEMORY_RELPATH.as_posix()}/{memory.LESSONS_DIR}"
    # (folders with a trailing slash too: a `dir/` pattern only matches what git sees as a directory)
    probes = [f"{jdir}/", f"{ldir}/", f"{jdir}/{jid}.md", f"{ldir}/leccion.md"]
    if any(git(wt, "check-ignore", "-q", "--", probe, check=False).returncode == 0
           for probe in probes):  # (`-q` takes one path at a time)
        return ("el .gitignore del proyecto ignora atta/journal o atta/memory/lessons, así que la "
                "memoria no puede viajar en el PR. Quita esa línea del .gitignore (solo "
                "/atta/jobs/ y /.worktrees/ deben ignorarse) y repite el merge.")
    return None


def _spine_resume(jobs: JobStore, jid: str, wt: Path, integration: str) -> None:
    """Crash windows of an earlier run, read from its `spine_pending` mark {parent, tree}:
    - HEAD moved past `parent`: the commit exists but was never recorded: adopt it when its
      parent and tree match the mark (never stack a second one);
    - HEAD is still `parent` and the index holds exactly `tree`: the spine died after staging;
      its own staged files (spine paths only) are rolled back before retrying;
    - anything else: the mark is dropped (the checks below refuse what is left)."""
    mark = jobs.load(jid).get("spine_pending")
    if not mark:
        return
    if not isinstance(mark, dict):
        _update(jobs, jid, spine_pending=False)
        return
    head = git(wt, "rev-parse", "--verify", "-q", "HEAD", check=False).stdout.strip()
    if head != mark.get("parent"):
        _adopt_spine_commit(jobs, jid, wt, integration, mark)
        return
    staged = set(git(wt, "diff", "--cached", "--name-only").stdout.split("\n")) - {""}
    if staged and git(wt, "write-tree").stdout.strip() == mark.get("tree") \
            and all(gate.is_spine_path(p) for p in staged):
        _spine_rollback(wt, sorted(staged))
    _update(jobs, jid, spine_pending=False)


def _spine_commit_locked(args, cfg, jobs: JobStore, job: dict, wt: Path,
                         lessons: memory.Lessons) -> None:
    jid, root = job["id"], Path(args.root)
    integration = cfg["integration_branch"]
    _spine_resume(jobs, jid, wt, integration)
    problem = _spine_dirs_problem(wt) or _spine_ignored(wt, jid)
    if problem:
        raise _SpineRefused(problem)
    legacy = root / memory.MEMORY_RELPATH / memory.LESSONS_FILE
    migrated = lessons.migrate_legacy(legacy, root=root) if legacy.is_file() else []
    lessons.harvest(jid, jobs_dir=jobs.root, collect_root=root)
    journal.write(root, jobs.root, jid, dest=wt)
    files = _spine_files(wt, lessons, jid)
    status = git(wt, "status", "--porcelain", "--untracked-files=all", "--", *files).stdout
    if not status.strip():
        return
    current = jobs.load(jid)
    git(wt, "add", "--", *files)
    staged = set(git(wt, "diff", "--cached", "--name-only").stdout.split("\n")) - {""}
    if staged - set(files):
        _spine_rollback(wt, files)
        raise _SpineRefused("hay otros cambios en el índice del worktree: "
                            f"{', '.join(sorted(staged - set(files))[:3])}.")
    head = git(wt, "rev-parse", "--verify", "HEAD").stdout.strip()
    tree = git(wt, "write-tree").stdout.strip()
    _update(jobs, jid, spine_pending={"parent": head, "tree": tree})
    git(wt, *_ident(wt), "commit", "-q", "--no-verify", "-m", SPINE_SUBJECT.format(jid=jid),
        "-m", gate.SPINE_TRAILER, "--", *files)
    sha = git(wt, "rev-parse", "--verify", "HEAD").stdout.strip()
    parent = git(wt, "rev-parse", "--verify", "-q", "HEAD^", check=False).stdout.strip()
    made = git(wt, "rev-parse", "--verify", "-q", "HEAD^{tree}", check=False).stdout.strip()
    # F7: record only the commit this step made (its parent was HEAD, its tree the staged one)
    if parent != head or made != tree:
        raise _SpineRefused("el commit de la espina no quedó como se esperaba (otro commit o "
                            "cambio en el índice mientras se hacía); no lo registro.")
    shas = [s for s in _spine_shas(jobs, jid) if s != sha] + [sha]
    _update(jobs, jid, spine_commit=sha, spine_commits=shas, spine_pending=False,
            spine_migrated=bool(current.get("spine_migrated") or migrated))


def _adopt_spine_commit(jobs: JobStore, jid: str, wt: Path, integration: str, mark: dict) -> None:
    """The spine committed but died before recording the sha. `spine_pending` (parent and tree it
    saw just before committing) is its own mark in job.json: HEAD is adopted only when its
    parent and tree are exactly those and it is a valid spine commit. A trailer alone, or a
    mark that does not match, never adopts; the mark is dropped either way."""
    head = git(wt, "rev-parse", "--verify", "HEAD").stdout.strip()
    parent = git(wt, "rev-parse", "--verify", "-q", "HEAD^", check=False).stdout.strip()
    tree = git(wt, "rev-parse", "--verify", "-q", "HEAD^{tree}", check=False).stdout.strip()
    base = git(wt, "merge-base", "HEAD", f"origin/{integration}", check=False).stdout.strip()
    if (base and parent and parent == mark.get("parent") and tree == mark.get("tree")
            and gate._valid_spine_commit(wt, head, head, base) is not None):
        shas = [s for s in _spine_shas(jobs, jid) if s != head] + [head]
        _update(jobs, jid, spine_commit=head, spine_commits=shas, spine_pending=False)
    else:
        _update(jobs, jid, spine_pending=False)


def _refresh_after_merge(args, cfg, jobs: JobStore) -> list[str]:
    """Fast-forward the main checkout so it has the PR's lessons; a refresh that did not work
    (dirty, other branch, no network) is a warning, never silent."""
    result = fresh.refresh_main(args.root, cfg, jobs.root)
    if result.get("ok") is False:
        return [f"No pude poner al día el checkout principal ({result.get('kind')}): "
                f"{result.get('message')}"]
    return []


def _retire_legacy(root) -> list[str]:
    """After a merge: the legacy untracked `atta/memory/lessons.md` of the main checkout is renamed
    `lessons.md.migrated` once the base (already fast-forwarded into the checkout) has a file for
    every one of its lessons; until then it stays and keeps being read."""
    store = memory.Lessons(root)
    legacy = store.path
    if not legacy.is_file():
        return []
    rel = f"{memory.MEMORY_RELPATH.as_posix()}/{memory.LESSONS_FILE}"
    if git(root, "ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0:
        return []  # tracked: renaming it would leave a deletion and an untracked file (doctor says `git rm`)
    slugs = [l.slug for l in store.load_legacy()]
    if not all(store.path_of(slug).is_file() for slug in slugs):
        return []
    target = legacy.with_name(legacy.name + memory.MIGRATED_SUFFIX)
    n = 1
    while target.exists():
        n += 1
        target = legacy.with_name(f"{legacy.name}{memory.MIGRATED_SUFFIX}-{n}")
    os.replace(legacy, target)
    return []


def _next_feedback(job_dir: Path) -> Path:
    k = 1
    while (job_dir / f"feedback-{k}.md").exists():
        k += 1
    return job_dir / f"feedback-{k}.md"


def _apply_rework(jobs: JobStore, job: dict, cfg: dict, rework: _SyncRework) -> int:
    """Act on a _SyncRework: feedback for the Cortadora (conflicts), the old decision retired,
    the sync event, and the job back to review or build. Exit 0: it is progress, not a failure.
    From awaiting-merge the review label goes, nobody waits for a person any more."""
    jid = job["id"]
    job_dir = jobs.job_dir(jid)
    with _base_lock(jobs, cfg):  # C7: before anything is written (timeout → LockBusy, exit 3, no changes)
        with job_lock(job_dir):  # C7: feedback, retired decision and events.jsonl under the job lock
            if rework.feedback is not None:
                with open(_next_feedback(job_dir), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(rework.feedback)
            _retire_decision(job_dir)
            append_event(job_dir, {"ts": to_iso(utcnow()), "job": jid, **rework.event})
        machine.advance(jobs, jid, rework.to)
    if job["stage"] == AWAITING_MERGE:
        review = config.label(cfg, "needs_review")
        try:
            github.edit_label(job["issue"], "remove", review)
        except GhError as exc:
            _err(f"Aviso: no se pudo quitar la label {review} del issue #{job['issue']}: {exc}")
    print(rework.message)
    return OK


def _push_gated(job: dict, wt: Path, sha: str, cfg: dict, jobs: JobStore | None = None) -> str:
    """Resume with the sha merge-checks already passed: same checks as after the Filtro (branch
    checked out, branch tip = sha), then the push (a no-op when origin has it)."""
    branch = job["branch"]
    current = git(wt, "symbolic-ref", "--short", "-q", "HEAD", check=False).stdout.strip()
    if current != branch:
        raise _MergeFailure(f"El worktree de {job['id']} está en «{current or 'HEAD suelto'}», "
                            f"no en {branch}.")
    tip = git(wt, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).stdout.strip()
    if tip != sha:
        raise _MergeFailure(f"La rama {branch} no apunta al commit que pasó el Filtro "
                            f"({sha}); no se empuja.")
    _push(wt, branch, cfg, job=job, jobs=jobs)
    return sha


def _merged_at(state: dict, sha: str) -> bool:
    return str(state.get("state") or "").upper() == "MERGED" and state.get("headRefOid") == sha


def _merge_at(cfg: dict, job: dict, sha: str, method: str) -> list[str]:
    """Ready the PR and merge it at `sha`. When `gh pr merge` fails but GitHub shows the PR
    MERGED at `sha` (timeout, network), the merge happened: return that as a warning."""
    number = job["pr"]
    pr = github.view_pr(number)
    _check_pr(pr, job["branch"], cfg)
    if pr.get("isDraft"):
        github.ready_pr(number)
    try:
        github.merge_pr(number, sha, method)
    except GhError as exc:
        try:
            confirmed = _merged_at(github.merge_state(number), sha)
        except GhError:
            confirmed = False
        if not confirmed:
            raise
        return [f"gh pr merge devolvió un error ({exc}), pero GitHub confirma el merge del PR "
                f"#{number} con {sha}."]
    return []


def _remove_local(root, wt: Path | None, branch: str, sha: str,
                  jobs: JobStore | None = None) -> list[str]:
    """Remove the job's worktree (when clean) and local branch; warnings otherwise. A worktree
    already gone is pruned and only the branch is deleted. With `jobs`, the git commands on the
    main checkout run under the short git lock (C7)."""
    guard = (lambda: _git_lock(jobs)) if jobs is not None else contextlib.nullcontext
    if wt is not None and wt.is_dir():
        status = git(wt, "status", "--porcelain", check=False)
        if status.returncode != 0:
            detail = (status.stderr or status.stdout).strip()
            return [f"No se pudo revisar el worktree {wt}: {detail}; lo dejé."]
        if status.stdout.strip():
            return [f"El worktree {wt} tiene cambios sin commitear: lo dejé, junto con la rama "
                    f"local {branch}."]
        try:
            with guard():
                git(root, "worktree", "remove", str(wt))
        except FlowError as exc:
            return [f"No se pudo quitar el worktree {wt}: {exc}"]
    else:
        with guard():
            git(root, "worktree", "prune", check=False)
    if not git(root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}",
               check=False).stdout.strip():
        return []
    # `git branch -d` compares with the local HEAD, which is behind origin/<integration>; the
    # proof here is stronger: the branch still points at the exact sha GitHub merged.
    tip = git(root, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False)
    if tip.stdout.strip() != sha:
        return [f"La rama local {branch} ya no apunta al commit mergeado ({sha}); la dejé."]
    try:
        with guard():
            git(root, "branch", "-D", branch)
    except FlowError as exc:
        return [f"No se pudo borrar la rama local {branch}: {exc}"]
    return []


_STEP_ERRORS = (GhError, FlowError, branches.BranchRefused)


def _step(warnings: list[str], label: str, func) -> None:
    """Run one post-merge step; any exception becomes the warning `<label>: <detail>` (L22: no
    traceback after GitHub merged). A step may also return its own list of warnings."""
    try:
        result = func()
    except _STEP_ERRORS as exc:
        warnings.append(f"{label}: {exc}")
    except Exception as exc:  # noqa: BLE001 - the merge already happened; never crash here
        warnings.append(f"{label}: {type(exc).__name__}: {exc}")
    else:
        warnings.extend(result or [])


def _delete_remote_after_merge(root, jid: str, branch: str, cfg: dict) -> None:
    try:
        delete_remote_branch(root, jid, branch, cfg)
    except FlowError as exc:
        # GitHub's «automatically delete head branches» may have deleted it already.
        if "remote ref does not exist" not in str(exc):
            raise


def _after_merge(args, cfg, jobs: JobStore, job: dict, wt: Path | None, sha: str, closing: str | None = None,
                 extra_labels: tuple = ()) -> list[str]:
    """Close the loop on GitHub after a merge (T11). Each step is isolated: a failure is a
    warning and the next step still runs. `closing` replaces the Reina's closing text and
    `extra_labels` are removed after the queue label (S13: the person's merge)."""
    warnings: list[str] = []
    number, pr, branch = job["issue"], job["pr"], job["branch"]
    integration, queue = cfg["integration_branch"], cfg["labels"]["queue"]
    body = github.sign("reina", closing or voice.merged_issue(pr, integration, number),
                       factory_id=factory.id_or_warn(jobs.root))
    _step(warnings, f"No se pudo comentar el cierre en el issue #{number}",
          lambda: github.comment("issue", number, body))
    _step(warnings, f"No se pudo cerrar el issue #{number}", lambda: github.close_issue(number))
    for name in (queue, *extra_labels):
        _step(warnings, f"No se pudo quitar la label {name} del issue #{number}",
              lambda name=name: github.edit_label(number, "remove", name))
    _step(warnings, f"No se pudo borrar la rama remota {branch}",
          lambda: _delete_remote_after_merge(args.root, job["id"], branch, cfg))
    _step(warnings, f"No se pudo limpiar el worktree {wt} y la rama local {branch}",
          lambda: _remove_local(args.root, wt, branch, sha, jobs))
    return warnings


def _finish_merge(args, cfg, jobs: JobStore, job: dict, wt: Path | None, sha: str,
                  warnings: list[str] | None = None, *, line: str | None = None,
                  closing: str | None = None, extra_labels: tuple = ()) -> int:
    """GitHub merged `sha`: merge.md and `→ merged` first, then the post-merge steps."""
    jid = job["id"]
    warnings = list(warnings or []) + _take_spine_warnings()
    line = line or voice.merged(job["pr"], cfg["integration_branch"])
    _write_merge_md(jobs.job_dir(jid), "DONE", line, sha, warnings)
    job = machine.advance(jobs, jid, "merged", by_hand=True)  # GitHub confirmed the merge
    print(line)

    def tail() -> int:
        return _finish_merge_tail(args, cfg, jobs, job, wt, sha, warnings, line, closing,
                                  extra_labels)

    deferred = getattr(_post, "deferred", None)
    if deferred is not None:  # C7: cmd_merge runs it after releasing the base lock
        deferred.append(tail)
        return OK
    return tail()


def _finish_merge_tail(args, cfg, jobs, job, wt, sha, warnings, line, closing, extra_labels) -> int:
    """Post-merge steps (GitHub, cleanup, legacy memory file, ratchet): never under the base lock.
    The job's lessons and journal already reached the base inside its PR (J2): nothing is
    harvested into the main checkout here."""
    jid = job["id"]
    warnings += _after_merge(args, cfg, jobs, job, wt, sha, closing, extra_labels)
    _step(warnings, "No se pudo poner al día el checkout principal con las lecciones del PR",
          lambda: _refresh_after_merge(args, cfg, jobs))
    _step(warnings, "No se pudo retirar el atta/memory/lessons.md viejo",
          lambda: _retire_legacy(args.root))
    if not any(w.startswith("No se pudieron cosechar las lecciones") for w in warnings):
        # (a damaged lesson file is reported once, by the spine commit's harvest)
        _step(warnings, f"No se pudo abrir el issue {config.label(cfg, 'ratchet')}",
              lambda: _ratchet(args.root, cfg, jobs, jid))
    if warnings:
        _write_merge_md(jobs.job_dir(jid), "DONE", line, sha, warnings)
        for warning in warnings:
            _err(f"Aviso: {warning}")
    return OK


def _ratchet(root, cfg: dict, jobs: JobStore, jid: str) -> list[str]:
    """K1 (F3.x T3): one `atta:ratchet` issue per mechanizable lesson seen in 2+ jobs. Only that
    label, never the queue's (S5). An issue already on GitHub with the same title is reused, so
    a number lost before reaching lessons.md never makes a duplicate."""
    label = config.label(cfg, "ratchet")
    queue = cfg["labels"]["queue"]
    failed: list[str] = []

    def open_issue(lesson) -> int:
        title = voice.ratchet_title(lesson.slug)
        try:
            number = github.find_issue(label, title)
            if number is None:
                body = github.sign("cultivadora", voice.ratchet_issue(
                    lesson.slug, lesson.rule, lesson.times, lesson.mechanizable, lesson.cases,
                    queue), factory_id=factory.id_or_warn(jobs.root))
                number = github.create_issue(title, body, label, create=_label_style(cfg, label))
        except GhError:
            failed.append(lesson.slug)
            raise
        return number

    try:
        opened = memory.Lessons(root, jobs_dir=jobs.root).ratchet(open_issue)
    except GhError as exc:
        return [f"No se pudo abrir el issue {label} de la lección {failed[-1]}: {exc}"]
    except (memory.LessonsError, LockTimeout) as exc:
        return [f"No se pudo abrir el issue {label}: {exc}"]
    for slug, number in opened:
        append_event(jobs.job_dir(jid), {"ts": to_iso(utcnow()), "job": jid,
                                         "event": "ratchet_issue", "lesson": slug,
                                         "issue": number})
        print(voice.ratchet_opened(number, slug))
    return []


_MERGE_ERRORS = (_MergeFailure, branches.BranchRefused, GhError, FlowError)


def _failure(exc: Exception) -> tuple[str, int]:
    if isinstance(exc, _MergeFailure):
        return exc.reason, exc.code
    if isinstance(exc, branches.BranchRefused):
        return str(exc), REFUSED
    return str(exc), NEGATIVE


def _check_refs(job: dict, cfg: dict) -> None:
    jid = job["id"]
    expected = branches.work_branch(jid, cfg)
    if job.get("branch") != expected:
        raise FlowError(f"La rama del job {jid} debe ser {expected}; job.json dice "
                        f"«{job.get('branch') or ''}».")
    if not job.get("pr"):
        raise FlowError(f"El job {jid} no tiene PR; corre `atta publish {jid}`.")


def _gated_sha(jobs: JobStore, job: dict) -> str | None:
    """The sha merge-checks passed during this `merging` stage (round-N/merge-checks.md written
    since stage_since, `GATE: PASS` and `COMMIT: <sha>`), or None."""
    path = jobs.job_dir(job["id"]) / f"round-{job['total_rounds'] + 1}" / "merge-checks.md"
    if not _fresh(path, job):
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if len(lines) < 2 or lines[0].strip() != "GATE: PASS" or not lines[1].startswith("COMMIT:"):
        return None
    sha = lines[1][len("COMMIT:"):].strip()
    return sha if _SHA.fullmatch(sha) else None


def _resume_merge(args, cfg, jobs: JobStore, job: dict) -> int:
    """A job left in `merging` (L22): ask GitHub. MERGED at the gated sha → finish; OPEN →
    continue from the merge step (sync and Filtro again only if HEAD moved); anything else →
    needs-human. A failed read of the PR leaves the job in merging for another try."""
    jid = job["id"]
    _check_refs(job, cfg)
    number = job["pr"]
    gated = _gated_sha(jobs, job)
    state = github.merge_state(number)
    try:
        _check_pr_identity(state, job["branch"], cfg)
    except _MergeFailure as exc:
        return _escalate(jobs, job, exc.reason, exc.code, cfg)
    status = str(state.get("state") or "").upper()
    head = state.get("headRefOid") or "?"
    if status == "MERGED":
        if not gated:
            return _escalate(jobs, job, f"El PR #{number} ya está mergeado en GitHub con el "
                             f"commit {head}, pero no hay un merge-checks.md con PASS de este "
                             "merge para comprobarlo; revísalo.", NEGATIVE, cfg)
        if head != gated:
            return _escalate(jobs, job, f"El PR #{number} ya está mergeado en GitHub, pero con "
                             f"el commit {head}, no con el que pasó el Filtro ({gated}); "
                             "revísalo.", NEGATIVE, cfg)
        print(f"El PR #{number} ya está mergeado en GitHub con el commit que pasó el Filtro; "
              f"la Reina termina el merge de {jid}.")
        wt = Path(job["worktree"]) if job.get("worktree") else None
        return _finish_merge(args, cfg, jobs, job, wt, gated)
    if status != "OPEN":
        reason = (f"El PR #{number} está cerrado en GitHub sin merge; la Reina no lo reabre."
                  if status == "CLOSED" else
                  f"El PR #{number} está en un estado inesperado en GitHub "
                  f"({status or 'desconocido'}); revísalo.")
        return _escalate(jobs, job, reason, NEGATIVE, cfg)
    if not _decision_approved(jobs.job_dir(jid)):
        raise FlowError(f"La Reina no aprobó {jid}: decision.md debe empezar con APPROVE.")
    wt = _worktree(job)
    method = _merge_method(cfg)
    try:
        local = git(wt, "rev-parse", "HEAD", check=False).stdout.strip()
        if gated and local == gated:
            print(f"El PR #{number} sigue abierto; la Reina retoma el merge de {jid} con el "
                  "commit que pasó el Filtro.")
            sha = _push_gated(job, wt, gated, cfg, jobs)
        else:
            why = ("pero la rama cambió desde el Filtro" if gated else
                   "pero no hay un merge-checks.md con PASS de este merge")
            print(f"El PR #{number} sigue abierto, {why}; la Reina vuelve a sincronizar {jid}.")
            sha = _sync_gate_push(args, cfg, jobs, job, wt)
        warnings = _merge_at(cfg, job, sha, method)
    except _SyncRework as rework:
        return _apply_rework(jobs, job, cfg, rework)
    except _MERGE_ERRORS as exc:
        return _escalate(jobs, job, *_failure(exc), cfg)
    return _finish_merge(args, cfg, jobs, job, wt, sha, warnings)


def _escalate_review(jobs: JobStore, job: dict, reason: str, code: int, cfg: dict) -> int:
    """needs-human from awaiting-merge: like any merge failure, and the review label goes."""
    result = _escalate(jobs, job, reason, code, cfg)
    review = config.label(cfg, "needs_review")
    try:
        github.edit_label(job["issue"], "remove", review)
    except GhError as exc:
        _err(f"Aviso: no se pudo quitar la label {review} del issue #{job['issue']}: {exc}")
    return result


def _github_conflict_files(job: dict, integration: str, jobs: JobStore) -> list[str]:
    """The files behind GitHub's CONFLICTING, from a trial merge that writes no ref, index or
    working file (`git merge-tree --write-tree`, git ≥ 2.38). Best effort: any failure (no
    worktree, failed fetch, old git) gives [] and the feedback falls back to GitHub's report."""
    try:
        wt = _worktree(job)
        with _git_lock(jobs):  # refs/remotes/origin/* are shared with the main checkout
            git(wt, "fetch", "origin", check=False)
        trial = git(wt, "merge-tree", "--write-tree", "--name-only", "--no-messages",
                    f"origin/{integration}", "HEAD", check=False)
    except (FlowError, LockTimeout, OSError):
        return []
    if trial.returncode != 1:  # 0: merges clean here; >1: git could not run the trial
        return []
    # Output: the tree id, then one line per conflicted path (repeated per stage).
    return list(dict.fromkeys(line for line in trial.stdout.splitlines()[1:] if line.strip()))


def _finish_human_merge(args, cfg, jobs: JobStore, job: dict, state: dict) -> int:
    """The PR is MERGED on GitHub (a person merged it): finish like a merge of Atta's own, at the
    head GitHub merged. Shared by awaiting-merge and by needs-human (S5)."""
    jid, number, integration = job["id"], job["pr"], cfg["integration_branch"]
    head = state.get("headRefOid") or ""
    if not (isinstance(head, str) and _SHA.fullmatch(head)):
        return _escalate_review(jobs, job, f"El PR #{number} está mergeado en GitHub, pero "
                                "no pude leer el commit que se integró; revísalo.",
                                NEGATIVE, cfg)
    print(f"El PR #{number} ya está mergeado en {integration}; la Reina cierra el ciclo de "
          f"{jid}.")
    wt = Path(job["worktree"]) if job.get("worktree") else None
    return _finish_merge(args, cfg, jobs, job, wt, head,
                         line=voice.human_merged(number, integration),
                         closing=voice.human_merged_issue(number, integration, job["issue"]),
                         extra_labels=(config.label(cfg, "needs_review"),))


def merged_pr_state(job: dict, cfg: dict) -> dict | None:
    """S5/B1: the job's PR as GitHub reports it when a person merged it into the integration
    branch, else None. One `gh pr view`. Same checks as `_await_merge`/`_resume_merge`: the job's
    refs, the PR identity (base, head branch, no fork), MERGED, and a readable head sha (the finish
    cannot escalate from needs-human). An unreadable PR counts as not merged. Shared by
    `atta next` and `atta merge` so both agree."""
    if not job.get("pr"):
        return None
    try:
        _check_refs(job, cfg)
        state = github.merge_state(job["pr"])
        _check_pr_identity(state, job["branch"], cfg)
    except (_MergeFailure, FlowError, GhError):
        return None
    if str(state.get("state") or "").upper() != "MERGED":
        return None
    head = state.get("headRefOid")
    if not (isinstance(head, str) and _SHA.fullmatch(head)):
        return None
    return state


# S2 (hallazgos del monitoreo): the stages, besides needs-human (S5) and the merge stages, where a
# person may merge the PR by hand and `atta next` runs `atta merge` to close the job as merged.
MERGED_ANYWHERE = ("spec", "spec-review", "build", "gate", "review", "approve")


def close_if_merged(root, cfg: dict, jobs: JobStore, job: dict) -> bool:
    """S2: finish `job` as merged when its PR is already merged (`merged_pr_state`: same identity
    check as S5), from any stage of MERGED_ANYWHERE or needs-human. True when it did (the output
    and the post-merge steps are those of `atta merge`); False, job untouched, otherwise. Used by
    `atta gate` when the base already contains HEAD."""
    if job.get("stage") not in MERGED_ANYWHERE + ("needs-human",):
        return False
    state = merged_pr_state(job, cfg)
    if state is None:
        return False
    args = argparse.Namespace(root=Path(root), job=job["id"])
    _post.deferred = []
    _post.warnings = []
    try:
        _finish_human_merge(args, cfg, jobs, job, state)
        pending = _post.deferred
    finally:
        _post.deferred = None
    if pending:
        pending[0]()
    return True


def _merged_while_stopped(args, cfg, jobs: JobStore, job: dict) -> int | None:
    """S5/S2: a needs-human job (or one in MERGED_ANYWHERE) whose PR a person already merged
    finishes as merged; None (job untouched) when `merged_pr_state` finds nothing."""
    state = merged_pr_state(job, cfg)
    if state is None:
        return None
    return _finish_human_merge(args, cfg, jobs, job, state)


def _await_merge(args, cfg, jobs: JobStore, job: dict) -> int:
    """S13: the PR waits for a person. OPEN → keep waiting; MERGED into the integration branch →
    finish like a merge of Atta's own, at the head GitHub merged; anything else → needs-human. A
    failed read of the PR leaves the job as it was."""
    jid = job["id"]
    _check_refs(job, cfg)
    number, integration = job["pr"], cfg["integration_branch"]
    state = github.merge_state(number)
    try:
        _check_pr_identity(state, job["branch"], cfg)
    except _MergeFailure as exc:
        return _escalate_review(jobs, job, exc.reason, exc.code, cfg)
    status = str(state.get("state") or "").upper()
    if status == "OPEN":
        if str(state.get("mergeable") or "").upper() == "CONFLICTING":
            # S2: GitHub says the PR conflicts with the integration branch; UNKNOWN (still
            # computing) and MERGEABLE keep waiting.
            if not _sync_budget_left(job, cfg, counted=False):
                return _escalate_review(
                    jobs, job, f"El PR #{number} está en conflicto con origin/{integration} en "
                    f"GitHub y ya no quedan sincronizaciones: sync_attempts llegó a "
                    f"{job['sync_attempts'] + 1} de {cfg['max_rounds']}.", NEGATIVE, cfg)
            files = _github_conflict_files(job, integration, jobs)
            return _apply_rework(jobs, job, cfg, _SyncRework(
                "build", {"event": "sync_conflict", "files": files, "via": "awaiting-merge"},
                voice.github_conflict_build(number, integration, files),
                voice.sync_conflict_feedback(job["branch"], integration, files, number)))
        print(voice.waiting_review(number))
        return OK
    if status == "MERGED":
        return _finish_human_merge(args, cfg, jobs, job, state)
    reason = (f"El PR #{number} está cerrado en GitHub sin merge; la Reina no lo reabre."
              if status == "CLOSED" else
              f"El PR #{number} está en un estado inesperado en GitHub "
              f"({status or 'desconocido'}); revísalo.")
    return _escalate_review(jobs, job, reason, NEGATIVE, cfg)


def _check_approved(jobs: JobStore, job: dict, command: str) -> None:
    """Stage approve and a decision.md = APPROVE written during it (merge and handoff)."""
    jid = job["id"]
    if job["stage"] != "approve":
        raise FlowError(f"El job {jid} está en {job['stage']}; {command} exige la etapa approve.")
    if not _decision_approved(jobs.job_dir(jid)):
        raise FlowError(f"La Reina no aprobó {jid}: decision.md debe empezar con APPROVE.")
    if not _fresh(jobs.job_dir(jid) / DECISION_FILE, job):
        raise FlowError(f"La decisión de la Reina es vieja: decision.md de {jid} es anterior a "
                        "la etapa approve; hace falta una nueva.")


def _write_handoff_md(job_dir: Path, verdict: str, summary: str, commit: str | None = None,
                      pr: int | None = None, warnings: list[str] | None = None) -> None:
    """handoff.md: `HANDOFF: READY` (COMMIT, PR, avisos) or `HANDOFF: FAIL` with the reason."""
    lines = [f"HANDOFF: {verdict}"]
    if commit:
        lines.append(f"COMMIT: {commit}")
    if pr:
        lines.append(f"PR: #{pr}")
    lines += ["", "## Summary", "", summary, ""]
    if warnings:
        lines += ["## Avisos", "", *(f"- {w}" for w in warnings), ""]
    with open(job_dir / HANDOFF_FILE, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))


def _job_risk(job: dict):
    """The Filtro's effective risk (G3) when set, else the intake's or the routed one."""
    return (job.get("risk_effective") or (job.get("intake") or {}).get("risk")
            or (job.get("agents") or {}).get("risk"))


def _finish_handoff(cfg, jobs: JobStore, job: dict, sha: str, *,
                    clear_needs_human: bool = False) -> int:
    """The essential steps passed: awaiting-merge first, then the non-essential steps (Reina's
    PR comment, review label, and on a recovery removing needs_human); each failure is a
    warning on stderr and under `## Avisos` in handoff.md (L31)."""
    jid, number, issue_n = job["id"], job["pr"], job["issue"]
    integration, risk = cfg["integration_branch"], _job_risk(job)
    review = config.label(cfg, "needs_review")
    machine.advance(jobs, jid, AWAITING_MERGE)
    warnings: list[str] = _take_spine_warnings()
    escalation = job.get("risk_escalation")
    comment = voice.handoff_comment(risk, integration)
    if escalation:
        comment = f"{comment} {escalation}"
    body = github.sign("reina", comment, github.mention_for(job),
                       factory_id=factory.id_or_warn(jobs.root))
    _step(warnings, f"No se pudo comentar en el PR #{number}",
          lambda: github.comment("pr", number, body))
    _step(warnings, f"No se pudo poner la label {review} en el issue #{issue_n}",
          lambda: _add_label(cfg, issue_n, review))
    if clear_needs_human:
        held = cfg["labels"]["needs_human"]
        _step(warnings, f"No se pudo quitar la label {held} del issue #{issue_n}",
              lambda: github.edit_label(issue_n, "remove", held))
    line = voice.handoff_ready(number, risk, integration, job.get("pr_url"))
    _write_handoff_md(jobs.job_dir(jid), "READY", line, sha, number, warnings)
    if escalation:
        print(escalation)
    print(line)
    for warning in warnings:
        _err(f"Aviso: {warning}")
    return OK


def _recover_handoff(args, cfg, jobs: JobStore, job: dict) -> int:
    """L31 (c): retake a needs-human job that a handoff escalated, when the approval still holds
    and nothing changed since the Filtro; otherwise refuse (exit 2) without changes."""
    jid = job["id"]
    _check_refs(job, cfg)
    sha, reason = handoff_recovery(job, jobs.job_dir(jid), job.get("worktree"))
    if reason:
        raise FlowError(reason)
    wt = _worktree(job)
    number = job["pr"]
    pr = github.view_pr(number)
    try:
        _check_pr_identity(pr, job["branch"], cfg)
    except _MergeFailure as exc:
        raise FlowError(exc.reason) from None
    if str(pr.get("state") or "").upper() != "OPEN":
        raise FlowError(f"El PR #{number} no está abierto ({pr.get('state')}); no se retoma "
                        "el handoff.")
    try:
        _push_gated(job, wt, sha, cfg, jobs)
        if pr.get("isDraft"):
            github.ready_pr(number)
    except _MERGE_ERRORS as exc:
        raise FlowError(_failure(exc)[0]) from None
    print(voice.handoff_resumed(number))
    return _finish_handoff(cfg, jobs, job, sha, clear_needs_human=True)


def cmd_handoff(args, cfg, jobs: JobStore) -> int:
    """S13: the job's risk is above auto_merge_up_to. Sync, Filtro and push like a merge, the PR
    is made ready and the job waits in awaiting-merge for a person to merge it; an essential
    failure → needs-human. The Reina's comment and the review label only warn (L31). On a
    needs-human job that a handoff escalated, retakes it when nothing changed."""
    job = jobs.load(args.job)
    jid = job["id"]
    if job["stage"] == AWAITING_MERGE:
        print(f"El job {jid} ya espera tu merge en el PR #{job.get('pr')}.")
        return OK
    _post.warnings = []
    with _base_lock(jobs, cfg):  # C7: the sync with the base goes one at a time
        job = jobs.load(args.job)
        return _handoff_locked(args, cfg, jobs, job)


def _handoff_locked(args, cfg, jobs: JobStore, job: dict) -> int:
    jid = job["id"]
    if job["stage"] == AWAITING_MERGE:
        print(f"El job {jid} ya espera tu merge en el PR #{job.get('pr')}.")
        return OK
    if job["stage"] == "needs-human":
        return _recover_handoff(args, cfg, jobs, job)
    _check_approved(jobs, job, "handoff")
    _check_refs(job, cfg)
    wt = _worktree(job)
    number = job["pr"]
    print(voice.reina_approved(number))
    try:
        sha = _sync_gate_push(args, cfg, jobs, job, wt, via="handoff")
        pr = github.view_pr(number)
        _check_pr(pr, job["branch"], cfg)
        if pr.get("isDraft"):
            github.ready_pr(number)
    except _SyncRework as rework:
        return _apply_rework(jobs, job, cfg, rework)
    except _MERGE_ERRORS as exc:
        reason, code = _failure(exc)
        spine = _take_spine_warnings()
        _write_handoff_md(jobs.job_dir(jid), "FAIL", reason, warnings=spine or None)
        return _escalate(jobs, job, reason, code, cfg, warnings=spine)
    return _finish_handoff(cfg, jobs, job, sha)


def cmd_merge(args, cfg, jobs: JobStore) -> int:
    """Merge under the base lock (C7): a second session on the same base waits up to
    BASE_LOCK_WAIT_S and then gives up with LockBusy (exit 3, retry later); it never resumes the same worktree meanwhile.
    The job is read again once the lock is held, because the other session may have moved it."""
    job = jobs.load(args.job)
    jid = job["id"]
    if job["stage"] == "merged":
        print(f"El job {jid} ya está mergeado: nada que hacer.")
        return OK
    if job["stage"] == AWAITING_MERGE:
        return _await_merge(args, cfg, jobs, job)
    if job["stage"] == "needs-human" or job["stage"] in MERGED_ANYWHERE:
        _post.deferred = []
        _post.warnings = []
        try:
            code = _merged_while_stopped(args, cfg, jobs, job)
            pending = _post.deferred
        finally:
            _post.deferred = None
        if code is not None:
            return pending[0]() if pending else code
    if job["stage"] == "needs-human":
        raise FlowError(f"El job {jid} está en needs-human y su PR no está fusionado en "
                        f"{cfg['integration_branch']} (o no se pudo comprobar en GitHub); `atta merge` "
                        "solo cierra un PR que una persona ya fusionó. Deja tu feedback con /atta.")
    _post.deferred = []
    _post.warnings = []
    try:
        with _base_lock(jobs, cfg):
            job = jobs.load(args.job)
            if job["stage"] == "merged":
                print(f"El job {jid} ya está mergeado: nada que hacer.")
                return OK
            code = _merge_locked(args, cfg, jobs, job)
        pending = _post.deferred
    finally:
        _post.deferred = None
    # The job is merged (the lock is free): GitHub cleanup, harvest and ratchet run now.
    return pending[0]() if pending else code


def _merge_locked(args, cfg, jobs: JobStore, job: dict) -> int:
    jid = job["id"]
    if job["stage"] == "merging":
        return _resume_merge(args, cfg, jobs, job)
    if job["stage"] == AWAITING_MERGE:
        return _await_merge(args, cfg, jobs, job)
    _check_approved(jobs, job, "merge")
    _check_refs(job, cfg)
    wt = _worktree(job)
    method = _merge_method(cfg)
    try:
        branches.assert_round_budget(job, "sync_attempts", cfg)
    except branches.RoundBudgetExhausted as exc:
        return _escalate(jobs, job, str(exc), NEGATIVE, cfg)
    job = machine.advance(jobs, jid, "merging")
    print(voice.reina_approved(job["pr"]))
    try:
        sha = _sync_gate_push(args, cfg, jobs, job, wt)
        warnings = _merge_at(cfg, job, sha, method)
    except _SyncRework as rework:
        return _apply_rework(jobs, job, cfg, rework)
    except _MERGE_ERRORS as exc:
        return _escalate(jobs, job, *_failure(exc), cfg)
    return _finish_merge(args, cfg, jobs, job, wt, sha, warnings)


# ---------------------------------------------------------------- parser

_HANDLED = (FlowError, GhError, branches.BranchRefused, machine.Refused, StoreError, InvalidId,
            LockTimeout, gate.GateError)


def _guarded(func):
    def handler(args, cfg, jobs):
        try:
            return func(args, cfg, jobs)
        except LockBusy as exc:  # C7: base or git lock stayed busy: retry later. A merge cut mid-way stays in `merging`
            _err(str(exc))
            return BUSY_EXIT
        except _HANDLED as exc:
            _err(str(exc))
            return REFUSED
    handler.__name__ = func.__name__
    handler.__doc__ = func.__doc__
    return handler


def register(subparsers) -> None:
    """Add queue, start, refresh, worktree, publish, comment, label, handoff and merge to the
    parser."""
    q = subparsers.add_parser("queue", help="Cola de issues abiertos con la label de Atta.",
                              description="Lista los issues abiertos con la label de la cola y "
                                          "qué hacer con cada uno (new, resume, wait, hold, "
                                          "skip), respetando concurrency. Un job en needs-info "
                                          "sale resume solo cuando el autor comentó después "
                                          "de la pregunta de la Exploradora. Un job con "
                                          "BLOCKED-BY sale wait hasta que su bloqueante se "
                                          "mergee o se cierre, y hold si el bloqueante fue "
                                          "rechazado o hay un ciclo. Lo mismo vale para un "
                                          "issue sin job cuyo cuerpo dice «Depende de #n»: "
                                          "sale wait sin crear el job ni ocupar cupo. "
                                          "Con --plan muestra las tandas. Primero pone al día "
                                          "el checkout principal (git fetch origin y git merge "
                                          "--ff-only origin/<rama de integración>, sin forzar; "
                                          "no con --plan): si no puede, avisa por stderr y la "
                                          "Exploradora, la Guía y la Vigía esperan. Antes de ofrecer jobs nuevos chequea la "
                                          "base (gate.baseline): en rojo avisa por stderr, y con "
                                          "enforce los new salen hold.")
    q.add_argument("--json", action="store_true",
                   help="salida JSON (una lista de filas; con --plan, un objeto con las tandas)")
    q.add_argument("--plan", action="store_true",
                   help="vista previa de solo lectura: las tandas (qué arranca ya y qué espera "
                        "a qué) sin crear jobs ni escribir en GitHub")
    q.set_defaults(func=_guarded(cmd_queue))

    s = subparsers.add_parser("start", help="Crea el job de un issue de GitHub.",
                              description="Lee el issue con gh, crea el job e issue.md con los "
                                          "comentarios del autor y del operador, citados. "
                                          "Exige la label de la cola, rechaza las labels de "
                                          "espera y respeta concurrency. Se niega (sale 2) "
                                          "mientras un «Depende de #n» del cuerpo del issue no "
                                          "esté mergeado o cerrado. Chequea la base antes (gate.baseline): "
                                          "en rojo avisa, y con enforce no crea el job (sale 2).")
    s.add_argument("issue", type=int, help="número del issue")
    s.set_defaults(func=_guarded(cmd_start))

    ro = subparsers.add_parser("reopen", help="Reabre un issue rechazado: archiva el job y crea "
                                              "uno nuevo.",
                               description="Para el issue cuyo job quedó rejected: archiva la "
                                           "carpeta del job en atta/jobs/.archive/<id>-<fecha>/ "
                                           "(no borra nada) y crea un job nuevo igual que "
                                           "`atta start`, releyendo el issue (si lo editaste "
                                           "después del rechazo, entra la versión nueva). Hace "
                                           "antes todos los chequeos de start: si start se "
                                           "negaría, se niega igual (sale 2) y no mueve nada. "
                                           "Solo reabre jobs rechazados, nunca uno mergeado. La "
                                           "rama y el worktree del job anterior se conservan; si "
                                           "chocan, el job nuevo lleva el sufijo -r2, -r3… No "
                                           "toca la rama remota ni el PR.")
    ro.add_argument("issue", type=int, help="número del issue")
    ro.set_defaults(func=_guarded(cmd_reopen))

    r = subparsers.add_parser("refresh", help="Vuelve a leer el issue (needs-info → intake).",
                              description="Vuelve a leer el issue con gh y reescribe issue.md "
                                          "(comentarios del autor y del operador, citados). Si "
                                          "el job está en needs-info, quita la label de espera "
                                          "y lo devuelve a intake. Rechaza (sale 2) si el "
                                          "issue está cerrado o ya no tiene la label de la "
                                          "cola.")
    r.add_argument("job", help="id del job")
    r.set_defaults(func=_guarded(cmd_refresh))

    w = subparsers.add_parser("worktree", help="Crea el worktree atta/<id> desde origin/develop.",
                              description="git fetch y git worktree add -b atta/<id> "
                                          "<raíz>/.worktrees/<id> origin/<integración>, bajo el lock "
                                          "corto de git. Sale 0, o 3 si otra operación de git lo "
                                          "tiene ocupado (espera 60 s; no cambia nada, se repite).")
    w.add_argument("job", help="id del job")
    w.set_defaults(func=_guarded(cmd_worktree))

    p = subparsers.add_parser("publish", help="Empuja atta/<id> y abre el PR en borrador.",
                              description="Empuja solo la rama atta/<id> (sin --force) y abre un "
                                          "PR en borrador contra la rama de integración si no "
                                          "existe; guarda pr y pr_url. El cuerpo del PR sale "
                                          "de la plantilla pr-body.md con el build.md de la "
                                          "ronda (resumen, cambios contrastados con git diff "
                                          "--stat, pruebas, criterios) y Closes #<issue>.")
    p.add_argument("job", help="id del job")
    p.set_defaults(func=_guarded(cmd_publish))

    c = subparsers.add_parser("comment", help="Comenta en el issue o PR, firmado por un rol.",
                              description="Publica el archivo (o un texto de la espina con "
                                          "--voice) como comentario con el marcador "
                                          "<!-- atta factory=<id> --> y la firma del rol.")
    c.add_argument("job", help="id del job")
    c.add_argument("--role", required=True, help="rol que firma: " + ", ".join(github.ROLES))
    text = c.add_mutually_exclusive_group(required=True)
    text.add_argument("--file", help="archivo UTF-8 con el texto (no vacío)")
    text.add_argument("--voice", choices=tuple(VOICES),
                      help="texto que arma la espina: intake-accepted (aceptación de la "
                           "Exploradora con el riesgo y el ## Summary de intake.md)")
    c.add_argument("--on", choices=("issue", "pr"),
                   help="dónde comentar (por defecto: el PR si existe, si no el issue)")
    c.set_defaults(func=_guarded(cmd_comment))

    lb = subparsers.add_parser("label", help="Agrega o quita una label en el issue del job.",
                               description="Agrega o quita una label en el issue del job.")
    lb.add_argument("job", help="id del job")
    lb.add_argument("action", choices=("add", "remove"), help="add o remove")
    lb.add_argument("name", help="nombre de la label (p. ej. atta:needs-human)")
    lb.set_defaults(func=_guarded(cmd_label))

    h = subparsers.add_parser("handoff", help="Deja el PR listo para que una persona lo mergee.",
                              description="Entrega por riesgo (delivery.auto_merge_up_to): "
                                          "exige etapa approve y un decision.md = APPROVE "
                                          "escrito en esa etapa. Verifica el PR (base de "
                                          "integración, rama atta/<id>), sincroniza con "
                                          "origin/<integración>, corre el Filtro merge-checks y "
                                          "empuja, como merge; luego saca el PR de borrador y "
                                          "el job pasa a awaiting-merge. Un fallo en esos pasos "
                                          "deja el job en needs-human. Después la Reina comenta "
                                          "en el PR y pone la label needs_review "
                                          "(atta:needs-review) en el issue (la crea si falta): "
                                          "si fallan, solo avisan (handoff.md, ## Avisos). En "
                                          "needs-human retoma un handoff escalado si la última "
                                          "decisión archivada es APPROVE vigente, el PR sigue "
                                          "abierto contra la rama de integración y HEAD es el "
                                          "commit que pasó el Filtro; si no, se rechaza sin "
                                          "cambios. Nunca mergea. Si al sincronizar cambió el "
                                          "diff del job, vuelve a review; si hay conflicto, "
                                          "vuelve a build con un feedback automático (acotado "
                                          "por sync_attempts; sale 0). Sale 0 si queda "
                                          "esperando, 1 si no pasó, 2 si se rechaza, 3 si otra sesión tiene "
                                          "ocupado el lock de la rama base (espera 300 s; no cambia "
                                          "nada, se repite).")
    h.add_argument("job", help="id del job")
    h.set_defaults(func=_guarded(cmd_handoff))

    m = subparsers.add_parser("merge", help="Sincroniza, pasa el Filtro y mergea a develop.",
                              description="Exige etapa approve y un decision.md = APPROVE "
                                          "escrito en esa etapa. Mergea "
                                          "origin/<integración> en el worktree, corre el Filtro "
                                          "merge-checks, empuja, verifica la base del PR y usa "
                                          "gh pr merge --match-head-commit. Cualquier fallo deja "
                                          "el job en needs-human con el motivo. Tras el merge "
                                          "cierra el issue, quita la label de la cola y borra "
                                          "la rama atta/<id> (remota y local) y el worktree si "
                                          "está limpio; esos pasos solo avisan. Se puede "
                                          "repetir: en merging consulta el PR en GitHub y "
                                          "termina (MERGED con el sha del Filtro) o retoma "
                                          "(abierto); cerrado sin merge o con otro sha va a "
                                          "needs-human; en merged no hace nada. En "
                                          "awaiting-merge consulta el PR: abierto, sigue "
                                          "esperando (sale 0 sin cambios); mergeado en la rama "
                                          "de integración, cierra el ciclo como un merge propio "
                                          "(también quita atta:needs-review); cerrado sin merge o "
                                          "con otra base, needs-human; si GitHub lo marca "
                                          "CONFLICTING, vuelve a build con un feedback "
                                          "automático (UNKNOWN sigue esperando). Si al "
                                          "sincronizar cambió el diff del job, vuelve a review; "
                                          "si hay conflicto, a build con feedback automático "
                                          "(ambos acotados por sync_attempts; salen 0). Sale 0 "
                                          "si mergea, 1 si no pasó, 2 si se rechaza, 3 si otra sesión tiene "
                                          "ocupado el lock de la rama base (espera 300 s; no cambia "
                                          "nada, se repite). El lock se suelta al quedar el job "
                                          "en merged.")
    m.add_argument("job", help="id del job")
    m.set_defaults(func=_guarded(cmd_merge))
