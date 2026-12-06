# U13 (seguimiento) · Suite en paralelo en el CI y `test_flow` partido

Seguimiento de U13 en `docs/PLAN.md` §6.8: «partir `test_flow` y usar `tests.run_parallel` en el CI». Rama: `feat/u13-ci-paralelo`, desde `develop` (096cf43, ya con C3).
Riesgo: item 5 (CI) y item 6 (partir tests puede perder casos sin que nada falle) → verificación independiente.

## Specs

- **S1** (U13, PLAN §6.8) «Runner con la librería estándar que reparta los módulos entre núcleos (~4 → ~1,5 min), partir `test_flow` por clases (~1 min) y usarlo en el CI (Windows ~18 → 5-7 min, estimado). Cambio de CI: verificación aparte.»
- **S2** (U13, PLAN §6.8, orden sugerido) «Seguimiento de U13: partir `test_flow` y usar `tests.run_parallel` en el CI.»
- **S3** (contexto, 2026-12-06) El job `spine tests (windows-latest, py3.10)` se cortó tres veces en el tope de 30 minutos (30m3s) sin tests fallidos; el PR #105 subió el tope a 45 minutos como parche.
- **S4** (backlog U13, `odd/tasks/backlog-u9-u10-u13-red.md` S1) Fuera de alcance entonces: «cambiar los workflows de CI (se hará en otro issue, con verificación aparte), partir `test_flow` por clases y agregar dependencias.» Ahora entran los dos primeros; sigue fuera agregar dependencias.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1, S2, S4 | Partir `tests/test_flow.py` por clases en varios módulos (bases compartidas en un módulo de apoyo), con el mismo conjunto de tests (conteo y nombres de método iguales) | worker | hecho | 98df7cc |
| T2 | S1-S3 | `ci.yml` y `ci-macos.yml` corren `python -m tests.run_parallel`, con la salida de un fallo visible en el log; README/PLAN al día | worker | hecho | (ver L3) |
| T3 | S1-S4 | Verificación independiente (ningún test perdido, fallos visibles, mismo resultado que la corrida secuencial) y tiempos reales del CI | verify | hecho (L4, L5) | ver L5 |

## Log

- **L1** (usuario) «vamos ahora con U13».
- **L2** Estado de partida: `tests/test_flow.py` tiene 2898 líneas y 21 clases (la más grande, `MergeTests`, ~609 líneas; bases `FlowBase`, `MergeBase` y `HandoffBase`). `tests/run_parallel.py` reparte por módulo (`python -m unittest <module>` por subproceso, `-j N`). `ci.yml` corre `python -m unittest discover -s tests -v` en ubuntu/windows × py3.10/3.12 con tope de 45 min (PR #105); `ci-macos.yml` igual con tope de 30.
- **L3** T1 y T2. **T1** (98df7cc) `test_flow` partido: bases, constantes y ayudas en `tests/flow_support.py`; tests en `test_flow_queue` (43, 13 s), `test_flow_publish` (35, 11 s), `test_flow_merge` (35, 35 s), `test_flow_handoff` (35, 35 s), `test_flow_remote` (36, 35 s). `tests/test_flow.py` queda como reexportación sin tests porque 12 módulos más importan `FlowBase`, `JID`, `git`… de él (editarlos queda fuera de las rutas permitidas). Igualdad: ids `Clase.método` antes (184, únicos, guardados en el temp del SO) y después (184 = 43+35+35+35+36, 0 en `test_flow`), listas ordenadas idénticas. Suite: `tests.run_parallel --list` 2732 antes y después; `python3 -m tests.run_parallel` 2732 OK (9 omitidos), 80,5 s. **T2** `ci.yml` (job spine) y `ci-macos.yml` corren `python -m tests.run_parallel` (`-j` por defecto = `os.cpu_count()`); topes 45/30 sin cambio. El runner ya imprimía la salida completa del subproceso que falla (traceback incluido) y sale 1 (probado en `test_failure_exits_nonzero_and_shows_name_and_traceback`, import error y crash), así que no hizo falta código nuevo. Sintaxis de `run_parallel.py` válida para 3.10 (`ast.parse(feature_version=(3,10))`; no hay python3.10 local). El job de ast-grep real de `ci.yml` sigue con `unittest discover -p`. README y PLAN §6.8 al día; tiempos reales pendientes (T3).
- **L4** Verificación independiente local (T3): sin bloqueantes. Ids iguales en base y HEAD (2732, sin duplicados; los 184 de `test_flow` 1:1 en los 5 módulos), cuerpos de las 22 clases idénticos (ast), mismo resultado secuencial y paralelo (py3.12 82,7 s; `-j 1` 486,6 s; py3.10 74,7 s), un fallo y un error de import inyectados salen con nombre, traceback y exit 1. M1 (aviso): `run_parallel` imprime la salida de cada módulo al terminar y sin tope por módulo, así que un módulo colgado hasta el tope del job no nombra el test en curso (`discover -v` sí); queda como riesgo conocido. m1/m2 (docs) corregidos: README ya no lista U13 como pendiente y dice «Más de 2700 tests»; título de PLAN §6.8. Falta: tiempos reales del CI (ubuntu/windows × 3.10/3.12 y macOS) en el PR.
- **L5** Tiempos reales del CI del PR #109 (run 47672968902, todo en verde): spine tests windows py3.10 14 min y py3.12 14 min (antes ~30 y cortado tres veces en el tope de 30), ubuntu py3.10 2 min y py3.12 1 min (antes ~6,5). Con el doble de margen sobre 14 min, el tope del job de tests en `ci.yml` vuelve de 45 a 30 min. PLAN §6.8 al día.
