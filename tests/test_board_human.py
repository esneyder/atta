"""El hormiguero, panel «te necesita» (T7, S9): la causa, la pregunta y las acciones de un job en
needs-human, y los tres botones que actúan (rechazar, reintentar el Filtro, reintentar la
entrega)."""

import http.client
import json
import os
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import support  # noqa: F401
from support import TempDirMixin

from atta.spine import board, machine
from atta.spine.lock import LockTimeout

NOW = datetime(2025, 6, 6, 12, 0, 0, tzinfo=timezone.utc)
ENTER = "2025-06-05T09:00:00Z"   # the job enters the stage that sent it to a person
HUMAN = "2025-06-05T09:30:00Z"   # ... and leaves for needs-human
ENTER_TS = datetime(2025, 6, 5, 9, 0, 0, tzinfo=timezone.utc).timestamp()
JID = "7-caso"

REVIEW_CHANGES = ("VERDICT: CHANGES\n\n## Summary\n\nFalta validar el tamaño.\n\n"
                  "- [major] `app.py:3` sin validar\n\nPREVENTION: valida siempre el tamaño.\n")
REFUTE_OK = "REFUTE: UPHELD\n\n## Summary\n\nEl hallazgo se mantiene: app.py:3 sigue sin validar.\n"


def make_job(root, origin, files, *, stale=(), events=True, **fields):
    """A needs-human job whose last transition is `origin → needs-human`. `files` maps a
    relative path to its text, written during the stage; `stale` ones are older than the entry."""
    jobs = Path(root) / "jobs"
    jdir = jobs / JID
    jdir.mkdir(parents=True)
    job = {"id": JID, "issue": 7, "title": "Caso", "issue_url": "https://github.com/c/t/issues/7",
           "pr": 9, "pr_url": "https://github.com/c/t/pull/9", "branch": "atta/7-caso",
           "worktree": None, "stage": "needs-human", "stage_since": HUMAN, "review_rounds": 1,
           "gate_rounds": 1, "sync_attempts": 0, "total_rounds": 1, "max_total_rounds": 6,
           "intake": {"risk": "low", "surfaces": [], "decision": "ACCEPT"}, "agents": {},
           "started": ENTER, "ended": None, "cost_usd": 0}
    job.update(fields)
    (jdir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    if events:
        lines = [{"ts": ENTER, "job": JID, "from": "x", "to": origin},
                 {"ts": HUMAN, "job": JID, "from": origin, "to": "needs-human"}]
        (jdir / "events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in lines) + "\n", encoding="utf-8")
    for rel, text in files.items():
        path = jdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        age = -3600 if rel in stale else 600
        os.utime(path, (ENTER_TS + age, ENTER_TS + age))
    return jobs


def human_of(jobs):
    payload = board.jobs_payload(jobs, NOW)
    return payload["jobs"][0]


def tree(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(Path(path).rglob("*"))
            if p.is_file() and p.name != ".lock"}


class CauseTests(TempDirMixin, unittest.TestCase):
    def check(self, origin, files, cause, title, question=None, artifact=None, actions=None,
              reply_ok=True, reason=None, **kw):
        jobs = make_job(self.tmp, origin, files, **kw)
        job = human_of(jobs)
        h = job["human"]
        self.assertEqual((h["cause"], h["title"]), (cause, title))
        self.assertEqual(job["human_reason"], reason or title)
        if question is not None:
            self.assertEqual(h["question"], question)
        self.assertEqual(h["artifact"], artifact)
        self.assertEqual(h["reply"]["ok"], reply_ok)
        self.assertTrue(h["reply"]["label"])
        got = [a["id"] for a in h["actions"]]
        self.assertEqual(got, actions if actions is not None else ["reject"])
        for a in h["actions"]:
            self.assertTrue(a["label"] and a["confirm"])
        return h

    def test_reina_question_why_and_summary(self):
        h = self.check("approve", {"decision.md": (
            "ESCALATE\n\n## Summary\n\nLa Reina lo deja en tus manos: hay una migración.\n\n"
            "## Why\n\n- migrations/001.sql crea una tabla.\n\n## Question\n\n"
            "¿Apruebas aplicar la migración en producción?\n")},
            "reina_escalates", "La Reina necesita una decisión",
            "¿Apruebas aplicar la migración en producción?", "decision.md",
            reason="La Reina lo deja en tus manos: hay una migración.")
        self.assertIn("hay una migración", h["why"])
        self.assertIn("migrations/001.sql", h["why"])

    def test_reina_without_question_uses_the_summary(self):
        self.check("approve", {"decision.md": "ESCALATE\n\n## Summary\n\nRiesgo alto.\n"},
                   "reina_escalates", "La Reina necesita una decisión", "Riesgo alto.",
                   "decision.md", reason="Riesgo alto.")

    def test_merge_failed_with_the_decision_renamed(self):
        files = {"merge.md": "MERGE: FAIL\n\n## Summary\n\nEl merge falló: conflicto en app.py.\n",
                 "decision-1.md": "APPROVE\n\n## Summary\n\nTodo bien.\n"}
        h = self.check("merging", files, "merge_failed", "El merge falló",
                       "El merge falló: conflicto en app.py.", "merge.md")
        self.assertIn("Cortadora", h["reply"]["label"])

    def test_handoff_failed_offers_a_disabled_retry_when_recovery_does_not_apply(self):
        jobs = make_job(self.tmp, "approve", {
            "handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar la rama.\n"})
        h = human_of(jobs)["human"]
        self.assertEqual((h["cause"], h["title"], h["question"], h["artifact"]),
                         ("handoff_failed", "La entrega al PR falló",
                          "No pude empujar la rama.", "handoff.md"))
        retry = next(a for a in h["actions"] if a["id"] == "retry-handoff")
        self.assertFalse(retry["available"])
        self.assertTrue(retry["reason"])

    def test_handoff_failed_retry_is_available_when_recovery_applies(self):
        jobs = make_job(self.tmp, "approve", {
            "handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar la rama.\n"})
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc123", None)):
            h = human_of(jobs)["human"]
        self.assertEqual([(a["id"], a["available"]) for a in h["actions"]],
                         [("retry-handoff", True), ("reject", True)])

    def test_gate_config(self):
        h = self.check("gate", {"round-2/checks.md": (
            "GATE: FAIL\nCOMMIT: abc\nKIND: config\n\n## Summary\n\nEl check «tests» no "
            "existe en checks.json.\n")},
            "gate_config", "El Filtro está mal configurado",
            "El check «tests» no existe en checks.json.", "round-2/checks.md",
            ["retry-gate", "reject"], reply_ok=False,
            gate_failure={"kind": "config", "reason": "falta tests"})
        self.assertIn("configuración", h["why"])
        self.assertIn("Reintentar el Filtro", h["reply"]["label"])

    def test_gate_config_ignores_a_newer_passing_report(self):  # CI: fresh copied round-2 PASS
        self.check("gate", {
            "round-1/checks.md": ("GATE: FAIL\nCOMMIT: abc\nKIND: config\n\n## Summary\n\n"
                                  "El check «tests» no existe en checks.json.\n"),
            "round-2/checks.md": "GATE: PASS\nCOMMIT: def\n\n## Summary\n\nEl Filtro pasó.\n"},
            "gate_config", "El Filtro está mal configurado",
            "El check «tests» no existe en checks.json.", "round-1/checks.md",
            ["retry-gate", "reject"], reply_ok=False,
            gate_failure={"kind": "config", "reason": "falta tests"})

    def test_gate_base(self):
        h = self.check("gate", {"round-1/checks.md": (
            "GATE: FAIL\nCOMMIT: abc\nKIND: base\n\n## Summary\n\nTodos los checks que "
            "fallan ya fallaban en la base.\n")},
            "gate_base", "La base está en rojo",
            "Todos los checks que fallan ya fallaban en la base.", "round-1/checks.md",
            ["retry-gate", "reject"], reply_ok=False,
            gate_failure={"kind": "base", "reason": "base roja"})
        self.assertIn("la base está en rojo", h["why"])

    def test_gate_env(self):
        h = self.check("gate", {"round-1/checks.md": (
            "GATE: FAIL\nCOMMIT: abc\nKIND: env\n\n## Summary\n\nEl check «tests» agotó el "
            "tiempo también al reintentar.\n")},
            "gate_env", "El entorno impidió correr el Filtro",
            "El check «tests» agotó el tiempo también al reintentar.", "round-1/checks.md",
            ["retry-gate", "reject"], reply_ok=False,
            gate_failure={"kind": "env", "reason": "tests: timeout"})
        self.assertIn("entorno", h["why"])
        self.assertIn("no gasta ronda", h["why"])

    def test_gate_failure_is_exposed(self):
        jobs = make_job(self.tmp, "gate", {"round-1/checks.md": "GATE: FAIL\n\n## Summary\n\nx\n"},
                        gate_failure={"kind": "config", "reason": "falta tests", "extra": 1})
        self.assertEqual(human_of(jobs)["gate_failure"], {"kind": "config", "reason": "falta tests"})

    def test_rounds_exhausted_from_the_gate(self):
        h = self.check("gate", {"round-3/checks.md": (
            "GATE: FAIL\nCOMMIT: abc\nKIND: code\n\n## Summary\n\nFallan 2 tests.\n")},
            "rounds_exhausted", "Se acabaron las rondas", "Fallan 2 tests.", "round-3/checks.md",
            gate_rounds=3)
        self.assertIn("Tres rondas", h["why"])

    def test_rounds_exhausted_from_the_review_quotes_the_refutation(self):
        files = {"round-2/review-code.md": REVIEW_CHANGES, "round-2/refute.md": REFUTE_OK}
        self.check("review", files, "rounds_exhausted", "Se acabaron las rondas",
                   "El hallazgo se mantiene: app.py:3 sigue sin validar.", "round-2/refute.md",
                   total_rounds=6)

    def test_rounds_exhausted_counts_only_automatic_rounds(self):
        # S1: rounds a person opened do not spend the cap, so the panel counts them apart.
        files = {"round-2/review-code.md": REVIEW_CHANGES, "round-2/refute.md": REFUTE_OK}
        h = self.check("review", files, "rounds_exhausted", "Se acabaron las rondas",
                       "El hallazgo se mantiene: app.py:3 sigue sin validar.", "round-2/refute.md",
                       total_rounds=8, human_rounds=2)
        self.assertIn("(6 de 6 rondas totales, más 2 que abrieron tus respuestas)", h["why"])

    def test_reply_claims_a_human_round_only_when_the_answer_opens_one(self):
        files = {"round-2/review-code.md": REVIEW_CHANGES, "round-2/refute.md": REFUTE_OK}
        h = self.check("review", files, "rounds_exhausted", "Se acabaron las rondas",
                       artifact="round-2/refute.md", total_rounds=6, escalated_from="review")
        self.assertIn("abre una ronda propia", h["reply"]["label"])

    def test_cap_of_the_vigia_does_not_claim_a_human_round(self):
        h = self.check("spec-review", {"spec-review.md": "VERDICT: REVISE\n\n## Summary\n\nX.\n"},
                       "spec_revise_cap", "La Vigía pidió demasiados cambios al spec",
                       artifact="spec-review.md", spec_reviews=3, escalated_from="spec-review")
        self.assertNotIn("abre una ronda propia", h["reply"]["label"])

    def test_stage_timeout_from_the_vigia_does_not_claim_a_human_round(self):
        jobs = make_job(self.tmp, "spec-review", {"stage-timeout.md": "Se acabó el tiempo."},
                        escalated_from="spec-review")
        job = human_of(jobs)
        self.assertNotIn("abre una ronda propia", job["human"]["reply"]["label"])
        self.assertEqual((job["escalated_from"], job["human_round"]), ("spec-review", False))

    def test_gate_config_panel_does_not_claim_a_human_round(self):
        h = self.check("gate", {"round-2/checks.md": "GATE: FAIL\nCOMMIT: abc\nKIND: config\n"},
                       "gate_config", "El Filtro está mal configurado", reply_ok=False,
                       artifact="round-2/checks.md",
                       actions=["retry-gate", "reject"], escalated_from="gate",
                       gate_failure={"kind": "config", "reason": "falta tests"})
        self.assertNotIn("abre una ronda propia", h["reply"]["label"])

    def test_vigia_revise_cap(self):
        h = self.check("spec-review", {"spec-review.md": (
            "VERDICT: REVISE\n\n## Summary\n\nEl spec no dice qué pasa con archivos vacíos.\n")},
            "spec_revise_cap", "La Vigía pidió demasiados cambios al spec",
            "El spec no dice qué pasa con archivos vacíos.", "spec-review.md", spec_reviews=3)
        self.assertIn("tres veces", h["why"])

    def test_cortadora_blocked(self):
        self.check("build", {"round-1/build.md": (
            "STATUS: BLOCKED\n\n## Summary\n\nNo pude seguir.\n\n## Blocked\n\n"
            "- El spec pide dos cosas incompatibles; necesito que elijas una.\n")},
            "build_blocked", "La Cortadora está bloqueada",
            "- El spec pide dos cosas incompatibles; necesito que elijas una.",
            "round-1/build.md")

    def test_build_missing(self):
        self.check("build", {"build-missing.md": (
            "La Cortadora terminó dos veces sin escribir round-1/build.md; revisa el worktree.\n")},
            "build_missing", "La Cortadora terminó sin escribir su informe",
            "La Cortadora terminó dos veces sin escribir round-1/build.md; revisa el worktree.",
            "build-missing.md")

    def test_build_malformed(self):
        h = self.check("build", {"round-1/build.md": "Terminé todo.\n\n## Summary\n\nListo.\n"},
                       "build_malformed", "El informe de la Cortadora no cumple el formato",
                       artifact="round-1/build.md")
        self.assertIn("STATUS: DONE", h["question"])

    def test_review_missing(self):
        self.check("review", {"review-missing.md": (
            "La reviewer code terminó dos veces sin escribir round-1/review-code.md.\n")},
            "review_missing", "Una revisora no escribió su revisión",
            "La reviewer code terminó dos veces sin escribir round-1/review-code.md.",
            "review-missing.md")

    def test_review_malformed(self):
        h = self.check("review", {"round-1/review-code.md": "Todo bien.\n"},
                       "review_malformed", "La revisión de code no sigue el formato",
                       artifact="round-1/review-code.md")
        self.assertIn("VERDICT", h["question"])

    def test_refute_malformed(self):
        files = {"round-1/review-code.md": REVIEW_CHANGES,
                 "round-1/refute.md": "no sé\n", "round-1/refute-retry.md": "tampoco\n"}
        h = self.check("review", files, "refute_malformed", "El Refutador no siguió el formato",
                       artifact="round-1/refute-retry.md")
        self.assertIn("REFUTE", h["question"])

    def test_stage_timeout(self):
        text = ("Un agente no terminó dentro del límite de la etapa build y su reintento "
                "tampoco. Te lo dejamos a ti.\n\n- atta-cortadora (m): 4000 s de 3600 s.\n")
        self.check("build", {"stage-timeout.md": text}, "stage_timeout",
                   "Un agente no terminó a tiempo", text.strip(), "stage-timeout.md")

    def test_unknown_origin_still_asks_something(self):
        jobs = make_job(self.tmp, "approve", {}, events=False)
        h = human_of(jobs)["human"]
        self.assertEqual(h["cause"], "unknown")
        self.assertTrue(h["question"])
        self.assertEqual([a["id"] for a in h["actions"]], ["reject"])

    def test_a_stale_decision_from_an_earlier_episode_is_ignored(self):
        files = {"decision.md": "ESCALATE\n\n## Summary\n\nPregunta de la vuelta anterior.\n",
                 "merge.md": "MERGE: FAIL\n\n## Summary\n\nEl merge falló: base movida.\n"}
        h = self.check("merging", files, "merge_failed", "El merge falló",
                       "El merge falló: base movida.", "merge.md", stale=("decision.md",))
        self.assertNotIn("anterior", json.dumps(h))

    def test_every_stale_artifact_is_ignored(self):
        files = {"round-1/build.md": "STATUS: BLOCKED\n\n## Blocked\n\n- viejo\n",
                 "stage-timeout.md": "viejo\n"}
        jobs = make_job(self.tmp, "build", files, stale=tuple(files))
        self.assertEqual(human_of(jobs)["human"]["cause"], "unknown")

    def test_non_human_jobs_have_no_panel(self):
        jobs = make_job(self.tmp, "gate", {}, stage="build")
        job = human_of(jobs)
        self.assertIsNone(job["human"])
        self.assertIsNone(job["human_reason"])


class VerificationFindingTests(TempDirMixin, unittest.TestCase):
    def test_handoff_failure_as_the_flow_writes_it_is_handoff_failed(self):  # B1
        files = {"handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar.\n",
                 "merge.md": "MERGE: FAIL\n\n## Summary\n\nNo pude empujar.\n",
                 "decision-1.md": "APPROVE\n\n## Summary\n\nOk.\n"}
        jobs = make_job(self.tmp, "approve", files)
        d = jobs / JID
        os.utime(d / "merge.md", (ENTER_TS + 601, ENTER_TS + 601))
        h = human_of(jobs)["human"]
        self.assertEqual((h["cause"], h["title"]), ("handoff_failed", "La entrega al PR falló"))
        retry = next(a for a in h["actions"] if a["id"] == "retry-handoff")
        self.assertFalse(retry["available"])
        self.assertTrue(retry["reason"])

    def test_a_later_merge_failure_in_the_same_episode_is_still_a_merge_failure(self):
        files = {"handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nViejo.\n",
                 "merge.md": "MERGE: FAIL\n\n## Summary\n\nConflicto.\n"}
        jobs = make_job(self.tmp, "merging", files)
        os.utime(jobs / JID / "merge.md", (ENTER_TS + 900, ENTER_TS + 900))
        self.assertEqual(human_of(jobs)["human"]["cause"], "merge_failed")

    def test_reply_label_names_retry_only_when_the_button_exists(self):  # B2
        jobs = make_job(self.tmp, "merging", {
            "merge.md": "MERGE: FAIL\n\n## Summary\n\nEl Filtro no pasó: el worktree tiene "
                        "cambios sin commitear.\n", "decision-1.md": "APPROVE\n"})
        h = human_of(jobs)["human"]
        self.assertEqual([a["id"] for a in h["actions"]], ["reject"])
        self.assertNotIn("Reintentar la entrega", h["reply"]["label"])
        self.assertIn("rechaza", h["why"].lower())
        self.assertIn("Cortadora", h["why"])

    def test_reply_label_mentions_retry_when_it_is_available(self):
        jobs = make_job(self.tmp, "approve", {
            "handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar.\n"})
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc", None)):
            h = human_of(jobs)["human"]
        self.assertIn("Reintentar la entrega", h["reply"]["label"])

    def test_refute_retry_with_a_valid_header_but_broken_body_is_malformed(self):  # B3
        files = {"round-1/review-code.md": REVIEW_CHANGES, "round-1/refute.md": "no sé\n",
                 "round-1/refute-retry.md": "REFUTE: UPHELD\n\nsin summary ni veredictos\n"}
        jobs = make_job(self.tmp, "review", files)
        h = human_of(jobs)["human"]
        self.assertEqual((h["cause"], h["title"], h["artifact"]),
                         ("refute_malformed", "El Refutador no siguió el formato",
                          "round-1/refute-retry.md"))

    def test_a_well_formed_refute_retry_is_not_malformed(self):
        files = {"round-1/review-code.md": REVIEW_CHANGES, "round-1/refute.md": "no sé\n",
                 "round-1/refute-retry.md": (
                     "REFUTE: UPHELD\n\n## Summary\n\nSe mantiene.\n\n"
                     "- UPHELD code `app.py:3`\n")}
        jobs = make_job(self.tmp, "review", files)
        self.assertEqual(human_of(jobs)["human"]["cause"], "rounds_exhausted")

    def test_subtitle_keeps_the_specific_reina_reason(self):  # B4
        jobs = make_job(self.tmp, "approve", {
            "decision.md": "ESCALATE\n\n## Summary\n\nLa Reina lo deja en tus manos.\n"})
        j = human_of(jobs)
        self.assertEqual(j["human_reason"], "La Reina lo deja en tus manos.")
        self.assertNotIn("_reason", j["human"])
        jobs2 = make_job(Path(self.tmp) / "o", "gate", {"round-1/checks.md": "GATE: FAIL\n"},
                         gate_failure={"kind": "config", "reason": "x"})
        self.assertEqual(human_of(jobs2)["human_reason"], "El Filtro está mal configurado")

    def test_a_fresh_decision_that_is_not_approve_or_escalate_has_its_own_cause(self):
        jobs = make_job(self.tmp, "approve", {
            "decision.md": "REJECT\n\n## Summary\n\nNo cumple el spec.\n"})
        h = human_of(jobs)["human"]
        self.assertEqual((h["cause"], h["artifact"], h["question"]),
                         ("reina_declined", "decision.md", "No cumple el spec."))
        self.assertEqual(h["title"], "La Reina no aprobó el cambio")

    def test_a_handoff_result_older_than_the_episode_is_not_shown(self):
        jobs = make_job(self.tmp, "approve", {
            "handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar.\n"})
        key = board._run_key(jobs / JID)
        self.addCleanup(board._HANDOFF_RUNS.clear)
        board._HANDOFF_RUNS[key] = {"state": "failed", "message": "viejo", "at": ENTER_TS - 100}
        self.assertNotIn("handoff_run", human_of(jobs)["human"])
        board._HANDOFF_RUNS[key] = {"state": "failed", "message": "nuevo", "at": ENTER_TS + 700}
        self.assertEqual(human_of(jobs)["human"]["handoff_run"],
                         {"state": "failed", "message": "nuevo"})


class Server:
    def setUp(self):
        super().setUp()
        self.runs = []

    def start(self, jobs, **kw):
        self.server = board.make_server(jobs, host="127.0.0.1", port=0, now=lambda: NOW,
                                        quiet=True, **kw)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.token = self.server.RequestHandlerClass.token
        self.origin = f"http://127.0.0.1:{self.port}"
        self.jobs = jobs

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def headers(self, **over):
        h = {"Origin": self.origin, "X-Atta-Token": self.token,
             "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
        h.update(over)
        return {k: v for k, v in h.items() if v is not None}

    def post(self, action, body=None, headers=None, jid=JID):
        payload = json.dumps({"confirm": True} if body is None else body).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", f"/api/jobs/{jid}/{action}", body=payload,
                         headers=self.headers() if headers is None else headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, json.loads(data.decode("utf-8"))
        finally:
            conn.close()

    def job(self):
        return json.loads((self.jobs / JID / "job.json").read_text(encoding="utf-8"))

    def events(self):
        return [json.loads(x) for x in
                (self.jobs / JID / "events.jsonl").read_text(encoding="utf-8").splitlines()]


ACTIONS = ("reject", "retry-gate", "retry-handoff")


class ActionGuardTests(Server, TempDirMixin, unittest.TestCase):
    """The three buttons carry exactly the guards of /reply."""

    def setUp(self):
        super().setUp()
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "config", "reason": "x"}))

    def refused(self, status, **kw):
        for action in ACTIONS:
            before = tree(self.jobs)
            got, body = self.post(action, **kw)
            self.assertEqual(got, status, (action, body))
            self.assertEqual(list(body), ["error"], action)
            self.assertNotIn(self.token, json.dumps(body))
            self.assertEqual(tree(self.jobs), before, action)

    def test_foreign_or_missing_origin(self):
        self.refused(403, headers=self.headers(Origin="http://evil.example"))
        self.refused(403, headers=self.headers(Origin=None))
        self.refused(403, headers=self.headers(**{"Sec-Fetch-Site": "cross-site"}))

    def test_missing_or_wrong_token(self):
        self.refused(403, headers=self.headers(**{"X-Atta-Token": None}))
        self.refused(403, headers=self.headers(**{"X-Atta-Token": "otro"}))

    def test_content_type_and_foreign_host(self):
        self.refused(415, headers=self.headers(**{"Content-Type": "text/plain"}))
        self.refused(400, headers=self.headers(Host="evil.example"))

    def test_the_same_refusals_as_reply(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", f"/api/jobs/{JID}/reply", body=b"{}",
                         headers=self.headers(Origin="http://evil.example"))
            self.assertEqual(conn.getresponse().status, 403)
        finally:
            conn.close()

    def test_confirmation_is_required(self):
        for body in ({}, {"confirm": "yes"}, {"confirm": False}, [], None):
            for action in ACTIONS:
                got, err = self.post(action, body=body if body is not None else "x")
                self.assertEqual(got, 400, (action, body))
        self.assertEqual(self.job()["stage"], "needs-human")

    def test_unknown_job_is_404(self):
        for action in ACTIONS:
            self.assertEqual(self.post(action, jid="99-nada")[0], 404)

    def test_other_methods_and_paths_stay_refused(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            for method, path in (("DELETE", f"/api/jobs/{JID}/reject"),
                                 ("POST", f"/api/jobs/{JID}/merge")):
                conn.request(method, path, body=b"{}", headers=self.headers())
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 405, (method, path))
        finally:
            conn.close()


