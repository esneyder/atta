# Guard sin huecos, init seguro y reintento de artefactos (U20, C5, U22-U24)

Cierra los pendientes recomendados del plan: dos huecos de seguridad del guard (U20, C5), dos bordes de `atta init` (U22, U23) y el reintento de artefactos mal formados en todos los roles (U24).
Rama: `feat/guard-init-reintentos` (desde `origin/develop` 98e0171). PR contra `develop`; push y PR son decisión del usuario.

## Specs

- **S1** (U20, PLAN §6.8) Problema: «`cp`/`mv`/`install` no revisan su destino (`cp a /etc/x` pasa)». Solución: «Revisar el destino de `cp`/`mv`/`install` como el de `>`». Risk: item 2 → verify.
- **S2** (U20, PLAN §6.8) Problema: «un destino de escritura de la shell con llaves o backticks después de una ruta temporal literal (`<tmp>/{a,../evil/f}`, `` <tmp>/a`echo /../evil/f` ``) pasa y zsh escribe fuera». Solución: «negar llaves, backticks y `$(…)` en cualquier parte de un destino de escritura». Risk: item 2 → verify.
- **S3** (C5, PLAN §6.5) Problema: «El agente del job A puede escribir en el worktree de B» (`guard.py:633-640`). Solución: «Atar el guard al job del agente (`ATTA_JOB_ID` en el entorno del subagente)». Risk: item 2 → verify.
- **S4** (U22, PLAN §6.8) Problema: «`atta init` en un clon de un repo que ya tiene fábrica, en una máquina con `atta watch` corriendo, registra el proyecto y el supervisor levanta una segunda fábrica sin que nadie lo pida». Solución: «`atta init` no registra el proyecto en `watch` (y lo dice) cuando ve marcas `factory=` de otra fábrica en la cola; README de equipos: los desarrolladores no corren `atta init` sobre el repo compartido». Risk: item 4 → verify.
- **S5** (U23, PLAN §6.8) Problema: «`atta init` corrido en una carpeta que no es un repo git (`/tmp`) escribió `.claude/`, `atta/`, `.gitignore` y `AGENTS.md` con solo un aviso». Solución: «`atta init` se niega fuera de un repo git, sin escribir nada, salvo una opción explícita».
- **S6** (U24, PLAN §6.8) Problema: «la Exploradora (Haiku) repitió `<<<ATTA-ARTIFACT` antes del cierre y dejó texto después; `save-artifact` lo rechazó y el conductor detuvo el job sin reintento». Solución: «Reintento único del agente cuando falta o está mal formado el artefacto, para todos los roles, y/o `save-artifact` tolerante a una apertura repetida vacía». Risk: item 3 (parser compartido) → verify.
- **S7** (preferencia del usuario, Engram `atta/preference/docs-always-current`) «manten la documentacion al dia con todas las capacidades que se vayan agregando»: README/GUIA, textos de ayuda, `docs/PLAN.md` (filas U20, U22-U24, C5 con ✅) en el mismo PR.

## Tasks

- [x] T1 — S1, S2: guard revisa destinos de `cp`/`mv`/`install` y niega llaves, backticks y `$(…)` en destinos de escritura. Route: gentle-ai-worker A (guard.py, test_guard.py), en paralelo con T3 y T4. Commit: 19f5712
- [ ] T2 — S3: guard atado al job del agente vía `ATTA_JOB_ID`. Route: worker tras T1 y T4 (comparte guard.py y work.py). Commit: —
- [x] T3 — S5, S4: `atta init` se niega fuera de git (con opción explícita) y no registra en `watch` si ve otra fábrica. Route: gentle-ai-worker B. Commit: 4fcdad6
- [x] T4 — S6: reintento único de artefacto faltante o mal formado para todos los roles. Route: gentle-ai-worker C. Commit: f0ef6cf
- [ ] T5 — S1-S6: verificación independiente (items 2, 3 y 4). Route: gentle-ai-verify. Commit: —
- [ ] T6 — S7: docs y PLAN al día. Route: inline. Commit: —

## Log

- **L1** (pedido original) «que temas tenemos pendiente del plan de atta ?» → recomendación: «empezar por U20 y C5, que son de seguridad. Después U22-U24, que son arreglos chicos de `init` y del conductor». Usuario: «listo, vamos con esos recomendados».
- **L2** (mapa, gentle-ai-explore) guard: `_check_shell_target` guard.py:1613 niega `$`, `` ` ``, `%` pero no llaves; las llaves son puntuación del tokenizador (`_PUNCT_BASH` :382), así que hay que mirarlas en el texto crudo; `cp/mv/install` sin rama en `_check_words` :1201 (junto a `tee` :1267). C5: `_check_worktree_rel` :702 acepta el worktree de cualquier job activo; `runner.run_agent` runner.py:250 arma el env (`ATTA_CONDUCTOR`), llamado desde `work.py:645` con `jid`; `runner._guard_denial` :197 repite `guard.decide` sin env. Init: `project.find_root` cae a cwd sin git (project.py:86); `initcmd.run` se usa directo en tests sobre carpetas sin git → la negativa va en `cmd_init`; registro en watch initcmd.py:410-419; detección de otra fábrica `doctor._other_factory` doctor.py:574. U24: `next.extract_artifact` next.py:1447 ya tolera aperturas repetidas antes del cierre; rechaza una apertura después del cierre o sin cierre; `work.Conductor._save_intake` :705 detiene sin reintento; repetición de spawn detiene en work.py:590. Suite: `python -m tests.run_parallel`.
- **L3** (decisiones técnicas del agente) S5: opción `--allow-no-git`, negativa en `cmd_init` con exit 2 y sin escribir nada. S4: con `--no-github` no hay chequeo de fábrica (se dice). S6: un reintento por job y etapa, persistido para que reiniciar el conductor no lo reponga; además el parser ignora una apertura repetida vacía después del cierre. T2 va después porque toca guard.py y work.py.
- **L4** (evidencia) T1, T3 y T4 hechas por tres workers en paralelo; suite completa juntos: 2989 tests OK (skipped=9). T3 sin RED de S4 y T4 sin RED (tests escritos después): lo cubre T5. Decisiones de workers: `init --check` fuera de git sigue permitido (no escribe); con `--no-github` se registra como antes; error de gh → registra con aviso (exit 1); el reintento del conductor se guarda en `.work/retries.json` por (job, etapa, `stage_since`, agentes). Límites del guard que quedan: `ln`, `dd of=`, `rsync`, `tar -C`, `curl -o`. Tramo: 645 líneas en 3 commits, pasado el corte de ~400; la forma de entrega (PR único o encadenado) se decide al publicar.
