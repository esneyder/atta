# M2: bitácora versionada del job y contexto para los agentes

Diseño en `docs/PLAN.md` §6.4.1 (PR #90 y #93). Rama: `feat/m2-bitacora`, desde `develop` (dff6350). Cada unidad lleva sus tests y docs; J2 va en su propio commit con verificación independiente.

## Specs

- **S1** (J1, PLAN §6.4.1) «**Bitácora determinista** `atta/journal/<job>.md` (~30 líneas) | Sin LLM, desde `events.jsonl`, `job.json` y los artefactos con los parsers que ya existen (`_FINDING_AT`, `_REFUTE_LINE`, `memory.collect`, `scope.parse_files`, `## Summary` de merge/handoff, `feedback-*.md`): issue, riesgo, enfoque del spec, archivos, rondas, hallazgos confirmados y refutados, modelos, costo, decisión de la Reina, por qué escaló y qué respondió la persona. El texto del issue entra citado»
- **S2** (presupuesto de contexto, decisión del usuario) «Bitácora por job con secciones fijas y cada campo truncado (resumen 300, hallazgos ≤5 de 160, archivos ≤10 y luego «+N», como `scope.MAX_LISTED`) | ≤2.000 caracteres por archivo». Tope del bloque inyectado por prompt: «2.000 caracteres (~500 tokens) (Recomendada)».
- **S3** «La bitácora (y la copia de J3) vive en `atta/journal/`, fuera de la carpeta del job, para que la lectura completa de la Reina y las rondas previas de la Cortadora no la arrastren»
- **S4** (riesgos, PLAN) «Datos del issue en un repo que puede ser público: solo título y resumen citado, nunca logs ni salida de checks.» «Inyección entre jobs: bitácoras y lecciones entran citadas y con tope.»
- **S5** (J3) Fila J3 de PLAN §6.4.1, citada al empezar T2.
- **S6** (J5) Fila J5 de PLAN §6.4.1 y la regla de `AGENTS.md` ≤1.500 caracteres del presupuesto de contexto.
- **S7** (C7) Decisión 4 de «Decisiones de J2 y C7»: «Un lock por rama base (Recomendada)».
- **S8** (J2) Fila J2 y decisiones 1-3 de «Decisiones de J2 y C7».
- **S9** (J4) Fila J4 y las reglas del presupuesto de contexto («≤3 resúmenes de ≤250 caracteres», «Sin relleno», `context_injected`).
- **S10** Regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando».

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1-S4, S10 | J1: `atta/spine/journal.py` (render ≤2.000 caracteres, secciones fijas, campos truncados, texto del issue citado) y `atta journal show|write <job>`; tests y README. Risk: none | inline | hecho; 24 tests, suite 2341 OK | 3d52ddc |
| T2 | S5, S3 | J3: comentario en el issue al quedar `rejected`/`needs-human` + copia en `atta/journal/` | inline | pendiente | |
| T3 | S6 | J5: feedback como lecciones, `AGENTS.md` neutral, aviso en doctor | inline | pendiente | |
| T4 | S7 | C7: lock de merge/rework/sync por rama base | inline | pendiente | |
| T5 | S8 | J2: commit de la espina exento, una lección por archivo, migración. Risk: item 2 y 3 → verify | inline | pendiente | |
| T6 | S9 | J4: `atta journal related` e inyección con presupuesto | inline | pendiente | |

## Log

- **L1** (usuario) «listo ya quedo, comienza con j1» (tras fusionar #93).
- **L2** (usuario) «analizar que los archivos aue se vayan a dedicar a estos proceso de memoria no sean tan grandes para aque no gasten contexto, hay que ser cuidado con el paso del contexto al los demas agentes para no llenar el contexto»
- **L3** Decisiones técnicas de J1 (agente): el «enfoque» sale de `## Summary` del spec (si no, `## Goal`), porque el spec no tiene sección de enfoque; el costo es `job.json cost_usd` (el de los eventos suele venir vacío); «por qué escaló» = estado de origen del último paso a `needs-human` + `## Summary` de `decision.md` si es ESCALATE; «qué respondió» = el `feedback-<k>.md` más reciente. Cada campo se reduce a una línea para que el texto citado no pueda abrir secciones.