class RejectTests(Server, TempDirMixin, unittest.TestCase):
    def test_reject_moves_needs_human_to_rejected_with_an_event(self):
        self.start(make_job(self.tmp, "approve", {"decision.md": "ESCALATE\n\n## Summary\n\nx\n"}))
        status, body = self.post("reject")
        self.assertEqual((status, body["ok"], body["stage"]), (200, True, "rejected"))
        job = self.job()
        self.assertEqual(job["stage"], "rejected")
        self.assertTrue(job["ended"])
        last = self.events()[-1]
        self.assertEqual((last["from"], last["to"]), ("needs-human", "rejected"))

    def test_409_when_the_job_moved(self):
        self.start(make_job(self.tmp, "approve", {}, stage="build"))
        before = tree(self.jobs)
        status, body = self.post("reject")
        self.assertEqual(status, 409)
        self.assertIn("needs-human", body["error"])
        self.assertEqual(tree(self.jobs), before)

    def test_409_when_it_moves_between_the_check_and_the_write(self):
        self.start(make_job(self.tmp, "approve", {}))
        with mock.patch.object(machine, "advance", side_effect=machine.Refused("ya no")):
            self.assertEqual(self.post("reject")[0], 409)
        with mock.patch.object(machine, "advance", side_effect=LockTimeout("ocupado")):
            self.assertEqual(self.post("reject")[0], 409)
        self.assertEqual(self.job()["stage"], "needs-human")


