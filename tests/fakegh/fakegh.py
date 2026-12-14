"""Fake `gh` for tests: state and call log in the JSON file named by $FAKEGH_STATE.

State keys: "user" (login), "issues" ({number: issue}), "prs" ([pr]; `pr merge` sets "state"
MERGED and "headRefOid" from --match-head-commit), "fail" ({"<cmd> <sub>": "stderr text"} makes
that command exit 1), "comments" (issue/PR comments; the id of one is its 1-based position; `api
.../issues/comments/<id> --method PATCH --input -` edits its body and counts it in "edits"), "calls" (appended: {"argv": [...], "stdin": text|null}), "repo_labels"
(optional list of label names that exist in the repository: when present, `issue edit
--add-label X` fails like GitHub if X is not in it, and `label create X` adds it).
`issue create` adds an OPEN issue (next free number) with its --label and prints its URL; with
"repo_labels" an unknown --label fails like GitHub. `issue list --state all` also lists closed ones.
Without "repo_labels" every label exists and `label create` / `label list` are unsupported (exit 1).
`gh --version`, `auth status` (logged in unless "fail" has "auth status") and `repo view`
("repo" object, default {"name": "r"}) are what `atta doctor` asks.
Accounts: "accounts" ({login: token}) makes `auth token --user <login>` print that login's token
(unknown login: exit 1 like gh) and `api user` answer the login whose token is in $GH_TOKEN (a
token nobody owns: exit 1 "Bad credentials"; no $GH_TOKEN: "user"). Each call also appends to "envs" (same index as "calls"):
{"gh_token_login": the login $GH_TOKEN belongs to, "unknown" or null when unset, "token_vars":
[names among GH_TOKEN/GITHUB_TOKEN/... that are set], "git_config": [[key, value]] from
GIT_CONFIG_*} (never a token value), and "repo_access" ({login: false}) hides `repo view` from
that login. "repo_perm" ({login: "READ"}) fills viewerPermission.
Only the subcommands Atta uses are implemented; anything else exits 1.
"""

import json
import os
import sys


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _save(path, state):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)


def _opt(argv, name, default=None):
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith(name + "="):
            return arg[len(name) + 1:]
    return default


def _pick(obj, fields):
    if not fields:
        return obj
    return {k: obj.get(k) for k in fields.split(",")}


def _out(data):
    sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")


def _pr(state, ref):
    for pr in state["prs"]:
        if str(pr["number"]) == str(ref) or pr.get("url") == ref:
            return pr
    sys.stderr.write(f"no pull requests found for {ref}\n")
    sys.exit(1)


