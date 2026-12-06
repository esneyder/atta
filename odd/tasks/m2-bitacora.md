# M2: bitácora versionada del job y contexto para los agentes

Diseño en `docs/PLAN.md` §6.4.1 (PR #90 y #93). Rama: `feat/m2-bitacora`, desde `develop` (dff6350). Cada unidad lleva sus tests y docs; J2 va en su propio commit con verificación independiente.

## Specs

- **S1** (J1, PLAN §6.4.1) «**Bitácora determinista** `atta/journal/<job>.md` (~30 líneas) | Sin LLM, desde `events.jsonl`, `job.json` y los artefactos con los parsers que ya existen (`_FINDING_AT`, `_REFUTE_LINE`, `memory.collect`, `scope.parse_files`, `## Summary` de merge/handoff, `feedback-*.md`): issue, riesgo, enfoque del spec, archivos, rondas, hallazgos confirmados y refutados, modelos, costo, decisión de la Reina, por qué escaló y qué respondió la persona. El texto del issue entra citado»
- **S2** (presupuesto de contexto, decisión del usuario) «Bitácora por job con secciones fijas y cada campo truncado (resumen 300, hallazgos ≤5 de 160, archivos ≤10 y luego «+N», como `scope.MAX_LISTED`) | ≤2.000 caracteres por archivo». Tope del bloque inyectado por prompt: «2.000 caracteres (~500 tokens) (Recomendada)».
- **S3** «La bitácora (y la copia de J3) vive en `atta/journal/`, fuera de la carpeta del job, para que la lectura completa de la Reina y las rondas previas de la Cortadora no la arrastren»
- **S4** (riesgos, PLAN) «Datos del issue en un repo que puede ser público: solo título y resumen citado, nunca logs ni salida de checks.» «Inyección entre jobs: bitácoras y lecciones entran citadas y con tope.»
- **S5** (J3, PLAN §6.4.1) «| J3 | **Jobs que no se mergean** | Al llegar a `rejected` (Exploradora, tablero o `atta advance`) o al escalar a `needs-human`, la bitácora se publica como comentario en el issue (marcado, una vez por episodio, actualizable) y queda la copia local en `atta/journal/` (fuera de la carpeta del job, ver presupuesto de contexto). Un único gancho en `machine.advance` al entrar a un estado terminal o a `needs-human`, para no depender de cada llamador | Script |»
- **S6** (J5, PLAN §6.4.1) «| J5 | **Cerrar el loop con personas y otros LLM** | Los `feedback-<k>.md` de `needs-human` se cosechan como lecciones igual que los `PREVENTION:`. `atta init` instala un `AGENTS.md` neutral (sin nombrar proveedores, ≤1.500 caracteres) que manda usar `atta journal related <rutas>` antes de trabajar, nunca leer `atta/memory/` ni `atta/journal/` enteros; `atta doctor` avisa si falta | Script + plantilla |»
- **S7** (C7, PLAN §6.5) «| C7 | Bordes menores: `atta merge` largo sin lock (segunda sesión reanuda en el mismo worktree), `_apply_rework` escribe `events.jsonl` sin lock, `fetch`/`worktree add` concurrentes en el checkout principal dependen de los locks de git | `flow.py:1416`, `flow.py:928`, `flow.py:504-506` | Lock de merge por rama base (decidido en §6.4.1, antes de J2), append bajo lock y un lock corto para operaciones de git en el checkout principal | Script |» Decisión del usuario: «Un lock por rama base (Recomendada)».
- **S8** (J2, PLAN §6.4.1) «| J2 | **La memoria viaja en el PR del job** | Tras el APPROVE de la Reina y antes del merge, la espina cosecha las lecciones y escribe la bitácora en el worktree del job y las commitea en `atta/<id>`: llegan a `develop` con el código, revisadas en el mismo PR. Versiona también `lessons.md` y deja limpio el checkout principal. Ese commit de la espina **no cuenta** para el alcance `FILES:` (K8) ni para «el diff cambió → otra revisión» (K7). Decisiones en «Decisiones de J2 y C7» abajo | Script |» y «Decisiones de J2 y C7» (PLAN §6.4.1), al pie de la letra:

  1. **Commit de la espina exento, solo él.** La espina hace su commit en `atta/<id>` con el trailer
     `Atta-Spine: journal` y guarda su SHA en `job.json`. El gate lo excluye de `protected_paths`, de
     `FILES:` (K8) y de K7 solo si se cumplen las tres cosas: el SHA coincide con el registrado por la
     espina, el commit lleva el trailer y toca únicamente `atta/journal/**` y `atta/memory/lessons/**`.
     El trailer por sí solo no exime: un agente puede escribirlo. Un commit que no cumple las tres
     cosas pasa por el gate normal y falla como hoy. Los merge-checks corren sobre el SHA final y el
     merge sigue en el SHA exacto (K6 intacto). Cubre también `cmd_handoff` y la reanudación del merge.
  2. **Un archivo por lección.** Las lecciones pasan de `atta/memory/lessons.md` a
     `atta/memory/lessons/<slug>.md`, y la bitácora es `atta/journal/<job>.md`: cada job escribe
     archivos distintos, así que dos jobs en paralelo casi nunca chocan. Si al sincronizar el único
     conflicto está en archivos de la espina (mismo `<slug>`), la espina los regenera sobre la versión
     nueva sin LLM y no devuelve el job a build. `memory.Lessons` (cosecha, `relevant`, ratchet) lee y
     escribe el formato nuevo.
  3. **Migración automática + aviso en `atta doctor`.** La primera vez, la espina convierte el
     `lessons.md` sin versionar en archivos `lessons/<slug>.md` en un commit propio y lo saca del
     checkout principal; `atta doctor` detecta el `lessons.md` viejo y explica cómo arreglarlo.
  4. **C7 con lock por rama base.** Los merges, `_apply_rework` y la sincronización hacia una misma base
     (por ejemplo `develop`) van de uno en uno; hacia bases distintas pueden ir en paralelo. Se suman el
     append de `events.jsonl` bajo lock y un lock corto para `fetch`/`worktree add` en el checkout
     principal. C7 va antes que J2 o junto con él.
  
  **Presupuesto de contexto (dic-2026).** La memoria no debe llenar el contexto de los agentes. Hoy los
  prompts pasan rutas, no contenido (`next.py`), y lo único pegado son las lecciones (`memory.relevant`:
  5 lecciones, 1.500 caracteres, regla cortada a 300). Un prompt pesa ~100-575 tokens, cada plantilla
  0,9-1,7 mil y una carpeta de job ~3-4 mil. M2 suma como máximo ~500 tokens por agente, sin importar
  cuántos jobs o lecciones tenga el repo:
  
  | Regla | Tope |
  |---|---|
  | Ningún agente lee directorios de memoria: la espina inyecta el contexto. `AGENTS.md` solo nombra `atta journal related` | `AGENTS.md` ≤1.500 caracteres |
  | Bitácora por job con secciones fijas y cada campo truncado (resumen 300, hallazgos ≤5 de 160, archivos ≤10 y luego «+N», como `scope.MAX_LISTED`) | ≤2.000 caracteres por archivo |
  | Lección por archivo: regla ≤300, casos ≤5 con rutas relativas al repo (hoy se guardan algunas absolutas, que no coinciden en la búsqueda) | ≤800 caracteres por archivo |
  | J4 no inyecta bitácoras enteras: resumen de una línea por job (job, título, decisión, archivos, ruta); el agente abre como mucho una completa si la necesita | ≤3 resúmenes de ≤250 caracteres |
  | Bloque «Contexto previo» por prompt (lecciones + resúmenes), citado como dato | **≤2.000 caracteres (~500 tokens) en total** |
  | Sin relleno: solo entra lo que coincide por rutas o palabras; si nada coincide, una línea «sin contexto relacionado». Se quita también el relleno por `Veces` de `memory.relevant` | — |
  | La bitácora (y la copia de J3) vive en `atta/journal/`, fuera de la carpeta del job, para que la lectura completa de la Reina y las rondas previas de la Cortadora no la arrastren | — |
  | `context_injected` registra los caracteres por rol; un test fija los topes y `atta doctor` avisa si un archivo de memoria los excede | — |

- **S9** (J4, PLAN §6.4.1) «| J4 | **Recuperación** `atta journal related <rutas\|texto>` | Stdlib: archivos en común con el diff o con `FILES:`, y palabras del título del issue; tope de entradas y caracteres. Se inyecta a la **Exploradora** (jobs y lecciones relacionados: detecta repetidos), a la **Guía** (no contradecir decisiones previas) y a la **Reina**; la Exploradora y la Reina pasan a recibir lecciones. Todo entra citado como dato, nunca como orden (§2.10). Evento `context_injected` en `events.jsonl` con las lecciones y bitácoras que recibió cada rol (M3) | Script + prompt |» y la tabla «Presupuesto de contexto» de PLAN §6.4.1 (tope del bloque «Contexto previo»: 2.000 caracteres en total).
- **S10** Regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando».

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1-S4, S10 | J1: `atta/spine/journal.py` (render ≤2.000 caracteres, secciones fijas, campos truncados, texto del issue citado) y `atta journal show|write <job>`; tests y README. Risk: none | inline | hecho; 24 tests, suite 2341 OK | 3d52ddc |
| T2 | S5, S3 | J3: comentario en el issue al quedar `rejected`/`needs-human` + copia en `atta/journal/`. Risk: item 3 (`machine.advance` compartido) y datos que salen a GitHub → verify | worker | hecho; verify: 1 blocker + 2 major + 4 minor corregidos; suite 2377 OK | f04bbc8 |
| T3 | S6 | J5: feedback como lecciones, `AGENTS.md` neutral, aviso en doctor. Risk: none | worker | hecho; RED 11 tests; suite 2387 OK | e3962ac |
| T4 | S7 | C7: lock de merge/rework/sync por rama base. Risk: item 4 (concurrencia) → verify | worker | hecho; 2 rondas de verify (B1, M1, F1-F5 corregidos); suite 2429 OK | 3e7fcfa |
| T5 | S8 | J2: commit de la espina exento, una lección por archivo, migración. Risk: item 2 y 3 → verify | worker | hecho; 2 rondas de verify (B1, B2, M1, F1-F7 corregidos; sin bypass de seguridad); suite 2520 OK | 7ec8462 |
| T6 | S9 | J4: `atta journal related` e inyección con presupuesto. Risk: item 3 (prompts de todos los roles, `memory.relevant`) → verify | worker | hecho; verify: B1, M1, m1 corregidos inline (RED observado); suite 2558 OK | 53c0bb5 |

## Log

- **L1** (usuario) «listo ya quedo, comienza con j1» (tras fusionar #93).
- **L2** (usuario) «analizar que los archivos aue se vayan a dedicar a estos proceso de memoria no sean tan grandes para aque no gasten contexto, hay que ser cuidado con el paso del contexto al los demas agentes para no llenar el contexto»
- **L3** Decisiones técnicas de J1 (agente): el «enfoque» sale de `## Summary` del spec (si no, `## Goal`), porque el spec no tiene sección de enfoque; el costo es `job.json cost_usd` (el de los eventos suele venir vacío); «por qué escaló» = estado de origen del último paso a `needs-human` + `## Summary` de `decision.md` si es ESCALATE; «qué respondió» = el `feedback-<k>.md` más reciente. Cada campo se reduce a una línea para que el texto citado no pueda abrir secciones.
- **L4** (usuario) «dale continue con toda la implementacuon» (tras J1). Orden: J3 → J5 → C7 → J2 → J4; cada unidad por un worker (context backstop del padre), commit por unidad.
- **L5** J3: el hook corre en `machine.advance` después de soltar el lock del job, bajo `<job>/.journal.lock`; estado en `journal-comment.json`; ajuste `journal_comment` (activo por defecto). El RED de las regresiones se reconstruyó revirtiendo cada fix en una copia (el worker corrigió antes de escribir los tests). Pendiente para J2: la copia local sin versionar `atta/journal/<job>.md` puede chocar con `git merge --ff-only`. El PATCH de `gh api` solo se probó contra fakegh.
- **L6** J5 (decisión técnica del agente): del feedback solo se cosechan líneas `PREVENTION: <regla>` (revisor `persona`, rutas = `FILES:` del spec); el texto libre nunca es lección. `AGENTS.md` (926 caracteres, en inglés, neutral) nombra `atta journal related`, que llega con J4 en esta misma rama; nunca se sobrescribe; `atta doctor` avisa solo si falta.
- **L7** C7: locks `atta/jobs/.locks/base-<rama>.lock` (merge, handoff, `_apply_rework`, sync) y `git.lock` (fetch, worktree add/remove/prune, `merge --ff-only`, también en baseline y fresh); orden base → job → git (`LockOrderError` si se rompe). Lock ocupado = `LockBusy`, exit 3 en `merge`, `handoff`, `worktree`, `gate` y `baseline --refresh`; el conductor lo toma como espera (sin tope de reintentos). La cola post-merge (cleanup, cosecha, ratchet) corre fuera del lock de la base. Aviso previo (no regresión): un crash entre `advance(merged)` y esa cola la pierde.
- **L8** J2: commit de la espina en `_sync_gate_push_locked` (después de K7, antes de merge-checks) con trailer `Atta-Spine: journal`; exención solo si SHA registrado en `spine_commits` + un padre + trailer + solo `atta/journal/**`/`atta/memory/lessons/**` en modo 100644 + blob final igual; marca `spine_pending {parent, tree}` para recuperar crashes. Lecciones en `atta/memory/lessons/<slug>.md` (≤800); `.harvested` eliminado; ratchet guarda el número del issue en `atta/jobs/.ratchet.json` (nunca escribe archivos versionados en el checkout principal) y `find_issue` evita duplicados; `atta memory harvest` es simulación; lock de memoria en `<jobs>/.locks/memory/`; rutas de la espina siempre protegidas en el gate; `.gitignore` que ignore la memoria → aviso y doctor. Riesgo restante: un crash entre escribir y `git add` deja archivos sin versionar y el job queda en needs-human.
- **L9** J4: bloque «Contexto previo» citado con `> ` y ≤2.000 caracteres (Exploradora, Guía y Reina siempre; Cortadora y revisores solo con lecciones; Vigía y Refutador sin bloque); `memory.relevant` sin relleno; evento `context_injected` por rol (`handoff_recovery` ahora usa la última transición, no `evs[-1]`). Tamaños medidos: la Cortadora y los revisores no crecen sin lecciones; la Exploradora, la Guía y la Reina pagan 142 caracteres fijos por la línea de abstención. M2 completa: J1-J5 y C7. Pendiente: push y PR (decisión del usuario); solo se probó con Python 3.12 (CI cubre 3.10 y Windows); el PATCH real de `gh api` solo se probó contra fakegh.