class RetryGateTests(Server, TempDirMixin, unittest.TestCase):
    def test_config_failure_goes_back_to_gate_without_spending_a_round(self):
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "config", "reason": "x"}))
        before = self.job()
        status, body = self.post("retry-gate")
        self.assertEqual((status, body["ok"], body["stage"]), (200, True, "gate"))
        self.assertIn("conductor", body["message"])
        job = self.job()
        self.assertEqual(job["stage"], "gate")
        for key in ("gate_rounds", "review_rounds", "total_rounds"):
            self.assertEqual(job[key], before[key])
        last = self.events()[-1]
        self.assertEqual((last["from"], last["to"]), ("needs-human", "gate"))

    def test_base_failure_is_retryable_too(self):
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "base", "reason": "x"}))
        self.assertEqual(self.post("retry-gate")[0], 200)
        self.assertEqual(self.job()["stage"], "gate")

    def test_env_failure_is_retryable_too(self):
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "env", "reason": "x"}))
        self.assertEqual(self.post("retry-gate")[0], 200)
        self.assertEqual(self.job()["stage"], "gate")

    def test_the_message_says_what_to_run_when_no_conductor_runs(self):
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "config"}))
        _, body = self.post("retry-gate")
        self.assertIn(f"atta next {JID}", body["message"])

    def test_not_retryable_when_the_filtro_did_not_stop_on_config_or_base(self):
        self.start(make_job(self.tmp, "gate", {}))
        before = tree(self.jobs)
        status, body = self.post("retry-gate")
        self.assertEqual(status, 409)
        self.assertEqual(tree(self.jobs), before)
        self.assertEqual(self.job()["stage"], "needs-human")

    def test_409_when_the_job_moved(self):
        self.start(make_job(self.tmp, "gate", {}, stage="review",
                            gate_failure={"kind": "config"}))
        self.assertEqual(self.post("retry-gate")[0], 409)

    def test_gate_is_never_run_inside_the_request(self):
        self.start(make_job(self.tmp, "gate", {}, gate_failure={"kind": "config"}))
        with mock.patch("atta.spine.gate.run_gate") as run:
            self.post("retry-gate")
        run.assert_not_called()


