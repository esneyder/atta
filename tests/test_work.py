"""`atta work` (A3 T3, S1, S4, S5, S6, S8): the deterministic conductor.

Two layers. `ScriptedTests` drive `atta work --once` through the public CLI with a scripted spine
(`work.run_spine` patched: every spine command the conductor would run returns what the test says)
and the real runner against tests/fakeclaude (`$ATTA_CLAUDE`), so each rule of the loop is
exercised alone. `EndToEndTests` run the real spine as subprocesses (fakegh, real git) from a
new issue through the Exploradora's intake to the next stage.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import REPO_ROOT, TempDirMixin
from test_flow import FlowBase, JID as FLOW_JID

from atta.spine import cli, config, runner, store, work
from atta.spine.lock import job_lock
from atta.spine.next import CLOSE_MARK, OPEN_MARK

FAKE = REPO_ROOT / "tests" / "fakeclaude" / "fakeclaude.py"
JID = "12-agregar-exportacion-a-csv"
JID2 = "13-otra-tarea"
SPAWN = {"action": "spawn", "agent": "atta-cortadora", "model": "haiku", "prompt": "p1"}
WAIT = {"action": "wait", "reason": "espera a una persona"}


def ok_json(result="respuesta", **extra):
    data = {"type": "result", "subtype": "success", "is_error": False,
            "terminal_reason": "completed", "api_error_status": None, "result": result,
            "total_cost_usd": None, "permission_denials": []}  # cost: set per test (U6)
    data.update(extra)
    return data


def failed_json(status, result="se acabó"):
    return ok_json(result, is_error=True, terminal_reason="api_error", api_error_status=status)


def nxt(action):
    return work.Proc(0, json.dumps(action), "")


class Script:
    """Stands in for `work.run_spine`: per command name a list of Proc (or callables); the last
    item repeats. Records every call (the argv after `atta`)."""

    def __init__(self, **by_cmd):
        self.by = {k: list(v) for k, v in by_cmd.items()}
        self.by.setdefault("queue", [work.Proc(0, "[]", "")])
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, root, jobs_dir, rest, timeout=0):
        with self.lock:
            self.calls.append(list(rest))
            items = self.by.get(rest[0]) or [work.Proc(0, "", "")]
            item = items.pop(0) if len(items) > 1 else items[0]
        return item(rest) if callable(item) else item

    def of(self, cmd):
        return [c for c in self.calls if c[0] == cmd]


REAL_NOTIFY_PASS = work._notify_pass


class WorkBase(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        work._reset_closing()  # a forced exit under test calls kill_inflight
        self.addCleanup(work._reset_closing)
        self.root = self.tmp / "proj"
        (self.root / "atta").mkdir(parents=True)
        self.jobs_dir = self.tmp / "jobs"
        self.plan = self.tmp / "plan.json"
        self.cfg = config.with_defaults({})
        self.store = store.JobStore(self.jobs_dir)
        patcher = mock.patch.dict(os.environ, {"ATTA_CLAUDE": str(FAKE),
                                               "FAKECLAUDE_PLAN": str(self.plan)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.set_plan()
        # U11: a conductor test never sends a real notice (test_notify covers the real path)
        patcher = mock.patch.object(work, "_notify_pass")
        self.notify_pass = patcher.start()
        self.addCleanup(patcher.stop)

    def set_plan(self, default=None, **agents):
        plan = {"agents": agents}
        if default is not None:
            plan["default"] = default
        self.plan.write_text(json.dumps(plan), encoding="utf-8")

    def claude_calls(self):
        path = Path(str(self.plan) + ".calls")
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def write_config(self, **fields):
        (self.root / "atta" / "config.json").write_text(json.dumps(fields), encoding="utf-8")

    def make_job(self, issue=12, title="Agregar exportación a CSV", stage="intake"):
        job = self.store.create(issue, title, None, self.cfg)
        if stage != "intake":
            job["stage"] = stage
            self.store.save(job)
        return job["id"]

    def job_bytes(self, jid=JID):
        return (self.store.job_dir(jid) / "job.json").read_bytes()

    def cli(self, *argv, script=None):
        """`atta work ...` through cli.main; returns (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            if script is not None:
                stack.enter_context(mock.patch.object(work, "run_spine", script))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "work", *argv])
        return code, out.getvalue(), err.getvalue()

    def once(self, script):
        code, out, err = self.cli("--once", script=script)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def log_text(self):
        return (self.jobs_dir / ".work" / "work.log").read_text(encoding="utf-8")


class IntegrityTests(WorkBase):
    """The conductor stops when the guard wiring (.claude/settings.json, .claude/agents/*,
    atta/config.json) changes while it runs."""

    def setUp(self):
        super().setUp()
        (self.root / ".claude" / "agents").mkdir(parents=True)
        self.settings = self.root / ".claude" / "settings.json"
        self.agent = self.root / ".claude" / "agents" / "atta-cortadora.md"
        self.settings.write_text("{}", encoding="utf-8")
        self.agent.write_text("---\ntools: Read\n---\n", encoding="utf-8")
        self.write_config(concurrency=2)
        self.set_plan(default={"json": ok_json()})

    def test_settings_local_is_part_of_the_wiring(self):  # gap 1: it can disable hooks
        fp = work.wiring_fingerprint(self.root)
        local = self.root / ".claude" / "settings.local.json"
        local.write_text('{"disableAllHooks": true}', encoding="utf-8")
        self.assertEqual(work._changed(fp, work.wiring_fingerprint(self.root)),
                         [".claude/settings.local.json"])

    def test_only_agent_markdown_files_count(self):  # a .DS_Store never trips the conductor
        fp = work.wiring_fingerprint(self.root)
        (self.root / ".claude" / "agents" / ".DS_Store").write_bytes(b"\x00")
        self.assertEqual(work.wiring_fingerprint(self.root), fp)
        (self.root / ".claude" / "agents" / "nuevo.md").write_text("x", encoding="utf-8")
        self.assertIn(".claude/agents/nuevo.md", work.wiring_fingerprint(self.root))

    def test_fingerprint_ignores_everything_else(self):
        fp = work.wiring_fingerprint(self.root)
        for rel in ("atta/checks.json", ".claude/commands/atta.md", "atta/jobs/x/job.json",
                    "atta/jobs/.work/status.json", ".worktrees/x/.claude/settings.json",
                    ".worktrees/x/atta/config.json"):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x", encoding="utf-8")
        self.assertEqual(work.wiring_fingerprint(self.root), fp)

    def tamper_before_next(self, path, text="changed"):
        def go(rest):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            return nxt(SPAWN)
        return go

    def assertTripped(self, out, *paths):
        self.assertIn("La configuración del guard cambió durante el trabajo de un agente (", out)
        for path in paths:
            self.assertIn(path, out)
        self.assertIn("): detengo el job. Revisa el cambio y reinicia atta work.", out)

    def test_unchanged_wiring_runs_normally(self):
        self.make_job()
        out = self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertEqual(len(self.claude_calls()), 1)
        self.assertNotIn("configuración del guard", out)

    def test_change_before_a_spawn_stops_the_job_and_launches_nothing(self):
        self.make_job()
        script = Script(next=[self.tamper_before_next(self.settings)])
        out = self.once(script)
        self.assertTripped(out, ".claude/settings.json")
        self.assertNotIn("atta/config.json", out)
        self.assertEqual(self.claude_calls(), [])
        self.assertIn(f"{JID} detenido La configuración del guard cambió", self.log_text())
        self.assertEqual(len(script.of("next")), 1)

    def test_change_made_by_the_agent_stops_the_job_after_its_run(self):
        self.make_job()
        real = runner.run_agent

        def tamper(root, *a, **kw):
            result = real(root, *a, **kw)
            (self.root / "atta" / "config.json").write_text('{"concurrency": 9}',
                                                             encoding="utf-8")
            return result

        script = Script(next=[nxt(SPAWN), nxt(WAIT)])
        with mock.patch.object(runner, "run_agent", tamper):
            out = self.once(script)
        self.assertTripped(out, "atta/config.json")
        self.assertEqual(len(script.of("next")), 1)

    def test_change_to_an_agent_file_or_a_new_agent_is_caught(self):
        for n, target in enumerate((self.agent, self.agent.with_name("atta-nueva.md"))):
            with self.subTest(target=target.name):
                self.make_job(20 + n, f"Tarea {n}")
                out = self.once(Script(next=[self.tamper_before_next(target)]))
                self.assertTripped(out, f".claude/agents/{target.name}")

    def test_once_tripped_no_job_launches_agents_until_restart(self):
        self.make_job()
        self.make_job(13, "Otra tarea")
        conductor = work.Conductor(self.root, self.store)
        # One repeating item: every job's `next` writes before it answers. A two-item script
        # popped the tamper for one job under the lock but ran it outside it, so the other job
        # could get the plain SPAWN before the write landed (flaky).
        script = Script(next=[self.tamper_before_next(self.settings)])
        with mock.patch.object(work, "run_spine", script):
            summary = conductor.run_pass()
            self.assertEqual(self.claude_calls(), [])
            self.assertEqual(len(summary), 2)
            for outcome in summary.values():
                self.assertTripped(outcome, ".claude/settings.json")
            conductor.stopped.clear()
            conductor.run_pass()                  # same conductor: still nothing launched
            self.assertEqual(self.claude_calls(), [])
        restarted = work.Conductor(self.root, self.store)   # baseline = the new content
        with mock.patch.object(work, "run_spine", Script(next=[nxt(SPAWN), nxt(WAIT)])):
            restarted.run_pass()
        self.assertEqual(len(self.claude_calls()), 1)

    def test_editing_only_concurrency_trips_the_guard_until_restart(self):  # S4 finding
        self.make_job()
        conductor = work.Conductor(self.root, self.store)
        self.write_config(concurrency=1)
        with mock.patch.object(work, "run_spine", Script(next=[nxt(SPAWN), nxt(WAIT)])):
            summary = conductor.run_pass()
        self.assertEqual(self.claude_calls(), [])
        self.assertTripped(summary[JID], "atta/config.json")

    def test_missing_files_count_consistently(self):
        self.settings.unlink()
        self.agent.unlink()
        self.make_job()
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertEqual(len(self.claude_calls()), 1)
        self.make_job(13, "Otra tarea")
        out = self.once(Script(next=[self.tamper_before_next(self.settings, "{}")]))
        self.assertTripped(out, ".claude/settings.json")

    def test_deleting_a_watched_file_is_a_change(self):
        self.make_job()
        script = Script(next=[lambda rest: (self.agent.unlink(), nxt(SPAWN))[1]])
        out = self.once(script)
        self.assertTripped(out, ".claude/agents/atta-cortadora.md")

    def test_other_files_do_not_trip_it(self):
        self.make_job()
        script = Script(next=[self.tamper_before_next(self.root / "atta" / "checks.json"),
                              nxt(WAIT)])
        out = self.once(script)
        self.assertNotIn("configuración del guard", out)


