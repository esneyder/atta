"""Thin adapter over the GitHub CLI `gh` (arquitectura §12, F2 S3).

`gh` is `$ATTA_GH` when set (a path; a `.py` file runs with this Python, which is how the tests
inject a fake) or `gh` from the PATH. Every call is an argument list (never a shell), bodies go
through stdin (`--body-file -`), JSON output is parsed here and failures raise GhError in Spanish.

Comments written by Atta carry MARKER and a role signature; when reading an issue only comments
from its author and from the operator (`gh api user`) are kept, and the operator's marked ones count as «Atta»
(the issue author's marked comments stay theirs).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import subprocess
import sys

ENV_VAR = "ATTA_GH"
MARKER = "<!-- atta -->"  # the unsigned (pre-D6) form; readers recognise it through is_atta()
# One regex for «an Atta comment» and its factory id: `<!-- atta -->` (old) or
# `<!-- atta factory=<id> -->` (D6, S7; the id is exactly 12 lowercase hex). Matched anywhere in
# the body for recognition; `signed_factory_of` only where Atta signs it (start of the body,
# after at most one `@login ` mention).
_ATTA_MARK = re.compile(r"<!-- atta(?: factory=([0-9a-f]{12}))? -->")
_SIGNED_MARK = re.compile(r"\A(?:@[A-Za-z0-9][A-Za-z0-9_-]{0,38} )?<!-- atta factory=([0-9a-f]{12}) -->")
ATTA_AUTHOR = "Atta"
GH_TIMEOUT_S = 120
MERGE_METHODS = ("merge", "squash", "rebase")
ISSUE_FIELDS = "number,title,body,url,state,author,labels,comments"
QUEUE_FIELDS = "number,title,body,url,labels,author"
PR_FIELDS = "number,url,state,baseRefName,headRefName,isDraft,isCrossRepository"
# What a resumed merge needs to know: did GitHub merge it, and at which head (L22).
# `mergeable` (MERGEABLE, CONFLICTING or UNKNOWN while GitHub computes it) lets a PR that waits
# for a person notice a conflict with the integration branch (F3.x, S2).
MERGE_STATE_FIELDS = ("number,state,baseRefName,headRefName,headRefOid,isCrossRepository,"
                      "mergeable")

# Role key -> signature, in brand voice (arquitectura §3).
ROLES = {
    "exploradora": "La Exploradora",
    "guia": "La Guía",
    "vigia": "La Vigía",
    "cortadora": "La Cortadora",
    "filtro": "El Filtro",
    "jardineras": "Las Jardineras",
    "soldado": "El Soldado",
    "reina": "La Reina",
    "espina": "La Espina",
    "cultivadora": "La Cultivadora",
}


class GhError(RuntimeError):
    """`gh` is missing, failed or returned something unusable."""


def command() -> list[str]:
    """argv prefix that runs gh: $ATTA_GH (a .py runs with this interpreter) or `gh`."""
    exe = (os.environ.get(ENV_VAR) or "").strip() or "gh"
    if exe.lower().endswith(".py"):
        return [sys.executable, exe]
    return [exe]


_SCOPE: contextvars.ContextVar = contextvars.ContextVar("atta_gh_project", default=None)
_AUTH_ERROR = re.compile(r"HTTP 401|Bad credentials|not logged in|gh auth login|authentication",
                         re.IGNORECASE)


@contextlib.contextmanager
def project_scope(root):
    """gh calls made without a `cwd` inside this block use the GitHub account of the project at
    `root` (the single-project board answers for one project but never goes through cli.main).
    None changes nothing."""
    token = _SCOPE.set(None if root is None else str(root))
    try:
        yield
    finally:
        _SCOPE.reset(token)


def _call_env(cwd) -> dict | None:
    """The environment for a gh call in `cwd` (or in the current project_scope): the GitHub
    account linked to the project that owns the directory (accounts.github_env_for_dir), None to
    inherit os.environ as is. GhError when the linked account has no session (never another
    account in its place).

    Without a directory, a process Atta prepared for one project (cli.main) refreshes its own
    environment when the token grew old, so git, which reads os.environ, follows."""
    from . import accounts
    target = cwd if cwd is not None else _SCOPE.get()
    try:
        if target is not None:
            return accounts.github_env_for_dir(os.environ, target)
        root = os.environ.get(accounts.MARK_ROOT)
        if root:
            env = accounts.github_env(os.environ, root)
            if env != os.environ:
                accounts.apply_environ(env)
        return None
    except accounts.AccountsError as exc:
        raise GhError(str(exc)) from exc


def _forget_rejected_token(env, detail: str) -> None:
    """A gh call with an Atta-prepared token failed on authentication: forget that token."""
    prepared = os.environ if env is None else env
    if prepared.get("GH_TOKEN") and prepared.get("ATTA_GITHUB_ACCOUNT") \
            and _AUTH_ERROR.search(detail):
        from . import accounts
        accounts.forget_token(prepared.get(accounts.MARK_ROOT), prepared.get(accounts.MARK_ACCOUNT))


def run(args: list[str], *, input: str | None = None, cwd=None, timeout: float | None = None) -> str:
    """Run `gh <args>` and return stdout; GhError on any failure. `cwd` is the directory gh runs
    in (gh picks the repository from it); None keeps the caller's directory. `timeout` (seconds)
    replaces GH_TIMEOUT_S for this call."""
    limit = GH_TIMEOUT_S if timeout is None else timeout
    argv = [*command(), *[str(a) for a in args]]
    label = " ".join(str(a) for a in args[:2])
    if cwd is not None and not os.path.isdir(cwd):
        raise GhError(f"La carpeta del proyecto no existe: {cwd}.")
    env = _call_env(cwd)
    try:
        proc = subprocess.run(argv, input=input, capture_output=True, text=True, env=env,
                              encoding="utf-8", errors="replace",
                              stdin=None if input is not None else subprocess.DEVNULL,
                              timeout=limit, cwd=None if cwd is None else str(cwd))
    except FileNotFoundError:
        raise GhError(f"No se encontró gh ({argv[0]}). Instálalo desde https://cli.github.com "
                      "y corre `gh auth login`.") from None
    except subprocess.TimeoutExpired:
        raise GhError(f"gh {label} no respondió en {limit:g} s.") from None
    except OSError as exc:
        raise GhError(f"No se pudo ejecutar gh: {exc}.") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
        _forget_rejected_token(env, detail)
        raise GhError(f"gh {label} falló: {detail}")
    return proc.stdout


def run_json(args: list[str], **kw):
    out = run(args, **kw)
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        label = " ".join(str(a) for a in args[:2])
        raise GhError(f"gh {label} no devolvió JSON válido.") from None


# ---------------------------------------------------------------- reads

def operator(*, cwd=None, timeout: float | None = None) -> str:
    login = run(["api", "user", "--jq", ".login"], cwd=cwd, timeout=timeout).strip()
    if not login:
        raise GhError("gh api user no devolvió el usuario; corre `gh auth login`.")
    return login


_OPERATOR: dict[tuple, str] = {}


def operator_cached(*, cwd=None, timeout: float | None = None) -> str | None:
    """The operator's login, asked once per process (`gh api user`). None when the lookup fails:
    the caller (a courtesy mention) then behaves as if the author were not the operator. A
    failure is never cached."""
    try:
        env = _call_env(cwd)
    except GhError:
        return None
    account = (os.environ if env is None else env).get("ATTA_GITHUB_ACCOUNT")
    key = (tuple(command()), None if cwd is None else str(cwd))
    if account:  # a project linked to an account asks (and caches) for that account's login
        key += (account,)
    if key not in _OPERATOR:
        try:
            _OPERATOR[key] = operator(cwd=cwd, timeout=timeout)
        except GhError:
            return None
    return _OPERATOR[key]


def clear_operator_cache() -> None:
    _OPERATOR.clear()


def mention_for(job: dict, *, cwd=None) -> str:
    """`@login ` to open an Atta comment about a job that waits or was rejected (S6): the job's
    author, unless it is missing, a bot or the operator (case-insensitive). If the operator
    cannot be read, the author is still mentioned (mentioning the operator is harmless)."""
    author = job.get("author")
    if not isinstance(author, str) or not author or job.get("author_is_bot") is True \
            or author.startswith("app/"):
        return ""
    if same_login(author, operator_cached(cwd=cwd)):
        return ""
    return f"@{author} "


_PERMISSIONS: dict[tuple, str] = {}
_LOGIN_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,38})")
WRITE_PERMISSIONS = frozenset({"admin", "maintain", "write"})


def clear_permission_cache() -> None:
    _PERMISSIONS.clear()


def permission(login: str, *, cwd=None) -> str:
    """The login's permission on this repo (admin, maintain, write, triage, read or none), cached
    per login for the process. GitHub logins are case-insensitive. GhError if the lookup fails
    (a failure is never cached)."""
    if not isinstance(login, str) or not _LOGIN_RE.fullmatch(login):
        # Fail closed without calling gh: never interpolate an arbitrary string into the API path.
        raise GhError(f"el login {login!r} no es un login válido de GitHub.")
    key = (tuple(command()), os.path.realpath(os.getcwd() if cwd is None else str(cwd)),
           login.casefold())
    if key not in _PERMISSIONS:
        out = run(["api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission",
                   "--jq", ".permission"], cwd=cwd).strip().lower()
        if not out:
            raise GhError(f"gh api no devolvió el permiso de @{login}.")
        _PERMISSIONS[key] = out
    return _PERMISSIONS[key]


def can_write(login: str, *, cwd=None) -> bool:
    """True when the login may write to the repo (admin, maintain or write)."""
    return permission(login, cwd=cwd) in WRITE_PERMISSIONS


def same_login(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and a.casefold() == b.casefold()


def list_issues(label: str, limit: int = 100) -> list[dict]:
    rows = run_json(["issue", "list", "--label", label, "--state", "open", "--json",
                     QUEUE_FIELDS, "--limit", str(limit)])
    if not isinstance(rows, list):
        raise GhError("gh issue list no devolvió una lista.")
    return rows


def view_issue(number: int, *, cwd=None) -> dict:
    data = run_json(["issue", "view", str(int(number)), "--json", ISSUE_FIELDS], cwd=cwd)
    if not isinstance(data, dict):
        raise GhError("gh issue view no devolvió un objeto.")
    return data


def pr_comments(ref) -> list[dict]:
    """The comments of a PR (conversation tab; review comments on diff lines are not read)."""
    data = run_json(["pr", "view", str(ref), "--json", "comments"])
    rows = data.get("comments") if isinstance(data, dict) else None
    return [c for c in rows or [] if isinstance(c, dict)]


def find_pr(head: str) -> dict | None:
    """The open PR whose head is `head`, or None."""
    rows = run_json(["pr", "list", "--head", head, "--state", "open", "--json", PR_FIELDS])
    rows = [r for r in rows if isinstance(r, dict) and r.get("headRefName") == head]
    return rows[0] if rows else None


def view_pr(ref) -> dict:
    data = run_json(["pr", "view", str(ref), "--json", PR_FIELDS])
    if not isinstance(data, dict):
        raise GhError("gh pr view no devolvió un objeto.")
    return data


def merge_state(ref) -> dict:
    """The PR's state and head sha as GitHub sees them now (`headRefOid` stays the merged head
    once the PR is MERGED)."""
    data = run_json(["pr", "view", str(ref), "--json", MERGE_STATE_FIELDS])
    if not isinstance(data, dict):
        raise GhError("gh pr view no devolvió un objeto.")
    return data


def login_of(author) -> str | None:
    if isinstance(author, dict):
        return author.get("login") or None
    return author if isinstance(author, str) and author else None


def is_bot_author(author) -> bool:
    """A bot author: `is_bot` true or a login `app/...` (GitHub Apps)."""
    login = login_of(author) or ""
    return (isinstance(author, dict) and author.get("is_bot") is True) or login.startswith("app/")


def is_atta(body) -> bool:
    """True when the comment body carries Atta's marker, with or without a factory id."""
    return isinstance(body, str) and _ATTA_MARK.search(body) is not None


