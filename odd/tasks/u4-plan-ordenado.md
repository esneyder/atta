# U4: tickets en orden y una cola que respeta dependencias

Backlog U4 de `docs/PLAN.md` §6.8, con el modelo de la skill de Kerni (Louise/Linda + `plan-loop.js`). Rama: `feat/u4-plan-ordenado` (desde `develop`) en atta; la skill en una rama de `esneyder/atta-skills` y luego copiada a `~/.pi/agent/skills/atta-ticket` (autorizado, L3). PRs contra `develop` (atta) y `main` (atta-skills).

## Specs

- **S1** (decisión, L2) Sin prioridad aparte: «No, el orden del plan basta (Recomendada)» — «Igual que Kerni: dependencias primero y, si empatan, el número de issue. La skill crea los issues en el orden del plan, así que el número ya refleja la prioridad.»
- **S2** (decisión, L2) Dependencias como texto: «Texto en el issue «Depende de #n» (Recomendada)» — «Ya está en la plantilla. La espina lo lee del cuerpo del issue, funciona con cualquier cuenta de gh y lo ves a simple vista.»
- **S3** (skill, entrega 1) «Skill con modo plan»: detecta si el proyecto está vacío y, si lo está, pone primero un PR de base (esqueleto, tests y CI); arma un plan con PRs ordenados de ≤5–6 archivos y dependencias explícitas; lo muestra como vista previa por tandas; con el sí de la persona crea los issues en orden, los bloqueadores primero, para que cada `Depende de #n` apunte a un issue que ya existe. Un issue por PR del plan. Las reglas actuales siguen (borrador visible y sí explícito antes de crear; la label de cola solo con permiso).
- **S4** (espina, entrega 2) «La espina lee `Depende de #n` del cuerpo del issue (no depende de que el modelo lo copie). `atta queue` muestra «espera a #n» sin crear el job ni ocupar cupo, y `atta start` se niega mientras el bloqueador no esté fusionado. Con eso puedes encolar los 15 issues de una vez y la fábrica los toma en el orden correcto.» Ciclos y bloqueadores rechazados quedan en `hold` (decide una persona), como hoy en `deps.py`. El `BLOCKED-BY` de la Exploradora se suma a lo leído del cuerpo; no lo reemplaza.
- **S5** (vista previa, entrega 3) «algo como `atta queue --plan`, que muestra las tandas (qué arranca ya y qué espera a qué) antes de lanzar `atta work`.»

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S1, S2, S4 | Espina: leer `Depende de #n`, cola y `atta start` respetan bloqueadores sin gastar cupo. Risk: item 3 (cambia qué arranca la cola, que usan `atta work` y `/atta run`) → verify | hecho (L5); verify PASS (L6) | fc80835, cdfe399 |
| T2 | S5 | `atta queue --plan`: tandas y esperas. Risk: none previsto (comando nuevo, solo lectura) | hecho (L5); verify: 1 bloqueante corregido (L6, L7) | fc80835, cdfe399 |
| T3 | S1, S2, S3 | Skill `atta-ticket` con modo plan en atta-skills + copia instalada; README §5.6 | hecho (L5) | atta-skills d3e2f33; atta cf022bd |
| T4 | S1-S5 | PLAN §6.8 (U4), suite completa, verificación, PRs | hecho salvo PRs (L7); publicar lo decide el usuario | este commit |

## Log

- **L1** (usuario) «listo continuemos con mas temas que tengamos abierto. me interesa el tema de la skill que no esta creando los tickets con prioridad, debemos analizar como mejorar ese flujo para que analice el orden en que se deben mandar los tickets a la fabrica como lo hace la skill de kerni que ya analizamos»
- **L2** (usuario, decisiones) Prioridad: «No, el orden del plan basta (Recomendada)». Dependencias: «Texto en el issue «Depende de #n» (Recomendada)». Primer paso: «Las 3 entregas en una sola feature».
- **L3** (usuario) Permiso para escribir en `/Users/esneyder/Documents/Atta/atta-skills` y `/Users/esneyder/.pi/agent/skills/atta-ticket`: «Sí, en los dos».
- **L4** Análisis: Kerni no prioriza; el orden es el «PR plan» de Louise (PRs ≤5-6 archivos, con dependencias), Linda crea un ticket por PR en ese orden con relaciones blocked-by, y `plan-loop.js` arranca un ticket solo cuando sus bloqueadores están mergeados (paralelo 2, migración sola, ciclos detectados, dependientes de un fallo saltados, vista previa con «dale»). En Atta: `plan_queue` ordena por número (`flow.py:341`), los `new` no miran dependencias, `atta start` no las chequea, `deps.py` solo lee `job.intake.blocked_by` (lo escribe la Exploradora a su criterio), y nadie parsea «Depende de».
- **L5** T1+T2 (worker, fc80835): `deps.parse_depends`, `deps.blocked_by` = `intake.blocked_by` ∪ `job.depends_on`, candidatos sin job con `deps.with_candidates` (ciclos sin job → hold), `github.list_issues` pide `body` en la misma llamada, `atta start` se niega («#<n> depende de #<m>, que todavía no está mergeado: no lo arranco.»; varios: «… y #5, que todavía no están mergeados …») y guarda `depends_on`; `atta queue --plan [--json]`. T3: skill 2.0 con modo plan y `assets/plan.md` en atta-skills (rama `feat/plan-ordenado`, d3e2f33), copiada a `~/.pi/agent/skills/atta-ticket` (diff idéntico); la plantilla evita números de ejemplo para que un placeholder sin llenar no bloquee nada. README §5.6 (cf022bd).
- **L6** Verificación independiente de fc80835: S1, S2, S4 PASS (queue/start por CLI con fakegh, sin escrituras ni jobs al negarse; unión con la Exploradora; `atta work` sin cambios). S5 FAIL: B1 «Tanda 1 (arranca ya)» para issues que `atta queue` marca `wait` cuando ninguna fila es `new`. Avisos: jobs en needs-human ausentes del plan (A1), formas del parser («Depende de: #4», negación) (A2), tanda por cupo con el «después de» de otro (A3), `queue --plan` rechazado junto al conductor por U9 (A4), ciclo sin jobs en `start` (A5), tests del parser tras el guard de `__main__` (A7).
- **L7** Correcciones (cdfe399): «arranca ya» solo para filas `new`; tanda «cuando haya cupo» para lo que solo espera cupo; «Esperando a una persona: #1 … (needs-human)»; JSON con `waves[].now`/`after` y `human`; parser con «Depende de: #4», «**Depende de** #4», «#7 y de #4», sin negaciones; `queue --plan` permitido junto al conductor; `start` da el motivo de ciclo de la cola. Suite completa: 1937 OK (7 omitidos). Pendiente: push y PRs (atta → develop, atta-skills → main), decisión del usuario.
