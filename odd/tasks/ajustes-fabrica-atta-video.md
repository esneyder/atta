# Ajustes de la fábrica tras la auditoría de atta-video

Auditoría de solo lectura (2026-12-06) del proyecto `atta-video`, creado desde cero por Atta: 28 jobs, US$ 172,45, 753 tests. Rama `feat/ajustes-fabrica-atta-video` (desde `origin/develop` dff6350), worktree `.worktrees/ajustes-fabrica`; PR contra `develop`. Engram: `odd/ajustes-fabrica-atta-video/tasks`.

## Specs

Cada spec cita la fila del reporte que el usuario aprobó (L2) y la evidencia reproducida.

- **S1** (rondas) «**Las rondas no tienen tope real.** El contador parece reiniciarse al volver de needs-human.» Evidencia: «Job #1: 9 veces en needs-human, 5 de ellas justo después de que la Reina aprobó. Job #50: 6 ciclos de refutación y sigue en review con `review_rounds=3`.» Dirección: «contar las rondas aunque el job pase por needs-human, para que `max_total_rounds` corte de verdad. Poner un tope a los ciclos de refutación.» Diagnóstico (L4): no es un reinicio. `needs-human → build` no suma ningún contador (`machine.py:71-72`, `ROUND_COUNTERS` solo tiene `gate` y `review`), así que cada respuesta humana abre una ronda invisible: #50 tuvo 7 builds con `total_rounds=3`, #1 tuvo 11 builds con `total_rounds=0`. Tras la ronda 3 de review el job escala a needs-human en cada CHANGES y la persona vuelve a mandarlo a build. Las salidas `approve → needs-human` del #1 eran la falla de entrega por artefactos de los checks, ya corregida en U15.
- **S2** (riesgo) «**Riesgo subestimado.** El #50 (cálculo de tiempos de subtítulos) entró como `low`, con revisores Haiku, y ya va en US$ 11,18.» Dirección: «subir el riesgo ante algoritmos numéricos o de tiempos, o cuando un archivo ya tuvo rondas antes.»
- **S3** (alcance) «**Cambios fuera de `FILES:` llegan al merge.** Job #22 (README) y job #50 (GUIA) solo recibieron un aviso.» Dirección: «Que `atta init` deje `scope.enforce` activado por defecto, o que la Reina bloquee.»
- **S4** (lecciones) «**Las lecciones se acumulan sin consolidar y no se versionan.** 104 lecciones, casi todas con `Veces: 1`, con slugs `-2`/`-3` y unas 15 variantes de «ayuda a 40/80 columnas». Además `?? atta/memory/` está sin commitear.» Dirección: «La cosecha debe agrupar lecciones parecidas y subir `Veces`, la memoria debe ir en git (M2/J2 del PLAN), y las lecciones repetidas deben volverse checks.»
- **S5** (checks) «**`checks.json` no está commiteado y el Filtro solo corre unittest.** La copia de trabajo agrega un venv con dependencias que no está en `develop`. No hay lint ni ast-grep (K4 no se usa).» Dirección: «`atta doctor` debe avisar si `checks.json` tiene cambios sin commitear, y `atta init` debe proponer lint y reglas ast-grep según el lenguaje.»
- **S6** (pruebas) «**Pruebas frágiles cuando falta una dependencia.** Con el `python3` del sistema, que no tiene Pillow, `test_vectorizar` da 13 fallas y 3 errores en lugar de saltarse.» Dirección: «Una lección o regla de la Jardinera code: dependencia opcional = `skipUnless`.»
- **S7** (duplicación) «**Código duplicado.** Los helpers privados de `video_nuevo.py` se importan en 7 módulos, hay unas 7 copias de la escritura atómica, y `cli.py:619-671` decide cada comando con una cadena de `elif`.» Dirección: «La Jardinera code (lente de legibilidad) en tier T1 con riesgo bajo no lo detecta. Agregar la regla «un helper compartido va en un módulo común».»
- **S8** (fuera de Atta y CI) «**Trabajo hecho fuera de Atta y sin CI.** El PR #47 (la guía) se hizo a mano, igual que los PR #44, #46 y #48 de `develop` a `main`. No existe `.github/workflows`.» Dirección: «Que `atta init` genere un CI que corra `checks.json`, y una auditoría que marque commits en `develop` sin job.»
- **S9** (docs) «**Documentación incompleta.** El README no muestra `personaje crear`, `listar`, `vectorizar` ni `validar`.» Dirección: «Criterio fijo para la Guía y la Cortadora: todo subcomando nuevo aparece en el README.»
- **S10** (costo) «**Costo por etapa vacío.** `cost_usd: null` en todos los eventos; el costo solo existe por job.» Dirección: «Guardar el `total_cost_usd` del runner en cada evento de etapa.»
- **S11** Documentación al día con cada capacidad (regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando»): README, `docs/design/arquitectura.md` donde aplique y PLAN §6.9.

## Decisiones

Respondidas por el usuario (L5):

