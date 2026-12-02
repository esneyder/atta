# Cortadora sin build.md: el job queda trabado en build

Bug visto en la corrida del sandbox (jobs #41 y #43, dic-2026). Bloquea la validación de F4.x/H3 y es la base del conductor autónomo (PLAN §6.7 A3).
Rama: `fix/missing-build-artifact` (desde `origin/develop`).

## Specs

- **S1** Hallazgo (transcripciones de Claude Code del sandbox): la Cortadora escribió `round-1/build.md` con un heredoc de Bash (`cat > …/build.md <<'EOF'`); el guard lo negó con «Atta no deja escribir en la ruta protegida «…/round-1/build.md» desde la terminal»; la Cortadora devolvió `STATUS: DONE` igual, sin probar la herramienta Write. Arreglo: la plantilla de la Cortadora dice que `build.md` se escribe siempre con la herramienta Write (nunca con la terminal: heredoc, `>`, `tee`, `cp`, python) y que no devuelve DONE si no pudo escribirlo.
- **S2** Hallazgo: `next._build` (`if not c.fresh(build): return _cortadora_spawn(...)`) no tiene contador ni salida: `atta next` reimprime el mismo spawn para siempre y el skill de `/atta` se detiene («the same spawn right after those agents finished … stop this job»). Arreglo: cuando la Cortadora ya corrió en esta entrada a build y no dejó `build.md` fresco, `atta next` relanza **una sola vez** con un prompt que nombra qué falta y cómo escribirlo (herramienta Write, ruta exacta); si vuelve a faltar, el job pasa a `needs-human` con un motivo en español que lo explica, sin gastar ronda. El skill reconoce ese spawn como acción nueva.
- **S3** Hallazgo: tras un `sync_conflict` (approve/awaiting-merge → build) la ronda sigue igual, `stage_since` se mueve y el `build.md` viejo de esa ronda deja de contar; el prompt no dice que hay que reescribirlo. Arreglo: el prompt de la Cortadora en esa vuelta dice explícitamente que reescriba `round-N/build.md` para esta vuelta (con Write), y el reintento único de S2 cubre el caso en que no lo haga.
- **S4** Reglas vigentes: multiplataforma; solo stdlib; mensajes en español con la voz de Atta; el guard no cambia (escribir en `atta/` desde la terminal sigue negado); `atta init --check`/doctor avisan que la plantilla cambió; README al día.

## Tasks

| ID | Specs | Route | Estado | Commit |
|---|---|---|---|---|
| T1 | S1-S4 | Plantilla de la Cortadora, reintento único y needs-human en `next._build`, prompt tras sync_conflict, skill, tests y README (worker) | pendiente | — |
| T2 | S1-S4 | Verificación independiente (Risk item 3: `atta next` lo usan todos los jobs) y destrabe de #41/#43 en el sandbox | pendiente | — |

## Log

- **L1** (usuario) tras ver #41 y #43 trabados: «Sí, arréglalo ahora y luego A3 (Recomendado)». Evidencia: Cortadora #41 `agent-a4df8db72476d3b7c` (commit 8496a58, build.md negado por el guard, handback DONE); Cortadora #43 `abc1e2f190c2c9ee4` (merge 964a4d0, build.md negado, handback DONE); `next.py:728-740` sin contador; `flow.py:986-1007` `_apply_rework` no cambia de ronda.
