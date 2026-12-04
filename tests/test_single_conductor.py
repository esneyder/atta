"""U9 (S2): every command that creates or modifies a job refuses beside a running `atta work`
conductor, exactly like `atta queue` / `atta start`; read-only commands, the conductor's own
children, a paused conductor and `atta guard` do not."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

import support  # noqa: F401
from support import TempDirMixin
from atta.spine import cli, runner, store, work
from atta.spine.lock import job_lock

MESSAGE = ("Hay un conductor `atta work` en marcha en este checkout (pid 4242, desde "
           "2025-01-01T12:00:00Z): no corras /atta run a la vez. Páusalo con `atta work "
           "--pause` o detenlo.\n")
HOLDER = {"pid": 4242, "host": "mi-equipo", "since": "2025-01-01T12:00:00Z"}
JOB_COMMANDS = (
    ("create", "7", "--title", "Algo"), ("advance", "J", "build"), ("route", "J"),
    ("gate", "J", "--worktree", "x", "--base", "origin/develop"), ("next", "J"),
    ("save-artifact", "J", "intake", "--from-reply", "r.md"), ("model-failed", "J", "--agent", "constructora",
                                         "--reason", "quota"),
    ("feedback", "J", "hola"), ("refresh", "J"), ("worktree", "J"), ("publish", "J"),
    ("comment", "J", "--role", "x", "--file", "f.md"), ("label", "J", "add", "x"), ("handoff", "J"),
    ("merge", "J"), ("queue",), ("start", "7"), ("reopen", "7"), ("memory", "harvest", "J"),
)


class SingleConductorTests(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "root"
        (self.root / "atta").mkdir(parents=True)
        (self.root / "atta" / "config.json").write_text("{}\n", encoding="utf-8")
        self.jobs_dir = self.root / "atta" / "jobs"
        self.store = store.JobStore(self.jobs_dir)
        self.job = self.store.create(7, "Algo", None, cli.project.load_config(self.root))["id"]

    def conductor(self, **status):
        wd = self.jobs_dir / ".work"
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "holder.json").write_text(json.dumps(HOLDER), encoding="utf-8")
        if status:
            (wd / "status.json").write_text(json.dumps(status), encoding="utf-8")
        return job_lock(wd, timeout=0)

    def atta(self, *argv):
        argv = [self.job if a == "J" else a for a in argv]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(self.jobs_dir), *argv])
        return code, out.getvalue(), err.getvalue()

    def snapshot(self):
        return sorted((str(p.relative_to(self.jobs_dir)), p.read_bytes())
                      for p in self.jobs_dir.rglob("*") if p.is_file() and ".work" not in p.parts)

    def test_every_job_command_is_refused_and_changes_nothing(self):
        for argv in JOB_COMMANDS:
            with self.subTest(argv=argv), self.conductor():
                before = self.snapshot()
                self.assertEqual(self.atta(*argv), (2, "", MESSAGE))
                self.assertEqual(self.snapshot(), before)

    def test_queue_plan_is_read_only_and_passes_but_plain_queue_is_refused(self):
        with self.conductor():
            for argv in (("queue", "--plan"), ("queue", "--plan", "--json")):
                with self.subTest(argv=argv), mock.patch(
                        "atta.spine.flow.github.list_issues", return_value=[]):
                    before = self.snapshot()
                    code, out, err = self.atta(*argv)
                    self.assertEqual((code, err), (0, ""))
                    self.assertNotEqual(out, "")
                    self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.atta("queue"), (2, "", MESSAGE))
            self.assertEqual(self.atta("queue", "--json"), (2, "", MESSAGE))

    def test_next_is_refused_with_the_exact_message(self):
        with self.conductor():
            self.assertEqual(self.atta("next", "J"), (2, "", MESSAGE))

    def test_the_conductors_own_children_pass(self):
        with self.conductor(), mock.patch.dict(os.environ, {"ATTA_CONDUCTOR": "4242"}):
            code, _, err = self.atta("next", "J")
            self.assertNotEqual(err, MESSAGE)
            code, out, err = self.atta("advance", "J", "intake")
            self.assertNotIn("conductor", err)

    def test_another_conductors_variable_does_not_pass(self):
        with self.conductor(), mock.patch.dict(os.environ, {"ATTA_CONDUCTOR": "1"}):
            self.assertEqual(self.atta("next", "J"), (2, "", MESSAGE))

    def test_a_paused_conductor_between_passes_lets_commands_through(self):
        with self.conductor(running=True, pass_active=False):
            (self.jobs_dir / ".work" / "paused").write_text("", encoding="utf-8")
            self.assertNotEqual(self.atta("next", "J")[2], MESSAGE)

    def test_a_paused_conductor_with_a_pass_in_flight_still_refuses(self):
        with self.conductor(running=True, pass_active=True):
            (self.jobs_dir / ".work" / "paused").write_text("", encoding="utf-8")
            self.assertEqual(self.atta("next", "J"), (2, "", MESSAGE))

    def test_read_only_commands_and_guard_are_not_refused(self):
        for argv in (("status",), ("summary",), ("doctor",), ("baseline",), ("memory",),
                     ("settings",), ("models",), ("check-push", "atta/x"),
                     ("check-pr-base", "develop"), ("work", "--status")):
            with self.subTest(argv=argv), self.conductor():
                self.assertNotEqual(self.atta(*argv)[2], MESSAGE)
        with self.conductor(), mock.patch("sys.stdin", io.StringIO("{}")):
            self.assertNotEqual(self.atta("guard")[2], MESSAGE)

    def test_agents_launched_by_the_conductor_carry_its_pid(self):
        seen = {}

        class Boom(Exception):
            pass

        def popen(argv, **kw):
            seen.update(kw.get("env") or {})
            raise Boom

        with mock.patch.object(runner.subprocess, "Popen", side_effect=popen):
            with self.assertRaises(Boom):
                runner.run_agent(self.root, "constructora", "sonnet", "hola", 5)
        self.assertEqual(seen.get(work.CONDUCTOR_ENV), str(os.getpid()))

    def test_without_a_conductor_nothing_changes(self):
        self.assertNotEqual(self.atta("next", "J")[2], MESSAGE)


if __name__ == "__main__":
    unittest.main()
