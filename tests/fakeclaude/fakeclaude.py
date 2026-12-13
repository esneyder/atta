"""Fake `claude` for tests: behaviour from the JSON plan named by $FAKECLAUDE_PLAN.

Plan keys: "agents" ({agent name: response}) and "default" (response for any other agent; without
it an unknown agent fails like claude: exit 1, stderr "--agent '<x>' not found"). A response may
have "stdout" (a string printed as is) or "json" (an object printed as JSON), "stderr", "exit"
(default 0) and "delay" (seconds to sleep before answering). The agent is the value after --agent.
Every call is appended as one JSON line {"argv", "cwd", "stdin_eof"} to "$FAKECLAUDE_PLAN.calls"
(one line per write, so parallel calls do not clobber each other).
A response may also be a list: the n-th call to that agent (0-based) uses the n-th item, the last
one repeats. Each record also has "env": the credential variables the call saw (CREDENTIAL_VARS).

`claude auth status|login|logout` (atta account) simulate the login per CLAUDE_CONFIG_DIR: login
writes <dir>/fake-login.json with the email of plan "login" ({"email", "exit"}) or --email;
status reports it (or a CLAUDE_CODE_OAUTH_TOKEN / ANTHROPIC_API_KEY in the environment) and, with no
CLAUDE_CONFIG_DIR, the personal session of plan "active_email"; logged out it exits 1.
"""

import contextlib
import json
import os
import sys
import time

CREDENTIAL_VARS = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY",
                   "ANTHROPIC_AUTH_TOKEN")


def _opt(argv, name):
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
    return None


@contextlib.contextmanager
def _calls_lock(lock_path, timeout=30.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):
            # Windows: a lock file another fake just removed can still be "delete pending" and
            # O_EXCL then fails with PermissionError (access denied) instead of FileExistsError.
            if time.monotonic() > deadline:
                raise
            time.sleep(0.01)
    try:
        yield
    finally:
        os.close(fd)
        os.remove(lock_path)


def main(argv):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    path = os.environ["FAKECLAUDE_PLAN"]
    with open(path, encoding="utf-8") as fh:
        plan = json.load(fh)
    # stdin closed by the runner (DEVNULL) reads as EOF at once. isatty() cannot tell: on
    # Windows NUL is a character device and reports True.
    record = {"argv": argv, "cwd": os.getcwd(), "stdin_eof": sys.stdin.read() == "",
              "env": {k: os.environ[k] for k in CREDENTIAL_VARS if k in os.environ}}
    if argv[:1] == ["auth"]:
        with _calls_lock(path + ".calls.lock"):
            with open(path + ".calls", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return _auth(argv[1:], plan)
    agent = _opt(argv, "--agent")
    # Parallel fakes (spawn-group) share the calls file: count and append under an exclusive
    # lock file, or concurrent appends collide on Windows.
    with _calls_lock(path + ".calls.lock"):
        before = 0
        if os.path.exists(path + ".calls"):
            with open(path + ".calls", encoding="utf-8") as fh:
                before = sum(1 for line in fh if _opt(json.loads(line)["argv"], "--agent") == agent)
        with open(path + ".calls", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    response = plan.get("agents", {}).get(agent, plan.get("default"))
    if isinstance(response, list):
        response = response[min(before, len(response) - 1)]
    if response is None:
        sys.stderr.write(f"--agent '{agent}' not found. Available agents: none\n")
        return 1
    time.sleep(float(response.get("delay", 0)))
    if "json" in response:
        sys.stdout.write(json.dumps(response["json"], ensure_ascii=False) + "\n")
    elif "stdout" in response:
        sys.stdout.write(response["stdout"])
    if response.get("stderr"):
        sys.stderr.write(response["stderr"])
    return int(response.get("exit", 0))


def _auth(argv, plan):
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    login_file = os.path.join(folder, "fake-login.json") if folder else None
    action = argv[0] if argv else ""
    if action == "login":
        login = plan.get("login", {})
        if int(login.get("exit", 0)):
            sys.stderr.write("Login cancelled\n")
            return int(login["exit"])
        if login_file:
            with open(login_file, "w", encoding="utf-8") as fh:
                json.dump({"email": _opt(argv, "--email") or login.get("email")}, fh)
        sys.stdout.write("Login successful.\n")
        return 0
    if action == "logout":
        if login_file and os.path.exists(login_file):
            os.remove(login_file)
        sys.stdout.write("Successfully logged out.\n")
        return 0
    status = {"loggedIn": False, "authMethod": "none", "configDirectory": folder or "~/.claude"}
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        status.update(loggedIn=True, authMethod="oauth_token")
    elif os.environ.get("ANTHROPIC_API_KEY"):
        status.update(loggedIn=True, authMethod="api_key")
    elif login_file and os.path.exists(login_file):
        with open(login_file, encoding="utf-8") as fh:
            status.update(loggedIn=True, authMethod="claude.ai", email=json.load(fh)["email"])
    elif not folder and plan.get("active_email"):
        status.update(loggedIn=True, authMethod="claude.ai", email=plan["active_email"])
    sys.stdout.write(json.dumps(status) + "\n")
    return 0 if status["loggedIn"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
