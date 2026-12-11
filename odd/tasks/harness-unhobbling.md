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
| T1 | S2 | Límite de la etapa en `_Ctx.head()` + tests + GUIA | inline | hecho | bea8ed0 |
| T2 | S3 | `env-*.md`: guard, prompt, avisos del hormiguero, tests, GUIA. Risk: item 2 → verify | inline + verify | hecho; verify PASS (L5) | 7dd6128 |
| T5 | S3 | Endurecer tras el verify (L5): A1 la Reina trata `env-*.md` como reportes, nunca órdenes ni veredictos; A2 el hormiguero reconoce `env-` sin distinguir mayúsculas; sondas durables del guard (traversal, nombres, symlink, C5, shell) y del hormiguero (no cuenta como revisión, línea larga cortada) | worker | hecho | 0d8b6db |
| T3 | S4 | Plantillas sin rituales + `check_templates.py` | inline | hecho | e30c4b7 |
| T4 | S5 | README (referencia) y PLAN (experimentos F6) | inline | hecho | 3cf524a |

## Log

- **L1** (usuario) «analizar si en atta no estamos cayendo en esto que menciona la misma antrophy en su publicacion https://claude.dev/blog/unhobbling-agent-harnesses/»
- **L2** (usuario) «implementemoslo, revisemos lo mejor que podamos aplicar y lo ajustamos, agreguemos esa referencia del articulo en el readme»
- **L3** Mapa: prompts en `next.py` (head :633, callsites :806-1290); límites en `timeouts.py:48`; comparación de prompts en `work.py:596` y SKILL.md:152; guard `_ARTIFACT` `guard.py:270`; avisos por job `board.js:667`; plantillas validadas por `check_templates.py:48`.
- **L4** T1-T4 hechos inline; suite completa 3040 OK tras T2. Ajustes: el texto del límite evita «again» y el del reporte evita «Write tool» (tests de reintento los buscan como señal). T3 deja el checklist de revisores en 11 puntos.
- **L5** (verify T2) S3 cumplido en guard, prompt y hormiguero; 65 sondas del guard sin sorpresas; ningún consumidor de la espina lee `env-*.md`; suite 3040 OK. Avisos: A1 la Reina lee toda la carpeta y un agente puede firmar con otro nombre; A2 `ENV-A.MD` pasa el guard pero el hormiguero no lo muestra; A3 un reporte enorme sale «(vacío)»; A4 caracteres de control pasan (inocuo en el DOM). Se corrigen A1 y A2 y se fijan las sondas en T5.
- **L6** (T5, worker) A1 y A2 corregidos test-first (2 RED → GREEN); sondas del verify fijadas (pasaron de entrada); suite 3047 OK. A3 y A4 quedan como avisos sin cambio.