class ScriptedTests(WorkBase):
    # ------------------------------------------------------------ cost (U6)
    def test_agent_cost_is_added_to_the_job(self):  # U6
        jid = self.make_job(stage="build")
        self.set_plan(default={"json": ok_json(total_cost_usd=0.25)})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertEqual(self.store.load(jid)["cost_usd"], 0.25)

    def test_group_costs_add_up_and_accumulate_across_runs(self):  # U6
        jid = self.make_job(stage="review")
        group = {"action": "spawn-group", "agents": [
            {"agent": "atta-soldado", "model": "haiku", "prompt": "a"},
            {"agent": "atta-refutador", "model": "haiku", "prompt": "b"}]}
        self.set_plan(**{"atta-soldado": {"json": ok_json(total_cost_usd=0.1)},
                         "atta-refutador": {"json": ok_json(total_cost_usd=0.2)}})
        self.once(Script(next=[nxt(group), nxt(WAIT)]))
        self.assertAlmostEqual(self.store.load(jid)["cost_usd"], 0.3)
        self.once(Script(next=[nxt(dict(group, agents=[group["agents"][0]])), nxt(WAIT)]))
        self.assertAlmostEqual(self.store.load(jid)["cost_usd"], 0.4)

    def test_runs_without_a_cost_leave_the_job_cost_alone(self):  # U6
        jid = self.make_job(stage="build")
        before = self.job_bytes(jid)
        self.set_plan(default={"json": ok_json(total_cost_usd=None)})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertIsNone(self.store.load(jid)["cost_usd"])
        self.assertEqual(self.job_bytes(jid), before)

    # ------------------------------------------------------------ C7: lock busy is a wait
    def _busy_is_a_wait(self, argv_tail, cmd):
        from atta.spine import lock
        jid = self.make_job(stage="approve")
        run = {"action": "run", "argv": ["atta", cmd, jid]}
        busy = work.Proc(lock.BUSY_EXIT, "", "Otra sesión está mergeando o sincronizando hacia «develop»")
        script = Script(next=[nxt(run)], **{cmd: [busy]})
        out = self.once(script)
        self.assertNotIn("detenido", out)
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertFalse(status.get("stopped"), status)
        self.assertIn("espera", out + json.dumps(status))
        # next pass asks again: the job was not stopped
        self.once(Script(next=[nxt(WAIT)]))
        return script

    def test_merge_lock_timeout_is_a_wait_not_a_stop(self):
        self._busy_is_a_wait("merge", "merge")

    def test_worktree_git_lock_timeout_is_a_wait_not_a_stop(self):
        self._busy_is_a_wait("worktree", "worktree")

    def test_gate_lock_busy_is_a_wait_not_a_stop(self):  # C7 F1: bugfix-red base worktree
        self._busy_is_a_wait("gate", "gate")

    def test_any_other_unexpected_exit_still_stops_the_job(self):
        jid = self.make_job(stage="approve")
        run = {"action": "run", "argv": ["atta", "merge", jid]}
        out = self.once(Script(next=[nxt(run)], merge=[work.Proc(2, "", "otro error")]))
        self.assertIn("detenido", out)

    # ------------------------------------------------------------ saved replies
    def test_a_reply_that_cannot_be_encoded_never_stops_the_job(self):
        self.make_job(stage="build")
        res = runner.Result("atta-cortadora", "ok", reply="hola \ud83d fin")
        script = Script(next=[nxt(SPAWN), nxt(WAIT)])
        with mock.patch.object(runner, "run_agent", lambda *a, **k: res):
            out = self.once(script)
        self.assertNotIn("detenido", out)
        self.assertEqual(len(script.of("next")), 2)

    def test_reply_names_never_leave_the_replies_folder(self):
        self.assertEqual(work._safe_name("../../etc/passwd"), ".._.._etc_passwd")
        self.assertEqual(work._safe_name(""), "_")
        for dots in (".", "..", "..."):
            with self.subTest(name=dots):
                self.assertNotIn(work._safe_name(dots), (".", ".."))
                self.assertFalse(set(work._safe_name(dots)) <= {"."})

    def replies(self, jid=JID):
        folder = self.jobs_dir / ".work" / "replies" / jid
        return sorted(folder.iterdir()) if folder.is_dir() else []

    def test_an_ok_reply_is_saved_outside_the_job_dir_and_its_path_logged(self):
        jid = self.make_job(stage="review")
        before = self.job_bytes(jid)
        before_files = sorted(p.name for p in self.store.job_dir(jid).iterdir())
        self.set_plan(default={"json": ok_json("VERDICT: PASS\n\nTodo bien.\n")})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        saved = self.replies(jid)
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0].name.endswith("-atta-cortadora.txt"), saved[0].name)
        self.assertEqual(saved[0].read_text(encoding="utf-8"), "VERDICT: PASS\n\nTodo bien.\n")
        self.assertRegex(saved[0].name, r"^\d{8}T\d{12}Z-")
        self.assertIn(f"{jid} atta-cortadora ok respuesta guardada en {saved[0]}", self.log_text())
        self.assertEqual(self.job_bytes(jid), before)
        self.assertEqual(sorted(p.name for p in self.store.job_dir(jid).iterdir()), before_files)

    def test_group_replies_are_saved_one_per_agent(self):
        jid = self.make_job(stage="review")
        group = {"action": "spawn-group", "agents": [
            {"agent": "atta-soldado", "model": "haiku", "prompt": "a"},
            {"agent": "atta-jardinera-code", "model": "haiku", "prompt": "b"}]}
        self.set_plan(**{"atta-soldado": {"json": ok_json("uno")},
                         "atta-jardinera-code": {"json": ok_json("dos")}})
        self.once(Script(next=[nxt(group), nxt(WAIT)]))
        got = {p.name.split("Z-", 1)[1]: p.read_text(encoding="utf-8") for p in self.replies(jid)}
        self.assertEqual(got, {"atta-soldado.txt": "uno", "atta-jardinera-code.txt": "dos"})

    def test_only_the_last_replies_of_a_job_are_kept(self):
        jid = self.make_job(stage="build")
        folder = self.jobs_dir / ".work" / "replies" / jid
        folder.mkdir(parents=True)
        for n in range(work.KEEP_REPLIES + 5):
            (folder / f"2020010{1 + n // 100}T{n:012d}Z-atta-cortadora.txt").write_text(
                f"old {n}", encoding="utf-8")
        other = self.jobs_dir / ".work" / "replies" / JID2
        other.mkdir(parents=True)
        (other / "x.txt").write_text("otro job", encoding="utf-8")
        self.set_plan(default={"json": ok_json("nueva")})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        kept = self.replies(jid)
        self.assertEqual(len(kept), work.KEEP_REPLIES)
        self.assertEqual(kept[-1].read_text(encoding="utf-8"), "nueva")
        self.assertNotIn("old 0", [p.read_text(encoding="utf-8") for p in kept])
        self.assertEqual(len(self.replies(JID2)), 1)  # other jobs untouched

    def test_empty_replies_and_failed_runs_are_not_saved(self):
        jid = self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("   ")})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertEqual(self.replies(jid), [])
        self.assertNotIn("respuesta guardada", self.log_text())
        self.set_plan(default={"json": ok_json("se rompió", is_error=True), "exit": 1})
        self.once(Script(next=[nxt(SPAWN), nxt(WAIT)]))
        self.assertEqual(self.replies(jid), [])

    def test_a_failure_to_save_is_logged_and_the_job_goes_on(self):
        jid = self.make_job(stage="build")
        (self.jobs_dir / ".work").mkdir(parents=True, exist_ok=True)
        (self.jobs_dir / ".work" / "replies").write_text("un archivo", encoding="utf-8")
        self.set_plan(default={"json": ok_json("hola")})
        script = Script(next=[nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        self.assertIn(f"{jid} respuesta no pude guardar la respuesta de atta-cortadora", out)
        self.assertIn(f"{jid} atta-cortadora ok", out)
        self.assertEqual(len(script.of("next")), 2)  # not stopped

    def test_a_different_retry_prompt_after_a_missing_review_relaunches(self):
        self.make_job(stage="review")
        first = {"action": "spawn-group", "agents": [
            {"agent": "atta-jardinera-code", "model": "haiku", "prompt": "escribe tu revisión"}]}
        retry = {"action": "spawn-group", "agents": [
            {"agent": "atta-jardinera-code", "model": "haiku",
             "prompt": "escribe tu revisión. Ya corriste pero no se creó el archivo"}]}
        self.set_plan(default={"json": ok_json("VERDICT: PASS (solo en la respuesta)")})
        script = Script(next=[nxt(first), nxt(retry), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(len(self.claude_calls()), 2)
        self.assertEqual(len(script.of("next")), 3)
        self.assertNotIn("detenido", out)
        self.assertEqual(len(self.replies()), 2)

    def test_serve_clears_a_stale_pass_active_from_a_killed_conductor(self):  # T2 A1
        wd = self.jobs_dir / ".work"
        wd.mkdir(parents=True)
        (wd / "status.json").write_text(json.dumps({"running": True, "pass_active": True,
                                                    "passes": 3}), encoding="utf-8")
        seen = {}
        real = work.Conductor.paused

        def paused(conductor):
            seen["status"] = json.loads((wd / "status.json").read_text(encoding="utf-8"))
            return real(conductor)

        with mock.patch.object(work.Conductor, "paused", paused):
            self.once(Script())
        self.assertIs(seen["status"]["pass_active"], False)
        self.assertEqual(seen["status"]["passes"], 3)

    # ------------------------------------------------------------ queue
    def test_pass_is_marked_active_during_the_queue_phase(self):  # S5, L12 blocker 1
        seen = {}

        def queue(rest):
            status = self.jobs_dir / ".work" / "status.json"
            seen["status"] = json.loads(status.read_text(encoding="utf-8"))
            return work.Proc(0, "[]", "")

        self.once(Script(queue=[queue]))
        self.assertTrue(seen["status"].get("pass_active"))

    def test_a_signal_during_the_queue_records_the_pass_and_stops_the_rows(self):  # S5, L13
        holder = {}
        rows = [{"action": "new", "issue": 7, "job": None, "stage": None, "reason": "x"},
                {"action": "new", "issue": 8, "job": None, "stage": None, "reason": "x"}]

        def start(rest):
            holder["c"].signalled = True  # SIGTERM lands while the first start runs
            return work.Proc(0, "", "")

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], start=[start, start])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            holder["c"] = work.Conductor(self.root, self.store)
            self.assertEqual(holder["c"].run_pass(), {})
        self.assertEqual(len(script.of("start")), 1)
        self.assertEqual(script.of("next"), [])
        self.assertTrue(holder["c"].stop.is_set())
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertEqual((status["pass_active"], status["passes"], status["summary"]),
                         (False, 1, {}))
        self.assertTrue(status["last_pass_at"])

    def test_a_signal_during_the_queue_starts_no_worker(self):  # S5, L12 blocker 2
        self.make_job()
        holder = {}
        rows = [{"action": "new", "issue": 7, "job": None, "stage": None, "reason": "x"}]

        def queue(rest):
            holder["c"].signalled = True  # what the SIGTERM handler does
            return work.Proc(0, json.dumps(rows), "")

        script = Script(queue=[queue], next=[nxt(SPAWN)])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            holder["c"] = work.Conductor(self.root, self.store)
            holder["c"].run_pass()
        self.assertEqual((script.of("start"), script.of("next")), ([], []))
        self.assertEqual(self.claude_calls(), [])

    def test_queue_new_starts_and_resume_needs_info_refreshes(self):  # S1
        rows = [{"action": "new", "issue": 7, "job": None, "stage": None, "reason": "x"},
                {"action": "resume", "issue": 8, "job": "8-a", "stage": "needs-info", "reason": "x"},
                {"action": "resume", "issue": 9, "job": "9-b", "stage": "build", "reason": "x"},
                {"action": "wait", "issue": 10, "job": None, "stage": None, "reason": "x"},
                {"action": "hold", "issue": 11, "job": None, "stage": None, "reason": "x"},
                {"action": "skip", "issue": 12, "job": "12-c", "stage": "merged", "reason": "x"}]
        script = Script(queue=[work.Proc(0, json.dumps(rows), "")])
        self.once(script)
        self.assertEqual(script.calls, [["queue", "--json"], ["start", "7"], ["refresh", "8-a"]])

    def test_queue_warnings_are_logged_and_failures_leave_the_job(self):
        rows = [{"action": "new", "issue": 7, "job": None, "stage": None, "reason": "x"},
                {"action": "resume", "issue": 8, "job": "8-a", "stage": "needs-info", "reason": "x"}]
        script = Script(queue=[work.Proc(0, json.dumps(rows), "Aviso: base en rojo\nruido\n")],
                        start=[work.Proc(2, "", "El issue #7 espera: sin cupo.\n")],
                        refresh=[work.Proc(2, "", "no se pudo\n")])
        out = self.once(script)
        self.assertIn("aviso Aviso: base en rojo", out)
        self.assertNotIn("ruido", out)
        self.assertIn("start #7 falló (exit 2): El issue #7 espera: sin cupo.", out)
        self.assertIn("8-a refresh falló (exit 2): no se pudo; el job queda como está", out)
        self.assertEqual(self.job_dirs(), [])

    def job_dirs(self):
        return self.store.list_ids()

    def test_queue_failure_does_not_stop_the_active_jobs(self):
        self.make_job()
        script = Script(queue=[work.Proc(2, "", "gh no está\n")], next=[nxt(WAIT)])
        out = self.once(script)
        self.assertIn("queue falló (exit 2): gh no está", out)
        self.assertEqual(script.of("next"), [["next", JID]])

    # ------------------------------------------------------------ spawn
    def test_spawn_runs_the_agent_then_asks_next_again(self):  # S1, S2
        self.make_job()
        self.set_plan(default={"json": ok_json()})
        before = self.job_bytes()
        script = Script(next=[nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        (call,) = self.claude_calls()
        self.assertEqual(call["argv"][call["argv"].index("--agent") + 1], "atta-cortadora")
        self.assertEqual(call["argv"][call["argv"].index("--model") + 1], "haiku")
        self.assertEqual(call["argv"][-1], "p1")
        self.assertEqual(Path(call["cwd"]).resolve(), self.root.resolve())
        self.assertEqual(script.calls, [["queue", "--json"], ["next", JID], ["next", JID]])
        self.assertIn(f"{JID} wait espera a una persona", out)
        self.assertIn(f"{JID} spawn atta-cortadora modelo haiku", out)
        self.assertEqual(self.job_bytes(), before)  # the conductor never writes job files

    def test_spawn_group_runs_every_agent(self):
        self.make_job(stage="review")
        self.set_plan(default={"json": ok_json()})
        group = {"action": "spawn-group", "agents": [
            {"agent": "atta-jardinera-code", "model": "sonnet", "prompt": "a"},
            {"agent": "atta-jardinera-ux", "model": "haiku", "prompt": "b"}]}
        self.once(Script(next=[nxt(group), nxt(WAIT)]))
        agents = sorted(c["argv"][c["argv"].index("--agent") + 1] for c in self.claude_calls())
        self.assertEqual(agents, ["atta-jardinera-code", "atta-jardinera-ux"])

    def test_timeout_limit_is_the_stage_limit_of_the_config(self):  # S4
        self.write_config(stage_timeouts_s={"intake": 1})
        self.make_job()
        self.set_plan(default={"json": ok_json(), "delay": 4})
        started = time.monotonic()
        script = Script(next=[nxt(SPAWN), nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        self.assertLess(time.monotonic() - started, 4)
        # a timeout asks `atta next` again, and the same spawn it prints is not a "repeat"
        self.assertEqual(len(script.of("next")), 3)
        self.assertIn("atta-cortadora timeout", out)
        self.assertNotIn("detenido", out)

    def test_exploradora_reply_is_saved_through_save_artifact(self):  # S2
        self.make_job()
        reply = f"{OPEN_MARK}\nDECISION: ACCEPT\n{CLOSE_MARK}\n"
        self.set_plan(default={"json": ok_json(reply)})
        saved = {}

        def save(rest):
            saved["rest"] = rest
            saved["text"] = Path(rest[4]).read_text(encoding="utf-8")
            return work.Proc(0, "", "")

        exploradora = {"action": "spawn", "agent": "atta-exploradora", "model": "haiku",
                       "prompt": "explora"}
        out = self.once(Script(next=[nxt(exploradora), nxt(WAIT)], **{"save-artifact": [save]}))
        self.assertEqual(saved["rest"][:4], ["save-artifact", JID, "intake", "--from-reply"])
        self.assertEqual(saved["text"], reply)
        self.assertFalse(Path(saved["rest"][4]).exists())  # the temp file is cleaned up
        self.assertIn(f"{JID} save-artifact intake guardado", out)

    EXPLORADORA = {"action": "spawn", "agent": "atta-exploradora", "model": "haiku",
                   "prompt": "explora"}

    def retries(self):
        return json.loads((self.jobs_dir / ".work" / "retries.json").read_text(encoding="utf-8"))

    def test_intake_malformed_reply_is_retried_once_then_saved(self):  # U24 S6 (a)
        self.make_job()
        self.set_plan(default={"json": ok_json("sin marcas")})
        bad = work.Proc(2, "", "La respuesta no trae el artefacto.\n")
        script = Script(next=[nxt(self.EXPLORADORA), nxt(WAIT)],
                        **{"save-artifact": [bad, work.Proc(0, "", "")]})
        out = self.once(script)
        self.assertEqual(len(script.of("save-artifact")), 2)
        self.assertEqual(len(script.of("next")), 2)
        calls = self.claude_calls()
        self.assertEqual(len(calls), 2)
        self.assertNotIn("ATTA-ARTIFACT", "".join(calls[0]["argv"]))
        self.assertIn("<<<ATTA-ARTIFACT", "".join(calls[1]["argv"]))
        self.assertIn(f"{JID} reintento el agente no dejó su artefacto", out)
        self.assertIn(f"{JID} save-artifact intake guardado", out)
        self.assertNotIn("detenido", out)
        self.assertEqual(len(self.retries()), 1)

    def test_save_artifact_exit_2_twice_stops_the_job(self):  # U24 S6 (b)
        self.make_job()
        self.set_plan(default={"json": ok_json("sin marcas")})
        bad = work.Proc(2, "", "La respuesta no trae el artefacto.\n")
        script = Script(next=[nxt(self.EXPLORADORA), nxt(WAIT)], **{"save-artifact": [bad]})
        out = self.once(script)
        self.assertEqual(len(script.of("next")), 1)
        self.assertEqual(len(script.of("save-artifact")), 2)
        self.assertEqual(len(self.claude_calls()), 2)
        self.assertIn(f"{JID} detenido atta save-artifact salió con código 2: "
                      "La respuesta no trae el artefacto.", out)

    def test_intake_retry_is_not_granted_again_after_a_restart(self):  # U24 S6 (d)
        self.make_job()
        self.set_plan(default={"json": ok_json("sin marcas")})
        bad = work.Proc(2, "", "La respuesta no trae el artefacto.\n")
        self.once(Script(next=[nxt(self.EXPLORADORA), nxt(WAIT)], **{"save-artifact": [bad]}))
        self.assertEqual(len(self.claude_calls()), 2)
        script = Script(next=[nxt(self.EXPLORADORA), nxt(WAIT)], **{"save-artifact": [bad]})
        out = self.once(script)  # a fresh conductor (restart): no second retry
        self.assertEqual(len(self.claude_calls()), 3)
        self.assertEqual(len(script.of("save-artifact")), 1)
        self.assertIn(f"{JID} detenido atta save-artifact salió con código 2", out)

    # ------------------------------------------------------------ model-failed
    def test_model_failed_records_it_and_relaunches_with_the_next_model(self):  # S4
        self.make_job(stage="build")
        self.set_plan(default=[{"json": failed_json(429), "exit": 1}, {"json": ok_json()}])
        second = dict(SPAWN, model="sonnet")
        script = Script(next=[nxt(SPAWN), nxt(second), nxt(WAIT)])
        self.once(script)
        self.assertEqual(script.calls[1:], [
            ["next", JID],
            ["model-failed", JID, "--agent", "atta-cortadora", "--reason", "rate-limit"],
            ["next", JID], ["next", JID]])
        models = [c["argv"][c["argv"].index("--model") + 1] for c in self.claude_calls()]
        self.assertEqual(models, ["haiku", "sonnet"])

    def test_model_failed_exit_2_stops_the_job(self):
        self.make_job(stage="build")
        self.set_plan(default={"json": failed_json(402), "exit": 1})
        script = Script(next=[nxt(SPAWN), nxt(WAIT)],
                        **{"model-failed": [work.Proc(2, "", "la cadena se agotó\n")]})
        out = self.once(script)
        self.assertEqual(len(script.of("next")), 1)
        self.assertIn(f"{JID} detenido atta model-failed atta-cortadora salió con código 2: "
                      "la cadena se agotó", out)

    # Was test_model_failed_with_a_guard_denial_is_a_guard_deny («guard-deny stops the job»):
    # U7/S1 replaced that rule, a guard denial is now a warning and the model failure is handled.
    def test_model_failed_with_a_guard_denial_records_it_and_warns(self):  # U7 S1
        self.make_job(stage="build")
        denial = {"tool_name": "Bash", "tool_use_id": "t",
                  "tool_input": {"command": f"atta model-failed {JID} --agent atta-cortadora "
                                            "--reason quota"}}
        self.set_plan(default=[{"json": failed_json(429, "x") | {"permission_denials": [denial]},
                                "exit": 1}, {"json": ok_json()}])
        script = Script(next=[nxt(SPAWN), nxt(dict(SPAWN, model="sonnet")), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(script.of("model-failed"),
                         [["model-failed", JID, "--agent", "atta-cortadora", "--reason",
                           "rate-limit"]])
        self.assertEqual(len(script.of("next")), 3)
        message = runner._guard_denial(self.root, "atta-cortadora", [denial])
        self.assertIn("Solo el orquestador /atta registra la falla de modelo", message)
        self.assertIn(f"{JID} atta-cortadora aviso del guard: {message}", out)
        self.assertNotIn("detenido", out)

    # ------------------------------------------------------------ guard-deny, error
    DENIAL = {"tool_name": "Bash", "tool_use_id": "t",
              "tool_input": {"command": "echo x > atta/config.json"}}

    # Was test_guard_deny_stops_the_job_with_the_guard_message («guard-deny stops the job»):
    # U7/S1: the denial is a warning; the job goes on and `atta next` decides.
    def test_guard_deny_warns_and_continues_when_the_agent_wrote_its_artifact(self):  # U7 S1
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json(permission_denials=[self.DENIAL])})
        before = self.job_bytes()
        script = Script(next=[nxt(SPAWN), nxt(dict(SPAWN, agent="atta-filtro", prompt="p2")),
                              nxt(WAIT)])
        out = self.once(script)
        message = runner._guard_denial(self.root, "atta-cortadora", [self.DENIAL])
        self.assertTrue(message)
        self.assertIn(f"{JID} atta-cortadora aviso del guard: {message}", out)
        self.assertNotIn("detenido", out)
        self.assertEqual(len(script.of("next")), 3)
        self.assertEqual(len(self.claude_calls()), 2)
        self.assertEqual(self.job_bytes(), before)
        self.assertIn(f"{JID} atta-cortadora aviso del guard: {message}", self.log_text())

    def test_guard_deny_where_the_agent_wrote_nothing_stops_by_the_repeated_spawn_rule(self):
        self.make_job(stage="build")                                   # U7 S1
        self.set_plan(default={"json": ok_json(permission_denials=[self.DENIAL])})
        script = Script(next=[nxt(SPAWN), nxt(SPAWN), nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        message = runner._guard_denial(self.root, "atta-cortadora", [self.DENIAL])
        self.assertIn(f"{JID} atta-cortadora aviso del guard: {message}", out)
        self.assertIn(f"{JID} detenido atta next repite el mismo spawn (atta-cortadora, mismo "
                      "modelo y mismo prompt) justo después de que terminó: no escribió su "
                      "artefacto", out)
        self.assertNotIn("el guard denegó", out)
        self.assertEqual(len(script.of("next")), 3)
        self.assertEqual(len(self.claude_calls()), 2)  # U24: one retry first

    def test_another_role_missing_its_artifact_is_retried_once_then_stops(self):  # U24 S6 (c)
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("listo")})
        script = Script(next=[nxt(SPAWN)] * 3 + [nxt(WAIT)])
        out = self.once(script)
        calls = self.claude_calls()
        self.assertEqual(len(calls), 2)
        self.assertNotIn("ATTA-ARTIFACT", "".join(calls[0]["argv"]))
        self.assertIn("ATTA-ARTIFACT", "".join(calls[1]["argv"]))
        self.assertIn(f"{JID} reintento el agente no dejó su artefacto", out)
        self.assertIn(f"{JID} detenido atta next repite el mismo spawn", out)
        self.assertEqual(len(script.of("next")), 3)

    def test_another_role_retry_succeeds_when_the_second_run_writes_it(self):  # U24 S6 (c)
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("listo")})
        script = Script(next=[nxt(SPAWN), nxt(SPAWN), nxt(dict(SPAWN, agent="atta-filtro",
                                                                prompt="p2")), nxt(WAIT)])
        out = self.once(script)
        self.assertNotIn("detenido", out)
        self.assertEqual(len(self.claude_calls()), 3)

    def test_the_agent_retry_is_not_granted_again_after_a_restart(self):  # U24 S6 (d)
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("listo")})
        self.once(Script(next=[nxt(SPAWN)] * 3 + [nxt(WAIT)]))
        self.assertEqual(len(self.claude_calls()), 2)
        out = self.once(Script(next=[nxt(SPAWN)] * 3 + [nxt(WAIT)]))  # restarted conductor
        self.assertEqual(len(self.claude_calls()), 3)  # one spawn, repeat stops without a retry
        self.assertIn(f"{JID} detenido atta next repite el mismo spawn", out)

    def test_guard_deny_from_the_exploradora_still_saves_its_reply(self):  # U7 S1
        self.make_job()
        reply = f"{OPEN_MARK}\nintake\n{CLOSE_MARK}"
        self.set_plan(default={"json": ok_json(reply, permission_denials=[self.DENIAL])})
        exploradora = {"action": "spawn", "agent": "atta-exploradora", "model": "haiku",
                       "prompt": "explora"}
        script = Script(next=[nxt(exploradora), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(len(script.of("save-artifact")), 1)
        self.assertIn("aviso del guard: ", out)
        self.assertIn(f"{JID} save-artifact intake guardado", out)
        self.assertNotIn("detenido", out)

    def test_a_failed_run_with_a_guard_denial_still_stops_with_its_error(self):  # U7 S1
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("Reached max turns (30)", is_error=True,
                      subtype="error_max_turns", terminal_reason="max_turns",
                      permission_denials=[self.DENIAL]), "exit": 1})
        script = Script(next=[nxt(SPAWN), nxt(SPAWN)])
        out = self.once(script)
        self.assertIn("aviso del guard: ", out)
        self.assertIn(f"{JID} detenido atta-cortadora falló: Reached max turns (30)", out)
        self.assertEqual(len(script.of("next")), 1)

    def test_a_failed_exploradora_with_a_guard_denial_never_saves_its_reply(self):  # U7 S1
        self.make_job()
        reply = f"{OPEN_MARK}\nintake\n{CLOSE_MARK}"
        self.set_plan(default={"json": ok_json(reply, is_error=True, terminal_reason="max_turns",
                      permission_denials=[self.DENIAL]), "exit": 1})
        script = Script(next=[nxt({"action": "spawn", "agent": "atta-exploradora",
                                   "model": "haiku", "prompt": "explora"}), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(script.of("save-artifact"), [])
        self.assertIn("detenido atta-exploradora falló", out)

    def status_json(self):
        return json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))

    def test_status_json_carries_the_guard_warnings_bounded_and_the_stop_reasons(self):  # U7 S2
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json(permission_denials=[self.DENIAL])})
        spawns = [nxt(dict(SPAWN, prompt=f"p{n}")) for n in range(7)]
        self.once(Script(next=spawns + [nxt(dict(SPAWN, prompt="p6"))]))
        status = self.status_json()
        message = runner._guard_denial(self.root, "atta-cortadora", [self.DENIAL])
        notes = status["guard"][JID]
        self.assertEqual(len(notes), work.GUARD_KEEP)
        for note in notes:
            self.assertEqual(set(note), {"at", "agent", "text"})
            self.assertEqual((note["agent"], note["text"]), ("atta-cortadora", message))
        self.assertIn("mismo spawn", status["stopped"][JID]["text"])
        self.assertTrue(status["stopped"][JID]["at"])
        self.assertTrue(status["summary"][JID].startswith("stopped: atta next repite"))

    def test_stop_reason_survives_the_same_stage_passes_and_clears_when_the_stage_moves(self):
        jid = self.make_job(stage="build")                             # U7 S2
        conductor = work.Conductor(self.root, self.store)
        script = Script(next=[nxt({"action": "bogus"})])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor.run_pass()
            first = self.status_json()["stopped"][jid]
            summary = conductor.run_pass()
            self.assertTrue(summary[jid].startswith("detenido (misma etapa)"))
            self.assertEqual(self.status_json()["stopped"][jid], first)
            job = self.store.load(jid)
            job["stage"] = "gate"
            self.store.save(job)
            conductor.run_pass()
        self.assertNotEqual(self.status_json()["stopped"].get(jid), first)

    def test_status_output_format_is_unchanged_with_the_new_keys(self):  # U7 S2
        jid = self.make_job(stage="build")
        self.set_plan(default={"json": ok_json(permission_denials=[self.DENIAL])})
        self.once(Script(next=[nxt(SPAWN), nxt(SPAWN)]))
        code, out, err = self.cli("--status")
        lines = out.splitlines()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[0], "Conductor: detenido")
        self.assertEqual(lines[1], "Pausa: no")
        self.assertRegex(lines[2], r"^Última vuelta: \S+ \(vuelta 1\)$")
        self.assertEqual(lines[3], "Resumen:")
        self.assertTrue(lines[4].startswith(f"  {jid}: stopped: atta next repite el mismo spawn"))
        self.assertEqual(len(lines), 5)

    def test_agent_error_stops_the_job(self):  # S4
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json("se rompió", is_error=True), "exit": 1})
        script = Script(next=[nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(len(script.of("next")), 1)
        self.assertEqual(script.of("model-failed"), [])
        self.assertIn(f"{JID} detenido atta-cortadora falló: se rompió", out)

    # ------------------------------------------------------------ repeated spawn
    def test_same_spawn_right_after_finishing_stops_the_job(self):  # S4
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json()})
        script = Script(next=[nxt(SPAWN), nxt(SPAWN), nxt(SPAWN), nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(len(self.claude_calls()), 2)  # U24: the one retry, then the stop
        self.assertEqual(len(script.of("next")), 3)
        self.assertIn(f"{JID} detenido atta next repite el mismo spawn (atta-cortadora, mismo "
                      "modelo y mismo prompt) justo después de que terminó: no escribió su "
                      "artefacto", out)

    def test_same_agent_with_another_prompt_or_model_is_a_new_action(self):  # S4
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json()})
        script = Script(next=[nxt(SPAWN), nxt(dict(SPAWN, prompt="p2")),
                              nxt(dict(SPAWN, prompt="p2", model="sonnet")), nxt(WAIT)])
        self.once(script)
        self.assertEqual(len(self.claude_calls()), 3)

    def test_same_spawn_after_a_run_is_not_a_repeat(self):
        self.make_job(stage="build")
        self.set_plan(default={"json": ok_json()})
        run = {"action": "run", "argv": ["atta", "advance", JID, "gate"]}
        script = Script(next=[nxt(SPAWN), nxt(run), nxt(SPAWN), nxt(WAIT)])
        self.once(script)
        self.assertEqual(len(self.claude_calls()), 2)

    # ------------------------------------------------------------ run
    def run_action(self, argv, *then):
        return {"action": "run", "argv": argv, "then": [list(t) for t in then]}

    def test_run_exit_0_runs_then_in_order_and_continues(self):
        self.make_job()
        run = self.run_action(["atta", "route", JID], ["atta", "comment", JID],
                              ["atta", "advance", JID, "spec"])
        script = Script(next=[nxt(run), nxt(WAIT)])
        self.once(script)
        self.assertEqual(script.calls[2:], [["route", JID], ["comment", JID],
                                            ["advance", JID, "spec"], ["next", JID]])

    def test_run_exit_1_is_a_verdict_and_continues(self):  # S4
        self.make_job(stage="gate")
        run = self.run_action(["atta", "gate", JID, "--worktree", "w", "--base", "b"],
                              ["atta", "advance", JID, "build"])
        script = Script(next=[nxt(run), nxt(WAIT)], gate=[work.Proc(1, "Filtro: rojo\n", "")])
        out = self.once(script)
        self.assertEqual(script.calls[2:], [["gate", JID, "--worktree", "w", "--base", "b"],
                                            ["advance", JID, "build"], ["next", JID]])
        self.assertIn("exit 1", out)

    def test_run_exit_2_or_other_stops_and_skips_then(self):  # S4
        for code in (2, 4):  # 3 is the busy lock (C7): a wait
            with self.subTest(code=code):
                self.tearDownJobs()
                self.make_job(stage="gate")
                run = self.run_action(["atta", "gate", JID], ["atta", "advance", JID, "build"])
                script = Script(next=[nxt(run), nxt(WAIT)],
                                gate=[work.Proc(code, "", "no se pudo\n")])
                out = self.once(script)
                self.assertEqual(script.calls[1:], [["next", JID], ["gate", JID]])
                self.assertIn(f"{JID} detenido `atta gate {JID}` salió con código {code}: "
                              "no se pudo", out)

    def tearDownJobs(self):
        import shutil
        shutil.rmtree(self.jobs_dir, ignore_errors=True)

    def test_run_warnings_are_logged(self):
        self.make_job()
        run = self.run_action(["atta", "route", JID])
        script = Script(next=[nxt(run), nxt(WAIT)],
                        route=[work.Proc(0, "", "Aviso: la base cambió\n")])
        self.assertIn(f"{JID} aviso Aviso: la base cambió", self.once(script))

    def test_atta_argv_runs_as_python_m_with_cwd_root_and_no_stdin(self):
        done = mock.Mock(returncode=0)
        done.communicate.return_value = ("[]", "")
        with mock.patch.object(work.subprocess, "Popen", return_value=done) as run:
            work.run_spine(self.root, self.jobs_dir, ["queue", "--json"], 5)
        (argv,), kw = run.call_args
        self.assertEqual(argv[:3], [sys.executable, "-m", "atta.spine.cli"])
        self.assertEqual(argv[3:], ["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                                    "queue", "--json"])
        self.assertEqual(kw["cwd"], str(self.root))
        self.assertIs(kw["stdin"], subprocess.DEVNULL)
        done.communicate.assert_called_once_with(timeout=5)
        self.assertIn(str(REPO_ROOT), kw["env"]["PYTHONPATH"])

    def test_non_atta_argv_runs_as_given(self):
        self.make_job()
        done = mock.Mock(returncode=0)
        done.communicate.return_value = ("", "")
        run = self.run_action(["git", "status"])
        with mock.patch.object(work.subprocess, "Popen", return_value=done) as sub:
            self.once(Script(next=[nxt(run), nxt(WAIT)]))
        (argv,), kw = sub.call_args
        self.assertEqual(argv, ["git", "status"])
        self.assertEqual(Path(kw["cwd"]).resolve(), self.root.resolve())

    # ------------------------------------------------------------ next output
    def test_unreadable_next_and_failing_next_stop_the_job(self):
        self.make_job()
        out = self.once(Script(next=[work.Proc(0, "hola", "")]))
        self.assertIn(f"{JID} detenido atta next no devolvió una acción: hola", out)
        self.tearDownJobs()
        self.make_job()
        out = self.once(Script(next=[work.Proc(2, "", "job roto\n")]))
        self.assertIn(f"{JID} detenido atta next salió 2: job roto", out)

    def test_done_finishes_the_job(self):
        self.make_job()
        out = self.once(Script(next=[nxt({"action": "done", "stage": "merged"})]))
        self.assertIn(f"{JID} done merged", out)

    def test_merged_and_rejected_jobs_are_not_driven(self):
        self.make_job(stage="merged")
        self.make_job(13, "Otra tarea", stage="rejected")
        script = Script()
        self.once(script)
        self.assertEqual(script.calls, [["queue", "--json"]])

    # ------------------------------------------------------------ awaiting-merge
    def test_awaiting_merge_is_asked_once_and_next_is_not_repeated(self):  # S4
        self.make_job(stage="awaiting-merge")
        merge = {"action": "run", "argv": ["atta", "merge", JID]}
        script = Script(next=[nxt(merge)],
                        merge=[work.Proc(0, "El PR #3 sigue esperando tu revisión.\n", "")])
        out = self.once(script)
        self.assertEqual(script.calls[1:], [["next", JID], ["merge", JID]])
        self.assertIn(f"{JID} run atta merge {JID} exit 0", out)

    def test_merge_is_never_run_twice_in_a_pass(self):  # S4
        self.make_job(stage="awaiting-merge")
        merge = {"action": "run", "argv": ["atta", "merge", JID]}
        script = Script(next=[nxt(merge)], merge=[work.Proc(0, "El PR #3 cambió.\n", "")])
        self.once(script)
        self.assertEqual(len(script.of("merge")), 1)
        self.assertEqual(len(script.of("next")), 2)

    def test_awaiting_merge_job_needs_no_slot(self):
        self.write_config(concurrency=1)
        self.make_job(stage="build")
        self.make_job(13, "Otra tarea", stage="awaiting-merge")
        gate = threading.Event()
        merge = {"action": "run", "argv": ["atta", "merge", JID2]}

        def build_next(rest):
            self.assertTrue(gate.wait(10), "awaiting-merge no corrió mientras build tenía el cupo")
            return nxt(WAIT)

        def merge_next(rest):
            return nxt(merge)

        def next_cmd(rest):
            return build_next(rest) if rest[1] == JID else merge_next(rest)

        def merged(rest):
            gate.set()
            return work.Proc(0, "El PR #3 sigue esperando tu revisión.\n", "")

        self.once(Script(next=[next_cmd], merge=[merged]))

    # ------------------------------------------------------------ concurrency
    def test_at_most_concurrency_jobs_run_at_once(self):
        for cap, expected in ((1, 1), (2, 2)):
            with self.subTest(cap=cap):
                self.tearDownJobs()
                self.write_config(concurrency=cap)
                for n in range(3):
                    self.make_job(20 + n, f"Tarea {n}", stage="build")
                state = {"now": 0, "max": 0}
                guard = threading.Lock()

                def counting(root, agent, model, prompt, timeout_s, job_id=None):
                    with guard:
                        state["now"] += 1
                        state["max"] = max(state["max"], state["now"])
                    time.sleep(0.3)
                    with guard:
                        state["now"] -= 1
                    return runner.Result(agent, "ok")

                # S4: the slot is taken when an agent starts, so count agents, not drives
                with mock.patch.object(runner, "run_agent", counting):
                    self.once(Script(next=[self.per_job_spawn_then_wait()]))
                self.assertEqual(state["max"], expected)

    def test_awaiting_merge_back_to_build_respects_concurrency(self):  # S5, B2
        self.write_config(concurrency=1)
        self.make_job(stage="build")
        self.make_job(13, "Otra tarea", stage="awaiting-merge")
        merge = {"action": "run", "argv": ["atta", "merge", JID2]}
        spawn_b = dict(SPAWN, prompt="pB")
        by_job = {JID: [nxt(SPAWN), nxt(WAIT)], JID2: [nxt(merge), nxt(spawn_b), nxt(WAIT)]}
        lock = threading.Lock()
        state = {"now": 0, "max": 0}

        def next_cmd(rest):
            with lock:
                items = by_job[rest[1]]
                return items.pop(0) if len(items) > 1 else items[0]

        def fake_agent(root, agent, model, prompt, timeout_s, job_id=None):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.6)
            with lock:
                state["now"] -= 1
            return runner.Result(agent, "ok")

        # the merge exits 0 without the wait phrase (conflict: back to build)
        script = Script(next=[next_cmd], merge=[work.Proc(0, "conflicto, vuelve a build\n", "")])
        with mock.patch.object(runner, "run_agent", fake_agent):
            self.once(script)
        self.assertEqual(state["max"], 1)
        # S4: the job back from awaiting-merge finds the slot taken and is deferred (4 nexts)
        self.assertEqual(len(script.of("next")), 4)

    def test_job_back_from_awaiting_merge_is_not_asked_without_a_slot(self):  # T14, B5
        self.write_config(concurrency=1)
        self.make_job(stage="build")
        self.make_job(13, "Otra tarea", stage="awaiting-merge")
        merge = {"action": "run", "argv": ["atta", "merge", JID2]}
        asked = []   # (job, stage at the time `next` was asked)
        lock = threading.Lock()
        seen = {}

        def next_cmd(rest):
            with lock:
                asked.append((rest[1], self.store.load(rest[1])["stage"]))
                seen[rest[1]] = seen.get(rest[1], 0) + 1
                n = seen[rest[1]]
            if rest[1] == JID:
                return nxt(SPAWN if n == 1 else WAIT)
            return nxt(merge if n == 1 else WAIT)

        def do_merge(rest):   # the merge sends the job back to build (conflict)
            job = self.store.load(JID2)
            job["stage"] = "build"
            self.store.save(job)
            return work.Proc(0, "conflicto, vuelve a build\n", "")

        def slow_agent(root, agent, model, prompt, timeout_s, job_id=None):
            time.sleep(0.6)
            return runner.Result(agent, "ok")

        script = Script(next=[next_cmd], merge=[do_merge])
        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(runner, "run_agent", slow_agent), \
                contextlib.redirect_stdout(io.StringIO()):
            summary = work.Conductor(self.root, self.store).run_pass()
        self.assertTrue(summary[JID2].startswith("diferido"), summary)
        self.assertEqual([a for a in asked if a[0] == JID2], [(JID2, "awaiting-merge")])
        job = self.store.load(JID2)
        self.assertEqual(job["stage"], "build")
        self.assertNotIn("pending_agent", job)

    def test_waiting_stage_job_that_needs_a_slot_is_served(self):  # T14, B6
        self.write_config(concurrency=1)
        a = self.make_job(stage="build")
        b = self.make_job(13, "Otra tarea", stage="review")
        w = self.make_job(14, "Tercera", stage="needs-human")
        advance = {"action": "run", "argv": ["atta", "advance", w, "gate", "--from", "needs-human"]}
        state = {"advanced": 0, "round": {}}
        lock = threading.Lock()

        def next_cmd(rest):
            jid = rest[1]
            if jid == w:
                time.sleep(0.08)
                with lock:
                    return nxt(advance if not state["advanced"] else WAIT)
            with lock:   # A and B ask for one short agent per pass, then wait
                n = state["round"][jid] = state["round"].get(jid, 0) + 1
            return nxt(SPAWN if n % 2 else WAIT)

        def do_advance(rest):
            with lock:
                state["advanced"] += 1
            return work.Proc(0, "", "")

        def short_agent(root, agent, model, prompt, timeout_s, job_id=None):
            time.sleep(0.3)
            return runner.Result(agent, "ok")

        script = Script(next=[next_cmd], advance=[do_advance])
        conductor = work.Conductor(self.root, self.store)
        for _ in range(4):
            with mock.patch.object(work, "run_spine", script), \
                    mock.patch.object(runner, "run_agent", short_agent), \
                    contextlib.redirect_stdout(io.StringIO()):
                conductor.run_pass()
        self.assertEqual(len(script.of("advance")), 1, script.calls)
        self.assertEqual(state["advanced"], 1)
        self.assertIn(a, self.store.list_ids())
        self.assertIn(b, self.store.list_ids())

    def test_deferred_jobs_survive_a_conductor_restart(self):  # T14, A9
        self.write_config(concurrency=1)
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        served = []
        for _ in range(3):   # a new conductor per pass, as `--once` does
            with mock.patch.object(work, "run_spine",
                                   Script(next=[self.per_job_spawn_then_wait()])), \
                    mock.patch.object(runner, "run_agent",
                                      lambda *a, **k: runner.Result(a[1], "ok")), \
                    contextlib.redirect_stdout(io.StringIO()):
                summary = work.Conductor(self.root, self.store).run_pass()
            served += [j for j in ids if not summary[j].startswith("diferido")]
        self.assertEqual(set(served), set(ids), served)
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertIsInstance(status["deferred"], list)

    def test_job_merged_by_hand_is_done_without_a_free_slot(self):  # T16, B10-work of L24
        self.write_config(concurrency=1)
        busy = self.make_job(stage="build")
        hand = self.make_job(13, "Otra tarea", stage="awaiting-merge")
        merge = {"action": "run", "argv": ["atta", "merge", hand]}
        done = {"action": "done", "stage": "merged"}
        seen = {}
        lock = threading.Lock()

        def next_cmd(rest):
            with lock:
                n = seen[rest[1]] = seen.get(rest[1], 0) + 1
            if rest[1] == busy:
                return nxt(SPAWN if n == 1 else WAIT)
            return nxt(merge if n == 1 else done)

        def do_merge(rest):   # somebody merged the PR by hand: the job is now terminal
            job = self.store.load(hand)
            job["stage"] = "merged"
            self.store.save(job)
            return work.Proc(0, "", "")

        def slow_agent(root, agent, model, prompt, timeout_s, job_id=None):
            time.sleep(0.6)   # the only slot stays busy while the other job finishes
            return runner.Result(agent, "ok")

        script = Script(next=[next_cmd], merge=[do_merge])
        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(runner, "run_agent", slow_agent), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            summary = conductor.run_pass()
        self.assertEqual(summary[hand], "done: merged")
        self.assertIn(f"{hand} done merged", self.log_text())
        self.assertNotIn(hand, conductor._deferred)
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertNotIn(hand, status["deferred"])

    def _hand_out_with_busy_slot(self, late_stage, next_proc):
        """A holder keeps the only slot while `hand` reads as `late_stage` at hand-out (it was
        listed as `build`); returns (summary, conductor, status, script)."""
        self.write_config(concurrency=1)
        holder = self.make_job(stage="build")
        hand = self.make_job(13, "Otra tarea", stage="build")
        reads = {}
        real_stage = work.Conductor._stage

        def stage(this, jid):   # the listing sees `build`; every later read sees `late_stage`
            n = reads[jid] = reads.get(jid, 0) + 1
            return real_stage(this, jid) if jid != hand or n == 1 else late_stage

        def slow_agent(root, agent, model, prompt, timeout_s, job_id=None):
            time.sleep(0.6)   # the only slot stays busy while `hand` is handed out
            return runner.Result(agent, "ok")

        holder_next = self.per_job_spawn_then_wait()
        script = Script(next=[lambda rest: holder_next(rest) if rest[1] == holder
                              else next_proc])
        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(work.Conductor, "_stage", stage), \
                mock.patch.object(runner, "run_agent", slow_agent), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            summary = conductor.run_pass()
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        return summary, conductor, status, hand

    def test_job_rejected_by_hand_is_done_without_a_free_slot(self):  # T19, A-1 of L27
        summary, conductor, status, hand = self._hand_out_with_busy_slot(
            "rejected", nxt({"action": "done", "stage": "rejected"}))
        self.assertEqual(summary[hand], "done: rejected")
        self.assertNotIn(hand, conductor._deferred)
        self.assertNotIn(hand, status["deferred"])

    def test_unreadable_job_with_busy_slots_reports_the_error_of_next(self):  # T19, A-1 of L27
        summary, conductor, status, hand = self._hand_out_with_busy_slot(
            None, work.Proc(1, "", "job.json ilegible"))
        self.assertEqual(summary[hand], "stopped: atta next salió 1: job.json ilegible")
        self.assertNotIn(hand, conductor._deferred)
        self.assertNotIn(hand, status["deferred"])

    def test_garbage_in_persisted_deferred_never_breaks_a_pass(self):  # T19, L27
        self.write_config(concurrency=2)
        a = self.make_job(stage="build")
        b = self.make_job(13, "Otra tarea", stage="build")
        merged = self.make_job(14, "Ya fusionada", stage="merged")
        variants = [b"", b"no json", b"[]", {"deferred": None}, {"deferred": 5},
                    {"deferred": a}, {"deferred": {a: 1}},
                    {"deferred": [None, 1, True, [a], {"id": a}, "", "..", "../x", "99-no-existe",
                                  merged, b, a, b, a]}]
        status_file = self.jobs_dir / ".work" / "status.json"
        status_file.parent.mkdir(parents=True, exist_ok=True)
        for variant in variants:
            with self.subTest(variant=variant):
                raw = variant if isinstance(variant, bytes) else json.dumps(variant).encode()
                status_file.write_bytes(raw)
                script = Script(next=[self.per_job_spawn_then_wait()])
                with mock.patch.object(work, "run_spine", script), \
                        mock.patch.object(runner, "run_agent",
                                          lambda *x, **k: runner.Result(x[1], "ok")), \
                        contextlib.redirect_stdout(io.StringIO()):
                    summary = work.Conductor(self.root, self.store).run_pass()
                self.assertEqual(sorted(summary), sorted([a, b]), summary)
                self.assertFalse(any(v.startswith("diferido") for v in summary.values()), summary)
                self.assertEqual(sorted(c[1] for c in script.of("next")), sorted([a, a, b, b]))
                self.assertEqual(json.loads(status_file.read_text(encoding="utf-8"))["deferred"], [])

    def test_duplicate_ids_in_persisted_deferred_start_one_worker(self):  # T16, A-1 of L24
        self.write_config(concurrency=2)
        self.make_job(stage="build")
        (self.jobs_dir / ".work").mkdir(parents=True, exist_ok=True)
        (self.jobs_dir / ".work" / "status.json").write_text(
            json.dumps({"deferred": [JID, JID, "99-no-existe", 7]}), encoding="utf-8")
        state = {"now": 0, "max": 0}
        lock = threading.Lock()

        def fake_agent(root, agent, model, prompt, timeout_s, job_id=None):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
            time.sleep(0.3)
            with lock:
                state["now"] -= 1
            return runner.Result(agent, "ok")

        script = Script(next=[self.per_job_spawn_then_wait()])
        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(runner, "run_agent", fake_agent), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            self.assertEqual(conductor._deferred, [JID, "99-no-existe"])
            summary = conductor.run_pass()
        self.assertEqual(state["max"], 1)
        self.assertEqual(len(script.of("next")), 2)   # one worker: spawn, then wait
        self.assertEqual(list(summary), [JID])

    def test_worker_exception_stops_only_that_job(self):
        self.write_config(concurrency=1)
        self.make_job()
        self.make_job(13, "Otra tarea")
        real = work.Conductor.drive

        def drive(this, jid):
            if jid == JID:
                # Fail only once the main thread has deferred JID2: raising at once frees the
                # slot before JID2 asks for it, so it would not be deferred (flaky under load).
                deadline = time.time() + 10
                while JID2 not in this._deferred and time.time() < deadline:
                    time.sleep(0.005)
                raise RuntimeError("se rompió")
            return real(this, jid)

        script = Script(next=[nxt(WAIT)])
        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(work.Conductor, "drive", drive), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            first = conductor.run_pass()   # concurrency 1: the broken job holds the slot at first
            summary = conductor.run_pass()  # its slot was freed: JID2 (deferred) goes first now
        self.assertEqual(first[JID], "stopped: error inesperado: RuntimeError: se rompió")
        self.assertTrue(first[JID2].startswith("diferido"), first)
        self.assertEqual(summary[JID], "detenido (misma etapa): reinicia el conductor o mueve el job")
        self.assertEqual(summary[JID2], "wait: espera a una persona")
        self.assertEqual(list(conductor.stopped), [JID])
        self.assertEqual(script.of("next"), [["next", JID2]])

    # S4: a lowered concurrency never makes the pass wait for a slot
    def per_job_spawn_then_wait(self):
        """`atta next` script where every job asks for one agent, then waits."""
        seen = {}
        lock = threading.Lock()

        def next_cmd(rest):
            with lock:
                seen[rest[1]] = seen.get(rest[1], 0) + 1
                return nxt(SPAWN if seen[rest[1]] == 1 else WAIT)
        return next_cmd

    def test_pass_defers_jobs_beyond_the_free_slots_without_blocking(self):
        self.write_config(concurrency=1)
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        release = threading.Event()
        started = []

        def fake_agent(root, agent, model, prompt, timeout_s, job_id=None):
            started.append(job_id)
            self.assertTrue(release.wait(10))
            return runner.Result(agent, "ok")

        script = Script(next=[self.per_job_spawn_then_wait()])
        result = {}

        def go():
            with mock.patch.object(work, "run_spine", script), \
                    mock.patch.object(runner, "run_agent", fake_agent), \
                    contextlib.redirect_stdout(io.StringIO()):
                result["summary"] = work.Conductor(self.root, self.store).run_pass()

        thread = threading.Thread(target=go)
        thread.start()
        deadline = time.time() + 10
        while not started and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.3)   # the two jobs without a slot had time to block, if they were going to
        deferred_while_held = thread.is_alive()
        release.set()
        thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertTrue(deferred_while_held)         # the slot holder is still running
        self.assertEqual(len(started), 1)            # one agent: the slot holder
        self.assertEqual(sorted(result["summary"][j][:8] for j in ids),
                         ["diferido", "diferido", "wait: es"])

    def test_deferred_jobs_rotate_so_none_starves(self):
        self.write_config(concurrency=1)
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        conductor = work.Conductor(self.root, self.store)
        served = []
        for _ in range(3):
            with mock.patch.object(work, "run_spine",
                                   Script(next=[self.per_job_spawn_then_wait()])), \
                    contextlib.redirect_stdout(io.StringIO()):
                summary = conductor.run_pass()
            served += [j for j in ids if not summary[j].startswith("diferido")]
        self.assertEqual(set(served), set(ids))

    def test_rotation_holds_when_atta_next_takes_time(self):  # T11, A1
        self.write_config(concurrency=1)
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        latency = dict(zip(ids, (0.02, 0.08, 0.08)))
        seen = {}
        lock = threading.Lock()

        def next_cmd(rest):
            time.sleep(latency[rest[1]])
            with lock:
                seen[rest[1]] = seen.get(rest[1], 0) + 1
                return nxt(SPAWN if seen[rest[1]] == 1 else WAIT)

        def fake_agent(root, agent, model, prompt, timeout_s, job_id=None):
            time.sleep(0.3)  # the winner keeps its slot while the slower `next` calls return
            return runner.Result(agent, "ok")

        conductor = work.Conductor(self.root, self.store)
        served = {j: 0 for j in ids}
        for _ in range(3):
            seen.clear()
            with mock.patch.object(work, "run_spine", Script(next=[next_cmd])), \
                    mock.patch.object(runner, "run_agent", fake_agent), \
                    contextlib.redirect_stdout(io.StringIO()):
                summary = conductor.run_pass()
            for j in ids:
                served[j] += not summary[j].startswith("diferido")
        self.assertTrue(all(n >= 1 for n in served.values()), served)

    def test_lowered_concurrency_applies_at_the_next_pass(self):
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        # the value is re-read each pass; a file edit would trip the guard (see IntegrityTests)
        caps = {"now": 3}
        conductor = work.Conductor(self.root, self.store,
                                   cfg_loader=lambda: {"concurrency": caps["now"]})
        passes = []

        def slow_agent(root, agent, model, prompt, timeout_s, job_id=None):
            # hold the agent until every job has asked `atta next` (no timing guess)
            deadline = time.time() + 10
            while (len(script.of("next")) < 3 or len(denied) < 3 - cap) \
                    and time.time() < deadline:
                time.sleep(0.01)
            return runner.Result(agent, "ok")

        real_no_slot = work.Conductor._no_slot

        def counting_no_slot(this):
            denied.append(1)
            return real_no_slot(this)

        for cap in (3, 1):
            caps["now"] = cap
            denied = []
            script = Script(next=[self.per_job_spawn_then_wait()])
            with mock.patch.object(work, "run_spine", script), \
                    mock.patch.object(work.Conductor, "_no_slot", counting_no_slot), \
                    mock.patch.object(runner, "run_agent", slow_agent), \
                    contextlib.redirect_stdout(io.StringIO()):
                passes.append(conductor.run_pass())
        first, second = passes
        self.assertFalse(any(first[j].startswith("diferido") for j in ids))
        self.assertEqual(sum(second[j].startswith("diferido") for j in ids), 2)

    def test_jobs_within_the_slots_all_run(self):  # normal path unchanged
        self.write_config(concurrency=3)
        ids = [self.make_job(20 + n, f"Tarea {n}", stage="build") for n in range(3)]
        script = Script(next=[nxt(WAIT)])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            summary = work.Conductor(self.root, self.store).run_pass()
        self.assertEqual({j: summary[j] for j in ids},
                         {j: "wait: espera a una persona" for j in ids})
        self.assertEqual(len(script.of("next")), 3)

    # ------------------------------------------------------------ stopping
    def test_stop_lets_the_run_finish_its_then_and_starts_no_new_next(self):  # B1
        self.make_job(stage="gate")
        script_holder = {}
        run = self.run_action(["atta", "route", JID], ["atta", "comment", JID],
                              ["atta", "advance", JID, "spec"])

        def route(rest):
            script_holder["conductor"].stop.set()  # the stop arrives while the run executes
            return work.Proc(0, "", "")

        script = Script(next=[nxt(run), nxt(WAIT)], route=[route])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = script_holder["conductor"] = work.Conductor(self.root, self.store)
            summary = conductor.run_pass()
        self.assertEqual([c[0] for c in script.calls],
                         ["queue", "next", "route", "comment", "advance"])
        self.assertEqual(summary[JID], "interrumpido: el conductor se está deteniendo")

    def test_a_signal_while_waiting_does_not_cut_the_wait(self):  # B1
        import _thread
        import signal
        conductor = work.Conductor(self.root, self.store)
        finished = threading.Event()
        started = time.monotonic()
        threading.Timer(0.2, _thread.interrupt_main).start()
        threading.Timer(0.8, finished.set).start()
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                conductor._wait_for([finished])
        finally:
            signal.signal(signal.SIGINT, previous)
        self.assertGreaterEqual(time.monotonic() - started, 0.75)
        self.assertTrue(conductor.stop.is_set())
        self.assertTrue(finished.is_set())

    def test_a_second_signal_leaves_at_once(self):  # B1 (documented)
        import _thread
        import signal
        conductor = work.Conductor(self.root, self.store)
        never = threading.Event()
        threading.Timer(0.2, _thread.interrupt_main).start()
        threading.Timer(0.5, _thread.interrupt_main).start()
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
                conductor._wait_for([never])
        finally:
            signal.signal(signal.SIGINT, previous)

    # ------------------------------------------------------------ stopped jobs
    def test_stopped_job_is_skipped_until_its_stage_changes(self):
        jid = self.make_job(stage="gate")
        run = {"action": "run", "argv": ["atta", "gate", jid]}
        script = Script(next=[nxt(run)], gate=[work.Proc(2, "", "roto\n")])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            first = conductor.run_pass()
            second = conductor.run_pass()
            self.assertEqual(len(script.of("next")), 1)
            self.assertTrue(first[jid].startswith("stopped: "))
            self.assertEqual(second[jid], "detenido (misma etapa): reinicia el conductor o "
                                          "mueve el job")
            job = self.store.load(jid)
            job["stage"] = "build"
            self.store.save(job)
            conductor.run_pass()
            self.assertEqual(len(script.of("next")), 2)
            # a restart (a new conductor) retries it as well
            work.Conductor(self.root, self.store).run_pass()
        self.assertEqual(len(script.of("next")), 3)

    def test_stopped_job_reaches_the_board_needs_you_with_its_reason_until_it_moves(self):  # S3
        from atta.spine import board
        from datetime import datetime, timezone
        jid = self.make_job(stage="gate")
        run = {"action": "run", "argv": ["atta", "gate", jid]}
        reason = "base_ref «origin/develop» ya contiene HEAD: el diff quedaría vacío."
        script = Script(next=[nxt(run)], gate=[work.Proc(2, "", reason + "\n")])
        now = datetime(2025, 6, 6, 12, 0, tzinfo=timezone.utc)

        def board_job():
            payload = board.jobs_payload(self.jobs_dir, now)
            return {j["id"]: j for j in payload["jobs"]}[jid], payload["stats"]

        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            conductor.run_pass()
            job, stats = board_job()
            self.assertEqual(job["conductor_note"]["kind"], "stopped")
            self.assertIn(f"salió con código 2: {reason}", job["conductor_note"]["text"])
            self.assertEqual(stats["needs_human"], 1)
            conductor.run_pass()   # same stage: still shown
            self.assertEqual(board_job()[0]["conductor_note"]["kind"], "stopped")
            moved = self.store.load(jid)   # a person (or the conductor) moves it
            moved["stage"] = "build"
            self.store.save(moved)
            job, stats = board_job()   # even before the next pass
            self.assertNotIn("conductor_note", job)
            self.assertEqual(stats["needs_human"], 0)

    def test_stopped_job_clears_on_a_restart_that_no_longer_stops_it(self):  # S3
        from atta.spine import board
        from datetime import datetime, timezone
        jid = self.make_job(stage="gate")
        run = {"action": "run", "argv": ["atta", "gate", jid]}
        with mock.patch.object(work, "run_spine",
                               Script(next=[nxt(run)], gate=[work.Proc(2, "", "roto\n")])), \
                contextlib.redirect_stdout(io.StringIO()):
            work.Conductor(self.root, self.store).run_pass()
        with mock.patch.object(work, "run_spine", Script(next=[nxt(WAIT)])), \
                contextlib.redirect_stdout(io.StringIO()):
            work.Conductor(self.root, self.store).run_pass()
        payload = board.jobs_payload(self.jobs_dir, datetime(2025, 6, 6, 12, 0, tzinfo=timezone.utc))
        self.assertNotIn("conductor_note", payload["jobs"][0])
        self.assertEqual(self.status_json()["stopped"], {})

    # ------------------------------------------------------------ log, status, pause
    def test_events_go_to_stdout_and_to_work_log(self):
        self.make_job()
        out = self.once(Script(next=[nxt(WAIT)]))
        line = f"{JID} wait espera a una persona"
        self.assertIn(line, out)
        self.assertIn(line, self.log_text())
        self.assertRegex(self.log_text().splitlines()[-1],
                         rf"^\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{{3}}Z {JID} wait espera a una persona$")

    def test_status_before_any_run(self):
        self.assertEqual(self.cli("--status"), (0, "Conductor: detenido\nPausa: no\n"
                                                "Última vuelta: ninguna todavía.\n", ""))

    def test_status_after_a_pass_shows_the_summary_without_taking_the_lock(self):  # S5
        self.make_job()
        self.once(Script(next=[nxt(WAIT)]))
        with job_lock(self.jobs_dir / ".work"):  # a running conductor holds this
            code, out, err = self.cli("--status")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[:2], ["Conductor: detenido", "Pausa: no"])
        self.assertRegex(lines[2], r"^Última vuelta: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z \(vuelta 1\)$")
        self.assertEqual(lines[3:], ["Resumen:", f"  {JID}: wait: espera a una persona"])

    def test_status_of_a_live_conductor(self):
        self.make_job()
        self.once(Script(next=[nxt(WAIT)]))
        path = self.jobs_dir / ".work" / "status.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(running=True, pid=os.getpid())
        path.write_text(json.dumps(data), encoding="utf-8")
        with job_lock(self.jobs_dir / ".work"):  # a live conductor holds the lock (A3)
            code, out, _ = self.cli("--status")
        self.assertEqual(out.splitlines()[0], f"Conductor: en marcha (pid {os.getpid()})")

    def test_status_after_a_crash_is_stopped_even_if_the_pid_lives(self):  # A3
        self.make_job()
        self.once(Script(next=[nxt(WAIT)]))
        path = self.jobs_dir / ".work" / "status.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(running=True, pid=os.getpid())  # left by a crash; the pid was reused
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.cli("--status")[1].splitlines()[0], "Conductor: detenido")
        data.update(pid=2 ** 22 + 12345)
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.cli("--status")[1].splitlines()[0], "Conductor: detenido")

    def test_pause_skips_passes_until_resume(self):  # S5
        self.make_job()
        self.assertEqual(self.cli("--pause"), (0, "Conductor en pausa: no empieza vueltas nuevas "
                                                 "hasta `atta work --resume`.\n", ""))
        script = Script(next=[nxt(WAIT)])
        out = self.once(script)
        self.assertEqual(script.calls, [])
        self.assertIn("pausa en pausa: no hago vueltas (atta work --resume)", out)
        self.assertEqual(self.cli("--status")[1].splitlines()[1], "Pausa: sí")
        self.assertEqual(self.cli("--resume"), (0, "Conductor reanudado.\n", ""))
        self.assertEqual(self.cli("--resume"), (0, "Conductor reanudado.\n", ""))
        self.once(script)
        self.assertEqual(script.of("next"), [["next", JID]])
        self.assertEqual(self.cli("--status")[1].splitlines()[1], "Pausa: no")

    def test_pause_does_not_touch_jobs(self):
        self.make_job()
        before = self.job_bytes()
        self.cli("--pause")
        self.once(Script())
        self.assertEqual(self.job_bytes(), before)

    # ------------------------------------------------------------ lock and arguments
    def test_second_conductor_is_refused_naming_the_holder(self):  # S5
        work_dir = self.jobs_dir / ".work"
        work_dir.mkdir(parents=True)
        (work_dir / "holder.json").write_text(json.dumps(
            {"pid": 4242, "host": "mi-equipo", "since": "2025-01-01T12:00:00Z"}), encoding="utf-8")
        self.make_job()
        before = self.job_bytes()
        script = Script(next=[nxt(WAIT)])
        with job_lock(work_dir):
            code, out, err = self.cli("--once", script=script)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "Ya hay un conductor trabajando en este checkout (pid 4242, host "
                              "mi-equipo, desde 2025-01-01T12:00:00Z). Solo puede haber uno por "
                              "checkout.\n")
        self.assertEqual(script.calls, [])
        self.assertEqual(self.job_bytes(), before)

    def test_lock_is_released_when_the_conductor_ends(self):
        self.once(Script())
        self.once(Script())  # a second run works: the first one released the lock
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertFalse(status["running"])

    def test_holder_is_recorded_while_running(self):
        seen = {}

        def peek(rest):
            seen.update(json.loads((self.jobs_dir / ".work" / "holder.json")
                                   .read_text(encoding="utf-8")))
            return work.Proc(0, "[]", "")

        self.once(Script(queue=[peek]))
        self.assertEqual(seen["pid"], os.getpid())
        self.assertRegex(seen["since"], r"^\d{4}-\d\d-\d\dT")

    def test_interval_below_the_minimum_is_refused(self):
        self.assertEqual(self.cli("--interval", "5"),
                         (2, "", "El intervalo mínimo es de 10 segundos.\n"))
        self.assertFalse((self.jobs_dir / ".work" / "holder.json").exists())

    def test_non_finite_interval_is_refused(self):  # A1
        for value in ("nan", "inf", "-inf", "-5", "9.9"):
            with self.subTest(value=value):
                self.assertEqual(self.cli(f"--interval={value}"),
                                 (2, "", "El intervalo mínimo es de 10 segundos.\n"))
        self.assertFalse((self.jobs_dir / ".work" / "holder.json").exists())

    def test_pause_and_status_are_exclusive(self):
        self.assertEqual(self.cli("--pause", "--status")[0], 2)

    def test_help_mentions_the_options(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["work", "--help"])
        for text in ("--once", "--interval", "--pause", "--resume", "--status"):
            self.assertIn(text, out.getvalue())

    def test_no_cost_cap_and_no_cost_flags(self):  # S6: no cap; U6 only records the reported cost
        argv = runner.build_argv("atta-cortadora", "haiku", "p")
        self.assertFalse([a for a in argv if "budget" in a or "cost" in a])
        source = Path(work.__file__).read_text(encoding="utf-8")
        self.assertNotIn("budget", source)
        self.assertNotIn("max_cost", source)

    def test_other_commands_still_parse(self):  # S8: the other commands are untouched
        parser = cli.build_parser()
        for argv in (["next", "x"], ["queue", "--json"], ["start", "7"], ["status"],
                     ["model-failed", "x", "--agent", "a", "--reason", "quota"],
                     ["save-artifact", "x", "intake", "--from-reply", "f"]):
            self.assertEqual(parser.parse_args(argv).command, argv[0])


