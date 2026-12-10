"""D6 (S7): one factory per repository. `factory_id` per checkout, `factory=<id>` in the marker of
Atta's comments (old `<!-- atta -->` still recognised), `atta start` refuses another factory."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from flow_support import JID, FlowBase, issue
from support import TempDirMixin

from atta.spine import factory, feedback, github, machine

ROOT = Path(__file__).resolve().parent.parent
OTHER = "0123456789ab"
OLD = "<!-- atta -->"


def signed(factory_id, text="hola"):
    return github.sign("reina", text, factory_id=factory_id)


class FactoryIdTests(TempDirMixin, unittest.TestCase):
    def test_read_before_creation_is_none_and_writes_nothing(self):
        self.assertIsNone(factory.read_id(self.tmp / "jobs"))
        self.assertFalse((self.tmp / "jobs").exists())

    def test_id_is_12_hex_created_once_and_stable(self):
        jobs = self.tmp / "jobs"
        first = factory.get_id(jobs)
        self.assertRegex(first, r"\A[0-9a-f]{12}\Z")
        self.assertEqual((jobs / ".factory").read_text(encoding="utf-8").strip(), first)
        self.assertEqual(factory.get_id(jobs), first)
        self.assertEqual(factory.read_id(jobs), first)

    def test_other_checkout_gets_another_id(self):
        self.assertNotEqual(factory.get_id(self.tmp / "a"), factory.get_id(self.tmp / "b"))

    def test_concurrent_creation_ends_with_the_same_id(self):
        jobs = self.tmp / "jobs"
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from atta.spine import factory; print(factory.get_id(sys.argv[2]))")
        procs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(jobs)],
                                  stdout=subprocess.PIPE, text=True) for _ in range(8)]
        ids = {p.communicate()[0].strip() for p in procs}
        self.assertEqual(len(ids), 1, ids)
        self.assertEqual(ids, {(jobs / ".factory").read_text(encoding="utf-8").strip()})
        self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])

    def test_damaged_file_is_replaced_with_a_valid_id_leaving_only_factory(self):
        for damaged in (b"", b"basura\n", b"0123456789AB\n", b"\xff\xfe\x00"):
            jobs = self.tmp / f"jobs-{damaged.hex()}"
            jobs.mkdir()
            (jobs / ".factory").write_bytes(damaged)
            found = factory.get_id(jobs)
            self.assertRegex(found, r"\A[0-9a-f]{12}\Z", damaged)
            self.assertEqual(factory.read_id(jobs), found)
            self.assertEqual([p.name for p in jobs.iterdir()], [".factory"], damaged)

    def test_fallback_replaces_a_damaged_file(self):
        jobs = self.tmp / "jobs"; jobs.mkdir(); (jobs / ".factory").write_text("", encoding="utf-8")
        with mock.patch("os.link", side_effect=OSError(1, "no links")):
            self.assertRegex(factory.get_id(jobs), r"\A[0-9a-f]{12}\Z")
        self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])

    def test_concurrent_callers_on_a_damaged_file_all_return_the_persisted_id(self):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); "
                "from atta.spine import factory; "
                "time.sleep(max(0, float(sys.argv[3]) - time.time())); "
                "print(factory.get_id(sys.argv[2]))")
        for n in range(12):
            jobs = self.tmp / f"jobs{n}"
            jobs.mkdir()
            (jobs / ".factory").write_text("" if n % 2 else "basura", encoding="utf-8")
            at = time.time() + 0.6
            procs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(jobs), str(at)],
                                      stdout=subprocess.PIPE, text=True) for _ in range(8)]
            ids = {p.communicate()[0].strip() for p in procs}
            persisted = (jobs / ".factory").read_text(encoding="utf-8").strip()
            self.assertEqual(ids, {persisted}, (n, ids))
            self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])

    def test_windows_sharing_violations_on_a_damaged_file_are_retried(self):
        """Windows denies `os.replace` while another process has `.factory` open: retry, then
        return the persisted id (simulated here; the real race only shows on Windows CI)."""
        jobs = self.tmp / "jobs"; jobs.mkdir(); (jobs / ".factory").write_text("", encoding="utf-8")
        real_replace, real_read = os.replace, Path.read_text
        denied = {"replace": 2, "read": 2}

        def replace(src, dst):
            if denied["replace"]:
                denied["replace"] -= 1
                raise PermissionError(5, "Access is denied")
            return real_replace(src, dst)

        def read_text(self_, *a, **kw):
            if self_.name == ".factory" and denied["read"]:
                denied["read"] -= 1
                raise PermissionError(13, "Permission denied")
            return real_read(self_, *a, **kw)

        with mock.patch.object(factory, "_WINDOWS", True), \
                mock.patch.object(factory.os, "replace", replace), \
                mock.patch.object(Path, "read_text", read_text), \
                mock.patch.object(factory.time, "sleep"):
            found = factory.get_id(jobs)
        self.assertRegex(found, r"\A[0-9a-f]{12}\Z")
        self.assertEqual(denied, {"replace": 0, "read": 0})
        self.assertEqual(factory.read_id(jobs), found)
        self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])

    def test_permission_errors_are_not_retried_off_windows(self):
        jobs = self.tmp / "jobs"; jobs.mkdir(); (jobs / ".factory").write_text("", encoding="utf-8")
        with mock.patch.object(factory, "_WINDOWS", False), \
                mock.patch.object(factory.os, "replace", side_effect=PermissionError(5, "no")) as rep:
            with self.assertRaises(PermissionError):
                factory.get_id(jobs)
        self.assertEqual(rep.call_count, 1)

    def test_recovery_names_the_real_path_relative_to_the_project_when_inside(self):
        text = factory.recovery(self.tmp / "proj" / "atta" / "jobs", self.tmp / "proj")
        self.assertIn("atta/jobs/.factory", text)
        text = factory.recovery(self.tmp / "proj" / "otra" / "cola", self.tmp / "proj")
        self.assertIn("otra/cola/.factory", text)
        self.assertNotIn("atta/jobs", text)

    def test_recovery_outside_the_project_names_the_absolute_path(self):
        text = factory.recovery(self.tmp / "fuera", self.tmp / "proj")
        self.assertIn(str(self.tmp / "fuera" / ".factory"), text)

    def test_existing_id_raises_for_an_unreadable_file_and_none_for_missing_or_damaged(self):
        jobs = self.tmp / "jobs"
        self.assertIsNone(factory.existing_id(jobs))
        jobs.mkdir()
        (jobs / ".factory").write_text("basura", encoding="utf-8")
        self.assertIsNone(factory.existing_id(jobs))
        (jobs / ".factory").unlink()
        (jobs / ".factory").mkdir()
        with self.assertRaises(RuntimeError):
            factory.existing_id(jobs)

    def test_without_hard_links_the_id_is_created_and_stable(self):
        jobs = self.tmp / "jobs"
        with mock.patch("os.link", side_effect=OSError(1, "no links")):
            first = factory.get_id(jobs)
            self.assertEqual(factory.get_id(jobs), first)
            (jobs / ".factory").write_text("basura", encoding="utf-8")
            again = factory.get_id(jobs)
        self.assertRegex(again, r"\A[0-9a-f]{12}\Z")
        self.assertEqual([p.name for p in jobs.iterdir()], [".factory"])

    def test_an_unreadable_factory_file_is_an_error_never_a_new_id(self):
        jobs = self.tmp / "jobs"
        (jobs / ".factory").mkdir(parents=True)  # exists, cannot be read as a file
        with self.assertRaises(RuntimeError) as cm:
            factory.get_id(jobs)
        self.assertIn("No pude leer la identidad de la fábrica", str(cm.exception))
        self.assertTrue((jobs / ".factory").is_dir())

    def test_id_or_warn_signs_without_the_id_and_warns_on_stderr(self):
        err = io.StringIO()
        with mock.patch.object(factory, "get_id", side_effect=PermissionError("denegado")), \
                contextlib.redirect_stderr(err):
            self.assertIsNone(factory.id_or_warn(self.tmp))
        self.assertEqual(err.getvalue(), "Aviso: no pude leer el id de la fábrica (denegado): "
                                         "firmé sin él.\n")


class MarkerTests(unittest.TestCase):
    def test_signed_comment_carries_the_id_in_the_marker(self):
        body = signed(OTHER)
        self.assertTrue(body.startswith(f"<!-- atta factory={OTHER} -->\n"), body)
        self.assertEqual(github.factory_of(body), OTHER)
        self.assertTrue(github.is_atta(body))

    def test_mention_still_opens_the_line_and_is_recognised(self):
        body = github.sign("reina", "hola", "@ana ", factory_id=OTHER)
        self.assertTrue(body.startswith(f"@ana <!-- atta factory={OTHER} -->\n"), body)
        self.assertEqual(github.factory_of(body), OTHER)

    def test_old_marker_is_atta_without_factory(self):
        self.assertTrue(github.is_atta(f"{OLD}\nx"))
        self.assertIsNone(github.factory_of(f"{OLD}\nx"))
        self.assertTrue(github.is_atta(f"@ana {OLD}\nx"))

    def test_plain_text_is_not_atta(self):
        for text in ("hola", "<!-- atta:journal job=x -->", "<!-- atta factory= -->"):
            self.assertFalse(github.is_atta(text), text)
            self.assertIsNone(github.factory_of(text), text)

    def test_marker_boundaries(self):
        for body in ("<!-- atta factory=0123456789AB -->", "<!-- atta factory=01234 -->",
                     f"<!-- atta factory={'a' * 65} -->", "<!--atta-->", "<!--  atta -->",
                     f"<!-- atta  factory={OTHER} -->", f"<!-- atta factory={OTHER} x=1 -->",
                     f"<!-- atta factory={OTHER}-->"):
            self.assertFalse(github.is_atta(body), body)
            self.assertIsNone(github.factory_of(body), body)
        self.assertEqual(github.factory_of(f"<!-- atta factory={'a' * 12} -->"), "a" * 12)

    def test_signed_position_table(self):
        m = f"<!-- atta factory={OTHER} -->"
        for body in (m, m + "\r\nx", "@ana " + m, "@Ana-B_c " + m, "@" + "a" * 39 + " " + m):
            self.assertEqual(github.signed_factory_of(body), OTHER, body)
        for body in ("@a @b " + m, "@ana  " + m, "@ana\n" + m, "@ana\t" + m, " " + m, "\n" + m,
                     "\r\n" + m, "\ufeff" + m, "\u200b" + m, "> " + m, "```\n" + m + "\n```",
                     "hola " + m, "@" + "a" * 40 + " " + m, "@org/team " + m,
                     "<!-- atta --> " + m, "<!-- atta factory=abcdef -->",
                     "<!-- atta factory=" + "a" * 13 + " -->", None):
            self.assertIsNone(github.signed_factory_of(body), body)

    def test_signed_regex_is_linear(self):
        import time
        start = time.perf_counter()
        for p in ("@a " * 700000, "@" + "a" * 2_000_000, "<!-- atta factory=" * 200000):
            github.signed_factory_of(p); github.is_atta(p)
        self.assertLess(time.perf_counter() - start, 1)

    def test_marker_regex_is_linear(self):
        body = "<!-- atta factory=" * 200000
        started = time.monotonic()
        self.assertFalse(github.is_atta(body))
        self.assertIsNone(github.factory_of(body))
        self.assertIsNone(github.signed_factory_of(body))
        self.assertLess(time.monotonic() - started, 1)

    def test_signed_position_is_the_start_after_one_mention(self):
        mark = f"<!-- atta factory={OTHER} -->"
        for body in (mark, f"@ana {mark}\nx", f"{mark}\nx"):
            self.assertEqual(github.signed_factory_of(body), OTHER, body)
        for body in (f"> {mark}", f"```\n{mark}\n```", f"hola {mark}", f"\n{mark}",
                     f"@ana  {mark}", f"@ana @bea {mark}", f" {mark}"):
            self.assertIsNone(github.signed_factory_of(body), body)
            self.assertEqual(github.factory_of(body), OTHER, body)  # still recognised as Atta

    def test_a_marker_from_a_non_operator_keeps_its_login(self):
        rows = github.filter_comments(
            [{"author": {"login": "extrano"}, "body": signed(OTHER)}], "extrano", "operador")
        self.assertEqual([r["author"] for r in rows], ["extrano"])

    def test_filter_comments_treats_both_forms_as_atta(self):
        rows = github.filter_comments(
            [{"author": {"login": "operador"}, "body": signed(OTHER)},
             {"author": {"login": "operador"}, "body": f"{OLD}\nviejo"},
             {"author": {"login": "autora"}, "body": signed(OTHER)}], "autora", "operador")
        self.assertEqual([r["author"] for r in rows], ["Atta", "Atta", "autora"])

    def test_drop_journal_drops_a_signed_journal(self):
        journal = github.sign("espina", f"{github.JOURNAL_MARKER} job=j episode=1 -->\nB",
                              factory_id=OTHER)
        kept = github.drop_journal([{"body": journal}, {"body": signed(OTHER)}])
        self.assertEqual(kept, [{"body": signed(OTHER)}])

    def test_operator_answer_excludes_both_marked_forms(self):
        import tempfile
        from atta.spine.events import append_event
        for body, counts in ((signed(OTHER), False), (f"{OLD}\nx", False), ("respuesta", True)):
            with tempfile.TemporaryDirectory() as d:
                job_dir = Path(d)
                append_event(job_dir, {"ts": "2000-01-01T00:00:00Z", "job": "j",
                                       "event": "transition", "to": "needs-human"})
                found = feedback.operator_answer(
                    job_dir, "operador", [{"id": 1, "author": {"login": "operador"}, "body": body,
                      "createdAt": "2030-01-01T00:00:00Z"}])
                self.assertEqual(found is not None, counts, body)


class SigningTests(FlowBase):
    def test_comment_command_signs_with_this_checkouts_id(self):
        self.ok("start", "12")
        note = self.tmp / "nota.md"
        note.write_text("Listo.\n", encoding="utf-8")
        self.ok("comment", JID, "--role", "reina", "--file", str(note))
        body = self.state()["comments"][-1]["body"]
        own = (self.jobs_dir / ".factory").read_text(encoding="utf-8").strip()
        self.assertEqual(github.factory_of(body), own)
        self.assertRegex(own, r"\A[0-9a-f]{12}\Z")


class StartRefusalTests(FlowBase):
    def set_comments(self, *comments, number=12):
        st = self.state()
        st["issues"][str(number)]["comments"] = list(comments)
        self.write_state(st)

    def snapshot(self):
        return sorted(str(p.relative_to(self.tmp)) for p in self.jobs_dir.rglob("*")) \
            if self.jobs_dir.exists() else []

    def refusal(self):
        return (f"#12: lo tomó otra fábrica ({OTHER}); en un repositorio corre una sola fábrica. "
                f"{self.recovery()}\n")

    def recovery(self):
        return factory.recovery(self.jobs_dir, self.root)

    def set_permissions(self, **perms):
        st = self.state()
        st["permissions"] = perms
        self.write_state(st)

    def assert_refused(self, *argv):
        before = self.snapshot()
        code, out, err = self.run_cmd(*(argv or ("start", "12")))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, self.refusal())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.list_ids(), [])
        self.assertFalse((self.jobs_dir / ".factory").exists())
        for prefix in (["issue", "edit"], ["issue", "comment"], ["label", "create"]):
            self.assertEqual(self.gh_by(*prefix), [])

    def test_foreign_marker_from_the_operator_refuses_and_writes_nothing(self):
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        self.assert_refused()

    def test_the_recovery_hint_names_the_file_to_restore(self):
        path = str(self.jobs_dir / ".factory")  # the test jobs dir is outside the project root
        self.assertIn(f"Si ese id era de esta fábrica (perdiste {path}), escríbelo en {path} y "
                      "vuelve a intentar.", self.refusal())

    def test_foreign_marker_from_a_third_party_without_write_does_not_block(self):
        self.set_permissions(extrano="read")
        self.set_comments({"author": {"login": "extrano"}, "body": signed(OTHER)})
        self.assertEqual(self.ok("start", "12"), JID + "\n")

    def test_foreign_marker_from_a_collaborator_with_write_refuses(self):
        self.set_permissions(colaboradora="write")
        self.set_comments({"author": {"login": "colaboradora"}, "body": signed(OTHER)})
        self.assert_refused()

    def assert_starts_with(self, body):
        self.set_permissions(operador="admin")
        self.set_comments({"author": {"login": "operador"}, "body": body})
        self.assertEqual(self.ok("start", "12"), JID + "\n")

    def test_marker_inside_a_quote_does_not_block(self):
        self.assert_starts_with(f"> <!-- atta factory={OTHER} -->")

    def test_marker_inside_a_code_fence_does_not_block(self):
        self.assert_starts_with(f"```\n<!-- atta factory={OTHER} -->\n```")

    def test_marker_mid_text_does_not_block(self):
        self.assert_starts_with(f"mira esto <!-- atta factory={OTHER} -->")

    def test_permission_lookup_failure_counts_the_marker_and_says_why(self):
        # no permission entry and a gh that fails on the lookup: refuse, with the reason
        self.set_comments({"author": {"login": "extrano"}, "body": signed(OTHER)})
        with mock.patch.object(github, "can_write", side_effect=github.GhError("HTTP 502")):
            code, out, err = self.run_cmd("start", "12")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("No pude verificar los permisos de @extrano: cuento su marca.", err)
        self.assertTrue(err.endswith(self.recovery() + "\n"), err)

    def test_refusal_reads_the_issue_once_and_comes_before_the_queue_label_check(self):
        st = self.state()
        st["issues"]["12"]["labels"] = []
        self.write_state(st)
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        code, out, err = self.run_cmd("start", "12")
        self.assertEqual((code, out, err), (2, "", self.refusal()))
        self.assertEqual(len(self.gh_by("issue", "view")), 1)

    def test_lost_factory_file_blocks_own_issue_until_the_id_is_restored(self):
        self.ok("start", "12")
        own = factory.get_id(self.jobs_dir)
        machine.advance(self.store, JID, "rejected")
        self.set_comments({"author": {"login": "operador"}, "body": signed(own)})
        (self.jobs_dir / ".factory").unlink()
        code, out, err = self.run_cmd("reopen", "12")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(f"lo tomó otra fábrica ({own})", err)
        self.assertIn(self.recovery(), err)
        (self.jobs_dir / ".factory").write_text(own + "\n", encoding="utf-8")
        self.assertIn("Reabrí #12", self.ok("reopen", "12"))

    def test_foreign_marker_with_a_mention_refuses(self):
        self.set_comments({"author": {"login": "operador"},
                           "body": github.sign("reina", "x", "@autora ", factory_id=OTHER)})
        self.assert_refused()

    def test_triage_and_non_collaborator_do_not_block(self):
        for login in ("tri", "nadie"):
            st = self.state(); st["permissions"] = {"tri": "triage"}; self.write_state(st)
            github.clear_permission_cache()
            self.assertIsNone(factory.foreign([{"author": {"login": login}, "body": signed(OTHER)}],
                                              None, operator="operador", check_write=True))

    def test_reader_marker_then_writer_marker_refuses_with_the_writers_id(self):
        st = self.state(); st["permissions"] = {"colab": "write"}; self.write_state(st)
        second = "e123456789ab"
        self.set_comments({"author": {"login": "lector"}, "body": signed(OTHER)},
                          {"author": {"login": "COLAB"}, "body": signed(second)})
        code, out, err = self.run_cmd("start", "12")
        self.assertEqual(code, 2); self.assertIn(f"({second})", err)
        self.assertFalse(self.jobs_dir.exists() and self.store.list_ids())

    def test_operator_unknown_still_counts_the_operators_marker(self):
        st = self.state(); st["permissions"] = {"operador": "admin"}; self.write_state(st)
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        with mock.patch.object(github, "operator_cached", return_value=None):
            code, _, err = self.run_cmd("start", "12")
        self.assertEqual(code, 2); self.assertIn(f"({OTHER})", err)

    def test_an_unreadable_factory_file_surfaces_the_read_error_and_is_left_alone(self):
        for comments in ([{"author": {"login": "operador"}, "body": signed(OTHER)}], []):
            self.set_comments(*comments)
            (self.jobs_dir / ".factory").mkdir(parents=True, exist_ok=True)
            before = self.snapshot()
            code, out, err = self.run_cmd("start", "12")
            self.assertEqual((code, out), (2, ""), comments)
            self.assertIn("existe pero no se puede leer", err)
            self.assertIn("permisos", err)
            self.assertIn(str(self.jobs_dir / ".factory"), err)
            self.assertNotIn("perdiste", err)
            self.assertEqual(self.snapshot(), before)
            self.assertTrue((self.jobs_dir / ".factory").is_dir())
            self.assertEqual(self.store.list_ids(), [])

    def test_a_clean_start_asks_gh_for_the_user_once(self):
        github.clear_operator_cache()
        self.addCleanup(github.clear_operator_cache)
        self.ok("start", "12")
        self.assertEqual(len(self.gh_by("api", "user")), 1)

    def test_own_marker_does_not_block(self):
        own = factory.get_id(self.jobs_dir)
        self.set_comments({"author": {"login": "operador"}, "body": signed(own)})
        self.assertEqual(self.ok("start", "12"), JID + "\n")
        text = (self.store.job_dir(JID) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("### @Atta\n\n> <!-- atta factory=", text)

    def test_old_marker_does_not_block(self):
        self.set_comments({"author": {"login": "operador"}, "body": f"{OLD}\nviejo"})
        self.assertEqual(self.ok("start", "12"), JID + "\n")
        text = (self.store.job_dir(JID) / "issue.md").read_text(encoding="utf-8")
        self.assertIn("### @Atta\n\n> <!-- atta -->\n> viejo", text)

    def test_issue_without_comments_starts(self):
        self.set_comments()
        self.assertEqual(self.ok("start", "12"), JID + "\n")

    def test_reopen_with_own_comments_still_works(self):
        self.ok("start", "12")
        own = factory.get_id(self.jobs_dir)
        machine.advance(self.store, JID, "rejected")
        self.set_comments({"author": {"login": "operador"}, "body": signed(own)})
        self.assertIn("Reabrí #12", self.ok("reopen", "12"))

    def test_reopen_with_another_factorys_comment_refuses(self):
        self.ok("start", "12")
        machine.advance(self.store, JID, "rejected")
        self.set_comments({"author": {"login": "operador"}, "body": signed(OTHER)})
        before = self.snapshot()
        code, out, err = self.run_cmd("reopen", "12")
        self.assertEqual((code, out, err), (2, "", self.refusal()))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.list_ids(), [JID])


if __name__ == "__main__":
    unittest.main()
