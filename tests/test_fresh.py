"""U14 (S1-S4): el checkout principal al día antes de leerlo. Git real: clon + origin bare."""

import argparse
import contextlib
import io
import json
import subprocess
import unittest
from unittest import mock

import support  # noqa: F401
from test_flow import JID, FlowBase, git, write

from atta.spine import baseline, flow, fresh, work
from atta.spine import next as nxt


class FreshBase(FlowBase):
    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def refresh(self):
        return fresh.refresh_main(self.root, self.cfg)

    def next_action(self, jid=JID):
        parser = argparse.ArgumentParser(prog="atta")
        nxt.register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(["next", jid])
        args.root = self.root
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = args.func(args, self.cfg, self.store)
        self.assertEqual((code, err.getvalue()), (0, ""))
        return json.loads(out.getvalue())

    def make_job(self, stage="intake"):
        job = self.store.create(12, "Agregar exportación a CSV", None, self.cfg)
        if stage != "intake":
            self.set_job(job["id"], stage=stage)
        return job["id"]


class RefreshTests(FreshBase):
    def test_up_to_date_is_a_silent_noop(self):  # S1
        before = self.head()
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"], got["message"]), (True, "same", ""))
        self.assertEqual(self.head(), before)

    def test_behind_is_fast_forwarded_and_recorded(self):  # S1, S4
        before = self.head()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        got = self.refresh()
        after = self.head()
        self.assertNotEqual(before, after)
        self.assertEqual(after, self.origin_sha("develop"))
        self.assertEqual((got["ok"], got["kind"], got["from"], got["to"]),
                         (True, "updated", before, after))
        self.assertEqual(got["message"], f"checkout principal al día: {before[:7]} → {after[:7]}")
        self.assertTrue((self.root / "src" / "nuevo.py").exists())

    def test_local_change_not_overlapping_survives(self):  # S2
        write(self.root / "atta" / "checks.json", '{"checks": []}\n')
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (True, "updated"))
        self.assertEqual((self.root / "atta" / "checks.json").read_text(encoding="utf-8"),
                         '{"checks": []}\n')
        self.assertTrue((self.root / "src" / "nuevo.py").exists())

    def test_overlapping_local_change_is_refused_and_untouched(self):  # S2, S3
        before = self.head()
        self.push_to_develop("src/app.py", "print('remoto')\n")
        write(self.root / "src" / "app.py", "print('local')\n")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "dirty"))
        self.assertIn("src/app.py", got["message"])
        self.assertIn("commit o stash", got["message"])
        self.assertEqual(self.head(), before)
        self.assertEqual((self.root / "src" / "app.py").read_text(encoding="utf-8"),
                         "print('local')\n")

    def test_other_branch_is_not_ok_and_nothing_moves(self):  # S3
        git(self.root, "switch", "-q", "-c", "otra")
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        before = self.head()
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "branch"))
        self.assertIn("El checkout principal está en «otra»", got["message"])
        self.assertEqual(self.head(), before)

    def test_detached_head_is_not_ok(self):  # S3
        git(self.root, "checkout", "-q", "--detach")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "branch"))
        self.assertIn("HEAD suelto", got["message"])

    def test_diverged_is_not_ok_and_not_forced(self):  # S3
        write(self.root / "src" / "local.py", "a = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "local")
        mine = self.head()
        self.push_to_develop("src/remoto.py", "b = 2\n")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "diverged"))
        self.assertIn("El checkout principal (develop) divergió de origin/develop", got["message"])
        self.assertEqual(self.head(), mine)

    def test_local_ahead_is_ok(self):
        write(self.root / "src" / "local.py", "a = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "local")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (True, "ahead"))

    def test_a_successful_fetch_pins_the_origin_sha_the_gate_reads_config_from(self):  # A8
        from atta.spine import gate, project
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        self.refresh()
        pin = gate._read_pin(project.jobs_dir(self.root), "develop")
        self.assertEqual(pin, self.origin_sha("develop"))

    def test_a_failed_fetch_does_not_move_the_pin(self):  # A8
        from atta.spine import gate, project
        self.refresh()
        old = gate._read_pin(project.jobs_dir(self.root), "develop")
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        with mock.patch.object(baseline, "fetch_origin", return_value="sin red"):
            self.refresh()
        self.assertEqual(gate._read_pin(project.jobs_dir(self.root), "develop"), old)

    def test_fetch_failure_is_not_ok(self):  # S3
        before = self.head()
        with mock.patch.object(baseline, "fetch_origin", return_value="sin red"):
            got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "fetch"))
        self.assertIn("sin red", got["message"])
        self.assertEqual(self.head(), before)

    def test_no_origin_or_no_repo_is_skipped(self):
        other = self.tmp / "plain"
        other.mkdir()
        self.assertEqual(fresh.refresh_main(other, self.cfg)["kind"], "skip")
        git(self.root, "remote", "remove", "origin")
        self.assertEqual(self.refresh()["kind"], "skip")

    def test_autostash_config_does_not_stash_or_conflict(self):  # B1, S2
        git(self.root, "config", "merge.autoStash", "true")
        before = self.head()
        self.push_to_develop("src/app.py", "print('remoto')\n")
        write(self.root / "src" / "app.py", "print('local')\n")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "dirty"))
        self.assertEqual(self.head(), before)
        self.assertEqual((self.root / "src" / "app.py").read_text(encoding="utf-8"),
                         "print('local')\n")
        self.assertEqual(git(self.root, "stash", "list"), "")

    def test_untracked_file_in_the_way_is_refused_and_named(self):  # S2
        before = self.head()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        write(self.root / "src" / "nuevo.py", "mio\n")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "dirty"))
        self.assertIn("src/nuevo.py", got["message"])
        self.assertEqual(self.head(), before)
        self.assertEqual((self.root / "src" / "nuevo.py").read_text(encoding="utf-8"), "mio\n")

    def test_staged_overlapping_change_is_refused_untouched(self):  # S2
        before = self.head()
        self.push_to_develop("src/app.py", "print('remoto')\n")
        write(self.root / "src" / "app.py", "print('staged')\n")
        git(self.root, "add", "src/app.py")
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "dirty"))
        self.assertEqual(self.head(), before)
        self.assertEqual(git(self.root, "diff", "--cached", "--name-only"), "src/app.py")
        self.assertEqual((self.root / "src" / "app.py").read_text(encoding="utf-8"),
                         "print('staged')\n")

    def test_merge_in_progress_is_left_alone(self):  # S2
        git(self.root, "switch", "-q", "-c", "lado")
        write(self.root / "src" / "lado.py", "l = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "lado")
        git(self.root, "switch", "-q", "develop")
        write(self.root / "src" / "main.py", "m = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "main")
        git(self.root, "merge", "--no-ff", "--no-commit", "lado")
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        merge_head = git(self.root, "rev-parse", "MERGE_HEAD")
        got = self.refresh()
        self.assertFalse(got["ok"])
        self.assertEqual(git(self.root, "rev-parse", "MERGE_HEAD"), merge_head)

    def test_git_runs_with_c_locale(self):  # A3
        seen = []
        real = subprocess.run

        def spy(argv, *a, **kw):
            if "merge" in argv or "fetch" in argv:  # the commands whose text is parsed
                seen.append(kw.get("env") or {})
            return real(argv, *a, **kw)

        self.push_to_develop("src/nuevo.py", "x = 1\n")
        with mock.patch.object(subprocess, "run", side_effect=spy):
            self.refresh()
        self.assertTrue(seen)
        for env in seen:
            self.assertEqual((env.get("LC_ALL"), env.get("LANG")), ("C", "C"))

    def test_fetch_failure_message_uses_the_fatal_line(self):  # A7
        git(self.root, "remote", "set-url", "origin", str(self.tmp / "no-existe.git"))
        got = self.refresh()
        self.assertEqual((got["ok"], got["kind"]), (False, "fetch"))
        self.assertIn("fatal:", got["message"])
        self.assertNotIn("(and the repository exists.)", got["message"])

    def test_never_forces_resets_or_stashes(self):
        calls = []
        real = subprocess.run

        def spy(argv, *a, **kw):
            calls.append(list(argv))
            return real(argv, *a, **kw)

        self.push_to_develop("src/nuevo.py", "x = 1\n")
        with mock.patch.object(subprocess, "run", side_effect=spy):
            self.refresh()
        flat = {w for c in calls for w in c}
        self.assertFalse({"reset", "stash", "--force", "-f", "checkout", "clean"} & flat, calls)
        self.assertTrue(any("--ff-only" in c for c in calls))


class QueueHookTests(FreshBase):
    def test_queue_refreshes_and_records(self):  # S1
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        before = self.head()
        code, out, err = self.run_cmd("queue")
        self.assertEqual(code, 0)
        self.assertEqual(self.head(), self.origin_sha("develop"))
        self.assertIn("checkout principal al día:", err)
        self.assertIn(before[:7], err)
        self.assertTrue(fresh.read_record(self.store.root)["ok"])

    def test_queue_json_stdout_stays_clean(self):
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        code, out, err = self.run_cmd("queue", "--json")
        self.assertEqual(code, 0)
        json.loads(out)

    def test_queue_plan_does_not_touch_git(self):  # S1
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        before = self.head()
        with mock.patch.object(fresh, "refresh_main", wraps=fresh.refresh_main) as spy, \
                mock.patch.object(baseline, "fetch_origin") as fetch:
            self.run_cmd("queue", "--plan")
        spy.assert_not_called()
        fetch.assert_not_called()
        self.assertEqual(self.head(), before)
        self.assertIsNone(fresh.read_record(self.store.root))

    def test_queue_when_fresh_prints_nothing_extra(self):  # PRESERVE
        code, out, err = self.run_cmd("queue")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("#12", out)

    def test_queue_failure_warns_on_stderr_and_still_lists(self):  # S3
        git(self.root, "switch", "-q", "-c", "otra")
        code, out, err = self.run_cmd("queue")
        self.assertEqual(code, 0)
        self.assertIn("Aviso: no pude actualizar el checkout principal: ", err)
        self.assertIn("#12", out)

    def test_queue_inside_conductor_skips_refresh(self):  # una sola vez por vuelta
        with mock.patch.dict("os.environ", {"ATTA_CONDUCTOR": "1"}), \
                mock.patch.object(fresh, "refresh_main") as spy:
            self.run_cmd("queue")
        spy.assert_not_called()


class NextWaitTests(FreshBase):
    def test_intake_waits_when_the_record_says_fetch_failed(self):  # S3
        self.make_job()
        fresh.record(self.store.root, fresh._result(False, "fetch", "No pude traer origin (x)"))
        got = self.next_action()
        self.assertEqual(got, {"action": "wait", "reason": "No pude traer origin (x)"})
        self.assertNotIn("pending_agent", self.job())

    def test_behind_local_ref_waits_without_any_record(self):  # S3
        self.make_job()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        git(self.root, "fetch", "-q", "origin")
        got = self.next_action()
        self.assertEqual(got["action"], "wait")
        self.assertIn("Pon al día el checkout principal: git fetch origin && git merge "
                      "--ff-only origin/develop", got["reason"])
        self.assertNotIn("pending_agent", self.job())

    def test_dirty_record_message_is_used_while_still_behind(self):  # S3
        self.make_job()
        self.push_to_develop("src/app.py", "print('remoto')\n")
        write(self.root / "src" / "app.py", "print('local')\n")
        fresh.record(self.store.root, self.refresh())
        got = self.next_action()
        self.assertEqual(got["action"], "wait")
        self.assertIn("src/app.py", got["reason"])

    def test_wrong_branch_waits_for_spec_and_spec_review(self):  # S3
        git(self.root, "switch", "-q", "-c", "otra")
        jid = self.make_job()
        for stage in ("spec", "spec-review"):
            self.set_job(jid, stage=stage)
            got = self.next_action(jid)
            self.assertEqual(got["action"], "wait", stage)
            self.assertIn("«otra»", got["reason"])

    def test_fresh_checkout_spawns_the_exploradora(self):  # PRESERVE
        self.make_job()
        got = self.next_action()
        self.assertEqual((got["action"], got["agent"]), ("spawn", "atta-exploradora"))

    def test_fixed_checkout_stops_waiting(self):
        self.make_job()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        git(self.root, "fetch", "-q", "origin")
        self.assertEqual(self.next_action()["action"], "wait")
        git(self.root, "merge", "-q", "--ff-only", "origin/develop")
        self.assertEqual(self.next_action()["action"], "spawn")

    def test_fetch_record_ignored_after_manual_fix(self):  # B2
        self.make_job()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        with mock.patch.object(baseline, "fetch_origin", return_value="sin red"):
            fresh.record(self.store.root, self.refresh())
        self.assertEqual(self.next_action()["action"], "wait")
        git(self.root, "fetch", "-q", "origin")
        git(self.root, "merge", "-q", "--ff-only", "origin/develop")
        self.assertEqual(self.next_action()["action"], "spawn")

    def test_dirty_record_ignored_after_switching_branch(self):  # A1
        self.make_job()
        self.push_to_develop("src/app.py", "print('remoto')\n")
        write(self.root / "src" / "app.py", "print('local')\n")
        fresh.record(self.store.root, self.refresh())
        git(self.root, "stash", "-q")
        git(self.root, "switch", "-q", "-c", "otra")
        got = self.next_action()
        self.assertEqual(got["action"], "wait")
        self.assertIn("«otra»", got["reason"])

    def test_build_is_unaffected_by_a_stale_checkout(self):  # S3
        jid = self.make_job()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        git(self.root, "fetch", "-q", "origin")
        self.assertIsNotNone(fresh.local_problem(self.root, self.cfg))
        self.set_job(jid, stage="build")
        got = self.next_action(jid)
        self.assertNotIn("checkout principal", json.dumps(got, ensure_ascii=False))


class ConductorTests(FreshBase):
    def pass_once(self, conductor):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(work, "run_spine", lambda *a, **k: work.Proc(0, "[]", "")):
            conductor.run_pass()
        return out.getvalue()

    def status(self):
        return json.loads((self.store.root / ".work" / "status.json").read_text(encoding="utf-8"))

    def test_pass_logs_the_update_once_and_status_keeps_it(self):  # S1, S4
        before = self.head()
        self.push_to_develop("src/nuevo.py", "x = 1\n")
        conductor = work.Conductor(self.root, self.store)
        first = self.pass_once(conductor)
        after = self.head()
        line = f"checkout principal al día: {before[:7]} → {after[:7]}"
        self.assertIn(line, first)
        second = self.pass_once(conductor)  # already fresh: silence
        self.assertNotIn("checkout principal", second)
        self.assertEqual(self.status()["fresh"]["to"], after)

    def test_failure_is_logged_once_until_it_changes_and_shows_in_status(self):  # S3, S4
        git(self.root, "switch", "-q", "-c", "otra")
        conductor = work.Conductor(self.root, self.store)
        first = self.pass_once(conductor)
        self.assertIn("no pude actualizar el checkout principal: El checkout principal está en "
                      "«otra»", first)
        self.assertNotIn("checkout principal", self.pass_once(conductor))
        self.assertFalse(self.status()["fresh"]["ok"])
        git(self.root, "switch", "-q", "develop")
        self.pass_once(conductor)
        self.assertIsNone(self.status()["fresh"])

    def test_up_to_date_pass_logs_nothing(self):  # S4
        conductor = work.Conductor(self.root, self.store)
        self.assertNotIn("checkout principal", self.pass_once(conductor))
        self.assertIsNone(self.status()["fresh"])


if __name__ == "__main__":
    unittest.main()