class EndToEndTests(FlowBase):
    """Real spine as subprocesses, fakegh and real git; the Exploradora is the fake claude."""

    def setUp(self):
        super().setUp()
        (self.root / "atta" / "config.json").write_text(
            json.dumps({"gate": {"baseline": "off"}}), encoding="utf-8")
        self.plan = self.tmp / "plan.json"
        patcher = mock.patch.dict(os.environ, {"ATTA_CLAUDE": str(FAKE),
                                               "FAKECLAUDE_PLAN": str(self.plan)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def work_once(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "work", "--once"])
        return code, out.getvalue(), err.getvalue()

    def claude_calls(self):
        path = Path(str(self.plan) + ".calls")
        return ([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                if path.exists() else [])

    def stop_while_an_agent_runs(self, sig, creationflags=0):
        intake = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Summary\n\nAgregar CSV.\n"
        self.plan.write_text(json.dumps({"agents": {"atta-exploradora": {
            "delay": 3, "json": ok_json(f"Listo.\n{OPEN_MARK}\n{intake}{CLOSE_MARK}\n")}}}),
            encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            p for p in (str(REPO_ROOT), os.environ.get("PYTHONPATH")) if p))
        proc = subprocess.Popen(
            [sys.executable, "-m", "atta.spine.cli", "--project", str(self.root), "--jobs-dir",
             str(self.jobs_dir), "work", "--interval", "10"], env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=creationflags)
        try:
            calls = Path(str(self.plan) + ".calls")
            deadline = time.monotonic() + 30
            while not calls.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(calls.exists(), "the agent never started")
            time.sleep(0.5)
            sent = time.monotonic()
            if callable(sig):
                sig()
            else:
                proc.send_signal(sig)
            out, err = proc.communicate(timeout=60)
            waited = time.monotonic() - sent
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertGreaterEqual(waited, 1.4, out)  # it waited for the 3 s agent
        self.assertIn(f"{FLOW_JID} atta-exploradora ok", out)
        self.assertIn(f"{FLOW_JID} save-artifact intake guardado", out)
        self.assertLess(out.index("atta-exploradora ok"), out.index("conductor detenido"))
        self.assertTrue((self.jobs_dir / FLOW_JID / "intake.md").exists())
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertIn(FLOW_JID, status["summary"])
        self.assertFalse(status["running"])
        self.assertFalse((self.jobs_dir / ".work" / "stop").exists(), "the stop file is consumed")

    def request_stop_file(self):
        code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                         "work", "--stop"])
        self.assertEqual(code, 0)

    def test_stop_file_waits_for_the_running_agent(self):  # U1 B4: portable stop, no signals
        self.stop_while_an_agent_runs(self.request_stop_file)

    def test_stale_stop_file_does_not_stop_a_new_conductor(self):  # U1 B4
        work_dir = self.jobs_dir / ".work"
        work_dir.mkdir(parents=True)
        (work_dir / "stop").write_text("", encoding="utf-8")
        intake = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Summary\n\nAgregar CSV.\n"
        self.plan.write_text(json.dumps({"agents": {"atta-exploradora": {
            "json": ok_json(f"Listo.\n{OPEN_MARK}\n{intake}{CLOSE_MARK}\n")}}}), encoding="utf-8")
        code, out, err = self.work_once()
        self.assertEqual(code, 0, err)
        self.assertIn(f"{FLOW_JID} atta-exploradora ok", out)
        self.assertFalse((work_dir / "stop").exists())

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_sigterm_waits_for_the_running_agent(self):  # B1, S5
        import signal
        self.stop_while_an_agent_runs(signal.SIGTERM)

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_sigint_waits_for_the_running_agent(self):  # B1, S5
        import signal
        self.stop_while_an_agent_runs(signal.SIGINT)

    @unittest.skipUnless(os.name == "nt", "Ctrl+Break is Windows only")
    def test_ctrl_break_waits_for_the_running_agent(self):  # U1 S5: how `atta watch run` stops it
        import signal
        self.stop_while_an_agent_runs(signal.CTRL_BREAK_EVENT,
                                      creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)

    def test_work_stop_without_a_conductor_writes_nothing(self):  # U1 B4
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "work", "--stop"])
        self.assertEqual(code, 0)
        self.assertIn("No hay un conductor corriendo en este checkout", out.getvalue())
        self.assertFalse((self.jobs_dir / ".work" / "stop").exists())

    def test_work_stop_with_a_conductor_writes_the_stop_file(self):  # U1 B4
        work_dir = self.jobs_dir / ".work"
        work_dir.mkdir(parents=True)
        out = io.StringIO()
        with job_lock(work_dir, timeout=0), contextlib.redirect_stdout(out):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir),
                             "work", "--stop"])
        self.assertEqual(code, 0)
        self.assertIn("Pedí al conductor que se detenga", out.getvalue())
        self.assertTrue((work_dir / "stop").exists())

    def test_work_help_documents_stop(self):  # U1 B4
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["work", "--help"])
        self.assertIn("--stop", buf.getvalue())
        self.assertIn("agentes en curso", buf.getvalue())

    def start_conductor_with_slow_spine_step(self):
        """A conductor (own session, like a shell job) whose `atta queue` is a 3 s fake step."""
        fake = self.tmp / "fakepkg"
        (fake / "atta" / "spine").mkdir(parents=True)
        (fake / "atta" / "__init__.py").write_text("", encoding="utf-8")
        (fake / "atta" / "spine" / "__init__.py").write_text("", encoding="utf-8")
        self.marks = self.tmp / "marks"
        self.marks.mkdir()
        (fake / "atta" / "spine" / "cli.py").write_text(
            "import os, sys, time\n"
            f"m = {str(self.marks)!r}\n"
            "open(m + '/pid', 'w').write(str(os.getpid()))\n"
            "open(m + '/started', 'w').write('1')\n"
            "time.sleep(3)\n"
            "open(m + '/done', 'w').write('1')\n"
            "print('[]')\n", encoding="utf-8")
        driver = self.tmp / "driver.py"
        driver.write_text(
            f"import sys\nsys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from atta.spine import cli, work\n"
            f"work._PACKAGE_PARENT = {str(fake)!r}\n"
            f"sys.exit(cli.main(['--project', {str(self.root)!r}, '--jobs-dir', "
            f"{str(self.jobs_dir)!r}, 'work', '--interval', '10']))\n", encoding="utf-8")
        proc = subprocess.Popen([sys.executable, str(driver)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                start_new_session=True)
        self.addCleanup(self.reap, proc)
        deadline = time.monotonic() + 30
        while not (self.marks / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue((self.marks / "started").exists(), "the spine step never started")
        return proc

    def reap(self, proc):
        import signal
        for target in (proc.pid, self.child_pid()):
            try:
                os.killpg(target, signal.SIGKILL) if target else None
            except OSError:
                pass
        if proc.poll() is None:
            proc.kill()
        proc.communicate()

    def child_pid(self):
        try:
            return int((self.marks / "pid").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_terminal_ctrl_c_lets_the_spine_step_finish(self):  # S3.1
        import signal
        proc = self.start_conductor_with_slow_spine_step()
        os.killpg(proc.pid, signal.SIGINT)  # what the terminal does: the whole foreground group
        out, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertTrue((self.marks / "done").exists(), "the spine step was killed by Ctrl+C")
        self.assertIn("conductor detenido", out)

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_second_signal_exits_at_once_and_kills_the_spine_child(self):  # S3.2
        import signal
        proc = self.start_conductor_with_slow_spine_step()
        child = self.child_pid()
        os.killpg(proc.pid, signal.SIGINT)
        time.sleep(0.5)
        sent = time.monotonic()
        os.killpg(proc.pid, signal.SIGINT)
        out, err = proc.communicate(timeout=30)
        self.assertLess(time.monotonic() - sent, 2.0, out + err)
        self.assertFalse((self.marks / "done").exists())
        deadline = time.monotonic() + 5
        alive = True
        while alive and time.monotonic() < deadline:
            try:
                os.kill(child, 0)
                time.sleep(0.05)
            except OSError:
                alive = False
        self.assertFalse(alive, "the spine child was left orphaned")

    def test_new_issue_goes_through_intake_to_spec_in_one_pass(self):  # S1, S2
        intake = ("DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Summary\n\nAgregar CSV.\n")
        self.plan.write_text(json.dumps({"agents": {
            "atta-exploradora": {"json": ok_json(f"Listo.\n{OPEN_MARK}\n{intake}{CLOSE_MARK}\n")},
            "atta-guia": {"json": ok_json("no escribí nada")}}}), encoding="utf-8")
        code, out, err = self.work_once()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.job(FLOW_JID)["stage"], "spec")
        self.assertEqual((self.jobs_dir / FLOW_JID / "intake.md").read_text(encoding="utf-8"),
                         intake)
        agents = [c["argv"][c["argv"].index("--agent") + 1] for c in self.claude_calls()]
        self.assertEqual(agents, ["atta-exploradora", "atta-guia", "atta-guia"])  # U24: one retry
        self.assertIn(f"{FLOW_JID} save-artifact intake guardado", out)
        self.assertIn("start #12 ok", out)
        # the Guía wrote no spec.md: the same spawn again stops the job (S4)
        self.assertIn(f"{FLOW_JID} detenido atta next repite el mismo spawn (atta-guia, mismo "
                      "modelo y mismo prompt) justo después de que terminó: no escribió su "
                      "artefacto", out)
        self.assertTrue((self.jobs_dir / ".work" / "work.log").exists())

    def test_malformed_exploradora_reply_stops_without_writing_intake(self):  # S4
        self.plan.write_text(json.dumps({"default": {"json": ok_json("sin marcas")}}),
                             encoding="utf-8")
        code, out, err = self.work_once()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.job(FLOW_JID)["stage"], "intake")
        self.assertFalse((self.jobs_dir / FLOW_JID / "intake.md").exists())
        self.assertIn(f"{FLOW_JID} detenido atta save-artifact salió con código 2: ", out)

    def test_second_pass_in_the_same_process_does_not_start_twice(self):
        self.plan.write_text(json.dumps({"default": {"json": ok_json("sin marcas")}}),
                             encoding="utf-8")
        self.work_once()
        before = (self.jobs_dir / FLOW_JID / "job.json").read_bytes()
        self.assertEqual(self.work_once()[0], 0)  # a new process: the job is retried, not duplicated
        self.assertEqual(self.store.list_ids(), [FLOW_JID])
        self.assertEqual(self.job(FLOW_JID)["stage"], "intake")
        self.assertTrue(before)


class OverlapConductorTests(WorkBase):
    """C3: the conductor passes through a job held for sharing FILES: with the real `atta next`;
    the wait costs one line per pass, creates no worktree and keeps `blocked_since` stable."""

    def spec(self, jid, files):
        (self.store.job_dir(jid) / "spec.md").write_text(f"# Spec\n\nFILES: {files}\n",
                                                          encoding="utf-8")

    def test_deferred_job_is_not_recorded_as_launched(self):  # T11, B1 of L12
        self.write_config(concurrency=1)
        holder = self.make_job(stage="build")
        late = self.make_job(13, "Otra tarea", stage="build")
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, holder), (13, late))]
        real = work.run_spine
        seen = []

        def next_cmd(rest):  # the holder is scripted (one agent, then wait); `late` is real
            if rest[1] != holder:
                return real(self.root, self.jobs_dir, rest)
            seen.append(1)
            return nxt(SPAWN if len(seen) % 2 else WAIT)

        ran = []

        def slow_agent(root, agent, model, prompt, timeout_s, job_id=None):
            ran.append(job_id)
            time.sleep(1)
            return runner.Result(agent, "ok")

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        # One pass: since T14 the deferral is persisted, so a second `--once` serves `late` first
        # (A9; covered by test_deferred_jobs_survive_a_conductor_restart).
        with mock.patch.object(runner, "run_agent", slow_agent):
            self.once(script)
        job = json.loads(self.job_bytes(late))
        self.assertEqual(job["stage"], "build")
        self.assertNotIn("pending_agent", job)
        self.assertNotIn("build_missing_retry", job)
        status = json.loads((self.jobs_dir / ".work" / "status.json").read_text(encoding="utf-8"))
        self.assertTrue(status["summary"][late].startswith("diferido"), status["summary"])
        self.assertEqual(set(ran), {holder})
        self.assertEqual(self.claude_calls(), [])
        self.assertFalse((self.store.job_dir(late) / "build-missing.md").exists())
        self.assertEqual([c for c in script.of("next") if c[1] == late], [])

    def test_the_higher_issue_waits_each_pass_without_a_worktree(self):
        self.write_config(concurrency=2)  # the wait is under test, not the slots
        low = self.make_job(stage="build")
        high = self.make_job(13, "Otra tarea", stage="build")
        for jid in (low, high):
            self.spec(jid, "calc.py, tests/test_calc.py")
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, low), (13, high))]
        real = work.run_spine

        def next_cmd(rest):  # #12 is scripted; #13 asks the real `atta next`
            if rest[1] == low:
                return nxt(WAIT)
            return real(self.root, self.jobs_dir, rest)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        reason = "espera a #12: comparte calc.py, tests/test_calc.py."
        line = f"{high} wait {reason}"
        first = self.once(script)
        self.assertEqual(first.count(line), 1, first)
        after_first = self.job_bytes(high)
        self.assertIn(b"blocked_since", after_first)
        second = self.once(script)
        self.assertEqual(second.count(line), 1, second)
        self.assertEqual(self.job_bytes(high), after_first)  # blocked_since did not move
        self.assertEqual(script.of("worktree"), [])
        self.assertFalse((self.root / ".worktrees").exists())
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("build_claimed_at", json.loads(after_first))


    def test_the_higher_issue_waits_with_one_slot_across_passes(self):  # T14, A10
        # concurrency=1: the lower issue holds the slot; the higher one is held by overlap, so
        # (S4) it takes no slot: it is asked at once (no worktree, never deferred), one line per
        # pass, `blocked_since` stable.
        self.write_config(concurrency=1)
        low = self.make_job(stage="build")
        high = self.make_job(13, "Otra tarea", stage="build")
        for jid in (low, high):
            self.spec(jid, "calc.py, tests/test_calc.py")
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, low), (13, high))]
        real = work.run_spine

        def next_cmd(rest):
            if rest[1] == low:
                time.sleep(0.3)   # the slot stays taken while the main thread hands out the rest
                return nxt(WAIT)
            return real(self.root, self.jobs_dir, rest)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        line = f"{high} wait espera a #12: comparte calc.py, tests/test_calc.py."
        first = self.once(script)   # low takes the slot; high waits without taking one
        self.assertEqual(first.count(line), 1, first)
        self.assertNotIn("diferido", first)
        self.assertIn(b"blocked_since", self.job_bytes(high))
        stable = json.loads(self.job_bytes(high))["blocked_since"]
        second = self.once(script)
        self.assertEqual(second.count(line), 1, second)
        self.assertEqual(json.loads(self.job_bytes(high))["blocked_since"], stable)
        self.assertEqual(script.of("worktree"), [])
        self.assertFalse((self.root / ".worktrees").exists())
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("build_claimed_at", json.loads(self.job_bytes(high)))

    def test_overlap_blocked_job_gets_no_slot_and_the_buildable_one_runs(self):  # S4
        self.write_config(concurrency=1)
        blocked = self.make_job(stage="build")        # #12: shares calc.py with #11 (open work)
        free = self.make_job(13, "Otra tarea", stage="build")
        partner = self.make_job(11, "Anterior", stage="awaiting-merge")
        self.spec(blocked, "calc.py")
        self.spec(partner, "calc.py")
        self.spec(free, "otro.py")
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, blocked), (13, free))]
        asked = []

        def next_cmd(rest):
            asked.append(rest[1])
            if rest[1] == blocked:
                return nxt({"action": "wait", "reason": "espera a #11: comparte calc.py."})
            if rest[1] == partner or asked.count(free) > 1:
                return nxt(WAIT)
            return nxt(SPAWN)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")],
                        next=[next_cmd], gate=[work.Proc(0, "", "")])
        agents = []

        def agent(root, name, model, prompt, timeout_s, job_id=None):
            agents.append(job_id)
            return runner.Result(name, "ok")

        with mock.patch.object(work, "run_spine", script), \
                mock.patch.object(runner, "run_agent", agent), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            summary = conductor.run_pass()
        self.assertFalse(summary[free].startswith("diferido"), summary)
        self.assertEqual(agents, [free])
        self.assertTrue(summary[blocked].startswith("wait: espera a #11"), summary)
        self.assertEqual(conductor._deferred, [])

    def test_overlap_blocked_job_keeps_its_place_when_the_partner_is_done(self):  # S4, L22
        # the blocker is gone: the job is no longer lazy, it takes the pre-assigned slot (B5/B6)
        self.write_config(concurrency=1)
        a = self.make_job(stage="build")
        b = self.make_job(13, "Otra tarea", stage="build")
        self.spec(a, "calc.py")
        self.spec(b, "otro.py")
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, a), (13, b))]

        def next_cmd(rest):
            if rest[1] == a:
                time.sleep(0.3)
                return nxt(WAIT)
            return nxt(WAIT)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        with mock.patch.object(work, "run_spine", script), \
                contextlib.redirect_stdout(io.StringIO()):
            conductor = work.Conductor(self.root, self.store)
            summary = conductor.run_pass()
        self.assertEqual(conductor._deferred, [b], summary)   # no overlap: a keeps the only slot
        self.assertTrue(summary[b].startswith("diferido"), summary)

    def test_worktrees_at_spec_do_not_start_the_higher_issue_with_one_slot(self):  # T14, A10
        self.write_config(concurrency=1)
        low = self.make_job(stage="build")
        high = self.make_job(13, "Otra tarea", stage="build")
        for jid in (low, high):
            self.spec(jid, "calc.py, tests/test_calc.py")
            (self.root / ".worktrees" / jid).mkdir(parents=True)
            job = self.store.load(jid)
            job["worktree"] = str(self.root / ".worktrees" / jid)
            self.store.save(job)
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, low), (13, high))]
        real = work.run_spine

        def next_cmd(rest):
            if rest[1] == low:
                time.sleep(0.3)   # the slot stays taken while the main thread hands out the rest
                return nxt(WAIT)
            return real(self.root, self.jobs_dir, rest)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        line = f"{high} wait espera a #12: comparte calc.py, tests/test_calc.py."
        self.once(script)
        second = self.once(script)
        self.assertEqual(second.count(line), 1, second)
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("build_claimed_at", json.loads(self.job_bytes(high)))

    def test_worktrees_created_at_spec_do_not_start_the_higher_issue(self):  # T4 (L10)
        # The real flow: Atta creates both worktrees when spec ends, so both jobs reach build
        # with a worktree. The higher issue still waits; no Cortadora runs for it.
        self.write_config(concurrency=2)  # the wait is under test, not the slots
        low = self.make_job(stage="build")
        high = self.make_job(13, "Otra tarea", stage="build")
        for jid in (low, high):
            self.spec(jid, "calc.py, tests/test_calc.py")
            (self.root / ".worktrees" / jid).mkdir(parents=True)
            job = self.store.load(jid)
            job["worktree"] = str(self.root / ".worktrees" / jid)
            self.store.save(job)
        rows = [{"action": "resume", "issue": n, "job": jid, "stage": "build", "reason": "x"}
                for n, jid in ((12, low), (13, high))]
        real = work.run_spine

        def next_cmd(rest):
            if rest[1] == low:
                return nxt(WAIT)
            return real(self.root, self.jobs_dir, rest)

        script = Script(queue=[work.Proc(0, json.dumps(rows), "")], next=[next_cmd])
        line = f"{high} wait espera a #12: comparte calc.py, tests/test_calc.py."
        first = self.once(script)
        self.assertEqual(first.count(line), 1, first)
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn("build_claimed_at", json.loads(self.job_bytes(high)))


