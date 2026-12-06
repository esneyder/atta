"""M2 J3 (PLAN §6.4.1): a job that reaches needs-human or rejected gets its journal copied to
atta/journal/ and published as ONE marked, updatable comment on its issue (once per episode)."""

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from test_github import FakeGhMixin

from atta.spine import board, cli, config, flow, github, journal, machine, store

JID = "12-agregar-exportacion-a-csv"
SECRET = "SECRETO-DE-LOGS-123"


class Base(FakeGhMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        self.jobs_dir = self.root / "atta" / "jobs"
        self.jobs_dir.mkdir(parents=True)
        self.cfg = config.with_defaults({})
        self.store = store.JobStore(self.jobs_dir, project_root=self.root)
        self.store.create(12, "Agregar exportación a CSV", "https://github.com/o/r/issues/12",
                          self.cfg, job_id=JID)
        d = self.jobs_dir / JID
        (d / "issue.md").write_text(
            "## Título\n> Agregar exportación a CSV\n\n## Cuerpo\n> Quiero exportar.\n",
            encoding="utf-8")
        (d / "checks.log").write_text(SECRET, encoding="utf-8")
        st = self.state()
        st["issues"] = {"12": {"number": 12, "title": "t", "state": "OPEN", "body": "Quiero exportar.",
                               "author": {"login": "autora"}, "comments": [],
                               "labels": [{"name": self.cfg["labels"]["queue"]}]}}
        self.write_state(st)

    def to(self, *stages, jobs=None):
        for stage in stages:
            machine.advance(jobs or self.store, JID, stage)

    def comments(self):
        return self.state().get("comments", [])

    def calls(self, sub):
        return [a for a in self.gh_calls() if " ".join(a[:2]) == sub]

    def artifact(self):
        return json.loads((self.jobs_dir / JID / journal.COMMENT_FILE).read_text("utf-8"))

    def events(self):
        return [json.loads(x) for x in
                (self.jobs_dir / JID / "events.jsonl").read_text("utf-8").splitlines()]


class PostedTests(Base):
    def test_comment_posted_on_needs_human(self):
        self.to("spec", "build", "needs-human")
        found = self.comments()
        self.assertEqual(len(found), 1)
        c = found[0]
        self.assertEqual((c["on"], c["number"]), ("issue", "12"))
        self.assertTrue(c["body"].startswith(github.MARKER))
        self.assertIn(f"atta:journal job={JID} ", c["body"])
        self.assertIn("Agregar exportación a CSV", c["body"])
        self.assertIn("> Quiero exportar.", c["body"])
        self.assertIn("Estado: needs-human", c["body"])

    def test_comment_posted_on_rejected_from_intake(self):
        self.to("rejected")
        found = self.comments()
        self.assertEqual(len(found), 1)
        self.assertIn("Estado: rejected", found[0]["body"])

    def test_comment_never_carries_logs_or_check_output(self):
        self.to("spec", "build", "needs-human")
        self.assertNotIn(SECRET, self.comments()[0]["body"])

    def test_nothing_posted_for_other_transitions_or_merged(self):
        self.to("spec", "build", "gate", "review", "approve", "merging", "merged")
        self.assertEqual(self.comments(), [])
        self.assertEqual(self.gh_calls(), [])
        self.assertFalse((self.root / "atta" / "journal").exists())

    def test_local_copy_written_in_journal_dir_outside_job_folder(self):
        self.to("spec", "build", "needs-human")
        copy = self.root / "atta" / "journal" / f"{JID}.md"
        self.assertEqual(copy.read_text("utf-8"), journal.render(self.jobs_dir / JID, self.root))
        self.assertNotIn(f"{JID}.md", [p.name for p in (self.jobs_dir / JID).iterdir()])

    def test_no_project_root_means_no_hook(self):
        plain = store.JobStore(self.jobs_dir)
        self.to("spec", "build", "needs-human", jobs=plain)
        self.assertEqual(self.gh_calls(), [])
        self.assertFalse((self.root / "atta" / "journal").exists())

    def test_setting_off_skips_comment_but_keeps_local_copy(self):
        (self.root / "atta" / "config.json").write_text('{"journal_comment": false}',
                                                         encoding="utf-8")
        self.to("spec", "build", "needs-human")
        self.assertEqual(self.gh_calls(), [])
        self.assertTrue((self.root / "atta" / "journal" / f"{JID}.md").is_file())


class RegressionTests(Base):
    def test_single_project_board_http_reject_edits_the_comment(self):  # S5
        import http.client
        import threading
        self.to("spec", "build", "needs-human")
        srv = board.make_server(self.jobs_dir, host="127.0.0.1", port=0, quiet=True,
                                project_root=self.root)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        conn.request("POST", f"/api/jobs/{JID}/reject", body=b'{"confirm": true}', headers={
            "Origin": f"http://127.0.0.1:{port}", "X-Atta-Token": srv.RequestHandlerClass.token,
            "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(conn.getresponse().status, 200)
        self.assertEqual(self.state().get("edits"), {"1": 1})
        self.assertIn("Estado: rejected", self.comments()[0]["body"])

    def test_board_serving_a_foreign_jobs_dir_never_triggers_the_hook(self):  # S3
        other = self.tmp / "otros"
        (other / JID).mkdir(parents=True)
        store.JobStore(other).save(self.store.load(JID))
        status, _ = board.act_on_job(store.JobStore(other, project_root=board._own_root(
            self.root, other)), other, JID, "reject", project_root=self.root)
        self.assertEqual(status, 409)  # the job is in intake, not needs-human; nothing else ran
        self.assertIsNone(board._own_root(self.root, other))
        self.assertEqual(board._own_root(self.root, self.jobs_dir), self.root)
        self.assertIsNone(board._own_root(None, self.jobs_dir))
        self.assertEqual(self.gh_calls(), [])

    def test_refresh_keeps_the_journal_comment_out_of_issue_md(self):  # S3
        self.to("spec", "build", "needs-human")
        st = self.state()
        st["issues"]["12"]["comments"] = [{"id": "IC_1", "author": {"login": "operador"},
                                           "body": self.comments()[0]["body"],
                                           "createdAt": "2099-01-01T00:00:00Z"}]
        self.write_state(st)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--project", str(self.root), "refresh", JID]), 0)
        self.assertNotIn("atta:journal", (self.jobs_dir / JID / "issue.md").read_text("utf-8"))
        self.assertEqual(self.store.load(JID)["stage"], "needs-human")

    def test_start_keeps_the_journal_comment_out_of_issue_md(self):  # S3
        body = github.sign("espina", f"{github.JOURNAL_MARKER} job=x episode=y -->\nbitácora")
        kept = github.drop_journal([
            {"author": "Atta", "body": body}, {"author": "autora", "body": "hola"}])
        self.assertEqual([c["body"] for c in kept], ["hola"])
        self.assertEqual(github.drop_journal(None), [])

    def test_concurrent_hooks_do_not_duplicate(self):  # S5
        import threading
        import time
        self.to("spec", "build")
        real = github.post_comment

        def slow(*a, **k):
            time.sleep(1.0)
            return real(*a, **k)

        with mock.patch.object(github, "post_comment", side_effect=slow):
            t = threading.Thread(target=lambda: machine.advance(self.store, JID, "needs-human"))
            t.start()
            time.sleep(0.3)
            machine.advance(self.store, JID, "rejected", expect_from="needs-human")
            t.join()
        self.assertEqual(len(self.comments()), 1)
        self.assertIn("Estado: rejected", self.comments()[0]["body"])

    def test_publish_lock_timeout_is_recorded_and_never_raises(self):  # S5
        self.to("spec", "build")
        with mock.patch.object(journal, "LOCK_TIMEOUT_S", 0.1), \
                journal._publish_lock(self.jobs_dir / JID):
            machine.advance(self.store, JID, "needs-human")  # returns: the move stands
        self.assertEqual(self.store.load(JID)["stage"], "needs-human")
        self.assertIs(self.artifact()["ok"], False)
        self.assertEqual(self.comments(), [])

    def test_failed_post_does_not_reuse_the_previous_episode_comment(self):  # S5
        self.to("spec", "build", "needs-human")
        st = self.state()
        st["fail"] = {"issue comment": "gh: boom"}
        self.write_state(st)
        self.to("build", "needs-human")
        art = self.artifact()
        self.assertEqual((art["ok"], art["id"]), (False, None))
        st = self.state()
        st["fail"] = {}
        self.write_state(st)
        self.to("rejected")
        self.assertNotIn("edits", self.state())
        self.assertEqual(len(self.comments()), 2)

    def test_transient_edit_error_on_id_containing_404_does_not_duplicate(self):  # S5
        self.to("spec", "build", "needs-human")
        art = self.artifact()
        art["id"] = 2140455123
        (self.jobs_dir / JID / journal.COMMENT_FILE).write_text(json.dumps(art), "utf-8")

        def boom(cid, body, cwd=None, repo=None):
            raise github.GhError(f"gh api repos/o/r/issues/comments/{cid} "
                                 "falló: gh: Server Error (HTTP 502)")

        with mock.patch.object(github, "edit_comment", side_effect=boom):
            self.to("rejected")
        self.assertEqual(len(self.comments()), 1)
        self.assertIs(self.artifact()["ok"], False)

    def test_patch_path_is_built_from_the_issue_url(self):  # S5
        self.assertEqual(github.repo_of("https://github.com/acme/widgets/issues/7"),
                         "acme/widgets")
        self.assertIsNone(github.repo_of(None))
        self.assertIsNone(github.repo_of("https://example.com/a/b/issues/1"))
        self.to("spec", "build", "needs-human")
        job = self.store.load(JID)
        job["issue_url"] = "https://github.com/acme/widgets/issues/12"
        self.store.save(job)
        st = self.state()
        st["calls"] = []
        self.write_state(st)
        with mock.patch.object(github, "run", wraps=github.run) as run:
            journal.publish(self.store, self.store.load(JID), "build", "needs-human")
        paths = [c.args[0][1] for c in run.call_args_list if c.args[0][0] == "api"]
        self.assertEqual(paths, ["repos/acme/widgets/issues/comments/1"])

    def test_edit_without_repo_falls_back_to_gh_placeholders(self):  # S5
        with mock.patch.object(github, "run") as run:
            github.edit_comment(5, "x")
        self.assertEqual(run.call_args.args[0][1], "repos/{owner}/{repo}/issues/comments/5")

    def test_case_variant_jobs_dir_reaches_the_hook(self):  # S5
        variant = Path(str(self.jobs_dir).replace("/proj/", "/PROJ/"))
        if not variant.exists():
            self.skipTest("file system is case-sensitive")
        self.to("spec", "build")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(variant),
                             "advance", JID, "needs-human"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(self.comments()), 1)


class ConfigTests(unittest.TestCase):
    def test_journal_comment_is_optional_and_boolean(self):
        self.assertNotIn("journal_comment", config.with_defaults({}))
        self.assertIs(config.with_defaults({"journal_comment": False})["journal_comment"], False)
        with self.assertRaises(config.ConfigError) as ctx:
            config.with_defaults({"journal_comment": "no"})
        self.assertEqual(str(ctx.exception), "config.json: journal_comment debe ser true o false.")


class EpisodeTests(Base):
    def test_same_episode_retrigger_updates_instead_of_duplicating(self):
        self.to("spec", "build", "needs-human")
        job = self.store.load(JID)
        journal.publish(self.store, job, "build", "needs-human")
        self.assertEqual(len(self.comments()), 1)
        self.assertEqual(len(self.calls("api repos/o/r/issues/comments/1")), 1)

    def test_rejected_from_needs_human_edits_the_same_comment(self):
        self.to("spec", "build", "needs-human")
        first = self.artifact()
        self.to("rejected")
        found = self.comments()
        self.assertEqual(len(found), 1)
        self.assertEqual(self.state()["edits"], {"1": 1})
        self.assertIn("Estado: rejected", found[0]["body"])
        self.assertEqual(self.artifact()["episode"], first["episode"])
        self.assertEqual(self.artifact()["id"], first["id"])

    def test_new_needs_human_episode_posts_a_new_comment(self):
        self.to("spec", "build", "needs-human")
        first = self.artifact()
        self.to("build", "needs-human")
        found = self.comments()
        self.assertEqual(len(found), 2)
        self.assertNotEqual(self.artifact()["episode"], first["episode"])
        self.assertNotEqual(self.artifact()["id"], first["id"])
        self.assertNotIn("edits", self.state())

    def test_deleted_comment_is_replaced_by_a_new_one(self):
        self.to("spec", "build", "needs-human")
        st = self.state()
        st["comments"] = []
        self.write_state(st)
        self.to("rejected")
        self.assertEqual(len(self.comments()), 1)
        self.assertIn("Estado: rejected", self.comments()[0]["body"])

    def test_operator_answer_ignores_the_journal_comment(self):
        self.assertIn(github.MARKER, github.sign("espina", "x"))
        kept = github.filter_comments(
            [{"author": {"login": "operador"}, "body": self.comments_body()}], "autora",
            "operador")
        self.assertEqual(kept[0]["author"], github.ATTA_AUTHOR)

    def comments_body(self):
        self.to("spec", "build", "needs-human")
        return self.comments()[0]["body"]


class FailureTests(Base):
    def test_gh_failure_does_not_break_the_transition_and_is_recorded(self):
        st = self.state()
        st["fail"] = {"issue comment": "gh: boom"}
        self.write_state(st)
        self.to("spec", "build")
        new = machine.advance(self.store, JID, "needs-human")
        self.assertEqual(new["stage"], "needs-human")
        self.assertEqual(self.store.load(JID)["stage"], "needs-human")
        self.assertEqual(self.events()[-1]["to"], "needs-human")  # next.py reads the last event
        art = self.artifact()
        self.assertIs(art["ok"], False)
        self.assertIn("boom", art["error"])
        self.assertTrue((self.root / "atta" / "journal" / f"{JID}.md").is_file())

    def test_success_is_recorded_as_ok(self):
        self.to("spec", "build", "needs-human")
        art = self.artifact()
        self.assertEqual((art["ok"], art["error"], art["action"], art["stage"]),
                         (True, None, "created", "needs-human"))

    def test_edit_failure_keeps_the_comment_id_and_does_not_duplicate(self):
        self.to("spec", "build", "needs-human")
        st = self.state()
        st["fail"] = {"api repos/o/r/issues/comments/1": "gh: HTTP 500"}
        self.write_state(st)
        self.to("rejected")
        self.assertEqual(len(self.comments()), 1)
        art = self.artifact()
        self.assertIs(art["ok"], False)
        self.assertEqual(art["id"], 1)

    def test_local_write_failure_does_not_block_and_is_recorded(self):
        with mock.patch.object(journal, "write", side_effect=OSError("disco lleno")):
            self.to("spec", "build", "needs-human")
        self.assertEqual(self.store.load(JID)["stage"], "needs-human")
        self.assertEqual(len(self.comments()), 1)
        self.assertIs(self.artifact()["ok"], False)
        self.assertIn("disco lleno", self.artifact()["error"])

    def test_hook_runs_after_the_job_lock_is_released(self):
        seen = []

        def spy(store_, job, frm, to):
            from atta.spine.lock import job_lock
            with job_lock(store_.job_dir(job["id"]), timeout=0.2):
                seen.append((frm, to))

        with mock.patch.object(journal, "publish", side_effect=spy):
            self.to("spec", "build", "needs-human")
        self.assertEqual(seen, [("build", "needs-human")])


class CallerPathTests(Base):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_atta_advance_reaches_the_hook(self):
        self.to("spec", "build")
        code, _, err = self.run_cli("advance", JID, "needs-human")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.comments()), 1)

    def test_atta_advance_to_rejected_reaches_the_hook(self):
        code, _, err = self.run_cli("advance", JID, "rejected")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.comments()), 1)

    def test_foreign_jobs_dir_never_triggers_the_hook(self):
        other = self.tmp / "otros"
        other.mkdir()
        job = self.store.load(JID)
        (other / JID).mkdir()
        store.JobStore(other).save(job)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--project", str(self.root), "--jobs-dir", str(other),
                             "advance", JID, "rejected"])
        self.assertEqual(code, 0)
        self.assertEqual(self.gh_calls(), [])
        self.assertFalse((self.root / "atta" / "journal").exists())

    def test_board_reject_button_reaches_the_hook(self):
        self.to("spec", "build", "needs-human")
        status, _ = board.act_on_job(self.store, self.jobs_dir, JID, "reject",
                                     project_root=self.root)
        self.assertEqual(status, 200)
        found = self.comments()
        self.assertEqual((len(found), self.state()["edits"]), (1, {"1": 1}))

    def test_flow_escalation_reaches_the_hook(self):
        self.to("spec", "build")
        job = self.store.load(JID)
        job["pr"] = 101
        with mock.patch.object(flow, "_err"):
            code = flow._escalate(self.store, job, "no pude mergear", 3, self.cfg)
        self.assertEqual(code, 3)
        self.assertEqual(self.store.load(JID)["stage"], "needs-human")
        bodies = [c["body"] for c in self.comments()]
        self.assertEqual(len([b for b in bodies if "atta:journal" in b]), 1)

    def test_transitions_unchanged_by_the_hook(self):
        job = self.store.load(JID)
        plain = machine.advance(store.JobStore(self.jobs_dir), JID, "spec")
        self.assertEqual(plain["stage"], "spec")
        self.assertEqual(job["stage"], "intake")


if __name__ == "__main__":
    unittest.main()
