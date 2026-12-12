"""S1: an answer that approves without changes sends the job to merge, not back to build."""

import contextlib
import io
import json
import unittest

import support  # noqa: F401
from support import TempDirMixin

from atta.spine import cli, feedback, machine
from atta.spine.events import read_events

JID = "12-agregar-exportacion-a-csv"
L2 = ("Sí, confirmo. Los 7 casos «Bien» quedan con pendingTask: \"T3\". "
      "No hace falta otra ronda: el PR #104 se fusiona tal cual.")
# The full answer of clonai-soporte #97 (feedback-2.md): it describes a future change («se les quita
# la marca») and ends with an explicit «se fusiona tal cual».
L2_FULL = ("Sí, confirmo. Los 7 casos «Bien» (3, 4, 10, 15, 16, 17 y 22) quedan con pendingTask: \"T3\", "
           "igual que los otros 15. El «Bien» del informe era el resultado final según CS; con las "
           "expectativas estrictas (sin preguntas prohibidas, máximo 2 preguntas y severidad correcta) "
           "ninguno las cumple hoy. Cuando aterrice #100 (T3) deben pasar y se les quita la marca. No "
           "hace falta otra ronda: el PR #104 se fusiona tal cual.")
# The same answer as stored in feedback-2.md, pasted from a terminal with «│» line wraps.
L2_PASTED = L2_FULL.replace(" del informe", "\n │ del informe").replace(
    " severidad", "\n │ severidad").replace(" ronda:", "\n │ ronda:")
APPROVALS = ["APPROVE", "approve", "Approve", " approve ", "Approve\n", "\n  APPROVE\n\n",
             "APPROVE\nPREVENTION: corrige siempre los nombres",
             "PREVENTION: usa nombres claros\napprove"]
# L7: only an answer that is exactly APPROVE approves; every phrase, note or trailing text is a change
# request (build), however clear it sounds. The verifier's cases (L6) are all here.
CHANGES = [L2, L2_FULL, L2_PASTED, "aprobado", "Aprobado.", "fusiónalo así", "Fusionalo asi", "ok, merge",
           "Ok, mergéalo", "approve: todo bien", "APPROVE: nota", "APPROVE.", "APPROVE!",
           "APPROVE ✅", "✅ APPROVE", "APPROVE\ncambia el nombre", "Approve: no, cambia el nombre",
           "APPROVE APPROVE", "approved", "APPROVED", "Sí, apruebo. Sin cambios.",
           "lgtm", "Confirmo, no hace falta otra ronda.", "Aprobado, sin cambios.",
           "Listo, fusiónalo tal cual.", "aprobado pero cambia el nombre de la función",
           "ok, merge, pero agrega un test", "no lo fusiones", "no aprobado",
           "ok", "sí", "¿puedes fusionarlo?", "el merge falló porque el CI está rojo",
           "Sí, confirmo, pero falta un caso: agrégalo.", "Usa CSV separado por ;",
           "Aprobado, pero antes de fusionar revisa los nombres.", "otra ronda, por favor",
           "No se fusiona tal cual: falta un caso.", "Cambia el título y después se fusiona tal cual.",
           "No hace falta otra ronda, pero ajusta el título.",
           "Confirmo, usa CSV separado por ;", "Sí, confirmo: opción B.",
           "Aprobado. Actualiza el README.", "Fusiónalo cuando pase el CI.",
           "Aprobado si subes la cobertura.", "Jamás se fusiona tal cual.",
           "ok, don't merge", "si lo fusionas se rompe todo", "❌ aprobado", "",
           "  ", "PREVENTION: x"]


class IsApprovalTest(unittest.TestCase):
    def test_only_the_exact_word_approves(self):
        for text in APPROVALS:
            self.assertTrue(feedback.is_approval(text), repr(text))

    def test_everything_else_is_a_change_request(self):
        for text in CHANGES:
            self.assertFalse(feedback.is_approval(text), repr(text))


class HelpTextTest(unittest.TestCase):
    def test_help_says_how_to_approve_without_changes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["feedback", "--help"]), 0)
        text = " ".join(out.getvalue().split())
        self.assertIn("Para fusionar sin cambios, responde solo `APPROVE`.", text)
        self.assertNotIn("«aprobado»", text)