def factory_of(body) -> str | None:
    """The factory id inside Atta's marker, or None (no marker, or the old unsigned one)."""
    found = _ATTA_MARK.search(body) if isinstance(body, str) else None
    return found.group(1) if found else None


def signed_factory_of(body) -> str | None:
    """The factory id of a marker sitting where Atta signs it: the very start of the body, after
    at most one `@login ` mention. Not inside a quote, a code fence or mid-text."""
    found = _SIGNED_MARK.match(body) if isinstance(body, str) else None
    return found.group(1) if found else None


def labels_of(item: dict) -> list[str]:
    return [lb.get("name") if isinstance(lb, dict) else lb for lb in item.get("labels") or []]


def filter_comments(comments, issue_author: str | None, operator_login: str | None) -> list[dict]:
    """Comments by the issue author or the operator as {author, body}.

    Only the operator's comments carrying MARKER are «Atta»; anyone else can type the marker.
    """
    allowed = {a.casefold() for a in (issue_author, operator_login) if a}
    kept = []
    for c in comments or ():
        login = login_of(c.get("author")) if isinstance(c, dict) else None
        if not login or login.casefold() not in allowed:
            continue
        body = c.get("body") or ""
        marked = same_login(login, operator_login) and is_atta(body)
        kept.append({"author": ATTA_AUTHOR if marked else login, "body": body})
    return kept


