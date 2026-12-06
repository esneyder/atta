# C3 · Jobs que comparten archivos no construyen a la vez

Backlog C3 de `docs/PLAN.md` (tabla de concurrencia). Rama: `feat/c3-solapamiento`, desde `develop` (225fcf9). El PR va contra `develop` con CI (incluido Windows).
Mapa del código: L3. Cada tarea lleva sus tests y docs; T1 lleva verificación independiente (Risk: item 4, concurrencia de la cola; item 3, `atta next` y `atta queue` compartidos).

## Specs

- **S1** (C3, PLAN) «Dos jobs que tocan los mismos archivos se enteran recién al sincronizar, con una ronda gastada» → «Al arrancar, comparar `FILES:` con los jobs activos: solapamiento → esperar (como `BLOCKED-BY`) o avisar según config».
- **S2** (diseño propuesto por el agente y aceptado por el usuario) Cuando un job llega a `build`, Atta compara su `FILES:` con el de los jobs que ya tienen trabajo abierto (de `build` a `awaiting-merge`). Si comparten algún archivo, el job espera con «espera a #61: comparte calc.py.» y no ocupa cupo; cuando el otro se mergea, el que esperaba arranca sobre la base nueva. Un job que ya empezó a construir nunca se frena (una ronda de corrección no puede quedar trabada). Si dos chocan a la vez, va primero el número de issue más bajo.
- **S3** (usuario) Modo por defecto: «Esperar, en todos los proyectos (Recomendada)» — «El segundo job no construye hasta que se mergee el primero. Evita el conflicto, pero pierde algo de paralelismo». La config admite también solo avisar y apagarlo.
- **S4** (usuario) Tests: «Sí, cuentan (Recomendada)» — «El choque de hoy fue en tests/test_calc.py: los dos jobs agregaron tests al final del mismo archivo».
- **S5** (usuario) Archivos comunes: «Ignorarlos (Recomendada)» — «Se reutiliza la regla que ya existe en el cálculo de riesgo: un archivo que nombran 5 o más jobs anteriores no cuenta».
- **S6** (usuario) Bloqueador en needs-human: «Sí, hasta que se resuelva (Recomendada)» — «Su PR sigue abierto y puede mergearse; el hormiguero muestra quién espera a quién».
- **S7** Caso real (sandbox, 2026-12-06): los specs de los jobs 60 y 61 decían ambos `FILES: calc.py, tests/test_calc.py`; corrieron a la vez, el PR #65 quedó CONFLICTING y el job 61 repitió build, Filtro, revisión y aprobación. Con C3, el 61 espera a que se mergee el 60.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1-S7 | Módulo puro de solapamiento + config `scope.overlap` (`wait` por defecto, `warn`, `off`) + espera en `atta next` al entrar a build (antes del worktree) con `blocked_since`/`blocked_s` + `atta queue` coherente (no cuenta cupo, motivo visible) + tests + README/PLAN. Risk: item 4 y 3 → verify | worker | hecho | 6b35466, 4db5d60 |
| T2 | S1-S7 | Verificación independiente de T1 y correcciones | verify | pendiente | — |
| T3 | S7 | Corrida en el sandbox: dos tickets que tocan el mismo archivo; el segundo espera y se mergea sin conflicto | usuario | pendiente | — |

## Log

- **L1** (usuario) «listo con que seguimos, hay algo en el plan por implementar ?» → elección «Arreglar el CI y después C3» («PR de una línea para poner develop en verde; luego C3 como feature con su documento»). El CI va aparte en el PR #104.
- **L2** (usuario) Decisiones S3-S6, elegidas entre opciones con su descripción.
- **L3** Mapa (explorer): `FILES:` lo escribe la Guía en `spec.md` y lo parsea `scope.parse_files` (`atta/spine/scope.py:50`, `scope.matches` :77). El código empieza en la primera `atta next` en `build` (`next.py:1005`, worktree y Cortadora). La espera de BLOCKED-BY: `deps.check` (`deps.py:143`), `next._blocked` (`next.py:1689`), `record_blocked` (`next.py:1708`), `flow._blocked` (`flow.py:334`) y `plan_queue` (`flow.py:422`). Una acción `wait` libera el cupo del conductor (`work.py:571`). Archivos comunes: `risk.py:572-608` (`_single_file`, ≥5 jobs hermanos). Config: `config.py:51` (DEFAULTS), `:123` (`_SECTIONS`), `:165` (validate); registro de ajustes `settings_registry.py:57`. Socios: jobs no terminales en `build`, `gate`, `review`, `approve`, `merging`, `awaiting-merge`, y `needs-human` escalado desde build o después (`machine.py:79`).
- **L4** (T1, worker) Hecho. `atta/spine/overlap.py` (puro, salvo `verdicts`): socios = jobs no terminales en build…awaiting-merge y needs-human escalado desde build o después (S6); intersección con `scope.matches` en ambos sentidos (S4: los tests cuentan); archivos comunes ignorados con `risk.hub_files` (alias público de `_hubs`, sin cambiar risk, S5). Desempate: un socio en build que no empezó solo bloquea si su issue es menor; un job «empezado» (worktree, carpeta `.worktrees/<id>`, `total_rounds > 0` o `pending_agent` de build) nunca se frena (S2). Config `scope.overlap` (`wait` por defecto, `warn`, `off`; registro de ajustes, S3). `atta next` (`next._overlap`, antes del worktree) devuelve `wait` «espera a #61: comparte calc.py.» con `blocked_since`/`blocked_s` y no escribe más; `warn` imprime un aviso por stderr una vez (`overlap_warned` en `job.json`). `atta queue`/`start` (`flow._overlaps`) no cuentan cupo del job retenido y muestran el motivo; `queue --plan` lo lista en «En curso». El tablero no se tocó: solo muestra `blocked_s` por etapa. Tests: `test_overlap`, `OverlapInNextTest`, `OverlapQueueTests`, config y ajustes; suite completa 2708 OK. Commits 6b35466, 4db5d60.
