"""`atta feedback` (S2): the human's text goes unchanged to feedback-<k>.md and the job moves to build."""

import contextlib
import io
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import TempDirMixin, snapshot

from atta.spine import cli, feedback

TITLE = "Agregar exportación a CSV"
JID = "12-agregar-exportacion-a-csv"
JID2 = "13-otro-job"


class FeedbackTest(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jobs = self.tmp / "jobs"
        self.assertEqual(self.main("create", "12", "--title", TITLE)[0], 0)
        self.dir = self.jobs / JID

    def main(self, *args, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        patches = [contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)]
        if stdin is not None:
            patches.append(mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin),
                                                                    encoding="utf-8",
                                                                    newline="")))
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            code = cli.main(["--jobs-dir", str(self.jobs), *args])
        return code, out.getvalue(), err.getvalue()

    def set_stage(self, stage, jid=JID):
        path = self.jobs / jid / "job.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job["stage"] = stage
        path.write_text(json.dumps(job), encoding="utf-8")

    def tree(self, jid=JID):
        d = self.jobs / jid
        # Lock bookkeeping (the job .lock and the submission gate) is not job content.
        return {p.name: snapshot(p) for p in sorted(d.iterdir())
                if p.name not in (".lock", feedback.GATE_DIR)}

    def waiting(self):
        self.set_stage("needs-human")

    def test_numbering_1_2_3(self):
        for k in (1, 2, 3):
            self.waiting()
            code, out, err = self.main("feedback", JID, f"respuesta {k}")
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(out.count("\n"), 1)
            self.assertIn(f"feedback-{k}.md", out)
            self.assertEqual((self.dir / f"feedback-{k}.md").read_text(encoding="utf-8"),
                             f"respuesta {k}")

    def test_numbering_skips_to_after_the_highest(self):
        (self.dir / "feedback-4.md").write_text("x", encoding="utf-8")
        self.waiting()
        self.assertEqual(self.main("feedback", JID, "hola")[0], 0)
        self.assertEqual((self.dir / "feedback-5.md").read_bytes(), b"hola")

    def test_text_byte_for_byte_argument(self):
        text = "Sí: «comillas» y acentos ñ  \nsegunda línea  \n\n  tercera\t"
        self.waiting()
        self.assertEqual(self.main("feedback", JID, text)[0], 0)
        self.assertEqual((self.dir / "feedback-1.md").read_bytes(), text.encode("utf-8"))

    def test_text_byte_for_byte_stdin(self):
        text = "Sí «comillas»\r\nlínea 2  \n\n$HOME `x` 'y' \"z\"\n"
        self.waiting()
        code, out, err = self.main("feedback", JID, "-", stdin=text.encode("utf-8"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.dir / "feedback-1.md").read_bytes(), text.encode("utf-8"))

    def test_text_byte_for_byte_from_file(self):
        text = "Línea con acento é  \nfinal sin newline"
        src = self.tmp / "answer.txt"
        src.write_bytes(text.encode("utf-8"))
        self.waiting()
        code, out, err = self.main("feedback", JID, "--from-file", str(src))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.dir / "feedback-1.md").read_bytes(), text.encode("utf-8"))

    def test_stage_after_success_equals_advance_build(self):
        self.assertEqual(self.main("create", "13", "--title", "Otro job")[0], 0)
        self.waiting()
        self.set_stage("needs-human", JID2)
        self.assertEqual(self.main("advance", JID2, "build")[0], 0)
        code, out, err = self.main("feedback", JID, "dale")
        self.assertEqual(code, 0)
        a = json.loads((self.dir / "job.json").read_text(encoding="utf-8"))
        b = json.loads((self.jobs / JID2 / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(a["stage"], "build")
        for key in ("stage", "total_rounds", "gate_rounds", "review_rounds", "sync_attempts"):
            self.assertEqual(a[key], b[key], key)
        ev = lambda d: [(e["from"], e["to"]) for e in
                        map(json.loads, (d / "events.jsonl").read_text().splitlines())]
        self.assertEqual(ev(self.dir), ev(self.jobs / JID2))

    def test_refused_stages_change_nothing(self):
        cases = {
            "intake": "no espera feedback",
            "build": "no espera feedback",
            "merged": "no espera feedback",
            "needs-info": "responde en el issue",
            "awaiting-merge": "revise y mergee el PR",
        }
        for stage, hint in cases.items():
            with self.subTest(stage=stage):
                self.set_stage(stage)
                before = self.tree()
                code, out, err = self.main("feedback", JID, "hola")
                self.assertEqual((code, out), (2, ""))
                self.assertIn(hint, err)
                self.assertIn(JID, err)
                self.assertEqual(self.tree(), before)

    def test_needs_info_points_to_the_issue(self):
        self.set_stage("needs-info")
        _, _, err = self.main("feedback", JID, "hola")
        self.assertEqual(err, f"El job {JID} espera a quien abrió el issue: responde en el "
                              f"issue de GitHub y luego corre `atta refresh {JID}`.\n")

    def test_empty_text_refused(self):
        self.waiting()
        before = self.tree()
        empty = self.tmp / "empty.txt"
        empty.write_text(" \n\t\n", encoding="utf-8")
        for argv, stdin in ((("feedback", JID, "   "), None), (("feedback", JID, "-"), b" \n"),
                            (("feedback", JID, "--from-file", str(empty)), None),
                            (("feedback", JID), None)):
            with self.subTest(argv=argv):
                code, out, err = self.main(*argv, stdin=stdin)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.strip())
                self.assertEqual(self.tree(), before)

    def test_missing_or_invalid_file_and_non_utf8_refused(self):
        self.waiting()
        before = self.tree()
        bad = self.tmp / "bad.bin"
        bad.write_bytes(b"\xff\xfe\x00")
        for argv in (("--from-file", str(self.tmp / "nope.txt")), ("--from-file", str(bad))):
            code, out, err = self.main("feedback", JID, *argv)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.strip())
            self.assertEqual(self.tree(), before)

    def test_invalid_and_unknown_job(self):
        code, out, err = self.main("feedback", "../x", "hola")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Id de job inválido", err)
        code, out, err = self.main("feedback", "99-no-existe", "hola")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "No existe el job 99-no-existe.\n")
        self.assertFalse((self.jobs / "99-no-existe").exists())

    def test_failed_advance_removes_the_file(self):
        self.waiting()
        with mock.patch("atta.spine.machine.advance", side_effect=RuntimeError("boom")):
            before = self.tree()
            with self.assertRaises(RuntimeError):
                self.main("feedback", JID, "hola")
        self.assertEqual(self.tree(), before)

    def test_concurrent_writes_get_distinct_numbers(self):
        from atta.spine.lock import job_lock
        results = []

        def one(i):
            with job_lock(self.dir):
                results.append(feedback.write_next(self.dir, f"texto {i}"))

        threads = [threading.Thread(target=one, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(p.name for p in results),
                         [f"feedback-{k}.md" for k in range(1, 9)])
        self.assertEqual({p.read_text(encoding="utf-8") for p in results},
                         {f"texto {i}" for i in range(8)})

    def test_concurrent_commands_only_one_moves_the_job(self):
        self.waiting()
        codes = []
        threads = [threading.Thread(target=lambda i=i: codes.append(
            cli.main(["--jobs-dir", str(self.jobs), "feedback", JID, f"r{i}"])))
            for i in range(4)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sorted(codes), [0, 2, 2, 2])
        self.assertEqual(sorted(p.name for p in self.dir.glob("feedback-*.md")), ["feedback-1.md"])


if __name__ == "__main__":
    unittest.main()