class RetryHandoffTests(Server, TempDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.release = threading.Event()
        self.called = threading.Event()

    def runner(self, root, jobs_dir, jid):
        self.runs.append((root, jobs_dir, jid))
        self.called.set()
        self.release.wait(10)
        return True, "El PR #9 espera tu merge."

    def setup_job(self, **kw):
        jobs = make_job(self.tmp, "approve", {
            "handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nNo pude empujar.\n"})
        self.start(jobs, project_root=self.tmp, **kw)
        self.server.RequestHandlerClass.handoff_runner = staticmethod(self.runner)
        board._HANDOFF_RUNS.clear()
        self.addCleanup(board._HANDOFF_RUNS.clear)
        self.addCleanup(self.release.set)

    def test_runs_atta_handoff_in_the_background_and_reports_the_status(self):
        self.setup_job()
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc", None)):
            status, body = self.post("retry-handoff")
            self.assertEqual((status, body["ok"]), (202, True))
            self.assertIn(f"atta handoff {JID}", body["message"])
            self.assertTrue(self.called.wait(5))
            self.assertEqual(self.runs, [(self.tmp, self.jobs, JID)])
            running = board.jobs_payload(self.jobs, NOW)["jobs"][0]["human"]["handoff_run"]
            self.assertEqual(running["state"], "running")
            # A second click while it runs is refused and starts nothing.
            self.assertEqual(self.post("retry-handoff")[0], 409)
            self.release.set()
            for _ in range(100):
                done = board.jobs_payload(self.jobs, NOW)["jobs"][0]["human"].get("handoff_run")
                if done and done["state"] != "running":
                    break
                threading.Event().wait(0.05)
        self.assertEqual(done, {"state": "ok", "message": "El PR #9 espera tu merge."})
        self.assertEqual(len(self.runs), 1)

    def test_a_failing_run_is_reported_as_failed(self):
        self.setup_job()
        self.release.set()
        self.server.RequestHandlerClass.handoff_runner = staticmethod(
            lambda *a: (False, "El PR #9 no está abierto."))
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc", None)):
            self.assertEqual(self.post("retry-handoff")[0], 202)
            for _ in range(100):
                run = board.jobs_payload(self.jobs, NOW)["jobs"][0]["human"].get("handoff_run")
                if run and run["state"] != "running":
                    break
                threading.Event().wait(0.05)
        self.assertEqual(run, {"state": "failed", "message": "El PR #9 no está abierto."})

    def test_refused_when_recovery_does_not_apply(self):
        self.setup_job()
        before = tree(self.jobs)
        status, body = self.post("retry-handoff")
        self.assertEqual(status, 409)
        self.assertTrue(body["error"])
        self.assertEqual(self.runs, [])
        self.assertEqual(tree(self.jobs), before)

    def test_refused_when_the_board_does_not_know_the_project(self):
        jobs = make_job(self.tmp, "approve", {"handoff.md": "HANDOFF: FAIL\n\n## Summary\n\nx\n"})
        self.start(jobs)
        with mock.patch.object(board, "_handoff_recovery", return_value=("abc", None)):
            status, body = self.post("retry-handoff")
        self.assertEqual(status, 409)
        self.assertIn("atta handoff", body["error"])

    def test_409_when_the_job_moved(self):
        self.setup_job()
        (self.jobs / JID / "job.json").write_text(
            json.dumps(dict(self.job(), stage="awaiting-merge")), encoding="utf-8")
        self.assertEqual(self.post("retry-handoff")[0], 409)
        self.assertEqual(self.runs, [])


class RunHandoffTests(unittest.TestCase):
    def test_child_process_is_bounded_and_reports_its_output(self):
        fake = mock.Mock(returncode=1, stdout="", stderr="Error: sin PR\n")
        with mock.patch.object(board.subprocess, "run", return_value=fake) as run:
            ok, message = board.run_handoff(Path("/p"), Path("/p/jobs"), JID, timeout=5)
        self.assertEqual((ok, message), (False, "Error: sin PR"))
        argv = run.call_args.args[0]
        self.assertEqual(argv[-2:], ["handoff", JID])
        self.assertEqual(run.call_args.kwargs["timeout"], 5)
        self.assertFalse(run.call_args.kwargs.get("shell"))

    def test_timeout_is_a_failure(self):
        with mock.patch.object(board.subprocess, "run", side_effect=board.subprocess.TimeoutExpired("x", 5)):
            ok, message = board.run_handoff(Path("/p"), Path("/p/jobs"), JID, timeout=5)
        self.assertFalse(ok)
        self.assertIn("5 s", message)


if __name__ == "__main__":
    unittest.main()
