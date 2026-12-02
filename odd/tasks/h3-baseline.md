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
| T2 | S1, S2, S3, S4, S6, S7 | Módulo de base: worktree temporal, correr checks, caché por SHA en `atta/jobs/.baseline/`, reintento, evento `baseline`, clave `gate.baseline` (worker) | hecho; corregido (L4, L5) | ac756ff, ac857dc, e0896b2, 2a63da2 |
| T3 | S1, S4, S5, S6 | Cableado: `atta queue`/`start`/`next` corren o leen el resultado antes del build; `warn` avisa, `enforce` no empieza jobs nuevos; `atta doctor` (worker) | hecho; corregido (L4, L5) | ac756ff, ac857dc, e0896b2, 2a63da2 |
| T4 | S1-S7 | README, arquitectura §8, PLAN (H3 hecho) | hecho | este commit |
| T5 | S1-S7 | Verificación independiente (Filtro y cola compartidos: Risk item 3, concurrencia item 4) y propuesta de corrida en el sandbox | verificación hecha (3 rondas; sin bloqueantes en la última) | — |

## Log

- **L1** (usuario) plan baseline/RED con H3 y P1; tras el análisis eligió «Primero los cierres, después H3 (Recomendado)». Decisiones de H3: «warn por defecto (Recomendado)» y «Solo los jobs nuevos (Recomendado)». P1 queda fuera hasta tener datos de corridas reales. Riesgos a cuidar del análisis: base en rojo es del repo (no del job); tests inestables; concurrencia (`concurrency: 3`, puertos y bases compartidas, dos jobs calculando la misma base a la vez); limpieza de worktrees en Windows con archivos abiertos; tiempo extra con suites largas.
- **L2** T2+T3 (worker, ac756ff): `atta/spine/baseline.py` (worktree temporal desacoplado, caché por SHA en `atta/jobs/.baseline/`, un reintento, evento `baseline`, `atta baseline [--refresh|--clear]`), clave `gate.baseline` (por defecto warn), cableado en `atta start` y `atta queue` antes de crear el job (filas nuevas → `hold` en enforce; `resume` intactas), línea en doctor, SKILL. Sin RED real (solo mutaciones). Verificación independiente (Risk items 3 y 4): S3, S4, S6 cumplidos; S5 cumplido pero mal fijado por tests; S2 no cumplido (B1: un worktree huérfano de un SHA anterior nunca se borra); comparación con la base sin diferencias no pedidas. Hallazgo para decidir: en warn, la primera corrida por base espera la suite entera (dos veces si falla) dentro de queue/start; si se corta, no queda caché y el proceso hijo sigue. Advisories: timeout del lock abre en enforce; el guard no protege `atta baseline --refresh/--clear` ni el archivo de caché; queue/start hacen `git fetch origin`; avisos de configuración en cada llamada; `atta status` repite el aviso para siempre; doctor ignora `--jobs-dir`; checks con `when` siempre corren en la base.
- **L3** (usuario) «warn en segundo plano, enforce espera (Recomendado)»: «En warn el chequeo se lanza como proceso aparte y queue/start siguen al instante; el aviso aparece cuando el resultado está en caché. Solo enforce espera el resultado antes de empezar jobs nuevos.»
- **L4** (worker, ac857dc): corrige B1 (se barren los worktrees huérfanos) y pasa `warn` a segundo plano (L3: proceso aparte, `<sha>.log`, `enforce` espera y falla cerrado si otro proceso corre el chequeo). Re-verificación: B2 un job iniciado con el resultado pendiente nunca se enteraba; B3 `PYTHONPATH` se filtraba a los checks.
- **L5** (worker, e0896b2): corrige B2 (`base_sha` al empezar y registro al entrar en la caché, siguiente `queue`/`status`) y B3 (el hijo se arranca con `-c`, sin `PYTHONPATH`), y los advisories marcador atómico, `CREATE_NO_WINDOW` y `--refresh` con el chequeo corriendo. Re-verificación sin bloqueantes. Los advisories 1 y 2 se corrigieron inline en HEAD (2a63da2): el backfill saltea un job con el lock tomado y el lanzador usa `-I` para que la raíz del proyecto no tape la stdlib. Quedan: `.baseline/` sin poda, el guard no protege `atta baseline --refresh/--clear`, `next` sin cablear, carrera menor del marcador viejo.
- **L6** (T4, docs): README (estado, `atta baseline`, `queue`/`start`/`status`, configuración, `job.json`, `events.jsonl`, sección 9 «La base antes de trabajar», doctor y límites conocidos), `docs/design/arquitectura.md` (§8.1b) y `docs/PLAN.md` (H3 hecho; P1 pendiente hasta tener datos).
- **L7** Revisión nativa (linaje `review-2cf59ad605955bc0`, risk/resilience/reliability, escalada por item 3; el archivo sin seguimiento `docs/design/fabrica-automatica.md` quedó excluido): aprobada. Advisories no bloqueantes para después: en enforce, un GateError/OSError de la propia revisión de la base deja empezar el job (falla abierto); enforce confía en un archivo de caché que el guard no protege; `base_sha` y `--sha` sin validar forma de sha; `record_job` en el backfill espera el timeout completo del lock (el test lo simula); `--refresh` borra el rojo antes de chequear la configuración; el reintento usa el mismo worktree; un `config` guardado en el job tapa un rojo posterior; `resolve_sha` en blanco con el lock tomado deja pasar en enforce; `rmtree` que no logra borrar no avisa.

