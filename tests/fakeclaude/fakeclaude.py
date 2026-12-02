"""Fake `claude` for tests: behaviour from the JSON plan named by $FAKECLAUDE_PLAN.

Plan keys: "agents" ({agent name: response}) and "default" (response for any other agent; without
it an unknown agent fails like claude: exit 1, stderr "--agent '<x>' not found"). A response may
have "stdout" (a string printed as is) or "json" (an object printed as JSON), "stderr", "exit"
(default 0) and "delay" (seconds to sleep before answering). The agent is the value after --agent.
Every call is appended as one JSON line {"argv", "cwd", "stdin_is_tty"} to "$FAKECLAUDE_PLAN.calls"
(one line per write, so parallel calls do not clobber each other).
A response may also be a list: the n-th call to that agent (0-based) uses the n-th item, the last
one repeats.
"""

import json
import os
import sys
import time


def _opt(argv, name):
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    path = os.environ["FAKECLAUDE_PLAN"]
    with open(path, encoding="utf-8") as fh:
        plan = json.load(fh)
    record = {"argv": argv, "cwd": os.getcwd(), "stdin_is_tty": sys.stdin.isatty()}
    agent = _opt(argv, "--agent")
    before = 0
    if os.path.exists(path + ".calls"):
        with open(path + ".calls", encoding="utf-8") as fh:
            before = sum(1 for line in fh if json.loads(line)["argv"][
                json.loads(line)["argv"].index("--agent") + 1] == agent)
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