- **D1** (S1) «Contar y mostrar, sin tope»: `total_rounds` y el tablero dicen la verdad («vez N»); la persona siempre puede mandar otra ronda. Las rondas humanas no cuentan contra `max_total_rounds`.
- **D2** (S3) «Activo en proyectos nuevos»: `atta init` escribe `scope.enforce=true`; los proyectos existentes no cambian y `atta doctor` sugiere activarlo.
- **D3** (S4) «Solo consolidar; versionar en M2»: aquí la cosecha agrupa duplicados y sube `Veces`; el commit de la memoria lo hace J2.
- **D4** (S8) «Con una opción --ci»: `atta init --ci` genera el workflow; sin la opción no toca `.github/` y `atta doctor` avisa si falta CI.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1, S11 | Rondas visibles tras needs-human: contador `human_rounds`, `total_rounds` con todas las rondas de build, tope según D1; tope de ciclos de refutación; el tablero y `atta status` muestran «vez N». Risk: item 3 (contadores de `job.json` que leen el tablero, el diario y los timeouts) → verify | inline, test-first | hecho; falta verify | — |
| T2 | S3, S11 | Alcance `FILES:` que bloquea según D2. Risk: item 3 (cambia el comportamiento por defecto del Filtro) → verify | inline, test-first | pendiente | — |
| T3 | S4, S11 | Cosecha que consolida: slugs `-N` y reglas parecidas suben `Veces` en vez de crear otra lección; aviso de lecciones repetidas candidatas a check; versionado según D3. Risk: item 1 (reescribe `atta/memory`) → verify | inline, test-first | pendiente | — |
| T4 | S5, S11 | `atta doctor` avisa `checks.json`/`config.json` sin commitear y Filtro sin lint ni ast-grep; `atta init` propone checks por lenguaje | inline, test-first | pendiente | — |
| T5 | S8, S11 | CI generado por `atta init` (según D4) que corre `checks.json`; `atta doctor` marca commits en la rama de integración sin job ni PR de Atta. Risk: item 5 (CI) → verify | inline, test-first | pendiente | — |
| T6 | S2, S11 | Reglas de riesgo: algoritmos numéricos o de tiempos y archivos con rondas previas suben a `medium` | inline, test-first | pendiente | — |
| T7 | S6, S7, S9 | Plantillas de agentes: Jardinera code (dependencia opcional = `skipUnless`, helper compartido en módulo común), Guía y Cortadora (subcomando nuevo en el README) | inline | pendiente | — |
| T8 | S10, S11 | `cost_usd` del runner en el evento de cada etapa | inline, test-first | pendiente | — |
| T9 | S1-S11 | Integración: PLAN §6.9, suite completa, PR a `develop` | inline | pendiente | — |

Orden: T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9. Cada tarea va en su propio commit; las que tienen Risk llevan verificación independiente antes de seguir.

## Log

- **L1** (usuario) «analicemos el proyecto /Users/esneyder/Documents/AI Generator/atta-video que fue creado desde cero con atta, revisemos si esta cumpliendo con todo el plan de arquitectura del flujo, calidad del codigo, revisiones, pruebas, etc para ver si debemos ajustar algo en la fabrica»
- **L2** (usuario, sobre el reporte de 10 hallazgos y la propuesta «armo el documento `odd/tasks/ajustes-fabrica-atta-video.md` con estos puntos como specs y tareas, y empiezo por el 1») «si dale, hagamozlo»
- **L3** (usuario) «documente todo para ahora implementarlo»
- **L4** Diagnóstico de S1 sobre `atta-video/atta/jobs/*/events.jsonl`: #50 `review>build` ×3, luego `review>needs-human` y `needs-human>build` ×3, después `approve>needs-human>awaiting-merge>merged` (hoy fusionado), con `total_rounds=3`; #1 tiene `needs-human>build` ×10 con `total_rounds=0`. La suite de atta-video pasa en el venv del Filtro; con el `python3` del sistema fallan 16 tests de `test_vectorizar` por la falta de Pillow. El checkout principal de atta tiene trabajo de M2 J1 sin commitear en `feat/m2-bitacora`; esta rama sale de `origin/develop` en un worktree aparte para no tocarlo.
- **L5** (usuario) Decisiones: D1 «Contar y mostrar, sin tope (Recomendada)», D2 «Activo en proyectos nuevos (Recomendada)», D3 «Solo consolidar; versionar en M2 (Recomendada)», D4 «Con una opción --ci (Recomendada)».
- **L6** T1 implementado: `needs-human → build` suma `human_rounds` y `total_rounds` (carpeta `round-N/` nueva, así la Cortadora recibe la revisión que escaló y no pisa el `build.md` anterior) cuando el job escaló desde build o después (`escalated_from`, presente solo mientras espera; un job viejo sin el campo cuenta); el tope K13 usa `auto_rounds` = total − humanas. `atta status` muestra `3/6+2`; el tablero cuenta las rondas humanas aparte («tuyas») y el panel `rounds_exhausted` las nombra. El tope de ciclos de refutación no hace falta con D1: cada refutación pertenece a una ronda de review, que ya está acotada por `max_rounds` y por `max_total_rounds`. Suite 2324: solo falla `test_cli.GateInProcessTest.test_pass_exit_0`, que ya fallaba en la base cuando se corre desde un worktree anidado (`REPO_ROOT` apunta al checkout padre).
