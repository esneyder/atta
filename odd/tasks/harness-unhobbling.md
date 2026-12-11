# Unhobbling · Quitarle a la colonia la estructura que ya no ayuda

Fuente: «Unhobbling agent harnesses» (Anthropic, https://claude.dev/blog/unhobbling-agent-harnesses/). Rama `feat/harness-unhobbling` desde `develop` (57fdbf9).
Se aplica lo que no necesita medición; lo estructural (menos revisores, menos roles) queda como experimento de F6 en `docs/PLAN.md`. T2 toca el guard (Risk: item 2) → verificación independiente.

## Specs

- **S1** (usuario) «implementemoslo, revisemos lo mejor que podamos aplicar y lo ajustamos, agreguemos esa referencia del articulo en el readme».
- **S2** (propuesta aceptada, punto 1) Mostrar el tiempo: cada prompt de agente dice el límite de su etapa (`timeouts.limits`) y qué pasa al pasarse. El texto es determinista (sin reloj): `work.py` y `/atta run` comparan prompts para detectar un spawn repetido.
- **S3** (propuesta aceptada, punto 2) Reporte de entorno: un agente que escribe archivos puede dejar `env-<agente>-<etapa>[-<ronda>].md` en la carpeta del job (archivo faltante, herramienta que falla sin error, credencial, guard que niega algo necesario), aparte de su veredicto. El guard lo permite; el hormiguero lo muestra en los avisos del job.
- **S4** (propuesta aceptada, punto 4) Quitar rituales de verificación redundantes de las plantillas: la autorrevisión de la Cortadora (la revisa una Jardinera después) y el «Re-read the full diff top-down, then bottom-up» de los checklists.
- **S5** (S1) README con la referencia al artículo; PLAN con los experimentos estructurales (revisión solo en la ronda final, revisores opcionales en riesgo alto, intake+spec en un agente, `--effort`) para medir en F6.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S2 | Límite de la etapa en `_Ctx.head()` + tests + GUIA | inline | pendiente | |
| T2 | S3 | `env-*.md`: guard, prompt, avisos del hormiguero, tests, GUIA. Risk: item 2 → verify | inline + verify | pendiente | |
| T3 | S4 | Plantillas sin rituales + `check_templates.py` | inline | pendiente | |
| T4 | S5 | README (referencia) y PLAN (experimentos F6) | inline | pendiente | |

## Log

- **L1** (usuario) «analizar si en atta no estamos cayendo en esto que menciona la misma antrophy en su publicacion https://claude.dev/blog/unhobbling-agent-harnesses/»
- **L2** (usuario) «implementemoslo, revisemos lo mejor que podamos aplicar y lo ajustamos, agreguemos esa referencia del articulo en el readme»
- **L3** Mapa: prompts en `next.py` (head :633, callsites :806-1290); límites en `timeouts.py:48`; comparación de prompts en `work.py:596` y SKILL.md:152; guard `_ARTIFACT` `guard.py:270`; avisos por job `board.js:667`; plantillas validadas por `check_templates.py:48`.