class ApprovalRoutingTest(TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.jobs = self.tmp / "jobs"
        self.assertEqual(self.main("create", "12", "--title", "Agregar exportación a CSV")[0], 0)
        self.dir = self.jobs / JID

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--jobs-dir", str(self.jobs), *args])
        return code, out.getvalue(), err.getvalue()

    def waiting(self, escalated_from="review", pr=104, **extra):
        path = self.dir / "job.json"
        job = json.loads(path.read_text(encoding="utf-8"))
        job.update(stage="needs-human", pr=pr, **extra)
        if escalated_from:
            job["escalated_from"] = escalated_from
        path.write_text(json.dumps(job), encoding="utf-8")

    def job(self):
        return json.loads((self.dir / "job.json").read_text(encoding="utf-8"))

    def test_approving_answer_goes_to_approve_with_a_human_decision(self):
        self.waiting()
        code, out, err = self.main("feedback", JID, "APPROVE")
        self.assertEqual((code, err), (0, ""), out)
        job = self.job()
        self.assertEqual(job["stage"], "approve")
        self.assertEqual((job["total_rounds"], job.get("human_rounds", 0)), (0, 0))
        self.assertEqual((self.dir / "feedback-1.md").read_text(encoding="utf-8"), "APPROVE")
        decision = (self.dir / "decision.md").read_text(encoding="utf-8")
        self.assertTrue(decision.startswith("APPROVE\n"))
        self.assertIn("Aprobado por", decision)
        last = [e for e in read_events(self.dir) if "from" in e][-1]
        self.assertEqual((last["from"], last["to"]), ("needs-human", "approve"))

    def test_every_stage_after_review_routes_to_approve(self):
        for stage in ("review", "approve", "merging", "awaiting-merge"):
            self.waiting(escalated_from=stage)
            self.assertEqual(self.main("feedback", JID, "APPROVE")[0], 0)
            self.assertEqual(self.job()["stage"], "approve", stage)
            (self.dir / "decision.md").unlink()

    def test_a_phrase_that_approves_goes_to_build_with_a_human_round(self):
        for n, text in enumerate((L2, "aprobado", "APPROVE: todo bien"), 1):
            self.waiting(human_rounds=n - 1)
            self.assertEqual(self.main("feedback", JID, text)[0], 0)
            job = self.job()
            self.assertEqual((job["stage"], job["human_rounds"]), ("build", n), text)
            self.assertFalse((self.dir / "decision.md").exists())

    def test_change_request_still_goes_to_build_as_a_human_round(self):
        self.waiting()
        self.assertEqual(self.main("feedback", JID, "APPROVE pero cambia el nombre")[0], 0)
        job = self.job()
        self.assertEqual((job["stage"], job["human_rounds"]), ("build", 1))
        self.assertFalse((self.dir / "decision.md").exists())

    def test_approval_does_not_skip_build_or_gate_when_the_job_was_not_reviewed(self):
        for stage in ("build", "gate", "spec-review", None):
            self.waiting(escalated_from=stage)
            self.assertEqual(self.main("feedback", JID, "APPROVE")[0], 0)
            self.assertEqual(self.job()["stage"], "build", stage)
            self.assertFalse((self.dir / "decision.md").exists())

    def test_approval_without_a_pr_goes_to_build(self):
        self.waiting(pr=None)
        self.assertEqual(self.main("feedback", JID, "APPROVE")[0], 0)
        self.assertEqual(self.job()["stage"], "build")

    def test_machine_refuses_needs_human_to_approve_for_an_unreviewed_job(self):
        self.waiting(escalated_from="gate")
        with self.assertRaises(machine.Refused):
            machine.check(self.job(), "approve")
        self.waiting(escalated_from="review", pr=None)
        with self.assertRaises(machine.Refused):
            machine.check(self.job(), "approve")
        self.waiting(escalated_from="review")
        machine.check(self.job(), "approve")

    def test_preserve_plain_answer_still_goes_to_build(self):
        self.waiting()
        code, out, err = self.main("feedback", JID, "Usa CSV separado por ;")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.job()["stage"], "build")
        self.assertEqual((self.dir / "feedback-1.md").read_bytes(), b"Usa CSV separado por ;")


if __name__ == "__main__":
    unittest.main()