# ---------------------------------------------------------------- writes

def sign(role: str, text: str, mention: str = "", factory_id: str | None = None) -> str:
    """Body of an Atta comment: marker, text and the role signature. `mention` (`@login `, see
    mention_for) opens the first line, before the marker: the marker is matched anywhere in the
    body. `factory_id` (factory.get_id) goes inside the marker: `<!-- atta factory=<id> -->`."""
    try:
        name = ROLES[role]
    except KeyError:
        raise GhError(f"Rol desconocido: {role}. Usa: {', '.join(ROLES)}.") from None
    mark = f"<!-- atta factory={factory_id} -->" if factory_id else MARKER
    return f"{mention}{mark}\n{text.strip()}\n\n— {name} · Atta\n"


_COMMENT_ID = re.compile(r"#issuecomment-(\d+)")


def post_comment(kind: str, number: int, body: str, *, cwd=None) -> int | None:
    """Post a comment and return its id (parsed from the URL `gh` prints), or None."""
    if kind not in ("issue", "pr"):
        raise GhError(f"Destino de comentario desconocido: {kind}.")
    out = run([kind, "comment", str(int(number)), "--body-file", "-"], input=body, cwd=cwd)
    found = _COMMENT_ID.search(out or "")
    return int(found.group(1)) if found else None


