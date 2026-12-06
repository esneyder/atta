# Guard sin intentos perdidos + P1 (tests nuevos en rojo contra la base)

Dos mejoras de la fábrica tras las corridas del sandbox de dic-2026. Rama `feat/guard-intentos-p1` desde `develop`; PR contra `develop`.
T1 es corta (plantillas); T2-T4 son P1 (Filtro compartido por todos los jobs: Risk item 3 → verify).

## Specs

- **S1** (guard) Propuesta aceptada (L1): «Que la Cortadora no pierda intentos con el guard. […] la Cortadora chocó con el guard en 4 de 8 jobs (#72, #73, #74, #86). Pasó por dos motivos: pasarle código a python por heredoc y nombrar `atta/checks.json` en un comando. […] El arreglo probable es poner esas dos reglas en la plantilla de la Cortadora y en `check_templates.py`, para que no lo intente.» Medición (L2): 18 negativas en el historial del sandbox, todas de la Cortadora: 9 «Un subagente no puede nombrar la configuración del guard ni la de Atta en un comando (.claude/, atta/config.json, atta/checks.json). Si necesitas leerla, usa la herramienta Read; si hay que cambiarla, lo hace una persona.» y 9 «Atta no deja pasar código a python[3] por un heredoc: no puede verificarlo. Escribe el script en un archivo y ejecútalo.»
- **S2** (P1) `docs/PLAN.md` §6.3, textual: «| P1 | «Un test que pasa de los dos lados del bug no prueba nada» (regla repetida en el checklist) | **RED contra la base**: el Filtro corre los tests nuevos del job sobre el commit base; tienen que fallar ahí y pasar en la cabeza | Script | Mecaniza K2 («bugfix empieza con test rojo»), hoy prosa |» y §H3: «sigue pendiente la otra mitad de P1: correr los tests *nuevos* del job sobre la base». Propuesta aceptada (L1): «Hoy el Filtro comprueba que los tests pasan con el cambio, pero no que fallarían sin él. […] P1 corre los tests nuevos sobre la base y exige que fallen ahí.»
- **S3** Reglas vigentes: multiplataforma (Windows, macOS, Linux); solo stdlib; configuración solo por humanos; un cambio visible a proyectos existentes se avisa con `atta doctor`/`atta init --check`; README, ayuda y docs al día con cada comportamiento.

## Tasks

| ID | Specs | Route | Estado | Commit |
|---|---|---|---|---|
| T1 | S1, S3 | Plantilla de la Cortadora: scripts en archivo (nunca heredoc a python) y leer config con Read (nunca nombrarla en un comando); tokens en `check_templates.py`; tests y README | worker | pendiente | — |
| T2 | S2 | Mapa: qué hace hoy el Filtro con la base (H3/U8, regla «bugfix empieza en rojo» de backlog T4) y diseño de P1 con decisiones abiertas | explore | pendiente | — |
| T3 | S2, S3 | Implementar P1 según las decisiones de T2. Risk: item 3 (Filtro compartido) → verify | pendiente | pendiente | — |
| T4 | S1-S3 | Corrida en el sandbox | usuario | pendiente | — |

## Log

- **L1** (usuario) «perfecto, demosle a esos 2 puntos» (sobre la propuesta: 1. que la Cortadora no pierda intentos con el guard; 2. P1, correr los tests nuevos del job contra la base).
- **L2** Medición en `atta-sandbox/atta/jobs/.work/work.log`: 18 `guard-deny`, todos `atta-cortadora`; 9 por nombrar config en un comando, 9 por heredoc a python/python3.
