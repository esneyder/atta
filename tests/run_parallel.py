"""Parallel test runner (stdlib only): `python -m tests.run_parallel [-j N]`.

Finds tests exactly like `python -m unittest discover -s tests` (same loader, same start dir used
as top-level dir), groups them by module and runs each module in its own `python -m unittest
<module>` subprocess, at most N at a time. Exit code: 0 if everything passed, 1 if anything
failed or a subprocess crashed, 5 if no tests were found (like unittest), 2 for bad arguments.
With `-j 1` all modules run in one subprocess, i.e. the sequential run.
"""

import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_START_DIR = Path(__file__).resolve().parent


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


def collect(start_dir, pattern="test*.py"):
    """Discover like `unittest discover -s start_dir`; return {module: [test ids]} (import errors count as a test)."""
    start_dir = str(start_dir)
    inserted = start_dir not in sys.path
    if inserted:
        sys.path.insert(0, start_dir)
    try:
        suite = unittest.TestLoader().discover(start_dir, pattern=pattern, top_level_dir=start_dir)
        modules = {}
        for test in _flatten(suite):
            if type(test).__name__ == "_FailedTest":  # import error: the module name is the "method"
                module = test._testMethodName
            else:
                module = type(test).__module__
            modules.setdefault(module, []).append(test.id())
        return modules
    finally:
        # Drop what discovery imported so it cannot shadow the children, and restore sys.path.
        for name in list(sys.modules):
            mod_file = getattr(sys.modules[name], "__file__", None)
            if mod_file and Path(mod_file).resolve().parent == Path(start_dir).resolve():
                del sys.modules[name]
        if inserted and start_dir in sys.path:
            sys.path.remove(start_dir)


def _run_shard(modules, start_dir):
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(start_dir), env.get("PYTHONPATH", "")]))
    began = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", *modules],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace",
    )
    return {
        "modules": modules, "code": proc.returncode, "output": proc.stdout,
        "seconds": time.monotonic() - began,
    }


def _ran(output):
    m = re.search(r"^Ran (\d+) tests?", output, re.M)
    return int(m.group(1)) if m else None


def _skipped(output):
    m = re.search(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", output, re.M)
    return int(m.group(1)) if m else 0


def build_shards(modules, jobs):
    """Biggest modules first (best balance with a pool); with 1 process, a single shard of everything."""
    ordered = sorted(modules, key=lambda m: (-len(modules[m]), m))
    if jobs == 1:
        return [sorted(modules)]
    return [[m] for m in ordered]


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tests.run_parallel", description=__doc__.split("\n\n")[0])
    parser.add_argument("-j", "--jobs", type=positive_int, default=os.cpu_count() or 1,
                        help="number of processes (default: CPU count; 1 = sequential run)")
    parser.add_argument("--start-dir", default=str(DEFAULT_START_DIR), help="directory to discover (default: tests/)")
    parser.add_argument("-p", "--pattern", default="test*.py", help="file pattern (default: test*.py)")
    parser.add_argument("--list", action="store_true", help="print the discovered test ids and exit")
    args = parser.parse_args(argv)

    modules = collect(args.start_dir, args.pattern)
    if args.list:
        for ids in modules.values():
            print("\n".join(ids))
        return 0

    total = sum(len(v) for v in modules.values())
    if total == 0:
        print("----------------------------------------------------------------------")
        print("Ran 0 tests in 0.000s\n\nNO TESTS RAN")
        return 5 if sys.version_info >= (3, 12) else 0  # like unittest: exit 5 is new in 3.12

    shards = build_shards(modules, args.jobs)
    workers = min(args.jobs, len(shards))
    print(f"Running {total} tests in {len(modules)} modules with {args.jobs} "
          f"process{'es' if args.jobs != 1 else ''}", flush=True)
    began = time.monotonic()
    ran = skipped = 0
    failed = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for res in pool.map(lambda s: _run_shard(s, args.start_dir), shards):
            n = _ran(res["output"])
            label = ", ".join(res["modules"]) if len(res["modules"]) <= 3 else f"{len(res['modules'])} modules"
            if res["code"] == 0:
                print(f"ok      {label} ({n} tests, {res['seconds']:.1f}s)", flush=True)
            else:
                failed.append(label)
                print(f"FAILED  {label} (exit code {res['code']}, {res['seconds']:.1f}s)", flush=True)
                print(res["output"].rstrip() + "\n", flush=True)
                if n is None:
                    print(f"{label}: the process ended without a test report (crash or abort)\n", flush=True)
            ran += n or 0
            skipped += _skipped(res["output"])
    elapsed = time.monotonic() - began
    print("----------------------------------------------------------------------")
    print(f"Ran {ran} tests in {elapsed:.3f}s\n")
    extra = f" (skipped={skipped})" if skipped else ""
    if failed:
        print(f"FAILED in: {', '.join(failed)}{extra}")
        return 1
    print(f"OK{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