def comment(kind: str, number: int, body: str, *, cwd=None) -> None:
    post_comment(kind, number, body, cwd=cwd)


_ISSUE_URL = re.compile(r"\Ahttps://github\.com/([^/\s]+)/([^/\s]+)/(?:issues|pull)/\d+/?\Z")
JOURNAL_MARKER = "<!-- atta:journal"


def repo_of(issue_url) -> str | None:
    """`owner/repo` from https://github.com/<owner>/<repo>/issues/N, or None."""
    found = _ISSUE_URL.match(issue_url) if isinstance(issue_url, str) else None
    return f"{found.group(1)}/{found.group(2)}" if found else None


def drop_journal(comments) -> list[dict]:
    """The comments without Atta's journal comment (it never goes into a job's issue.md, S3)."""
    return [c for c in comments or [] if JOURNAL_MARKER not in str(c.get("body") or "")]


def edit_comment(comment_id: int, body: str, *, cwd=None, repo: str | None = None) -> None:
    """Replace the body of an issue/PR comment (`gh api` PATCH). `repo` is `owner/repo`; without
    it gh fills {owner}/{repo} from the directory."""
    path = f"repos/{repo}" if repo else "repos/{owner}/{repo}"
    run(["api", f"{path}/issues/comments/{int(comment_id)}",
         "--method", "PATCH", "--input", "-"], input=json.dumps({"body": body}), cwd=cwd)


