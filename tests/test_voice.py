import unittest

import support  # noqa: F401
from atta.spine import voice


class VoiceTests(unittest.TestCase):
    def test_exploradora_accepts(self):
        self.assertEqual(voice.intake_accepted(12, "low"),
                         "La Exploradora aceptó el issue #12 (riesgo bajo).")
        self.assertEqual(voice.intake_accepted(5, "high"),
                         "La Exploradora aceptó el issue #5 (riesgo alto).")

    def test_rounds_exhausted(self):
        self.assertEqual(voice.rounds_exhausted(3),
                         "Tres rondas sin pasar el filtro. Te lo dejamos a ti.")
        self.assertEqual(voice.rounds_exhausted(12),
                         "12 rondas sin pasar el filtro. Te lo dejamos a ti.")

    def test_base_red_steps_quote_the_worktree_so_they_can_be_pasted(self):  # U8, CI Windows
        import shlex
        for wt in ("/Users/e/AI Generator/app/.worktrees/1-x",
                   "C:\\Users\\RUNNER~1\\AppData\\Local\\Temp\\tmp\\wt"):
            with self.subTest(worktree=wt):
                steps = voice.base_red_steps("1-x", wt, "origin/develop")
                self.assertEqual(shlex.split(steps[1]), ["git", "-C", wt, "fetch", "origin"])
                self.assertEqual(shlex.split(steps[2]),
                                 ["git", "-C", wt, "merge", "--no-edit", "origin/develop"])
                self.assertEqual(shlex.split(steps[3]), ["atta", "gate", "1-x", "--worktree", wt,
                                                         "--base", "origin/develop"])

    def test_gate_base_stopped_without_job_data_names_the_commands_generically(self):
        self.assertEqual(voice.gate_base_stopped(),
                         "El Filtro se detuvo: la base está en rojo, no el código del job, y no "
                         "gasta ronda. Arregla la base en un PR aparte; después corre el Filtro "
                         "otra vez con `atta advance <job> gate`, trae la base arreglada a la "
                         "rama del job (`git merge origin/<rama base>` en su worktree) y "
                         "`atta gate`.")

    def test_gate_env_stopped_and_retry(self):
        text = voice.gate_env_stopped("tests: agotó el tiempo.")
        self.assertEqual(text, "El Filtro se detuvo por el entorno, no por el código del job: un "
                               "check agotó el tiempo o su comando no existe aun al reintentar. "
                               "Revisa la máquina (red, herramientas, carga) y no gasta ronda. "
                               "tests: agotó el tiempo.")
        self.assertEqual(voice.for_transition({"gate_rounds": 1, "gate_failure": {"kind": "env"}},
                                              "gate", "needs-human"),
                         voice.gate_env_stopped())
        self.assertEqual(voice.for_transition({"gate_failure": {"kind": "env"}},
                                              "needs-human", "gate"), voice.gate_env_retry())
        self.assertEqual(voice.gate_env_retry(),
                         "El entorno ya está listo: el Filtro vuelve a correr en la misma ronda.")

    def test_gate_failed(self):
        self.assertEqual(voice.gate_failed(2), "El Filtro no pasó: 2 tests fallan.")
        self.assertEqual(voice.gate_failed(1), "El Filtro no pasó: 1 test falla.")

    def test_reina_escalates(self):
        self.assertEqual(voice.reina_escalates("toca la base de datos."),
                         "La Reina lo deja en tus manos: toca la base de datos.")

    def test_contract_tokens_not_translated(self):
        self.assertEqual(voice.intake_rejected(7), "La Exploradora descartó el issue #7 (REJECT).")
        self.assertEqual(voice.intake_needs_info(7),
                         "La Exploradora necesita más información en el issue #7 (NEEDS-INFO).")
        self.assertEqual(voice.gate_passed(), "El Filtro pasó (PASS).")
        self.assertEqual(voice.reina_approved(34), "La Reina aprobó el PR #34 (APPROVE).")
        for token in ("ACCEPT", "REJECT", "NEEDS-INFO", "PASS", "FAIL", "CHANGES", "APPROVE",
                      "ESCALATE", "READY", "REVISE", "DONE", "BLOCKED"):
            self.assertIn(token, voice.CONTRACT_TOKENS)

    def test_unknown_risk_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            voice.intake_accepted(1, "extremo")
        self.assertEqual(str(ctx.exception), "Riesgo desconocido: extremo.")

    def test_for_transition(self):
        job = {"issue": 12, "intake": {"risk": "low"}, "pr": 34, "gate_rounds": 3}
        self.assertEqual(voice.for_transition(job, "intake", "spec"),
                         "La Exploradora aceptó el issue #12 (riesgo bajo).")
        self.assertEqual(voice.for_transition(job, "gate", "needs-human"),
                         "Tres rondas sin pasar el filtro. Te lo dejamos a ti.")
        self.assertEqual(voice.for_transition(job, "merging", "merged"),
                         "La Reina integró el PR #34 en develop.")
        self.assertIsNone(voice.for_transition(job, "spec", "build"))


class ApproveHintTests(unittest.TestCase):
    def test_escalation_reply_tells_how_to_approve_without_changes(self):
        self.assertIn("Para fusionar sin cambios, responde solo `APPROVE`.", voice.needs_human_reply())


if __name__ == "__main__":
    unittest.main()