def main(argv):
    # The real gh (Go) reads and writes UTF-8 on every OS; so does the fake.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    path = os.environ["FAKEGH_STATE"]
    state = _load(path)
    state.setdefault("calls", [])
    state.setdefault("issues", {})
    state.setdefault("prs", [])
    stdin = (sys.stdin.read() if "-" in argv and (_opt(argv, "--body-file") == "-"
                                                  or _opt(argv, "--input") == "-") else None)
    accounts = state.get("accounts", {})
    owner = {tok: login for login, tok in accounts.items()}
    tok = os.environ.get("GH_TOKEN")
    count = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    env = {"gh_token_login": None if tok is None else owner.get(tok, "unknown"),
           "token_vars": [v for v in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN",
                                      "GITHUB_ENTERPRISE_TOKEN") if os.environ.get(v)],
           "git_config": [[os.environ.get(f"GIT_CONFIG_KEY_{i}"),
                           os.environ.get(f"GIT_CONFIG_VALUE_{i}")] for i in range(count)]}
    state["calls"].append({"argv": argv, "stdin": stdin})
    state.setdefault("envs", []).append(env)   # same index as "calls"
    _save(path, state)

    key = " ".join(argv[:2])
    if key in state.get("fail", {}):
        sys.stderr.write(state["fail"][key] + "\n")
        return 1
    fields = _opt(argv, "--json")

    if key == "--version":
        sys.stdout.write("gh version 2.0.0 (fakegh)\nhttps://github.com/cli/cli\n")
    elif key == "auth status":
        sys.stdout.write("github.com\n  Logged in to github.com account "
                         f"{state.get('user', 'operador')}\n")
    elif key == "auth token":
        login = _opt(argv, "--user")
        found = {k.casefold(): v for k, v in accounts.items()}.get((login or "").casefold())
        if found is None:
            sys.stderr.write(f"no oauth token found for {login}\n")
            return 1
        sys.stdout.write(found + "\n")
    elif key == "repo view":
        who = env["gh_token_login"]
        if who is not None and state.get("repo_access", {}).get(who) is False:
            sys.stderr.write("GraphQL: Could not resolve to a Repository (repository)\n")
            return 1
        repo = dict(state.get("repo", {"name": "r"}))
        if who in state.get("repo_perm", {}):
            repo["viewerPermission"] = state["repo_perm"][who]
        _out(_pick(repo, fields))
    elif key == "label list" and "repo_labels" in state:
        _out([_pick({"name": n}, fields) for n in state["repo_labels"]])
    elif key == "api user":
        who = env["gh_token_login"]
        if who == "unknown":
            sys.stderr.write("gh: Bad credentials (HTTP 401)\n")
            return 1
        sys.stdout.write((who or state.get("user", "operador")) + "\n")
    elif key == "issue list":
        label = _opt(argv, "--label")
        everything = _opt(argv, "--state") == "all"
        rows = [i for i in state["issues"].values()
                if (everything or i.get("state", "OPEN") == "OPEN")
                and (label is None or label in [lb["name"] for lb in i.get("labels", [])])]
        _out([_pick(i, fields) for i in sorted(rows, key=lambda i: i["number"])])
    elif key == "issue create":
        label = _opt(argv, "--label")
        if label and "repo_labels" in state and label not in state["repo_labels"]:
            sys.stderr.write(f"could not add label: '{label}' not found\n")
            return 1
        number = max([int(n) for n in state["issues"]] + [0]) + 1
        url = f"https://github.com/o/r/issues/{number}"
        state["issues"][str(number)] = {
            "number": number, "url": url, "state": "OPEN", "title": _opt(argv, "--title"),
            "body": stdin, "labels": [{"name": label}] if label else []}
        sys.stdout.write("Creating issue in o/r\n\n" + url + "\n")
    elif key == "issue view":
        issue = state["issues"].get(str(argv[2]))
        if issue is None:
            sys.stderr.write(f"Could not resolve to an issue with the number of {argv[2]}.\n")
            return 1
        _out(_pick(issue, fields))
    elif key in ("issue comment", "pr comment"):
        state["comments"] = state.get("comments", [])
        state["comments"].append({"on": argv[0], "number": argv[2], "body": stdin})
        cid = len(state["comments"])  # the id of a comment is its position (1-based)
        sys.stdout.write(f"https://github.com/o/r/issues/{argv[2]}#issuecomment-{cid}\n")
    elif argv[0] == "api" and len(argv) > 1 and "/collaborators/" in argv[1] \
            and argv[1].endswith("/permission"):
        # `gh api repos/{owner}/{repo}/collaborators/<login>/permission --jq .permission`
        login = argv[1].split("/collaborators/")[1].split("/")[0]
        perms = {k.casefold(): v for k, v in state.get("permissions", {}).items()}
        sys.stdout.write(perms.get(login.casefold(), "read") + "\n")
    elif argv[0] == "api" and len(argv) > 1 and "/issues/comments/" in argv[1]:
        # `gh api repos/{owner}/{repo}/issues/comments/<id> --method PATCH --input -` (body JSON)
        cid = int(argv[1].rsplit("/", 1)[1])
        if not 1 <= cid <= len(state.get("comments", [])):
            sys.stderr.write("gh: Not Found (HTTP 404)\n")
            return 1
        state["comments"][cid - 1]["body"] = json.loads(stdin)["body"]
        edits = state.setdefault("edits", {})
        edits[str(cid)] = edits.get(str(cid), 0) + 1
    elif key == "issue close":
        issue = state["issues"].get(str(argv[2]))
        if issue is None:
            sys.stderr.write(f"Could not resolve to an issue with the number of {argv[2]}.\n")
            return 1
        issue["state"] = "CLOSED"
        issue["state_reason"] = _opt(argv, "--reason")
        text = _opt(argv, "--comment")
        if text is not None:
            state["comments"] = state.get("comments", [])
            state["comments"].append({"on": "issue", "number": argv[2], "body": text,
                                      "via": "close"})
    elif key in ("issue edit", "pr edit"):
        target = state["issues"].setdefault(str(argv[2]), {"number": int(argv[2]), "labels": []})
        labels = target.setdefault("labels", [])
        add, remove = _opt(argv, "--add-label"), _opt(argv, "--remove-label")
        if add and "repo_labels" in state and add not in state["repo_labels"]:
            sys.stderr.write(f"failed to update https://github.com/o/r/issues/{argv[2]}: "
                             f"'{add}' not found\n")
            return 1
        if add and add not in [lb["name"] for lb in labels]:
            labels.append({"name": add})
        if remove:
            target["labels"] = [lb for lb in labels if lb["name"] != remove]
    elif key == "label create" and "repo_labels" in state:
        # Only modelled with "repo_labels"; otherwise unsupported (test_init relies on that).
        if argv[2] not in state["repo_labels"]:
            state["repo_labels"].append(argv[2])
    elif key == "pr list":
        head = _opt(argv, "--head")
        rows = [p for p in state["prs"] if p.get("state", "OPEN") == "OPEN"
                and (head is None or p["headRefName"] == head)]
        _out([_pick(p, fields) for p in rows])
    elif key == "pr create":
        number = 100 + len(state["prs"]) + 1
        url = f"https://github.com/o/r/pull/{number}"
        state["prs"].append({"number": number, "url": url, "state": "OPEN",
                             "baseRefName": _opt(argv, "--base"),
                             "headRefName": _opt(argv, "--head"),
                             "isDraft": "--draft" in argv, "title": _opt(argv, "--title"),
                             "body": stdin})
        sys.stdout.write(url + "\n")
    elif key == "pr view":
        _out(_pick(_pr(state, argv[2]), fields))
    elif key == "pr ready":
        _pr(state, argv[2])["isDraft"] = False
    elif key == "pr merge":
        pr = _pr(state, argv[2])
        pr["state"] = "MERGED"
        # GitHub keeps the head the PR had when merged (headRefOid).
        pr["headRefOid"] = _opt(argv, "--match-head-commit", pr.get("headRefOid"))
    else:
        sys.stderr.write(f"fakegh: comando no soportado: {' '.join(argv)}\n")
        return 1
    _save(path, state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
