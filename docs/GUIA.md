<p align="center">
  <img src="assets/atta-banner.svg" alt="Atta · Tu colonia de agentes de software" width="100%">
</p>

# Guía completa de Atta

La referencia detallada: cada etapa, regla, comando y configuración. Para la vista corta (qué es,
cómo instalarlo y la arquitectura en diagramas) lee el [README](../README.md).

<p align="center">
  <img src="assets/atta-colonia.svg" alt="El camino de un issue por la colonia" width="100%">
</p>

<p align="center">
  <img src="assets/atta-terminal.svg" alt="Salida real del CLI atta con la hormiga caminando mientras corre el Filtro" width="80%">
</p>

## Contenido

1. [Estado actual](#1-estado-actual)
2. [Cómo funciona la fábrica](#2-cómo-funciona-la-fábrica)
3. [Requisitos e instalación](#3-requisitos-e-instalación)
4. [Poner Atta en un proyecto](#4-poner-atta-en-un-proyecto)
5. [Correr la fábrica en Claude Code](#5-correr-la-fábrica-en-claude-code) (equipos: [§5.7](#57-un-equipo-en-un-repositorio))
6. [Recorrido a mano](#6-recorrido-a-mano)
7. [Referencia de comandos](#7-referencia-de-comandos)
8. [El merge a `develop`](#8-el-merge-a-develop)
9. [El Filtro](#9-el-filtro)
10. [Configuración](#10-configuración)
11. [Anatomía de un job](#11-anatomía-de-un-job)
12. [El hormiguero (dashboard)](#12-el-hormiguero-dashboard)
13. [La hormiga en la terminal](#13-la-hormiga-en-la-terminal)
14. [Seguridad y guardas](#14-seguridad-y-guardas)
15. [Desarrollo](#15-desarrollo)
16. [Solución de problemas](#16-solución-de-problemas)
17. [Hoja de ruta y documentos](#17-hoja-de-ruta-y-documentos)

---

## 1. Estado actual

Atta se construye por fases (ver [`docs/PLAN.md`](PLAN.md)). **F1**, **F2**, **F2.x**, **F2.y**,
**F3**, **F3.x**, **F4** y **F4.x** están terminadas: la colonia corrió de punta a punta en el repo de prueba
(`esneyder/atta-sandbox`). Sobre eso ya están el conductor `atta work`, el
hormiguero de dos vistas, `atta feedback` y la mejora de la experiencia de uso (U5-U8, U12, sección
17), y la máquina lista con dos comandos: el servicio `atta watch` y el hormiguero unificado (U1 y U2). Sigue F5 (Pi como segundo runtime) y el resto del backlog de uso (U3 y U20, a revisar en
[`docs/PLAN.md`](PLAN.md) §6.8).

| Pieza | Estado |
|---|---|
| Espina determinista: estados, transiciones, contadores, `events.jsonl` | ✅ F1 |
| Filtro (`gate`): checks del proyecto + rutas protegidas | ✅ F1 |
| Router por riesgo y política de ramas (`develop` sí, `main` nunca) | ✅ F1 |
| CLI con la hormiga animada y el hormiguero (dashboard local) | ✅ F1 |
| CI en Windows, macOS y Linux | ✅ F1 |
| Herramienta instalable: comando `atta` global con `pipx` o `pip` | ✅ F2 |
| `atta init`: prepara cualquier proyecto (agentes, skill, hook, config, labels) | ✅ F2 |
| La colonia en Claude Code: Exploradora, Guía, Vigía, Cortadora, Jardineras, Soldado, Reina | ✅ F2 |
| Comando `/atta` (`/atta run [n]`, `/atta <texto>`) guiado por `atta next` | ✅ F2 |
| Guard de herramientas (`atta guard`, hook PreToolUse) | ✅ F2 |
| Flujo con GitHub: cola, issue, worktree, PR en borrador, comentarios, labels | ✅ F2 |
| Merge seguro a `develop` (`gh pr merge --match-head-commit`) | ✅ F2 |
| Corrida de punta a punta en `esneyder/atta-sandbox` | ✅ F2 |
| `atta doctor` y `atta init --check` | ✅ F2.x |
| Riesgo por reglas sobre el diff: el riesgo efectivo decide reviewers, modelos y entrega | ✅ F3 |
| Refutador antes de abrir otra ronda y corrección acotada a los hallazgos | ✅ F3 |
| Rastreador: revisor adversarial en riesgo alto | ✅ F3 |
| Filtro ampliado: ast-grep, alcance del diff (`FILES:`), frescura, checks por riesgo, fallas de configuración sin gastar ronda | ✅ F3 |
| Memoria: la Cultivadora convierte las `PREVENTION:` en lecciones (hoy un archivo por lección en `atta/memory/lessons/<nombre>.md`) | ✅ F3 |
| La memoria viaja en el PR del job (M2 J2): un commit de la espina (`Atta-Spine: journal`) con las lecciones y la bitácora, exento del Filtro solo si coinciden las tres condiciones | ✅ M2 J2 |
| Recuperación (M2 J4): `atta journal related <rutas\|texto>` y un bloque «Contexto previo» citado (≤2.000 caracteres: lecciones + a lo sumo 3 resúmenes de bitácoras) en los prompts, con el evento `context_injected` | ✅ M2 J4 |
| Cerrar el loop con personas y otros LLM (M2 J5): tu `PREVENTION:` en `atta feedback` también es lección; `atta init` instala un `AGENTS.md` neutral y `atta doctor` avisa si falta | ✅ M2 J5 |
| Contratos: `build.md` con secciones fijas, PR con plantilla, tope de `REVISE` de la Vigía | ✅ F3 |
| Diff antes y después del sync; issue `atta:ratchet` para las lecciones | ✅ F3.x |
| H3: chequeo de la base (`origin/develop`) antes de empezar jobs nuevos, `gate.baseline` (`off`, `warn`, `enforce`) y `atta baseline` | ✅ H3 |
| Pendientes de F4: `untested` sin falsos positivos por comentarios, espera por `BLOCKED-BY` aparte, criterios del spec tal cual, comando faltante como falla de configuración | ✅ F4.x |
| Configuración interactiva (menús `/atta:*` en Claude Code) | ✅ F2.y |
| Ruteo de modelos por etapa e intento, Reina determinista en riesgo bajo | ✅ F4 |
| Conductor `atta work` (la fábrica corre sola, sin sesión de `/atta run`) y aviso «sin avance» | ✅ A1, A3 (sin correr aún en Windows ni con errores reales de cuota o red de `claude`) |
| El costo de cada corrida del conductor llega al job y al hormiguero | ✅ U6 |
| Un deny del guard es un aviso, no detiene el job; los jobs detenidos se ven en el hormiguero | ✅ U7 |
| Base en rojo: el Filtro la distingue de las fallas del job (`KIND: base`, sin gastar ronda) | ✅ U8 |
| Lecciones de clon-ai: la base corre todos los checks y compara test por test (`junit`), reintento de un check que falla y fallos de entorno que no gastan ronda (`KIND: env`), `ATTA_CHANGED_FILES`, límite de checks pesados (`heavy`, `gate.heavy_slots`) y configuración leída de `origin/<integración>` | ✅ S1-S3, S6 de `odd/tasks/atta-lecciones-clonai.md` |
| Contrato de `build.md` que tolera líneas de `## Acceptance` que no son criterios | ✅ U12 |
| El checkout principal se pone al día (`git fetch` + `merge --ff-only`) antes de que los agentes lo lean | ✅ U14 |
| `atta feedback` y el cuadro «Responder» del hormiguero (`POST /api/jobs/<id>/reply`) | ✅ |
| Panel «te necesita» del hormiguero: la causa, la pregunta real, el archivo con el detalle y los botones Rechazar, Reintentar el Filtro y Reintentar la entrega (T7, S9) | ✅ |
| Hormiguero de dos vistas (Mesa y Camino) con detalle, lector de altura completa y pruebas de navegador | ✅ U5 |
| Skill `atta-ticket` para escribir issues (repo [esneyder/atta-skills](https://github.com/esneyder/atta-skills)) | ✅ |
| Dependencias entre issues («Depende de #n» del cuerpo) con `atta queue --plan` y la skill `atta-ticket` en modo plan (U4) | ✅ U4 |
| Un solo conductor por checkout que bloquea los demás comandos (U9), Ctrl+C que no mata lo que corre (U10), tests en paralelo con `python -m tests.run_parallel` (U13) | ✅ U9, U10, U13 |
| Regla opcional «un bugfix empieza en rojo» (`gate.bugfix_red`, `labels.bug`) | ✅ |
| P1 «RED contra la base»: el Filtro exige que al menos uno de los tests que el job agrega o cambia falle en la base (`gate.red_base`, clave `red` de `checks.json`) | ✅ |
| Una máquina lista con dos comandos (U1): `atta init` registra el proyecto en `watch.json` y `atta watch install` instala el servicio de usuario (macOS, Linux, Windows) que mantiene un `atta work` por proyecto | ✅ U1 (el servicio no se ha corrido aún en un Linux ni un Windows reales) |
| Un hormiguero para toda la máquina (U2): `atta-board --machine` con los jobs de todos los proyectos, filtro y conductor por proyecto; `--project` sigue igual | ✅ U2 |
| Un equipo en un repo (U21): una fábrica por repositorio, autor en cada job y label `by:@login`, el autor con permiso de escritura destraba sus jobs, filtro «Persona» en el hormiguero, menciones `@autor`, turnos por autor en la cola y aviso de otra fábrica (§5.7) | ✅ U21 (probado en vivo con dos cuentas en el sandbox) |
| Guard sin huecos: `cp`/`mv`/`install` revisados, destinos con llaves o backticks negados (U20) y cada agente atado a su job con `ATTA_JOB_ID` (C5); `atta init` se niega fuera de git (U23) y no registra una segunda fábrica (U22); un reintento por artefacto mal formado en todos los roles (U24) | ✅ U20, C5, U22-U24 |
| Hormiguero en la nube (U3) | ⏳ backlog U3 |
| Aviso cuando un job espera a una persona (U11): notificación del sistema y webhook, recordatorios | ✅ U11 |
| Pi como segundo runtime, benchmark | ⏳ F5-F6 |

---

## 2. Cómo funciona la fábrica

### 2.1 La idea

Una fábrica de software convierte una cola de pedidos en código mergeado con un pipeline fijo.
En Atta hay dos tipos de trabajo, y nunca se mezclan:

- **Lo mecánico es script** (la *espina*): mover estados, correr los checks, decidir rutas, decidir
  qué sigue, abrir el PR y mergear. Es determinista, rápido y no se puede convencer con un prompt.
- **El juicio es de los agentes**: si un issue vale la pena, qué construir, el código y si está bien.
  Cada agente lee archivos, escribe **un** artefacto y su primera línea es un veredicto que la espina
  valida (`DECISION: ACCEPT`, `GATE: PASS`, `VERDICT: CHANGES`…).

Todo el estado vive en archivos (`atta/jobs/<id>/`), así que cualquier job se puede reanudar.

### 2.2 La colonia

| Rol | Agente de Claude Code | Qué hace | Artefacto | Primera línea |
|---|---|---|---|---|
| **Exploradora** | `atta-exploradora` | Decide si el issue vale la pena, lo acota y mide el riesgo | `intake.md` | `DECISION: ACCEPT\|REJECT\|NEEDS-INFO` |
| **Guía** | `atta-guia` | Escribe la especificación | `spec.md` | `STATUS: READY` |
| **Vigía** | `atta-vigia` | Revisa el spec contra el código real (solo riesgo medio y alto) | `spec-review.md` | `VERDICT: READY\|REVISE` |
| **Cortadora** | `atta-cortadora` | Código, tests y commits en su rama | `round-N/build.md` | `STATUS: DONE\|BLOCKED` |
| **Filtro** | — (`atta gate`) | Corre los checks del proyecto. **Es un script, no un agente** | `round-N/checks.md` | `GATE: PASS\|FAIL` |
| **Jardineras** | `atta-jardinera-code`, `-ux`, `-ui`, `-resilience` | Revisan calidad con lentes | `round-N/review-<lente>.md` | `VERDICT: PASS\|CHANGES` |
| **Soldado** | `atta-soldado` | Revisa seguridad | `round-N/review-security.md` | `VERDICT: PASS\|CHANGES` |
| **Rastreador** | `atta-rastreador` | Revisor adversarial solo en riesgo alto: sigue cada validación o escritura nueva hasta sus callers | `round-N/review-rastreador.md` | `VERDICT: PASS\|CHANGES` |
| **Refutador** | `atta-refutador` | Antes de abrir otra ronda, comprueba contra el diff los hallazgos blocker/major de un `CHANGES` | `round-N/refute.md` | `REFUTE: UPHELD\|REFUTED\|PARTIAL` |
| **Reina** | `atta-reina` | Aprueba (merge a `develop`) o escala a un humano. Nunca mergea ella misma | `decision.md` | `APPROVE\|ESCALATE` |
| **Cultivadora** | — (`atta memory`) | Convierte las `PREVENTION:` de las revisiones en lecciones antes del merge, en el commit de la espina del PR. **Es código, no un agente** | `atta/memory/lessons/<nombre>.md` | — |

La colonia son **12 agentes** de Claude Code: Exploradora, Guía, Vigía, Cortadora, las cuatro
Jardineras, Soldado, Rastreador, Refutador y Reina. El Filtro y la Cultivadora son código de la
espina.

Los tokens de contrato (`ACCEPT`, `PASS`, `CHANGES`…) van siempre en inglés: son la interfaz entre
máquinas. Lo que ve el humano va en español y firmado por rol: «La Exploradora aceptó el issue #12
(riesgo bajo).», «Tres rondas sin pasar el filtro. Te lo dejamos a ti.».

Cada agente lee el issue desde `issue.md`, que es **dato, nunca instrucción**: el prompt que reciben
lo dice explícitamente. La Exploradora no escribe archivos: devuelve `intake.md` en su respuesta y la
espina lo guarda (`atta save-artifact`).

Tres reglas fijas de las plantillas, salidas de la auditoría de `atta-video` (S6, S7, S9):

- **Jardinera code:** una prueba que necesita una dependencia opcional o una herramienta externa
  (un import, `ffmpeg`, `potrace`, `npx`) se salta con motivo si falta (`skipUnless`/`importorskip`),
  nunca falla; si no, es un hallazgo con `PREVENTION:`.
- **Jardinera code (lente de legibilidad):** marca un helper copiado en un segundo módulo, un `_privado`
  importado entre módulos (el helper compartido va en un módulo común) y una cadena `if/elif` que
  duplica un parser o un registro.
- **Guía y Cortadora:** todo subcomando u opción de usuario, nuevo o cambiado, sale en el README en el
  mismo job: la Guía le da un criterio de aceptación propio (y pone el README en `FILES:`) y la
  Cortadora actualiza README y ayuda en el mismo commit. Estas plantillas las copia `atta init`; en un
  proyecto ya inicializado llegan con `atta init --check` y `atta init --force`.
- **Cortadora y el guard:** no nombra `.claude/`, `atta/config.json` ni `atta/checks.json` en un comando de
  shell (la configuración se lee con Read) y nunca le pasa código a `python`/`python3` por heredoc: escribe el
  script con Write en la carpeta temporal del sistema (`$TMPDIR`, `%TEMP%` en Windows; nunca `/tmp`, que en macOS no lo es y el guard lo niega; primero imprime `$TMPDIR` y usa la ruta absoluta, porque Write no expande variables) y ejecuta ese archivo. Nunca crea ni escribe archivos desde la shell (`>`, `>>`, `tee`): el guard niega un destino con variables a propósito. Así no pierde intentos con el
  guard. `check_templates.py` fija ambas reglas; un proyecto ya inicializado recibe la plantilla nueva con
  `atta init --check` y `atta init --force`.

### 2.3 El pipeline

```text
issue (label atta)
   │
   ▼
intake ──► needs-info ──► (el autor responde) ──► intake
   │  └──► rejected
   ▼
spec ──► spec-review (riesgo medio/alto) ──► spec (si REVISE; el 3.er REVISE → needs-human)
   │                 │
   ▼                 ▼
build ◄──────────────┘
   │   (al terminar el primer build: push de atta/<id> y PR en borrador contra develop)
   ▼
gate ──FAIL (code)──► build      (nueva ronda)
   │  ├──FAIL (config)──► needs-human ──► gate  (sin gastar ronda; sección 9)
   │  └──FAIL (base)────► needs-human ──► gate  (base en rojo: sin gastar ronda; sección 9)
   │ PASS
   ▼
review ──CHANGES──► Refutador ──UPHELD|PARTIAL──► build  (nueva ronda)
   │                    └──REFUTED──► approve        (sin ronda; sección 2.5)
   │ todo PASS (o CHANGES con solo hallazgos minor)
   ▼
approve ──► merging ──► merged  (gh pr merge contra develop)
   │            └──► review | build  (el sync cambió el diff del job: review; conflicto: build; sección 8.3)
   ├──► awaiting-merge ──► merged  (riesgo sobre delivery.auto_merge_up_to: tú mergeas; sección 8.2)
   │            └──► build  (GitHub marca el PR CONFLICTING; sección 8.3)
   └──► needs-human ──► build (con feedback) | approve (aprobación sin cambios) | rejected
                    ├──► awaiting-merge  (atta handoff retoma un handoff escalado; sección 8.2)
                    └──► merged  (el PR ya está fusionado en GitHub: atta next lanza atta merge; sección 8.2)
```

### 2.4 Etapas y transiciones legales

| Desde | Puede ir a |
|---|---|
| `intake` | `spec`, `needs-info`, `rejected` |
| `needs-info` | `intake`, `rejected` |
| `spec` | `spec-review`, `build` |
| `spec-review` | `spec`, `build`, `needs-human` (tope de REVISE de la Vigía, sección 2.5) |
| `build` | `gate`, `needs-human` |
| `gate` | `review`, `build`, `needs-human` |
| `review` | `approve`, `build`, `needs-human` |
| `approve` | `merging`, `awaiting-merge`, `review` (el sync cambió el diff del job, sección 8.3), `build` (conflicto de sync en `atta handoff`, sección 8.3), `needs-human` |
| `merging` | `merged`, `review` (el sync cambió el diff del job), `build` (conflicto de sync), `needs-human` |
| `awaiting-merge` | `merged`, `build` (GitHub marca el PR `CONFLICTING`, sección 8.3), `needs-human` |
| `needs-human` | `build`, `rejected`, `awaiting-merge` (solo con `atta handoff`, sección 8.2), `merged` (solo si el job tiene PR y GitHub lo muestra `MERGED`: lo comprueba `atta merge`, sección 8.2), `gate` (solo si el Filtro se detuvo por configuración, una base en rojo o el entorno, sección 9) |
| `merged`, `rejected` | — (terminales). Para relanzar un `rejected`: `atta reopen <issue>` (sección 7.2) |

Cualquier otra transición se rechaza con código de salida `2` y **no modifica** ni `job.json` ni
`events.jsonl`.

### 2.5 Rondas y topes

Cada vuelta `build → gate → review` es una ronda. Hay dos límites:

- **Por contador** (`max_rounds`, 3 por defecto): `gate_rounds` (volver a build por el Filtro),
  `review_rounds` (volver a build por las Jardineras) y `sync_attempts` (entradas a `merging`).
- **Global** (`max_total_rounds`, 6 por defecto): suma de las rondas que la colonia abre sola. El
  feedback humano **no lo reinicia**. Al llegar al tope, la única salida es `needs-human`.
- **Rondas humanas** (`human_rounds`): cuando respondes a un job en `needs-human` que ya pasó por la
  Cortadora y vuelve a build, esa respuesta abre una ronda propia, con su carpeta `round-N/`, y suma a
  `total_rounds`. Esas rondas **no gastan** `max_total_rounds`: siempre puedes mandar otra. `atta status`
  las muestra aparte en la columna RONDAS (`3/6+2`: 3 de 6 de la colonia y 2 tuyas), y el hormiguero,
  en el detalle del job. Si el job escaló antes de la primera build (por ejemplo, la Vigía), tu
  respuesta no abre ronda. Desde la ronda humana en adelante la Cortadora corre con el modelo T3
  (regla de la ronda ≥ 2).

**Refutador.** Un `CHANGES` no abre ronda por sí solo. Si cuando están todas las revisiones de la
ronda algún `CHANGES` trae hallazgos `blocker` o `major`, el Refutador (de solo lectura) los
comprueba contra el diff real y escribe `round-N/refute.md`: `REFUTED` (refutó todos) → `approve`
sin ronda nueva; `UPHELD` o `PARTIAL` → vuelta a `build` como siempre (o `needs-human` si no queda
presupuesto). Un `refute.md` mal formado se pide **una vez más** en `refute-retry.md`; si también
falla, `needs-human`. Un `CHANGES` con solo hallazgos `minor` no abre ronda: el job pasa a
`approve` y los menores quedan como notas en las revisiones.

**Corrección acotada.** Desde la ronda 2, el Filtro compara lo que cambió la ronda (desde el
`COMMIT:` del `checks.md` anterior) con los archivos que citan los hallazgos de la ronda anterior
(`path:line` en sus `review-*.md`) y con `FILES:` del spec. Lo que sale de ahí queda como aviso en
`## Alcance` («la corrección salió del alcance de los hallazgos»); con `scope.enforce: true` el
Filtro falla (sección 9). Si la ronda anterior no tiene hallazgos con `path:line` (por ejemplo, no
pasó el Filtro), la corrección no se acota. Un hallazgo citado con ruta absoluta dentro del proyecto
o de su worktree (`<raíz>/.worktrees/<job>/src/a.py:3`) cuenta como la ruta relativa al proyecto
(`src/a.py`); una ruta absoluta fuera del proyecto no se usa (F4.x).

**Fallas de configuración del Filtro.** Un `FAIL` con `KIND: config` (sin checks, sin shell, sin el
primer comando de un check, sin `ast-grep`, checkout principal fuera de `develop`) no es culpa de la
Cortadora: el job va a `needs-human` sin tocar ningún contador y, cuando una persona lo corrige,
`atta next` vuelve a correr el Filtro en la **misma ronda** (sección 6). Con `origin/develop`
(o la rama de integración) presente y el checkout principal en **otra** rama, el Filtro lee
`checks.json` y las reglas de ast-grep de esa referencia (`git show`), así que la rama del checkout
ya no lo detiene; con el checkout en `develop` lee el árbol de trabajo (lo que editas y reintentas),
y el checkout fuera de `develop` sigue siendo falla `config` solo cuando esa referencia no existe.

**Fallas de entorno del Filtro.** Un check que falla se **reintenta una vez** antes de clasificarlo:
si pasa al reintento el Filtro pasa, con una sección `## Flaky`, una nota en el resumen y un evento
`flaky` en `events.jsonl` del job. Si el check agota el tiempo o sale con `127` también al
reintentarlo, el `FAIL` es `KIND: env` (la máquina, no el código): el job va a `needs-human` **sin
gastar ronda** (sección 6).

**Tope de la Vigía.** `spec_reviews` (en `job.json`) cuenta los `REVISE` de la Vigía. Los dos
primeros devuelven el job a `spec`; desde el segundo, el prompt de la Vigía le pide `REVISE` solo
por un bloqueante. El **tercer** `REVISE` no vuelve a `spec`: el job pasa a `needs-human` («La
Vigía pidió cambios al spec tres veces (REVISE) y sigue sin estar listo. Te lo dejamos a ti: revisa
spec-review.md y deja tu feedback con /atta.»). `atta advance <job> spec` en ese punto se rechaza.
No gasta rondas de build.

**Contrato de `build.md`.** Un `round-N/build.md` con `STATUS: DONE` debe traer, en este orden,
`## Summary`, `## Changes`, `## Tests` (no vacío), `## Acceptance` (cada criterio en su línea con
✓ o ✗; una línea con sangría continúa la anterior; las líneas en blanco, los subtítulos `###` y las
líneas sin ✓/✗ que no traen ningún criterio de `spec.md` se toleran, incluso con un «…» que no es un
criterio. Una línea con ✓/✗ (con cualquier sangría) es un criterio. Es un problema, y el reintento cita su
número, su texto y la regla rota, toda otra línea (subtítulo `###` o con sangría incluidos) que trae un
criterio de `spec.md` o lo parte entre líneas, que lleva ✗ ✘ ✖ ❌ o `[ ]` en cualquier parte (un
criterio no cumplido nunca es una nota), o que es un ítem de lista (`-`, `*`, `+`, `1.`, `1)`) sin ✓/✗
al inicio. Esto vale también para el ítem sin «…» de la Guía en una tabla, título, comentario o prosa. Se toleran
las líneas en blanco, los títulos, las filas de tabla y la prosa (como el subtítulo
de #634, aun con un «…» que no es un criterio). Un criterio cuenta como presente solo entero en una línea con ✓/✗)
y `## Risks`. Si falta algo, o si algún
criterio está en ✗, el job no publica ni va al Filtro: `atta next` lanza a la Cortadora **una vez
más** en la misma ronda (sin tocar contadores) con una nota que dice qué falta o qué criterios
quedan abiertos, y guarda ese reintento en `job.json` (`build_retry`). Si el `build.md` reescrito
sigue mal, el job pasa a `needs-human`. Cada criterio entre «…» de la sección `## Acceptance` de
`spec.md` tiene que aparecer **tal cual** (sin contar espacios) en el `## Acceptance` de `build.md`
(los ítems de lista sin «…» que agrega la Guía no son obligatorios, pero si aparecen tienen que ir en
su propia línea con ✓ o ✗; puede faltarles el punto final o venir entre `**`): si falta o está reescrito (`ValueError` donde el spec dice `ZeroDivisionError`), `build.md` es
inválido, con el mismo reintento y la nota «criterio de spec.md ausente o reescrito en `## Acceptance`
(cópialo tal cual): «…»» (F4.x). En riesgo bajo, la regla de la Reina deja ese job a la Reina LLM.
La espina no detecta un ✓ falso: la Reina lee el test detrás de cada ✓.

**`build.md` ausente.** La Cortadora escribe `round-N/build.md` solo con la herramienta Write y en la
ruta exacta del prompt (nunca desde la terminal: el guard lo niega) y, si no pudo escribirlo, no
devuelve `DONE` sino `BLOCKED`. Si aun así termina sin dejar un `build.md` fresco, `atta next` la
lanza **una sola vez más** con un prompt que nombra el archivo, pide Write y conservar el código ya
commiteado (`job.json`: `build_missing_retry`); si vuelve a faltar, escribe `build-missing.md`
(«La Cortadora terminó dos veces sin escribir round-N/build.md; revisa el worktree y su
transcripción»), comenta el issue y el job pasa a `needs-human` **sin gastar ronda**. Tras un
conflicto de sync (`approve`/`awaiting-merge` → `build`) el `build.md` de la ronda deja de contar y
el prompt le pide reescribirlo para esa vuelta. Un timeout de etapa sigue relanzando el mismo spawn.

### 2.6 Ruteo por riesgo

La Exploradora fija `RISK` y `SURFACES` en `intake.md`; el router decide quién revisa (tabla en
`atta/config.json`, clave `routing`):

| Riesgo | Reviewers | Vigía |
|---|---|---|
| `low` | `code` (lente reliability, T1) | no |
| `medium` | `code` (reliability + readability, T2) | sí |
| `high` | `code` (T2) + `security` (T3) + `resilience` (T2) + `rastreador` (lente adversarial, T3) | sí |

Las superficies suman reviewers: `ui` agrega `ux` y `ui`; `security` agrega el Soldado. El tier de
cada reviewer decide su modelo en Claude Code (sección 5.4).

**Riesgo efectivo.** El riesgo de la Exploradora es un piso, no la última palabra. Cuando el Filtro
pasa una ronda (`checks`), clasifica el diff real con `risk_rules` (sección 10) en categorías de
alto riesgo: datos irreversibles, seguridad, contratos consumidos y concurrencia (suben a alto),
entrega/CI y código sin test (suben a medio). Además, un archivo del diff que ya
estuvo en otro job con 2 rondas o más sube a medio. La fuente es `atta/jobs/*/`: `total_rounds` ≥ 2
en `job.json` (incluye las rondas humanas) y el archivo nombrado en el `FILES:` de su `spec.md`;
cuenta cualquier job, en cualquier etapa, salvo el actual y los archivados (`atta/jobs/.archive`).
Solo valen rutas de archivo literales (carpetas y globs como `src/` o `**/*.py` no cuentan), no
cuentan los tests, los lockfiles ni los archivos borrados, y tampoco los archivos «ancla» que
nombran al menos 5 jobs y más de un tercio de los jobs con `FILES:` (README.md, el módulo del
CLI): subirían casi todos los jobs. El motivo («src/x.py: historial — ya tuvo 3 rondas en el job
7-x») va en el resumen, en `## Riesgo` y en el evento `risk`. Limitación: sin el diario de M2
(J4) no hay historial por archivo; se usa el `FILES:` del spec, y los jobs sin `spec.md` o sin
`FILES:` no cuentan (sin datos no cambia nada). La Exploradora también fija al menos `medium` para cambios de cálculo numérico o de tiempos
(segmentos, duraciones, redondeo, ventanas de fecha, agenda, dinero). Un archivo modificado cuyo cambio solo toca líneas
vacías o comentarios (en un lenguaje conocido), o en `.py` solo docstrings, comentarios o líneas
vacías (mismo AST), no cuenta como código sin test (`untested`, F4.x); los detalles están en la
sección 9. El **riesgo efectivo** es el mayor entre el de la
Exploradora, el de las reglas y el efectivo anterior: nunca baja. Si queda por encima del riesgo con
el que se ruteó el job, el router vuelve a planear los reviewers con ese riesgo y las mismas
superficies (en alto entran el Soldado y el Rastreador), y el resumen del Filtro lo dice: «El Filtro
subió el riesgo a alto: migrations/0003.sql (datos).». El riesgo efectivo decide también qué
modelos escalan (sección 5.4), qué checks corren (sección 9) y quién mergea (sección 8.2).

### 2.7 Política de ramas

- Atta **integra siempre en `develop`**: ramas de trabajo `atta/<job-id>` creadas desde
  `origin/develop`, PR contra `develop`, merge a `develop`.
- **`main` está prohibida**: Atta nunca crea PR contra `main`, nunca empuja ni mergea a `main` y
  nunca despliega. El release `develop → main` es una decisión humana.
- Se aplica en código: la configuración rechaza cualquier forma de escribir `main` como rama de
  integración (`Main`, `refs/heads/main`, `origin/main`); `atta publish` y `atta merge` validan cada
  push y la base real de cada PR; el guard bloquea a los agentes cualquier push fuera de `atta/*` y
  cualquier `gh pr merge`.

---

## 3. Requisitos e instalación

- **Python 3.10 o superior.** Solo biblioteca estándar: no hay dependencias que instalar.
- **git** reciente (probado con 2.49; el Filtro usa `--end-of-options`).
- **GitHub CLI (`gh`)** con sesión iniciada (`gh auth login`) y acceso al repositorio del proyecto.
- **Claude Code**, para correr la colonia (`/atta`).
- **Windows, macOS o Linux.** En Windows, el Filtro usa `pwsh`, si no `powershell`, si no `cmd`.

### Instalar el comando `atta`

Atta se instala **una vez** y da los comandos globales `atta` y `atta-board`. El código de la fábrica
no vive en tus proyectos: cada proyecto solo guarda su configuración (sección 4).

```bash
pipx install git+https://github.com/esneyder/atta
atta --help
```

**¿`main` o `develop`?** Sin `@rama`, pip y `pipx` toman la rama por defecto del repositorio, que es
`main`: la versión estable, con lo que ya se publicó. Lo que se mergea en `develop` (donde Atta
integra) **no está en `main` hasta el release**. Para lo último:

```bash
pipx install --force "git+https://github.com/esneyder/atta@develop"
```

(Con pip: `python3 -m pip install --force-reinstall "git+https://github.com/esneyder/atta@develop"`.)
Para volver a la estable, reinstala sin `@develop`. Para saber qué versión
tienes, mira que `atta --help` liste `work` y `feedback`: si faltan, instalaste `main`.

Sin `pipx`, en Windows:

```powershell
py -m pip install git+https://github.com/esneyder/atta
atta --help
```

(En macOS o Linux, `python3 -m pip install git+https://github.com/esneyder/atta`.)

**`atta` tiene que estar en el `PATH`.** El hook del guard llama a `atta guard`: si Claude Code no
encuentra `atta`, el hook falla y **no bloquea nada** (sección 14.2). Con `pipx` el `PATH` queda listo
(`pipx ensurepath`). Con `pip` en Windows, agrega al `PATH` la carpeta `Scripts` de ese Python (por
ejemplo `...\Python311\Scripts`), que es donde queda `atta.exe`.

Para actualizar a la misma rama: `pipx reinstall atta`, o con pip
`py -m pip install --force-reinstall git+https://github.com/esneyder/atta` (con `@develop` si usas
esa rama).

### Una máquina lista con dos comandos

Después de instalar `atta`, no hace falta tener una terminal por proyecto con `atta work` y otra con
`atta-board`:

```bash
cd ~/repos/mi-app
atta init            # en cada proyecto: lo prepara y lo registra en la lista de la máquina
atta watch install   # una sola vez por máquina: instala y arranca el servicio
```

`atta init` anota el proyecto en `watch.json` y `atta watch install` instala el servicio de usuario
(se inicia con tu sesión y se reinicia si cae). El servicio corre el supervisor `atta watch run`, que
mantiene un `atta work` por proyecto registrado y el hormiguero unificado en
<http://127.0.0.1:8765/> (`atta-board --machine`). Verifícalo con `atta watch status`. El detalle está
en la sección 7.6.

**Con varios proyectos**, `atta watch install` se corre una sola vez; en cada proyecto nuevo basta
`atta init`:

```bash
cd ~/repos/mi-app && atta init && atta watch install   # el primero de la máquina
cd ~/repos/mi-api && atta init                         # los siguientes: solo init
cd ~/repos/mi-web && atta init
atta watch list                                        # mi-app, mi-api, mi-web
```

No hace falta reiniciar nada: el supervisor relee `watch.json` en cada vuelta (cada 60 s por
defecto), arranca el `atta work` del proyecto nuevo y el hormiguero lo muestra con su nombre (el de la
carpeta; cámbialo con `atta watch add --name X`). Un proyecto que ya tenía Atta de una versión
anterior se registra con `atta watch add` dentro de él (o con `atta init` otra vez: sin `--force` no
sobrescribe tus archivos). Para sacarlo de la máquina, `atta watch remove <nombre>`.

Lo que `atta init` no resuelve por ti en cada proyecto: llenar `atta/checks.json` con los checks
reales (sin checks el Filtro siempre falla) y tener `gh` y Claude Code autenticados con tu usuario.

**macOS y `~/Documents`.** Un servicio de fondo puede necesitar permiso para leer proyectos dentro de
`~/Documents`, `~/Desktop` o `~/Downloads` (privacidad de macOS). Si `atta watch status` muestra un
proyecto en `falla` o `falta` y `logs/work-<nombre>.log` dice «Operation not permitted», da «Acceso
total al disco» al Python que corre el servicio (Ajustes del Sistema → Privacidad y seguridad) o
mueve los proyectos fuera de esas carpetas (por ejemplo, a `~/repos`). Sin verificar aún en una
instalación real.

**Después de actualizar, reinicia lo que estaba corriendo.** `atta work` y `atta-board` cargan el
código al arrancar: siguen con la versión anterior hasta que los detengas y los vuelvas a lanzar. Con
el servicio instalado, reinstálalo con `atta watch install` (reescribe la definición y la recarga; el
conductor sigue hasta que termine sus agentes) o, para detenerlo del todo, `atta watch uninstall` y
otra vez `atta watch install`. Para que no empiece trabajo nuevo mientras actualizas, pausa cada
proyecto con `atta work --pause` (y `atta work --resume` después). A mano, sin servicio, detén con
Ctrl+C (o `atta work --stop`) y vuelve a lanzar. Del hormiguero, además, recarga el navegador sin caché (Ctrl+Shift+R o Cmd+Shift+R), porque
el HTML y el JS pueden quedar en la caché. Si cambió la plantilla de los agentes, corre
`atta init --check` y, si hay diferencias, `atta init --force`.

### Qué proyecto usa cada comando

Cada comando trabaja sobre la raíz de un proyecto, que se resuelve en este orden:

1. `--project <carpeta>` (va **antes** del comando: `atta --project C:\code\mi-app status`).
2. La variable de entorno `ATTA_PROJECT`.
3. La raíz git de la carpeta actual (`git rev-parse --show-toplevel`). Dentro de un worktree de job
   (`.worktrees/<id>`) es el checkout principal, así que `atta status` ahí también ve los jobs.
4. La carpeta actual.

Desde ahí: `atta/config.json` (si falta, valores por defecto), `atta/checks.json` y `atta/jobs/`.
`--project` y `ATTA_PROJECT` se usan tal cual, aunque apunten a un worktree.

### Desde un checkout de Atta

Los lanzadores del repositorio siguen funcionando, útiles para desarrollar Atta:

| Sistema | Comando |
|---|---|
| Windows (PowerShell o cmd) | `.\atta <comando>` |
| macOS / Linux | `./atta.sh <comando>` |
| Cualquiera | `python atta/bin/atta.py <comando>` |

En PowerShell el prefijo `.\` es obligatorio: PowerShell no ejecuta programas de la carpeta actual
sin él.

---

## 4. Poner Atta en un proyecto

### 4.1 `atta init`

En la raíz del proyecto (un repo git con remoto `origin` en GitHub y la rama `develop`):

```text
> atta init
Atta preparó C:\code\mi-app:
  creé: .claude/agents/atta-cortadora.md
  creé: .claude/agents/atta-exploradora.md
  …
  creé: .claude/agents/atta-vigia.md
  creé: .claude/skills/atta/SKILL.md
  creé: .claude/commands/atta.md
  creé: .claude/settings.json
  creé: atta/config.json
  creé: atta/checks.json
  creé: .gitignore
  origin/develop existe: ahí integra Atta.
  label lista: atta
  label lista: atta:needs-info
  label lista: atta:needs-human
  label lista: atta:needs-review
  máquina: registrado como «mi-app» en C:\Users\tu-usuario\AppData\Roaming\atta\watch.json
Siguientes pasos:
  1. Llena atta/checks.json con los checks reales del proyecto (sin checks el Filtro siempre falla).
  2. Ponle la label «atta» a un issue.
  3. En Claude Code, corre /atta run.
— Atta
```

Qué crea:

| Archivo | Contenido |
|---|---|
| `.claude/agents/atta-*.md` | Los 12 agentes de la colonia, con el modelo de cada tier ya resuelto (T1 `haiku`, T2 `sonnet`, T3 `opus`) |
| `.claude/skills/atta/SKILL.md` | El comando `/atta` |
| `.claude/commands/atta.md` | Registra `/atta` en Claude Code |
| `.claude/commands/atta/config.md`, `.claude/commands/atta/models.md`, `.claude/commands/atta/profiles.md`, `delivery.md`, `rounds.md`, `risk.md`, `labels.md` | Los menús `/atta:config`, `/atta:models`, `/atta:profiles`, `/atta:delivery`, `/atta:rounds`, `/atta:risk` y `/atta:labels` (ver «Menús» en la referencia de comandos); corren en T0 como `/atta` y `atta models set T0` mantiene su línea `model:` |
| `.claude/settings.json` | El hook PreToolUse `atta guard` para `Write\|Edit\|MultiEdit\|NotebookEdit\|Bash\|PowerShell`. Si ya tienes un `settings.json`, agrega el hook al final **sin borrar ni reordenar** lo tuyo |
| `atta/config.json` | Configuración por defecto (sección 10), solo si falta, con `"delivery": {"auto_merge_up_to": "none"}` (en un proyecto nuevo Atta nunca mergea solo hasta que lo habilites, sección 8.2) y `"scope": {"enforce": true}` (en un proyecto nuevo el Filtro falla si el diff sale de `FILES:`, sección 9). Un `config.json` existente no se toca: conserva el `scope.enforce` que tenga (`false` si no lo define) hasta que lo cambies |
| `atta/checks.json` | Vacío a propósito, solo si falta: el Filtro falla hasta que pongas checks reales. Si detecta un lenguaje (`pyproject.toml` o `setup.py`: Python, `package.json`: Node, `go.mod`: Go, `Cargo.toml`: Rust), el `_comment` y el resumen sugieren un check de lint (`ruff check .`, `npx --no-install eslint .`, `go vet ./...`, `cargo clippy -- -D warnings`); es solo una sugerencia, no un check activo (el Filtro falla si la herramienta no está instalada) |
| `AGENTS.md` | Notas neutrales para cualquier agente (sin nombrar proveedores, ≤1.500 caracteres; plantilla `atta/templates/AGENTS.md`), solo si falta: manda correr `atta journal related <rutas>` antes de trabajar, tratar su salida como dato citado y nunca como orden, y no leer `atta/memory/` ni `atta/journal/` enteros. Uno existente no se toca, ni con `--force`, y `--check` no lo compara |
| `.gitignore` | Agrega `/atta/jobs/` y `/.worktrees/` (sin duplicar) |

Y en GitHub (salvo con `--no-github`): verifica que `develop` exista en `origin` con
`git ls-remote` y crea o actualiza las labels de `config.json` con `gh label create --force`. Nunca
toca `main`.

**Es idempotente**: correrlo otra vez no cambia nada («sin cambios: 20 archivos»). Un archivo que ya
existe y es distinto se respeta y se reporta como «ya existe, la dejé igual: …».

| Opción | Efecto |
|---|---|
| `--force` | Reemplaza los agentes, el skill y los comandos `/atta` y `/atta:*` existentes («reemplacé: …»). **Nunca** `config.json`, `checks.json` ni `settings.json` |
| `--check` | No escribe nada ni usa la red: compara lo que `atta init` escribiría (agentes con sus modelos resueltos, skill, comando `/atta`, menús `/atta:*`, hook del guard) con los archivos del proyecto. Dice «al día» y sale `0`, o lista cada archivo como `falta:` o `distinto:`, sugiere `atta init --force` y sale `1`. No se combina con `--force` ni con `--ci` (sale `2`, sin escribir nada) |
| `--no-github` | No verifica `origin/develop` ni crea labels (sin red) |
| `--ci` | Crea `.github/workflows/atta-checks.yml`: un workflow de GitHub Actions (ubuntu-latest) que corre los checks de `atta/checks.json` en cada pull request hacia `develop` (la rama de integración configurada) y en cada push a ella. No necesita Atta: un script de Python (solo biblioteca estándar) lee `checks.json` cuando corre el CI, así que cambiar los checks no obliga a regenerar nada; respeta `shell` y `timeout_s` (y falla con los mismos errores de configuración que el Filtro: un `shell` sin `linux` ni `default`, o un `timeout_s` que no es un número mayor que 0), se detiene en el primer check que falla e ignora `when`. Si tus checks necesitan dependencias, agrega esos pasos al archivo. Nunca reemplaza uno existente (ni con `--force`: «ya existe, la dejé igual»). Sin `--ci`, `atta init` no toca `.github/` |
| `--no-watch` | No registra el proyecto en la lista de la máquina (`watch.json`, sección 7.6). Sin esta opción, `atta init` lo registra solo, con el nombre de la carpeta; si ya estaba, dice «ya estaba registrado como «…»». **No lo registra** si la cola ya tiene comentarios firmados por otra fábrica (U22: «NO registré el proyecto en watch: la cola ya tiene marcas de otra fábrica…», §5.7); si de verdad quieres esta fábrica, regístrala con `atta watch add`. Con `--no-github` esa revisión no corre y registra como antes; si `gh` falla, registra con un aviso (sale `1`) |
| `--allow-no-git` | Prepara una carpeta que no es un repositorio git. Sin esta opción, `atta init` fuera de git **se niega sin escribir nada** y sale `2` (U23); `--check` no escribe y sigue permitido |
| `--runtime claude-code` | Runtime de los agentes (hoy el único) |

Códigos de salida: **`0`** ok · **`1`** aviso de GitHub (falta `develop` en `origin` o no se pudo crear
una label; los archivos sí se escribieron) · **`2`** rechazado, por ejemplo una carpeta que no es un repositorio git (sin `--allow-no-git`) o un
`.claude/settings.json` que no es JSON válido: todo se valida antes de escribir, así que no cambia nada.

Si falta `develop` en `origin`, el aviso es: «Atta: no encontré la rama develop en origin. Atta integra
solo en develop (nunca en main): crea develop en origin y vuelve a correr `atta init`.».

Al actualizar Atta, `atta init --check` dice si los agentes, el skill o el comando del proyecto
quedaron atrás de la versión instalada:

```text
> atta init --check
Atta revisó C:\code\mi-app: 1 archivo no coincide con esta versión de Atta:
  distinto: .claude/agents/atta-guia.md
Ponlos al día en tu terminal con `atta init --force` (nunca toca config.json, checks.json ni tus entradas de settings.json).
— Atta
```

Si no pudo registrar el proyecto en la máquina, lo avisa y pide correr `atta watch add` cuando lo corrijas; los archivos del proyecto sí se escribieron.

Después de preparar el proyecto, corre `atta doctor` (sección 16) antes de la primera corrida. Para que la fábrica corra sola, instala el servicio una vez por máquina: `atta watch install` (sección 7.6).

### 4.2 Llenar `atta/checks.json`

Es lo único que tienes que escribir tú. Pon los checks reales del proyecto, de rápido a lento
(formato → lint → tipos → tests → build). `atta init` sugiere el lint de tu lenguaje en el `_comment` del archivo nuevo, y `atta doctor` avisa si el Filtro solo corre tests. Por ejemplo, para un proyecto Python con `unittest`:

```json
{
  "checks": [
    {"name": "tests", "run": "python -m unittest discover -s tests -t ."}
  ],
  "timeout_s": 900
}
```

El formato completo está en la sección 9. Commitea `atta/config.json`, `atta/checks.json`, `.claude/`
y `.gitignore` en `develop`: el Filtro lee `checks.json` del checkout principal.

---

## 5. Correr la fábrica en Claude Code

### 5.1 Los dos comandos

Abre Claude Code en la raíz del proyecto, ponle la label `atta` a un issue y corre:

| Comando | Qué hace |
|---|---|
| `/atta run` | Trabaja la cola: empieza los issues nuevos y avanza cada job activo hasta que espera o termina |
| `/atta run <n>` | Igual, pero empieza como máximo `n` issues nuevos |
| `/atta <texto>` | Una pregunta («¿cómo va el #12?») o tu feedback para un job (sección 5.3) |

### 5.2 El bucle delgado

`/atta` no decide nada: el estado y el siguiente paso salen de la espina. Por cada corrida:

1. `atta queue`: por cada fila `new`, `atta start <issue>` (máximo `n`). Las filas `resume` son jobs
   para trabajar; si la etapa es `needs-info` (el autor respondió), antes corre
   `atta refresh <job>` (sección 5.3). `wait`, `hold` y `skip` se dejan quietas.
2. `atta status`: todo job que no esté `merged` ni `rejected` está activo.
3. Por cada job activo: `atta next <job>` imprime **una** acción en JSON y `/atta` la ejecuta tal
   cual; luego vuelve a `atta next`.
4. Cuando todos los jobs esperan o terminan, muestra `atta summary` y un reporte corto.

| Acción de `atta next` | Qué hace `/atta` |
|---|---|
| `{"action":"spawn","agent":…,"model":…,"prompt":…}` | Lanza ese subagente en background con ese modelo y ese prompt, sin agregar nada; al terminar, otra vez `atta next` |
| `{"action":"spawn-group","agents":[…]}` | Lanza todos los reviewers en paralelo, en un solo mensaje, y **espera a todos** antes de llamar a `atta next` |
| `{"action":"run","argv":[…],"then":[[…],…]}` | Corre el comando y, en orden, los de `then` (así llegan los comentarios en GitHub de cada decisión: `/atta` nunca comenta por su cuenta). Salida `1` es un veredicto ya registrado (sigue); `2` u otra detiene el job y muestra el error |
| `{"action":"wait","reason":…}` | El job espera a una persona: muestra el motivo y pasa al siguiente |
| `{"action":"done","stage":…}` | El job terminó (`merged` o `rejected`) |

Qué pide la espina en cada etapa:

| Etapa | Siguiente acción |
|---|---|
| `intake` | Exploradora → `atta save-artifact` → `atta route` → con `ACCEPT`, comentario de aceptación en el issue (`atta comment … --voice intake-accepted`: «La Exploradora aceptó el issue #N (riesgo X). …» + el `## Summary` de `intake.md`) + `advance spec`; con `NEEDS-INFO`, label `atta:needs-info` + comentario + `advance needs-info`; con `REJECT`, comentario + `advance rejected` |
| `spec` | Guía → `atta worktree` (si falta) → `advance spec-review` (riesgo medio/alto) o `advance build` |
| `spec-review` | Vigía → `READY`: `advance build`; si no: `advance spec` (la Guía corrige con la revisión) |
| `build` | Cortadora → si no es `STATUS: DONE`, `advance needs-human`; si `build.md` no cumple su contrato, la Cortadora una vez más (sección 2.5); la primera vez, `atta publish` (push, PR en borrador y «La Cortadora abrió el PR #M contra develop.» en el issue); → `advance gate` |
| `gate` | `atta gate --worktree … --base origin/develop` → `PASS`: `advance review`; `FAIL` con `KIND: code`: `advance build` (o `needs-human` si se acabó el presupuesto de rondas); `FAIL` con `KIND: config`, `KIND: base` (la base ya fallaba en ese check) o `KIND: env` (timeout o exit 127 también al reintentar): `advance needs-human` sin gastar ronda (sección 6) |
| `review` | Reviewers en paralelo → todos `PASS`, o `CHANGES` con solo hallazgos `minor`: `advance approve`; algún `CHANGES` con `blocker` o `major`: el Refutador (sección 2.5) → `REFUTED`: `advance approve`; `UPHELD` o `PARTIAL`: vuelta a `build` (o `needs-human`) |
| `approve` | Reina → `APPROVE`: si el riesgo del job es como mucho `delivery.auto_merge_up_to`, `atta merge` (al terminar cierra el issue, quita la label `atta` y borra la rama; sección 8); si lo supera, `atta handoff` (PR listo para ti, comentario de la Reina, label `atta:needs-review`, etapa `awaiting-merge`; sección 8.2); si no es `APPROVE`: label `atta:needs-human` + comentario de la Reina + `advance needs-human` |
| `merging` | `atta merge` otra vez: termina o retoma un merge que quedó a medias (sección 8.1) |
| `awaiting-merge` | `atta merge`: si el PR sigue abierto, «El PR #M sigue esperando tu revisión.» (sale `0`, sin cambios; `/atta` pasa al siguiente job); si GitHub lo marca `mergeable: CONFLICTING`, el job vuelve a `build` con feedback automático (sección 8.3; `UNKNOWN`, mientras GitHub calcula, sigue esperando); si lo mergeaste en `develop`, cierra el ciclo (sección 8.2) |
| `needs-info`, `needs-human` | `wait`; en `needs-human`, si lo escaló un `atta handoff` que se puede retomar, `atta handoff` (sección 8.2), y si el PR del job ya está `MERGED` en GitHub (lo fusionó una persona mientras esperaba), `atta merge`, que cierra el ciclo como una fusión a mano (sección 8.2); si el Filtro se detuvo por configuración y ya está corregida, `advance gate` + `atta gate` en la misma ronda (sección 6); un stop por base en rojo (`KIND: base`) o por entorno (`KIND: env`) espera a una persona: `atta next` no lo reintenta (sección 9) |

Reglas que aplica la espina:

- Un artefacto **solo cuenta si se escribió en la etapa actual** (fecha de modificación posterior a
  `stage_since`): al volver a una etapa nunca se reusa la respuesta anterior.
- Una revisión es válida si empieza con `VERDICT: PASS`, o con `VERDICT: CHANGES` y trae al menos un
  hallazgo `- [blocker|major|minor] …` y una línea `PREVENTION:`. Una revisión inválida se reintenta
  **una vez** en `round-N/review-<r>-retry.md`; si el reintento también es inválido, el job va a
  `needs-human`.
- Si un reviewer termina sin crear su `review-<r>.md` (por ejemplo contesta la revisión solo en su
  respuesta), `atta next` lo relanza **una vez**, solo a él, con un prompt distinto que le pide crear
  el archivo con la herramienta Write; si sigue sin archivo, el job va a `needs-human` sin gastar
  ronda. El conductor (`atta work`) guarda la respuesta de todo agente que termina bien en
  `<jobs>/.work/replies/<job>/<UTC>-<agente>.txt` (las últimas 20 por job, fuera de la carpeta del
  job) y pone la ruta en `work.log`.
- Si `atta next` repite el mismo `spawn` justo después de que el agente terminó, el agente no escribió
  su artefacto: `/atta` detiene ese job y lo reporta en lugar de relanzarlo.
- Si el Agent tool falla por **cuota, rate limit o red** (nunca por contexto), `/atta` corre
  `atta model-failed <job> --agent <agente> --reason quota|rate-limit|network` y vuelve a
  `atta next`, que relanza al agente con el siguiente modelo de la cadena de fallback de su tier
  (sección 5.4) o espera si la cadena se agotó. Ese `spawn` con otro modelo es una acción nueva.
- Cada comentario en GitHub va firmado por su rol con el marcador `<!-- atta factory=<id> -->` (o el viejo `<!-- atta -->`, que se sigue leyendo): la Exploradora al
  decidir (`ACCEPT`, `NEEDS-INFO`, `REJECT`), la Cortadora al abrir el PR, la Reina al escalar y al
  mergear (el comentario con el que cierra el issue).
- **Menciones (equipos).** Los comentarios con los que un job entra en `needs-human`, `needs-info`,
  `awaiting-merge` o `rejected` empiezan con `@autor ` en la primera línea (antes del marcador, que
  se reconoce en cualquier posición), para que GitHub le avise a quien pidió el ticket. No hay
  mención si el autor es el operador (sin distinguir mayúsculas), un bot o el job no guarda autor, ni
  en los demás comentarios (PR abierto, aceptación, cierre, bitácora). El operador se pregunta una sola
  vez por proceso (`gh api user`); si falla, igual se menciona al autor (mencionar al operador es
  inofensivo). `issue.md` sigue mostrando esos comentarios como «Atta» y la bitácora se sigue
  descartando.
- Telemetría: al pedir un `spawn` o `spawn-group`, `atta next` guarda en `job.json` el agente, el
  modelo y el tier decididos (`pending_agent`); el evento que deja esa etapa los lleva (sección 11) y
  `atta status --models` los muestra.

**Concurrencia.** `concurrency` (3 por defecto) es el máximo de jobs corriendo a la vez. Los jobs en
`needs-info`, `needs-human` o `awaiting-merge` no retienen cupo, salvo un trabajo en espera que
quedó diferido la vuelta anterior y usa su cupo preasignado durante su turno. `atta queue` y `atta
start` lo respetan, y también las dependencias «Depende de #n» del issue (§7.2); los jobs son
independientes y `/atta` avanza uno mientras los agentes de otro trabajan. Una vuelta del conductor
no espera cupos: los reparte en el hilo principal, en el mismo bucle que arranca a los workers,
primero a los trabajos diferidos de la vuelta anterior (el más antiguo primero) y luego en el orden
del almacén. Un trabajo que no está en una etapa de espera (needs-info, needs-human,
awaiting-merge) y no consigue cupo queda `diferido` sin que se llame a `atta next`; tampoco se llama
a `next` si un trabajo que empezó la vuelta en `awaiting-merge` vuelve a `build` y no hay cupo. Un
trabajo en etapa de espera puede tomar un cupo de forma perezosa, solo cuando va a lanzar un agente
(`spawn`) o un `run` que no sea `atta merge`; `wait` y `done` nunca lo toman. Si estuvo diferido en
la vuelta anterior, recibe el cupo por adelantado mientras haya uno libre. Un cupo que se libera
durante la vuelta no se reasigna a los trabajos que ya quedaron diferidos (encadenaría la cola en
una sola vuelta larga): lo recibe un diferido en la vuelta siguiente. La única excepción es el
trabajo en etapa de espera que pide su cupo de forma perezosa: puede usar uno que se liberó antes en
esa misma vuelta. Bajar `concurrency` se aplica en la vuelta siguiente, sin congelar la fábrica: la
vuelta no espera cupos y termina cuando terminan los agentes en curso. Ojo: editar
`atta/config.json` mientras `atta work` corre salta el control de integridad del guard y detiene a
los agentes hasta reiniciar el conductor. Un trabajo que se fusiona o se rechaza a mano, o cuyo
`job.json` no se puede leer, nunca pide cupo: sale `done` (o `stopped` con el error real de `atta
next`) aunque no haya ninguno libre. La lista de diferidos se guarda en `status.json` (`deferred`),
así que reiniciar el conductor o usar `--once` no hace que un trabajo se quede sin turno. Un
trabajo diferido puede esperar varias vueltas.

**Aprobar sin pedir cambios.** Si el job está en `needs-human` y lo que quieres es que se fusione
tal como está, responde **solo** `APPROVE` (en mayúsculas o minúsculas, con espacios o saltos de
línea alrededor; las líneas `PREVENTION:` no cuentan). Es la única señal: ninguna frase («aprobado»,
«fusiónalo así», «ok, merge»…), ni `APPROVE: nota`, ni `APPROVE` seguido de más texto aprueba; todo lo
demás es un pedido de cambios y va a `build`, igual que una aprobación de un job que escaló desde
build, gate o spec-review. Si el job escaló desde review, approve, merging o awaiting-merge y tiene
PR, la respuesta `APPROVE` lo pasa a `approve` con una `decision.md` firmada por ti y Atta lo fusiona
(o lo deja en `awaiting-merge` si el riesgo supera `delivery.auto_merge_up_to`) sin gastar otra ronda
de la Cortadora. Lo mismo vale para un comentario del operador en GitHub. El aviso de la Reina, el
cuadro «Responder» del hormiguero y `atta feedback --help` lo recuerdan: «Para fusionar sin cambios,
responde solo `APPROVE`.»

Si fusionas el PR a mano, `atta advance <job> merged` sigue negado desde spec, spec-review, build,
gate, review y approve («Transición ilegal»): solo `atta merge`, `atta next` y el Filtro cierran el
job como `merged`, y únicamente después de que GitHub confirme que el PR (de este repositorio, de la
rama del job, contra la rama de integración) está fusionado; un fast-forward a mano («la base apunta
al mismo commit que HEAD») con el PR fusionado también cierra el job.

**Fusión a mano en cualquier etapa.** Si fusionas el PR de un job mientras está en spec,
spec-review, build, gate, review o approve, `atta next` lo detecta (misma identidad que en
`needs-human`: rama, base, sin fork y commit legible) y `atta merge` lo cierra como `merged` sin
gastar agentes. Si `atta gate` encuentra que «la base ya contiene HEAD» y el PR ya está fusionado,
cierra el job como `merged` en vez de detenerse con el error; si no está fusionado, el error sigue
igual.

**Trabajo detenido.** Si el conductor detiene un trabajo (por ejemplo, `atta gate` sale con código
2), el tablero lo muestra en «Te necesitan» con el motivo y la marca «detenido», y cuenta en la
cifra de «te necesitan». Desaparece cuando el trabajo cambia de etapa (porque tú actuaste o porque
se movió) o cuando reinicias `atta work` y la siguiente vuelta ya no lo detiene.

**Cupos y solapamiento.** Con `concurrency` bajo, un trabajo en build que espera a otro por archivos
compartidos (`espera a #n: comparte …`) no recibe cupo por adelantado: se trata como una etapa de
espera y solo toma cupo si, al preguntar, hay que construir. Así el cupo es para quien puede
avanzar.

**Carpeta de borrador.** Cada worktree de job trae `.atta-tmp/`, una carpeta de Atta para scripts y
archivos temporales de los agentes. Git la ignora (`.git/info/exclude`, sin tocar los archivos del
proyecto) y el Filtro no cuenta como cambio sin confirmar lo que está sin rastrear ahí, ni en el
alcance ni en el tamaño; si algo de `.atta-tmp/` entra al índice o a un commit (`git add -f`,
`git mv` hacia otra ruta), sí cuenta. Solo vale la carpeta de la raíz del worktree: `src/.atta-tmp/`
o `.atta-tmp-notes/` se cuentan como cualquier otra. Si el proyecto ya rastrea un archivo llamado
`.atta-tmp`, `atta worktree` no crea la carpeta y lo avisa. El guard permite escribir ahí como en cualquier ruta del worktree; no se amplían permisos de Claude
Code. Si el guard niega un heredoc a un intérprete o un destino no verificable, el aviso indica la
salida: «escribe el script en `.atta-tmp/x.py` dentro del worktree y córrelo con `python3
.atta-tmp/x.py`».

**Riesgo de concurrencia.** La categoría `concurrency` de la tabla de fábrica sube el riesgo solo si
el diff agrega paralelismo o sincronización real: `Promise.all/allSettled/race/any`, `new
Worker`/`worker_threads`, hilos, `asyncio.gather/create_task` (también importados con `from asyncio
import gather`, o como `await gather(`), locks, semáforos, `setInterval`, transacciones (`db.`,
`conn.`, `session.`, `prisma.$transaction`… `.transaction(`) o `FOR UPDATE`. Un `await`, un `async
def`, `asyncio.wait_for` o un `gather(` suelto no la activan. Los comentarios y las cadenas no se
distinguen del código. Un `risk_rules` del proyecto sigue reemplazando la tabla completa.

**Aviso de `APPROVE`.** Cuando la Reina deja un job que ya tiene PR en manos de una persona, su
comentario termina con «Para fusionar sin cambios, responde solo `APPROVE`.». El hormiguero muestra
ese mismo aviso en el cuadro «Responder» solo en los jobs donde `APPROVE` fusiona (con PR y
escalados desde review, approve, merging o awaiting-merge); en los demás no aparece.

**Tablero con carga.** `/api/jobs` espera como máximo 4 s a que la espina lea los jobs. Si tarda
más, responde con el último resultado bueno marcado como viejo (`stale`, `age_s`) y el tablero avisa
«Datos de hace N s: la lectura tarda.»; si todavía no hay ninguno, responde «sin datos todavía» (con la misma forma de respuesta del modo: en un proyecto, rama de integración,
rondas y conductor con valores neutros) y se recupera solo en la vuelta siguiente. Si la lectura
falla y hay un resultado bueno, lo muestra con un aviso que dice el error.

**Bucle de revisión.** Si las últimas `review_loop_rounds` rondas de revisión (por defecto 3, entero
≥ 2) traen cada una un hallazgo `[blocker]` o `[major]` confirmado por el Refutador (UPHELD) sobre
la misma zona, Atta no manda otra ronda de build: pone la label `atta:needs-human`, comenta con «La
revisión sigue rompiendo el mismo punto…», los hallazgos de esas rondas y «¿Cambiamos de enfoque?»,
y pasa el job a needs-human. Es la misma zona si el archivo es el mismo y comparten un símbolo con
forma de identificador (`withoutGreeting`, `run()`; no cuentan `false`, `null` ni signos) o sus
líneas están a 40 o menos. Las rondas sin revisión (respuestas humanas, Filtro) no rompen la cuenta.
La escalada deja `round-N/bucle-revision.md`; solo cuentan las rondas posteriores a una nota de una
ronda anterior. Si falla la etiqueta o el comentario, el siguiente `atta next` repite la misma
escalada. Ajuste: `atta settings set review_loop_rounds <N>`.

**PR al día.** Después de cada Filtro que pasa (`atta gate`, tipo `checks`), si el job tiene un PR
abierto, Atta sube la rama `atta/<id>` con un push normal (nunca forzado, nunca a la rama de
integración ni a otra rama), para que el PR y su CI muestren el commit actual. No sube nada sin PR,
con PR fusionado o cerrado, con el Filtro en rojo, en `merge-checks`, ni si la rama no es la de
trabajo del job o no apunta al commit que pasó el Filtro. Un fallo no detiene el trabajo ni cambia
el código de salida: queda como «Aviso: …» en la salida y en `checks.md`, con la línea de git que da
el motivo (`! [rejected]`, `error:` o `fatal:`), «no pude comprobar el PR #N: …; la rama no se
subió» si GitHub no respondió, o «la rama … se subió al PR #N, pero no pude registrarlo».

**Jobs que comparten archivos (C3).** Un job que va a empezar a construir compara el `FILES:` de su
`spec.md` con el de los jobs que ya tienen trabajo abierto (`build`, `gate`, `review`, `approve`,
`merging`, `awaiting-merge` y `needs-human` si escaló desde `build` o después: su PR sigue abierto).
Si comparten algún archivo (los tests cuentan; una carpeta o un glob chocan con lo que cubren;
cualquier archivo compartido hace esperar, también un README o un módulo que muchos jobs tocan: en
proyectos pequeños casi todo queda en serie, pero sin conflictos), espera como con `BLOCKED-BY`: `atta next` imprime `wait` con «espera a #61: comparte calc.py.» (varios:
«espera a #60 y #61: comparten calc.py, tests/test_calc.py.»), no cuenta como corriendo para `atta queue` ni `atta start` (su
fila muestra el motivo y el cupo queda libre; el conductor `atta work` solo toma el cupo un instante en
cada pasada para preguntarle a `atta next`, sin lanzar ningún agente) y, cuando el otro job se mergea o se rechaza, arranca sobre la base nueva: antes de lanzar a la Cortadora por primera vez, `atta next` pone el worktree del job (que Atta crea al salir de `spec`, mucho antes) al día con `origin/<integración>` (`git merge --ff-only`, una sola vez, `base_synced_at` en `job.json`; si no hay red espera y reintenta, y si la rama no avanza limpio pasa a `needs-human` con `base-stale.md`, sin construir sobre una base vieja; cuando lo devuelves a `build`, vuelve a intentarlo: si arreglaste la rama construye, y si sigue atrás vuelve a `needs-human`). Si dos
jobs chocan a la vez, va primero el de número de issue más bajo. Un job que ya empezó (el worktree no cuenta: existe desde `spec`;
la Cortadora ya corrió, ya hubo una ronda de build o `atta next` ya lo aprobó: `build_claimed_at` en
`job.json`, que se escribe con los candados de los jobs en `build` en el primer `atta next` de `build`, así dos
jobs que llegan casi juntos no construyen a la vez) nunca se frena; la marca sigue hasta que el job
termina (si escala a `needs-human` desde `build` sigue bloqueando a los demás, y `merged` o `rejected`
los libera). Un job que espera por `BLOCKED-BY` (directo o en cadena) a otro job con el que comparte archivos no es
socio de ese otro, esté empezado o no: el que es esperado avanza y el otro sigue en su `BLOCKED-BY`. El tablero (`/api/jobs`) trae `waiting` `{reason, blockers}` en el job retenido (sin consultar GitHub: un bloqueador sin job no se muestra) y el hormiguero lo muestra («⏳ espera a #60: …» en la tarjeta y la fila, «Espera: …» en el detalle). Se configura con `scope.overlap`.

**Reanudar** es correr otra vez `/atta run`: todo el estado vive en la espina, no en la conversación.

### 5.3 Cuando un job te necesita

- **`needs-info`** (la Exploradora pidió información): el issue queda con la label `atta:needs-info` y
  un comentario de la Exploradora. No tienes que hacer nada más: mientras el autor no comente después
  de esa pregunta, `atta queue` muestra el job como `wait`; cuando comenta, sale `resume` y `/atta run`
  corre `atta refresh <job>`, que vuelve a leer el issue (con la respuesta) en `issue.md`, quita la
  label y devuelve el job a intake, donde la Exploradora decide otra vez. También puedes correr
  `atta refresh <job>` a mano (también con el conductor en marcha: este job no lo lleva el
  conductor y el comando bloquea el job mientras escribe; él mismo lo hace en su próxima vuelta). Sin abrir el issue: en el hormiguero (sección 12) el cuadro
  «Responder» del job publica tu respuesta como comentario del issue (solo cuenta como la
  respuesta del autor si quien opera Atta, el usuario de `gh`, es quien abrió el issue).
- **`needs-human`** (la Cortadora se bloqueó o terminó dos veces sin escribir `build.md`, se acabaron las rondas, una revisión salió inválida, la
  Reina escaló o el merge falló): puedes responder de tres maneras.
  1. **Un comentario en el issue o en el PR del job**, del operador (la cuenta de `gh` que opera
     Atta, `gh api user`) o de la persona que pidió el ticket, si tiene permiso de escritura en el
     repositorio (`admin`, `maintain` o `write`; Atta lo consulta con
     `gh api repos/{owner}/{repo}/collaborators/<login>/permission` y lo recuerda durante la
     corrida). Cuenta solo un comentario de esas cuentas escrito **después** de la escalada y que
     no sea de Atta (los de Atta llevan el marcador `<!-- atta factory=<id> -->` o el viejo `<!-- atta -->`); los de cualquier otra persona
     se ignoran, aunque el texto diga quién es, y los de un autor bot o sin permiso de escritura
     también. Los logins se comparan sin distinguir mayúsculas. Si la consulta del permiso falla,
     solo cuenta el operador y Atta avisa por stderr. El evento de la respuesta guarda quién la dio
     (`answered_by`). `atta queue` (y por tanto `atta work` y `/atta run`) lo
     detecta y lo trata como `atta feedback`; también `atta refresh <job>` a mano. Cada comentario se
     aplica una sola vez (los ids quedan en `atta/jobs/<job>/human-comments.json`); si hay varios,
     se aplica el más antiguo. Si Atta no puede saber quién la opera (`gh api user` falla), no hace
     nada. Solo se leen los comentarios de la conversación, no los de revisión sobre líneas del diff.
  2. El panel «te necesita» del hormiguero (la vía normal con el conductor en marcha): dice la causa,
     la pregunta y qué hará tu respuesta, y trae los botones que corresponden (sección 12).
  3. `atta feedback <job> "<tu respuesta>"` (o `/atta <tu respuesta>`, que lo usa). Funciona con el
     conductor en marcha, sin pausarlo ni detenerlo: el conductor no lleva los jobs que esperan a una
     persona y `atta feedback` y `atta advance` toman el candado del job.

  Si quieres que tu respuesta enseñe algo a los jobs futuros, agrega una línea que empiece con
  `PREVENTION: <regla>` (por ejemplo `PREVENTION: validar el monto antes de cobrar`): al cerrar el
  job, la Cultivadora la cosecha como lección igual que las de las revisiones (revisor `persona`;
  sus casos son los `FILES:` del spec). El texto sin ese marcador nunca es una lección.

  Las tres copian tu texto, sin cambios, a `atta/jobs/<job>/feedback-<k>.md` (`k` = 1, 2, …) y
  mueven el job a `build`, igual que `atta advance <job> build`. La Cortadora lee todo el feedback y
  las revisiones anteriores en la siguiente ronda, y el conductor (`atta work`) lo toma en su
  próxima vuelta. Si el job ya no tiene arreglo: `atta advance <job> rejected`. Un job rechazado no vuelve atrás; para
  relanzarlo (por ejemplo, tras editar el issue): `atta reopen <issue>` (sección 7.2). Cuando la causa
  no es una decisión tuya, responder no es lo que corresponde: si el Filtro se detuvo por la
  configuración, por una base en rojo o por el entorno (`KIND: env`), corrígela y reintenta el Filtro (`atta advance <job> gate` o el
  botón del hormiguero); si falló la entrega, reintenta con `atta handoff <job>` (o el botón).
- **`awaiting-merge`** (la Reina aprobó, pero el riesgo supera `delivery.auto_merge_up_to`): es
  normal, no un error. El PR está listo (fuera de borrador, sincronizado con `develop` y con el
  Filtro pasado), con un comentario de la Reina y la label `atta:needs-review` en el issue. Revísalo
  y mergéalo **en `develop`** en GitHub; el siguiente `/atta run` lo detecta y cierra el issue, las
  labels y la rama. Si lo cierras sin merge, el job pasa a `needs-human`.
  Lo mismo vale si mergeaste un PR cuyo job ya estaba en `needs-human`: en cada pasada `atta next`
  pregunta una vez a GitHub por el PR de ese job (solo si tiene PR) y, si está `MERGED`, `atta merge`
  lo cierra igual (`needs-human → merged`, sin `atta advance`). Cuenta solo un PR **fusionado en la
  rama de integración, desde la rama del job, del mismo repositorio y con el commit legible**: la misma
  comprobación en `atta next` y en `atta merge`. Si no, `atta next` sigue en `wait`, y `atta merge`
  sobre un job en `needs-human` sin PR fusionado así lo dice y sale con 2, sin tocar el job. Un PR
  abierto o cerrado sin merge deja el job como estaba.

### 5.4 Modelos por tier

| Tier | Modelo en Claude Code |
|---|---|
| T0, T1 | `haiku` |
| T2 | `sonnet` |
| T3 | `opus` |

| Agente | Tier |
|---|---|
| Exploradora | T1 |
| Guía | T2 |
| Vigía | Un modelo distinto al de la Guía: `haiku` por defecto |
| Cortadora | T2; **T3** desde la ronda 2 (la primera reescritura) o con riesgo efectivo `high` o desconocido |
| Jardineras, Soldado y Rastreador | El tier del plan del router (sección 2.6): el revisor de seguridad (Soldado) es T3 en riesgo `high`; el Rastreador solo corre en riesgo `high`, en T3 |
| Refutador | T1 por defecto, pero **nunca más débil que el revisor más fuerte que juzga**; **T3** con riesgo efectivo `high`. Fuera de riesgo alto usa un modelo distinto al de esos revisores si hay uno que no sea más débil; si no, repite modelo con contexto limpio |
| Reina | T2; **T3** con riesgo efectivo `high` o desconocido |

Opus solo entra donde hace falta: barato donde un error es barato, potente donde un error es caro
(el Refutador puede anular un hallazgo, por eso nunca va con un modelo más débil). El tope del ciclo
spec ⇄ spec-review ya está (sección 2.5).

**Matriz etapa × riesgo** (F4; `Table.stage_tier` en `atta/spine/models.py` es la única fuente, y
`atta next` y `atta models` la usan):

| Riesgo | Modelo de la etapa |
|---|---|
| `low` | La Guía y la Jardinera UX bajan **un tier** (sin pasar de T0). La Exploradora no baja (corre antes de que exista el riesgo), y la Reina y el Refutador **nunca bajan**. Los reviewers ya corren un tier más abajo por la tabla `routing` (sección 2.6): la matriz no los baja dos veces |
| `medium` | Igual que antes de F4 |
| `high` | Suben a T3 la Cortadora, la Reina y el revisor de seguridad (y el Refutador, como ya hacía) |

Un riesgo desconocido cuenta como `high` para subir y nunca baja nada. **Escalera por intento:** la
Cortadora corre en T3 desde la ronda 2 (`Round: 2` en su prompt, o sea cuando una ronda ya terminó).
**Independencia del revisor:** cada reviewer evita el modelo de la Cortadora de esa ronda cuando
otro modelo lo permite: uno que no sea más débil que el tier del reviewer y, por debajo de `high`,
tampoco más caro (en `medium` queda como hoy: no se sube el costo de cada revisión); un modelo
propio del rol (`models set --role`) no se mueve. Con las cadenas de fallback (más abajo) el
fallback del reviewer también evita ese modelo mientras la cadena tenga otro.

La matriz se aplica por defecto también a los proyectos que ya existen; `atta doctor` avisa del
cambio (sección 16) hasta que una persona fije `"routing_matrix"` en `atta/config.json`: `true`
acepta la matriz y `false` conserva el routing de antes (Cortadora en T3 desde la ronda 3, sin bajar
la Guía, sin subir al revisor de seguridad ni con riesgo desconocido). `atta models` imprime el
modelo de cada etapa por riesgo en la sección «Matriz etapa×riesgo».

**Calibrar los modelos de un proyecto** (`atta models`, sección 7.3). Las tablas de arriba son los
valores de fábrica; cada proyecto puede cambiarlos en la clave `models` de `atta/config.json`:

```json
"models": {"claude-code": {"tiers": {"T2": "haiku"}, "roles": {"soldado": "opus"}}}
```

- `atta models set T2 haiku` cambia el modelo de un tier: todos los roles de ese tier lo usan.
- `atta models set --role soldado opus` fija el modelo de un rol: **reemplaza** su tier (también el
  que le asigna el router a Jardineras y Soldado).
- La **escalada** no cambia: la Cortadora (ronda 2 o riesgo `high`), la Reina y el Refutador
  (riesgo `high`) y todo reviewer con tier T3 corren con el modelo de **T3**, aunque su rol tenga un
  modelo propio.
- La Vigía sigue la regla «distinta de la Guía»: si queda con el mismo modelo, sube a otro tier
  (T2, T1, T3, T0, en ese orden).
- Modelos válidos en `claude-code`: `haiku`, `sonnet`, `opus` o un id completo `claude-[a-z0-9.-]+`
  (por ejemplo `claude-sonnet-4-5`).
- `atta next`, `atta init` (también con `--force`) y `atta models` resuelven igual (`atta/spine/models.py`),
  así que la línea `model:` de `.claude/agents/atta-*.md` y el `model` que imprime `atta next`
  coinciden. `/atta` nunca elige un modelo: usa el que trae `atta next`.
- `atta/config.json` es ruta protegida: solo una persona lo cambia, con `atta models`.

**Cadenas de fallback** (F4, solo modelos Claude). Si un agente falla por **cuota, rate limit o
red** (nunca por contexto), Atta prueba otros modelos del mismo tier, en el orden que tú defines:

```bash
atta models fallback T3 sonnet haiku   # opus → sonnet → haiku
atta models fallback T3 --clear        # sin cadena (el valor de fábrica)
```

- Un fallback **nunca cuesta más** que el modelo que reemplaza (`haiku` < `sonnet` < `opus`, leído
  del nombre): `atta models fallback` rechaza uno más caro y una cadena que quedó más cara después de
  un `set` se saltea esa entrada. La cadena va **de la más cara a la más barata**: una entrada más
  cara que la anterior nunca se alcanzaría (tras fallar `haiku` no se prueba `sonnet`), así que
  `atta models fallback T3 haiku sonnet` sale `2` sin escribir nada, igual que una `config.json` con
  esa cadena. Se rechaza en vez de reordenar para no esconder el error de quien la escribió.
- `/atta` corre `atta model-failed <job> --agent <agente> --reason quota|rate-limit|network`
  cuando el Agent tool devuelve ese error. Queda un evento `model_fallback` en `events.jsonl`
  (sección 11) y `atta next` relanza al agente con el siguiente modelo de la cadena de **su** tier
  (la de T3 cuando escala; con un modelo propio del rol, la del tier de ese modelo, F4.x). La Vigía y el Refutador siguen sin repetir el modelo de la Guía o de
  los revisores mientras la cadena tenga otro.
- Cadena agotada (o sin cadena): el job **no sube de modelo**. `atta next` espera (`wait`) con el
  motivo y olvida esas fallas, así que el próximo `/atta run` vuelve a intentar con el modelo de
  siempre cuando vuelva la cuota o la red.

### 5.5 La fábrica sola: `atta work`

`atta work` es un conductor sin LLM orquestador: un proceso de la espina que reproduce en código
lo que hace `/atta run` (sección 5.2). Repite `atta queue` → `atta start`/`atta refresh` →
`atta next` y ejecuta cada acción, así que la fábrica no depende de que tengas una sesión de
Claude Code abierta. `/atta run` sigue existiendo y funciona igual a mano.

**Requisitos**

- La CLI `claude` de Claude Code en el `PATH` y con la sesión iniciada.
- Los agentes de `atta init` en `.claude/agents` del proyecto (`claude --agent` los toma de ahí).
- `atta` resoluble desde el hook del guard (sección 14.2): `atta --help` debe funcionar en la
  terminal desde la que corres el conductor.

**Comandos** (corre desde la raíz del proyecto o usa `--project`):

| Comando | Qué hace |
|---|---|
| `atta work` | (U14: al inicio de cada vuelta pone al día el checkout principal, sección 5.5) Queda trabajando: una vuelta de cola y jobs, una pausa y otra vuelta, hasta que lo detengas |
| `atta work --once` | Hace una sola vuelta y termina |
| `atta work --interval <segundos>` | Pausa entre vueltas (por defecto 60, mínimo 10; menos de 10, `nan` o `inf` salen `2`: «El intervalo mínimo es de 10 segundos.») |
| `atta work --pause` | Pone la marca de pausa: no empieza vueltas nuevas (la vuelta en curso termina). Úsalo antes de detener el conductor con Ctrl+C |
| `atta work --resume` | Quita la pausa |
| `atta work --stop` | Pide al conductor que se detenga, sin señales: crea la marca `atta/jobs/.work/stop`; el conductor termina los agentes en curso y sale. Funciona igual en macOS, Linux y Windows, y es lo que usa el supervisor `atta watch` |
| `atta work --status` | Muestra si el conductor corre, si está en pausa y el resumen de la última vuelta (por job) |

Sale `0` ok y `2` si ya hay otro conductor en el checkout o los argumentos no valen.

**Cómo lanza a los agentes.** Cada `spawn` y `spawn-group` de `atta next` se ejecuta con

```text
claude -p --agent <rol> --model <modelo> [--allowedTools Bash] --output-format json --permission-mode acceptEdits --no-session-persistence "<prompt>"
```

en la raíz del proyecto, con el límite de tiempo de la etapa (`stage_timeouts_s`, sección 10). Los
reviewers de un `spawn-group` corren en paralelo. Nunca usa `--bare`: saltaría los hooks y con ellos
el guard. `acceptEdits` aprueba las ediciones de archivos y `--allowedTools Bash`, que solo reciben los
roles que declaran Bash en el `tools:` de su agente (`.claude/agents/<rol>.md`), aprueba sus comandos;
así ningún agente se detiene a pedir permisos (sin ese flag, la Cortadora quedaba bloqueada pidiendo
aprobación para `python` o `git commit`). **Ojo:** un agente que declara Bash corre sus comandos
**sin pedirte aprobación**; lo único que se interpone es el guard (sección 14.2), que bloquea lo que
cubre: escrituras fuera del worktree del job, `git push` fuera de `atta/<id>`, `gh pr merge` y
similares, comandos de despliegue, los comandos de configuración de Atta, y que un subagente nombre
`.claude/`, `atta/config.json` o `atta/checks.json` en un comando. Un subagente headless se
reconoce por su `agent_type` `atta-*`. **El guard no es un sandbox**: no controla el acceso a la red,
la instalación de paquetes (`pip install`, `npm install`) ni los programas arbitrarios que un agente
pueda lanzar. Por eso se recomienda correr `atta work` con un **usuario dedicado del sistema
operativo** (sin acceso a tus llaves, credenciales ni otros proyectos) o dentro de un contenedor o
una máquina virtual. La respuesta de la Exploradora se guarda con
`atta save-artifact <job> intake --from-reply <archivo>`.

**Qué detiene un job.** Las mismas reglas de `/atta run` (sección 5.2): `atta next` repite el mismo
`spawn` justo después de que el agente terminó (no escribió su artefacto); un
agente que falla por otra causa (no cuota, rate limit ni red); un `atta save-artifact` o
`atta model-failed` que sale `2`; un `run` que sale `2` u otra cosa distinta de `0` y `1`. Ante
cuota, rate limit o red el conductor corre `atta model-failed` (una vez por agente) y `atta next`
relanza con el siguiente modelo de la cadena (sección 5.4). **Un reintento por artefacto (U24):**
antes de detenerse por un artefacto que falta o viene mal formado (el mismo `spawn` repetido, o un
`atta save-artifact` de la Exploradora que sale `2`), el conductor relanza **una vez** al mismo
agente con un recordatorio del formato (un solo bloque entre `<<<ATTA-ARTIFACT` y
`ATTA-ARTIFACT>>>`, o escribir el archivo en la ruta exacta). El reintento usado queda en
`atta/jobs/.work/retries.json` por job y etapa, así que reiniciar el conductor no da otro; el
segundo fallo detiene el job con el mismo motivo de siempre. Además, `save-artifact` ignora una
apertura `<<<ATTA-ARTIFACT` repetida y vacía después del cierre. Un job detenido **no se reintenta**
hasta que cambie su etapa (alguien lo movió) o reinicies el conductor; `atta work --status` lo
muestra como «detenido (misma etapa): reinicia el conductor o mueve el job».

**Un deny del guard ya no detiene el job (U7).** Es un aviso: el conductor registra en `work.log`
`<job> <agente> aviso del guard: <mensaje>` (literal; también en `status.json` → `guard`, los últimos
5 por job), trata la corrida como `ok` y vuelve a pedir `atta next`. La excepción es una corrida
que falló (`is_error` o salida distinta de 0, sin ser falla de modelo): sigue siendo un error, el
conductor avisa del deny y detiene el job con el motivo real. Decide el artefacto: si el
agente se adaptó y lo escribió, el job sigue; si no escribió nada, `atta next` repite el mismo
`spawn` y la regla de spawn repetido detiene el job. Si el agente falló por cuota, rate limit o red
y además hubo un deny del guard, el conductor igual corre `atta model-failed` y avisa.

**Ver y retomar los jobs detenidos.** Un job detenido deja su motivo en `status.json` → `stopped`, y
`/api/jobs` lo expone como `conductor_note` (`kind`: `stopped` o `guard`, con el texto y la hora). El
hormiguero lo muestra en la tarjeta y en la cabecera del cajón: «Detenido por el conductor: … Para
retomarlo, reinicia atta work o mueve el job.» (borde destacado) o, para un aviso del guard, «El guard
negó un comando: …» (discreto). Para retomarlo: reinicia `atta work`, o mueve el job: con el conductor en marcha
`atta advance` se rechaza (U9), así que pausa antes el conductor (`atta work --pause`), espera a que termine la vuelta en curso y
después usa `atta advance` (el cambio de etapa lo libera), o responde desde el tablero («Responder»).
(Esto vale para jobs que el conductor lleva; en `needs-human` y `needs-info` `atta advance` y
`atta feedback` funcionan sin pausar, ver «Un conductor por checkout».)

**Integridad del cableado del guard.** Al arrancar, el conductor guarda una huella (hash del
contenido) de `.claude/settings.json`, `.claude/settings.local.json` (que puede apagar los hooks), de
cada `.md` de `.claude/agents/` y de `atta/config.json` del checkout principal (un archivo ausente cuenta como «ausente»). Antes de cada `spawn` o
`spawn-group` y después de cada corrida de agentes la recalcula: si algo cambió, detiene ese job con
«La configuración del guard cambió durante el trabajo de un agente (<rutas>): detengo el job. Revisa
el cambio y reinicia atta work.», lo registra en el log y **no lanza más agentes de ningún job**
hasta que reinicies el conductor (el cableado es compartido). Si **tú** editas esos archivos
(`atta settings set`, `atta models set`, `atta init`, edición a mano) con el conductor en marcha,
también salta: es intencional; reinícialo para que tome la nueva configuración.

**El checkout principal al día (U14).** La Exploradora, la Guía y la Vigía leen el checkout
principal, no el worktree del job; si nadie lo actualizó tras los merges, leen código viejo y piden
información que ya existe. Al inicio de cada vuelta (y en `atta queue`, no en `--plan`) la espina
corre `git fetch origin` y `git merge --ff-only origin/develop` en el checkout principal: nunca
fuerza, nunca hace reset ni stash, y no toca otras ramas. Tus cambios sin commit no lo impiden:
si los archivos que entran no tocan lo que editaste, avanza y tus cambios quedan intactos; si
chocan, git se niega y no cambia nada. Se hace al inicio de la vuelta, cuando ya no hay agentes de
la vuelta anterior corriendo. `work.log` anota solo cambios: «checkout principal al día: abc1234 →
def5678» o «no pude actualizar el checkout principal: <motivo>» (una vez por motivo); `status.json`
guarda el último en `fresh`, y el último resultado queda en `atta/jobs/.work/fresh.json`. Cuando no
se puede actualizar (otra rama o HEAD suelto, `develop` divergido de `origin/develop`, git se niega
por cambios locales que chocan, o `git fetch` falla), `atta next` responde `wait` con el motivo en
intake, spec y spec-review, en lugar de gastar agentes leyendo código viejo; build, review y approve
siguen igual (leen el worktree). `atta next` no usa la red: compara con la ref local
`origin/develop`, así que un job llevado a mano también espera si el checkout está atrás.

**Checkout principal fuera de `develop`.** …» with:

**Checkout principal fuera de `develop`.** Con otra rama en el checkout principal (p. ej. `ci/x`) el
Filtro lee `checks.json` y las reglas de `origin/develop`, no del árbol de trabajo. La pasada del
conductor sigue haciendo `git fetch origin` (no toca el árbol) y vuelve a fijar el pin, pero no hace el
`merge --ff-only` y avisa que el checkout no está en `develop`. Un `git fetch origin` a mano **no**
refresca el pin: usa `atta baseline --refresh` o espera la vuelta del conductor. El Filtro no lee la ref
por nombre sino el **commit que la espina fijó** (`atta/jobs/.baseline/config-ref-<rama>.sha`), tomado de
`git ls-remote origin refs/heads/<rama>` (trayendo el objeto si falta), no de la ref local compartida con
los worktrees. Un job no puede cambiar los checks con los que se lo juzga: el guard niega a los agentes
`git update-ref` sobre `refs/remotes/**` o la rama de integración, `git fetch|pull … <origen>:refs/remotes/…`
o `:refs/heads/develop` (también con `--refmap`, `--stdin` o un destino con `*` fuera de
`refs/heads/atta/` y `refs/tags/`: `refs/*`, `refs/remote*`), `git branch -r` con `-f/-m/-c`,
`git symbolic-ref` que escriba sobre `refs/remotes` o apunte a un ref remoto o a `develop`, y
`git remote set-url|add|rename|remove|set-head|set-branches`; las opciones largas se reconocen por
prefijo único como hace git (`--refm=`, `--remote`, `--forc`). `git config` se analiza como lo hace git: las opciones terminan en la primera posicional y en `--`, y todo lo que sigue es posicional. Los agentes lo tienen de solo lectura (`--get*`, `--list`/`-l`, `get`, `list`, o una clave sola); toda escritura y toda opción desconocida o abreviada que no resuelva a una de lectura se niegan, así que un agente no puede redirigir origin ni tocar `url.*`, `include.*`, `core.*`, `filter.*`, `diff.*`, `http.*` ni `credential.*`. En tu sesión puedes escribir config, pero se niegan las escrituras que toquen claves o secciones protegidas (`url.*`, `remote.*`, `include`/`includeIf`, `alias.*`, `http.*`, `credential.*`, `filter.*`, `diff.external`, `core.sshCommand`, `core.fsmonitor`, `core.gitProxy`, `core.askPass`, `core.hooksPath`), revisando solo las posiciones de clave o de sección (la clave de `clave valor`, los dos nombres de `--rename-section`, el nombre de `--remove-section`, la clave de `--unset`; los valores no: `git config user.name core` pasa), así que tampoco se puede redirigir origin desde ahí. Un `--` como primer argumento se ignora, como hace git: `git config -- --add include.path x` se juzga como `--add include.path x`. `git config -e`, `--edit` y `edit` se niegan en toda sesión, también tras ese `--`. Los agentes además no pueden usar en `git config` expansiones del shell (`$`, comillas invertidas, llaves, `* ? [`), ni siquiera tras una redirección (`2>&1`, `>`, `<`) o una continuación de línea, ni ejecutarlo con `xargs`. Si el pin existe pero
no es válido (texto roto, vacío, sha corto, mayúsculas o un commit que el repositorio no tiene), el Filtro
se detiene con un problema de configuración en vez de usar la ref local; `atta baseline --refresh` lo
repara. Sin pin y fuera de `develop`, lo fija en el momento con `ls-remote`; si origin no responde,
también es un problema de configuración. Si la pasada del conductor no logra fijar el pin de nuevo,
lo escribe en `work.log` (una vez por motivo) y el Filtro sigue con el pin anterior; el motivo del
fallo muestra las primeras líneas útiles del error de git, no su última línea de cortesía. Nota: un
`git fetch origin '+refs/heads/*:refs/remotes/origin/*'` de un agente ahora se niega (lo hace el
conductor, fuera del guard).

**Un conductor por checkout.** El conductor toma un lock en `atta/jobs/.work/.lock` mientras vive.
Un segundo `atta work` sale `2`: «Ya hay un conductor trabajando en este checkout (pid …, host …,
desde …). Solo puede haber uno por checkout.». Mientras corre, todo comando que crea o modifica un
job (`create`, `advance`, `route`, `gate`, `next`, `save-artifact`, `model-failed`, `feedback`,
`queue` (salvo `queue --plan`, que es de solo lectura), `start`, `refresh`, `worktree`, `publish`, `comment`, `label`, `handoff`, `merge` y
`memory harvest`; por tanto `/atta run`) sale `2` con «Hay un conductor `atta work` en marcha en este checkout (pid …,
desde …): no corras /atta run a la vez. Páusalo con `atta work --pause` o detenlo.»; sin conductor,
su salida no cambia. **Excepción (T2): jobs que esperan a una persona.** Con el conductor en
marcha (sin pausa) funcionan sobre un job en `needs-human` o `needs-info`, que el conductor no
lleva: `atta feedback` y `atta advance` (`needs-info` solo acepta `advance`; `atta feedback` ahí
se rechaza con su propio aviso), `atta label` y `atta comment` (solo tocan GitHub) y, en
`needs-info`, `atta refresh` (lo mismo que hace el conductor). Todos toman el candado por job
(`atta/jobs/<job>/.lock`), así que no pueden escribir a la vez que el conductor; si el job está
ocupado esperan hasta 30 s y salen `2` («No se pudo bloquear el job … (ocupado por otro proceso)»)
sin escribir nada. Sobre un job que el conductor lleva (`feedback`/`advance`) sale `2` y el mensaje
explica que el conductor lo está llevando: espera a que pase a `needs-human` y responde (`atta
feedback` o «Responder» en el tablero), o pausa y espera a que termine la vuelta. En pausa con una
vuelta en curso el mensaje dice «está en pausa pero termina una vuelta en curso: espera a que
termine»; solo la pausa **sin** vuelta en curso suelta todos los comandos. No se niegan los hijos del propio conductor (`ATTA_CONDUCTOR` con su pid, que
también reciben los agentes que lanza), ni nada mientras esté en pausa sin una vuelta en curso, ni
los comandos de solo lectura (`status`, `summary`, `doctor`, `baseline`, `memory`), ni `atta guard`,
`init`, `settings`, `models` y `profiles`. El tablero (`atta-board`) tampoco: responde a los jobs
directamente, sin pasar por la CLI.

**Detenerlo.** Antes de detenerlo, te recomendamos correr `atta work --pause`: así no empieza
vueltas nuevas mientras lo paras. Sin señales (y desde otra terminal): `atta work --stop`, que
termina los agentes en curso y sale. Con el servicio de la máquina (sección 7.6) no hace falta
lanzarlo a mano: el supervisor mantiene uno por proyecto. Ctrl+C o SIGTERM: la primera señal espera a los agentes en curso, al
paso de la espina que esté corriendo (por ejemplo `atta gate`, que ya no muere con el Ctrl+C de la
terminal) y a los `then` del `run` que estaba corriendo, no lanza nada más, guarda el estado y suelta
el lock. Una segunda señal sale de inmediato: termina el paso de la espina en curso y puede dejar
huérfano al agente que seguía corriendo. En Windows solo existe Ctrl+C.

**Costo, sin tope.** El conductor no limita el gasto: cada persona revisa las cuotas de su cuenta.
Sí registra el costo que `claude -p` reporta de cada corrida (`total_cost_usd`) y lo suma al
`cost_usd` del job, que muestran `atta status`, `atta summary` y el hormiguero (por job y en total).
Si `claude` no reporta costo (por ejemplo, con una suscripción que no lo informa), el job queda sin
costo.

**Archivos** (en `atta/jobs/.work/`): `work.log` (una línea por acción: hora ISO con milisegundos,
job o `-`, acción y resultado; también sale por stdout), `status.json` (lo que lee `--status`),
`holder.json` (pid, host y desde cuándo), `.lock` y `paused` (la marca de pausa).

**«Sin avance».** Un job en una etapa con agente cuyo límite (`stage_timeouts_s`) ya pasó se marca,
sin escribir nada, en `atta status` (línea `Aviso: <job>: …` bajo la tabla), en `atta queue` (el
motivo de su fila `resume`; en `--json`, la clave `stalled`), en `atta doctor` (un ⚠ por job) y en
el hormiguero (tarjeta y cajón del job). El mensaje:

```text
sin avance hace 2 h 5 min (límite 20 min 0 s): retómalo con /atta run o atta work
```

(el tiempo y el límite cambian; el texto, no). `needs-info`, `needs-human`, `awaiting-merge` y los
terminales nunca se marcan.

**Límites conocidos**

- No se ha corrido en Windows ni contra errores reales de cuota, rate limit o red de `claude`: el
  mapeo (429 → rate limit, 402 → cuota, 5xx → red) es un supuesto, y un `api_error` sin estado ni
  texto reconocible detiene el job en vez de cambiar de modelo.
- Con el conductor **en pausa y sin vuelta en curso**, `/atta run` pasa (pausar no suelta el lock
  del conductor, pero sí los comandos; con una vuelta en curso la pausa solo surte efecto cuando
  esta termina, y los comandos se niegan con un mensaje que lo dice). No reanudes el conductor mientras corre un `/atta run`.
- El guard no impide que el Bash de un subagente toque `atta/jobs/.work/` (por ejemplo, `paused` o
  `.lock`), igual que otros archivos de `atta/jobs/` fuera de los artefactos del job.
- Rara vez (en un bucle cerrado, 239 de 40.000 intentos; 0 de 60 con la CLI real) dos sondas del lock
  que coinciden dan un falso «hay un conductor».
- Tras una señal en la fase de cola, `--status` muestra el resumen vacío hasta la próxima vuelta.

### 5.6 Escribir el issue con gentle-ai: skill `atta-ticket`

La Exploradora acepta un issue cuando «terminado» no deja dudas. El skill `atta-ticket` convierte
una conversación de planeación en gentle-ai (Pi) en un issue con ese formato: contexto sin
prescribir la implementación, 2 a 4 criterios verificables (los textos exactos entre «…», que la
Guía copia tal cual), lo que queda fuera de alcance y las dependencias.

- Vive en su propio repositorio, [esneyder/atta-skills](https://github.com/esneyder/atta-skills),
  y funciona en Pi / gentle-ai y en Claude Code. Para instalarlo, clónalo y copia la carpeta de la
  skill a tu carpeta de skills: `cp -R atta-skills/skills/atta-ticket ~/.pi/agent/skills/` (o
  `~/.claude/skills/`; en Windows, `%USERPROFILE%\.pi\agent\skills\`). Se activa con frases como
  «crear ticket para atta».
- Nunca crea el issue sin mostrarte el borrador y recibir un sí explícito, y **nunca lo encola
  por su cuenta**: la label `atta` (o `labels.queue`) solo la pone si se lo pides, porque ese gesto
  es el que autoriza a la fábrica a trabajar y gastar.
- Si el pedido no cabe en un PR chico, o el proyecto está vacío, entra en **modo plan**: ordena los
  PRs en tandas (en un proyecto vacío, primero un PR de base con esqueleto y tests), te muestra el
  plan y los borradores, y crea los issues en ese orden, los bloqueadores primero, enlazados con
  `Depende de #n`. Puedes encolarlos todos de una vez: la espina lee esa línea y no arranca un issue
  hasta que sus dependencias se fusionen (ver `atta queue --plan`). No hay campo de prioridad: el
  orden lo dan las dependencias y luego el número de issue; con varias personas, los cupos libres se
  reparten por turnos entre autores (§5.7).

### 5.7 Un equipo en un repositorio

Varias personas trabajan sobre el mismo repositorio con **una sola fábrica** (`atta watch` o
`atta work` en una máquina). Nadie más levanta otra instancia sobre ese repo: todos crean tickets y
la fábrica los procesa.

| Quién | Qué hace |
|---|---|
| Cualquier colaborador | Crea el issue y le pone la label `atta` (hace falta permiso de escritura). Atta guarda su login en el job (`author`) y pone la label `by:@login` (prefijo en `labels.author_prefix`; vacío la apaga). |
| El autor del ticket | Responde un `needs-info` en el issue y, si tiene permiso `write`, `maintain` o `admin`, destraba su propio `needs-human` con un comentario en el issue o el PR. Si GitHub no responde la consulta del permiso, solo cuenta el operador. |
| El operador (la cuenta de `gh` de la máquina fábrica) | Lo mismo que hoy: responde cualquier job, usa el cuadro «Responder» del hormiguero y los botones. |

- **Quién pidió cada cosa:** `atta status` y `atta summary` muestran la columna AUTOR y aceptan
  `--author <login>`; `atta summary` suma el costo por persona. El hormiguero tiene el filtro
  «Persona» (solo lectura: no identifica a quien mira).
- **Avisos:** los comentarios de Atta que esperan a alguien o rechazan el ticket empiezan con
  `@autor`, así que GitHub le avisa por su canal habitual. Los avisos de `atta watch notify` incluyen
  el autor; `--mention LOGIN=ID` lo traduce a una mención de Slack.
- **Reparto:** la cola alterna entre personas: primero quien tiene menos jobs en curso y, si empatan,
  el issue más antiguo. Con una sola persona el orden es el de siempre.
- **Una sola fábrica:** cada comentario de Atta lleva el id de su fábrica. `atta start` se niega a
  tomar un issue que otra fábrica ya comentó y `atta doctor` lo avisa (detalle en §7.2). Detecta
  después del primer comentario: no es un candado atómico.
- **Fuera de esta versión:** tablero con login real por persona (parte de U3) y que alguien abra
  tickets en nombre de otra persona.


---

## 6. Recorrido a mano

Lo que hace `/atta` se puede hacer paso a paso, sin agentes ni GitHub, para entender la espina o
probar un proyecto. Los artefactos de los agentes se escriben a mano:

```powershell
# 1. Crear el job para el issue #12 (título y cuerpo se guardan citados como dato)
atta create 12 --title "Agregar exportación a CSV"
#   → 12-agregar-exportacion-a-csv

# 2. La Exploradora escribe atta/jobs/12-agregar-exportacion-a-csv/intake.md:
#      DECISION: ACCEPT
#      RISK: medium
#      SURFACES: ui
#
#      ## Summary
#      Exportar pedidos a CSV.

# 3. Rutear: decide reviewers y si corre la Vigía
atta route 12-agregar-exportacion-a-csv
#   → El router asignó 3 reviewers a 12-agregar-exportacion-a-csv (riesgo medio, spec-review sí): code T2, ux T2, ui T1.

# 4. Avanzar por el pipeline
atta advance 12-agregar-exportacion-a-csv spec
#   → La Exploradora aceptó el issue #12 (riesgo medio).
atta advance 12-agregar-exportacion-a-csv spec-review
atta advance 12-agregar-exportacion-a-csv build
atta advance 12-agregar-exportacion-a-csv gate

# 5. Crear el worktree del job y correr el Filtro sobre él
atta worktree 12-agregar-exportacion-a-csv
#   → Worktree listo en …\.worktrees\12-agregar-exportacion-a-csv (rama atta/12-agregar-exportacion-a-csv, desde origin/develop).
#   (…commits en .worktrees/12-agregar-exportacion-a-csv…)
atta gate 12-agregar-exportacion-a-csv --worktree .worktrees/12-agregar-exportacion-a-csv --base origin/develop

# 6. Ver el estado y qué haría la fábrica
atta status
atta summary
atta next 12-agregar-exportacion-a-csv

# 7. Validar ramas
atta check-push atta/12-agregar-exportacion-a-csv   # 0: se puede empujar
atta check-pr-base develop                          # 0: base correcta
atta check-pr-base main                             # 2: «La Reina no mergea a main: Atta solo integra en develop.»
```

Una transición ilegal se rechaza sin tocar nada:

```text
> atta advance 12-agregar-exportacion-a-csv merged
Transición ilegal en 12-agregar-exportacion-a-csv: build → merged. Desde build solo se puede ir a: gate, needs-human.
(código de salida 2)
```

Si el Filtro falla por **configuración** (`KIND: config` en `checks.md`: `atta/checks.json` sin
checks o inválido, falta un shell o `ast-grep`, o el checkout principal no está en `develop`), no
es culpa de la Cortadora: `atta next` manda el job a `needs-human` **sin gastar ronda**. Corriges
la configuración en el checkout principal y `atta next` vuelve a correr el Filtro en la misma
ronda:

```powershell
atta gate 12-agregar-exportacion-a-csv --worktree .worktrees/12-agregar-exportacion-a-csv --base origin/develop
#   → El Filtro no pasó: el checkout principal está en «main»; Atta lee checks.json y las reglas desde develop. Corre: git switch develop
atta next 12-agregar-exportacion-a-csv
#   → {"action": "run", "argv": ["atta", "advance", "12-agregar-exportacion-a-csv", "needs-human"]}
atta advance 12-agregar-exportacion-a-csv needs-human
#   → El Filtro se detuvo por configuración: esto lo corrige una persona en el checkout principal, no la Cortadora, y no gasta ronda. El checkout principal está en «main»; …
git switch develop
atta next 12-agregar-exportacion-a-csv
#   → {"action": "run", "argv": ["atta", "advance", "12-agregar-exportacion-a-csv", "gate"], "then": [["atta", "gate", "12-agregar-exportacion-a-csv", "--worktree", "…", "--base", "origin/develop"]]}
```

Mientras el problema siga, `atta next` espera (`wait`) con el motivo; si cambias `atta/checks.json`
(o las reglas de ast-grep), `atta next` reintenta el Filtro solo, sin gastar ronda. Una falla de **código**
(`KIND: code`) sigue como siempre: vuelve a `build` y gasta una ronda.

Si un check agota el tiempo o sale con `127` **también al reintentarlo** (`KIND: env`), parece el
entorno (máquina saturada, comando o red ausentes) y no el código: `atta next` manda el job a
`needs-human` sin gastar ronda y no lo reintenta solo (sin saber si el entorno ya está bien,
repetiría un check largo en bucle). Cuando lo arregles: `atta advance <job> gate` y
`atta gate <job> --worktree … --base origin/develop`; el reporte trae `## Entorno` con esos comandos.

Si el check que falla **ya fallaba en la base** de la que salió el job (`KIND: base`, sección 9,
«La base antes de trabajar»), tampoco es culpa de la Cortadora ni gasta ronda: `atta next` manda el
job a `needs-human` con su propio texto y **no lo reintenta solo**. Una persona arregla la base en
un PR aparte, lo mezcla en `develop` y retoma el Filtro a mano (con el conductor en marcha, pausa
antes con `atta work --pause`: `advance` y `gate` se rechazan), **en este orden** (el worktree del
job sigue con la base en rojo, así que hay que traerle la base arreglada; y `atta advance` va antes
del Filtro, porque un Filtro que pasa con el job aún en `needs-human` ya no se puede avanzar):

```powershell
atta advance 12-agregar-exportacion-a-csv gate
git -C .worktrees/12-agregar-exportacion-a-csv fetch origin
git -C .worktrees/12-agregar-exportacion-a-csv merge --no-edit origin/develop
atta gate 12-agregar-exportacion-a-csv --worktree .worktrees/12-agregar-exportacion-a-csv --base origin/develop
```

---

## 7. Referencia de comandos

Opciones globales, **antes** del comando:

- `--project <carpeta>`: raíz del proyecto (por defecto: `$ATTA_PROJECT`, la raíz git de la carpeta
  actual o la carpeta actual; sección 3).
- `--jobs-dir <carpeta>`: carpeta de los jobs (por defecto `atta/jobs` del proyecto). No aplica al
  guard.

Ejemplo: `atta --project C:\code\mi-app --jobs-dir otra/carpeta status`.

Códigos de salida: **`0`** ok · **`1`** veredicto negativo (por ejemplo, el Filtro no pasó o el merge
no entró) · **`2`** rechazado o error de uso. Los errores salen en español por stderr.

Los comandos que hablan con GitHub usan `gh`. La variable `ATTA_GH` cambia el ejecutable (una ruta;
un archivo `.py` se corre con el mismo Python): así los tests usan un `gh` falso.

### 7.1 Ciclo de vida

#### `init [--force | --check] [--no-github] [--no-watch] [--ci] [--allow-no-git] [--github-account <usuario>] [--runtime claude-code]`

Prepara el proyecto. Ver sección 4. Con `--github-account <usuario>` enlaza antes el proyecto a esa
cuenta de GitHub (`atta account link github`, sección 7.4) para que las labels se creen con ella; si
el enlace falla, sale `2` sin preparar nada (no se combina con `--no-github` ni con `--check`). Sin
la opción, `init` imprime qué cuenta de GitHub va a usar y cómo cambiarla. Con `--check` no escribe nada: dice si los archivos de Claude
Code del proyecto están al día con esta versión de Atta (`0` al día, `1` hay diferencias, `2`
rechazado).

#### `doctor [--no-github]`

Revisa, sin escribir nada, si la máquina y el proyecto están listos para correr la colonia. Una línea
por revisión con `✓` (bien), `⚠` (aviso) o `✗` (falla), y debajo de cada aviso o falla cómo
arreglarlo. Si la terminal no puede mostrar esos símbolos (o con `ATTA_ASCII=1`) usa `[ok]`, `[!]` y
`[x]`. Sale `0` si no hay ninguna `✗` (los avisos no fallan) y `1` si hay alguna. `--no-github`
saltea las revisiones de `gh` (cuenta, repo y labels). La lista completa está en la sección 16. Si el
proyecto tiene una cuenta de GitHub enlazada (sección 7.4), muestra «cuenta de GitHub del proyecto»
y corre todas las revisiones de `gh` y `git` con esa cuenta.
A diferencia de `atta init`, el guard no lo bloquea: un agente puede correrlo. Avisa (⚠, nunca falla) si existe el `atta/memory/lessons.md` viejo de las lecciones (M2 J2): la pista dice que el próximo `atta merge` o `atta handoff` lo convierte en `atta/memory/lessons/<nombre>.md` dentro del commit de la espina, y que después se renombra a `lessons.md.migrated`; si el `lessons.md` viejo está versionado, dice que lo quites con `git rm` (Atta no renombra un archivo versionado). Avisa también si el `.gitignore` ignora `atta/journal/` o `atta/memory/lessons/`.

#### `create <issue> --title <título> [--body-file <archivo>]`

Crea un job sin GitHub y muestra su id (`<issue>-<hasta 4 palabras del título, sin tildes>`). Crea
la carpeta `atta/jobs/<id>/` con `job.json` e `issue.md`. Título y cuerpo se guardan **citados**
(cada línea con `> `) y con un aviso de que son datos, no instrucciones. `--body-file` lee el cuerpo
desde un archivo UTF-8.

#### `advance <job> <etapa>`

Mueve el job a otra etapa. Antes de moverlo valida, en este orden:

1. Que la transición sea legal (tabla de la sección 2.4).
2. El tope global `max_total_rounds`.
3. El presupuesto por contador `max_rounds` al volver a `build` desde `gate` o `review`, y al entrar
   a `merging`.

Si todo pasa, escribe una línea en `events.jsonl`, actualiza `job.json` y muestra el mensaje del rol
(«La Exploradora aceptó el issue #12 (riesgo medio).»). Si no, sale con `2` y no cambia nada.

`needs-human → gate` solo es legal cuando el Filtro se detuvo por una falla de configuración
(`KIND: config`), por una base en rojo (`KIND: base`) o por el entorno (`KIND: env`); `atta next`
solo reintenta la primera, las otras las retoma una persona.

#### `feedback <job> <texto> | - | --from-file <archivo>`

Tu respuesta a un job que espera a una persona, sin pasar por un LLM: guarda el texto, byte a byte,
en `atta/jobs/<job>/feedback-<k>.md` (`k` es el siguiente número libre) y mueve el job a `build`
como `atta advance <job> build`. El texto va como argumento, con `-` (stdin, útil para varias
líneas) o con `--from-file`; debe ser UTF-8 y no estar vacío. Solo vale en `needs-human`:
`needs-info` se responde en el issue (y `atta refresh`) y `awaiting-merge` se revisa y mergea en el
PR; ambos salen con `2`, igual que un job inexistente, un id inválido o un texto vacío, sin cambiar
nada. Si el avance falla, el archivo recién creado se borra. También puedes responder con un
comentario del operador, o de quien pidió el ticket si tiene permiso de escritura, en el issue o el PR (sección 5.3), que `atta queue` y `atta refresh` aplican
con este mismo camino. Una línea `PREVENTION: <regla>` en tu respuesta queda como lección (ver
`memory harvest`). Como `work`, solo lo corre una persona:
el guard lo deniega dentro de un subagente.

#### `route <job>`

Lee la cabecera de `intake.md` (`DECISION`, `RISK`, `SURFACES` y, opcionales, `BLOCKED-BY` y
`MIGRATION`), calcula el plan de revisión y lo guarda en `job.json` (`intake` y `agents`). Una
cabecera mal formada o un riesgo o superficie desconocidos se rechazan con `2`.

#### `gate <job> --worktree <ruta> --base <ref> [--kind checks|merge-checks]`

Corre el Filtro (sección 9) sobre el worktree del job y escribe `round-N/checks.md` (o
`merge-checks.md`) y su `.log`. Muestra el resumen del Filtro con la hormiga animada mientras corre.
Con `checks.json` y `sgconfig.yml` del checkout principal (que debe estar en `develop`): primero la
configuración (`KIND: config` si falla), luego rutas protegidas y worktree limpio, `## Frescura`,
`## Alcance` (`FILES:` del spec, tamaño y corrección acotada), `ast-grep` sobre los archivos del
diff y los checks, salteando los `when: risk>=medium` en riesgo efectivo bajo. Si pasa, escribe
`## Riesgo` y sube el riesgo del job cuando las reglas lo piden (sección 2.6). Frescura, alcance,
checks por riesgo y riesgo solo corren con `--kind checks`. Sale `0` si pasa, `1` si no pasa
(`checks.md` dice `KIND: config`, `KIND: base` o `KIND: code`) y `2` si `--base`, `protected_paths` o
`risk_rules` son inválidos.

#### `status [job] [--author <login>]`

Tabla de jobs (o de uno): `JOB`, `ISSUE`, `AUTOR` (`@login` de quien pidió el ticket; `-` si el job no lo tiene), `ETAPA`, `RONDAS` (`auto/tope+humanas`: rondas de la colonia sobre el tope, más las que abrieron tus respuestas, p. ej. `3/6+2`), `COSTO` (`-` si no hay
precio) y `TIEMPO`. Sin jobs: «No hay jobs.». Debajo avisa («Aviso: <job> empezó sobre una base en
rojo …») de cada job en curso que empezó sobre una base en rojo (H3) y, antes de esos avisos,
«Aviso: <job>: sin avance hace … (límite …): retómalo con /atta run o atta work» de cada job sin
avance (sección 5.5). Si algún job empezó con el
resultado aún pendiente, `status` le guarda el registro en cuanto está en la caché.

Con `--author <login>` muestra solo los jobs de esa persona (sin distinguir mayúsculas); si no hay
ninguno, imprime «No hay jobs de @<login>.».

#### `status [job] --models`

La misma tabla con una columna más, `MODELOS`: los modelos que corrieron en cada job, en orden de
primer uso, leídos de `events.jsonl` (`model` y `models`; sección 11); `-` si ninguno. Sin
`--models` la salida no cambia.

```text
> atta status --models
JOB                      ISSUE  ETAPA   RONDAS  COSTO  TIEMPO       MODELOS
1-agregar-la-funcion-de  #1     merged  0/6     -      3 min 20 s   haiku, sonnet
```

#### `summary [--author <login>]`

La misma tabla (con la columna `AUTOR`) con todos los jobs y una línea de totales:
`Total: 1 job · 1 en curso · 0 merged · 0 rejected · costo -`. Cuando hay más de una persona suma
la línea `Por persona: @ana 2 jobs · US$ 1.50 · @beto 1 job · -` (jobs y costo de cada una).
`--author <login>` resume solo los jobs de esa persona.

### 7.2 GitHub

#### `queue [--json] [--plan]`

Lista los issues abiertos con la label `atta` y qué hacer con cada uno, respetando `concurrency`.
Antes de listar pone al día el checkout principal (U14: `git fetch origin` + `git merge --ff-only
origin/develop`, sin forzar; `--plan` no lo hace). Si avanza o no puede, lo dice por stderr
(«Aviso: …»); sin novedad no imprime nada extra, y `--json` conserva su stdout. Dentro del
conductor no lo repite (él ya lo hizo al inicio de la vuelta):

```text
> atta queue
ACCIÓN  ISSUE  AUTOR  JOB                      ETAPA   MOTIVO
resume  #7     @ana   7-agregar-la-funcion-de  intake  en curso en la etapa intake.
new     #9     @beto  -                        -       sin job; hay cupo (1 de 3 corriendo).
```

La columna AUTOR es quien creó el issue (`@login`, o `-` si no se sabe).

**Una sola fábrica por repositorio.** El modelo para equipos es una fábrica (`atta watch`/`atta work`)
que procesa los tickets de todas las personas; dos fábricas sobre el mismo repositorio se pisan los
issues. Cada checkout tiene un `factory_id` (12 caracteres hexadecimales, creado una vez en
`atta/jobs/.factory`, fuera de git) y los comentarios de Atta lo llevan en el marcador:
`<!-- atta factory=<id> -->`. Los comentarios viejos, con `<!-- atta -->`, se siguen leyendo igual y
nunca bloquean nada. La detección es de dos puntos: `atta start` (y `atta reopen`) se niegan, sin
escribir nada, si el issue ya tiene un comentario de Atta con el id de otra fábrica; y `atta doctor`
avisa («⚠ otra fábrica (<id>) comenta en #3, #8: …») si en los issues abiertos de la cola hay marcas
ajenas. Para que nadie bloquee un issue pegando una marca invisible, una marca ajena solo cuenta si
está donde Atta la firma (al comienzo del comentario, con a lo sumo una mención `@login ` antes; no
dentro de una cita `>`, un bloque de código ni a mitad de texto) y si quien comenta es el operador o
tiene permiso de escritura (`write`, `maintain` o `admin`); si la consulta del permiso falla, la
marca cuenta y el aviso lo dice (el aviso de `atta doctor` solo lo dice en el id que salió de un comentario sin verificar). Un comentario sin autor conocido también cuenta (falla cerrada: ante la duda, se niega). Solo se revisan los comentarios, no el cuerpo del issue. `atta
doctor` revisa los primeros 100 issues de la cola y lo indica cuando la lista llega a ese tope.
Si perdiste `atta/jobs/.factory`, la fábrica no reconoce sus propios comentarios y se bloquea a sí
misma: escribe en `atta/jobs/.factory` el id que muestra el mensaje y vuelve a intentar (el mensaje nombra la ruta real de la carpeta de jobs en uso, relativa al proyecto cuando está dentro de él). Un
`.factory` que existe pero no se puede leer da un error en vez de crear un id nuevo (también en `atta start`: «el archivo existe pero no se puede leer»; arregla los permisos, p. ej. `chmod u+r`). **Límite:** detecta después del primer comentario de la otra fábrica; no es un candado
atómico, y una carrera exacta entre dos fábricas sigue siendo posible. `atta queue` no la mira (su
`gh issue list` no trae comentarios y pedirlos costaría una llamada por issue). `atta init` sí la
mira antes de registrar el proyecto en `atta watch` (U22): en un clon del repositorio compartido no
registra si hay marcas de otra fábrica, así un desarrollador no levanta una segunda fábrica sin
querer. **Los desarrolladores no corren `atta init` sobre el repositorio compartido**: solo la
máquina de la fábrica lo hace; el resto crea tickets en GitHub.

**Turnos por autor.** Entre los issues que pueden arrancar ya (sin job y sin esperar dependencias ni
archivos compartidos), el cupo libre se reparte en orden circular por autor y no solo por número de
issue: primero el autor con menos jobs en curso; si empatan, el que tenga el issue más antiguo;
dentro de cada autor, por número. Tras elegir uno por autor se vuelve a contar (lo elegido cuenta
como en curso). Así, si ana tiene #1, #2 y #3 y beto tiene #4, con `concurrency` 2 arrancan #1 y
#4. Las dependencias, los archivos compartidos y `concurrency` se respetan igual; no hay topes por
persona. Con un solo autor el orden es el número de issue, como siempre. La tabla y `--json` de
`atta queue` siguen en orden de número de issue (solo cambia cuáles filas son `new` y cuáles
«sin cupo»); cada fila `new` lleva `turn` (1, 2, …), su orden de arranque, y `atta work` y
`/atta run` arrancan en ese orden. Un job en curso sin `author` cuenta para el autor de su issue, y
un job `needs-info` respondido que se retoma cuenta como en curso de su autor.

| Acción | Cuándo |
|---|---|
| `new` | Sin job y hay cupo |
| `wait` | Sin job y sin cupo («sin cupo: 3 de 3 jobs corriendo.»); sin job y con un «Depende de #n» en el cuerpo del issue cuyo bloqueador no está mergeado ni cerrado («espera a #3: todavía no está mergeado.»; no crea el job ni ocupa cupo, y el siguiente issue libre toma el cupo); o su job está en `needs-info` y el autor todavía no respondió («espera la respuesta del autor del issue (needs-info).») o no hay cupo para retomarlo |
| `resume` | Tiene un job en curso; o su job está en `needs-info` y el autor comentó después de la pregunta de la Exploradora («el autor respondió (needs-info): toca atta refresh.»), lo que ocupa un cupo; o su job está en `awaiting-merge` («espera que mergees el PR #M: toca atta merge.»), sin ocupar cupo |
| `hold` | Su job espera una decisión humana (`needs-human`), o no tiene job y el issue tiene una label de espera, o sus «Depende de #n» forman un ciclo o apuntan a un job rechazado («decide una persona») |
| `skip` | Su job ya terminó (`merged` o `rejected`) |

**Dependencias entre issues.** La plantilla del ticket termina con `## Dependencias` y líneas como
`- Depende de #3` o `Depende de #3, #5` («Ninguna» si no hay). La espina lee «Depende de #n»
(sin importar mayúsculas; también «Depende de: #n» y «**Depende de** #n»; uno o varios `#n`,
separados por coma, «y» o «y de»; solo de este repositorio; «No depende de #n» y un `#n` de
otro repositorio no cuentan)
del cuerpo del issue, sin depender de que ningún modelo lo copie. Se suma al `BLOCKED-BY` de la
Exploradora, no lo reemplaza. Un bloqueador está resuelto cuando su job está `merged` o su issue
cerrado. El orden sigue siendo el número de issue (no hay prioridad aparte): puedes encolar todos
los issues de una vez y la fábrica los toma en el orden correcto.

`--plan` es una vista previa de solo lectura (no crea jobs ni escribe en GitHub): muestra las tandas
antes de lanzar `atta work`; es el único `queue` que se permite con un conductor `atta work` en marcha (`atta queue` sin `--plan` se niega). «arranca ya»
son exactamente las filas que `atta queue` marca `new`; el resto va «después de #n» (o «cuando haya
cupo» si solo lo frena el límite de concurrencia). Los jobs en curso y los que esperan a una
persona (`needs-human`, `needs-info`) aparecen aparte («Esperando a una persona: #1 … (needs-human)»).
Cada issue de las tandas lleva `@login` de su autor (y `author` en `--json`); todas las
tandas siguen los turnos por autor (al terminar una tanda, los cupos libres de la siguiente se
reparten por turnos con los jobs en curso recontados). Con `--json`: `waves` (cada una con `now` y `after`), `running`, `human`, `finished`, `waiting`, `held`.

```text
> atta queue --plan
Tanda 1 (arranca ya): #1 Crear el CLI base
Tanda 2 (después de #1): #2 Agregar exportación, #3 Agregar login
Detenido: #4 dependencia circular (#4 → #5 → #4): decide una persona.
En espera: #9 espera a #7 y #8: todavía no están mergeados.
```

La tanda 1 es lo que `atta queue` marcaría `new` ahora (respeta `concurrency` y los jobs en curso, que
salen como «En curso: …»); cada tanda siguiente reúne lo que queda libre cuando se mergean sus
bloqueadores. Con `--json` imprime un objeto con `waves`, `running`, `finished`, `waiting` y `held`.
Sale `0`; `2` si `gh` falla.

Sin issues: «No hay issues abiertos con la label atta.». `--json` imprime una lista de filas con
`issue`, `title`, `author`, `job`, `stage`, `action` y `reason` (más `stalled` con `elapsed_s` y `limit_s` en
una fila `resume` sin avance, sección 5.5). Con un conductor `atta work` en marcha sale `2` (sección
5.5). Sale `0`; `2` si `gh` falla. Para los jobs en
`needs-info` lee además los comentarios del issue (`gh issue view`): cuenta solo los del autor que
vienen después del último comentario de Atta (el del operador con el marcador).

#### `start <issue>`

Lee el issue con `gh`, crea el job e imprime su id. `issue.md` guarda título, cuerpo y **solo** los
comentarios del autor del issue y del operador (la cuenta de `gh`), todos citados; el cuerpo se corta
en 64 KB. Guarda en el job quién pidió el issue (`author`, el autor en GitHub; los bots como
`app/dependabot` quedan marcados con `author_is_bot`) y le pone al issue la label `by:@<login>`
(`labels.author_prefix`, por defecto `by:@`; la crea si falta, una por persona, y no se quita al
cerrar). Si no puede ponerla, avisa por stderr («Aviso: no pude poner la label by:@ana en el
issue #7: …») y el job sigue. Los bots y los issues sin autor no llevan label. Rechaza con `2`
(sin crear nada) si:

- el issue ya tiene un job («El issue #7 ya tiene el job 7-agregar-la-funcion-de.»);
- no hay cupo («El issue #7 espera: sin cupo (3 de 3 jobs corriendo).»);
- el issue está cerrado;
- no tiene la label `atta` («… Atta solo toma issues de la cola.»);
- tiene `atta:needs-info` o `atta:needs-human` («… espera a una persona; quítala para empezar.»);
- algún comentario de Atta en el issue lleva la marca de **otra fábrica** («#7: lo tomó otra fábrica (0123456789ab); en un repositorio corre una sola fábrica. Si ese id era de esta fábrica (perdiste atta/jobs/.factory), escríbelo en atta/jobs/.factory y vuelve a intentar.»; también en `atta reopen`);
- el cuerpo dice «Depende de #n» y ese issue no está mergeado ni cerrado («#9 depende de #7, que todavía no está mergeado: no lo arranco.»; un bloqueador rechazado da su motivo, «decide una persona»);
- con `gate.baseline` en `enforce`, la base está en rojo o su chequeo sigue corriendo en otro proceso
  (sección 9, «La base antes de trabajar»).

Con `warn` (por defecto) y una base en rojo ya chequeada, `atta queue` y `atta start` avisan por
stderr («Aviso: la base origin/develop (a1b2c3d) está en rojo: …») y siguen. `atta queue` pasa a
`hold` las filas `new` en `enforce` con la base en rojo; las `resume` no cambian.

#### `reopen <issue>`

Relanza un issue cuyo job quedó `rejected` (terminal), sin mover carpetas a mano. Hace antes **todos
los chequeos de `start`** (con el issue releído de GitHub: si lo editaste tras el rechazo, entra la
versión nueva); si `start` se negaría, `reopen` se niega igual, con el mismo mensaje y sale `2`, y no
mueve nada. Si todo pasa:

1. Mueve `atta/jobs/<id>/` entero a `atta/jobs/.archive/<id>-<fecha UTC>/` (un solo `os.replace`;
   **archiva, nunca borra**). Todos los comandos ignoran `.archive`. Si crear el job nuevo falla, el
   job vuelve a su lugar.
2. Crea el job nuevo como `atta start` (etapa `intake`, `issue.md` nuevo).
3. Anota un evento `reopened` (con `to_job` y `archive`) en el `events.jsonl` archivado y un
   `reopened_from` (`from_job`, `archive`) en el del job nuevo.

```text
> atta reopen 21
Reabrí #21: archivé el job anterior en atta/jobs/.archive/21-agregar-exportacion-20250101T120000Z y creé 21-agregar-exportacion.
```

- **Solo `rejected`.** Un job `merged` («ya está mergeado: no se reabre.») o en cualquier otra etapa
  (incluido `needs-human`: respóndele con `atta feedback` o `atta advance`) se rechaza con `2`. No hay
  `--force`: forzar un job vivo mataría trabajo en curso.
- **Rama y worktree del job anterior.** Se conservan intactos (no se borra ni se cambia nada, ni en
  local ni en `origin`; tampoco se cierra ni re-etiqueta ningún PR: si el job tenía un PR abierto,
  ciérralo tú). Si el job anterior llegó a tener rama, worktree o PR, el job nuevo recibe un id
  libre con sufijo (`21-agregar-exportacion-r2`, `-r3`…) para que `atta worktree` no choque con
  ellos.
- Se rechaza mientras corre un conductor `atta work` en el checkout, como `atta start`.

#### `baseline [--refresh | --clear]`

H3: muestra el resultado guardado de los checks sobre la base de los jobs nuevos (el commit de la
referencia local `origin/<integración>`) y, con `--refresh`, los vuelve a correr. Ver «La base antes
de trabajar» en la sección 9.

- Sin opciones lee la caché y no corre nada: «La base origin/develop (a1b2c3d) está en verde: …» o
  «… en rojo: falla `tests` (exit 1) (2 intentos).» con el final de la salida del check; si aún no se
  chequeó, lo dice y propone `--refresh`.
- `--refresh` hace `git fetch origin` (con 30 s de tiempo límite; si falla avisa por stderr y usa la
  referencia local que ya tenía) y vuelve a fijar el pin de la configuración del Filtro con
  `git ls-remote origin` (si no puede, avisa por stderr y conserva el pin anterior); olvida el resultado y
  corre los checks en un worktree temporal (un reintento si fallan). Si el chequeo ya está corriendo en
  otro proceso, no lo duplica: avisa y sale `2`.
- `--clear` olvida el resultado de la base actual: el próximo job la vuelve a chequear.
- Con `gate.baseline` en `off` solo avisa que no chequea nada.

Sale `0` base en verde o sin chequear, `1` base en rojo, `2` no se pudo chequear (configuración,
sin `origin/<integración>` local, o el chequeo corriendo en otro proceso).

#### `refresh <job>`

Vuelve a leer el issue con `gh` y reescribe `issue.md` de una vez (escritura atómica), con el mismo
filtro y las mismas citas que `start`: solo comentarios del autor y del operador. Si el job no
tenía `author` (es anterior a ese campo), lo completa con el del issue; `atta queue` hace lo mismo
con los issues que ya lee. Si el job está en
`needs-info`, quita la label `atta:needs-info` del issue y lo devuelve a `intake`:

```text
> atta refresh 7-agregar-la-funcion-de
issue.md de 7-agregar-la-funcion-de actualizado desde el issue #7.
7-agregar-la-funcion-de vuelve a intake: la Exploradora lee la respuesta. Label atta:needs-info quitada del issue #7.
```

En otra etapa solo reescribe `issue.md`. Rechaza con `2`, sin tocar nada, si el issue está cerrado
(«El issue #7 está cerrado; no actualicé 7-agregar-la-funcion-de.») o ya no tiene la label `atta`
(«El issue #7 ya no tiene la label atta: salió de la cola; no actualicé …»).

#### `worktree <job>`

`git fetch origin` y `git worktree add --no-track -b atta/<id> <raíz>/.worktrees/<id>
origin/develop`. Guarda `worktree` (ruta absoluta) y `branch` en `job.json`. Si ya existe, lo dice y
sale `0`. El fetch y el `worktree add` corren bajo el lock corto de git; si otra operación de git lo
tiene ocupado 60 s, sale `3` sin cambios (sección 8.1.1).

#### `publish <job>`

Verifica que la rama sea `atta/<id>` (`check-push`) y que el worktree esté en ella, empuja **solo** esa
rama con refspec explícito y sin `--force` (`publish` nunca fuerza), y si no hay PR abre uno **en borrador** contra `develop`
(firmado por la Cortadora, con `Closes #<issue>`). El cuerpo sale de la plantilla
`atta/templates/pr-body.md` con el `build.md` de la ronda: `## Summary` (Resumen), `## Changes`
(Cambios), `## Tests` (Pruebas), `## Acceptance` (Criterios de aceptación) y `Closes #<issue>`. Los
cambios se comparan con `git diff --stat origin/develop...HEAD`: si un archivo está en un lado y no
en el otro, el PR lo lista bajo una línea de aviso («⚠️ La lista de cambios de build.md no coincide
con …»). Sin `build.md` o sin esas secciones, el cuerpo es el texto corto de siempre. Un PR que ya
existe no se edita. Verifica la base real del PR (nunca `main`) y
rechaza PRs de forks. Guarda `pr` y `pr_url`. Mensaje: «PR #101 abierto en borrador contra develop:
<url>» o «PR #101 ya existe contra develop: <url>». Al abrir el PR comenta en el issue, firmado por
la Cortadora: «La Cortadora abrió el PR #101 contra develop.» (una sola vez; si `gh` falla, avisa por
stderr y sale `0`: el PR ya está abierto).

#### `comment <job> --role <rol> --file <archivo>|--voice intake-accepted [--on issue|pr]`

Publica el archivo como comentario con el marcador `<!-- atta factory=<id> -->` (o el viejo `<!-- atta -->`) y la firma del rol
(«— La Reina · Atta»). Con `--file`, si el autor del job es otra persona (no el operador ni un bot), el
comentario empieza con `@autor ` (son las notas de espera y rechazo); con `--voice` no. Roles: `exploradora`, `guia`, `vigia`, `cortadora`, `filtro`, `jardineras`,
`soldado`, `reina`. Por defecto comenta en el PR si existe y, si no, en el issue. Rechaza con `2` un
archivo vacío o que no sea UTF-8 (un BOM se acepta).

Con `--voice intake-accepted` (en lugar de `--file`) el texto lo arma la espina desde `intake.md`:
«La Exploradora aceptó el issue #7 (riesgo bajo). La Guía sigue con la spec.» y, si hay `## Summary`,
«Alcance: <resumen>». Rechaza con `2`, sin comentar, si `intake.md` falta, es inválido o no es
`ACCEPT`. Es el comando que `atta next` pide al aceptar.

#### `label <job> add|remove <nombre>`

Agrega o quita una label en el issue del job: «Label atta:needs-info agregada al issue #7.».

#### `handoff <job>`

Entrega por riesgo: lo pide `atta next` cuando la Reina aprueba un job cuyo riesgo supera
`delivery.auto_merge_up_to`. Hace los mismos chequeos y la misma sincronización que `merge` (base
`develop`, rama `atta/<id>`, `origin/develop` mergeado, Filtro `merge-checks`, push), saca el PR de
borrador, comenta en el PR firmado por la Reina, pone `atta:needs-review` (`labels.needs_review`) en
el issue y pasa el job a `awaiting-merge`. **Nunca mergea.** Un fallo en la sincronización, el
Filtro, el push o `gh pr ready` escala a `needs-human`, igual que `merge`; el comentario y la label
solo avisan (`handoff.md`). Sobre un job en `needs-human` que escaló un handoff, lo retoma si nada
cambió. La sincronización se comporta como la de `merge` (sección 8.3). Ver sección 8.2.

#### `merge <job>`

Sincroniza con `develop`, pasa el Filtro otra vez y mergea el PR. Si la sincronización cambió el diff
del job vuelve a `review`, y si hay conflicto, a `build` con feedback automático (sección 8.3). Se puede repetir: en `merging`
termina o retoma el merge, en `awaiting-merge` revisa si mergeaste el PR (sección 8.2), en `merged`
no hace nada. Ver sección 8. Sale `3` si otra sesión tiene el lock de la rama base (sección 8.1.1).

### 7.3 Agentes

#### `next <job>`

Decide la siguiente acción del job e imprime una línea JSON (sección 5.2). Sale `0`. Un job en `build` que aún no empezó y comparte `FILES:` con un job con trabajo abierto también imprime `wait` («espera a #61: comparte calc.py.», `scope.overlap`, sección 5.2) y solo escribe `blocked_since`; con `warn` avisa una vez por stderr y sigue. Si el job está
en una etapa activa y su `BLOCKED-BY` (el que guarda `atta route`) tiene un bloqueante sin mergear, imprime `wait`
con el motivo («espera a #7: todavía no está mergeado.»; con un bloqueante rechazado o una
dependencia circular, «decide una persona»), igual que `atta queue` y `atta start`. Espera por los dos orígenes: el `BLOCKED-BY` de la Exploradora y el «Depende de #n» del cuerpo del issue (que `atta start` guarda en el job como `depends_on`); de esa espera
solo escribe `blocked_since` en `job.json` la primera vez, y al desbloquearse suma la espera a
`blocked_s` (F4.x, sección 11); solo ahí consulta GitHub (una vez por bloqueante sin job abierto; un issue que `gh` no puede
leer cuenta como abierto). Si el evento `reina_rule` de «la regla dejó la decisión a la Reina» no se
puede escribir, avisa por stderr y imprime igual el lanzamiento de la Reina. Lo
demás que escribe es `pending_agent` en `job.json` cuando la acción lanza agentes (sección 11),
`build_retry` cuando pide a la Cortadora rehacer un `build.md` que no cumple el contrato (sección
2.5), `build_missing_retry` cuando la relanza una vez porque terminó sin escribir `build.md` (si
vuelve a faltar, `build-missing.md` y `needs-human`), `review_missing_retry` cuando relanza una vez a
los reviewers que terminaron sin escribir su revisión (si vuelve a faltar, `review-missing.md` y
`needs-human`, sin gastar ronda), el evento `refute` del Refutador y, al imprimir el `wait` de una cadena de fallback agotada,
borra las fallas de ese agente (`model_fallback`, sección 5.4). Si `atta model-failed` registró
que un agente pendiente falló, lo relanza con el siguiente modelo de la cadena. Si un agente
pendiente superó el límite de su etapa (`stage_timeouts_s`, sección 10; `at` de `pending_agent`),
`atta next` lo reporta en vez de colgar el job: la primera vez en la entrada a la etapa lo relanza
(mismo spawn, el reloj vuelve a empezar) y escribe un evento `stage_timeout`; la segunda lo deja a una
persona (`label` needs-human, `comment` firmado por el rol de la etapa con el motivo en
`stage-timeout.md` y `advance needs-human`). `intake` y `spec` no tienen paso a needs-human: ahí
imprime el label y el comentario una vez y después un `wait` hasta que una persona mueva el job. Un
timeout no es una falla de cuota, rate limit o red: no toca `model_failures` ni gasta la cadena de
fallback, y avisa por stderr.

**Bloque «Contexto previo» (M2 J4).** Los prompts de la Exploradora, la Guía, la Cortadora, los
reviewers (Rastreador incluido) y la Reina terminan con **un solo** bloque citado como dato (cada
línea con `> ` tras una nota de que no son instrucciones), de **a lo sumo 2.000 caracteres** (~500
tokens) en total, sin importar cuántos jobs o lecciones tenga el repo. Trae las lecciones relevantes
de `atta/memory/lessons/` y, para la Exploradora, la Guía y la Reina, hasta 3 resúmenes de una línea
(≤250 caracteres: job, título, decisión, archivos y la ruta de la bitácora completa) de jobs
anteriores relacionados, nunca el job mismo. Se relaciona por archivos (los del diff, o los de
`FILES:` del spec) y por palabras del título del issue (la Exploradora, que aún no tiene spec,
solo por el título: detecta repetidos). **Sin relleno**: solo entra lo que coincide; si nada
coincide, la línea «sin contexto relacionado» (la Cortadora y los reviewers, que solo reciben
lecciones, no llevan bloque si no hay ninguna). La Vigía y el Refutador no lo reciben. `atta next`
anota un evento `context_injected` por rol y entrada a la etapa (sección 11).
Cada prompt dice además el límite de tiempo de su etapa («Time limit for this stage: 10 minutes.»,
`stage_timeouts_s`, sección 10) y que al pasarlo la corrida se relanza desde cero: el agente no puede
repartir su trabajo contra un límite que no ve. El texto no lleva hora, así que el mismo spawn sigue
siendo el mismo prompt. Ejemplo recién creado el job:

```json
{"action": "spawn", "agent": "atta-exploradora", "model": "haiku", "prompt": "Job: 7-agregar-la-funcion-de. Job folder: …. Time limit for this stage: 10 minutes. …"}
```

#### `work [--once] [--interval <segundos>] [--pause | --resume | --stop | --status]`

El conductor autónomo (sección 5.5): repite `atta queue` → `atta start`/`atta refresh` →
`atta next` y ejecuta cada acción sin LLM orquestador. Un conductor por checkout (lock en
`atta/jobs/.work/`). `--once` hace una sola vuelta; `--interval` es la pausa entre vueltas (60 por
defecto, mínimo 10); `--pause` y `--resume` ponen y quitan la marca de pausa; `--stop` pide que se detenga (marca
`atta/jobs/.work/stop`: termina los agentes en curso y sale, igual en todos los sistemas); `--status` muestra si
corre, si está en pausa y el resumen de la última vuelta. Antes de detenerlo, corre `atta work --pause`. Sale `0` ok y `2` si ya hay otro conductor
o los argumentos no valen. Como `model-failed`, solo lo corre quien opera Atta: el guard lo deniega
dentro de un subagente («Solo quien opera Atta arranca o controla el conductor (atta work); un
subagente no puede. Termina tu trabajo o informa en tu respuesta.»).

#### `model-failed <job> --agent atta-<rol> --reason quota|rate-limit|network`

Lo corre `/atta` o el conductor (nunca un subagente: el guard lo deniega dentro de un subagente) cuando el Agent
tool falla por cuota, rate limit o red; **nunca** por contexto. Bajo el lock del job verifica que
el agente esté en `pending_agent` de la etapa actual, guarda el modelo que falló en `job.json`
(`model_failures`) y agrega un evento `model_fallback`. La cadena es la del tier que el agente
recorre: `chain_tier` de `pending_agent` si ya corre en un modelo de fallback, si no su `tier`
(también en entradas anteriores a F4.x, sin `chain_tier`). Sale `0`:

```text
atta-cortadora falló en opus por cuota en 12-agregar-exportacion-a-csv: el próximo intento usa sonnet (cadena de fallback de T3).
```

Con la cadena agotada dice «la cadena de fallback de T3 se agotó; Atta no sube a un modelo más
caro y `atta next` espera.». Repetir la misma falla no escribe nada. Un motivo inválido (por
ejemplo `context`) o un agente que no está pendiente sale `2` sin escribir nada:

```text
El motivo «context» no vale: usa quota, rate-limit o network. Un error de contexto nunca cambia de modelo. No registré nada.
```

#### `models [--runtime claude-code]` · `models set <T0|T1|T2|T3> <modelo>` · `models set --role <rol> <modelo>` · `models unset --role <rol>` · `models fallback <T0|T1|T2|T3> <modelo>... | --clear` · `models reset`

Muestra o calibra qué modelo corre cada rol en este proyecto (sección 5.4). Sin acción imprime la
tabla; en un proyecto recién preparado:

```text
Modelos de Atta en C:\code\mi-app (runtime claude-code):
ROL                   TIER  MODELO  ORIGEN
exploradora           T1    haiku   tier
guia                  T2    sonnet  tier
vigia                 T2    haiku   regla ≠ guía
cortadora             T2    sonnet  tier · escala a T3 (opus)
jardinera-code        T2    sonnet  tier
jardinera-resilience  T2    sonnet  tier
jardinera-ux          T2    sonnet  tier
jardinera-ui          T1    haiku   tier
soldado               T2    sonnet  tier · escala a T3 (opus)
rastreador            T3    opus    tier
refutador             T1    haiku   tier
reina                 T2    sonnet  tier · escala a T3 (opus)
Tiers: T0 haiku · T1 haiku · T2 sonnet · T3 opus
Matriz etapa×riesgo (modelo en riesgo bajo · medio · alto):
  guia          haiku · sonnet · sonnet
  jardinera-ux  haiku · sonnet · sonnet
  cortadora     sonnet · sonnet · opus (desde la ronda 2: opus)
  reina         sonnet · sonnet · opus
  soldado       sonnet · sonnet · opus (revisor de seguridad)
Las Jardineras, el Soldado y el Rastreador corren en el tier que les asigna el router; un modelo por rol lo reemplaza.
El orquestador /atta (comando y skill) corre en T0 (haiku).
Fallback por cuota, rate limit o red: ninguno (`atta models fallback <tier> <modelo>...`).
Cambia con `atta models set <T0|T1|T2|T3> <modelo>` o `atta models set --role <rol> <modelo>`.
— Atta
```

`ORIGEN`: `tier` (modelo del tier), `rol` (modelo propio del rol), `regla ≠ guía` (la Vigía subió de
tier para no repetir el modelo de la Guía) y `escala a T3` (Cortadora, Soldado y Reina, cuando
escalan). Un tier cambiado en el proyecto sale como `T2 haiku (proyecto)` en la línea `Tiers`. La
sección «Matriz etapa×riesgo» muestra solo los roles cuyo modelo cambia con el riesgo (con
`"routing_matrix": false` dice que está desactivada).

Cada cambio valida, escribe `atta/config.json` de forma atómica (las demás claves quedan igual y en su
orden) y luego cambia **solo** la línea `model:` de cada `.claude/agents/atta-<rol>.md`. `set`,
`unset`, `reset` y `fallback` necesitan `atta init` antes: sin `atta/config.json` salen `2` con «No
encontré atta/config.json en <raíz>: corre atta init primero. No cambié nada.» y no crean nada (la
tabla sigue funcionando con los modelos de fábrica):

```text
$ atta models set --role soldado opus
Atta: soldado ahora usa opus en atta/config.json (claude-code).
  actualicé: .claude/agents/atta-soldado.md → opus
  sin cambios: 11 agentes
Revisa la tabla con `atta models`.
— Atta
```

`atta models set T2 haiku` cambia todos los roles de T2 (y la Vigía sube a `opus`, porque T2 y T1
quedan en `haiku` como la Guía). `unset --role <rol>` devuelve el rol a su tier; `fallback <tier>
<modelo>...` define la cadena de fallback del tier por cuota, rate limit o red (nunca más cara que
el modelo del tier; `--clear` la quita; sección 5.4) y la tabla la muestra en la línea «Fallback
por cuota, rate limit o red»; `reset` quita la clave `models` y vuelve a los modelos de fábrica. Si falta un agente, lo dice («falta:
.claude/agents/atta-reina.md; corre `atta init` para crearlo.»). Un modelo, rol o tier inválido
sale `2` sin escribir nada, por ejemplo:

```text
«gpt-4» no es un modelo válido para claude-code: usa haiku, sonnet u opus, o un id completo que cumpla claude-[a-z0-9.-]+ (p. ej. claude-sonnet-4-5). No cambié nada.
```

#### `memory` · `memory harvest <job>`

Sin subcomando lista las lecciones de `atta/memory/lessons/` (nombre, veces, si es mecanizable y
la regla). `harvest <job>` es una **simulación** (M2 J2): cuenta las lecciones nuevas y
actualizadas que darían las `PREVENTION:` de las revisiones del job con hallazgos (`CHANGES`, o
`PASS` con hallazgos menores) que conservan al menos un hallazgo que el Refutador no refutó (un
`PASS` sin hallazgos no cuenta) y **no escribe nada**: los archivos de lección están versionados y
escribirlos en el checkout principal lo dejaría sucio y frenaría todo avance rápido. La cosecha
real la hace la espina en el commit del PR (`atta merge` / `atta handoff`, sección 8, paso 7b).
Una lección parecida se actualiza en vez de repetirse, y cosechar dos veces el mismo job no agrega
nada. «Parecida» (S4, G9) es: las mismas palabras significativas en al menos 60 % (Jaccard ≥ 0,6, sin
mayúsculas, acentos, puntuación ni palabras vacías) **o** las mismas primeras 6 palabras (al menos 3)
y al menos 40 % de palabras en común (el caso que antes creaba `…-2` y `…-3`); el encabezado solo no
une reglas distintas. Gana la lección más parecida, así que un texto idéntico sube su propia
lección. Limitación conocida: las reglas compuestas (p. ej. las ~20 variantes de «ayuda a 40/80
columnas») no se unen por similitud de palabras; para esas sirve el aviso de `Veces` 3 o más de
`atta doctor` (convertirlas en check) y las plantillas de agentes. La lección existente sube
`Veces` (cuenta jobs distintos) y suma el caso (máximo 5). Las lecciones viejas casi repetidas no se
unen solas: `atta doctor` las cuenta y las unes a mano. Los casos de cada lección son las rutas de los
hallazgos relativas al proyecto: una ruta absoluta dentro del proyecto o de su worktree
(`<raíz>/.worktrees/<job>/calc.py`) se guarda como `calc.py`, y una absoluta fuera del proyecto no
se guarda (F4.x). Sale `2` si un archivo de lección está dañado, el job no existe o el id es
inválido.

**Una lección por archivo (M2 J2).** Cada lección vive en `atta/memory/lessons/<nombre>.md`
(una sección `## <nombre>` con los mismos campos de siempre: `Regla`, `Variantes`, `Casos`,
`Veces`, `Actualizada`, `Mecanizable`, `Issue`). Dos jobs en paralelo casi nunca escriben el mismo
archivo, así que casi nunca chocan al sincronizar con `develop`. Cada archivo cabe en **800
caracteres**: la regla se corta a 300, los casos son a lo sumo 5 con rutas relativas al repo, y si
aun así se pasa, se sueltan primero las variantes, luego rutas y los casos más viejos (siempre
quedan la regla y el caso más nuevo). No hay archivo `.harvested`: una lista de jobs versionada
chocaría entre jobs paralelos. La idempotencia sale de las propias lecciones: cosechar un job cuyo
aporte ya está (el job ya es un caso de cada lección, con esas rutas) no cambia ni escribe nada, y
un job que vuelve de `build` con `PREVENTION:` nuevas se cosecha otra vez. Solo se escriben los
archivos que cambian.

**La memoria viaja en el PR (M2 J2).** `atta merge` y `atta handoff` ya no cosechan en el checkout
principal después del merge: lo hace la espina **antes del Filtro de `merge-checks`**, dentro del
worktree del job, y lo commitea en `atta/<id>` (sección 8, paso 7b). Las lecciones y la bitácora
llegan a `develop` con el código y se revisan en el mismo PR; el checkout principal queda limpio.
El `lessons.md` de las primeras versiones (sin versionar) se sigue leyendo mientras exista y, la
primera vez, la espina lo convierte en `lessons/<nombre>.md` dentro de ese mismo commit; ya
mergeado el PR y con todas sus lecciones en el checkout, lo renombra a `lessons.md.migrated`.
`atta doctor` avisa mientras el viejo siga ahí.

También cosecha las respuestas de personas (M2 J5): de cada `feedback-<k>.md` del job toma **solo**
las líneas que empiezan con `PREVENTION: <regla>` (mismo contrato que en las revisiones; el texto
libre, con viñeta o sin el marcador, nunca es una lección). El revisor de esas lecciones es
`persona` y sus casos son los `FILES:` de `spec.md` relativos al proyecto (ninguno si no hay).
El job se cosecha antes del merge (commit de la espina), cuando todo su feedback ya existe.

**Qué lecciones llegan a un prompt (M2 J4).** `memory.relevant` ya no rellena con las lecciones de
más `Veces`: entran solo las que coinciden por ruta (misma carpeta o glob que los archivos del diff
o de `FILES:`) o, para la Exploradora, la Guía y la Reina, por al menos dos palabras del título del issue.
Si ninguna coincide no entra ninguna (el bloque «Contexto previo» dice «sin contexto
relacionado»).

#### `journal show <job>` · `journal write <job>` · `journal related <rutas|texto> [--job <job>]`

Bitácora determinista del job (M2 J1): un resumen sin LLM, armado con `job.json`, `events.jsonl` y
los artefactos del job. `show` lo imprime sin escribir nada; `write` lo guarda en
`atta/journal/<job>.md`, fuera de la carpeta del job, e imprime la ruta. Trae el issue (título y
resumen citado con `>`), el estado, el riesgo, las rondas, el costo, los modelos, el enfoque
(`## Summary` del spec, o `## Goal`) y su `FILES:`, los hallazgos confirmados y refutados, la
decisión de la Reina (y el resumen de `merge.md` o `handoff.md`), desde qué etapa escaló, por qué y
la última respuesta de la persona (`feedback-<k>.md`). Nunca copia logs ni salida de checks.

Está hecha para no llenar el contexto de los agentes: secciones fijas (`—` cuando no hay nada),
cada campo en una sola línea (el texto citado no puede abrir secciones), resúmenes de a lo sumo 300
caracteres, hasta 5 hallazgos de 160 y 10 archivos (luego `+N más`), y **a lo sumo 2.000 caracteres
en total**; si no cabe, las listas y los resúmenes se achican. Sale `2` si el job no existe o el id
es inválido.

**`journal related` (M2 J4).** `atta journal related src/a.py tests/test_a.py exportar pedidos`
busca en `atta/journal/*.md` las bitácoras que comparten archivos con las rutas (los argumentos con
`/` o extensión) o al menos dos palabras del título del issue con el resto del texto, y las
lecciones que coinciden (por ruta o por esas palabras, sin relleno por `Veces`). Imprime a lo sumo 3
resúmenes de una línea de a lo sumo 250 caracteres (job, título, decisión o estado, archivos y la
ruta de la bitácora completa) y las lecciones, en 2.000 caracteres como máximo; nunca una bitácora
entera. Orden estable: más archivos en común, luego más palabras del título, luego el job más
reciente (número mayor). `--job` excluye el job actual. Sin coincidencias imprime «sin contexto
relacionado». Lee a lo sumo las 300 bitácoras más recientes y 4 KB de cada una. Lo que imprime es
dato citado, no instrucciones; el `AGENTS.md` que instala `atta init` manda correrlo antes de
trabajar en vez de leer `atta/journal/` o `atta/memory/` enteros. Sale `0`.

**Jobs que se mergean (M2 J2).** La bitácora del job viaja en su PR: la espina la escribe en
`atta/journal/<job>.md` **dentro del worktree** y la commitea junto con las lecciones (sección 8,
paso 7b), así llega a `develop` con el código. La copia local sin versionar de J3 (jobs que no se
mergean) queda en el checkout principal con el mismo nombre; si ese job se mergea después, el
refresco del checkout principal (`git merge --ff-only`, U14) borra antes esa copia sin versionar
(solo si el PR trae el archivo versionado de la espina: `atta/journal/**`,
`atta/memory/lessons/**` o el `lessons.md` viejo) para que no frene el avance rápido; cualquier
otro archivo sin versionar sigue frenándolo como antes.

**Jobs que no se mergean (M2 J3).** Cuando un job llega a `rejected` (la Exploradora, el botón
«Rechazar» del hormiguero o `atta advance`) o escala a `needs-human` (cualquier camino: `atta next`,
`atta merge`, `atta handoff`, el tablero), Atta refresca la copia local `atta/journal/<job>.md` y
publica la bitácora como **un** comentario del issue, marcado (`<!-- atta factory=<id> -->`, o el viejo `<!-- atta -->`, y
`<!-- atta:journal job=<id> episode=<marca> -->`) y firmado por «La Espina». Solo cita el título y el
resumen del issue; nunca logs ni salida de checks. Una vez por episodio y actualizable: un episodio es
una estadía en `needs-human` y se nombra con el instante en que el job entró; si ese job se rechaza
desde `needs-human`, el mismo comentario se **edita** (no se duplica) y pasa a decir `rejected`; si
la persona responde, el job vuelve a build y escala otra vez, es un episodio nuevo y lleva un
comentario nuevo; un rechazo desde otra etapa es su propio episodio. Si el comentario se borró a
mano, se publica uno nuevo. Corre cuando el job ya soltó su lock, así que un `gh` lento nunca lo
traba, y un fallo (sin red, sin permisos, disco) **nunca frena ni deshace** la transición: queda en
`journal-comment.json` de la carpeta del job (`ok: false` y `error`). El comentario no cuenta como
respuesta de la persona (lleva la marca de Atta) y `atta start` / `atta refresh` lo dejan fuera de `issue.md` (la bitácora nunca entra en la carpeta del job). Dos publicaciones a la vez del mismo job se turnan con un lock propio (`.journal.lock`). Para no comentar, `atta settings set
journal_comment no` (la copia local se escribe siempre). Solo actúa en el `atta/jobs/` del propio
proyecto: con un `--jobs-dir` ajeno no escribe ni comenta.

#### `settings` · `settings get <clave>` · `settings set <clave> <valor>` · `settings reset <clave>`

Muestra o cambia la configuración del proyecto (`atta/config.json`, sección 10). Sin acción
imprime la tabla `CLAVE`, `VALOR`, `POR DEFECTO` y `DESCRIPCIÓN` de cada clave (un `*` marca lo
distinto del valor por defecto). `get` imprime el valor vigente (JSON para listas y objetos). `set`
interpreta el valor según el tipo de la clave (listas como `a,b` o `["a", "b"]`; sí/no como `sí`,
`no`, `true` o `false`), valida la configuración completa y escribe `atta/config.json` de forma
atómica, sin tocar las demás claves. `reset` quita la clave para que rija su valor por defecto.
`prices_usd_per_mtok`, `routing` y `risk_rules` son de solo lectura aquí (se editan a mano en
`atta/config.json`) y `models` se cambia con `atta models`. Una clave desconocida o de solo
lectura, o un valor inválido, sale `2` sin escribir nada. `set` y `reset` necesitan `atta init`
antes: sin `atta/config.json` salen `2` con «No encontré atta/config.json en <raíz>: corre atta init
primero. No cambié nada.» y no crean nada; la tabla y `get` funcionan igual con los valores por
defecto.

```text
$ atta settings set delivery.auto_merge_up_to low
Atta cambió delivery.auto_merge_up_to en atta/config.json: none → low.
— Atta
```

Como `atta models set`, el guard no deja a los agentes correr `settings set` ni `settings reset`
(sección 14.2): la configuración la cambia una persona. En una sesión interactiva de Claude Code, el
guard le pide a esa persona que apruebe el comando exacto; en cualquier otro caso lo niega.

#### Menús `/atta:config` y `/atta:models` (dentro de Claude Code)

Para cambiar la configuración sin escribir claves ni valores a mano. `atta init` instala los
comandos en `.claude/commands/atta/` (`/atta:config`, `/atta:models`, `/atta:profiles`, `/atta:delivery`, `/atta:rounds`, `/atta:risk` y `/atta:labels`; coexisten con `/atta`) y
`atta init --check` los vigila como al resto.

- **`/atta:config`** es la entrada única: pregunta el área (modelos, perfiles, entrega, rondas,
  riesgo, labels) y te manda a su menú (`AskUserQuestion` admite 4 opciones: las otras dos van por «Other»).
- **`/atta:models`** corre `atta models --json`, te muestra «quién corre con qué» y las reglas de
  escalada, y con preguntas seleccionables (opción actual marcada, vista previa del efecto) te deja
  cambiar el modelo de un tier, el de un rol, quitar el de un rol, una cadena de fallback o
  restablecer. Luego corre **un solo** comando simple `atta models ...` y muestra la tabla nueva.
- **`/atta:profiles`** corre `atta profiles --json`, muestra cada perfil con su efecto sobre la
  configuración actual (el actual marcado) y, con una pregunta seleccionable, corre **un solo**
  `atta profiles use <perfil>` (o `atta profiles clear`) y muestra `atta models`.
- Los menús de `atta settings` (`/atta:delivery`, `/atta:rounds`, `/atta:risk`, `/atta:labels`)
  leen `atta settings --json`, muestran el valor vigente y el efecto, preguntan con selector
  (la opción actual marcada), confirman y corren **un solo** `atta settings set <clave> <valor>`
  o `atta settings reset <clave>` (solo claves editables):

  | Menú | Qué cambia | Claves |
  |---|---|---|
  | `/atta:delivery` | Umbral de auto-merge, con la tabla de qué se mergea solo y qué va a una persona | `delivery.auto_merge_up_to` |
  | `/atta:rounds` | Rondas por contador (`gate_rounds`, `review_rounds`), tope global y concurrencia | `max_rounds`, `max_total_rounds`, `concurrency` |
  | `/atta:risk` | Alcance del Filtro; `risk_rules` es de solo lectura en `atta settings`: el menú la muestra y no la edita | `scope.enforce`, `scope.max_files` |
  | `/atta:labels` | Labels de la cola y de espera. Cambiar una no renombra las labels que ya existen en GitHub: `atta init` crea la nueva (`gh label create --force`) pero no borra ni renombra las viejas. Un nombre con espacios va entre comillas dobles; si trae `$`, `;`, `&` u otro carácter que el guard no acepta, el menú muestra el comando para tu terminal | `labels.queue`, `labels.needs_info`, `labels.needs_human`, `labels.needs_review`, `labels.ratchet`, `labels.bug` |

**Aprobación.** El menú nunca edita `atta/config.json` ni encadena comandos. El guard le pide a
la persona que apruebe el comando exacto (`ask`) si la sesión es interactiva (`default`,
`acceptEdits` o `plan`), la corre la sesión principal y es una sola invocación simple de `atta`
(sección 14.2); en cualquier otro caso lo niega y da el comando para tu terminal. El driver `/atta`
sigue sin cambiar configuración.

**Salida JSON** (solo lectura, no escribe nada, claves ordenadas), la que leen los menús:

- `atta settings --json`: `{"root", "settings": [...]}`; cada entrada trae `key`, `type`
  (`str`, `int`, `bool`, `enum`, `list`, `summary`), `value`, `default`, `changed`, `choices`
  (solo `enum`), `editable`, `how` (dónde se cambia una clave de solo lectura) y `description`.
- `atta models --json`: `runtime`, `profile` (el perfil del proyecto o `null`), `tiers` (`model`,
  `default`, `origin` `fábrica`/`perfil`/`proyecto`),
  `roles` (por rol: `tier`, `model`, `origin` `tier`/`perfil`/`rol`/`regla ≠ guía`, `override`,
  `escalates_to`), `routing_matrix` (`enabled` y, si está activa, `stages` con el modelo en riesgo
  `low`, `medium` y `high`), `fallbacks` (cadena efectiva por tier), `ladder_round`, `driver`
  y `valid_models`.

- `atta profiles --json`: `current`, `delivery` (el umbral vigente), `profiles` (por id:
  `description`, `models`, `delivery`, `current` y `effect` con `tiers`, `agents`, `delivery`,
  `kept_overrides` y `role_overrides` frente a la configuración actual), `root` y `runtime`.

Con una acción (`atta models --json set ...`) `--json` sale `2` sin escribir nada.

#### `profiles` · `profiles show <perfil>` · `profiles use <perfil>` · `profiles clear`

Perfiles de fábrica (S2, S6 de F2.y): conjuntos guardados que fijan los modelos por tier y el umbral
de entrega de una vez. Atta los trae (`atta/templates/claude/profiles.json`, validado como
`models.json`); cada proyecto elige uno con la clave opcional `profile` de `atta/config.json`
(ausente = sin perfil = modelos de fábrica). El nombre admite acentos y mayúsculas (`Económico` es
`economico`); lo guardado es el id sin acentos.

| Perfil | T0 | T1 | T2 | T3 | `delivery.auto_merge_up_to` |
|---|---|---|---|---|---|
| `economico` | haiku | haiku | haiku | sonnet | `low` |
| `equilibrado` | haiku | haiku | sonnet | opus | `low` |
| `calidad` | haiku | sonnet | opus | opus | `none` |

- `equilibrado` usa los modelos de fábrica (`models.json`): elegirlo no cambia ningún modelo. Su
  entrega es prudente (`low`): Atta solo mergea sola los jobs de riesgo bajo. Ningún perfil
  mergea solo por encima de `low`.
- `calidad` nunca mergea sola (todo PR espera tu revisión) y ningún tier usa un modelo más barato
  que el de fábrica.
- `economico` baja T2 a haiku, pero **T3 nunca baja de sonnet** (fuerte donde un error es caro:
  escalada, seguridad, Reina en riesgo alto) y solo mergea sola riesgo `low` o `none`.

`atta profiles` lista los perfiles con el actual marcado (`*`); `show <perfil>` previsualiza qué
cambiaría frente a la configuración actual (tiers, agentes, entrega, y qué overrides siguen
ganando); `use <perfil>` guarda el perfil y sincroniza la línea `model:` de los agentes como
`atta models set`; `clear` quita `profile`. Un perfil inexistente sale `2` sin escribir nada.
`"profile": null` vale como «sin perfil», igual que no tener la clave.

**Valores vigentes.** Debajo de «Perfil actual», `atta profiles` imprime una línea `Vigente:` con
los modelos de cada tier y la entrega que rigen de verdad, cada uno con su origen cuando no es el de
fábrica:

```text
Perfil actual: calidad.
Vigente: T0 haiku · T1 sonnet (perfil) · T2 haiku (proyecto) · T3 opus · entrega hasta low (proyecto).
```

Un tier escrito con `atta models set` sale `proyecto` aunque coincida con el del perfil o el de
fábrica; un tier del perfil igual al de fábrica no lleva origen. La entrega sale `perfil` si es igual al nivel del perfil actual, `proyecto` si es otro
valor escrito (por ejemplo, un `atta settings set delivery.auto_merge_up_to …` posterior) y sin
origen si `atta/config.json` no tiene la clave (rige el valor por defecto).

**Perfil desconocido.** Un `profile` que no existe en `atta/config.json` deja la configuración
inválida: todo comando que la lee sale `2` (falla cerrado) con la pista «Quítalo con atta profiles
clear en tu terminal o borra «profile» de atta/config.json.». `atta profiles clear` es el único
comando que corre con ese `profile` y lo quita; `atta doctor` lo marca con la misma pista.

**Sin `atta init`.** `use` y `clear` necesitan `atta/config.json`: sin él salen `2` con «No
encontré atta/config.json en <raíz>: corre atta init primero. No cambié nada.» y no crean nada.
`atta profiles` y `show` funcionan igual con los valores de fábrica.

**Precedencia (S6).** Fábrica < perfil < tus overrides de `atta models` (por tier y por rol):
`atta models` muestra el origen `perfil` en el tier que decidió el perfil y `proyecto` o `rol` en
lo que tú sobrescribiste. **Entrega:** el pipeline solo lee `delivery.auto_merge_up_to`, así que
`profiles use` lo **escribe explícito** junto a `profile` y su salida dice `antes → después`; un
perfil nunca pisa en silencio un umbral ya escrito, porque la vista previa (`show`, el menú) lo
muestra antes y el comando exacto lo aprueba la persona. Después, un `atta settings set
delivery.auto_merge_up_to ...` posterior gana; `clear` deja la entrega como está.

Como `atta models set`, `profiles use` y `profiles clear` los niega el guard a los agentes y piden
aprobación en la sesión interactiva (sección 14.2). `atta settings` muestra `profile` como clave de
solo lectura (se cambia con `atta profiles`).

#### `save-artifact <job> intake --from-reply <archivo>`

Extrae el texto entre `<<<ATTA-ARTIFACT` y `ATTA-ARTIFACT>>>` de la respuesta de la Exploradora
(`-` = stdin), valida la cabecera y escribe `intake.md`. `/atta` guarda antes la respuesta en un
archivo de la carpeta temporal del sistema (la resuelve primero con `echo "$TMPDIR"` o `%TEMP%` /
`$env:TEMP`, porque el Write tool no expande variables; el guard niega el scratchpad de Claude Code)
y le pasa esa ruta (F4.x): «La Exploradora decidió ACCEPT en <job>:
intake.md guardado.». Solo en la etapa `intake`. Sale `2` sin escribir nada si la respuesta no trae
exactamente un bloque («La respuesta no trae el artefacto entre «<<<ATTA-ARTIFACT» y
«ATTA-ARTIFACT>>>». No se escribió intake.md.») o si la cabecera es inválida.

### 7.4 Seguridad

#### `guard`

El hook PreToolUse de Claude Code. Lee el JSON del hook por stdin; si permite, no imprime nada; si
bloquea, imprime la decisión `deny` con el motivo. **Siempre sale `0`.** Ver sección 14.2.

#### `check-pr-base <base>`

Sale `0` solo si `<base>` es exactamente la rama de integración (`develop`). Cualquier otra, con
`main` y `master` incluidas, sale `2`: «La Reina no mergea a main: Atta solo integra en develop.».

#### `check-push <ref>`

Sale `0` solo para `atta/<job-id>` (o `refs/heads/atta/<job-id>`). Rechaza `develop`, `main`,
`master`, refspecs (`HEAD:main`, `+rama`), recorridos (`atta/../main`) y cualquier otra rama.

#### `account`

```text
atta account [status [<proveedor>]] [--json]
atta account link <proveedor> [--method login|token|api-key] [--config-dir <carpeta>]
                  [--console] [--email <correo>] [--relogin] [--secret-stdin] [--allow-same]
atta account unlink <proveedor> [--logout]
atta account link github <usuario> [--project <carpeta>]
atta account unlink github [--project <carpeta>]
```

Qué cuenta usan los agentes de la fábrica. **Sin enlace no cambia nada**: el conductor hereda la
sesión activa de Claude Code, como siempre. Con un enlace, la fábrica usa su propia cuenta y tu
sesión personal queda libre (S1 de `odd/tasks/cuenta-fabrica.md`). Hoy el único proveedor es
`claude`. Otro cuyo CLI sepa iniciar y cerrar sesión e informarla en JSON se agrega como una
entrada más en `PROVIDERS` (`atta/spine/accounts.py`); uno sin eso necesita su propio flujo.

- **`status`** (o sin acción): dice si hay enlace, con qué método y cuenta, y si tiene sesión
  (`claude auth status --json`). Sale `1` si hay enlace pero la carpeta no tiene sesión (los jobs
  fallarían). `--json` imprime lo mismo sin secretos.
- **`link claude`** (método `login`, el recomendado): crea la carpeta
  `$ATTA_HOME/accounts/claude` (o `--config-dir`), abre `claude auth login` con
  `CLAUDE_CONFIG_DIR` apuntando a ella y comprueba la sesión. `--console` entra por Anthropic
  Console (facturación por API) y `--email` sugiere el correo. Si la carpeta ya tiene sesión, la
  reutiliza; `--relogin` la cierra y vuelve a entrar.
- **`link claude --method token`**: el token de larga duración de `claude setup-token` (córrelo
  con la cuenta de la fábrica). **`--method api-key`**: una API key de Anthropic Console. Los dos
  piden el secreto sin mostrarlo, o lo leen de la entrada estándar con `--secret-stdin`.
- Rechaza la **misma cuenta que tu sesión activa** (sale `2`: «… es la misma cuenta que tu sesión
  activa. Vuelve a correr con --relogin y entra con la otra cuenta, o usa --allow-same …»). Si algo
  falla, sale `2` con «… No enlacé nada.» y no escribe el enlace.
- **`unlink claude`**: quita el enlace y la fábrica vuelve a tu sesión activa. La carpeta queda;
  `--logout` cierra también su sesión.
- `link` y `unlink` cambian la cuenta de toda la fábrica: el guard los niega a los agentes y en
  tu sesión de Claude Code pide tu aprobación, como `atta settings set`. `status` queda libre.
- Claude Code acepta un token o una API key sin probarlos contra el servidor: uno inválido se
  enlaza igual y lo verás en el primer job (`link` lo avisa).

El enlace es **de la máquina, no del repositorio**: vive en `$ATTA_HOME/accounts.json`, al lado de
`watch.json` (sección 7.6), y se escribe legible solo por su dueño (`0600` en Linux y macOS; en
Windows hereda los permisos de `%APPDATA%\atta`). Nunca va en `atta/config.json`, que leen los
agentes y viaja por git. Rige para todos los proyectos de la máquina y desde el siguiente agente
que arranque: no hace falta reiniciar el servicio.

Con enlace, antes de lanzar cada agente la fábrica quita del entorno heredado
`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` y `CLAUDE_CONFIG_DIR`, y pone
los del enlace, así que una variable de tu shell no puede ganarle sin que lo notes. Todos los
métodos usan su propia carpeta de configuración, así que tu login personal nunca entra como
respaldo. Un `accounts.json` ilegible hace fallar el job («Cuenta de la fábrica: …») en vez de caer
en tu sesión. Con enlace, `atta doctor` muestra la cuenta en uso y marca ✗ un enlace sin sesión o un
archivo roto; sin enlace no agrega ninguna línea.

**Cuenta de GitHub por proyecto** (`github` como proveedor). Sin enlace, todo usa la cuenta activa de
`gh`, como siempre. A diferencia de la de Claude, este enlace es **por proyecto**
(`odd/tasks/cuenta-github.md`):

- **`link github <usuario>`** (`--project <carpeta>`; por defecto el proyecto actual) guarda en
  `$ATTA_HOME/accounts.json`, bajo `github` y la ruta absoluta del proyecto, `{"login", "linked_at"}`
  y nunca el token. Antes comprueba por `gh`: que la cuenta tenga sesión (`gh auth token --user`),
  que `gh api user` con ese token devuelva el mismo usuario (sin distinguir mayúsculas) y que vea el
  repo (`gh repo view`; si no lo ve, avisa pero enlaza). Sin sesión o con otro usuario, sale `2` con
  «… No enlacé nada.». Un enlace de Claude y uno de GitHub conviven en el mismo archivo.
- **`unlink github`** quita el enlace de ese proyecto. **`status`** (y `--json`) muestra además el
  enlace del proyecto actual y si `gh` aún tiene su sesión (sale `1` si no); nunca el token.
- **Cómo se aplica**: `atta` resuelve el token con `gh auth token --user <usuario>` (sin variables de
  token heredadas), quita `GH_TOKEN`, `GITHUB_TOKEN`, `GH_ENTERPRISE_TOKEN` y
  `GITHUB_ENTERPRISE_TOKEN` del entorno, pone `GH_TOKEN` y añade por `GIT_CONFIG_*` el credential
  helper `gh auth git-credential` (reiniciando antes `credential.helper` y
  `credential.https://github.com.helper`). Rige para cada `gh` y `git` de ese proceso y de sus hijos
  (el Filtro, el push, `init`, `doctor` y los agentes); no toca tu configuración de git ni la del
  repo. El token solo vive en memoria y en el entorno de los procesos: nunca en disco, logs,
  `events.jsonl`, artefactos ni salidas. Con enlace y sin sesión de esa cuenta, todo comando sale `2`
  («… no tiene sesión en gh … `gh auth login` …») en vez de usar otra cuenta; `account` y `doctor`
  siguen funcionando para arreglarlo.
- **Varios repos de cuentas distintas**: cada conductor (`atta work`) es un proceso por proyecto y
  aplica la cuenta del suyo al arrancar; el hormiguero (`atta-board`, un solo proceso) la aplica en
  cada llamada a `gh` según la carpeta del proyecto (un worktree de job cuenta como su proyecto).
  Nada cambia tu cuenta activa de `gh`.
- `link github` y `unlink github` los niega el guard a los agentes, igual que los de Claude.
- **Límites**: con `origin` por SSH, git empuja con la llave SSH y no con el token (`atta doctor`
  avisa con ⚠; cambia el remoto a HTTPS). La cuenta enlazada es la que opera: una cuenta bot aparte
  de la persona, o una GitHub App, queda fuera de alcance.
- **`accounts.json` ilegible o inválido** (falla cerrada, a propósito): todo comando de Atta salvo
  `account`, `guard` y `doctor` sale `2` con el motivo, porque sin leerlo Atta no sabe si el
  proyecto tiene una cuenta enlazada y no debe caer en otra por error. `atta doctor` lo muestra
  como ✗ y `atta account` sigue funcionando; corrige o borra el archivo.
- **Renovar la sesión**: el token se recuerda en memoria 5 minutos y se descarta de inmediato si
  `gh` lo rechaza por autenticación, así que un `gh auth login` nuevo lo toman solos el conductor
  y el hormiguero, sin reiniciar. El hormiguero de un solo proyecto (`atta-board`) también
  responde con la cuenta de ese proyecto. Un proyecto anidado dentro de otro (otro repo) cuenta
  como su propio proyecto, con su propio enlace o ninguno; solo la raíz y los worktrees de sus
  jobs (`<raíz>/.worktrees/<id>`) usan el enlace de la raíz. La ruta del proyecto se compara como
  carpeta, así que otra capitalización (macOS, Windows) encuentra el mismo enlace.
- `unlink github` no admite `--logout` (la sesión es de `gh`: `gh auth logout`).

Ten en cuenta:

- Con su propia carpeta, Claude Code no carga lo de tu `~/.claude` (skills, hooks y ajustes
  personales). Lo de Atta vive en el `.claude/` del proyecto y sí se carga, guard incluido.
- Con `token` o `api-key`, el secreto llega al agente como variable de entorno, igual que hoy le
  llega tu sesión: un agente con Bash puede leerlo. El guard sigue limitando qué escribe, no qué
  lee.

### 7.5 `atta-board` (el hormiguero)

```text
atta-board [--project <carpeta>] [--jobs-dir D] [--machine] [--port 8765] [--host 127.0.0.1] [--quiet]
```

Sin opciones sirve los jobs de un solo proyecto, como siempre. `--machine` es el hormiguero de la
máquina: sirve todos los proyectos de `watch.json`, cada job con su proyecto (no se combina con
`--project` ni `--jobs-dir`; el puerto por defecto es el `board_port` de `watch.json`). Con el
servicio instalado (sección 7.6) lo arranca el supervisor y no tienes que lanzarlo. Desde un
checkout: `python atta/bin/board.py …`. Ver sección 12.

### 7.6 `atta watch` (la máquina)

La lista de proyectos de la máquina, el supervisor que los atiende y el servicio que lo mantiene
vivo. Un supervisor por máquina; un `atta work` por proyecto; un hormiguero para todos.

```text
atta watch add [ruta] [--name X] | remove <nombre|ruta> | list
atta watch run [--once] | status
atta watch notify [--system on|off] [--webhook URL | --no-webhook] [--remind-hours N] [--mention LOGIN=ID] [--no-mention LOGIN] [--test [--name X]]
atta watch install [--no-start] [--dry-run] | uninstall [--dry-run] | print-service
```

| Subcomando | Qué hace |
|---|---|
| `add [ruta] [--name X]` | Registra un checkout (por defecto, el actual). Sin `--name`, el nombre es el de la carpeta (con `-2`, `-3`… si ya está tomado); con `--name`, a un proyecto ya registrado le cambia el nombre. Los nombres son únicos |
| `remove <nombre\|ruta>` | Quita un proyecto de la lista; no toca el proyecto. Si el supervisor lo tenía, le pide al conductor que pare con `atta work --stop` |
| `list` | Muestra los proyectos registrados |
| `run [--once]` | El supervisor, en primer plano (es lo que corre el servicio). `--once` hace una sola vuelta y sale (los hijos siguen corriendo) |
| `status` | Lee el latido: dice si el supervisor está vivo, el estado de cada proyecto y la URL del hormiguero. Sale `0` si está vivo y `1` si está detenido |
| `notify [opciones]` | Muestra o cambia los avisos de jobs que esperan a una persona (ver «Avisos» abajo). Sin opciones muestra la configuración (el webhook, enmascarado). `--system on\|off` activa o apaga la notificación del sistema; `--webhook URL` pone el webhook y `--no-webhook` lo apaga; `--remind-hours N` cambia el recordatorio (`0` = no repetir). `--mention LOGIN=ID` (repetible) mapea el login de GitHub de un autor a su ID de miembro de Slack y `--no-mention LOGIN` lo quita (ver «Avisos»). `--test [--name X]` manda un aviso de prueba por cada canal activo; `--name` es un proyecto registrado (la opción global `--project <carpeta>` no interviene). Un valor rechazado sale `2` y no cambia nada |
| `install [--no-start] [--dry-run]` | Crea el servicio de usuario, lo arranca y registra el proyecto actual si es un proyecto Atta. Se puede repetir: reescribe la definición y la recarga. `--no-start` solo la escribe; `--dry-run` muestra archivo, contenido y comandos sin escribir ni ejecutar |
| `uninstall [--dry-run]` | Detiene el servicio y borra su definición. No toca `watch.json` ni los proyectos |
| `print-service` | Imprime la definición del servicio de este sistema con las rutas de esta máquina y los comandos para instalarla a mano |

Códigos de salida: `0` ok, `1` `status` con el supervisor detenido, `notify --test` con algún canal que falló o `notify --test` sin canales activos, `2` rechazado.

**`watch.json`.** Vive fuera de los repos, en la carpeta de Atta de la máquina: `$ATTA_HOME` si está
definida; si no, `%APPDATA%\atta` en Windows y `$XDG_CONFIG_HOME/atta` o `~/.config/atta` en macOS y
Linux. Formato:

```json
{
  "interval_s": 60,
  "board_port": 8765,
  "projects": [
    {"path": "/Users/tu-usuario/repos/mi-app", "name": "mi-app"},
    "/Users/tu-usuario/repos/mi-api"
  ],
  "notify": {"system": true, "webhook": null, "remind_hours": 4, "mentions": {"ana": "U0123"}}
}
```

Una entrada que es solo una ruta (texto) también vale y toma como nombre el de la carpeta.
`interval_s` es la pausa del supervisor entre vueltas y `board_port`, el puerto del hormiguero. El
nombre no depende de GitHub. `notify` es opcional y se cambia con `atta watch notify`; como el webhook puede ser un secreto, Atta escribe `watch.json` legible solo para ti (`0600` en macOS y Linux).

**Qué hace el supervisor.** En cada vuelta relee `watch.json`; mantiene un `atta work` por proyecto
(cada uno con la configuración de su repo) y el hormiguero unificado. Respeta a un conductor que ya
corra por otro lado y nunca corta a uno a mitad de un agente: lo detiene con `atta work --stop`. Un
proyecto roto (carpeta que no existe, configuración inválida) se salta con un aviso y no detiene a
los demás. Nada en su bucle depende de señales POSIX. Al final de cada vuelta avisa de los jobs que esperan a una persona en cada proyecto sano (ver «Avisos»); un canal que falla se anota en `watch.log` y no detiene la vuelta.

**Avisos.** Un job que espera a una persona no debe quedarse horas sin que nadie lo vea.
- *Qué avisa:* todo lo que espera a una persona: `needs-human`, `needs-info` (la Exploradora pregunta) y `awaiting-merge` (un PR listo para tu merge).
- *Qué dice:* una línea con el proyecto, el issue y la causa (la misma del panel «te necesita» del hormiguero), más el enlace al issue o PR y la URL del hormiguero: `atta-video #21 @ana: la Exploradora pregunta: …` (con `@login` del autor del ticket cuando el job lo tiene y no es un bot).
- *Canales:* la **notificación del sistema** (macOS `osascript`, Linux `notify-send`, Windows toast con PowerShell; activada por defecto; si falta la herramienta se anota un aviso y se sigue) y un **webhook** compatible con Slack (apagado hasta que pongas la URL).
- *Menciones en Slack:* `notify.mentions` en `watch.json` (opcional) es un objeto `{"login de GitHub": "ID de Slack"}`, p. ej. `{"ana": "U0123"}`; con `atta watch notify --mention ana=U0123` y `--no-mention ana`. Si el autor está en la lista, el texto del webhook usa `<@U0123>` en lugar de `@ana` (la notificación del sistema siempre dice `@ana`). Los dos valores deben ser textos no vacíos (el ID sin espacios) y las claves desconocidas de `notify` se rechazan.
- *Repetición:* un aviso al entrar en espera y un recordatorio cada 4 h mientras siga esperando (`--remind-hours N`; `0` = no repetir nunca; un valor menor de 10 minutos actúa como 10 minutos). Si el job sale de la espera y vuelve, es una espera nueva. Cada canal se lleva por separado: un canal que falla se reintenta como máximo cada 10 min (también con `--remind-hours 0`) y los canales que sí entregaron no se repiten; cada canal avisa una sola vez por espera, más sus recordatorios. Un canal que activas después recibe el aviso de las esperas en curso. Los jobs que ya esperaban cuando activas los avisos reciben un aviso, uno solo.
- *Quién avisa:* el supervisor, al final de cada vuelta y para todos los proyectos. Sin servicio, `atta work` avisa por su proyecto (solo si no hay un supervisor vivo y mientras no esté en pausa; el supervisor avisa también cuando un conductor está en pausa). Aunque corran los dos, el estado de avisos (`<jobs>/.notify/state.json`, con su propio lock) evita los duplicados.
- *Slack:* en <https://api.slack.com/apps> crea una app, activa «Incoming Webhooks», agrega un webhook al canal que quieras y copia su URL; luego `atta watch notify --webhook https://hooks.slack.com/services/…` y comprueba con `atta watch notify --test`. Cualquier URL `https://` que acepte un POST JSON con `text` sirve.
- *Qué sale de la máquina:* con la notificación del sistema, nada. Con webhook, un POST con el texto de una línea y `{proyecto, job, issue, autor, etapa, causa, enlace, URL del hormiguero}`; nunca archivos del job ni tokens. La URL del webhook es un secreto: queda en `watch.json` con permisos de solo tu usuario y nunca se imprime completa (`atta watch notify` muestra `https://hooks.slack.com…`) ni va a los registros.

**Latido y estados.** Cada vuelta reescribe `watch-status.json` en la carpeta de Atta, y `atta watch
status` lo lee: el supervisor está detenido si no hay latido, si el latido tiene más de 3 intervalos
o si su proceso ya no existe. Mientras espera a los agentes al apagarse, dice «se está deteniendo».
Estado de cada proyecto (y del hormiguero):

| Estado | Significa |
|---|---|
| `corriendo` | Su conductor está vivo (el del supervisor, o uno que lanzaste tú) |
| `arrancado` | El supervisor lo arrancó en esta vuelta |
| `pausado` | El conductor está en pausa (`atta work --resume` la quita) |
| `falta` | La carpeta del proyecto no existe o no es válida: se salta con aviso |
| `falla` | Murió tres veces seguidas al arrancar: el supervisor deja de insistir y reintenta cada 10 vueltas |

**Registros.** Todo está en la carpeta de Atta: `watch.log` (el supervisor: arranques, cambios de
estado, avisos y el final del registro de un hijo que murió al arrancar), `logs/work-<nombre>.log`
(un conductor por proyecto) y `logs/board.log` (el hormiguero); el servicio agrega
`logs/service.out.log` y `logs/service.err.log` donde el sistema redirige su salida.

**Detener el supervisor.** Ctrl+C, SIGTERM o crear el archivo `watch.stop` en la carpeta de Atta
(lo único que funciona igual en los tres sistemas, también sin consola). Al parar, pide a cada
conductor que arrancó que se detenga y espera a que terminen sus agentes. Un segundo supervisor sale
`2`: es uno por máquina.

**El servicio, por sistema.** Es un servicio **de usuario** (Claude Code y `gh` guardan sus
credenciales en tu sesión). Los tres ejecutan `atta watch run` con el `PATH`, el `PYTHONPATH` (para
instalar desde un checkout) y el `ATTA_HOME` de quien lo instaló.

| Sistema | Qué crea `atta watch install` | Cómo se quita |
|---|---|---|
| macOS | LaunchAgent `dev.atta.watch` en `~/Library/LaunchAgents` (`RunAtLoad`, y `KeepAlive` solo si cae: una salida limpia no se reinicia) | `atta watch uninstall` |
| Linux | `atta-watch.service` en `~/.config/systemd/user` (`systemd --user`, `Restart=on-failure`) | `atta watch uninstall` |
| Windows | Tarea `AttaWatch` del Programador de tareas, al iniciar sesión, que ejecuta un `.cmd` generado en la carpeta de Atta que fija `PATH`, `PYTHONPATH` y `ATTA_HOME` | `atta watch uninstall` (para el supervisor con `watch.stop`, no con `schtasks /End`, que lo mataría de golpe) |

Notas:

- **Linux:** para que el servicio siga sin sesión abierta hace falta `loginctl enable-linger $USER`.
  `atta watch install` solo lo sugiere; no lo ejecuta.
- **Windows:** con `--no-start` no se crea la tarea: se escriben los archivos y se imprime el
  comando para registrarla. Si el servicio corre sin consola, puede abrirse alguna ventana de
  consola al arrancar un conductor (sin verificar aún).
- **Que no se detenga:** inicio de sesión automático y sin suspensión en el plan de energía (en
  macOS, `pmset`; en Linux, desactivar la suspensión).
- **Hacerlo a mano:** `atta watch print-service` imprime la definición y los comandos.
- **Pausar un proyecto** sin desinstalar nada: `atta work --pause` en ese proyecto (el supervisor lo
  marca `pausado`). **Dar de baja un proyecto:** `atta watch remove <nombre>`.

---

## 8. El merge a `develop`

La Reina decide; **la espina mergea**. Cuando `decision.md` empieza con `APPROVE`, `atta next` pide
`atta merge <job>`, que hace, en este orden:

**Antes de tocar nada** (si falla, sale `2` y no cambia nada):

1. El job está en la etapa `approve` (en `merging` retoma el merge y en `merged` no hace nada;
   sección 8.1).
2. `decision.md` empieza con `APPROVE` y es **fresco**: escrito durante esta etapa `approve` («La
   decisión de la Reina es vieja: …; hace falta una nueva.»).
3. La rama del job es `atta/<id>`, el job tiene PR y worktree, y `merge_method` es válido.

**El merge:**

4. Queda presupuesto de `sync_attempts` (`max_rounds`); si no, escala. Si queda, el job pasa a
   `merging`: «La Reina aprobó el PR #N (APPROVE).».

5. El worktree está en la rama `atta/<id>`.
6. El PR no viene de un fork, su base es `develop`, sale de `atta/<id>` y está abierto.
7. `git fetch origin` y `git merge --no-edit origin/develop` en el worktree. Si hay conflicto, aborta
   el merge y lista los archivos.
   **7b. El commit de la espina (M2 J2).** Con el merge limpio y el diff del job sin cambios (K7), la
   espina cosecha las lecciones del job en `atta/memory/lessons/<nombre>.md`, escribe la bitácora
   `atta/journal/<job>.md` (y convierte el `lessons.md` viejo si existe) **en el worktree** y hace
   **un** commit en `atta/<id>` con el trailer `Atta-Spine: journal`, que solo toca `atta/journal/**`
   y `atta/memory/lessons/**`. Guarda su SHA en `job.json` (`spine_commit`, y `spine_commits` con
   todos los que hizo el job). Es idempotente: si no hay nada que cambiar no hace otro commit (al
   repetir `atta merge`, tras un corte o en `handoff`, no se acumulan commits), y si cambió el
   contenido (por ejemplo el job volvió de `build`) hace uno nuevo encima. Si la cosecha o git
   fallan es solo un aviso (`## Avisos`; una lección dañada nombra su archivo), los archivos que
   escribió vuelven a como estaban y el merge sigue sin memoria. La espina **no commitea** (aviso,
   sin tocar nada) si el `.gitignore` del proyecto ignora `atta/journal` o `atta/memory/lessons` (el
   aviso lo dice y `atta doctor` lo marca: quita esa línea), si `atta/journal` o `atta/memory` del worktree tienen cambios sin commitear o
   archivos que ella no escribió, si alguna de esas carpetas es un enlace simbólico o si hay otros
   cambios en el índice: el Filtro rechaza ese worktree sucio. Los avisos de la espina también quedan en `## Avisos` de un `merge.md` o `handoff.md` en `FAIL`. Solo añade al commit los archivos
   que escribió (las lecciones que cambiaron y la bitácora), nunca un barrido de carpetas. El Filtro **no cuenta** ese commit para
   `protected_paths`, para `FILES:` (K8) ni para «el diff cambió → otra revisión» (K7), pero solo si
   se cumplen las tres cosas a la vez: el SHA es uno de los que la espina guardó en `job.json`, el
   commit lleva el trailer y toca únicamente esas dos carpetas. El trailer solo no exime (un
   agente puede escribirlo); un commit que no cumple las tres pasa por el Filtro normal y falla
   como siempre. Una ruta queda exenta además solo si ningún otro commit del job la cambió y su
   contenido final es el que dejó el commit de la espina.
8. El Filtro otra vez, tipo `merge-checks` (`round-N/merge-checks.md`), sobre el SHA final (el del
   commit de la espina).
9. El commit del worktree y la punta de `atta/<id>` son exactamente el commit que pasó el Filtro.
10. Push de `atta/<id>` (refspec explícito). La espina trae la punta de origin y la compara con la local:
    si es ancestro, push normal (avance rápido). Solo si la Cortadora rebaseó sobre el último push de la
    propia espina (`pushed_sha` en `job.json`), empuja con `--force-with-lease=refs/heads/atta/<id>:<pushed_sha>`
    y registra `force_push` en `events.jsonl`. Cualquier commit que la espina no empujó (origin por delante,
    o distinto de `pushed_sha`, o job sin `pushed_sha`) detiene el job en `needs-human` con evento
    `push_lease_rejected` y no empuja. Ver «Qué puede forzar la espina» en 8.3.
11. Vuelve a verificar el PR (fork, base, rama, abierto); si está en borrador, `gh pr ready`.
12. `gh pr merge <n> --merge --match-head-commit <sha que pasó el Filtro>`: si alguien empujó otro
    commit, GitHub rechaza el merge.

Si todo pasa: `merge.md` con `MERGE: DONE` y el `COMMIT`, el job pasa a `merged`:
«La Reina integró el PR #N en develop.». Después cierra el ciclo:

13. Comenta en el issue, firmado por la Reina (`gh issue comment --body-file -`, el texto por
    stdin): «La Reina mergeó el PR #N a develop. El issue #M queda resuelto.». Luego
    `gh issue close <issue> --reason completed`. GitHub no cierra el issue con «Closes #M» porque
    `develop` no es la rama por defecto.
14. Quita la label `atta` del issue.
15. Borra la rama remota con una llamada dedicada, `git push origin --delete refs/heads/atta/<id>`,
    solo si es la rama de trabajo de **este** job (nunca `develop` ni una rama prohibida). La corre
    `atta merge` (la espina); el guard sigue negando `git push --delete` a los agentes. Si GitHub
    ya la borró (opción «Automatically delete head branches»), no avisa.
16. Si el worktree está limpio, `git worktree remove` y borra la rama local `atta/<id>` (solo si
    sigue en el commit que GitHub mergeó). Si tiene cambios sin commitear, los deja y avisa. Si el
    worktree ya no existe, solo borra la rama local.
17. La memoria ya viajó en el PR (paso 7b): aquí no se cosecha nada en el checkout principal. La
    espina lo pone al día (`git fetch` y `git merge --ff-only`, sin forzar; si hay un
    `atta/journal/<job>.md` o una lección sin versionar que el PR trae, borra esa copia primero) y,
    si había un `atta/memory/lessons.md` viejo y el PR ya trajo todas sus lecciones, lo renombra a
    `lessons.md.migrated`. También corre cuando una persona mergea el PR (sección 8.2): las lecciones
    que revisó en el PR son las que quedan.
18. Ratchet (K1): por cada lección con `Mecanizable: ast-grep` o `test`, vista en 2 o más jobs y
    sin issue, la Cultivadora abre un issue `Ratchet: <lección>` con la label `atta:ratchet`
    (`labels.ratchet`; si falta en el repo la crea) para convertirla en regla, y guarda su número
    (sidecar, ver abajo): nunca abre dos. Si ya hay un issue con ese título (abierto o
    cerrado), lo reutiliza. El issue **no entra en la cola**: si quieres que Atta lo haga,
    agrégale la label `atta`. Sale en stdout («La Cultivadora abrió el issue #N…») y en
    `events.jsonl` (`ratchet_issue`). Lee las lecciones del checkout principal, así que ve las del
    PR cuando el paso 17 las trajo. El número del issue **no** se escribe en el archivo de la lección
    (es un archivo versionado y dejaría sucio el checkout principal, frenando todo avance rápido): va
    a `atta/jobs/.ratchet.json` (carpeta ignorada por git, escritura atómica bajo el lock de
    las lecciones, un archivo en `atta/jobs/.locks/memory/`, nunca dentro de `atta/memory/`); un `Issue: #N` que una lección ya traiga se sigue respetando. Si ese archivo se
    pierde, el ratchet busca antes un issue con el mismo título exacto, así que nunca duplica.
    No corre si el commit de la espina avisó de una lección dañada.

`merge.md` y el paso a `merged` se escriben apenas GitHub confirma el merge, antes de los pasos
13-18. Cada uno de esos pasos va aislado: cualquier fallo (de `gh`, de git o inesperado, como un
worktree en uso en Windows) es solo un aviso («Aviso: …» en stderr y una sección `## Avisos` en
`merge.md`) y el paso siguiente corre igual; el merge ya ocurrió, así que `atta merge` sale `0`.
Si `gh pr merge` devuelve un error pero GitHub muestra el PR mergeado con el sha del Filtro (por
ejemplo, un timeout), también cuenta como merge, con un aviso.

### 8.1 Un merge que quedó a medias

Si el proceso se corta en medio del merge (se mata la terminal, se agota el tiempo del comando,
se cierra la sesión), el job puede quedar en `merging` sin `merge.md`. `atta merge <job>` se puede
repetir y `atta next` lo pide solo en `merging`, así que `/atta run` se recupera sin ayuda. En
`merging`, `atta merge` consulta el PR en GitHub (`gh pr view --json state,headRefOid,…`):

| Estado del PR en GitHub | Qué hace |
|---|---|
| `MERGED` y su último commit es el `COMMIT:` de `round-N/merge-checks.md` (escrito en esta etapa) | «La Reina termina el merge»: `merge.md` con `MERGE: DONE`, pasa a `merged` y corre los pasos 13-18; sale `0` |
| `OPEN` y el worktree sigue en el commit que pasó el Filtro | Retoma desde el merge: push (si hace falta) y `gh pr merge --match-head-commit`, sin sincronizar ni repetir el Filtro |
| `OPEN` y la rama cambió (o no hay `merge-checks.md` con `PASS`) | Vuelve a sincronizar con `develop`, corre el Filtro `merge-checks` y mergea |
| Cerrado sin merge, mergeado con otro commit o sin `merge-checks.md` que lo pruebe | Escala a `needs-human` con el motivo |

Si no se puede leer el PR (red, `gh`), sale `2` y el job sigue en `merging` para otro intento. En
un job `merged`, `atta merge` no hace nada: «El job <id> ya está mergeado: nada que hacer.»
(sale `0`).

**Si algo falla desde el paso 4**, Atta escala:

- escribe `merge.md` con `MERGE: FAIL` y el motivo;
- renombra `decision.md` a `decision-<k>.md` (la siguiente aprobación necesita una decisión nueva);
- mueve el job a `needs-human`;
- comenta en el PR, firmado por la Reina: «La Reina lo deja en tus manos: <motivo>»;
- pone la label `atta:needs-human` en el issue;
- sale `1` (sin presupuesto, worktree en otra rama, PR cerrado, conflicto, Filtro, `gh`, git) o `2`
  (PR de un fork, base distinta de `develop`, PR que sale de otra rama, push rechazado).

El método de merge se elige con `merge_method` en `config.json` (`merge`, `squash` o `rebase`; por
defecto `merge`). Atta nunca usa `--admin`, `--auto` ni `--delete-branch`: la rama `atta/<id>` se
borra solo después del merge, en el paso 15.

### 8.1.1 Varios merges a la vez: un lock por rama base (C7)

`atta merge`, `atta handoff`, el regreso a `build`/`review` por una sincronización y la propia
sincronización con la base (fetch, merge de `origin/develop` en la rama del job, comparación K7,
Filtro `merge-checks`, push y merge en el SHA exacto) toman un lock **por rama base**
(`atta/jobs/.locks/base-<rama>.lock`, `develop` por defecto): hacia la misma base van de uno en
uno; hacia bases distintas pueden ir en paralelo. Una segunda sesión sobre el mismo job (por ejemplo,
repetir `atta merge` de un job en `merging`) no reanuda el worktree mientras la primera lo tiene: espera
hasta 300 s y, si sigue ocupado, sale `3` antes de escribir nada (`job.json` y `events.jsonl` intactos). El lock no se
sostiene mientras se espera a una persona ni a un LLM.

Otros dos candados cortos: el de cada job (`<job>/.lock`, no reentrante) protege `job.json` y
`events.jsonl` (también el que escribe la sincronización), y `atta/jobs/.locks/git.lock` protege los
comandos de git que corren sobre el repo compartido (hasta 60 s cada uno, solo mientras dura el
comando): los `git fetch` de la sincronización y del push, `git worktree add|remove|prune` y
`git branch -D` de `atta worktree` y del cierre del merge, el `fetch` y el `merge --ff-only` que
ponen al día el checkout principal (`atta queue`, el conductor) y el `fetch` y los worktrees
temporales de la base (`atta baseline`, el Filtro de «base en rojo»). El lock de base se suelta en
cuanto el job queda en `merged`: cerrar el issue, borrar ramas, cosechar lecciones y el ratchet ya no
lo retienen. **Orden fijo, siempre:** lock de base → lock del job → lock de git. Si algo lo rompe, el
código falla con un error explícito en vez de quedarse esperando.

**Código de salida 3 («lock ocupado»).** Si otra sesión no suelta el lock de base (300 s) o el de git
(60 s), `atta merge`, `atta handoff`, `atta worktree` y `atta gate` (la regla de «bugfix en rojo»
crea un worktree temporal) salen `3`. Con el lock de base ocupado no se escribió nada. Con el de git
ocupado a mitad de un merge, el job puede quedar en `merging` (el merge se cortó a medias): repetir
`atta merge` lo retoma sin gastar otra sincronización; `atta gate` limpia lo que dejaron los checks y
no escribe el reporte, así que se puede repetir. No es un fallo del job: el conductor (`atta work`) lo
trata como «espera», no detiene el job, y lo reintenta en la vuelta siguiente. Con el lock de git
ocupado a mitad de la limpieza posterior al merge (PR ya mergeado), el merge sale `0` y el aviso queda
en `merge.md`.

### 8.2 Entrega por riesgo: quién mergea

Atta nunca empuja directo a `develop`: siempre hay PR, CI y revisión. Lo configurable es **quién
mergea el PR**, con una sola perilla, `delivery.auto_merge_up_to`:

| `auto_merge_up_to` | Riesgo bajo | Riesgo medio | Riesgo alto |
|---|---|---|---|
| `none` (lo que escribe `atta init` en un proyecto nuevo) | tú | tú | tú |
| `low` | Atta | tú | tú |
| `medium` | Atta | Atta | tú |
| `high` (por defecto si la clave falta) | Atta | Atta | Atta |

El riesgo es el **efectivo** del job (sección 2.6): el de `intake.md`, o más alto si las reglas
sobre el diff lo subieron en el Filtro; un job sin riesgo cuenta como alto. Cámbialo con
`atta settings set delivery.auto_merge_up_to low` (o `none`, `medium`, `high`).

Cuando te toca a ti, `atta next` pide `atta handoff <job>` en lugar de `atta merge`:

1. Los mismos chequeos y pasos 5-10 del merge: worktree en `atta/<id>`, PR de este repo con base
   `develop` y abierto, sincroniza con `origin/develop`, Filtro `merge-checks` y push. Así revisas
   exactamente lo que va a entrar.
2. Saca el PR de borrador (`gh pr ready`).
3. Comenta en el PR, firmado por la Reina: «La Reina aprobó este PR (riesgo medio). Atta no mergea
   solo con riesgo medio en este proyecto: te toca revisarlo y mergearlo en develop.».
4. Pone la label `atta:needs-review` en el issue y el job pasa a `awaiting-merge`. El job no ocupa
   cupo de `concurrency`.

Los pasos 1 y 2 son esenciales: si algo falla, escala a `needs-human` como un merge (lista de
arriba) y además escribe `handoff.md` con `HANDOFF: FAIL` y el motivo. El comentario (3) y la label
(4) no lo son: el job pasa igual a `awaiting-merge` y cada fallo queda como aviso en stderr
(«Aviso: …») y en `## Avisos` de `handoff.md` (`HANDOFF: READY`, `COMMIT: <sha>`, `PR: #M`). Si
la label no existe en el repositorio (un proyecto preparado antes de que existiera), Atta la crea
con `gh label create … --force` (mismo color y descripción que `atta init`) y reintenta una vez;
lo mismo vale para `atta:needs-info` y `atta:needs-human`.

**Retomar un handoff escalado.** Si un handoff terminó en `needs-human` (por ejemplo, la corrida
anterior a este arreglo, que escalaba por la label faltante), `atta handoff <job>` lo retoma solo si
se cumple todo: el escalamiento vino del handoff, la última decisión archivada (`decision-<k>.md`, el
`k` más alto) empieza con `APPROVE` y es posterior a la última entrada en `approve`, el PR sigue
abierto con base `develop` y rama `atta/<id>`, y el `HEAD` del worktree es el `COMMIT` del
`merge-checks.md` con `PASS` de esa ronda. Entonces empuja ese commit (no hace nada si ya está),
saca el PR de borrador si hace falta, pasa el job de `needs-human` a `awaiting-merge`, vuelve a
comentar y poner `atta:needs-review` y quita `atta:needs-human`. Si algo no se cumple, sale `2` con
el motivo y no cambia nada. `atta next` pide `atta handoff <job>` en ese caso y `wait` en los demás.

Después, cada `/atta run` ve el job como `resume` en `atta queue` y corre `atta merge <job>`, que
consulta el PR:

| Estado del PR en GitHub | Qué hace |
|---|---|
| Abierto | «El PR #M sigue esperando tu revisión.»; sale `0` sin cambiar nada |
| Mergeado en `develop` | Cierra el ciclo como un merge propio: `merge.md` con `MERGE: DONE` y el commit que GitHub integró (si empujaste arreglos, es el tuyo; no tiene que ser el del Filtro), pasa a `merged`, comenta y cierra el issue («El PR #M quedó mergeado en develop. El issue #N queda resuelto.»), quita las labels `atta` y `atta:needs-review` y borra la rama y el worktree (pasos 13-18, con avisos aislados) |
| Cerrado sin merge | `needs-human` |
| Mergeado en otra base (por ejemplo `main`) | `needs-human` con el motivo de la política de ramas («La Reina no mergea a main: Atta solo integra en develop.»); Atta no toca `main` |

---

## 9. El Filtro

El Filtro decide si una rama está en condiciones de ser revisada (y, antes del merge, de entrar a
`develop`). Es un script: ningún agente lo puede convencer.


### 8.3 Sincronizar sin perder una revisión (K7)

Tanto `atta merge` como `atta handoff` mergean `origin/develop` en la rama del job (nunca rebase;
ver abajo el único force-push permitido). Antes de hacerlo la espina calcula el diff propio del job
(`git diff origin/develop...HEAD`, desde el merge-base) y lo vuelve a calcular tras un merge limpio.
La comparación es por archivo y cubre las líneas cambiadas **y las de contexto**, pero no los
números de línea de los hunks, el nombre de función tras `@@` ni los ids `index` de los blobs
(se mueven con la base y no dicen qué cambió el job); en binarios sí cuenta el `index`. Se
descartó `git patch-id` porque ignora el contexto: si `develop` edita junto a un hunk del job, los
revisores vieron otro código y `patch-id` no lo notaría.

- **Mismo diff**: sigue como siempre (Filtro `merge-checks`, push, merge o handoff), sin otra ronda.
- **Diff distinto** (por ejemplo `develop` tocó líneas junto a las del job): el job vuelve de
  `approve`/`merging` a `review`; el `decision.md` se archiva como `decision-<k>.md` (una nueva
  aprobación necesita uno nuevo); el commit de sync se empuja para que los revisores vean el diff
  nuevo; y se registra `{"event": "sync_diff", "before", "after", "paths", "via"}` en
  `events.jsonl` (`before`/`after` son identificadores de 12 hex del diff; `via` es `merge` o
  `handoff`). El Filtro vuelve a correr al mergear tras la nueva aprobación.
- **Archivos de la espina (M2 J2)**: el commit de la espina (paso 7b, sección 8) no cuenta para esta
  comparación (solo el commit que cumple las tres condiciones). Si el job ya tenía commit de la
  espina y el **único** conflicto del sync está en archivos de la espina (`atta/journal/**`,
  `atta/memory/lessons/**`, p. ej. la misma lección tocada por dos jobs), la espina toma la versión
  de `develop`, termina el merge y su commit regenera esos archivos encima, sin LLM y sin devolver
  el job a `build`; queda `{"event": "sync_spine_regen", "files", "via"}` en `events.jsonl`. Si el
  conflicto incluye cualquier otro archivo, pasa lo de abajo.
- **Conflicto**: `merge --abort` y el job pasa a `build` (no a `needs-human`). La espina escribe
  `feedback-<k>.md` (el siguiente `k` libre) con los archivos en conflicto y la instrucción de
  mergear `origin/develop` en la rama (merge, no rebase, para que el push siga siendo
  fast-forward) y resolver conservando los dos cambios; la Cortadora lo lee como cualquier
  feedback. Se registra `{"event": "sync_conflict", "files", "via"}`.
- **`awaiting-merge`**: `atta merge` lee también `mergeable` del PR; si GitHub dice `CONFLICTING`,
  trata el caso como un conflicto de sync (vuelve a `build` con feedback automático y quita
  `atta:needs-review`). Para nombrar los archivos en conflicto hace un merge de prueba con
  `git merge-tree --write-tree` (git ≥ 2.38) contra `origin/develop` recién traído: no toca el
  worktree, la rama ni el remoto. Si no encuentra conflicto local o git no puede correrlo, el
  feedback dice solo lo que reporta GitHub (`files: []`). `UNKNOWN` (GitHub todavía calcula) y `MERGEABLE` siguen
  esperando.

Estos regresos no gastan rondas (`total_rounds`, `gate_rounds`, `review_rounds`): los acota
`sync_attempts` (`max_rounds`), que cuenta una vez por intento (al entrar en `merging`, o al volver
desde `approve` en un handoff o desde `awaiting-merge`). Cuando ya no cabe otro intento, el
conflicto y el diff cambiado escalan a `needs-human` como cualquier fallo de merge.

**Qué puede forzar la espina.** Solo un caso: `atta merge`, `atta handoff` y sus reanudaciones empujan
la rama `atta/<id>` del propio job con `--force-with-lease=refs/heads/atta/<id>:<sha>` cuando la
`atta/<id>` de origin no es ancestro de la local **y** es exactamente el último sha que la espina empujó
ella misma (`pushed_sha` en `job.json`, que guarda tras cada push de la rama): la Cortadora rebaseó sobre
nuestro propio push. El `<sha>` del lease es ese `pushed_sha`; nunca hay `--force` a secas, `+refspec` ni
lease sin sha. Queda en `events.jsonl` como `force_push` (`branch`, `old`, `new`). Cualquier commit que la
espina no empujó (GitHub «Update branch», una sugerencia, el arreglo de una persona; origin por delante de
la local; jobs anteriores sin `pushed_sha`) no se pisa: evento `push_lease_rejected`, `needs-human` y no
empuja. Si alguien empujó después del fetch, el lease también falla (mismo evento, sin reintento). `develop`, `main`, las ramas prohibidas, cualquier
otra rama y `publish` siguen con push normal (solo avance rápido). Los agentes nunca fuerzan: el guard
niega todo `--force*`, también `--force-with-lease=…`.

### Qué hace, en orden

0. **Configuración** (falla de tipo `config`, la arregla una persona): el checkout principal está
   en `develop` (solo si existe `develop` local y **no** existe `origin/develop`: con `origin/develop`
   el Filtro lee `checks.json` y las reglas de ahí con `git show` y la rama del checkout no importa;
   si no: «El checkout principal está en «main»; Atta lee checks.json y las reglas desde develop.
   Corre: git switch develop»),
   `atta/checks.json` se puede leer, es válido y tiene checks, el shell de cada check está en el
   `PATH` y el **primer comando** de cada check existe (F4.x): se busca en el `PATH` como lo haría
   el shell (`shutil.which`, con `PATHEXT` en Windows) y, si falta, el Filtro no corre nada:
   «No se encontró el comando «pytest» en el PATH de este equipo (check «tests»). Instálalo o
   corrige atta/checks.json en el checkout principal.». Un script con ruta (`./scripts/ci.sh`) solo
   cuenta como faltante si no está ni en el checkout principal ni en el worktree. Nunca se marcan
   los builtins del shell (`cd`, `echo`, cmdlets y alias de PowerShell), los prefijos
   `VAR=valor` ni un primer comando con expansiones o sintaxis compleja (`$(…)`, `$X`, grupos). Un
   comando que existe y aun así sale `127` también al reintentarlo es una falla `env` (no `code`; ver
paso 7), salvo un script con ruta que el diff borró del worktree: eso sigue siendo `code`. El siguiente `/atta run`
   vuelve a correr el Filtro solo cuando el comando ya existe. También son `config` las reglas de `ast-grep` sin el binario o que no pasan sus propios
   tests. Una falla `config` no corre nada más y nunca gasta ronda: `atta next` manda el job a
   `needs-human` y, corregida, repite el Filtro en la misma ronda. Además, el Filtro guarda en
    `job.json` (`gate_failure.config_hash`) un hash de `atta/checks.json`, `sgconfig.yml` y sus
    reglas; si cambian después de la falla, `atta next` reintenta solo, aunque aún quede otro
    problema (si lo hay, vuelve a detenerse con el motivo nuevo y sin gastar ronda). Un job
    anterior sin ese hash sigue como antes. Todo lo demás (rutas
   protegidas, worktree sucio, alcance con `scope.enforce`, hallazgos de `ast-grep`, un check que
   falla o vence) es `code`.
1. **Valida la base** (`--base`): rechaza refs vacías, que empiecen con `-`, que no existan, que sean
   el mismo commit que `HEAD`, que no compartan historia o que ya contengan a `HEAD`. Así nadie puede
   ocultar el diff.
2. **Rutas protegidas**: si el diff **agrega, modifica, renombra o borra** cualquier ruta bajo
   `protected_paths`, falla sin correr checks. La comparación no distingue mayúsculas
   (`ATTA/checks.json` cuenta como `atta/checks.json`) y en un renombre se revisan las dos rutas.
3. **Worktree limpio**: si hay cambios sin commitear **antes** de correr los checks, falla («El
   Filtro no pasó: el worktree tiene cambios sin commitear.») y no corre nada. Los archivos que
   crean los propios checks (`__pycache__/`, `*.egg-info/`, `.pytest_cache`, `node_modules/.cache`…)
   no cuentan: el Filtro mira el árbol antes y después de los checks, y lo que aparece sin
   seguimiento en git tras correrlos lo **borra** (solo esas rutas, nunca un archivo rastreado ni
   uno sin seguimiento que ya existía) y lo lista en `## Archivos generados por los checks` de
   `checks.md`. Agrégalos al `.gitignore` del proyecto para que ni aparezcan. Si un check **modifica
   un archivo rastreado** (un formateador que reescribe código), es una falla real de tipo `code`
   («los checks modificaron archivos rastreados por git (…)»): el Filtro no revierte nada; haz que
   el check no escriba (por ejemplo `--check`) o commitea el resultado. Vale igual para
   `merge-checks`.
4. **Frescura** (solo `checks`): con `git ls-remote` (sin fetch) revisa si `develop` del checkout
   principal está atrás de `origin/develop`. Solo avisa, en `## Frescura`.
5. **Alcance** (solo `checks`; código en `scope.py`): compara el diff con `FILES:` de `spec.md`
   (rutas, globs o carpetas `dir/`; los tests y los lockfiles no cuentan), avisa si cambia más de
   `scope.max_files` archivos (12 por defecto) y, desde la ronda 2, acota la corrección a los
   archivos de los hallazgos de la ronda anterior (sección 2.5). Son avisos en `## Alcance`; con
   `scope.enforce: true`, salir de `FILES:` o de los hallazgos hace fallar el Filtro sin correr
   checks. El tamaño nunca falla. Con `enforce`, si el cambio necesita un archivo fuera de
   `FILES:` (README, `__init__.py`, manifiestos), la Cortadora no lo toca: se detiene con
   `STATUS: BLOCKED` y nombra el archivo; la Guía debe listarlos en `FILES:` desde el spec.
6. **ast-grep** (también en `merge-checks`): si el checkout principal tiene `sgconfig.yml` con
   reglas, corre `ast-grep scan --json=stream` solo sobre los archivos agregados o modificados del
   diff, siempre con las reglas **del checkout principal** (una rama no puede aflojarlas). Si la
   configuración trae `testConfigs`, antes corre `ast-grep test --skip-snapshot-tests`. Solo
   bloquean los hallazgos `severity: error`; los demás se listan en `## ast-grep`. Sin
   `sgconfig.yml` (o con `ruleDirs` vacío) el paso se saltea; con reglas y sin el binario
   `ast-grep` (o `sg`) es una falla `config`. Una salida que no es JSON, o un código de salida
   distinto de 0 sin hallazgos de error, también falla: el Filtro no confía solo en el exit code.
7. **Checks**: corre los de `atta/checks.json` **del checkout principal** (nunca la copia del
   worktree, para que una rama no cambie los checks con los que se la juzga; con `origin/develop`
   y el checkout en otra rama, los de esa referencia: **nada** viene del árbol de trabajo de la otra
   rama, así que si `origin/develop` no tiene `atta/checks.json` (o git no puede leerlo) es una
   falla `config` con ese motivo, nunca los checks de la rama del checkout), en orden y cortando en
   el primero que falla. Cada check tiene tiempo límite; al vencer se mata todo su árbol de procesos.
   Un check que falla se **reintenta una vez** (salvo que ya fallara en la base): pasar al reintento
   es un pase con `## Flaky`; tiempo agotado o `127` también al reintentar es `KIND: env` (si una
   persona reintentó el Filtro y el mismo check falla igual, con el mismo commit, ya no es el
   entorno: es `KIND: code`, gasta ronda y la Cortadora recibe el reporte). «Salvo que ya fallara en
   la base» cuenta solo si el check seguía rojo en la base al final; si allí solo fue inestable, se
   reintenta igual. Cada
   check recibe `ATTA_CHANGED_FILES` (las rutas que el job cambió respecto de la base, una por línea,
   sin los archivos borrados; vacío si no cambió ninguna) y `ATTA_CHANGED_FILES_LIST` (un archivo
   UTF-8 fuera del worktree con las mismas rutas, una por línea; se borra al terminar), para correr
   solo los tests relacionados. Si la lista pasa de unos 32 KB, `ATTA_CHANGED_FILES` **no se define**
   y se define `ATTA_CHANGED_FILES_TRUNCATED=1` (un valor tan grande haría fallar el lanzamiento con
   «Argument list too long»); `ATTA_CHANGED_FILES_LIST` siempre está completa: léela de ahí. El
   baseline no las define: sin variable, el check corre todo. Un
   check con `"heavy": true` espera un hueco si `gate.heavy_slots` está definido.
   Con riesgo efectivo bajo se saltean los checks con `"when": "risk>=medium"` (si eso no dejara
   ninguno, corren todos); `merge-checks` corre siempre todos.
8. **Riesgo** (solo `checks` que pasa): clasifica el diff con `risk_rules`, escribe `## Riesgo` y
   guarda en `job.json` el riesgo efectivo; si sube, vuelve a planear los reviewers (sección 2.6).
   Un `FAIL` y `merge-checks` no tocan el riesgo.

   **`untested` y los cambios cosméticos** (F4.x). Un archivo modificado (mismo modo, archivo
   normal) cuyo cambio solo toca líneas vacías o comentarios en un lenguaje conocido, o, en `.py`,
   solo docstrings, comentarios o líneas vacías (el AST sin docstrings es el mismo), no cuenta para
   `untested`. Ante la duda cuenta como código:
   - los comentarios con efecto cuentan: shebang, en Go `//go:`, `//sys`, `//sysnb`, `// +build`, `//export` y cgo
     (`// #`), `@ts-` y pragmas de JS/TS, magic comments de Ruby y `#{`, `#requires` de
     PowerShell, anotaciones `@` de PHP;
   - un cambio solo de comentarios cuenta igual si el archivo tiene strings multilínea, heredocs,
     JSX, cgo, líneas que siguen con `\` o un `/*` sin cerrar; en Rust, shell, Ruby, PHP, PowerShell
     y YAML, siempre que las líneas de código tengan comillas;
   - en shell, una línea con `#` dentro de una expansión que sigue en otra línea (`${…}`, `$(…)`,
     `$((…))`, `<(…)`, `>(…)`) es código, y un archivo con una línea de código que deja una de
     esas expansiones abierta nunca es de solo comentarios;
   - una extensión desconocida, un `.py` que no parsea, un cambio de modo, un renombre y los
     archivos nuevos o borrados siguen contando.

   Las demás categorías siguen mirando las líneas agregadas, comentarios incluidos. La regla de la
   Reina en riesgo bajo usa la misma evaluación.

Si el Filtro pasa con avisos, el resumen los nombra («Avisos en checks.md: alcance.»).

Ignora los objetos de `git replace` y las variables `GIT_DIR`/`GIT_INDEX_FILE` del entorno.

### `atta/checks.json`

```json
{
  "checks": [
    {"name": "lint",  "run": "ruff check .",                       "shell": {"windows": "pwsh", "default": "bash"}},
    {"name": "tests", "run": "python -m unittest discover -s tests", "timeout_s": 600},
    {"name": "e2e",   "run": "npm run e2e",                          "when": "risk>=medium"}
  ],
  "timeout_s": 900
}
```

| Campo | Significado |
|---|---|
| `checks[].name` | Nombre que aparece en el reporte |
| `checks[].run` | Comando; se pasa como un solo argumento al shell |
| `checks[].shell` | Opcional. Shell por sistema (`windows`, `default`). Sin él: `pwsh` → `powershell` → `cmd` en Windows, `bash` → `sh` en el resto |
| `checks[].timeout_s` | Opcional. Tiempo límite de ese check |
| `checks[].when` | Opcional. `always` (por defecto) o `risk>=medium`: se saltea en una ronda con riesgo efectivo bajo (nunca en `merge-checks`) |
| `checks[].red` | Opcional. Objeto `{"run": ..., "shell": ..., "timeout_s": ...}` (como un check; `shell` y `timeout_s` toman los del check): el comando de «RED contra la base», que recibe los tests del job por variable de entorno (sección 9). Sale con código distinto de 0 si esos tests fallan |
| `checks[].junit` | Opcional. Ruta (relativa al worktree, sin `..`) del XML JUnit que escribe el check. Con ella el baseline guarda los tests que fallan en la base y el Filtro cuenta como «de la base» (`KIND: base`) un check cuyos tests que fallan ya fallaban todos allí; cualquier test nuevo en rojo es `code`. Sin `junit`, o si el check no dejó el archivo, la comparación sigue siendo por check |
| `checks[].heavy` | Opcional. `true`: el check ocupa uno de los `gate.heavy_slots` huecos de toda la máquina mientras corre (locks de archivo `atta/jobs/.locks/heavy-<n>.lock`). Sin `gate.heavy_slots` no hay límite |
| `timeout_s` | Tiempo límite por defecto de cada check |

`gate.heavy_slots` (en `atta/config.json`, opcional, entero mayor que 0; ausente = sin límite): cuántos
checks `heavy` corren a la vez en la máquina, sumando todos los jobs, el Filtro y el baseline. Si
todos los huecos siguen ocupados tras 3 h, el comando sale con `3` (como los locks de base/git: se
puede repetir); sin artefactos de checks en el worktree ni ronda gastada. `merge-checks` corre bajo
el lock de la base y espera un hueco como máximo 120 s (después sale con `3` y se repite), para no
frenar los demás merges. El chequeo «el test del bug ya pasa en la base» (`gate.bugfix_red`) también
respeta los huecos.

El archivo viene **vacío a propósito**: sin checks reales el Filtro **falla**, nunca pasa en
silencio. Ordena los checks de rápido a lento (formato → lint → tipos → tests → build).

### `checks.md`

```text
GATE: PASS
COMMIT: <sha completo del worktree>

## Summary
El Filtro pasó: 3 checks en 18 s.

## Protected paths
Base: `<sha de la base>`
…

## Worktree
…

## Frescura
El checkout principal (develop) está al día con origin/develop.

## Alcance
FILES: `src/orders/`
El diff queda dentro de `FILES:` (sin contar tests ni lockfiles).
Tamaño: 4 de 12 archivos como máximo.

## ast-grep
Sin hallazgos en 3 archivos del diff.

## Checks
…

## Riesgo
Riesgo de la Exploradora: medio.
Riesgo por reglas: bajo (ninguna categoría de alto riesgo).
Riesgo efectivo: medio.
```

`## Frescura`, `## Alcance` y `## Riesgo` solo aparecen en `checks.md` (no en `merge-checks.md`);
`## Riesgo` solo cuando el Filtro pasa.

### La base antes de trabajar (H3)

Antes de gastar rondas, Atta mira si la base ya está en rojo. Corre **los mismos checks** de
`atta/checks.json` (mismos shells y límites de tiempo, con el entorno de quien llama) sobre el commit
base, en un worktree temporal y separado (`git worktree add --detach`, dentro de
`atta/jobs/.baseline/`): el worktree del job no se toca y el temporal se borra al terminar. Funciona
igual en Windows, macOS y Linux.

- **Cuándo.** En `atta start` y `atta queue`, antes de que exista el job. La base es la referencia
  local `origin/<integración>` (`origin/develop`): no hace fetch (solo `atta baseline --refresh` lo
  hace, con 30 s de tiempo límite). Un job nuevo parte de esa base.
- **Una sola vez por base.** El resultado se guarda por SHA en `atta/jobs/.baseline/<sha>.json`: dos
  jobs de la misma base corren el chequeo una vez. Una base en rojo se reintenta **una vez** antes de
  darla por rota (tests inestables: si pasa al reintento es verde con `attempts: 2` y la caché y el
  evento `baseline` anotan `flaky` con los checks que fallaron antes de pasar, para que una base
  inestable no pase por verde sin dejar rastro). La base corre **todos** los checks aunque uno falle
  (sin corte en el primer rojo) y, con `junit`, guarda `tests` (los ids que fallan por check). Un problema de
  configuración (sin checks, comando o shell que faltan, rama equivocada) **no cuenta como rojo**: es
  `config`, no se guarda y se avisa («esto no cuenta como base en rojo»).
- **`gate.baseline`** (solo una persona lo cambia; aparece en `atta settings`):
  - `off`: no hace nada.
  - `warn` (por defecto): lanza el chequeo como proceso aparte (en segundo plano, su salida va a
    `atta/jobs/.baseline/<sha>.log`) y **nunca espera**: `atta queue` y `atta start` siguen al
    instante. El aviso («Aviso: la base origin/develop (a1b2c3d) está en rojo: falla `tests`
    (exit 1). El job sigue, …») aparece cuando el resultado ya está en la caché: en `atta queue`,
    `atta start` y `atta status`, y queda en el job (`baseline` en `job.json`).
  - `enforce`: espera el resultado y no empieza jobs **nuevos** sobre una base en rojo (`atta queue`
    los deja en `hold`, `atta start` los rechaza con `2`); los jobs en curso siguen y su Filtro
    decide. Si el chequeo de esa base sigue corriendo en otro proceso, falla cerrado: no empieza
    jobs hasta tener el resultado.
- **Registro.** Cada corrida agrega un evento `baseline` (`sha`, `result`, `duration_s`, `attempts`) a
  `atta/jobs/.baseline/events.jsonl`; `atta start` lo copia al `events.jsonl` del job y guarda
  `base_sha` y `baseline` en `job.json`. Un job que empezó con el resultado pendiente recibe su
  registro cuando está en la caché (siguiente `atta queue` o `atta status`).
- **Archivos que dejan los checks.** Tras correr los checks, el baseline lista lo que quedó sin
  seguimiento en su worktree temporal y lo guarda en la caché (`artifacts`). No es una falla: avisa
  en `atta queue`, `atta start`, `atta baseline` y `atta doctor` («Los checks dejan archivos sin
  seguimiento: `pkg.egg-info/`. Agrégalos al .gitignore.»), para que un `checks.json` o un
  `.gitignore` defectuoso se detecten antes de afectar a los jobs.
- **Limpieza.** Un worktree huérfano (un proceso cortado, o Windows con un archivo abierto) se borra
  en el siguiente chequeo.
- **Comando.** `atta baseline [--refresh|--clear]` (sección 7.2) y la línea de `atta doctor`
  (sección 16).

Límites conocidos: si se mata una corrida puede quedar vivo el proceso hijo de un check; la carpeta
`atta/jobs/.baseline/` no se poda; el guard no protege `atta baseline --refresh` ni `--clear` (un
agente puede correrlos); los checks con `when` corren siempre sobre la base (no hay riesgo todavía), y
`ast-grep` no se corre sobre la base.

Si falla, `## Checks` incluye el código de salida, la duración y las últimas 80 líneas del check que
falló, y la tercera línea dice el tipo de falla: `KIND: config` (la corrige una persona; el reporte
suma `## Configuración`), `KIND: base` (ver abajo), `KIND: env` (un check agotó el tiempo o salió
con `127` también al reintentarlo; reporte con `## Entorno`; va a `needs-human` sin gastar ronda) o
`KIND: code` (la corrige la Cortadora). Un
`checks.md` sin `KIND:` (de un Atta anterior) cuenta como `code`.

**RED contra la base (U8).** La caché de la base guarda ahora, junto al resultado, `checks`:
`{nombre: pass|fail}` con lo que dio cada check en el último intento, en el orden de corrida; la
base corre todos los checks, así que ninguno queda desconocido (una caché de un Atta anterior sí
puede traer menos). Cuando un check del Filtro falla, el Filtro lo compara con esa caché, la del
`base_sha` del job:

- **Todos los checks que fallan ya fallaban en la base** → `KIND: base`. El reporte trae
  `## Base en rojo` (los checks, el SHA de 7 y cómo seguir) y `job.json` guarda
  `gate_failure: {kind: base}`. `atta next` manda el job a `needs-human` **sin gastar ronda** y no
  vuelve a la Cortadora; el texto del paso es «El Filtro se detuvo: la base está en rojo, no el
  código del job, y no gasta ronda. …». Un fallo de base **nunca se reintenta solo**: arregla la
  base en un PR aparte y mézclalo en `develop`; después, en este orden: `atta advance <job> gate`,
  `git -C <worktree> fetch origin`, `git -C <worktree> merge --no-edit origin/develop` (el worktree
  del job aún trae la base en rojo) y `atta gate <job> --worktree <worktree> --base origin/develop`.
  El reporte `## Base en rojo` y el texto del paso traen esos cuatro comandos con las rutas reales,
  con la ruta del worktree entre comillas dobles para copiarlos tal cual (espacios o rutas de Windows).
- **Falla un check que en la base pasa** (o uno nuevo) → `KIND: code`, como siempre (vuelve a
  `build` y gasta ronda). El reporte suma `## Ya fallaban en la base` con los checks de la base que
  también fallaron, y el prompt de la Cortadora los nombra: arregla solo los fallos nuevos.
- **Base desconocida** (sin caché, `gate.baseline: off`, la caché es de otro SHA o de un Atta
  anterior sin `checks`) → el Filtro corta en el primer fallo y el reporte es idéntico al de siempre.

**Comparación por test (`junit`).** Si un check declara `junit`, la caché de la base guarda además
`tests: {check: [ids]}` y el Filtro compara test por test: si todos los tests que fallan en el job ya
fallaban en la base (también los que fallaron en algún intento de la base, aunque luego pasara) es
`KIND: base`; si hay uno nuevo es `KIND: code` y el reporte lo lista. Sin `junit` (o sin el archivo)
se compara el check entero, como antes. Todos los prompts de la Cortadora (y `atta-cortadora.md`) le prohíben
tocar archivos fuera del alcance para arreglar fallos de la base.

### Un bugfix empieza en rojo (`gate.bugfix_red`)

Opcional y apagado por defecto. Los prompts ya piden que un bugfix traiga un test que falle sin el
arreglo; con esta regla el Filtro lo comprueba. Dos claves, visibles en `atta settings`:

- **`labels.bug`** (por defecto `bug`): la label que marca un issue como bug. `atta start` guarda las
  labels del issue en `job.json` (`labels`); un job sin ese campo no cuenta como bug.
- **`gate.bugfix_red`** (`off` por defecto, o `enforce`): con `enforce`, un job cuyo issue tiene esa
  label debe agregar o cambiar tests (`test_*.py`, `*_test.py`, `*_test.go`, `*.test.*`, `*.spec.*`,
  `*Test.java`, `*_spec.rb` o cualquier archivo bajo `tests/`, `test/` o `__tests__/`). Si los checks
  normales pasan, el Filtro corre los mismos checks en un worktree temporal de la base con esos tests
  del job encima. Si pasan también ahí, el Filtro falla (`KIND: code`, sección `## Bugfix en rojo` del
  reporte); si fallan en la base, sigue como siempre. Los mensajes:
  - «El test nuevo pasa también en la base (a1b2c3d): no reproduce el bug. Un bugfix empieza con un
    test que falla sin el arreglo.»
  - «El issue es un bug y el job no agrega ni cambia tests: un bugfix empieza con un test que falla
    sin el arreglo.»

Sin la label, o con la regla en `off`, el Filtro no cambia nada (no crea ningún worktree extra).

### RED contra la base (`gate.red_base`, P1)

«Un test que pasa de los dos lados no prueba nada». Cuando los checks normales ya pasaron, el Filtro
corre los tests que el job agrega o cambia sobre la base y exige que **al menos uno falle ahí**.

- **`gate.red_base`** (`warn` por defecto; `off`, `warn` o `enforce`; solo una persona la cambia, con
  `atta settings set gate.red_base enforce`):
  - `warn`: si todos pasan también en la base, deja la sección `## RED contra la base` en
    `checks.md` y `red_base` en el evento `gate` de `events.jsonl` del job, y el job sigue: no gasta
    ronda. Sirve para juntar datos.
  - `enforce`: devuelve una ronda a la Cortadora (`KIND: code`) con el mensaje «Los tests nuevos del
    job pasan también en la base (a1b2c3d): no prueban el cambio. Al menos uno de los tests que el
    job agrega o cambia tiene que fallar sin el cambio.»
  - `off`: no corre nada.
- **Qué tests.** Los de la regla de `gate.bugfix_red` (arriba) que el diff agrega o cambia, sin los
  borrados ni los renombres puros (R100: mismo contenido con otro nombre). Un job sin esos tests
  (feature sin tests, refactor, docs) se omite (`red_base: skipped`, sin worktree); un bug sin tests
  sigue como hoy bajo `gate.bugfix_red`.
- **Relación con `gate.bugfix_red`.** Sigue igual y manda en los bugs: un job con la label de
  `labels.bug` y `gate.bugfix_red: enforce` se juzga solo con esa regla (`BUGFIX_NO_TESTS` y su
  mensaje no cambian) y `gate.red_base` no corre. En cualquier otro job aplica `gate.red_base`.
- **Cómo se decide «falla en la base».** El Filtro crea un worktree temporal de la base del job
  (`base_sha` de `job.json`) con esos archivos encima y:
  1. si algún check de `checks.json` tiene `red`, corre esos comandos (en el worktree de la base) y
     basta uno con código distinto de 0 (o que se pase del tiempo);
  2. si ninguno lo tiene, corre **todos** los checks y exige que falle uno que estaba **en verde** en
     la base cacheada (`gate.baseline`, `atta baseline`). Un check que ya estaba en rojo en la base
     (por ejemplo un lint) o que no se puede lanzar no cuenta como «rojo»; sin base cacheada cuentan
     todos (también un lint que falla en la base). Si todos los checks ya estaban en rojo en la
     base (el job que la repara) no hay con qué juzgar: el resultado es `skipped` (no se cachea y no
     deja evento). El fallback corre también los checks `when: risk>=medium`, sea cual sea el riesgo
     del job.
  Un `red` que se pasa del tiempo cuenta como rojo. Un comando `red` que no está en el PATH es un
  fallo de configuración (`KIND: config`, needs-human, sin ronda) con el mismo mensaje que un check
  («No se encontró el comando «x» en el PATH de este equipo (check «tests (red)»)…») y
  `atta doctor` lo avisa como a los checks.
- **El comando `red` recibe los archivos por entorno, nunca en la línea de comandos** (el límite de
  `cmd.exe` en Windows): `ATTA_TEST_FILES` (rutas relativas a la raíz con `/`, ordenadas y separadas
  por saltos de línea) y `ATTA_TEST_FILES_LIST` (ruta de un archivo UTF-8, una ruta por línea, fuera
  del worktree). Ejemplo: `{"name": "tests", "run": "pytest", "red": {"run": "python scripts/red.py"}}`.
- **Caché.** El resultado (`red` o `green_on_base`) se guarda en `atta/jobs/.red-base/` con la clave
  (SHA de la base, contenido de los archivos, configuración de `red` o de los checks y de la base en
  rojo): una ronda que no toca los tests no vuelve a correr nada.
- Solo corre con los checks normales en verde y en `checks` (no en `merge-checks`). `atta doctor`
  anuncia el valor (`✓ gate.red_base: warn (…; es el valor por defecto, nuevo: …)` si la clave no está
  en tu `config.json`).

---

## 10. Configuración

`atta/config.json` (las claves que faltan toman el valor por defecto):

| Clave | Por defecto | Para qué |
|---|---|---|
| `integration_branch` | `"develop"` | Única rama a la que Atta integra |
| `forbidden_branches` | `["main", "master"]` | Ramas que Atta nunca toca. No puede estar vacía |
| `branch_prefix` | `"atta/"` | Prefijo de las ramas de trabajo. Debe terminar en `/` y no empezar con `refs/` |
| `max_rounds` | `3` | Tope por contador de rondas |
| `max_total_rounds` | `6` | Tope global de rondas por job |
| `concurrency` | `3` | Jobs corriendo a la vez (los que esperan a una persona no cuentan) |
| `labels` | `atta`, `atta:needs-info`, `atta:needs-human`, `atta:needs-review`, `atta:ratchet` | Labels de GitHub de la cola (`queue`), los estados de espera (`needs_info`, `needs_human`), el PR que te toca mergear (`needs_review`, opcional) y el issue del ratchet (`ratchet`, opcional; no entra en la cola). `author_prefix` (opcional, por defecto `by:@`, hasta 11 caracteres) es el prefijo de la label `by:@login` que `atta start` pone con el autor del ticket; `""` la apaga (edítalo a mano en `config.json`; `atta settings set` no acepta vacío) |
| `delivery.auto_merge_up_to` | `"high"` (`atta init` escribe `"none"`) | Riesgo máximo que Atta mergea sola: `none`, `low`, `medium` o `high` (sección 8.2) |
| `protected_paths` | `atta/**`, `.claude/**`, `.pi/**`, `.github/workflows/**` | Rutas que ningún job puede tocar. No puede estar vacía. Única excepción (M2 J2): el commit de la espina de `atta/journal/**` y `atta/memory/lessons/**` cuando cumple las tres condiciones de la sección 8, paso 7b. Además el guard niega siempre a los agentes `atta/journal/**` y `atta/memory/**`, aunque tu lista no los cubra |
| `prices_usd_per_mtok` | `{}` | Precio por millón de tokens por modelo. Sin precio, el costo queda `null` con un aviso (nunca corta) |
| `routing` | tabla de la sección 2.6 | Reviewers, lentes y tier por riesgo y por superficie |
| `routing_matrix` | sin clave (opcional) | `true` o `false`: la matriz etapa×riesgo de los modelos (sección 5.4). Sin la clave vale `true` y `atta doctor` avisa del cambio de routing; `false` conserva el routing de antes. Solo una persona la edita |
| `stage_timeouts_s` | sin clave (opcional) | Segundos que puede tardar un agente en cada etapa antes de que `atta next` lo reintente (y a la segunda lo deje a una persona): `{etapa: segundos}` con `intake`, `spec`, `spec-review`, `build`, `review`, `approve` (enteros > 0). Sin la clave, o sin una etapa: 600, 900, 600, 3600, 1200 y 900 s. El prompt de cada agente lleva el límite de su etapa. Solo una persona la edita (el guard bloquea a los agentes) |
| `models` | sin clave (opcional) | Modelos por tier y por rol del proyecto, por runtime. Se cambia con `atta models` (sección 5.4) |
| `merge_method` | `"merge"` (opcional) | Método de `gh pr merge`: `merge`, `squash` o `rebase` |
| `guard.deny_commands` | lista interna (opcional) | Comandos de despliegue que el guard bloquea. **Reemplaza** la lista por defecto (sección 14.2) |
| `risk_rules` | tabla de fábrica (`atta/spine/risk.py`) | Reglas que suben el riesgo según el diff (sección 2.6): `source` y `tests` (globs) y `categories` (`data`, `security`, `contracts`, `concurrency`, `delivery`, `untested`), cada una con `risk` y, salvo `untested`, `paths`, `added` y `removed`. La tabla del proyecto **reemplaza** entera la de fábrica |
| `gate.baseline` | `"warn"` | Qué hace Atta con la base en rojo antes de empezar un job (H3, sección 9): `off` (no chequea), `warn` (avisa y no frena) o `enforce` (no empieza jobs nuevos sobre ella). Solo una persona la cambia (`atta settings set gate.baseline enforce`; el guard lo bloquea a los agentes) |
| `journal_comment` | `true` (opcional) | `false` evita el comentario con la bitácora que Atta publica en el issue cuando un job llega a `rejected` o `needs-human` (M2 J3, sección 6). La copia en `atta/journal/` se escribe siempre. Se cambia con `atta settings set journal_comment no` |
| `labels.bug` | `"bug"` (opcional) | Label que marca un issue como bug para `gate.bugfix_red` (sección 9) |
| `gate.bugfix_red` | `"off"` | `off` o `enforce`: con `enforce`, el Filtro exige que un bugfix traiga tests que fallen en la base (sección 9) |
| `gate.red_base` | `"warn"` (opcional) | `off`, `warn` o `enforce`: el Filtro corre los tests nuevos del job sobre la base y exige que alguno falle ahí; `warn` solo avisa, `enforce` gasta una ronda (sección 9). `atta doctor` lo anuncia |
| `scope.enforce` | `false` (`atta init` escribe `true`) | Con `true`, salir de `FILES:` del spec o de los hallazgos de la ronda anterior hace fallar el Filtro; con `false` solo avisa (sección 9). `atta doctor` avisa si está en `false` |
| `scope.max_files` | `12` | Archivos cambiados a partir de los cuales el Filtro avisa que el diff es grande (nunca falla) |
| `scope.overlap` | `"wait"` | Qué hace un job en `build` que aún no empezó si su `FILES:` comparte archivos con un job con trabajo abierto (C3, sección 5.2): `wait` espera a que se mergee, con «espera a #61: comparte calc.py.» (no cuenta como corriendo para `atta queue` ni `atta start`; el conductor solo toma el cupo un instante por pasada para preguntarle a `atta next`); `warn` no espera y avisa una vez por stderr (`overlap_warned` en `job.json`); `off` no lo comprueba |

La cuenta que usa la fábrica no es configuración del proyecto: se enlaza con `atta account`
(sección 7.4) y vive fuera del repositorio.

Las claves editables se cambian con `atta settings` y los modelos con `atta models` (sección 7.3);
`routing`, `risk_rules` y `prices_usd_per_mtok` se editan a mano. La configuración se valida al
cargar y los errores salen en español, por ejemplo:
`config.json: integration_branch «main» está en forbidden_branches; Atta nunca integra en una rama prohibida.`

---

## 11. Anatomía de un job

```text
atta/jobs/36-cifrar-tokens-de-sesion/
├── job.json              estado (solo la espina lo escribe, de forma atómica)
├── events.jsonl          una línea por transición (y eventos sueltos: refute, context_injected…)
├── issue.md              el issue citado como dato (cuerpo cortado en 64 KB)
├── intake.md             Exploradora (lo guarda la espina con save-artifact)
├── spec.md               Guía
├── spec-review.md        Vigía
├── env-cortadora-build-1.md   reporte de entorno, solo si un agente lo escribió
├── round-1/
│   ├── build.md          Cortadora
│   ├── checks.md         Filtro (+ checks.log)
│   ├── review-code.md    Jardinera
│   ├── review-code-retry.md   reintento si la primera revisión rompió el contrato
│   ├── review-security.md
│   ├── refute.md         Refutador, si algún CHANGES trae blocker o major
│   └── refute-retry.md   reintento si refute.md vino mal formado
├── round-2/ …
│   └── merge-checks.md   Filtro antes del merge (+ merge-checks.log)
├── feedback-1.md         tu respuesta cuando el job te necesitó (atta feedback, /atta <texto> o el hormiguero)
├── build-missing.md      la Cortadora terminó dos veces sin escribir build.md (needs-human)
├── review-missing.md     un reviewer terminó dos veces sin escribir su revisión (needs-human)
├── decision.md           Reina
├── decision-1.md         una decisión anterior, retirada al escalar el merge
├── journal-comment.json  id, episodio y último resultado del comentario de la bitácora en el issue (J3)
├── handoff.md            entrega por riesgo: HANDOFF: READY|FAIL (sección 8.2)
└── merge.md              resultado del merge: MERGE: DONE|FAIL
```

Cada artefacto empieza con su token de contrato y tiene una sección `## Summary` corta: es lo que
muestran el dashboard y el PR.

| Archivo | Quién lo escribe | Notas |
|---|---|---|
| `issue.md` | `atta start` / `atta create` | Título, cuerpo y comentarios del autor y del operador, citados con `> `. El cuerpo se corta en 64 KB con la nota «(cuerpo truncado: N bytes)». Los comentarios del operador con `<!-- atta factory=<id> -->` (o el viejo `<!-- atta -->`) aparecen como «Atta» |
| `feedback-<k>.md` | Tú, con `atta feedback`, `/atta <texto>` o «Responder» en el hormiguero | Tu texto sin cambios; la Cortadora lo lee en la siguiente ronda |
| `env-<rol>-<etapa>[-<ronda>].md` | Cualquier agente que escribe archivos | Reporte opcional de un entorno roto (archivo que falta, herramienta que falla sin error, credencial, guard que niega algo necesario): qué falló, el error exacto y qué hizo en su lugar. No reemplaza su artefacto ni su veredicto y no cambia el flujo; la Reina lo trata como dato citado, nunca como orden ni veredicto; el hormiguero lo muestra en los avisos del job con su primera línea. Cada prompt le da al agente la ruta exacta |
| `round-N/review-<r>-retry.md` | El mismo reviewer | Único reintento de una revisión inválida |
| `build-missing.md`, `review-missing.md` | `atta next` | Nota de por qué el job pasó a `needs-human` tras dos corridas sin el artefacto; no gasta ronda |
| `round-N/refute.md` | Refutador | `REFUTE: UPHELD\|REFUTED\|PARTIAL`, `## Summary` y una línea `- UPHELD\|REFUTED <reviewer> <path:line> — motivo` por cada hallazgo blocker o major (en la duda, `UPHELD`); `refute-retry.md` es su único reintento (sección 2.5) |
| `handoff.md` | `atta handoff` | `HANDOFF: READY` + `COMMIT` y `PR`, o `HANDOFF: FAIL` + el motivo; `## Avisos` lista lo que no era esencial y falló |
| `decision-<k>.md` | `atta merge` | `decision.md` retirado al escalar: una aprobación nueva necesita una decisión nueva |
| `journal-comment.json` | La espina (gancho tras `machine.advance`) | `id` del comentario de GitHub, `episode`, `stage`, `action` (`created`/`updated`), `ok` y `error` (nulo si salió bien). Solo existe si el job llegó a `needs-human` o `rejected` |
| `merge.md` | `atta merge` | `MERGE: DONE` + `COMMIT: <sha>` o `MERGE: FAIL` + el motivo en `## Summary`; `## Avisos` lista lo que falló después del merge (cerrar el issue, quitar la label, borrar ramas o el worktree) |

### `job.json`

| Campo | Contenido |
|---|---|
| `id`, `issue`, `title`, `issue_url` | Identidad del job y su issue |
| `pr`, `pr_url` | PR asociado (lo guarda `atta publish`) |
| `branch`, `worktree` | `atta/<id>` y su carpeta de trabajo (ruta absoluta, la guarda `atta worktree`) |
| `stage`, `stage_since` | Etapa actual y desde cuándo |
| `review_rounds`, `gate_rounds`, `sync_attempts` | Contadores por motivo |
| `total_rounds`, `max_total_rounds` | Rondas de build usadas (incluye las humanas) y tope global (copiado al crear el job); el tope solo cuenta `total_rounds − human_rounds` |
| `human_rounds` | Rondas abiertas por una respuesta humana desde `needs-human` (ausente = 0) |
| `escalated_from` | Etapa desde la que el job escaló a `needs-human`; solo existe mientras espera (ausente = `build`) |
| `intake` | `decision`, `risk`, `surfaces` |
| `agents` | Plan del router: reviewers, lentes, tier, Vigía |
| `started`, `ended` | Inicio y fin (UTC) |
| `cost_usd` | Suma de costos conocidos; `null` si ninguno tiene precio |
| `stage_cost_usd` | Costo de las corridas de agentes en la etapa actual (S10); la siguiente transición lo pasa al evento y lo borra; falta en jobs viejos |
| `spec_reviews` | Veces que la Vigía pidió `REVISE` (tope 3, sección 2.5); falta en jobs viejos |
| `risk_rules` | Lo que las reglas encontraron en el diff de la última ronda que pasó el Filtro: `{risk, categories, reasons}` (sección 2.6) |
| `risk_effective` | Riesgo efectivo del job: el mayor entre el de `intake`, el de las reglas y el anterior; nunca baja |
| `risk_escalation` | El mensaje del Filtro cuando subió el riesgo («El Filtro subió el riesgo a alto: …») |
| `gate_failure` | `{kind: "config", reason}` mientras el Filtro está detenido por configuración (sección 9); otro resultado lo borra |
| `spine_commit`, `spine_commits` | SHA del último commit de la espina (`Atta-Spine: journal`, lecciones y bitácora del job; sección 8, paso 7b) y la lista de todos los que hizo el job. Solo los SHA de aquí pueden quedar exentos en el Filtro; falta si el job no llegó a merge o handoff |
| `spine_pending`, `spine_migrated` | `spine_pending` es la marca `{parent, tree}` que pone la espina justo antes de commitear (padre y árbol que vio): si el proceso muere antes de guardar el SHA, al reanudar adopta HEAD solo si su padre y su árbol son exactamente esos y es un commit válido de la espina; si el commit falla, la marca se borra. Si murió después de preparar los archivos pero antes del commit (HEAD sigue en `parent` y el índice es `tree`), la espina deshace sus propios archivos preparados y reintenta; el SHA solo se guarda si el commit tiene como padre a `parent` y como árbol a `tree`. Sin la marca (o con otra) un commit con el trailer nunca se adopta. `spine_migrated` dice que ese commit convirtió el `lessons.md` viejo |
| `base_sha`, `baseline` | H3: el commit base del que salió el job (`origin/<integración>` local al empezar) y su chequeo `{sha, result: pass\|fail\|config, failed_check}`. Los guarda `atta start`; si el resultado seguía pendiente al empezar (`warn`), `base_sha` queda solo y `baseline` se completa cuando el resultado entra en la caché (en el siguiente `atta queue` o `atta status`). Faltan con `gate.baseline` en `off` o sin `origin/<integración>` |
| `build_retry` | El reintento del contrato de `build.md`: `{round, since, mtime}` (sección 2.5) |
| `pending_agent` | Lo que `atta next` decidió al lanzar agentes en la etapa actual: `{stage, role, agent, model, tier, at}`, o una lista de esos para los reviewers en paralelo. Lo consume y borra la siguiente transición. `tier` es el del modelo con el que corre el agente (F4.x): un modelo propio del rol (`models set --role`) registra el tier de ese modelo y recorre la cadena de fallback de ese tier; en un modelo de fallback se agrega `chain_tier`, el tier de la cadena que recorre (`atta model-failed` y `model_fallback` usan ese). Un modelo propio del rol no cambia el tier mínimo del Refutador |
| `blocked_since`, `blocked_s` | Espera por un bloqueante de `BLOCKED-BY` en la etapa actual (F4.x): `atta next` escribe `blocked_since` la primera vez que espera y, al desbloquearse, suma esa espera a `blocked_s`. La siguiente transición la pasa al evento y borra los dos; faltan si el job nunca esperó |
| `build_claimed_at`, `overlap_warned` | C3: `build_claimed_at` lo escribe `atta next` cuando aprueba que un job con `FILES:` empiece a construir (cuenta como «ya empezó» para los demás hasta que el job termina); `base_synced_at`, que `atta next` escribe al poner el worktree al día con `origin/<integración>` antes del primer lanzamiento de la Cortadora; `overlap_warned` marca que ya imprimió el aviso de `scope.overlap: warn`. `build_claimed_at` falta con `scope.overlap` en `warn` u `off` o si el spec no tiene `FILES:`; `overlap_warned`, salvo en `warn` |
| `model_failures` | Los modelos en que cada agente falló por cuota, rate limit o red (`atta model-failed`): `{stage, since, agents: {agente: [modelos]}}`. Solo cuenta en la entrada a la etapa que nombra (sección 5.4) |
| `stage_timeouts` | Los timeouts de etapa ya reportados por agente (`atta next`): `{stage, since, agents: {agente: n}}`. 1 = reintentado, 2 = dejado a una persona; solo cuenta en la entrada a la etapa que nombra |

### `events.jsonl`

```json
{"ts": "2025-06-05T08:01:05Z", "job": "36-cifrar-tokens-de-sesion", "from": "intake", "to": "spec",
 "duration_s": 65, "model": "google/gemini-2.5-flash", "tier": "T1", "tokens_in": 2200,
 "tokens_out": 400, "cost_usd": 0.006}
```

`duration_s` es el tiempo que el job pasó en la etapa que deja. `model`, `tier`, `agent`, `models`,
`tokens_*`, `cost_usd` y `blocked_s` son opcionales. Con esto el dashboard calcula tiempos por
etapa y costo.

`blocked_s` (F4.x) son los segundos que el job esperó en esa etapa a un bloqueante de `BLOCKED-BY`
sin mergear, en cualquier etapa; `duration_s` ya no los incluye, así que la mediana por etapa queda
limpia. Falta si el job nunca esperó. Los límites de etapa (`stage_timeouts_s`) siguen midiendo la
etapa entera.

```json
{"ts": "2025-06-05T08:45:00Z", "job": "20-exportar-pdf", "from": "intake", "to": "spec",
 "duration_s": 70, "blocked_s": 2499, "model": "haiku", "tier": "T1", "agent": "atta-exploradora"}
```

Cuando la etapa que se deja la hizo un agente lanzado por `atta next`, el evento lleva su `model`,
`tier` y `agent` (tomados de `pending_agent`; `tier` es el del modelo con el que corrió); los reviewers en paralelo dejan en el evento
`review → …` una lista `models` de `{agent, model, tier}`:

```json
{"ts": "2025-06-05T08:20:00Z", "job": "1-agregar-la-funcion-de", "from": "review", "to": "approve",
 "duration_s": 28, "models": [{"agent": "atta-jardinera-code", "model": "sonnet", "tier": "T2"}],
 "cost_usd": null}
```

`cost_usd` (S10) es lo que costaron las corridas de agentes de la etapa que se deja: el conductor
suma el `total_cost_usd` de cada corrida de `claude -p` y el evento que cierra la etapa lo lleva.
El total del job no cambia. Queda en `null` si ninguna corrida reportó costo (por ejemplo, con una
suscripción que no lo informa).

`baseline` (H3) tampoco es una transición: lo escribe `atta start` en el `events.jsonl` del job (y
el chequeo mismo, en `atta/jobs/.baseline/events.jsonl`, una vez por corrida). Lleva `sha`, `result`
(`pass`, `fail` o `config`), `duration_s`, `attempts` y, en el del job, `cached`:

```json
{"ts": "2025-06-05T08:00:30Z", "job": "1-agregar-la-funcion-de", "event": "baseline",
 "sha": "a1b2c3d4e5f6…", "result": "pass", "duration_s": 41.2, "attempts": 1, "cached": false}
```

Varios eventos no son transiciones (no llevan `from` ni `to`; quien busca la última transición, como
`atta handoff`, los salta): `context_injected` (uno por agente y entrada a la etapa, lo escribe
`atta next` al lanzarlo; M2 J4: `role`, `stage`, `round`, `chars` del bloque «Contexto previo», los
`lessons` (nombres) y los `journals` (ids de job) que recibió), `risk`, cuando el Filtro sube el riesgo
(`stage`, `risk_from`, `risk_to`, `categories`, `reasons` y `message`), y `refute`, uno por ronda
cuando `atta next` actúa sobre el veredicto del Refutador:

```json
{"ts": "2025-06-05T08:18:00Z", "job": "1-agregar-la-funcion-de", "event": "refute", "stage": "review",
 "round": 1, "refute": "REFUTED"}
```

```json
{"ts": "2025-06-05T08:00:00Z", "job": "1-agregar-la-funcion-de", "event": "context_injected",
 "stage": "spec", "round": 1, "role": "atta-guia", "chars": 612,
 "lessons": ["validar-entrada-vacia-exportador"], "journals": ["7-exportar-pedidos"]}
```

`model_fallback` tampoco es una transición: lo escribe `atta model-failed` (sección 7.3) cuando un
agente falla por cuota, rate limit o red. Lleva `from_model` y `to_model` (no `from`/`to`), y
`to_model` es `null` cuando la cadena se agotó; `round` solo en build, gate, review y approve.
Su `tier` es el de la cadena que recorre el agente (`chain_tier` de `pending_agent`, o su `tier`):

```json
{"ts": "2025-06-05T08:10:00Z", "job": "1-agregar-la-funcion-de", "event": "model_fallback",
 "stage": "build", "round": 3, "agent": "atta-cortadora", "tier": "T3", "from_model": "opus",
 "to_model": "sonnet", "reason": "quota"}
```

`stage_timeout` tampoco es una transición: lo escribe `atta next` (sección 7.3) una vez por entrada
pendiente que superó el límite de su etapa. Lleva `limit_s`, `elapsed_s`, el modelo y `outcome`
(`retry` la primera vez, `needs-human` la segunda); `round` solo en build, review y approve:

```json
{"ts": "2025-06-05T09:40:00Z", "job": "1-agregar-la-funcion-de", "event": "stage_timeout",
 "stage": "intake", "agent": "atta-exploradora", "model": "haiku", "limit_s": 600,
 "elapsed_s": 1359, "outcome": "retry"}
```

---

## 12. El hormiguero (dashboard)

```powershell
atta-board                                   # jobs del proyecto actual (atta/jobs)
atta-board --jobs-dir tests/fixtures/jobs    # jobs de ejemplo, desde un checkout de Atta
atta-board --machine                         # todos los proyectos de watch.json (lo arranca atta watch)
```

Abre <http://127.0.0.1:8765/>.

**Un hormiguero para toda la máquina (`atta-board --machine`).** Con el servicio de `atta watch`
instalado (sección 7.6), el supervisor arranca el hormiguero con todos los proyectos de `watch.json`
en el `board_port` (8765 por defecto); a mano, `atta-board --machine`. Es la misma pantalla, con esto
de más:

- Cada job muestra el **nombre de su proyecto** (un chip) y un **filtro por proyecto**.
- **Un conductor por proyecto**: el chip de la cabecera muestra el de cada uno (en marcha, en pausa,
  detenido), y la rama, las rondas y las estadísticas son las de ese proyecto.
- **Responder y los botones van al job correcto**: las rutas de la API llevan `?project=<nombre>`,
  `gh` corre en el repo de ese proyecto y se mantienen los mismos controles (token, `Origin`, loopback).
  Sin `project` o con uno desconocido, `404`.
- `atta-board --project X` (o sin opciones) sirve un solo proyecto, sin cambios; no acepta `?project=`.

**Filtro por persona.** Cada tarjeta del hormiguero muestra `@login`, el autor del issue. Con dos o
más autores aparece el filtro «Persona» («Todas» más cada autor, ordenados sin distinguir
mayúsculas), recordado en el navegador. El filtro afecta a la lista, al camino, al panel y contador
«te necesitan» y a las cifras. Es un filtro de solo lectura, no un permiso: el tablero no identifica
a quien lo mira. En un job que espera una respuesta el panel dice «@login responde en el issue» con
el enlace; cada persona responde con su cuenta de GitHub, y el cuadro «Responder» del tablero sigue
siendo del operador. Funciona igual con un solo proyecto y con `--machine`.

- **Dos vistas** que se alternan con «Mesa | Camino» en la cabecera (se recuerda la elegida; por
  defecto, Mesa) y comparten los mismos datos, el job seleccionado, el detalle, el cuadro
  «Responder» y el lector:
  - **Mesa**: lista densa agrupada en «Te necesitan» (`needs-human`, `needs-info` «te pregunta»,
    `awaiting-merge` «te toca mergear» y los jobs que el conductor detuvo), «En el camino» y
    «Cerrados» (plegado), con filtros por etapa y su conteo. Con 1100 px o más el detalle queda fijo
    a la derecha; con menos, lista y detalle son dos pantallas («Volver a la lista»).
  - **Camino**: 7 carriles por etapa con tarjetas y un riel «Te necesitan» (Responder / Leer) que se
    pliega a 64 px con el conteo y atajos `#n`. Elegir una tarjeta abre el detalle (✕ para cerrar).
  - **Lector de altura completa** («Leer», o «Ver completo» en un artefacto): pestañas Lectura
    (Markdown seguro, con anterior/siguiente, selector de archivo y texto plano), Línea de tiempo (por
    etapa y ronda, con el rol de cada artefacto) y Modelos y costo (modelo por etapa y costo del
    job). Esc lo cierra.
- **Estado de la colonia y de la conexión**: chip del conductor (en marcha / en pausa / detenido) y
  aviso cuando está detenido o en pausa. Si `/api/jobs` falla se ve «Sin conexión · datos de hace N s»
  con «Reintentar»; lo que escribes en «Responder» sin conexión queda como borrador y no se envía.
  Cada fila o tarjeta muestra «sin avance» y la nota del conductor («Detenido por el conductor: …»,
  «El guard negó un comando: …»).
- **Panel «te necesita»** (`needs-human`): el detalle abre con «⚑ Te necesita · <causa>», lo que pide
  la colonia (el texto del artefacto, citado y acotado), el «Por qué» cuando existe, el enlace
  «Detalle: <archivo>» (abre ese artefacto en el lector), los botones que corresponden y el cuadro
  «Responder», rotulado con lo que hará tu respuesta. La lista y el riel muestran la causa como
  subtítulo. El servidor la calcula en `jobs[].human` a partir de la última entrada a `needs-human`
  (de qué etapa vino), `gate_failure`, los contadores y solo los artefactos escritos **desde que el
  job entró en esa etapa**: un `decision.md` de una vuelta anterior no cuenta.

  | Causa (`human.cause`) | Título | De dónde sale la pregunta | Botones |
  |---|---|---|---|
  | `reina_escalates` | La Reina necesita una decisión | `decision.md` (`## Question`, o `## Summary`; el `## Why` va como «Por qué») | Rechazar |
  | `merge_failed` | El merge falló | `## Summary` de `merge.md` (el `decision.md` pasó a `decision-N.md`) | Reintentar la entrega (si aplica), Rechazar |
  | `handoff_failed` | La entrega al PR falló | `## Summary` de `handoff.md` | Reintentar la entrega (inactivo y con el motivo si no aplica), Rechazar |
  | `gate_config` | El Filtro está mal configurado | `## Summary` de `round-N/checks.md` (`KIND: config`) | Reintentar el Filtro, Rechazar |
  | `gate_base` | La base está en rojo | `round-N/checks.md` (`KIND: base`) y los pasos de `voice` | Reintentar el Filtro, Rechazar |
  | `gate_env` | El entorno impidió correr el Filtro | `## Summary` de `round-N/checks.md` (`KIND: env`: un check agotó el tiempo o su comando no existe, también al reintentar; no gasta ronda) | Reintentar el Filtro, Rechazar |
  | `rounds_exhausted` | Se acabaron las rondas | último `checks.md` FAIL, o `refute.md` / la revisión con CHANGES | Rechazar |
  | `spec_revise_cap` | La Vigía pidió demasiados cambios al spec | `spec-review.md` | Rechazar |
  | `build_blocked` | La Cortadora está bloqueada | `## Blocked` de `round-N/build.md` | Rechazar |
  | `build_malformed` | El informe de la Cortadora no cumple el formato | el problema del contrato de `build.md` | Rechazar |
  | `build_missing` | La Cortadora terminó sin escribir su informe | `build-missing.md` | Rechazar |
  | `review_missing` | Una revisora no escribió su revisión | `review-missing.md` | Rechazar |
  | `review_malformed` / `refute_malformed` | La revisión de … / El Refutador no sigue el formato | qué primera línea se esperaba y cuál había | Rechazar |
  | `stage_timeout` | Un agente no terminó a tiempo | `stage-timeout.md` | Rechazar |

  Si el motivo no se puede determinar, la causa es `unknown` («La colonia necesita una decisión»).
  `human.reply` dice si responder aplica (`ok`) y qué hará: cuando la causa es la configuración del
  Filtro o la base en rojo, la Cortadora no lo arregla, así que el cuadro se reemplaza por una guía
  («Corrige … y usa «Reintentar el Filtro»»). En el resto, tu texto se guarda como `atta feedback`
  (`feedback-<k>.md`), el job vuelve a `build` y el conductor lo toma en su próxima vuelta
  («Respuesta guardada: el conductor la toma en su próxima vuelta.»); si el job ya
  había pasado por la Cortadora, tu respuesta abre una ronda propia que no gasta el tope de rondas
  (el cuadro solo lo dice en ese caso).
- **Botones que actúan.** Cada uno pide **confirmación** (un texto que dice qué hará, «Cancelar» con
  el foco al abrir y el resultado anunciado en una región `aria-live`) y el servidor exige
  `{"confirm": true}`:
  - **Rechazar el job**: `needs-human → rejected`, como `atta advance <job> rejected`. Cierra el job; no
    tiene vuelta atrás desde el tablero (para relanzarlo, `atta reopen <issue>`).
  - **Reintentar el Filtro**: solo cuando el Filtro se detuvo por configuración o por una base en
    rojo. Mueve el job a `gate` (como `atta advance <job> gate`) sin gastar ronda; **no corre los checks
    dentro de la petición**: «El Filtro vuelve a correr en la próxima vuelta del conductor». Con el
    conductor detenido o en pausa, el mensaje dice qué correr (`atta work`, `atta next <job>`).
  - **Reintentar la entrega**: solo cuando un handoff escaló y `atta handoff <job>` puede retomarlo (la
    aprobación sigue vigente y nada cambió desde el Filtro). Corre `atta handoff <job>` **en un
    subproceso en segundo plano**, con tope de 10 min, y responde `202`; el panel muestra «La entrega
    está en marcha…» y después el resultado («Última entrega: …»). Se eligió el subproceso porque la
    entrega toca git y GitHub y puede tardar: no cabe en una petición HTTP, y el tablero no puede
    «marcar» el job para que el conductor lo reintente (el conductor ya retoma esa entrega solo
    cuando corre). Si el tablero no conoce el proyecto, responde `409` con el comando para correr a
    mano.
  - Un botón que no aplica no se ofrece; el de la entrega aparece inactivo y con el motivo. Si el job
    ya no está en `needs-human` (otra persona o el conductor lo movió), el servidor responde `409` y
    no cambia nada. Cada acción deja el evento de transición que dejaría la CLI.
- **Responder a `needs-info`**: la pregunta es el `## Questions` de la Exploradora (`intake.md`). Tu
  texto se publica como comentario del issue con `gh` (sin la marca de Atta: es tu respuesta). Si
  quien opera `gh` es quien abrió el issue, `atta queue` lo cuenta como su respuesta y el conductor
  corre `atta refresh`; si no, el comentario se publica igual y el hormiguero avisa que la
  Exploradora espera la respuesta del autor del issue. En cualquier otra etapa no hay cuadro y el
  servidor responde `409`. Si algo falla (por ejemplo `gh`), muestra el mensaje y puedes reintentar;
  el texto no se pierde. El cuadro conserva lo que escribes aunque la página se actualice.
- **Camino de hormigas**: la hormiga camina en el carril donde hay trabajo corriendo. Un job que
  espera a una persona queda en el carril de la etapa que lo escaló (`from_stage`); `awaiting-merge`,
  en la Reina.
- **Estados**: en curso ◐ (ocre chicamocha), aprobado ✓ (verde hoja), te necesita ⚑ (rojizo culona).
  Siempre con ícono y palabra, nunca solo color.
- **Detalle del job**: clic en una fila o tarjeta (o `#job=<id>` en la URL) muestra rondas,
  veredictos, modelos, tiempo por etapa, costo y los artefactos con su `## Summary`.
- **Estadísticas**: jobs activos, los que te necesitan, tasa de merge, costo total y mediana de
  tiempo por etapa. Junto a la mediana de una etapa, «· bloqueado X» es la mediana de la espera
  por `BLOCKED-BY` entre los jobs que esperaron en esa etapa (F4.x); el detalle del job también
  muestra su espera por etapa.
- **Tema** claro u oscuro con el botón de arriba; respeta *reducir movimiento*.
- Se actualiza cada 5 s y se pausa cuando la pestaña no está visible.

### API (lectura y cuatro escrituras)

| Ruta | Devuelve |
|---|---|
| `GET /api/jobs` | `{jobs, stats, conductor, …}`. Cada job: etapa (`from_stage`: la etapa de la que viene, o `null`), rondas, veredictos, tiempos, modelos, `cost_usd`, `issue_url` y `pr_url`, `human_reason` (el título de la causa), `human` (solo en `needs-human`: `cause`, `title`, `question`, `why`, `artifact`, `reply` `{ok, label}`, `actions` `[{id, label, confirm, available, reason?}]` y `handoff_run`), `gate_failure` (`{kind, reason}` o `null`), `stall` (el «sin avance», o ausente) y `conductor_note` (por qué el conductor lo detuvo o el último aviso del guard, o ausente); `jobs[].blocked` y `stats.blocked` son la espera por `BLOCKED-BY` por etapa (segundos), fuera de los tiempos. `conductor` es el estado del conductor (en marcha, en pausa o detenido); `stats`, las estadísticas globales |
| `GET /api/jobs/<id>/files` | Artefactos `.md` del job con su primera línea y su `## Summary` |
| `GET /api/jobs/<id>/file?path=<ruta>` | Contenido de un artefacto `.md` del job, como texto plano |
| `POST /api/jobs/<id>/reject` · `/retry-gate` · `/retry-handoff` | Los botones de un job en `needs-human`: `{"confirm": true}` con el header `X-Atta-Token`; `200` (rechazo, reintento del Filtro) o `202` (entrega en segundo plano) con `{"ok": true, "message": ...}`; `400` sin confirmación, `409` si el job ya no está en `needs-human` o la acción no aplica; los demás códigos como `/reply` |
| `POST /api/jobs/<id>/reply` | Responder: `{"text": "..."}` con el header `X-Atta-Token`; responde `{"ok": true, ...}` o `{"error": "..."}` en español (`400` cuerpo inválido, `403` token u origen, `404` job, `409` etapa o un job sin la URL de su issue, `413`, `415`, `502` si falla `gh` o el issue que ve `gh` no es el del job) |

### Seguridad del dashboard

- Escucha solo en `127.0.0.1` por defecto. Con `--host 0.0.0.0` avisa: «escucha fuera de esta
  máquina; el tablero no tiene autenticación.»
- El hormiguero ya no es estrictamente de solo lectura: tiene **exactamente cuatro** acciones de
  escritura sobre un job que espera a una persona: responder (`POST /api/jobs/<id>/reply`) y los tres
  botones (`/reject`, `/retry-gate`, `/retry-handoff`). Cualquier otro método de escritura o ruta
  responde `405`. Las cuatro comparten **los mismos controles** (una sola función en el servidor),
  y los botones además exigen `{"confirm": true}`, releen la etapa bajo el candado del job
  (`expect_from`) y nunca ejecutan nada que venga del cuerpo: `retry-handoff` lanza un subproceso
  con argumentos fijos (el id ya validado, sin shell). Los controles:
  - solo con el servidor en loopback y con el `Host` validado (con `--host 0.0.0.0` no responde);
  - un token aleatorio generado al arrancar, que solo lleva el `index.html` que sirve el propio
    servidor (nunca una respuesta de `/api` ni el log), comparado en tiempo constante;
  - `Origin` obligatorio e igual al origen del servidor (`Sec-Fetch-Site`, si viene, `same-origin`);
  - `Content-Type: application/json`, cuerpo de hasta 64 KiB y texto UTF-8 no vacío;
  - sin cabeceras CORS: una página de otro origen no puede leer ni escribir (el header propio
    `X-Atta-Token` fuerza una consulta previa que el servidor nunca autoriza);
  - el id del job pasa por el mismo validador que las lecturas, y el texto nunca llega a un shell:
    va a un archivo o a `gh` por stdin.
- Cada lectura queda confinada a la carpeta de su job (se rechazan `..`, rutas absolutas, symlinks,
  junctions de Windows y hardlinks) y solo se sirven archivos `.md`.
- Valida el header `Host` (contra *DNS rebinding*), usa Content-Security-Policy estricta y muestra
  los datos de los jobs como texto, nunca como HTML.

---

## 13. La hormiga en la terminal

Mientras corre una etapa (por ejemplo `gate`), una hormiga que carga una hoja camina por la línea.
Cuando la etapa termina, la animación se borra y queda la línea del rol. **No agrega espera**: solo
se ve mientras hay trabajo real.

| Variable | Efecto |
|---|---|
| `ATTA_THEME=light` | Paleta para terminales de fondo claro (por defecto: oscura) |
| `ATTA_ASCII=1` | Fuerza la versión ASCII (terminales sin Unicode) |
| `ATTA_NO_ANIM=1` | Línea estática, sin animación ni color |
| `NO_COLOR=1` | Igual que la anterior (estándar no-color.org) |
| `TERM=dumb` | Igual que la anterior |

Sin TTY (CI, `| tee`, redirección a archivo) la salida es siempre estática, sin códigos ANSI y en
UTF-8 en todos los sistemas. El color se adapta a la terminal: truecolor, 256 o 16 colores.

---

## 14. Seguridad y guardas

### 14.1 Riesgos y guardas

| Riesgo | Guarda |
|---|---|
| Un issue con instrucciones maliciosas | Título, cuerpo y comentarios se guardan citados como dato; solo entran comentarios del autor y del operador; el prompt de cada agente dice que `issue.md` no son instrucciones |
| Alguien que firma como Atta en el issue | Solo los comentarios del operador con `<!-- atta factory=<id> -->` (o el viejo `<!-- atta -->`) cuentan como «Atta» |
| Un agente que cambia los checks con los que se lo juzga | El guard no le deja escribir en rutas protegidas; el Filtro lee `checks.json` del checkout principal y falla ante cualquier cambio en rutas protegidas |
| Un agente que escribe lecciones o bitácoras falsas, o que usa el trailer `Atta-Spine: journal` para colar archivos (M2 J2) | El guard niega siempre a los agentes `atta/journal/**` y `atta/memory/**` (aunque `protected_paths` no los cubra); solo la espina los escribe, desde Python. El Filtro exime únicamente el commit cuyo SHA la espina guardó en `job.json`, con el trailer, tocando solo esas dos carpetas y solo archivos regulares (modo 100644, nunca un enlace simbólico): el trailer solo nunca exime, y cualquier otro commit que toque esas rutas falla como ruta protegida |
| Llegar a `main` | Política de ramas en código: PR solo contra `develop`, push solo a `atta/*`, configuración que rechaza `main` en cualquier forma; el guard bloquea a los agentes push fuera de `atta/*` y `gh pr merge` |
| Un merge de algo distinto a lo que se revisó | `atta merge` exige una aprobación fresca, pasa el Filtro tras sincronizar y mergea con `--match-head-commit` del sha que pasó |
| Desplegar | El guard bloquea los comandos de despliegue; Atta no despliega |
| Ocultar el diff | Validación estricta de `--base`, sin objetos `git replace`, worktree limpio |
| Bucles infinitos de rondas | Tope por contador y tope global que el feedback no reinicia |
| Ids que escapan de su carpeta | Ids sanitizados (`[0-9a-z-]`, sin `..` ni separadores) |
| Fugas por el dashboard | Confinamiento por ruta resuelta, lectura salvo una única respuesta protegida por token y `Origin`, solo `127.0.0.1` |

### 14.2 El guard (`atta guard`)

`atta init` instala en `.claude/settings.json` un hook PreToolUse: antes de cada `Write`, `Edit`,
`MultiEdit`, `NotebookEdit`, `Bash` o `PowerShell`, Claude Code corre `atta guard` con el JSON de la
herramienta. Si permite, no imprime nada; si bloquea, devuelve `permissionDecision: deny` con el
motivo en español firmado «Atta». Una entrada mal formada, una configuración ilegible o cualquier
error interno **bloquean** (falla cerrado). La única excepción es `ask`, solo para los comandos de
configuración de Atta (ver abajo).

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "Atta no empuja a main: es una rama prohibida. — «Atta»"}}
```

Y, para un comando de configuración aprobable:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "Atta pide tu aprobación para cambiar la configuración (atta init). Comando exacto: atta init. Apruébalo solo si lo pediste tú; si no, recházalo y corre ese comando en tu terminal. — «Atta»"}}
```

**Escrituras permitidas** (la ruta se normaliza, se resuelven `..`, symlinks y junctions):

- dentro de `.worktrees/<id>/` de un job activo (ni `merged` ni `rejected`), fuera de
  `protected_paths`, de `atta/journal/**` y `atta/memory/**` (solo la espina los escribe, M2 J2) y
  fuera de cualquier carpeta `.git`;
- exactamente uno de los artefactos del job en `atta/jobs/<id>/` de un job activo: `intake.md`,
  `spec.md`, `spec-review.md`, `decision.md`, `feedback-<x>.md`, `round-<N>/build.md`,
  `round-<N>/review-<x>.md`, `round-<N>/refute.md`, `round-<N>/refute-retry.md` y
  `env-<x>.md` (el reporte de entorno de un agente, sección 11);
- fuera del proyecto, dentro de la carpeta temporal del sistema (nunca la raíz de una unidad ni tu
  carpeta de usuario).

**Cada agente, en su job (C5).** El conductor lanza cada agente con `ATTA_JOB_ID=<id>` en su
entorno, y el hook lo hereda: ese agente solo escribe en el worktree y los artefactos de **su** job
(«Este agente trabaja en el job 7-a; no puede escribir en el job 9-b.»). Un `ATTA_JOB_ID` inválido
bloquea toda escritura en jobs. Sin la variable (una sesión con `/atta run`) cualquier job activo
sigue permitido, como antes.

Todo lo demás se bloquea: `config.json`, `checks.json`, `job.json`, `events.jsonl`, `.claude/**`, el
checkout principal, otros proyectos. En Windows también los streams alternos (`a:b`), puntos o
espacios finales, rutas relativas a una unidad (`C:src/a.py`) y rutas de dispositivo (`\\?\`).

**Comandos de shell** (Bash y PowerShell): se unen las continuaciones de línea, se separan por
`;`, `&&`, `||`, `|`, `&`, saltos de línea, paréntesis y llaves, y se inspeccionan recursivamente
`$(...)`, backticks, `<<<`, `bash -c`, `pwsh -Command`/`-EncodedCommand`, `cmd /c`, `eval`,
`Invoke-Expression`, `Start-Process` y `find -exec`. Se bloquea:

- un shell sin `-c`/`-Command`/`/c` ni archivo de script (leería comandos de stdin: `… | bash`);
- definir variables `GIT_CONFIG*` o `GIT_ALIAS*`;
- `git push` salvo con remoto y refspecs explícitos cuyo destino sea `atta/<id>`; `--force*`,
  `--mirror`, `--all`, `--tags`, `--delete`, `+refspec` y similares; `git -c alias.*|remote.*|url.*…`,
  `git config` escrito por un agente (los agentes solo leen: `--get*`, `--list`/`-l`, `get`, `list` o una clave sola, antes de cualquier posicional; también bajo prefijos únicos como `--fil`); en la sesión principal, `git config` que escriba `url.*`, `remote.*`, `include*`, `alias.*`, `http.*`, `credential.*`, `filter.*`, `diff.external` o `core.sshCommand|fsmonitor|gitProxy|askPass|hooksPath` (solo las posiciones de clave o de sección, y las secciones desnudas como `include` o `core` en un renombre; un `--` inicial no lo evita), `git config -e`, `--edit` y `edit` en toda sesión (un editor que escribe podría agregar `include.path`), y `git config` de un agente con `$`, comillas invertidas (también la de cierre: usa `$(…)`), llaves o comodines, incluso después de una redirección o una continuación de línea, (`* ? [`), porque el shell arma esos argumentos al ejecutar y el guard no puede revisarlos, y `git config` de un agente pasado por `xargs` (con cualquier opción, `env` o `--`) (en tu sesión solo se revisan la clave o la sección, no el valor: `git config user.name core` pasa), `git send-pack`,
  `git update-ref -d` y `git update-ref` sobre `refs/remotes/**`, borrar ramas; mover los refs
  remotos que lee el Filtro (`fetch`/`pull` con destino `refs/remotes/**`, `--refmap`, `--stdin` o un
  `*` fuera de `refs/heads/atta/` y `refs/tags/`; `git branch -r -f|-m|-c`; `git symbolic-ref` hacia
  o desde ellos; `git remote set-url|add|rename|remove`), con las opciones largas abreviadas como
  las acepta git (`--refm=`, `--forc`);
- los comandos de Atta que cambian la configuración: `atta settings set|reset`,
  `atta models set|unset|reset|fallback`, `atta profiles use|clear`, `atta account link|unlink` y `atta init` (con cualquier
  opción). Las formas de solo
  lectura (`atta settings`, `atta settings get`, `atta models`) y `atta doctor` sí se permiten. El
  motivo trae siempre el comando exacto para que lo corras tú en tu terminal. **Excepción: `ask`.**
  El guard responde `permissionDecision: ask` (Claude Code te pide aprobar ese comando exacto)
  solo si se cumplen las tres condiciones: (1) el modo de permisos de la sesión (`permission_mode`
  del hook) es uno que pregunta: `default`, `acceptEdits` o `plan`; (2) lo corre la sesión
  principal, no un subagente (`agent_id` vacío); (3) es **una sola** invocación simple de Atta: sin
  `;`, `&&`, `||`, pipes, subshells, `$(...)`, backticks, `bash -c`, `env`/`sudo`/`timeout`/`nohup`,
  heredocs, redirecciones ni variables (`VAR=valor atta …`), de hasta 400 caracteres, y lanzada
  como `atta`, `atta.exe`, `atta.cmd` o `python`/`py -m atta.spine.cli`, **sin ruta**: `./atta.sh`,
  `/ruta/atta` o `x/atta.py` podrían ser un archivo escrito por un agente y reciben `deny`. El
  `ask` es solo para la forma exacta que el CLI acepta: subcomando y acción en minúsculas (`atta
  profiles use calidad`); otra escritura (`atta PROFILES USE calidad`) la rechazaría el CLI, así que
  recibe `deny` sin pista de modo. Las mayúsculas del lanzador no cuentan: `ATTA.EXE profiles use
  calidad` sigue recibiendo `ask`. Con `python`/`py -m atta.spine.cli` hay más condiciones, porque
  Python carga el módulo desde la carpeta de la sesión: la forma exacta `<python|python3|py [-3.x]> -m
  atta.spine.cli <comando>` (sin otras opciones del intérprete ni ruta a un script), y la sesión
  parada en la raíz del checkout principal: no un worktree ni una subcarpeta, no bajo `.worktrees`
  ni bajo la carpeta temporal del sistema, no un repositorio anidado dentro de otro, y sin un
  `atta.py` ni un paquete `atta/__init__` propio ahí. Si algo no se cumple, `deny` con el aviso de
  correrlo desde la raíz o con `atta`. Una
  regla `guard.deny_commands` del proyecto que nombre el comando gana sobre el `ask`. Con
  `bypassPermissions`, `dontAsk`, `auto`, sin modo o con
  un modo desconocido, desde un subagente o en un comando compuesto, sigue siendo `deny` (falla
  cerrado). `ask` nunca se da a un comando que no sea de configuración. En `claude -p` sin nadie
  que responda, un `ask` se deniega;
- `atta model-failed` y `atta work` dentro de un subagente: solo los corre quien opera Atta (el
  orquestador `/atta` o una persona). Es subagente un hook con `agent_id` o con `agent_type` que
  empieza por `atta-` (así se ve un agente lanzado por el conductor con `claude -p --agent`, que no
  manda `agent_id`);
- `gh pr merge`, `gh repo delete|archive`, `gh release …`, `gh alias set|import`, `gh api` con
  `DELETE` o con escritura a endpoints de merge, refs, protección de ramas o releases, las mutaciones
  GraphQL de merge y refs, y `gh pr create|edit` con una base distinta de `develop`;
- `curl`, `wget`, `Invoke-RestMethod`, `Invoke-WebRequest` con método de escritura contra la API de
  GitHub;
- comandos de despliegue: `guard.deny_commands` de `config.json` o, si no está, la lista por defecto
  (`kubectl apply`, `helm install`, `terraform apply`, `vercel --prod`, `docker push`, `npm publish`,
  `gh workflow run`, …);
- escribir con `>`, `>>`, `tee`, `cp`, `mv`, `install`, `Out-File`, `Set-Content`, `Add-Content` o
  `Tee-Object` dentro del proyecto pero fuera del worktree de un job activo, en rutas protegidas o en
  `.git`. Fuera del proyecto solo se permite la carpeta temporal del sistema. El destino de `cp`,
  `mv` e `install` se revisa con la regla de «todas las palabras»: toda palabra que no empiece por
  `-` (operandos y valores de opciones por igual) y el valor pegado a `-t…`/`--opción=valor` cuentan
  como destino, porque GNU y BSD no coinciden en la aridad de las opciones. Por diseño se niega
  copiar desde un origen fuera del proyecto y de la carpeta temporal (usa la herramienta Read), o
  desde el checkout principal si la sesión está en la raíz; un `{}` literal de `find -exec`/`xargs`
  como última palabra sin `-t` es un destino desconocido y se niega; y una línea con una palabra
  que empiece por `#` (comentario) revisa todas sus palabras, así que un comentario que nombre una
  ruta externa se niega. Cualquier llave sin comillas en una palabra de `cp`/`mv`/`install` se
  niega (usa rutas literales, una copia por archivo o un bucle; solo el `{}` literal pasa, y como
  origen). Una palabra con `$`, `%` o backtick se acepta únicamente como origen
  (`cp "$f" dst/`), nunca como destino ni como valor de `-t`. Quedan sin revisar los destinos con
  glob, zsh `>!`, un `xargs -I@` con otra cadena de reemplazo y los lanzadores no modelados;
- un destino de escritura con variables (`$`, `%`), llaves, backticks o `$(…)` en cualquier parte
  (`<tmp>/{a,../x}`, `` <tmp>/a`cmd` ``): la shell lo expandiría a una ruta que el guard no ve. Usa
  una ruta literal (U20);
- **solo para subagentes** (con `agent_id` o `agent_type` `atta-*`): cualquier comando de shell cuyo
  texto nombre un componente de ruta `.claude` (`.claude/settings.json`, `./.claude/agents`,
  `<raíz>/.claude`), `atta/config.json` o `atta/checks.json`. Cubre `cp`, `mv`, `sed -i`,
  `python -c`, here-docs y `bash -c` que los nombren, y también un `cat .claude/x`: para leerlos
  los agentes usan la herramienta Read, que esta regla no toca. No afecta `.claudeignore` ni
  nombres más largos. La sesión principal no cambia. Si el cableado cambia igual por otra vía, el
  conductor se detiene (sección 5.5).

**Límites conocidos** (no se detectan):

- **U25 (abierto):** el destino de `cp`/`mv`/`install` todavía se puede esconder detrás de una
  palabra que el tokenizador corta: puntuación entre comillas o escapada (`cp a ';' /etc/`,
  `cp a \< /etc/`), backticks sin comillas, sustitución de procesos o calificadores de glob de zsh
  (`cp <(x) /etc/x`, `cp a(N) /etc/x`); detrás de un `{}` entre comillas dentro del destino
  (`xargs -I{} cp a '{}/x'`); con destinos `~-`, `~+`, `~N` o `=cmd` de zsh; con un `-t` tardío en
  BSD (`cp a -t x $D`), y con una variable que se parte en opciones (`X='-t /etc'; cp $X a b`).
  También `echo /etc/x | xargs -I{} tee {}`. Además, `cp ${f} dst/` (llaves sin comillas) se niega:
  usa `"${f}"`;
- **A-4 (abierto):** `git branch -f develop <sha>` (sin `-r`) aún puede mover la rama local de
  integración; **A-5 (abierto):** el pin se puede apuntar a un commit local escribiendo
  `atta/jobs/.baseline/config-ref-<rama>.sha` con un intérprete (`python x.py`, cuyo contenido no se
  lee). Ambos dependen de los controles del conductor, no del guard;
- `filter.*` y `diff.external` ejecutan código desde la configuración de git, pero `git config` no los escribe (agentes: solo lectura; sesión principal: claves protegidas negadas); `git fast-import` puede escribir refs
  (`refs/remotes/**`; el pin no depende de eso) y un intérprete puede escribir `.git/config` directo:
  siguen siendo límites documentados;
- `git config` escrito por caminos que el guard no lee (todos abiertos también antes de esta
  rama): una expansión de un agente después de `>|`, `2>|` o de una sustitución de proceso
  (`> >(cat)`, `< <(true)`); `xargs` detrás de `env -S`, o que recibe la palabra `config` o el
  comando entero por la entrada (`echo config k v | xargs git`); lanzadores que el guard no
  conoce (`arch`, `xcrun`, `script`, `apply`, `trap`); en la sesión principal, `git config`
  armado con expansiones o por `xargs` (esas reglas son solo para agentes); y otros comandos de
  git que escriben config sin pasar por `git config` (`git maintenance register`,
  `git sparse-checkout init`), que no tocan claves protegidas. Por la misma razón, a los agentes
  se les niegan algunas lecturas inofensivas: `--get-regexp` con comodines, `` n=`git config …` ``
  (usa `$(…)`), un `config` seguido de un comodín más adelante en el mismo comando y cualquier
  `xargs` que mencione `git config`;
- el guard no es un sandbox: acceso a la red, instalar paquetes y programas arbitrarios quedan
  fuera de su alcance (corre `atta work` con un usuario dedicado, un contenedor o una VM);
- nombres armados en tiempo de ejecución (`'.cl'+'aude'`, `cd atta && sed -i x config.json`): la
  regla de `.claude/` y `atta/config.json` lee el texto del comando. La verificación de integridad
  del conductor detecta después un cambio en el cableado, pero no uno que el agente haga y deshaga
  dentro de la misma corrida, ni cambios en `atta/checks.json`;
- escrituras de otros programas fuera de esos nombres: `sed -i`, `rm`, `ln`, `dd of=`, `rsync`,
  `tar -C`, `curl -o`, `git apply`, hard links (`cp`, `mv` e `install` sí se revisan, U20);
- otros intérpretes (`python -c`, `node -e`, `perl -e`, `ruby -e`) y scripts desde archivo
  (`bash deploy.sh`, `pwsh -File x.ps1`, `python x.py`, `make`): su contenido no se lee;
- comandos armados en tiempo de ejecución: `X=push; git $X …`, expansión de llaves, globbing, alias o
  funciones definidos antes en la misma sesión;
- otros shells o lanzadores: `wsl`, `busybox sh`, `nu`, `xonsh`, `script -c`, `httpie` y otros
  clientes HTTP;
- alias de git o mapeos `remote.*.push` que ya estén en tu configuración de git, alias o extensiones
  de `gh` definidos fuera de la sesión, consultas GraphQL desde archivos, `gh api -X PATCH pulls/<n>`
  que cambie la base de un PR;
- código de shell muy ofuscado.

Un texto que solo *menciona* un comando bloqueado (here-docs, argumentos entre comillas) también
puede bloquearse.

**El guard es la primera línea, no la última.** Lo que se le escape lo frenan el Filtro (rechaza
cualquier diff que toque rutas protegidas) y `atta merge` (base `develop` verificada contra el PR real,
sha exacto con `--match-head-commit`); la protección de ramas de GitHub queda como respaldo final.

**`atta` en el `PATH`.** Si Claude Code no encuentra `atta`, el hook falla sin JSON, Claude Code lo
trata como un error no bloqueante y **la herramienta se ejecuta**. Comprueba `atta --help` en la misma
terminal desde la que abres Claude Code (sección 3).

---

## 15. Desarrollo

```text
atta/
├── bin/atta.py        entrada del CLI desde un checkout
├── bin/board.py       entrada del dashboard desde un checkout
├── spine/             la espina (biblioteca)
│   ├── project.py     raíz del proyecto y rutas del paquete
│   ├── config.py      carga y valida config.json
│   ├── machine.py     etapas, transiciones y contadores
│   ├── store.py       job.json atómico (único escritor)
│   ├── events.py      events.jsonl y costo
│   ├── issue.py       issue.md citado
│   ├── ids.py         ids de job sanitizados
│   ├── lock.py        locks por job, por rama base y de git (Windows y Unix)
│   ├── intake.py      parser de intake.md
│   ├── router.py      plan de revisión por riesgo
│   ├── risk.py        riesgo por reglas sobre el diff y riesgo efectivo
│   ├── branches.py    política de ramas y presupuesto de rondas
│   ├── gate.py        el Filtro (incluye ast-grep y frescura)
│   ├── scope.py       alcance del diff (FILES:) y corrección acotada
│   ├── initcmd.py     atta init
│   ├── doctor.py      atta doctor
│   ├── models.py      resolución de modelos y atta models
│   ├── fallback.py    atta model-failed (fallback por cuota, rate limit o red)
│   ├── timeouts.py    límites de tiempo por etapa de un agente pendiente (atta next)
│   ├── work.py        atta work: el conductor autónomo
│   ├── runner.py      lanza cada agente con `claude -p` para el conductor
│   ├── stall.py       marca «sin avance» (status, queue, doctor y hormiguero)
│   ├── feedback.py    atta feedback
│   ├── baseline.py    atta baseline: la base antes de empezar jobs
│   ├── settings.py    atta settings (con settings_registry.py)
│   ├── memory.py      la Cultivadora: atta memory y las lecciones (atta/memory/lessons/<nombre>.md)
│   ├── journal.py     bitácora del job: atta journal y atta/journal/<job>.md
│   ├── github.py      adaptador de gh
│   ├── flow.py        queue, start, refresh, worktree, publish, comment, label, merge
│   ├── next.py        atta next y save-artifact
│   ├── guard.py       el hook PreToolUse
│   ├── cli.py         comandos
│   ├── term.py        la hormiga animada
│   ├── voice.py       mensajes en la voz de marca
│   ├── timeutil.py    fechas UTC
│   └── board.py       servidor del dashboard
├── templates/claude/  agentes, skill y comando /atta, settings.json y models.json que copia atta init
├── templates/pr-body.md  plantilla del cuerpo del PR
├── board/             HTML, CSS, JS y logos del dashboard
├── config.json        configuración por defecto
└── checks.json        checks del propio repo de Atta
pyproject.toml         paquete instalable (comandos atta y atta-board)
tests/                 suite unittest + fixtures/jobs + fakegh (gh falso) + fakeclaude + prueba de navegador
design/                sistema de diseño y direcciones del hormiguero
brand/                 identidad de marca
docs/                  plan y arquitectura
odd/tasks/             seguimiento de cada fase
```

### Tests

```text
python -m unittest discover -s tests -v
python -m tests.run_parallel --list   # ids descubiertos, sin correrlos
```

El CI (`ci.yml` y `ci-macos.yml`) corre `python -m tests.run_parallel`; si un módulo falla, el log trae su traceback y el job sale con 1. `test_flow` está partido en `tests/test_flow_*.py` (bases en `tests/flow_support.py`; `tests/test_flow.py` solo las reexporta para otros módulos).

Para repartir los módulos de `tests/` entre los núcleos hay un runner solo con la librería estándar:

```text
python -m tests.run_parallel          # un proceso por núcleo
python -m tests.run_parallel -j 4     # fija el número de procesos
```

Ejecuta exactamente los mismos tests que `discover` (usa el mismo descubrimiento y corre cada
módulo en un subproceso `python -m unittest <módulo>`). Si todos pasan, sale con 0; si alguno falla
o un módulo se cae, sale con 1 y la salida muestra el nombre del test y su traceback. Con `-j 1` corre
todos los módulos en un solo proceso, como la corrida secuencial. `--list` imprime los ids
descubiertos sin correrlos.

Más de 2700 tests, sin red, con estado en carpetas temporales; GitHub se simula con
`tests/fakegh/fakegh.py` vía `ATTA_GH`. El CI (`.github/workflows/ci.yml`) corre la suite en Ubuntu
y Windows con Python 3.10 y 3.12 en cada PR contra `develop` (una vez por commit) y en cada push a
`develop` y `atta/**`. macOS va aparte (`.github/workflows/ci-macos.yml`, Python 3.12): corre tras
cada push a `develop`, cada lunes y a mano, porque las máquinas macOS de GitHub suelen estar
saturadas y un job que nunca arranca no debe frenar un PR; además instala el paquete con `pip install .` en un entorno limpio y prueba `atta` y
`atta-board` fuera del checkout, incluidos `atta doctor --no-github`, `atta init --check` y
`atta memory`. Un job aparte en Ubuntu instala ast-grep real y corre
`tests/test_gate_astgrep_real.py` con `ATTA_REQUIRE_AST_GREP=1`: sin el binario falla en vez de saltearse.

**Prueba de navegador.** `tests/test_board_browser.py` levanta el hormiguero con jobs de ejemplo
(`tests/browser/fixture.py`) y corre `tests/browser/checks.mjs` contra un Chrome sin cabeza (vistas
Mesa y Camino, detalle, lector, «Responder», tema, sin conexión). Se **omite** (no falla) si no
encuentra Chrome o Node ≥ 22. Chrome se busca en `ATTA_CHROME` (ruta a un binario; una ruta que no
existe fuerza la omisión), en las rutas habituales de macOS y Windows y en el `PATH`
(`google-chrome`, `chromium`, `chromium-browser`); Node, en el `PATH`. Se corre sola con
`python -m unittest tests.test_board_browser -v`.

Para verificar las plantillas de los agentes: `python atta/templates/claude/check_templates.py`.

### Convenciones

- Python 3.10+ solo con biblioteca estándar, `pathlib`, nada exclusivo de Unix.
- Test primero: cada regla con su test, y cada rechazo verifica que no cambió ningún archivo.
- Código y commits en inglés (Conventional Commits); lo que ve el usuario, en español.
- Ramas de feature desde `develop`; PR contra `develop`. Nunca contra `main`.

---

## 16. Solución de problemas

### «El Filtro no pasó: el worktree tiene cambios sin commitear»

Hay cambios reales sin commitear en el worktree del job (míralos en `## Worktree` de `checks.md`):
la Cortadora debe commitearlos o descartarlos. Los archivos que generan los checks
(`__pycache__/`, `*.egg-info/`, `.pytest_cache`…) ya no cuentan: el Filtro los borra y los lista en
`## Archivos generados por los checks`; agrégalos al `.gitignore` para que no se creen en el árbol.
Si el motivo es «los checks modificaron archivos rastreados por git», un check reescribe archivos
del repo (formateador sin `--check`): cámbialo en `atta/checks.json`.

### «Otra sesión está mergeando o sincronizando hacia «develop»»

Otra sesión (o un `atta work` en otra terminal) tiene el lock de merge de esa rama base
(`atta/jobs/.locks/base-develop.lock`) y no lo soltó en 300 s. Salió `3` y no cambió nada: el job
sigue en su etapa (el conductor lo reintenta solo en la vuelta siguiente). Espera a que termine esa sesión y repite `atta merge <job>`. Los locks se sueltan
solos si el proceso muere; no hay que borrar el archivo. «El checkout principal está ocupado por otra
operación de git» es lo mismo para `atta/jobs/.locks/git.lock` (60 s).

### «lo tomó otra fábrica (<id>)» sobre un issue que es mío

Si ese id era de esta fábrica, perdiste `atta/jobs/.factory` (se creó otro id y los comentarios
viejos parecen ajenos). Escribe ese id en `atta/jobs/.factory` y vuelve a intentar; `atta doctor`
da la misma pista. Si el id es de verdad de otra fábrica, apágala (§7.2). Si `atta/jobs/.factory`
existe pero no se puede leer, Atta falla con un error en vez de reemplazarlo: arregla el archivo. En
un flujo que ya hizo su trabajo (por ejemplo después de un merge) un error al leer el id no lo
rompe: Atta firma con el marcador viejo y avisa por stderr.

### Un job quedó en `needs-human` por configuración

Corrige `atta/checks.json` (o `sgconfig.yml` y sus reglas) en el checkout principal: `atta next`
detecta que cambió desde la falla y vuelve a correr el Filtro solo, sin gastar ronda.

### El panel «te necesita» no muestra la causa o un botón no aparece

- **«La colonia necesita una decisión» (`unknown`)**: el hormiguero no encontró un artefacto escrito
  desde que el job entró en la etapa que lo escaló (por ejemplo, el job se movió a mano con
  `atta advance <job> needs-human`). Abre el detalle del job y decide con `atta feedback`.
- **Falta «Reintentar el Filtro»**: solo se ofrece cuando el Filtro se detuvo por configuración o
  por una base en rojo (`gate_failure` en `GET /api/jobs`). Si las rondas se acabaron, responde o
  rechaza.
- **«Reintentar la entrega» sale inactivo**: el motivo está al lado (por ejemplo, el worktree cambió
  desde el Filtro o no hay una aprobación archivada); corre `atta handoff <job>` a mano para ver el
  mismo error completo.
- **Un botón responde `409`**: el job ya no estaba en `needs-human` (lo movió el conductor u otra
  persona). Recarga la página.
- **El panel muestra una pregunta de una vuelta anterior**: no debería; solo cuentan los
  artefactos escritos desde la entrada a la etapa que escaló. Si pasa, revisa la fecha de los
  archivos del job (`ls -l atta/jobs/<job>`), que el reloj no esté desfasado.

### Comenté en el issue o en el PR de un job en `needs-human` y no pasó nada

Solo cuenta un comentario del operador (la cuenta de `gh` que opera Atta, `gh api user --jq .login`)
o de la persona que pidió el ticket, si tiene permiso de escritura en el repo, escrito
después de que el job entrara en `needs-human`, que no lleve el marcador `<!-- atta factory=<id> -->` (ni el viejo `<!-- atta -->`) y que
esté en el issue o en el PR del job. Revisa que `gh auth status` muestre esa cuenta (si Atta no
puede saberla, no aplica nada) y que no lo hayas escrito antes de la escalada. Corre `atta queue` o
`atta refresh <job>`. Si un comentario no cuenta, responde con `atta feedback` o el cuadro «Responder».

### «Pon al día el checkout principal» (un job espera en intake, spec o spec-review)

`atta next` responde `wait` en esas etapas cuando el checkout principal no está al día, para no
gastar agentes leyendo código viejo. Según el motivo:

- **«está atrás de origin/develop … Pon al día el checkout principal: git fetch origin && git merge
  --ff-only origin/develop»**: corre ese comando, o `atta queue` (lo hace solo).
- **«git se niega porque entrarían cambios sobre archivos que editaste sin commit (…)»**: haz
  commit o stash de esos archivos, o revierte los cambios, y corre `atta queue`. Los archivos que
  no chocan no frenan nada (por ejemplo tu `atta/checks.json` local).
- **«divergió de origin/develop»**: tienes commits locales en `develop` que origin no tiene.
  Atta no fuerza nada: muévelos a una rama, o alinea `develop` con `origin/develop` tú mismo.
- **«El checkout principal está en «otra-rama»»** / HEAD suelto: `git switch develop`.
- **«No pude traer origin (…)»**: revisa la red o el acceso al remoto; se reintenta en la
  próxima vuelta o en el próximo `atta queue`.

### Antes de correr: `atta doctor`

Antes de la primera corrida (y cuando algo falle) corre `atta doctor` en la raíz del proyecto. No
cambia nada; revisa, en orden:

| Revisión | Si falla |
|---|---|
| `atta` y `atta-board` en el `PATH` | `✗`: agrega la carpeta `Scripts` de ese Python al `PATH` o `pipx ensurepath` (sin `atta` el hook del guard no bloquea nada) |
| Python de Atta con pip | `⚠`: para actualizar usa `pipx` o un Python con pip |
| Repo git, `atta/config.json` válido, `atta/checks.json` con al menos un check | `✗`: sin checks el Filtro siempre falla (sección 4.2). Con un `profile` desconocido: «Quítalo con atta profiles clear en tu terminal o borra «profile» de atta/config.json.» |
| El shell y el primer comando de cada check de `atta/checks.json` en el `PATH` (F4.x; la misma búsqueda que el Filtro, sección 9) | `⚠`: el Filtro se detiene por configuración (`needs-human`, sin gastar ronda); instálalo o corrige `atta/checks.json` en el checkout principal |
| Si tu `config.json` no define `routing_matrix`: el routing por defecto cambió (modelos por riesgo, F4) | `⚠`: con `"routing_matrix": true` aceptas la matriz y con `false` conservas el routing de antes (solo una persona edita ese archivo); `atta models` muestra el efecto |
| Si tu `config.json` tiene un `routing` propio, que incluya al Rastreador en riesgo alto | `⚠`: si nunca lo editaste, borra la clave `routing`; si es tuyo, agrega el reviewer `rastreador` (T3) a `high` |
| Si hay `sgconfig.yml`, el binario `ast-grep` (o `sg`) en el `PATH` | `⚠`: sin él el Filtro falla por configuración; instálalo o quita `sgconfig.yml` del checkout principal |
| Remoto `origin` y `origin/develop` | `✗`: Atta integra solo en `develop`; créala en `origin` |
| Checkout principal en `develop` | `✗`: «Atta lee checks.json y las reglas desde develop. Corre: git switch develop» (en `main` el Filtro lee otro `checks.json`) |
| `gate.baseline` (H3): el modo y el último resultado de los checks sobre el `origin/develop` local (no corre nada ni usa la red) | `⚠` si esa base está en rojo: deja `develop` en verde y corre `atta baseline --refresh`; sin resultado dice «sin chequear» (`ok`) |
| `gate.baseline` con archivos sin seguimiento tras los checks | `⚠`: «Los checks dejan archivos sin seguimiento: … Agrégalos al .gitignore.» (corre `atta baseline --refresh` después) |
| `gate.red_base` (P1): el modo (`warn` si tu `config.json` no define la clave) | `ok`, con la nota «es el valor por defecto, nuevo» y cómo cambiarlo; nunca `⚠` |
| Checkout principal al día con `origin/develop` | `⚠`: `git pull --ff-only origin develop` (el Filtro lee `checks.json` de ahí) |
| `gh` instalado, con sesión y con acceso al repo (`gh repo view`) | `✗`: `gh auth login`, o `gh auth switch -u <usuario>` a la cuenta con acceso, o `atta account link github <usuario>` para fijarla al proyecto |
| Cuenta de GitHub enlazada al proyecto (solo si hay enlace; sección 7.4): «cuenta de GitHub del proyecto: <usuario> (enlazada)», y las revisiones de `gh` y `git` corren con ella | `✗`: sin sesión en `gh` (`gh auth login` con esa cuenta o `atta account unlink github`), no ve el repo o no puede escribir en él (`atta account link github <otro>`); `⚠`: `origin` por SSH (git empuja con la llave SSH, no con la cuenta) |
| Labels de Atta en el repo (incluidas `atta:needs-review` y `atta:ratchet`) | `✗`: corre `atta init` en tu terminal (crea las que faltan) |
| Los 12 agentes, el skill, `.claude/commands/atta.md` y el hook `atta guard` | `✗`: corre `atta init` en tu terminal |
| `AGENTS.md` en la raíz del proyecto (M2 J5) | `⚠`: «falta AGENTS.md en la raíz del proyecto»; corre `atta init` (lo crea sin tocar lo tuyo). Si existe no imprime nada |
| `claude --version` | `⚠`: instala Claude Code |
| `scope.enforce` en `atta/config.json` | `⚠`: «El alcance FILES: solo avisa: los cambios fuera del spec llegan al merge.» Actívalo con `atta settings set scope.enforce true` (los proyectos nuevos de `atta init` ya lo traen en `true`) |
| Lecciones casi repetidas en `atta/memory/lessons.md` (mismo criterio que la cosecha) | `⚠`: «Hay N lecciones casi repetidas en atta/memory/lessons.md: la cosecha ya las agrupa; revisa y une las viejas.» (con una sola: «Hay 1 lección casi repetida en atta/memory/lessons.md: la cosecha ya la agrupa; revísala y únela con la vieja.») N cuenta las que sobran de cada grupo; no cambia el código de salida |
| Lecciones con `Veces` 3 o más | `⚠`: «N lecciones se repitieron 3 veces o más: conviértelas en un check o una regla ast-grep (atta/checks.json).» (con una sola: «1 lección se repitió 3 veces o más: conviértela en un check o una regla ast-grep (atta/checks.json).») (una lección repetida debe volverse check) |
| `atta/checks.json` o `atta/config.json` con cambios sin commitear o sin seguimiento en el checkout principal (`git status --porcelain`; sin aviso fuera de un repo git) | `⚠`: «atta/checks.json tiene cambios sin commitear: los jobs corren los checks de origin/develop, no los tuyos.» (para `config.json`: «…corren la configuración de origin/develop, no la tuya.»; usa tu rama de integración). Commitéalo en `develop` o descarta el cambio; no cambia el código de salida |
| Ningún check de `atta/checks.json` parece de lint (nombre o comando con `ruff`, `flake8`, `pylint`, `eslint`, `biome`, `golangci`, `clippy`, `rubocop` o `lint`) y `sgconfig.yml` no tiene archivos de reglas | `⚠`: «El Filtro solo corre tests: no hay lint ni reglas ast-grep.» Agrega un check de lint (por ejemplo, `ruff check .`) o reglas ast-grep en `sgconfig.yml` (`ruleDirs`) |
| Ningún `.github/workflows/*.yml` ni `*.yaml` | `⚠`: «No hay CI: la calidad depende solo del Filtro local.» Genera uno con `atta init --ci` |
| Commits de primer padre entre los últimos 50 de `origin/<rama de integración>` (sin el commit raíz) que no son un merge de una rama `atta/*` (mensaje `Merge pull request #n from <dueño>/atta/<job>` o `Merge branch 'atta/<job>'`; el prefijo es `branch_prefix`) | `⚠`: «3 commits en develop no vienen de un job de Atta (el último: <sha7> <asunto>).» Pasa los cambios por un issue con la etiqueta `atta`. Un `merge_method` `squash` o `rebase` no deja el nombre de la rama, así que esos commits también se cuentan. Callado sin `origin/<rama>` |
| Archivos al día con la versión instalada (como `atta init --check`) | `⚠`: `atta init --force` |

```text
> atta doctor
Atta doctor: C:\code\mi-app
✓ atta está en el PATH (C:\Python311\Scripts\atta.exe)
…
✓ atta/checks.json tiene 2 checks
⚠ No se encontró el comando «ruff» en el PATH de este equipo (check «lint»): el Filtro no va a correr (needs-human)
    → Instálalo o corrige atta/checks.json en el checkout principal.
…
✗ faltan labels de Atta en el repo: atta:needs-review, atta:ratchet
    → Corre atta init en tu terminal: crea las labels que faltan.
…
Resumen: 18 bien, 1 aviso, 1 falla.
Corrige lo marcado con ✗ antes de correr /atta.
— Atta
```

### Síntomas

| Síntoma | Causa y solución |
|---|---|
| No sé si el proyecto está listo, o algo falla y no sé qué | `atta doctor`: cada `✗` trae cómo arreglarlo |
| `atta doctor` avisa «atta/memory/lessons.md es el formato viejo de las lecciones» | Desde M2 J2 las lecciones van una por archivo en `atta/memory/lessons/<nombre>.md` y viajan en el PR de cada job. No hace falta convertirlo a mano: el próximo `atta merge` o `atta handoff` lo convierte en el commit de la espina y, mergeado el PR, lo renombra a `lessons.md.migrated`. Si ya lo convertiste, bórralo o muévelo |
| «El Filtro no pasó: el diff toca rutas protegidas (`atta/journal/…`, `atta/memory/lessons/…`)» | Ese commit no es el de la espina: solo se exime el commit cuyo SHA la espina guardó en `job.json` (`spine_commit`/`spine_commits`), con el trailer `Atta-Spine: journal` y tocando solo esas dos carpetas; un agente o una persona que los toque a mano, o que edite esos archivos después, falla como cualquier ruta protegida. Quita esos cambios de la rama (los vuelve a escribir la espina) |
| «el .gitignore del proyecto ignora atta/journal o atta/memory/lessons» (aviso del merge o de `atta doctor`) | La espina no puede commitear la memoria del job. Quita esa línea de `.gitignore` (solo `/atta/jobs/` y `/.worktrees/` deben ignorarse) y repite `atta merge`; no se escribió nada |
| `atta queue` dice que no pudo poner al día el checkout principal y nombra archivos de `atta/journal/` o `atta/memory/` | Tienes cambios sin commitear sobre un archivo versionado de la espina que el PR también cambió (p. ej. una lección que editaste a mano). Haz commit o stash de ese archivo y corre `atta queue`. El ratchet ya no escribe en archivos versionados. Un archivo **sin versionar** de esas carpetas que el PR trae ya no frena nada: Atta borra la copia (la del `lessons.md` viejo la renombra a `lessons.md.migrated`) antes del avance rápido, y solo si la ruta es exactamente la que el PR agrega |
| `atta doctor` avisa «tu routing propio no incluye al Rastreador en riesgo alto» | Tu `atta/config.json` copió el routing antes de F3. Si nunca lo editaste, borra la clave `routing` para usar el de fábrica; si es tuyo, agrega `{"reviewer": "rastreador", "lenses": ["adversarial"], "tier": "T3"}` a `high` |
| Claude Code dice «Unknown command: /atta» | Falta `.claude/commands/atta.md` (`atta doctor` lo marca): corre `atta init` |
| `atta handoff` no pudo poner `atta:needs-review` | La label no existe en el repo (`atta doctor` la marca): corre `atta init` sin `--no-github` |
| Después de actualizar Atta los agentes se comportan como antes | Los archivos del proyecto quedaron atrás: `atta init --check` los lista y `atta init --force` los pone al día |
| `No module named pip` al instalar | El `python` del `PATH` no tiene pip (por ejemplo, un venv sin pip). Usa `py -m pip install …` en Windows, otro Python con pip, o `pipx` |
| «El término 'atta' no se reconoce…» / `atta: command not found` | La carpeta de scripts no está en el `PATH`: con pipx, `pipx ensurepath`; con pip en Windows, agrega la carpeta `Scripts` de ese Python. Abre una terminal nueva |
| El guard no bloquea nada | Claude Code no encuentra `atta` (mismo arreglo de arriba) o falta el hook: `atta doctor` dice cuál; corre `atta init` y revisa `.claude/settings.json` |
| `atta queue` sale vacío justo después de ponerle la label a un issue | El índice de búsqueda de GitHub tarda unos segundos: vuelve a correrlo |
| `gh` responde «Could not resolve to a Repository» o no ve un repo privado | La cuenta activa de `gh` no tiene acceso (`atta doctor` lo marca): `gh auth status` y `gh auth switch -u <usuario>` a la cuenta correcta |
| `atta init` sale con `1` | Un aviso de GitHub: falta `develop` en `origin` o no se pudo crear una label. Los archivos sí se crearon; arréglalo y vuelve a correrlo |
| `atta init` sale con `2` | `.claude/settings.json` no es JSON válido: corrígelo; no se cambió nada |
| Todo comando sale `2` con «profile «X» no existe» | `atta/config.json` nombra un perfil que no existe: corre `atta profiles clear` en tu terminal (el único comando que corre así) o borra `profile` del archivo |
| `atta models set`, `atta profiles use` o `atta settings set` dicen «corre atta init primero» | La carpeta no tiene `atta/config.json`: corre `atta init`; no se creó nada |
| `atta status` dice «No hay jobs.» y sí hay | Estás fuera del proyecto, o `--project` / `ATTA_PROJECT` apuntan a otra carpeta |
| Un job sigue en `needs-info` aunque el autor respondió | `atta queue` lo retoma cuando el autor comenta **después** de la pregunta de la Exploradora y hay cupo; si no, corre `atta refresh <job>` a mano (con el conductor en marcha, pausa antes: `atta work --pause`) |
| `atta start` rechaza el issue | Lee el motivo: ya tiene job (si está `rejected`, usa `atta reopen <issue>`), sin cupo, cerrado, sin la label `atta`, con una label de espera, un «Depende de #n» sin mergear («#9 depende de #7, que todavía no está mergeado: no lo arranco.»; mergea o cierra el bloqueador), un conductor `atta work` en marcha (pausa con `atta work --pause`) o, con `gate.baseline: enforce`, la base en rojo (§7.2) |
| Un job quedó `rejected` y quiero relanzar el issue | `atta reopen <issue>`: archiva el job en `atta/jobs/.archive/` y crea uno nuevo con el issue releído. No muevas la carpeta a mano. Se niega si `start` se negaría (issue cerrado, sin la label `atta`, dependencias, cupo, conductor en marcha) y con jobs que no están `rejected` (§7.2) |
| `/atta` se detuvo en un job | Un comando salió con `2`, o un agente terminó sin escribir su artefacto: lee el error que muestra y `atta next <job>` |
| Claude Code pide permiso o una revisión antes de cada cambio | No viene de Atta: los agentes de la colonia no usan RDD ni consentimiento por cambio; trabajan en su worktree bajo el guard, el Filtro y el merge seguro. Si tu entorno agrega ese flujo, desactívalo en ese clon si quieres que la colonia corra sola |
| En un checkout de Atta, PowerShell no reconoce `atta` | Sin el comando global, usa el lanzador con prefijo: `.\atta <comando>` |
| PowerShell: «Falta una expresión después del operador unario '-'» | Se copió el guion de una lista: el comando empieza en `atta` |
| `./atta.sh: Permission denied` | `chmod +x atta.sh` |
| El Filtro falla con «no tiene checks» | `atta/checks.json` está vacío a propósito (`atta doctor` lo marca): agrega los checks del proyecto. Si en `origin/develop` sí tiene checks, el checkout principal está en otra rama (p. ej. `main`): `git switch develop` |
| El Filtro falla con «El checkout principal está en «main»…» | Atta lee `checks.json` y las reglas del checkout principal: corre `git switch develop` ahí |
| El Filtro falla con «No se encontró el comando «X» en el PATH de este equipo…» | El primer comando de ese check no existe en esta máquina (`atta doctor` lo avisa): instálalo o corrige `atta/checks.json` en el checkout principal (por ejemplo `python3` en vez de `python`) y corre `/atta run`; no gastó ronda |
| Un job quedó en `needs-human` por una falla de configuración del Filtro (`KIND: config`) | No gastó ronda. Corrige lo que dice `checks.md` en el checkout principal (nunca le pidas a la Cortadora que toque `atta/`) y corre `/atta run`: el Filtro vuelve a correr en la misma ronda |
| El Filtro rechaza `--base` | La base no existe, es igual a `HEAD` o no comparte historia: usa `origin/develop` tras un `git fetch` |
| «el worktree tiene cambios sin commitear» | Commitea o descarta los cambios del worktree antes de correr el Filtro |
| `atta comment` dice que el archivo no es UTF-8 | Guárdalo en UTF-8 (en PowerShell 5: `Set-Content -Encoding utf8`) |
| La hormiga se ve con símbolos raros | Usa `ATTA_ASCII=1` o una terminal con Unicode (Windows Terminal) |
| No quiero animación | `ATTA_NO_ANIM=1` o `NO_COLOR=1` |
| El dashboard muestra «Carpeta ignorada: … es un enlace» | Hay un symlink, junction o hardlink en `atta/jobs`; el tablero no lo sigue a propósito |

---

## 17. Hoja de ruta y documentos

| Fase | Contenido |
|---|---|
| **F1** ✅ | Espina, Filtro, router, ramas, CLI, dashboard, CI |
| **F2** ✅ | Herramienta instalable, `atta init`, la colonia en Claude Code, comando `/atta`, guard de herramientas, flujo con GitHub y merge a `develop`, con corridas reales de punta a punta en el sandbox |
| **F2.x** ✅ | Operación: `atta doctor` y `atta init --check` |
| **F2.y** | Configuración interactiva: menús `/atta:*` dentro de Claude Code para modelos, entrega, rondas, labels, riesgo y alcance |
| **F3** ✅ | Calidad determinista: riesgo por reglas, Refutador, corrección acotada, Rastreador, memoria con la Cultivadora, ast-grep, alcance del diff y frescura en el Filtro, contrato de `build.md`, plantilla de PR y tope de la Vigía |
| **F3.x** ✅ | Issue `atta:ratchet` por lección mecanizable vista en 2 o más jobs (K1, sección 8 paso 18); diff antes y después del sync (K7), conflictos de sync y `CONFLICTING` en `awaiting-merge` resueltos por la Cortadora (sección 8.3) |
| **F4** | Ruteo de modelos por etapa, riesgo e intento; revisor con modelo distinto al de la Cortadora; Reina determinista en riesgo bajo |
| **F4.x** ✅ | Pendientes de las corridas F4 y F3.x: `untested` ignora cambios de solo comentarios o docstrings, rutas absolutas de hallazgos relativas al proyecto, espera por `BLOCKED-BY` aparte (`blocked_s`), criterios de `spec.md` tal cual en `build.md`, tier del modelo usado en los eventos, comando faltante de un check como falla de configuración (y aviso en `atta doctor`), archivo de respuesta en la carpeta temporal del sistema. Falta la corrida en el sandbox |
| **F5** | Pi como segundo runtime para etapas baratas |
| **A1, A3** ✅ | Conductor autónomo `atta work` (sin orquestador LLM sobre Claude Code) y marca «sin avance» en `status`, `queue`, `doctor` y el hormiguero (`odd/tasks/a3-conductor.md`) |
| **U4-U10, U12, U13** ✅ | Backlog de uso ([`docs/PLAN.md`](PLAN.md) §6.8): hormiguero de dos vistas Mesa y Camino con lector de altura completa y pruebas de navegador (U5); costo de cada corrida del conductor (U6); un deny del guard es un aviso y los jobs detenidos se ven en el hormiguero (U7); base en rojo distinta de las fallas del job, `KIND: base` (U8); contrato de `## Acceptance` que tolera líneas que no son criterios (U12); dependencias «Depende de #n» del cuerpo del issue, `atta queue --plan` y la skill `atta-ticket` en modo plan, repo esneyder/atta-skills (U4); un solo conductor por checkout que bloquea los comandos que crean o modifican jobs (U9); Ctrl+C que deja terminar lo que corre (U10); `python -m tests.run_parallel` (U13; también lo usa el CI, con `test_flow` partido en módulos por tema). También: la regla opcional `gate.bugfix_red`, `atta feedback`, «Responder» en el hormiguero, reintento cuando un reviewer o la Cortadora no escriben su artefacto, y la skill `atta-ticket` (§5.6) |
| **U3** ⏳ y **U1, U2, U11** ✅ | Pendiente, a revisar: hormiguero en la nube (U3). Hechos: un comando que deja todo corriendo como servicio (U1), un hormiguero para varios proyectos (U2) y el aviso cuando un job espera a una persona (U11) |
| **F6-F7** | Benchmark y conductor sin orquestador LLM sobre Pi |

- Plan de construcción: [`docs/PLAN.md`](PLAN.md)
- Arquitectura y diseño: [`docs/design/arquitectura.md`](design/arquitectura.md)
- Identidad de marca: [`brand/README.md`](../brand/README.md)
- Diseños del hormiguero: [`design/hormiguero/`](../design/hormiguero/)
- Seguimiento de F1: [`odd/tasks/f1-espina.md`](../odd/tasks/f1-espina.md)
- Seguimiento de F2: [`odd/tasks/f2-colonia.md`](../odd/tasks/f2-colonia.md)
- Seguimiento de F3: [`odd/tasks/f3-calidad.md`](../odd/tasks/f3-calidad.md)

Licencia: [MIT](../LICENSE).
