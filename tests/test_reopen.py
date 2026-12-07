"""`atta reopen <issue>` (T3, S6): archive a rejected job and create a fresh one like `start`."""

import contextlib
import io
import json
import unittest

import support  # noqa: F401
from test_flow import BRANCH, JID, FlowBase, git

from atta.spine import cli, config, machine
from atta.spine.events import read_events


class ReopenBase(FlowBase):
    def set_issue(self, **fields):
        st = self.state()
        st["issues"]["12"].update(fields)
        self.write_state(st)

    def rejected(self):
        self.ok("start", "12")
        (self.store.job_dir(JID) / "intake.md").write_text("viejo hallazgo\n", encoding="utf-8")
        machine.advance(self.store, JID, "rejected")

    def archives(self):
        root = self.jobs_dir / ".archive"
        return sorted(root.iterdir()) if root.is_dir() else []

    def snapshot(self):
        return sorted((str(p.relative_to(self.jobs_dir)), p.read_bytes())
                      for p in self.jobs_dir.rglob("*") if p.is_file())

    def assert_refused(self, message, *argv):
        before = self.snapshot()
        code, out, err = self.run_cmd(*(argv or ("reopen", "12")))
        self.assertEqual((code, out, err), (2, "", message))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.archives(), [])


class ReopenTests(ReopenBase):
    def test_rejected_job_is_archived_intact_and_a_new_one_is_created_from_the_issue(self):
        self.rejected()
        old = {p.name: p.read_bytes() for p in self.store.job_dir(JID).iterdir() if p.is_file()}
        self.set_issue(body="Cuerpo EDITADO tras el rechazo")
        out = self.ok("reopen", "12")
        (archive,) = self.archives()
        self.assertTrue(archive.name.startswith(f"{JID}-"), archive.name)
        self.assertEqual(out, f"Reabrí #12: archivé el job anterior en {archive} y creé {JID}.\n")
        kept = {p.name: p.read_bytes() for p in archive.iterdir()
                if p.is_file() and p.name != "events.jsonl"}
        self.assertEqual({k: v for k, v in old.items() if k != "events.jsonl"}, kept)
        self.assertEqual(json.loads(kept["job.json"])["stage"], "rejected")
        self.assertEqual(self.store.list_ids(), [JID])
        self.assertEqual(self.job()["stage"], "intake")
        text = (self.store.job_dir(JID) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("> Cuerpo EDITADO tras el rechazo", text)
        self.assertFalse((self.store.job_dir(JID) / "intake.md").exists())

    def test_events_are_recorded_in_the_archived_job_and_in_the_new_one(self):
        self.rejected()
        self.ok("reopen", "12")
        (archive,) = self.archives()
        old_events = read_events(archive)
        self.assertEqual(old_events[-1]["event"], "reopened")
        self.assertEqual((old_events[-1]["job"], old_events[-1]["to_job"]), (JID, JID))
        self.assertEqual(old_events[-2]["to"], "rejected")  # the history is kept
        (event,) = [e for e in read_events(self.store.job_dir(JID)) if "event" in e
                    and e["event"] == "reopened_from"]
        self.assertEqual((event["job"], event["from_job"], event["archive"]),
                         (JID, JID, str(archive)))

    def test_old_branch_and_worktree_are_kept_and_the_new_job_gets_a_free_id(self):
        self.ok("start", "12")
        self.ok("worktree", JID)
        self.set_job(stage="rejected")
        before = git(self.root, "rev-parse", BRANCH)
        out = self.ok("reopen", "12")
        new = f"{JID}-r2"
        self.assertTrue(out.endswith(f"y creé {new}.\n"), out)
        self.assertEqual(self.store.list_ids(), [new])
        self.assertEqual(self.job(new)["branch"], f"atta/{new}")
        self.assertTrue(self.wt().is_dir())
        self.assertEqual(git(self.root, "rev-parse", BRANCH), before)
        self.ok("worktree", new)  # no collision with the old branch or worktree
        self.assertTrue((self.root / ".worktrees" / new).is_dir())
        self.assertFalse(any("--delete" in c or "-D" in c or "remove" in c
                             for c in self.git_calls))
        author = ["issue", "edit", "12", "--add-label", "by:@autora"]  # from each start
        self.assertEqual([c for c in self.gh_calls() if c[:2] not in (["issue", "view"],
                                                                      ["api", "user"])],
                         [author, author])

    def test_archive_is_ignored_by_list_queue_and_the_job_loader(self):
        self.rejected()
        self.ok("reopen", "12")
        self.assertEqual(self.store.list_ids(), [JID])
        rows = json.loads(self.ok("queue", "--json"))
        self.assertEqual([(r["issue"], r["action"]) for r in rows], [(12, "resume")])
        (archive,) = self.archives()
        self.assertTrue((archive / "job.json").is_file())

    def test_reopen_twice_keeps_both_archives(self):
        self.rejected()
        self.ok("reopen", "12")
        self.set_job(stage="rejected")
        self.ok("reopen", "12")
        self.assertEqual(len(self.archives()), 2)
        self.assertEqual(self.store.list_ids(), [JID])

    def test_failure_creating_the_new_job_puts_the_archive_back(self):
        self.rejected()
        before = self.snapshot()
        from unittest import mock
        with mock.patch("atta.spine.flow.issue.write_issue_md", side_effect=OSError("disco")):
            with self.assertRaises(OSError):
                self.run_cmd("reopen", "12")
        self.assertEqual(self.archives(), [])
        self.assertEqual(self.snapshot(), before)


class ReopenDataSafetyTests(ReopenBase):
    def test_archive_keeps_nested_and_binary_files_byte_identical(self):
        self.rejected()
        jd = self.store.job_dir(JID)
        (jd / "sub" / "deep").mkdir(parents=True)
        (jd / "sub" / "deep" / "n.txt").write_bytes(b"anidado\n")
        blob = bytes(range(256)) * 4
        (jd / "datos.bin").write_bytes(blob)
        self.ok("reopen", "12")
        (archive,) = self.archives()
        self.assertEqual((archive / "sub" / "deep" / "n.txt").read_bytes(), b"anidado\n")
        self.assertEqual((archive / "datos.bin").read_bytes(), blob)

    def test_dependent_sees_the_reopened_job(self):
        self.rejected()
        self.ok("reopen", "12")
        self.assertEqual(self.job()["issue"], 12)
        self.assertEqual(self.job()["stage"], "intake")
        rows = json.loads(self.ok("queue", "--json"))
        self.assertEqual([(r["issue"], r["action"]) for r in rows], [(12, "resume")])

    def test_second_reopen_gets_r3_and_keeps_every_ref(self):
        self.ok("start", "12")
        self.ok("worktree", JID)
        self.set_job(stage="rejected")
        self.ok("reopen", "12")
        r2 = f"{JID}-r2"
        self.ok("worktree", r2)
        self.set_job(r2, stage="rejected")
        out = self.ok("reopen", "12")
        r3 = f"{JID}-r3"
        self.assertTrue(out.endswith(f"y creé {r3}.\n"), out)
        self.assertEqual(self.store.list_ids(), [r3])
        for jid in (JID, r2):
            git(self.root, "rev-parse", "--verify", f"atta/{jid}")
            self.assertTrue((self.root / ".worktrees" / jid).is_dir())
        self.assertEqual(len(self.archives()), 2)

    def test_retitled_issue_gets_the_new_slug(self):
        self.rejected()
        self.set_issue(title="Un titulo completamente distinto")
        self.ok("reopen", "12")
        (new,) = self.store.list_ids()
        self.assertNotEqual(new, JID)
        self.assertIn("titulo-completamente-distinto", new)

    def test_stray_folder_at_r2_is_never_reused_or_deleted(self):
        self.ok("start", "12")
        self.ok("worktree", JID)
        self.set_job(stage="rejected")
        stray = self.jobs_dir / f"{JID}-r2"
        stray.mkdir()
        (stray / "notas.md").write_text("mías\n", encoding="utf-8")
        out = self.ok("reopen", "12")
        self.assertTrue(out.endswith(f"y creé {JID}-r3.\n"), out)
        self.assertEqual((stray / "notas.md").read_text(encoding="utf-8"), "mías\n")
        self.assertEqual(sorted(p.name for p in stray.iterdir()), ["notas.md"])

    def test_stray_folder_survives_a_failed_reopen(self):
        self.ok("start", "12")
        self.ok("worktree", JID)
        self.set_job(stage="rejected")
        stray = self.jobs_dir / f"{JID}-r2"
        stray.mkdir()
        (stray / "notas.md").write_text("mías\n", encoding="utf-8")
        from unittest import mock
        with mock.patch("atta.spine.flow.issue.write_issue_md", side_effect=OSError("disco")):
            with self.assertRaises(OSError):
                self.run_cmd("reopen", "12")
        self.assertEqual((stray / "notas.md").read_text(encoding="utf-8"), "mías\n")
        self.assertEqual(self.job()["stage"], "rejected")

    def test_branch_only_on_origin_makes_the_id_taken(self):
        self.rejected()  # no worktree, no PR: only the remote has atta/<id>
        git(self.root, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}")
        git(self.root, "update-ref", "-d", f"refs/remotes/origin/{BRANCH}")
        out = self.ok("reopen", "12")
        self.assertTrue(out.endswith(f"y creé {JID}-r2.\n"), out)
        self.assertIn(["ls-remote", "--heads", "origin", BRANCH], self.git_calls)

    def test_ls_remote_failure_falls_back_to_the_local_checks(self):
        self.rejected()
        git(self.root, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        out = self.ok("reopen", "12")
        self.assertTrue(out.endswith(f"y creé {JID}.\n"), out)


class ReopenRefusalTests(ReopenBase):
    def test_issue_closed(self):
        self.rejected()
        self.set_issue(state="CLOSED")
        self.assert_refused("El issue #12 está cerrado.\n")

    def test_issue_without_queue_label(self):
        self.rejected()
        self.set_issue(labels=[{"name": "bug"}])
        self.assert_refused("El issue #12 no tiene la label atta: Atta solo toma issues de la "
                            "cola.\n")

    def test_issue_with_waiting_label(self):
        self.rejected()
        self.set_issue(labels=[{"name": "atta"}, {"name": "atta:needs-human"}])
        self.assert_refused("El issue #12 tiene la label atta:needs-human: espera a una "
                            "persona; quítala para empezar.\n")

    def test_blocked_by_dependency(self):
        self.rejected()
        self.set_issue(body="Depende de #5")
        self.assert_refused("#12 depende de #5, que todavía no está mergeado: no lo arranco.\n")

    def test_no_free_slot(self):
        self.rejected()
        for n in (1, 2):
            jid = self.store.create(n, f"Tarea {n}", None, self.cfg)["id"]
            machine.advance(self.store, jid, "spec")
        cfg = config.with_defaults({"concurrency": 2})
        before = self.snapshot()
        code, out, err = self.run_cmd("reopen", "12", cfg=cfg)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "El issue #12 espera: sin cupo (2 de 2 jobs corriendo).\n")
        self.assertEqual((self.snapshot(), self.archives()), (before, []))

    def test_merged_job_is_never_reopened(self):
        self.ok("start", "12")
        self.set_job(stage="merged")
        self.assert_refused(f"El job {JID} del issue #12 ya está mergeado: no se reabre.\n")

    def test_other_stages_are_refused_with_the_right_command(self):
        self.ok("start", "12")
        self.set_job(stage="needs-human")
        self.assert_refused(
            f"El job {JID} del issue #12 está en needs-human, no rechazado: `atta reopen` solo "
            "reabre jobs rechazados. Para responderle usa `atta feedback` o `atta advance`.\n")
        self.set_job(stage="build")
        self.assert_refused(
            f"El job {JID} del issue #12 está en build, no rechazado: `atta reopen` solo "
            "reabre jobs rechazados. Para responderle usa `atta feedback` o `atta advance`.\n")

    def test_issue_without_job(self):
        self.assert_refused("El issue #12 no tiene ningún job: usa `atta start 12`.\n")

    def test_reopen_is_wired_in_the_cli_and_refuses_beside_a_conductor(self):
        self.assertIn("reopen", cli.JOB_COMMANDS)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.build_parser().parse_args(["reopen", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("atta reopen", out.getvalue())


class StartPreservedTests(ReopenBase):
    def test_start_still_refuses_an_issue_whose_job_was_rejected(self):
        self.rejected()
        before = self.snapshot()
        code, out, err = self.run_cmd("start", "12")
        self.assertEqual((code, out, err), (2, "", f"El issue #12 ya tiene el job {JID}.\n"))
        self.assertEqual((self.snapshot(), self.archives()), (before, []))

    def test_start_still_creates_the_job(self):
        self.assertEqual(self.ok("start", "12"), f"{JID}\n")
        self.assertEqual(self.job()["stage"], "intake")


if __name__ == "__main__":
    unittest.main()