class SpineChildIsolationTests(WorkBase):  # U10 S3: Ctrl+C no mata el paso de la espina
    def run_with_popen(self, windows):
        with mock.patch.object(runner, "_is_windows", return_value=windows), \
                mock.patch.object(work.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = ("[]", "")
            popen.return_value.returncode = 0
            proc = work.run_spine(self.root, self.jobs_dir, ["queue", "--json"], 5)
        return proc, popen.call_args.kwargs

    def test_spine_child_gets_its_own_session_on_posix(self):  # S3.1
        proc, kw = self.run_with_popen(False)
        self.assertEqual((proc.code, proc.out), (0, "[]"))
        self.assertIs(kw["start_new_session"], True)
        self.assertNotIn("creationflags", kw)

    def test_spine_child_gets_a_new_process_group_on_windows(self):  # S3.1
        _, kw = self.run_with_popen(True)
        self.assertEqual(kw["creationflags"], 0x200)
        self.assertNotIn("start_new_session", kw)

    def test_timeout_kills_the_whole_child_tree(self):  # S3.2 (timeout)
        proc = mock.Mock(pid=4242, returncode=None)
        proc.communicate.side_effect = [subprocess.TimeoutExpired("x", 1), ("", "")]
        with mock.patch.object(work.subprocess, "Popen", return_value=proc), \
                mock.patch.object(runner, "_kill") as kill:
            got = work._run(["atta", "gate"], self.root, timeout=1)
        kill.assert_called_once_with(proc)
        self.assertIsNone(got.code)
        self.assertIn("no terminó en 1 s", got.err)

    def test_forced_exit_kills_the_inflight_child(self):  # S3.2
        proc = mock.Mock(pid=4242, returncode=None)
        proc.communicate.side_effect = [KeyboardInterrupt(), ("", "")]
        with mock.patch.object(work.subprocess, "Popen", return_value=proc), \
                mock.patch.object(runner, "_kill") as kill:
            with self.assertRaises(KeyboardInterrupt):
                work._run(["atta", "gate"], self.root)
        kill.assert_called_once_with(proc)

    SLEEPER = [sys.executable, "-c", "import time; time.sleep(30)"]

    def test_kill_inflight_during_spawn_window_kills_the_child(self):  # S3.2
        real = subprocess.Popen
        spawned = []

        def slow_popen(*a, **kw):
            proc = real(*a, **kw)
            if a and a[0] == self.SLEEPER:  # on Windows the kill itself spawns taskkill
                spawned.append(proc)
                time.sleep(0.6)  # spawned, not yet registered
            return proc

        result = []
        with mock.patch.object(work.subprocess, "Popen", side_effect=slow_popen):
            t = threading.Thread(target=lambda: result.append(
                work._run(self.SLEEPER, self.root, timeout=20)))
            t.start()
            while not spawned:
                time.sleep(0.02)
            work.kill_inflight()
            t.join(15)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(spawned), 1)
        self.assertIsNotNone(spawned[0].poll())
        self.assertNotEqual(result[0].code, 0)
        self.assertEqual(work._INFLIGHT, set())

    def test_run_after_kill_inflight_does_not_spawn(self):  # S3.2
        work.kill_inflight()
        with mock.patch.object(work.subprocess, "Popen") as popen:
            got = work._run(["atta", "gate"], self.root)
        popen.assert_not_called()
        self.assertIsNone(got.code)
        self.assertIn("se está deteniendo", got.err)

    @unittest.skipIf(os.name == "nt", "POSIX sessions")
    def test_kill_inflight_stops_children_of_every_thread(self):  # S3.2
        procs, lock = [], threading.Lock()
        real = subprocess.Popen

        def tracking(*a, **kw):
            p = real(*a, **kw)
            with lock:
                procs.append(p)
            return p

        with mock.patch.object(work.subprocess, "Popen", side_effect=tracking):
            threads = [threading.Thread(target=work._run, args=(self.SLEEPER, self.root, None, 30))
                       for _ in range(4)]
            for t in threads:
                t.start()
            deadline = time.time() + 10
            while time.time() < deadline and len(work._INFLIGHT) < 4:
                time.sleep(0.02)
            self.assertEqual(len(work._INFLIGHT), 4)
            work.kill_inflight()
            for t in threads:
                t.join(15)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertTrue(all(p.poll() is not None for p in procs))
        self.assertEqual(work._INFLIGHT, set())

    @unittest.skipIf(os.name == "nt", "POSIX sessions")
    def test_timeout_kills_a_grandchild(self):  # S3.2 (timeout)
        pidfile = Path(self.tmp) / "gc.pid"
        code = ("import subprocess,sys,time;"
                "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
                f"open({str(pidfile)!r},'w').write(str(p.pid));time.sleep(30)")
        got = work._run([sys.executable, "-c", code], self.root, timeout=2)
        self.assertIsNone(got.code)
        pid = int(pidfile.read_text())
        deadline = time.time() + 5
        alive = True
        while alive and time.time() < deadline:
            try:
                os.kill(pid, 0)
                time.sleep(0.1)
            except ProcessLookupError:
                alive = False
        self.assertFalse(alive, "grandchild survived the timeout")


