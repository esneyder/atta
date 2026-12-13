# Bucle de revisión y PR al día (hallazgos de clonai-soporte #101)

Dos fallos de Atta que dejó ver #101 (10 rondas, US$ 36): la revisión dio vueltas sobre el mismo punto y el PR de GitHub mostraba código viejo.
Rama: `feat/bucle-revision` (desde `origin/develop` fca7d6f, con #152). PR contra `develop`; el usuario lo pidió.

## Specs

- **S1** Problema: «Atta no detecta que la revisión da vueltas sobre el mismo punto. El tope de rondas de revisión llevó el trabajo a needs-human, pero cada respuesta tuya lo devolvió al mismo bucle.» Evidencia: rondas 3-7 de #101, cada una con un hallazgo `[major]` del Rastreador en `run-agent-turn.ts` sobre la misma heurística (`withoutGreeting`/`understoodSentence`), todas confirmadas por el Refutador (UPHELD). Solución propuesta: cuando N rondas de revisión seguidas (por ejemplo 3) piden cambios mayores confirmados sobre el mismo archivo y la misma función o zona, Atta escala a una persona con un mensaje que lo dice («la revisión sigue rompiendo el mismo punto: … ¿cambiamos de enfoque?»), con los hallazgos de esas rondas resumidos, en vez de mandar otra ronda de build. Cuenta aunque haya rondas humanas en medio. Risk: item 3 (ruta de revisión compartida) → verify.
- **S2** Problema: «El PR en GitHub queda atrás del trabajo… mientras el trabajo itera, el PR y su CI muestran código viejo, y tú revisas algo que ya no existe.» Evidencia: `feedback-6` de #101: «el CI del PR #110 falló … sobre el commit viejo 68c9696, del enfoque anterior». Solución propuesta: si el job ya tiene PR abierto, Atta sube la rama del job después de cada Filtro que pasa (push normal a `atta/<id>`, nunca forzado sobre una rama ajena, nunca a la rama de integración), de modo que el PR y su CI muestren el commit actual; un fallo del push no detiene el trabajo y queda como aviso. Risk: item 5 (entrega a GitHub) → verify.
- **S3** Documentación al día: GUIA, ayuda y `docs/PLAN.md`.

## Tasks

- [x] T1 — S1: detección del bucle de revisión y escalada. Route: gentle-ai-worker W1. Commit: 8288839
- [x] T2 — S2: push de la rama tras cada Filtro que pasa con PR abierto. Route: gentle-ai-worker W2, en paralelo. Commit: 554314e
- [x] T5 — S1, S2: B1 y avisos A1, A3-A5 de L5. Route: gentle-ai-worker W3. Commit: —
- [ ] T3 — S1, S2: verificación independiente. Route: gentle-ai-verify. Commit: —
- [x] T4 — S3: docs. Route: padre con el texto de los workers. Commit: —

## Log

- **L1** (propuesta del agente, verbatim) «1. Detectar el bucle de revisión y escalar con una propuesta de cambio de enfoque. 2. Subir la rama del PR después de cada Filtro que pasa.»
- **L2** (pedido del usuario, verbatim) «vale, apliquemos ese ajuste entonces en un pr nuevo».
- **L3** (evidencia) En #101 el riesgo subió a alto por «concurrencia — agrega «return (await this.dependencies.responseTimes?.policies(org…»» y por historial (`evals/golden/segunda-ronda.json`). La regla de historial solo sube a `medium` (`risk.py`, «raises the effective risk to at least `medium`»), así que con #152 desplegado ese caso queda en medio: no hace falta tocar la regla de historial.
- **L4** (evidencia de los workers) S2 en 554314e: `flow.push_after_gate`, llamado desde `cli.cmd_gate` solo si el Filtro pasa con `kind == "checks"`; push `refs/heads/<b>:refs/heads/<b>` sin force; una llamada a `gh pr view` por Filtro que pasa; RED de 2 tests. S1 en 8288839: `review_loop_rounds` (por defecto 3, entero ≥ 2); hallazgo `[blocker]`/`[major]` con línea UPHELD del Refutador; mismo archivo y símbolo compartido o líneas a ≤ 40; marca `round-N/bucle-revision.md`; el código se escribió antes que los tests (RED simulado anulando la detección). Suite completa en una copia limpia: OK salvo `test_cli` (ubicación anidada); en el checkout principal fallan 4 módulos por el `atta/config.json` sin commit que no es del agente.
- **L5** (verificación T3) **S2 PASS**: solo sube `atta/<id>` sin force; nada sin PR, con PR fusionado o cerrado, con Filtro en rojo o `merge-checks`; un `job.json` con rama alterada (develop, main, otra job, refspec, `--mirror`, salto de línea) nunca empuja. **S1 FAIL** por **B1**: `atta next` escribe la nota `round-N/bucle-revision.md` antes de correr label/comment; si esos comandos fallan, la siguiente vuelta ve la nota, cuenta cero rondas y manda a build sin comentario. Replay real de #101: salta en la ronda 5 (rondas 3-5) con el comentario esperado; sin falsos positivos en 94, 100, 102, 91, 99, 78, 79, 80, 97, 98. Avisos: **A1** cualquier token entre backticks (`,`, `false`) une hallazgos lejanos; **A2** tras saltar, otras 2 rondas sobre el mismo punto pasan sin aviso (por diseño); **A3** el motivo del aviso de push es la última línea de git (una pista); **A4** un fallo de `gh` es silencioso; **A5** `_record_pushed`/`append_event` sin protección tras un push exitoso.
- **L6** (evidencia W3, T5) RED: 12 fallos y 2 errores con los tests nuevos; GREEN 35 OK en `test_review_loop` + `test_flow_gate_push`. B1: una nota de la ronda actual con el job todavía en revisión vuelve a emitir la escalada (`n < c.round` para «ya visto»). A1: solo símbolos con forma de identificador. A3, A4, A5 resueltos como avisos. Suite completa en worktree limpio: OK salvo `test_cli` (ubicación anidada).
