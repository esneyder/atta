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
from atta.spine import cli, feedback, machine, runner, store, work
from atta.spine.lock import job_lock

MESSAGE = ("Hay un conductor `atta work` en marcha en este checkout (pid 4242, desde "
           "2025-01-01T12:00:00Z): no corras /atta run a la vez. Páusalo con `atta work "
           "--pause` o detenlo.\n")
DRIVEN = ("El conductor `atta work` (pid 4242, desde 2025-01-01T12:00:00Z) está llevando el job {job} "
          "(etapa {stage}): no lo muevas a la vez. Si te espera, pasará a needs-human y entonces lo "
          "respondes con `atta feedback` o desde el tablero («Responder»); para moverlo ya, pausa con "
          "`atta work --pause`, espera a que termine la vuelta en curso y repite el comando.\n")
PASS_IN_FLIGHT = ("El conductor `atta work` (pid 4242, desde 2025-01-01T12:00:00Z) está en pausa pero "
                  "termina una vuelta en curso: espera a que termine (`atta work --status`) y repite "
                  "el comando, o detenlo.\n")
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
                expected = (DRIVEN.format(job=self.job, stage="intake")
                            if argv[0] in ("feedback", "advance") else MESSAGE)
                self.assertEqual(self.atta(*argv), (2, "", expected))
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
            self.assertEqual(self.atta("next", "J"), (2, "", PASS_IN_FLIGHT))
            self.assertEqual(self.atta("queue"), (2, "", PASS_IN_FLIGHT))
            self.assertEqual(self.atta("feedback", "J", "hola"), (2, "", PASS_IN_FLIGHT))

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

    # ---- T2 (S4): answering a job that waits on a person, beside the conductor
    def at_stage(self, stage):
        job = self.store.load(self.job)
        job["stage"] = stage
        self.store.save(job)

    def stage(self):
        return self.store.load(self.job)["stage"]

    def pause(self):
        (self.jobs_dir / ".work" / "paused").write_text("", encoding="utf-8")

    def test_feedback_on_needs_human_works_beside_a_running_conductor(self):
        self.at_stage("needs-human")
        with self.conductor(running=True, pass_active=True):
            code, out, err = self.atta("feedback", "J", "usa la opción B")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("feedback-1.md", out)
        self.assertEqual(self.stage(), "build")
        self.assertEqual((self.jobs_dir / self.job / "feedback-1.md").read_text(encoding="utf-8"),
                         "usa la opción B")

    def test_advance_on_needs_human_works_beside_a_running_conductor(self):
        self.at_stage("needs-human")
        with self.conductor(running=True, pass_active=True):
            code, _, err = self.atta("advance", "J", "rejected")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.stage(), "rejected")

    def test_advance_on_needs_info_works_and_feedback_gets_its_own_refusal(self):
        self.at_stage("needs-info")
        with self.conductor(running=True, pass_active=True):
            code, _, err = self.atta("feedback", "J", "hola")
            self.assertEqual(code, 2)
            self.assertNotIn("conductor", err)
            self.assertEqual(self.stage(), "needs-info")
            self.assertEqual(self.atta("advance", "J", "intake")[0], 0)
        self.assertEqual(self.stage(), "intake")

    def test_label_and_comment_pass_only_for_jobs_waiting_on_a_person(self):
        self.at_stage("needs-human")
        with self.conductor(running=True), mock.patch("atta.spine.flow.github.edit_label"), \
                mock.patch("atta.spine.flow.github.comment"):
            (self.root / "f.md").write_text("hola", encoding="utf-8")
            self.assertEqual(self.atta("label", "J", "remove", "x")[:2], (0, "Label x quitada del issue #7.\n"))
            code, out, err = self.atta("comment", "J", "--role", "guia", "--file",
                                       str(self.root / "f.md"))
            self.assertEqual((code, err), (0, ""), out)
            self.assertEqual(self.atta("handoff", "J"), (2, "", MESSAGE))
            self.assertEqual(self.atta("next", "J"), (2, "", MESSAGE))
            self.at_stage("build")
            self.assertEqual(self.atta("label", "J", "remove", "x"), (2, "", MESSAGE))

    def test_refresh_passes_on_needs_info_only(self):
        self.at_stage("needs-human")
        with self.conductor(running=True):
            self.assertEqual(self.atta("refresh", "J"), (2, "", MESSAGE))
        self.at_stage("needs-info")
        with self.conductor(running=True), mock.patch(
                "atta.spine.flow.github.view_issue", side_effect=RuntimeError("llegó a gh")):
            with self.assertRaises(RuntimeError):
                self.atta("refresh", "J")

    def test_driven_stages_still_refuse_feedback_and_advance_and_change_nothing(self):
        for stage in ("intake", "spec", "build", "gate", "review", "awaiting-merge"):
            self.at_stage(stage)
            for argv in (("feedback", "J", "hola"), ("advance", "J", "needs-human")):
                with self.subTest(stage=stage, argv=argv), self.conductor(running=True):
                    before = self.snapshot()
                    self.assertEqual(self.atta(*argv), (2, "", DRIVEN.format(job=self.job, stage=stage)))
                    self.assertEqual(self.snapshot(), before)

    def test_paused_between_passes_lets_feedback_through_on_any_stage(self):
        self.at_stage("build")
        with self.conductor(running=True, pass_active=False):
            self.pause()
            self.assertEqual(self.atta("advance", "J", "needs-human")[0], 0)
        self.assertEqual(self.stage(), "needs-human")

    def test_paused_with_a_pass_in_flight_refuses_with_the_pass_message(self):
        for stage in ("build", "intake"):
            self.at_stage(stage)
            with self.conductor(running=True, pass_active=True):
                self.pause()
                before = self.snapshot()
                self.assertEqual(self.atta("advance", "J", "needs-human"), (2, "", PASS_IN_FLIGHT))
                self.assertEqual(self.snapshot(), before)
            (self.jobs_dir / ".work" / "paused").unlink()

    def test_a_job_held_by_another_process_fails_cleanly_without_a_partial_write(self):
        self.at_stage("needs-human")
        before = self.snapshot()
        with self.conductor(running=True), job_lock(self.jobs_dir / self.job, timeout=0), \
                mock.patch.object(job_lock.__wrapped__, "__defaults__", (0.2, 0.05)):
            code, out, err = self.atta("feedback", "J", "hola")
            code2, _, err2 = self.atta("advance", "J", "build")
        self.assertEqual((code, code2), (2, 2))
        self.assertIn("ocupado por otro proceso", err + err2)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.stage(), "needs-human")

    def test_the_lock_is_free_again_after_answering(self):
        self.at_stage("needs-human")
        with self.conductor(running=True):
            self.assertEqual(self.atta("feedback", "J", "hola")[0], 0)
            with job_lock(self.jobs_dir / self.job, timeout=0):
                pass

    # ---- T2 verification fixes: the stage the caller saw must still hold under the lock
    def test_stale_config_retry_does_not_skip_the_feedback(self):
        self.at_stage("needs-human")
        with self.conductor(running=True, pass_active=True):
            self.assertEqual(self.atta("feedback", "J", "usa B")[0], 0)  # user moved it to build
            with mock.patch.dict(os.environ, {"ATTA_CONDUCTOR": "4242"}):  # the conductor's child
                code, _, err = self.atta("advance", "J", "gate", "--from", "needs-human")
        self.assertEqual(code, 2)
        self.assertIn(f"El job {self.job} ya no está en needs-human (ahora: build)", err)
        self.assertEqual(self.stage(), "build")

    def test_advance_from_matching_stage_still_works(self):
        self.at_stage("needs-human")
        self.assertEqual(self.atta("advance", "J", "rejected", "--from", "needs-human")[0], 0)
        self.assertEqual(self.stage(), "rejected")

    def test_advance_does_not_land_on_a_moved_job_and_spends_no_round(self):
        self.at_stage("review")
        real = cli.branches.assert_round_budget

        def moved(job, counter, cfg):
            machine.advance(self.store, self.job, "needs-human")  # the conductor got there first
            return real(job, counter, cfg)

        with mock.patch.object(cli.branches, "assert_round_budget", moved):
            code, _, err = self.atta("advance", "J", "build")
        self.assertEqual(code, 2)
        self.assertIn("ya no está en review (ahora: needs-human)", err)
        job = self.store.load(self.job)
        self.assertEqual((job["stage"], job["gate_rounds"], job["review_rounds"],
                          job["total_rounds"]), ("needs-human", 0, 0, 0))

    def test_machine_advance_expect_from_refuses_a_moved_job(self):
        self.at_stage("review")
        with self.assertRaises(machine.Refused) as ctx:
            machine.advance(self.store, self.job, "build", expect_from="gate")
        self.assertEqual(str(ctx.exception), f"El job {self.job} ya no está en gate (ahora: "
                                             "review): no lo muevo.")
        self.assertEqual(self.store.load(self.job)["total_rounds"], 0)

    def test_feedback_after_a_stale_check_is_refused_and_leaves_no_file(self):
        self.at_stage("needs-human")
        real = machine.advance

        def late(store_, jid, to, **kw):
            self.at_stage("gate")  # moved between the check and the advance
            return real(store_, jid, to, **kw)

        with mock.patch.object(feedback.machine, "advance", late):
            code, _, err = self.atta("feedback", "J", "hola")
        self.assertEqual(code, 2)
        self.assertIn("ya no está en needs-human (ahora: gate)", err)
        self.assertEqual(self.stage(), "gate")
        self.assertEqual(list((self.jobs_dir / self.job).glob("feedback-*.md")), [])

    def test_feedback_after_an_operator_comment_was_applied_is_applied_once(self):
        self.at_stage("needs-human")
        c = {"id": "IC_1", "body": "del operador"}
        feedback.submit_comment(self.store, self.job, c)
        with self.assertRaises(feedback.NotWaiting):
            feedback.submit_comment(self.store, self.job, c)
        code, _, err = self.atta("feedback", "J", "tarde")
        self.assertEqual(code, 2)
        files = sorted(p.name for p in (self.jobs_dir / self.job).glob("feedback-*.md"))
        self.assertEqual(files, ["feedback-1.md"])
        self.assertEqual(feedback.consumed_comments(self.jobs_dir / self.job), ["IC_1"])

    # ---- T2 A2: terminal and unknown jobs show the command's own error beside a conductor
    def test_terminal_and_unknown_jobs_get_their_own_error_beside_a_conductor(self):
        self.at_stage("merged")
        with self.conductor(running=True, pass_active=True):
            for argv in (("feedback", "J", "hola"), ("advance", "J", "build")):
                code, _, err = self.atta(*argv)
                self.assertEqual(code, 2)
                self.assertNotIn("conductor", err)
                self.assertNotIn("Páusalo", err)
            for argv in (("feedback", "nope", "hola"), ("advance", "nope", "build")):
                code, _, err = self.atta(*argv)
                self.assertEqual(code, 2)
                self.assertNotIn("conductor", err)
                self.assertNotIn("Páusalo", err)

    def test_without_a_conductor_nothing_changes(self):
        self.assertNotEqual(self.atta("next", "J")[2], MESSAGE)


if __name__ == "__main__":
    unittest.main()