class NotifyTests(WorkBase):
    """U11 S5: without a live supervisor the conductor announces waiting jobs, once per pass."""

    def run_once(self, alive):
        calls = []
        patches = [
            mock.patch.object(work, "_notify_pass", REAL_NOTIFY_PASS),
            mock.patch("atta.spine.supervisor.read_status",
                       lambda *a, **k: (alive, {"pid": 1}, "")),
            mock.patch("atta.spine.notify.notify_project",
                       lambda *a, **k: calls.append((a, k)) or []),
        ]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            self.once(Script())
        return calls

    def test_conductor_notifies_once_per_pass_without_a_supervisor(self):
        (self.root / "atta").mkdir(exist_ok=True)
        calls = self.run_once(alive=False)
        self.assertEqual(len(calls), 1)
        args, kw = calls[0]
        self.assertEqual(Path(args[0]), self.jobs_dir)
        self.assertEqual(args[1], self.root.name)
        self.assertEqual(kw["settings"]["remind_hours"], 4)
        self.assertEqual(kw["board_port"], 8765)

    def test_conductor_does_not_notify_with_a_live_supervisor(self):
        self.assertEqual(self.run_once(alive=True), [])

    def test_a_notify_failure_is_logged_and_does_not_stop_the_conductor(self):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(work, "_notify_pass", REAL_NOTIFY_PASS))
            stack.enter_context(mock.patch("atta.spine.supervisor.read_status",
                                           lambda *a, **k: (False, None, "")))
            stack.enter_context(mock.patch("atta.spine.notify.notify_project",
                                           mock.Mock(side_effect=RuntimeError("SECRET-URL"))))
            self.once(Script())
        log = self.log_text()
        self.assertIn("no pude avisar (RuntimeError)", log)
        self.assertNotIn("SECRET-URL", log)

    def test_a_paused_conductor_does_not_notify(self):
        wd = self.jobs_dir / ".work"
        wd.mkdir(parents=True)
        (wd / work.PAUSE_FILE).write_text("", encoding="utf-8")
        self.assertEqual(self.run_once(alive=False), [])


if __name__ == "__main__":
    unittest.main()
