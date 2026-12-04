# U14: el checkout principal al día antes de leerlo

Hallazgo en atta-video (#21): la Exploradora leyó el checkout principal en `develop` pero en el commit inicial (463f8f2), nunca actualizado tras los merges; para ella `atta_video/` no existía y pidió información innecesaria (needs-info). Rama: `feat/u14-checkout-fresco` (desde `develop`). PR contra `develop`.

## Specs

- **S1** Al inicio de cada vuelta del conductor (`atta work`), y en `atta queue` (camino de `/atta run`, no en `--plan`), la espina hace `git fetch origin` y `git merge --ff-only origin/<integration_branch>` sobre el checkout principal. Una sola vez por vuelta, sin hilos en paralelo.
- **S2** (decisión del usuario: «Que git decida (Recomendada)» — «El fast-forward ya protege tus cambios: si los archivos que entran no tocan lo que editaste, avanza y tus cambios quedan intactos. Si chocan, git se niega y Atta espera con el motivo. Así tu checks.json local no frena nada.») Cambios locales sin commit no impiden el intento; si git se niega, no se fuerza nada.
- **S3** Si no se puede actualizar (otra rama o HEAD suelto, develop local divergido de origin, git se niega por cambios locales que chocan, fetch falla), las etapas que leen el checkout principal (intake/Exploradora, spec/Guía, spec-review/Vigía) esperan (`wait`) con un motivo claro que dice cómo arreglarlo, en lugar de gastar agentes leyendo código viejo. Build, review y approve no cambian (leen el worktree, que ya sale de `origin` fresco).
- **S4** El conductor registra en su log y en `status.json` cuándo actualizó (de qué commit a cuál) o por qué no pudo; `atta doctor` y el aviso de frescura del Filtro siguen como hoy.

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S1-S4 | Helper de fast-forward + gancho en la vuelta del conductor y en `atta queue` + espera en intake/spec/spec-review + docs. Risk: item 4 (git en el checkout principal mientras corren jobs) y 3 (cambia `atta queue`/`atta next`) → verify | hecho (L4, L5); verify con 2 bloqueantes corregidos | 2f0e5a6, 3701a40 |

## Log

- **L1** (usuario) Reporte de su agente en atta-video: «la Exploradora lee el checkout principal de atta-video. Ese checkout estaba en develop, pero en el commit inicial (463f8f2): nunca se había actualizado con lo mergeado. Para ella, atta_video/ no existía. […] Para que no se repita: cada vez que se mergee algo, el checkout principal tiene que quedar al día antes de correr Atta: `git fetch origin && git merge --ff-only origin/develop`. Si el conductor no lo hace solo, este paso se lo podrías proponer al mantenedor de Atta como mejora.» Usuario: «por aca salio otro fix que podemos mejorar».
- **L2** (usuario) Cambios locales: «Que git decida (Recomendada)».
- **L3** Mapa: intake (`next.py:777`), spec (`:812`) y spec-review (`:832`) leen `Repository root`; build/review/approve leen el worktree, creado tras `git fetch` desde `origin/<integración>` (`flow.py:728-730`). Frescura hoy solo avisa (`gate.freshness` `gate.py:758-785`, `doctor.py:301-315`); `work.run_pass` (`work.py:350-389`) no corre git; el guard no bloquea `git merge` de agentes, así que debe hacerlo la espina. Helpers: `baseline.fetch_origin`, `gate.main_branch_problem`, `gate.dirty_entries`, ancestro en `freshness`.
- **L4** T1 (worker, 2f0e5a6): `atta/spine/fresh.py` (`refresh_main`, `local_problem`, `wait_reason`, registro en `<jobs>/.work/fresh.json`), gancho al inicio de `run_pass` (antes de lanzar hilos) y en `atta queue` (no en `--plan`, no en el hijo del conductor), `atta next` espera en intake/spec/spec-review; log y `status.json` → `fresh` solo en cambios o fallas. RED no observado (código antes que tests); 27 tests.
- **L5** Verificación: S1 y S4 PASS. Bloqueantes: B1 con `merge.autoStash=true` el fast-forward guardaba y reaplicaba cambios con marcas de conflicto y decía éxito; B2 un registro de falla seguía frenando tras el arreglo a mano. Corregido en 3701a40 (`--no-autostash`, registro con HEAD y rama, git en locale C, mensaje de fetch con la línea `fatal:`), RED→GREEN por hallazgo. Suite 1972 OK.