def close_issue(number: int) -> None:
    """Close the issue as completed. GitHub only closes issues through «Closes #n» when the PR
    lands on the default branch; Atta integrates into develop, so it closes them. The closing
    comment goes first through `comment` (stdin), never as a multi-line `--comment` argument."""
    run(["issue", "close", str(int(number)), "--reason", "completed"])


def _label_missing(exc: GhError, name: str) -> bool:
    """gh reports an unknown label as `... 'name' not found` (L31)."""
    text = str(exc)
    return "not found" in text.lower() and name in text


def create_label(name: str, color: str, description: str) -> None:
    run(["label", "create", name, "--color", color, "--description", description, "--force"])


def edit_label(number: int, action: str, name: str,
               create: tuple[str, str] | None = None) -> None:
    """Add or remove a label on an issue. With `create` = (color, description), an add that
    fails because the repository lacks the label creates it (`gh label create --force`) and
    retries once (L31: a project prepared before the label existed); if the creation fails,
    GhError says so."""
    flags = {"add": "--add-label", "remove": "--remove-label"}
    if action not in flags:
        raise GhError(f"Acción de label desconocida: {action} (usa add o remove).")
    argv = ["issue", "edit", str(int(number)), flags[action], name]
    try:
        run(argv)
    except GhError as exc:
        if action != "add" or create is None or not _label_missing(exc, name):
            raise
        try:
            create_label(name, *create)
        except GhError as failed:
            raise GhError(f"La label {name} no existe en el repositorio y no se pudo crear: "
                          f"{failed}") from None
        run(argv)


def create_pr(head: str, base: str, title: str, body: str) -> str:
    """Open a draft PR and return its URL."""
    out = run(["pr", "create", "--draft", "--base", base, "--head", head, "--title", title,
               "--body-file", "-"], input=body)
    urls = re.findall(r"https://\S+/pull/\d+", out)
    if not urls:
        raise GhError("gh pr create no devolvió la URL del PR.")
    return urls[-1]


def create_issue(title: str, body: str, label: str,
                 create: tuple[str, str] | None = None) -> int:
    """Open an issue with one label and return its number (K1: the ratchet issue). With
    `create` = (color, description), a repository without the label gets it and the issue is
    retried once, like `edit_label` (L31)."""
    argv = ["issue", "create", "--title", title, "--label", label, "--body-file", "-"]
    try:
        out = run(argv, input=body)
    except GhError as exc:
        if create is None or not _label_missing(exc, label):
            raise
        try:
            create_label(label, *create)
        except GhError as failed:
            raise GhError(f"La label {label} no existe en el repositorio y no se pudo crear: "
                          f"{failed}") from None
        out = run(argv, input=body)
    numbers = re.findall(r"https://\S+/issues/(\d+)", out)
    if not numbers:
        raise GhError("gh issue create no devolvió la URL del issue.")
    return int(numbers[-1])


def find_issue(label: str, title: str) -> int | None:
    """Number of an issue with `label` and exactly `title`, open or closed; None if there is none
    (K1: an issue opened before its number reached lessons.md is reused, never duplicated)."""
    rows = run_json(["issue", "list", "--label", label, "--state", "all", "--json",
                     "number,title", "--limit", "500"])
    if not isinstance(rows, list):
        raise GhError("gh issue list no devolvió una lista.")
    for row in rows:
        if isinstance(row, dict) and row.get("title") == title:
            return int(row["number"])
    return None


def ready_pr(number: int) -> None:
    run(["pr", "ready", str(int(number))])


def merge_pr(number: int, head_sha: str, method: str) -> None:
    """Merge only if the PR head is still `head_sha` (no admin, no auto, no branch deletion)."""
    if method not in MERGE_METHODS:
        raise GhError(f"merge_method «{method}» no es válido (usa: {', '.join(MERGE_METHODS)}).")
    if not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head_sha):
        raise GhError("merge necesita el sha exacto que pasó el Filtro.")
    run(["pr", "merge", str(int(number)), f"--{method}", "--match-head-commit", head_sha])
