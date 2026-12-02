# H3: chequeo de la base antes de trabajar

Backlog H3 de `docs/PLAN.md` (análisis del plan baseline/RED, sin P1). Saber si `develop` ya está en rojo antes de gastar rondas y tokens de la Cortadora.
Rama: `feat/h3-baseline` (desde `origin/develop` en bd12472; PR #39 abierto en paralelo, sin solapamiento de archivos esperado salvo docs).

## Specs

- **S1** Plan propuesto, textual: «antes de que trabaje la Cortadora, correr los checks sobre el commit base. Si la base ya está en rojo, el job va a needs-human con causa "entorno" y no gasta ronda.» Ajuste elegido por el usuario («Primero los cierres, después H3 (Recomendado)»): «H3 solo (cola frenada, reintento, caché). P1 queda para cuando haya datos.»
- **S2** Copia limpia, textual: «Es un worktree temporal y separado (git worktree add --detach), así el worktree del job no se toca. Se borra al terminar, y funciona en Windows, macOS y Linux.»
- **S3** Caché, textual: «El resultado se guarda por SHA: si dos jobs salen de la misma base, se corre una sola vez.» Una base en rojo se reintenta una vez antes de darla por rota (tests inestables).
- **S4** Modo, decisión del usuario: «warn por defecto (Recomendado)»: «Si la base está en rojo, avisa en atta queue, /atta run y el job, pero no frena. Proyectos existentes: atta doctor lo anuncia.» Clave `gate.baseline`: `off | warn | enforce` (solo humanos la cambian; aparece en `atta settings`).
- **S5** Con `enforce`, decisión del usuario: «Solo los jobs nuevos (Recomendado)»: «atta queue y /atta run no empiezan jobs nuevos sobre esa base; los jobs en curso siguen y su Filtro decide.»
- **S6** Visibilidad, textual: «queda registrado un evento baseline con el SHA, el resultado y la duración»; «avisos en atta doctor».
- **S7** Reglas vigentes: multiplataforma; solo stdlib; configuración solo por humanos; mensajes en español con la voz de Atta; README, ayuda y docs al día; los checks corren con el mismo entorno que el job.

## Tasks

| ID | Specs | Route | Estado | Commit |
|---|---|---|---|---|
| T1 | S1-S7 | Feature document y lista de tareas | hecho | este commit |
| T2 | S1, S2, S3, S4, S6, S7 | Módulo de base: worktree temporal, correr checks, caché por SHA en `atta/jobs/.baseline/`, reintento, evento `baseline`, clave `gate.baseline` (worker) | pendiente | — |
| T3 | S1, S4, S5, S6 | Cableado: `atta queue`/`start`/`next` corren o leen el resultado antes del build; `warn` avisa, `enforce` no empieza jobs nuevos; `atta doctor` (worker) | pendiente | — |
| T4 | S1-S7 | README, arquitectura §8, PLAN (H3 hecho) | pendiente | — |
| T5 | S1-S7 | Verificación independiente (Filtro y cola compartidos: Risk item 3, concurrencia item 4) y propuesta de corrida en el sandbox | pendiente | — |

## Log

- **L1** (usuario) plan baseline/RED con H3 y P1; tras el análisis eligió «Primero los cierres, después H3 (Recomendado)». Decisiones de H3: «warn por defecto (Recomendado)» y «Solo los jobs nuevos (Recomendado)». P1 queda fuera hasta tener datos de corridas reales. Riesgos a cuidar del análisis: base en rojo es del repo (no del job); tests inestables; concurrencia (`concurrency: 3`, puertos y bases compartidas, dos jobs calculando la misma base a la vez); limpieza de worktrees en Windows con archivos abiertos; tiempo extra con suites largas.
