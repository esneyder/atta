# Guard sin intentos perdidos + P1 (tests nuevos en rojo contra la base)

Dos mejoras de la fábrica tras las corridas del sandbox de dic-2026. Rama `feat/guard-intentos-p1` desde `develop`; PR contra `develop`.
T1 es corta (plantillas); T2-T4 son P1 (Filtro compartido por todos los jobs: Risk item 3 → verify).

## Specs

- **S1** (guard) Propuesta aceptada (L1): «Que la Cortadora no pierda intentos con el guard. […] la Cortadora chocó con el guard en 4 de 8 jobs (#72, #73, #74, #86). Pasó por dos motivos: pasarle código a python por heredoc y nombrar `atta/checks.json` en un comando. […] El arreglo probable es poner esas dos reglas en la plantilla de la Cortadora y en `check_templates.py`, para que no lo intente.» Medición (L2): 18 negativas en el historial del sandbox, todas de la Cortadora: 9 «Un subagente no puede nombrar la configuración del guard ni la de Atta en un comando (.claude/, atta/config.json, atta/checks.json). Si necesitas leerla, usa la herramienta Read; si hay que cambiarla, lo hace una persona.» y 9 «Atta no deja pasar código a python[3] por un heredoc: no puede verificarlo. Escribe el script en un archivo y ejecútalo.»
- **S2** (P1) `docs/PLAN.md` §6.3, textual: «| P1 | «Un test que pasa de los dos lados del bug no prueba nada» (regla repetida en el checklist) | **RED contra la base**: el Filtro corre los tests nuevos del job sobre el commit base; tienen que fallar ahí y pasar en la cabeza | Script | Mecaniza K2 («bugfix empieza con test rojo»), hoy prosa |» y §H3: «sigue pendiente la otra mitad de P1: correr los tests *nuevos* del job sobre la base». Propuesta aceptada (L1): «Hoy el Filtro comprueba que los tests pasan con el cambio, pero no que fallarían sin él. […] P1 corre los tests nuevos sobre la base y exige que fallen ahí.»
- **S3** Reglas vigentes: multiplataforma (Windows, macOS, Linux); solo stdlib; configuración solo por humanos; un cambio visible a proyectos existentes se avisa con `atta doctor`/`atta init --check`; README, ayuda y docs al día con cada comportamiento.

- **S4** (P1, decisiones del usuario, L5) textuales:
  1. «Todo job que agregue o cambie tests (Recomendado)»: «Feature o bug con tests nuevos: al menos uno debe fallar en la base. Bug sin tests sigue fallando como hoy; refactor/docs sin tests se omiten.»
  2. «Clave gate.red_base, default warn (Recomendado)»: «warn: solo deja un aviso en checks.md y en el evento (junta datos sin gastar rondas). enforce: devuelve una ronda a la Cortadora con el mensaje. Se anuncia en atta doctor.»
  3. «Comando red opcional + fallback (Recomendado)»: «Clave opcional "red" en checks.json que recibe los archivos de test del job (por variable de entorno o archivo de lista, seguro en Windows). Sin ella: corre todos los checks y exige que falle uno que estaba verde en la base.»
  Decisiones técnicas (agente, L5): un rename puro (R100) no cuenta como test nuevo; requisito «al menos uno de los archivos de test del job falla en la base»; resultado en caché por `(base_sha, hash de los archivos superpuestos)`.

## Tasks

| ID | Specs | Route | Estado | Commit |
|---|---|---|---|---|
| T1 | S1, S3 | Plantilla de la Cortadora: scripts en archivo (nunca heredoc a python) y leer config con Read (nunca nombrarla en un comando); tokens en `check_templates.py`; tests y README | worker | hecho (L3) | 43d2c78 |
| T2 | S2 | Mapa: qué hace hoy el Filtro con la base (H3/U8, regla «bugfix empieza en rojo» de backlog T4) y diseño de P1 con decisiones abiertas | explore | pendiente | — |
| T3 | S2-S4 | Implementar P1 según las decisiones de T2. Risk: item 3 (Filtro compartido) → verify | pendiente | pendiente | — |
| T4 | S1-S3 | Corrida en el sandbox | usuario | pendiente | — |

## Log

- **L1** (usuario) «perfecto, demosle a esos 2 puntos» (sobre la propuesta: 1. que la Cortadora no pierda intentos con el guard; 2. P1, correr los tests nuevos del job contra la base).
- **L2** Medición en `atta-sandbox/atta/jobs/.work/work.log`: 18 `guard-deny`, todos `atta-cortadora`; 9 por nombrar config en un comando, 9 por heredoc a python/python3.
- **L3** T1 (S1, S3), commit `43d2c78`. Plantilla `atta-cortadora.md`: dos reglas nuevas en «Hard rules» (nunca nombrar `.claude/`, `atta/config.json` ni `atta/checks.json` en un comando, se leen con Read; nunca código a `python`/`python3` por heredoc, el script se escribe con Write en la carpeta temporal del sistema, que el guard permite, y se ejecuta ese archivo). Cuatro tokens nuevos en `atta/templates/claude/check_templates.py` (el checker vive ahí; `scripts/check_templates.py` no existe) y dos tests en `tests/test_templates.py`; README §2.2 documenta la regla y que `atta init --check`/`--force` la lleva a proyectos existentes. Solo la Cortadora: es la única con denegaciones en L2. RED observado: los 2 tests nuevos fallaron (41 tests, failures=2) antes de tocar la plantilla; después `test_templates*`: 41 OK; `check_templates.py`: «OK: 12 plantillas válidas.»; `python3 -m tests.run_parallel`: 2768 tests OK (skipped=9).
- **L4** (T2, explore) Mapa: `gate.run_gate` (`gate.py:1360`), checks como comandos libres (`load_checks` `gate.py:312`, `_run_check` `gate.py:760`); base H3 `baseline.check` (`baseline.py:301`) con caché `<jobs>/.baseline/<sha>.json`; U8 `failing_checks` (`baseline.py:93`); tests del job `job_test_files` (`baseline.py:253`, A/M/R, R100 cuenta); superposición `passes_on_base` (`baseline.py:260`, `copy2`, todos los checks, sin caché); regla bugfix `_bugfix_red_failure` (`gate.py:1301`, solo label bug y `gate.bugfix_red` enforce, default off, `KIND_CODE`). Huecos: lint o check ya rojo en la base cuenta como «rojo» (no resta `failing_checks`); solo bugs; R100 da falsos positivos; sin caché.
- **L5** (usuario) Decisiones de P1: ver S4 (las tres opciones recomendadas).
