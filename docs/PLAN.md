# Atta: plan de construcción

> Tu colonia de agentes de software. Fuente de diseño: [`docs/design/arquitectura.md`](design/arquitectura.md).
> Identidad: [`brand/README.md`](../brand/README.md).
> Estado: F0, F1, F2, F2.x, F3 y F3.x hechas (F3.x validada en el sandbox: issue `atta:ratchet` #39, `odd/tasks/f3x-sync-ratchet.md` L11); F4 y F2.y hechas y validadas en el sandbox (los pendientes de `odd/tasks/f2y-config.md` L6, L10-L11 y de `f4x-pendientes.md` L9 cerrados en `odd/tasks/f2y-advisories.md`, con chequeo en terminal del sandbox); F4.x hecha y validada en el sandbox (`odd/tasks/f4x-pendientes.md` L12-L13; S2 y S7 cubiertos por tests); A1 y A3 hechas en la rama `feat/a3-conductor` (conductor `atta work` y aviso «sin avance», `odd/tasks/a3-conductor.md`; sin correr aún en Windows ni con errores reales de cuota o red de `claude`). U1 y U2 hechas en la rama `feat/u1-u2-maquina` (`atta watch` y `atta-board --machine`, `odd/tasks/u1-u2-maquina.md`; el servicio no se ha corrido aún en un Linux ni un Windows reales). Atta se escribe desde cero.

## 1. Concepto aplicado a la arquitectura

La metáfora de la colonia no es solo marca: calza 1:1 con el diseño y se usa para nombrar lo que ves.

| Colonia | Atta | Pieza técnica (código, comandos) |
|---|---|---|
| Hormiguero | El repositorio | repo + worktrees `.worktrees/<job>` |
| Hojas que llegan | Issues | label `atta` |
| Caminos de feromona | El pipeline | espina determinista (`atta/bin/job.py`, después `conductor`) |
| Jardín de hongos | El código **y la memoria cultivada** | código + `atta/memory/` (lecciones del ratchet) |
| Exploradora | Evalúa, acota, mide riesgo | `intake` |
| Guía | Marca el camino | `spec-writer` |
| Vigía | Revisa el spec contra el código real (riesgo medio/alto) | `spec-review` |
| Cortadora | Trabajo pesado | `builder` |
| Filtro | Hojas contaminadas no entran | `gate` (script, sin LLM) |
| Jardineras | Calidad y detalle | `reviewer-code`, `reviewer-ux`, `reviewer-ui` (lentes 4R) |
| Soldado | Defiende el hormiguero | `reviewer-security` (lente de riesgo) |
| Reina | Decide qué entra | `approver` (regla determinista en riesgo bajo, LLM en medio/alto) |
| Cultivadora | Cultiva la memoria | `ratchet`: convierte los `PREVENTION:` en lecciones o reglas ast-grep |

Las cortadoras reales cultivan hongo con las hojas: el **ratchet** es exactamente eso, cada revisión
alimenta la memoria que hace más fuerte a la colonia.

## 2. Convenciones de identidad

- **Idioma:** español para todo lo que ve el humano (comentarios del bot en issues y PR, dashboard, docs de
  uso), con la voz de la marca: directo, cálido, frases cortas. Ej.: «Tres rondas sin pasar el filtro. Te
  lo dejamos a ti.»
- **Inglés para lo técnico:** código, identificadores, nombres de archivo, commits y **tokens de contrato**
  (`DECISION: ACCEPT`, `VERDICT: PASS`, `GATE: FAIL`, `STATUS: READY`). Los tokens nunca se traducen: son
  la interfaz máquina-máquina.
- **Nombres técnicos:** comandos `/atta run [n]` y `/atta <texto>`; CLI `atta`; labels `atta`,
  `atta:needs-info`, `atta:needs-human`, `atta:ratchet`; ramas `atta/<job>`; carpeta `atta/`; marcador
  `<!-- atta -->` en comentarios del bot.
- **Dashboard (el "hormiguero"):** usa `brand/tokens.css`. Estados: en curso → `chicamocha`,
  aprobado/merge/filtro pasado → `hoja`, necesita humano → `culona`, **siempre con ícono o palabra además
  del color**. Avatares de agentes con la forma hoja (`radius-hoja`). Tipografías Bricolage Grotesque /
  IBM Plex Sans / IBM Plex Mono.
- **Mensajes del bot** firmados por rol: «La Exploradora aceptó el issue #12 (riesgo bajo).», «El Filtro
  no pasó: 2 tests fallan.», «La Reina lo deja en tus manos: …».

## 3. Política de ramas

Atta integra siempre en `develop` y tiene `main` prohibida para merge, push y despliegue. Se aplica en
código (config con `forbidden_branches`, verificación de la base del PR, guard de push, preflight), no solo
en prompts. Detalle en la sección 12 de [`arquitectura.md`](design/arquitectura.md).

## 4. Multiplataforma

Atta funciona en Windows, macOS y Linux: espina en Python 3.10+ solo con stdlib, lock portable, `pathlib`,
`atta/checks.json` con shell por sistema, hooks en Python o TypeScript y CI en los tres sistemas. Detalle
en la sección 13 de [`arquitectura.md`](design/arquitectura.md).

## 5. Principios de ingeniería

1. Espina determinista dueña del estado; los agentes solo juzgan y escriben un archivo con veredicto en la
   primera línea.
2. Lo mecanizable es script, no prompt (Filtro, merge, sync, alcance, ratchet → reglas).
3. Profundidad proporcional al riesgo: carril rápido para `low`.
4. Modelo por etapa × riesgo × intento; el revisor nunca es el modelo que construyó.
5. Velocidad medida: `events.jsonl` con duración, modelo, tokens y costo por etapa.
6. Memoria local versionada (`atta/memory/`), Engram opcional; artifacts de proveedores solo como export.
7. Runtime intercambiable: Claude Code primero, Pi como segundo runtime.

## 6. Fases

| Fase | Contenido | Runtime | Salida verificable |
|---|---|---|---|
| **F0 Fundación: repo, marca, diseño y plan** ✅ | Repo `atta`, marca en `brand/`, [`arquitectura.md`](design/arquitectura.md), este plan | — | Repo con marca, diseño y plan |
| **F1 Espina propia, identidad y ramas** ✅ | Escrita desde cero en Python 3.10+ solo con stdlib: máquina de estados con transiciones legales, job store en `atta/jobs/<id>/` (único escritor de `job.json`), Filtro con `atta/checks.json` fail-fast, router por riesgo, CLI `atta`. Multiplataforma completo (lock portable, `pathlib`, sin herramientas Unix-only). `events.jsonl` con tiempos y costo no bloqueante; título del issue citado; `protected_paths` (`atta/**`, `.claude/**`, `.pi/**`, `.github/workflows/**`); contadores separados y tope global (K13). Política de ramas en código (`develop`, `main` prohibida). Mensajes del bot en español con la voz de marca. CI en Windows, macOS y Linux | — | Tests de la espina verdes en los tres sistemas; un PR con base `main` es rechazado |
| **F2 Colonia en Claude Code** ✅ (corridas reales en el sandbox: self-merge, merge reanudado y handoff con merge humano; PR #9 a `develop`, ver [`f2-colonia.md`](../odd/tasks/f2-colonia.md)) | Definiciones propias de los roles (Exploradora, Guía, Cortadora, Jardineras, Soldado, Reina), comando `/atta`, guard de herramientas en Python, dashboard con tokens y logo; **fixtures propios** (jobs ficticios en español, uno por camino: aceptado y mergeado, rechazado, filtro fallido, escalado) | Claude Code | Los fixtures se ven en el dashboard; un issue de prueba llega a PR contra `develop` |
| **F2.x Operación** ✅ (hecha dentro de F3 T1) | `atta doctor` (G1), `atta init --check` (G2) | Claude Code | `atta doctor` detecta cada tropiezo de la corrida real de F2 |
| **F2.y Configuración interactiva** ✅ | Menús seleccionables para modelos, entrega, rondas, labels, riesgo y alcance (§6.2). *Hecho (`odd/tasks/f2y-config.md`): `/atta:config`, `/atta:models`, `/atta:profiles`, `/atta:delivery`, `/atta:rounds`, `/atta:risk` y `/atta:labels`; el guard responde `ask` (la persona aprueba el comando exacto) en sesiones que preguntan y `deny` en las demás; perfiles `economico`/`equilibrado`/`calidad`; el hormiguero sigue de solo lectura. Advisories cerrados ([`f2y-advisories.md`](../odd/tasks/f2y-advisories.md)): un `profile` desconocido falla cerrado con la salida `atta profiles clear` (pista también en `atta doctor`), `"profile": null` es «sin perfil», `atta profiles` muestra la línea `Vigente:` con el origen real, los comandos que escriben la configuración piden `atta init` antes (salen `2` sin crear nada) y el guard da `ask` solo a la escritura que el CLI acepta.* | Claude Code + terminal | Cambiar cualquier configuración sin escribir claves ni valores a mano |
| **F3 Calidad determinista (Kernia + gentle-ai)** ✅ (mecanismos probados en el sandbox, docs y CI al día, ver [`f3-calidad.md`](../odd/tasks/f3-calidad.md); **F3.x hecha** ([`f3x-sync-ratchet.md`](../odd/tasks/f3x-sync-ratchet.md)): diff antes/después de sync (K7) y el issue `atta:ratchet` de K1) | Ratchet `PREVENTION:` + Cultivadora + `atta/memory/` (K1) como **tema que evoluciona** (G9), `CHANGES` sin hallazgos rechazado (K12), ast-grep bloqueante en el Filtro (K4), alcance del diff `FILES:` (K8), merge `--match-head-commit` (K6), preflight de frescura (K14), plantilla de PR (K16), checklist núcleo corto (K2); **riesgo por reglas** con la lista de alto riesgo (G3), **Refutador** antes de bloquear (G4), **corrección acotada** (G5), **Rastreador** adversarial en riesgo alto (G6), reporte estructurado de la Cortadora (G10), criterios de aceptación citados textualmente (G11), presupuesto de contexto por agente (G12) | Claude Code | Cada mecanismo con su test de rechazo; menos rondas por job |
| **F4 Ruteo y velocidad** ✅ | Router para todas las etapas (tiers T0-T3, matriz etapa×riesgo, escalera por intento, independencia de modelo), lentes por riesgo, Reina determinista en `low`, Vigía en medio/alto (K10), dependencias `BLOCKED-BY` en la cola (K5; desde U4 también «Depende de #n» del cuerpo del issue), timeouts por etapa; **cadenas de fallback de modelos** en `atta models` (G7); orquestador de `/atta` en Haiku (G8). *Implementado (`odd/tasks/f4-ruteo.md`): Reina por regla en `low` con caída a la Reina LLM ante cualquier duda; matriz conservadora (`routing_matrix`, aviso de `atta doctor`); Cortadora escala desde la ronda 2; `BLOCKED-BY` en cola y en `atta next`; `stage_timeouts_s`; cadenas de fallback por tier que nunca suben de costo (`atta models fallback`, `atta model-failed`). Validado en el sandbox (issues #14-#21 y #30).* | Claude Code | Job `low` sin LLM en la Reina; tiempos por etapa en el dashboard |
| **F4.x Pendientes de las corridas F4 y F3.x** ✅ (validada en el sandbox: S1, S3-S6 en vivo, S2 y S7 por tests, ver [`f4x-pendientes.md`](../odd/tasks/f4x-pendientes.md)) | `untested` ignora cambios de solo líneas vacías, comentarios o docstrings `.py` (mismo AST), con comentarios con efecto y archivos dudosos contando como código (G3; con `f2y-advisories.md`, también las expansiones de shell multilínea y `//sys`/`//sysnb` de Go); rutas absolutas de hallazgos dentro del proyecto o su worktree como relativas (lecciones y corrección acotada, G5/G9); espera por `BLOCKED-BY` en `blocked_s`, fuera de `duration_s`, y «bloqueado» aparte en el hormiguero; criterios «…» de `spec.md` exigidos tal cual en el `## Acceptance` de `build.md` (G10/G11); `tier` del modelo usado en `pending_agent` y los eventos, con `chain_tier` para el fallback (G7); comando faltante de un check como falla de configuración y aviso en `atta doctor`; el skill resuelve la carpeta temporal del sistema antes de escribir la respuesta de la Exploradora | Claude Code | Los pendientes de F4 L19-L20 y F3.x L12 no se repiten en el sandbox |
| **F5 Pi como segundo runtime** | Adaptador `PiRunner` con el contrato headless (`pi --mode json`, parseo de eventos, `agent_settled`, `--no-approve`, `--tools`, `-ne`/`-e atta-guard`, versiones fijadas, contenedor); Exploradora y Jardineras en modelos no-Claude | Claude Code + Pi | Mismos issues de referencia: costo y calidad comparados |
| **F6 Benchmark** | Repo de demostración propio + issues de referencia propios; re-ejecutarlos con varias matrices de modelos; `atta models report` (S12); comparar **juicio doble ciego** contra un juez caro (G13). Los jobs reales resultantes pasan a ser los **ejemplos oficiales** de Atta | ambos | Tabla costo × tasa de merge × rondas × tiempo |
| **F7 Conductor sin LLM** (si F6 lo justifica) | Orquestación determinista, Cortadora multi-tier, `/atta` como comando de Pi | Pi | Un issue de punta a punta sin orquestador LLM |

Cada fase se entrega en commits de unidad de trabajo (~400 líneas) con tests y docs junto al comportamiento.

### 6.1 Lecciones de gentle-ai para Atta (backlog G1-G13)

Salen de usar gentle-ai / gentle-shell durante la construcción de Atta y de su documentación. Orden de
prioridad: G1 → G3 → G4/G5 → G7 → G6/G13.

| # | Idea de gentle-ai | En Atta | Fase | Por qué vale |
|---|---|---|---|---|
| G1 | `gentle-ai doctor` | `atta doctor`: `atta` en PATH, Python con pip, cuenta de `gh` con acceso al repo, `origin/develop`, labels, hook instalado, `checks.json` no vacío, versión de Claude Code y `/atta` registrado | F2.x | Habría detectado de entrada cada tropiezo de la corrida real |
| G2 | `gentle-ai sync` (assets administrados) | `atta init --check`: avisa si los agentes, el skill o el comando del proyecto quedaron atrás de la versión instalada | F2.x | Hoy se actualiza a mano con `--force` |
| G3 | Profundidad de revisión por riesgo + lista de alto riesgo (datos irreversibles, seguridad, contratos consumidos, concurrencia, entrega/CI, cambios sin test que los detecte) | El riesgo sale de **reglas** sobre el diff además del juicio de la Exploradora; si el diff toca esas categorías, sube | F3 | Hace verificable el riesgo que decide revisores y auto-merge (T13) |
| G4 | Refutador de hallazgos graves | Un Refutador barato (Haiku, solo lectura) confirma o descarta cada `CHANGES` antes de abrir otra ronda | F3 | Cada `CHANGES` falso cuesta una ronda entera: ataca la lentitud |
| G5 | Una sola corrección acotada | La ronda de corrección solo puede tocar lo señalado por los hallazgos (alcance verificado por la espina); si no alcanza → `needs-human` | F3 | Evita quemar rondas en cambios que se desvían |
| G6 | Verificador independiente adversarial | Rol **Rastreador** (solo riesgo alto): intenta romper el cambio y reporta bypasses | F3 | En la construcción de Atta encontró bypasses que los tests no veían |
| G7 | Perfiles con cadenas de fallback (cuota, rate limit, red; no contexto) | `atta models` con `fallbacks` por tier (decisión F4 L4; nunca a un modelo más caro); el cambio queda en `events.jsonl` | F4 | Un 429 no corta el job |
| G8 | Orquestador barato (full-delegation) | `/atta` corre en Haiku: con `atta next` el orquestador ya no razona el pipeline | F4 | El orquestador era la mayor parte del costo |
| G9 | Engram: memoria como tema que evoluciona (buscar → actualizar, no duplicar) | La Cultivadora actualiza una lección existente en vez de agregar otra | F3 | `lessons.md` no crece hasta volverse inmanejable |
| G10 | Reporte estructurado de los workers (status, cambios, evidencia, riesgos, foco de revisión) | `build.md` con secciones fijas que la espina valida | F3 | La Reina revisa evidencia, no prosa |
| G11 | Specs con citas textuales (ODD) | La Guía copia tal cual los criterios de aceptación del issue | F3 | El modelo barato no «interpreta» de más |
| G12 | Presupuesto de evidencia y de contexto | Cada agente recibe solo spec + diff + lecciones relevantes, con tope | F3 | Menos tokens y menos tiempo por etapa |
| G13 | Judgment Day (dos jueces ciegos) | Soldado en riesgo alto: dos jueces baratos e independientes contra un juez caro, medido | F6 | Calidad parecida a menor costo, si el benchmark lo confirma |

**No se adopta:** el review nativo con consentimiento interactivo por candidato (choca con una fábrica
desatendida) ni la ceremonia de admisión de writers (Atta ya tiene su máquina de estados). La regla
«nunca le busques la vuelta al guard» ya está en el skill `/atta`.

### 6.2 Configuración interactiva (F2.y, hecha)

Pedido del usuario: «todo el tema de configuraciones es completo y poco practico con comandos …
necesitamos incluir un menu seleccionable para que todo lo relacionado con configuraciones, modelos,
etc sea manipulable desde la interfaz de forma mas fluida as como lo hace gentle-ai: gentle:models,
gentle:profiles, etc».

Idea: un menú por área, con la opción actual marcada y una vista previa del efecto antes de guardar.

| Comando | Qué gestiona |
|---|---|
| `/atta:config` (hub) | Entrada única: elige el área y salta a su menú |
| `/atta:models` | Modelo por tier y por rol; vista «quién corre con qué» y reglas de escalada |
| `/atta:profiles` | Perfiles guardados (por ejemplo `económico`, `equilibrado`, `calidad`) que fijan modelos y entrega de una vez, y se aplican por proyecto |
| `/atta:delivery` | Umbral de auto-merge (`none/low/medium/high`) con la tabla de qué se mergea solo |
| `/atta:rounds` | Rondas por contador, tope global, concurrencia |
| `/atta:risk` | Categorías de riesgo y alcance (`scope.enforce`, `scope.max_files`) |
| `/atta:labels` | Labels de la cola y de espera |

Decisiones:

1. **Dónde vive el menú: dentro de Claude Code** (decisión del usuario: «que el menú esté dentro del
   claude se siente más profesional»). Cada comando `/atta:*` muestra preguntas seleccionables con la
   opción actual marcada y la vista previa del efecto. La fuente de verdad sigue siendo
   `atta/config.json`; `atta settings` y `atta models` quedan como base y para uso sin Claude Code.

Preguntas abiertas (se deciden antes de implementar). **Estado (dic-2026): resueltas**; la 2 y la 4 en
F2.y (`odd/tasks/f2y-config.md`: `ask` del guard y perfiles), la 3 con el hormiguero interactivo
(`odd/tasks/hormiguero-interactivo.md`).

2. **Seguridad (L29 de F2).** Propuesta a validar: el guard responde `ask` (no `deny`) a
   `atta settings set`, `atta models set` y `atta init` cuando el comando viene del menú, así
   Claude Code le pide al humano que apruebe ese comando exacto y el modelo no puede aplicarlo solo.
   Hay que verificar cómo se comporta `ask` en los modos de permisos que omiten confirmaciones.
   Alternativa: el menú solo prepara el cambio y muestra el comando exacto para que el humano lo
   corra en su terminal.
3. **Hormiguero editable.** Hoy es de solo lectura por diseño; editar desde la web exige protección
   contra CSRF y confirmación local.
4. **Perfiles.** Formato (archivo por usuario o por proyecto) y cómo conviven con los overrides de
   `atta models`.

### 6.3 Lecciones del `plan-loop` de Kernia (backlog P1-P9, a revisar)

Salen de analizar `.claude/workflows/plan-loop.js`, `bug-checklist.md` y los hooks de Kernia (nov-2025).
Ya están en Atta y no se repiten acá: `PREVENTION:` obligatorio y ratchet (K1), `CHANGES` sin
hallazgos rechazado (K12), ast-grep bloqueante (K4), merge en el SHA exacto (K6), contadores
separados (K13), Vigía con contexto limpio que corrige errores de hecho (K10) y lecciones relevantes
por ruta (G12). Queda **documentado para revisar**, no planificado.

| # | Idea de Kernia | En Atta | Tipo | Por qué vale |
|---|---|---|---|---|
| P1 | «Un test que pasa de los dos lados del bug no prueba nada» (regla repetida en el checklist) | **RED contra la base**: el Filtro corre los tests nuevos del job sobre el commit base; tienen que fallar ahí y pasar en la cabeza | Script | Mecaniza K2 («bugfix empieza con test rojo»), hoy prosa |
| P2 | Fresh-eyes de una sola pasada antes de entregar (solo lectura, timeout, sin reintentos ni polling) | La Cortadora deja el resultado en `build.md` (`## Fresh-eyes`); la espina valida que la sección exista | Prompt + script | Cada hallazgo atrapado antes de las Jardineras ahorra una ronda; medir la tasa de captura |
| P3 | Un modelo barato nunca revisa ni arregla; cada paso nombra su modelo | Piso de tier para revisores, Refutador y rondas de arreglo en `routing_matrix` (verificar la matriz actual) | Script | El revisor no puede ser el eslabón débil |
| P4 | Rebase sin conflictos no vuelve a revisión; un CI rojo arranca con un test que reproduce la falla; los arreglos van en commits nuevos, nunca se reescribe lo revisado | `sync` sin conflictos salta la revisión; plantilla de ronda de `gate` con test reproductor; la Cortadora no hace amend ni squash entre rondas | Script + prompt | Rondas más baratas y delta visible para el revisor |
| P5 | Los desvíos del plan nunca bloquean: se listan y se ofrece registrarlos | Sección `## Desvíos` en la revisión, fuera de los hallazgos y sin gastar ronda | Prompt + script | Separa «se apartó del spec» de «tiene un bug» |
| P6 | Compuerta manual solo si un humano la escribió (`Manual gate:`); un riesgo que infiere el agente nunca lo es; se junta de tres fuentes; el reporte da el comando exacto para retomar | `Manual gate:` en el issue o el spec; la unión de Exploradora, Cortadora y revisor detiene el job aprobado antes del merge; `atta status` muestra el comando de reanudación | Script | Sin bloqueos inventados y sin compuertas perdidas |
| P7 | El builder anota `HEAD` del checkout principal y al final verifica que no escribió ahí (hunks propios = fallo, ajenos = aviso) | Postcondición de la espina tras `build` (complementa el guard, K15; verificar si ya existe) | Script | Un agente desatendido no ensucia el árbol de la persona |
| P8 | La primera corrida es una vista previa (orden, paralelo, modelos, compuertas, advertencias) y arranca con `dale` | `atta run --preview` para lotes de issues | Script | La persona ve el plan de la colonia antes de gastar |
| P9 | Cada regla del checklist cita su ticket y dice qué test distingue los dos lados del bug | Formato de lección en `lessons.md`: `Prueba:` junto a la regla | Prompt + script | Lecciones accionables, no consejos |

Medir con: hallazgos por ronda y categoría, **recurrencia** (un hallazgo que coincide con una lección
ya existente es una lección que falló), tasa de captura de fresh-eyes y tasa de RED válido.

### 6.4 Memoria por proyecto: mapa, bitácora y auditoría (backlog M1-M3; M2 hecha: J1-J5, ver §6.4.1)

Sale de analizar el conocimiento del proyecto de Kernia (`KERNI_DOMAIN.md` + `docs/domain/` +
`paths.yml`, gobernados por `test/architecture_test.rb`). Atta ya aprende de sus **errores**
(`lessons.md`, K1/G9/G12), pero cada job arranca **sin mapa del proyecto** (K18 `context.md` está
diseñado en arquitectura §10 y no existe en código) y **sin acceso a cómo se resolvieron jobs
anteriores** (`atta/jobs/` está en `.gitignore`: queda local y ningún job futuro lo consulta). M2 está
hecha (PR #98); M1 y la parte de M3 que depende de M1 siguen **documentadas para revisar**. Complementa la idea de rsc-brain de la rama
`docs/f4x-brain-backlog`: todo vive en el repo, con stdlib, y un brain externo sería solo espejo.

| # | Idea de Kernia | En Atta | Tipo | Por qué vale |
|---|---|---|---|---|
| M1 | **Mapa del proyecto gobernado**: índice chico con tope de bytes en CI que se lee entero; archivos por área mapeados a globs de código; anclas `kd:*` únicas cuyas citas resuelven; la doc se actualiza en el mismo PR | `atta/knowledge/INDEX.md` + `areas/*.md` + `paths.json` + anclas `<!-- atta:slug -->`. Arranque con `atta init --map` (Exploradora cartógrafa, revisado en un PR). La Cortadora actualiza el área de los archivos del diff en el mismo diff; la curación **es** el PR (sin doble curación). El Filtro verifica: todo archivo nuevo cae en un glob, sin globs muertos, anclas únicas y resueltas, tope del índice, y si el diff toca un área sin tocar su doc exige `## Conocimiento: sin cambios porque…` en `build.md` (aviso; fallo con `enforce`). `next.py` pasa a cada rol el índice y las áreas de `FILES:` o del diff, con tope | Script + prompt | Completa K18: menos exploración en frío, menos hallazgos «ya existe» o «contradice una decisión» |
| M2 | **Bitácora versionada de jobs** (en Kernia: PR, Linear, plan docs) | Al cerrar cada job, sea cual sea el resultado, la espina escribe sin LLM `atta/journal/<job>.md` (~30 líneas): issue, riesgo, decisión, enfoque del spec, archivos, rondas, hallazgos confirmados y refutados, por qué escaló, feedback humano. `atta journal related <paths>` y la Exploradora recibe los jobs previos sobre esas rutas, con tope. Los `feedback-<k>.md` de `needs-human` se cosechan como lecciones igual que los `PREVENTION:` | Script | Cierra el loop `needs-human` → aprendizaje; responde «qué hizo y cómo lo abordó» |
| M3 | Determinismo y auditoría de contexto | La foto de memoria de un job es el commit base de su worktree (congelada y reproducible). Evento `context_injected` en `events.jsonl` con las áreas, lecciones y entradas de bitácora que recibió cada rol | Script | Auditar qué sabía el agente cuando decidió; resuelve la fricción 1 de rsc-brain |

**Riesgos.** Doc que se pudre o crece (Kernia ya ronda 1,25 MB): tope del índice, lectura por
`paths.json` y lo mecanizable sale a reglas. Conflictos con jobs en paralelo: archivos por área y un
archivo de bitácora por job. Hechos falsos en el mapa: los revisan las Jardineras y la Vigía contra el
código. PR más grandes: medir líneas de doc por PR y tiempo de revisión.

**Medir con:** tokens y tiempo de Exploradora y Guía antes y después del mapa; hallazgos «ya existe» o
«contradice una decisión»; recurrencia de lecciones; cobertura del mapa (% de archivos en globs); jobs
que tocaron un área sin actualizar su doc.

**Decisiones (dic-2026).**

1. Orden: **M2 primero** (determinista, barata, cierra el loop de `needs-human`); M1 después.
2. Bitácora de los jobs que se mergean: **commit de la espina en el PR del job** (ver §6.4.1). De los
   que no se mergean (rechazados o escalados): **comentario en el issue + copia local**.
3. Cerrada: la rama `docs/f4x-brain-backlog` se borró sin mergear en la limpieza de ramas del
   2026-12-06; su idea (rsc-brain como espejo externo) queda resumida en esta sección y en §6.4.1.

#### 6.4.1 Diseño de M2: contexto de lo ya hecho para todos los agentes

**Estado actual (revisado en código, dic-2026).** Los prompts los arma `next.py` con rutas, no con
contenido. Ningún agente recibe nada de jobs anteriores: `atta/jobs/` está en `.gitignore` y ningún
prompt lo nombra; `atta reopen` solo deja un evento `reopened_from`. Lecciones reciben solo la Guía,
la Cortadora y los revisores (`_Ctx.lessons`, tope 5 lecciones / 1500 caracteres); la **Exploradora**
(sin shell, decide si el issue es viable o repetido), la Vigía, el Refutador y la Reina no reciben
ninguna. No hay `AGENTS.md`: `atta init` solo instala `.claude/`, así que otro LLM no tiene punto de
entrada. Y `lessons.md` **no se versiona**: `_harvest` lo escribía en el checkout principal después
del merge y nadie lo commitea (la espina no hacía `git commit` en ningún lado; desde J2 el commit de
la espina lleva lecciones y bitácora en el PR del job).

**Primera entrega: las cinco capacidades juntas.**

| # | Capacidad | Cómo | Tipo |
|---|---|---|---|
| J1 | **Bitácora determinista** `atta/journal/<job>.md` (~30 líneas). **Hecha:** `atta/spine/journal.py`, `atta journal show\|write <job>` | Sin LLM, desde `events.jsonl`, `job.json` y los artefactos con los parsers que ya existen (`_FINDING_AT`, `_REFUTE_LINE`, `memory.collect`, `scope.parse_files`, `## Summary` de merge/handoff, `feedback-*.md`): issue, riesgo, enfoque del spec, archivos, rondas, hallazgos confirmados y refutados, modelos, costo, decisión de la Reina, por qué escaló y qué respondió la persona. El texto del issue entra citado | Script |
| J2 | **La memoria viaja en el PR del job**. **Hecha:** `flow._spine_commit` corre dentro de `_sync_gate_push` (merge, handoff y reanudación), tras el chequeo K7 y antes del Filtro `merge-checks`: cosecha en `atta/memory/lessons/<slug>.md` (una lección por archivo, ≤800 caracteres; `memory.Lessons` lee y escribe el formato nuevo, sin `.harvested`: la idempotencia sale de las propias lecciones), escribe `atta/journal/<job>.md` en el worktree y hace **un** commit con el trailer `Atta-Spine: journal`; el SHA va a `job.json` (`spine_commit`, `spine_commits`; `spine_pending` cubre una muerte entre commit y registro). `gate.spine_exempt_paths` lo exime de `protected_paths`, de `FILES:` y de K7 (`flow._job_diff`) solo si el SHA está registrado, lleva el trailer y toca solo esas dos carpetas, y ninguna ruta exenta fue tocada por otro commit; el trailer solo nunca exime. Conflicto de sync solo en archivos de la espina: toma la base y regenera (`sync_spine_regen`), sin ir a build. Migración del `lessons.md` viejo dentro del mismo commit; `fresh.clear_spine_collisions` borra la copia sin versionar que el PR trae antes del `--ff-only`; `atta doctor` avisa del viejo; el guard niega `atta/journal/**` y `atta/memory/**` a los agentes aunque `protected_paths` no los cubra; se quitó la cosecha posterior al merge (el ratchet sigue en el checkout principal y guarda el número del issue en `atta/jobs/.ratchet.json`, sin escribir archivos versionados); el commit solo añade los archivos que la espina escribió y se niega si hay algo ajeno en sus carpetas; `spine_pending` lleva `{parent, tree}` (y la reanudación adopta o deshace según la marca); el commit se niega si el `.gitignore` ignora las carpetas de la espina (`atta doctor` avisa); `atta memory harvest` es una simulación y el lock de las lecciones vive en `atta/jobs/.locks/memory/`; el Filtro protege siempre `atta/journal/**` y `atta/memory/**` y exige modo 100644 | Tras el APPROVE de la Reina y antes del merge, la espina cosecha las lecciones y escribe la bitácora en el worktree del job y las commitea en `atta/<id>`: llegan a `develop` con el código, revisadas en el mismo PR. Versiona también `lessons.md` y deja limpio el checkout principal. Ese commit de la espina **no cuenta** para el alcance `FILES:` (K8) ni para «el diff cambió → otra revisión» (K7). Decisiones en «Decisiones de J2 y C7» abajo | Script |
| J3 | **Jobs que no se mergean**. **Hecha:** `journal.publish`, llamado por `machine.advance` tras soltar el lock del job (la transición pura y el lock no hacen red); comentario `<!-- atta:journal -->` firmado «La Espina», un episodio = una estadía en `needs-human` (`rejected` desde `needs-human` edita el mismo comentario, otra entrada a `needs-human` publica uno nuevo); id y último resultado en `journal-comment.json` del job (no en `events.jsonl`: `next.py` lee el último evento como la transición); un fallo de `gh` no frena el paso; `journal_comment: false` lo apaga; solo con `JobStore.project_root` (`cli.main` en el `atta/jobs` propio y el tablero) | Al llegar a `rejected` (Exploradora, tablero o `atta advance`) o al escalar a `needs-human`, la bitácora se publica como comentario en el issue (marcado, una vez por episodio, actualizable) y queda la copia local en `atta/journal/` (fuera de la carpeta del job, ver presupuesto de contexto). Un único gancho en `machine.advance` al entrar a un estado terminal o a `needs-human`, para no depender de cada llamador | Script |
| J4 | **Recuperación** `atta journal related <rutas\|texto>`. **Hecha:** `journal.related` / `journal.context_block`, `_Ctx.context` y `next.record_context` (`context_injected`); `memory.relevant` sin relleno por `Veces` | Stdlib: archivos en común con el diff o con `FILES:`, y palabras del título del issue; tope de entradas y caracteres. Se inyecta a la **Exploradora** (jobs y lecciones relacionados: detecta repetidos), a la **Guía** (no contradecir decisiones previas) y a la **Reina**; la Exploradora y la Reina pasan a recibir lecciones. Todo entra citado como dato, nunca como orden (§2.10). Evento `context_injected` en `events.jsonl` con las lecciones y bitácoras que recibió cada rol (M3) Decisiones de J4: relacionado = archivos exactos en común o ≥2 palabras del título (1 si el texto tiene una); orden: archivos en común, palabras, número de job mayor, id; se leen las 300 bitácoras más nuevas (4 KB c/u); el bloque cita cada línea con `> ` y nota de dato, ≤2.000 caracteres (resúmenes primero, luego lecciones mientras quepan); Exploradora (solo título), Guía y Reina reciben resúmenes + lecciones, Cortadora y reviewers solo lecciones (y nada si no hay), Vigía y Refutador nada; el evento va una vez por rol y entrada a la etapa y los lectores de `events.jsonl` buscan la última *transición* (`handoff_recovery` leía `evs[-1]`). | Script + prompt |
| J5 | **Cerrar el loop con personas y otros LLM**. **Hecha:** `memory.collect` suma las líneas `PREVENTION: <regla>` de los `feedback-<k>.md` del job (solo esas: el texto libre nunca es lección; revisor `persona`, casos = `FILES:` del spec relativos al proyecto), y la ayuda de `atta feedback` y el README lo explican; plantilla `atta/templates/AGENTS.md` (926 caracteres, test fija ≤1.500 y sin proveedores) que `atta init` instala solo si falta (ni `--force` ni `--check` lo tocan); `atta doctor` avisa si falta (⚠, sin línea si existe) | Los `feedback-<k>.md` de `needs-human` se cosechan como lecciones igual que los `PREVENTION:`. `atta init` instala un `AGENTS.md` neutral (sin nombrar proveedores, ≤1.500 caracteres) que manda usar `atta journal related <rutas>` antes de trabajar, nunca leer `atta/memory/` ni `atta/journal/` enteros; `atta doctor` avisa si falta | Script + plantilla |

**Decisiones de J2 y C7 (dic-2026, antes de implementar).** Revisando el código salieron tres huecos
que el diseño no cubría: `protected_paths` protege `atta/**` por defecto (`config.py:65`) y el gate lo
revisa en todos los tipos de check, también en los merge-checks (`gate.py:1252-1264`), así que un commit
de la espina en `atta/` fallaría siempre; dos jobs en paralelo chocarían en `lessons.md`; y el
`lessons.md` que hoy existe sin versionar en el checkout principal rompería el `git merge --ff-only`
de U14 en cuanto llegue versionado a `develop`.

1. **Commit de la espina exento, solo él.** La espina hace su commit en `atta/<id>` con el trailer
   `Atta-Spine: journal` y guarda su SHA en `job.json`. El gate lo excluye de `protected_paths`, de
   `FILES:` (K8) y de K7 solo si se cumplen las tres cosas: el SHA coincide con el registrado por la
   espina, el commit lleva el trailer y toca únicamente `atta/journal/**` y `atta/memory/lessons/**`.
   El trailer por sí solo no exime: un agente puede escribirlo. Un commit que no cumple las tres
   cosas pasa por el gate normal y falla como hoy. Los merge-checks corren sobre el SHA final y el
   merge sigue en el SHA exacto (K6 intacto). Cubre también `cmd_handoff` y la reanudación del merge.
2. **Un archivo por lección.** Las lecciones pasan de `atta/memory/lessons.md` a
   `atta/memory/lessons/<slug>.md`, y la bitácora es `atta/journal/<job>.md`: cada job escribe
   archivos distintos, así que dos jobs en paralelo casi nunca chocan. Si al sincronizar el único
   conflicto está en archivos de la espina (mismo `<slug>`), la espina los regenera sobre la versión
   nueva sin LLM y no devuelve el job a build. `memory.Lessons` (cosecha, `relevant`, ratchet) lee y
   escribe el formato nuevo.
3. **Migración automática + aviso en `atta doctor`.** La primera vez, la espina convierte el
   `lessons.md` sin versionar en archivos `lessons/<slug>.md` dentro del commit de la espina (ya exento y limitado a sus rutas) y lo saca del
   checkout principal; `atta doctor` detecta el `lessons.md` viejo y explica cómo arreglarlo.
4. **C7 con lock por rama base.** Los merges, `_apply_rework` y la sincronización hacia una misma base
   (por ejemplo `develop`) van de uno en uno; hacia bases distintas pueden ir en paralelo. Se suman el
   append de `events.jsonl` bajo lock y un lock corto para `fetch`/`worktree add` en el checkout
   principal. C7 va antes que J2 o junto con él.

**Presupuesto de contexto (dic-2026).** La memoria no debe llenar el contexto de los agentes. Hoy los
prompts pasan rutas, no contenido (`next.py`), y lo único pegado son las lecciones (`memory.relevant`:
5 lecciones, 1.500 caracteres, regla cortada a 300). Un prompt pesa ~100-575 tokens, cada plantilla
0,9-1,7 mil y una carpeta de job ~3-4 mil. M2 suma como máximo ~500 tokens por agente, sin importar
cuántos jobs o lecciones tenga el repo:

| Regla | Tope |
|---|---|
| Ningún agente lee directorios de memoria: la espina inyecta el contexto. `AGENTS.md` solo nombra `atta journal related` | `AGENTS.md` ≤1.500 caracteres |
| Bitácora por job con secciones fijas y cada campo truncado (resumen 300, hallazgos ≤5 de 160, archivos ≤10 y luego «+N», como `scope.MAX_LISTED`) | ≤2.000 caracteres por archivo |
| Lección por archivo: regla ≤300, casos ≤5 con rutas relativas al repo (hoy se guardan algunas absolutas, que no coinciden en la búsqueda) | ≤800 caracteres por archivo |
| J4 no inyecta bitácoras enteras: resumen de una línea por job (job, título, decisión, archivos, ruta); el agente abre como mucho una completa si la necesita | ≤3 resúmenes de ≤250 caracteres |
| Bloque «Contexto previo» por prompt (lecciones + resúmenes), citado como dato | **≤2.000 caracteres (~500 tokens) en total** |
| Sin relleno: solo entra lo que coincide por rutas o palabras; si nada coincide, una línea «sin contexto relacionado». Se quita también el relleno por `Veces` de `memory.relevant` | — |
| La bitácora (y la copia de J3) vive en `atta/journal/`, fuera de la carpeta del job, para que la lectura completa de la Reina y las rondas previas de la Cortadora no la arrastren | — |
| `context_injected` registra los caracteres por rol; un test fija los topes y `atta doctor` avisa si un archivo de memoria los excede | — |

Orden de implementación: J1 → J3 → J5 → C7 → J2 (con su propio commit y verificación independiente)
→ J4.

**Riesgos.** Cambiar el alcance y K7 toca contratos que ya usan el Filtro y la sincronización: la
unidad J2 lleva verificación independiente y su propio commit. La bitácora crece: tope por entrada,
búsqueda por rutas sin leerla entera. Datos del issue en un repo que puede ser público: solo título y
resumen citado, nunca logs ni salida de checks. Inyección entre jobs: bitácoras y lecciones entran
citadas y con tope. `guard.py` debe dejar escribir `atta/journal/**` a la espina y seguir negándoselo
a los agentes.

**Medir con:** hallazgos «ya existe» o «contradice una decisión», issues repetidos detectados por la
Exploradora, recurrencia de lecciones, tokens de Exploradora y Guía antes y después.

**Herramientas evaluadas (nov-2025; Engram revisado en dic-2026, ver abajo).** La fuente de verdad sigue en el repo, en
Markdown escrito por la espina (`lessons.md`, M1, M2). **Engram** (binario Go, SQLite+FTS5, MCP/CLI/HTTP,
MIT, soporta Claude Code y Pi) entra solo como **adaptador opcional** (`memory.backend: engram`, apagado
por defecto): la espina exporta lecciones y bitácora al cerrar el job (`topic_key = atta/<área>/<slug>`,
vía CLI, sin dependencias de Python), consulta en el intake y **congela el resultado como artefacto del
job** (M3); `atta doctor` detecta el binario. Va después de M2 y solo si la búsqueda stdlib no alcanza
(búsqueda entre repos o sesiones). Descartadas como núcleo: **rsc-brain** (Postgres + Docker + Caddy,
v0.7 temprana, doble curación con la Reina; queda como destino de exportación para memoria de
organización en F6+), **basic-memory** (AGPL-3.0, Python 3.12+), **Graphiti/Zep** y **Mem0** (extracción
por LLM, no deterministas, infra obligatoria), **Beads** (duplica GitHub Issues). Ideas a tomar sin
adoptar: de **OwnMem** (memoria git-native en niveles ruteo/área/tema) la entrada que baja a
«advisory» cuando su evidencia cambió, el tope de entradas que solo baja y la búsqueda que se abstiene
diciendo por qué; de **Beads** el claim atómico (ver C1); de **rsc-brain** el desvanecimiento por tipo
(notas expiran, decisiones quedan).

**Engram y memoria compartida entre repos (revisión dic-2026, Engram 3.7.x).** Engram Cloud es
**solo autoalojado** (`engram cloud serve` + Postgres + HTTPS); permisos por proyecto con usuarios y
tokens; la org es una etiqueta de filtro, no un límite de acceso; el scope no es frontera de privacidad
(todo lo de un proyecto inscrito se sincroniza); sincronización local primero, gana el último cambio;
búsqueda FTS5 sin semántica; upsert por `topic_key` documentado vía HTTP `POST /observations` (con
`operation_id` idempotente), no como flag del CLI `save`; sin detección automática de secretos ni
cifrado en reposo documentado. Dentro de un repo no agrega nada (git ya comparte la memoria); su valor
es **entre repos y equipos**. Plan por fases: (1) M2 (§6.4.1); (2) adaptador con Engram **local**
(apagado por defecto): exporta bitácora y lecciones por HTTP con tema estable, consulta con `--all` en
el intake y congela el resultado en el job (M3); ya comparte entre proyectos de una máquina sin
infraestructura; (3) Engram Cloud solo con un equipo o varias máquinas, con decisión de qué proyectos se
inscriben y verificación de seguridad.

### 6.5 Concurrencia entre jobs (backlog C1-C7, a revisar)

Sale de revisar qué pasa con varios issues a la vez (nov-2025). **Cubierto hoy:** worktree y rama por
job (`flow.py:494-509`, `branches.py`), un solo job por issue (`store.py:78-87`), lock por job con
escritura atómica (`lock.py`, `store.py`), cosecha de lecciones con lock e idempotente, sincronización con
`develop` antes del merge (conflicto → build; diff cambiado → review, K7; mismo diff → merge-checks),
merge en el SHA exacto (K6), `concurrency` = 3 y `BLOCKED-BY`. Queda **documentado para revisar**.

| # | Hueco | Evidencia | Propuesta | Tipo |
|---|---|---|---|---|
| C1 | Dos `atta start` simultáneos superan `concurrency`: el conteo se lee sin lock | `flow.py:422` | Lock de cola en `atta/jobs/` para `start`, `queue` y `next`, y claim atómico del job (idea de Beads) para que dos sesiones no lancen el mismo agente | Script |
| C2 | Dos jobs con migraciones: `MIGRATION:` se guarda y nada lo lee | `intake.py:88-99`, `cli.py:89` | Un job con migración corre solo: no arranca si hay otro activo y nada arranca a su lado | Script |
| C3 ✅ | Dos jobs que tocan los mismos archivos se enteran recién al sincronizar, con una ronda gastada. Visto en el sandbox (2026-12-06): #60 y #61 agregaron tests al final de `tests/test_calc.py`, el PR #65 quedó `CONFLICTING` y el job volvió a build, Filtro, revisión y aprobación (desde el PR #100 el feedback nombra el archivo) | sin código | Al arrancar, comparar `FILES:` con los jobs activos: solapamiento → esperar (como `BLOCKED-BY`) o avisar según config. *Hecho (`odd/tasks/c3-solapamiento.md`): `atta/spine/overlap.py` y `scope.overlap` (`wait` por defecto, `warn`, `off`); `atta next` espera en el primer paso de `build` y `atta queue` no cuenta cupo. Corrección T4 (sandbox 2026-12-06, #68/#69): «empezado» ya no cuenta el worktree (Atta lo crea al salir de `spec`) y el worktree del job retenido se pone al día con `origin/<integración>` antes de construir* | Script ✅ |
| C4 | Conflicto semántico: mergea limpio, el diff no cambia y rompe | `flow.py:891-897` | Ya corren los merge-checks; documentar que dependen de `checks.json` y que `atta doctor` avise si no hay tests en los merge-checks | Script + docs |
| C5 ✅ | El agente del job A puede escribir en el worktree de B | `guard.py:633-640` | Atar el guard al job del agente (`ATTA_JOB_ID` en el entorno del subagente) | Script |
| C6 | Suites en paralelo comparten puertos o base de datos | `gate.py:494` | Pasar `ATTA_JOB_ID` y `ATTA_SLOT` a los checks para que el proyecto derive puertos y BD (como el `DB_NAME` por worktree de Kernia) | Script + docs |
| C7 | Bordes menores: `atta merge` largo sin lock (segunda sesión reanuda en el mismo worktree), `_apply_rework` escribe `events.jsonl` sin lock, `fetch`/`worktree add` concurrentes en el checkout principal dependen de los locks de git | `flow.py:1416`, `flow.py:928`, `flow.py:504-506` | Lock de merge por rama base (decidido en §6.4.1, antes de J2), append bajo lock y un lock corto para operaciones de git en el checkout principal **Hecha:** lock por rama base (`atta/jobs/.locks/base-<rama>.lock`) en merge, handoff, `_apply_rework` y la sincronización; `events.jsonl` y feedback de `_apply_rework` bajo el lock del job; `git.lock` corto para `fetch`/`worktree add|remove`/`branch -D` del checkout principal. Orden fijo base → job → git (`LockOrderError` si se rompe). Verificación: el lock ocupado sale con código 3 (`lock.BUSY_EXIT`) y el conductor lo trata como espera; el lock de base se suelta al llegar a `merged`; `git.lock` cubre también los fetch de sync/push, `baseline` y `fresh.refresh_main`. | Script |

### 6.6 Lecciones del curso *Learn Harness Engineering* (backlog H1-H8, a revisar)

Salen de [walkinglabs/learn-harness-engineering](https://walkinglabs.github.io/learn-harness-engineering/en/)
(leídas: portada, plantillas, temario, L01, L06, L11, L13, L14). Atta ya es lo que el curso llama un
*grafo* (L14): constructor y verificador separados, verificación adversarial (G4/G6), reintentos
acotados (K13), nodo humano antes del merge, worktrees, DoD que la máquina verifica (K3), el repo como
registro (§10) y divulgación progresiva (G12). No se adoptan sus plantillas (`init.sh`,
`claude-progress.md`, `feature_list.json`): duplicarían `job.json`, los issues y la máquina de estados.
Queda **documentado para revisar**.

| # | Idea del curso | En Atta | Tipo | Por qué vale |
|---|---|---|---|---|
| H1 | **Anclas contra Goodhart** (L14): un lazo que optimiza su propia métrica aprende a hacerla subir | Muestreo humano de un N% de merges aprobados por regla o con hallazgos refutados (`atta audit sample`, evento con el resultado); defectos escapados post-merge como ancla; dejar explícito que ningún lazo toca `checks.json` ni las reglas (`protected_paths`) | Script | Sin anclas, `merge_rate` y rondas pueden mejorar porque la colonia aprende a aprobar más |
| H2 | Atribuir cada falla a una de cinco capas: spec, contexto, entorno, verificación, estado (L01) | `cause_layer` en cada escalada y ronda fallida (extiende `KIND: config\|code`) | Script + prompt | Muestra qué capa es el cuello de botella antes de culpar al modelo |
| H3 ✅ | Fase de inicialización: base sana antes de trabajar (L06) | **Hecho** (`odd/tasks/h3-baseline.md`): antes de empezar un job nuevo, los checks sobre `origin/<integración>` en un worktree temporal, con caché por SHA, un reintento y `gate.baseline` `off\|warn\|enforce` (por defecto `warn`, en segundo plano; `enforce` no empieza jobs nuevos sobre una base en rojo). Cambió respecto de lo propuesto: no manda el job a `needs-human` ni gasta ronda, avisa o no empieza. **P1 «RED contra la base» queda cubierto en lo que importa** por U8 (rama `feat/guard-deny-red-base`): el Filtro compara cada check que falla con la base cacheada y, si ya fallaba allí, no gasta ronda (la otra mitad de P1, correr los tests *nuevos* del job sobre la base, se hizo después: `gate.red_base`, `odd/tasks/guard-intentos-p1.md`) | Script | El job no paga por una base rota; la corrida y su caché quedan listas para P1 |
| H4 | Calibrar evaluadores contra el juicio humano en 3-5 ciclos registrados (plantilla de rúbrica, L11) | `atta feedback agree\|disagree <job>` sobre los veredictos de la Reina y el Soldado; medir la divergencia y ajustar plantillas | Script + prompt | Los evaluadores «se convencen de aprobar» |
| H5 | Ablación: sacar un componente y ver si la calidad baja (plantilla `quality-document`) | En F6, correr el benchmark sin Vigía, Refutador, Rastreador o lecciones, uno a la vez | Benchmark | Justifica con datos cada pieza de la colonia |
| H6 | *Sprint contract*: alcance, estándares de verificación y **exclusiones** (L11) | `## Fuera de alcance` en `spec.md`, usado por el revisor (enlaza con P5) | Prompt + script | Frena el desvío de alcance con una base explícita |
| H7 | Traza tipo OpenTelemetry: una traza por sesión, un span por tarea, sub-spans por verificación (L11) | `atta events --otel`: traza por job, span por etapa, sub-span por check; JSON con stdlib | Script | Ver los jobs en Jaeger o Grafana sin agregar dependencias |
| H8 | *Orchestration tax*: la persona es el único lock global (L14) | Tope de pendientes humanos (`awaiting-merge` + `needs-human`) que frena la cola, y métrica de espera humana (`blocked_s`) | Script | La capacidad de revisión humana es el techo real de la fábrica |

Prioridad sugerida: ~~H3~~ (hecho) + P1 (pendiente, hasta tener datos) → H1 → H2 y H4 → H5 en F6 → H6, H7, H8. Para F5, leer la sección *Harness
Design Breakdowns* del curso sobre Pi antes de escribir `PiRunner`.

### 6.7 *Unhobbling agent harnesses* (backlog UH1-UH5, a medir en F6)

Sale de [Unhobbling agent harnesses](https://claude.dev/blog/unhobbling-agent-harnesses/)
(Anthropic): con modelos más capaces, parte de la estructura de un harness solo suma costo. **Ya
aplicado** (`odd/tasks/harness-unhobbling.md`): cada prompt lleva el límite de tiempo de su etapa
(el agente no podía repartir su trabajo contra un límite invisible), los agentes que escriben archivos
pueden dejar un reporte de entorno `env-*.md` aparte de su veredicto, y se quitaron la autorrevisión
de la Cortadora y el orden de lectura «top-down, then bottom-up» de los checklists. Lo que sigue
cambia la forma de la colonia y **no se toca sin datos**: cada punto se mide en el benchmark (costo ×
tasa de merge × rondas), uno a la vez, como H5.

| # | Antipatrón del artículo | En Atta hoy | Experimento |
|---|---|---|---|
| UH1 | Revisión de etapas intermedias | Todos los revisores corren en cada ronda; la Vigía revisa el spec antes del build | Rondas intermedias solo con el Filtro y la verificación de los hallazgos anteriores; revisión completa en la ronda final. Riesgo medio sin Vigía |
| UH2 | Delegación obligatoria a especialistas | Riesgo alto lanza siempre 4 revisores, el Refutador y la Reina | Un revisor de código que puede pedir al Soldado o al Rastreador cuando lo justifica, en vez de los 4 fijos |
| UH3 | Roles fijos que parten el contexto | Exploradora, Guía y Cortadora vuelven a leer el mismo código | Un solo agente para intake y spec; medir si la calidad del spec se mantiene |
| UH4 | Esfuerzo por refuerzos o por modelo | La única palanca es subir de tier (Opus desde la ronda 2) | Probar el parámetro de esfuerzo del runtime antes de subir de modelo |
| UH5 | Reglas sin su porqué | 87 líneas con «never» en las plantillas; muchas son límites reales del guard | Pasar `prompt-audit` sobre `atta/templates/claude/agents/` y dejar en cada regla cuándo aplica y por qué |

### 6.7 Jobs abandonados y conductor autónomo (backlog A1-A3, A1 y A3 hechas)

Sale de la corrida de F4.x y H3 en el sandbox (dic-2026): los jobs #41 y #43 quedaron en `build` más de
10 horas con la Cortadora lanzada (`pending_agent`) y sin respuesta guardada, mientras #42 y #44 se
mergearon en 5-6 minutos. La espina no tiene un proceso propio: un job solo avanza mientras una sesión de
`/atta run` llama a `atta next`, y el límite por etapa (`stage_timeouts_s`, F4 T5) solo se detecta en
ese `atta next`. Si la sesión termina con agentes en curso, nada avisa.

| # | Hueco | Propuesta | Tipo |
|---|---|---|---|
| A1 | Un job sin avance por encima del límite de su etapa no se ve sin correr `atta next` | `atta status`, `atta queue`, el tablero y `atta doctor` marcan «sin avance hace X (límite Y)» leyendo `stage_since`, `pending_agent` y `stage_timeouts_s`, sin escribir nada; el mensaje dice cómo retomarlo (`/atta run`) | Script. **Hecho** (T4, commit 1213629, `odd/tasks/a3-conductor.md` L14): `atta/spine/stall.py`; el mensaje es «sin avance hace X (límite Y): retómalo con /atta run o atta work» |
| A2 (**ya no hace falta** con el conductor; `/atta run` queda manual y sin cambios) | `/atta run` puede terminar con agentes lanzados sin respuesta (por ejemplo, al avisar que hay PR esperando el merge) | El skill no cierra el recorrido mientras `atta next` informe un agente pendiente de esta sesión; al cerrar, lista los jobs que quedan en curso y cómo retomarlos | Prompt + script |
| A3 | **Atta depende de que una persona tenga abierta una sesión y llame `/atta run`**: si la sesión termina, la fábrica se detiene. Decisión del usuario: «debemos implementar el proceso que se quede trabajando atta solo y no toque estar todo el cliente llamando atta run, eso no tiene sentido» | **Conductor autónomo** `atta work`: un proceso de la espina (sin LLM orquestador) que repite `atta queue` → `atta start` → `atta next` y ejecuta cada acción: lanza cada rol con Claude Code sin sesión interactiva (`claude -p --agent <rol> --model <modelo>` en la raíz del proyecto, verificado en Claude Code 2.1.334), guarda el artefacto con `atta save-artifact`, avanza, aplica los límites por etapa y los reintentos, detecta merges humanos y toma issues nuevos de la cola cada N minutos. Adelanta la parte de F7 («conductor sin LLM») sobre Claude Code y baja el costo del orquestador (G8). `/atta run` queda para correrlo a mano | Script. **Hecho** (T2 y T3, rama `feat/a3-conductor`, commits 62336c5, 02a9c0b, fc6ad62, c14d335 y e2803a6, d13bc86, fa8920c, 7f4c26d; `odd/tasks/a3-conductor.md` L6-L13): `atta/spine/work.py` y `atta/spine/runner.py`; bucle continuo con intervalo (60 s, mínimo 10), lock por checkout (`atta/jobs/.work/`), pausa, `--status`, sin tope de costo (usuario: «sin tope, no midamos eso. cada usuario debe revisar eso por su cuenta»), agentes con `claude -p --agent … --permission-mode acceptEdits --no-session-persistence` y el guard como frontera (un agente `atta-*` headless cuenta como subagente; `work` solo lo corre quien opera Atta). `atta queue` y `atta start` se niegan mientras corre un conductor |

**Estado:** A1 y A3 están hechas (A1 con `stall.py`). A2 ya no hace falta si el conductor es el camino principal; `/atta run` sigue disponible a mano. Pendiente de validar: una corrida real en el sandbox (Windows, cuota o red reales de `claude`). Lo que sigue de la fábrica automática (disparador por tablero, servicio por sistema operativo, varios checkouts) está en [`docs/design/fabrica-automatica.md`](design/fabrica-automatica.md).

### 6.8 Experiencia de uso con varias máquinas y proyectos (backlog U1-U25; pendiente: U3, U25)

Hallazgos del usuario al usar la versión con `atta work`, el hormiguero interactivo y la skill
`atta-ticket` desde Pi (2026-12-03). Las citas son textuales.

| ID | Hallazgo | Qué se sabe hoy | Dirección propuesta |
|---|---|---|---|
| U1 ✅ | «demaciados comando para poder usar todo el flujo: atta work, atta-board, y los demas al iniciar con un proyecto, tenemos que revisar que cuando instalemos atta con un solo comando quede todo ya corriendo.» | Poner un proyecto en marcha pide `atta init`, `atta work` y `atta-board` por separado, cada uno en su terminal; si la máquina se reinicia, nada vuelve a arrancar. | Un comando de instalación que deje la máquina lista: registra el proyecto, instala el servicio del sistema (macOS, Linux, Windows) y arranca conductor y hormiguero. Es la fase C2/P5 de `fabrica-automatica.md` (`atta watch` + `watch.json`). **Hecho** en `feat/u1-u2-maquina` (`odd/tasks/u1-u2-maquina.md`, T1-T3): `atta init` registra el proyecto en `watch.json` (`--no-watch` lo evita; `atta watch add/remove/list` lo gestiona), `atta watch run` es el supervisor (un `atta work` por proyecto y el hormiguero unificado, latido en `watch-status.json`) y **Atta instala el servicio** con `atta watch install` (LaunchAgent, systemd --user o tarea de Windows). El nombre del proyecto es el de la carpeta, con alias opcional (`--name`). Sin correr aún como servicio en un Linux ni un Windows reales. |
| U2 ✅ | «cuando trabajo en varios proyectos, me toca estar corriendo el atta board en cada proyecto, eso no es viable, debemos unicart todo que cuando este corriendo varios proyecto en la misma maquina, se unifique el board, solo exista un board donde pueda vigiltar todos los proyectos, poder identificarlos por nombre de proyecto.» | El hormiguero sirve un solo proyecto por proceso (`--project`/`--jobs-dir`); el token de respuesta y el estado del conductor también son por proyecto. | Un hormiguero por máquina que lee la lista de proyectos de U1, muestra cada job con el nombre del proyecto, filtra por proyecto y responde al job correcto. Va con U1. **Hecho** en la misma rama (T3): `atta-board --machine` muestra todos los proyectos de `watch.json` con chip de proyecto, filtro, conductor y estadísticas por proyecto, y `gh` corre en el repo del job; `atta-board --project X` sigue igual. |
| U3 | «me gustaria que ese board en una version mas adelante, se pudiese ofrecer como cloud, que los usuarios trabajen en local en sus maquinas pero que puedan tener publico el board, ellos mismos pueden exponerlo o que nos manten los datos hacian nuestra propia nube donde podamos incluso ofrecer analisis mas avanzados del uso de los modelos, calidad del codigo, vulverabilidades, etc.» | Hoy el hormiguero solo escucha en loopback a propósito; la respuesta a la colonia depende de eso (token en la página, `Origin` local). | Producto aparte, después de U1-U2: (a) exposición propia con autenticación real y TLS, nunca abrir el puerto local tal cual; (b) envío opcional de telemetría (`events.jsonl`, veredictos, costos) a una nube de Atta para análisis de modelos, calidad y vulnerabilidades. Requiere diseño de privacidad, consentimiento y qué datos salen de la máquina. |
| U4 ✅ | «cuando uso atta skill para crear los tickes, la skill no esta teniendo en cuanta las prioridades de los tikecs. ejemplo: en un proyecto nuevo, salieron 15 tickets, no tuvo en cuenta que el proyecto estaba vacio. si no se mandan a crer los tickets en su respectivo orden, el flujo queda bloqueado. hay que buscar la forma que atta skill y atta factory sepa manejar los tickets en orden como lo hace la skill de kerni /Users/esneyder/Documents/Kerni/app» | La skill crea issues sueltos; `BLOCKED-BY` existe en la espina pero la skill no planea dependencias ni orden, y la cola ordena por número de issue. | Revisar cómo planea la skill de Kerni (referencia: `/Users/esneyder/Documents/Kerni/app`). La skill detecta el estado del proyecto (vacío o no), arma un plan ordenado con dependencias explícitas (`Depende de #n` → `BLOCKED-BY`) y prioridad; la cola respeta prioridad y dependencias (enlaza con el campo `Priority` de P2). |
| U5 ✅ | «el board aun tiene fallas, la X no funciona, tiene comportamientos de ui/uix muy regulares, toca revisarlo a detalle para mejorar la experiencua.» | La ✕ se corrigió en el PR #57, ya mergeado (la cabecera fija tapaba el botón). Faltan una revisión de UX completa y pruebas automáticas del JS (hoy solo hay contratos estáticos y pruebas manuales en Chrome). | Auditoría de UI/UX del hormiguero completo con la skill de diseño (gentle-ui-design), propuestas en artboards y pruebas de navegador automatizadas en la suite (con Chrome si está, omitidas si no). **Hecho** (PR #70): hormiguero en dos vistas, Mesa y Camino, con detalle, Responder y lector compartidos; pruebas de navegador en la suite (`tests/test_board_browser.py`). |
| U6 ✅ | «el costo de la ejecucion de los modelos no esta saliendo en el board» | Causa encontrada: `claude -p --output-format json` devuelve `total_cost_usd` y el runner lo guarda en `Result.cost_usd`, pero `atta/spine/work.py` nunca lo registra; `machine.advance` acepta `cost_usd` y el hormiguero suma `job.cost_usd`. Con `/atta run` el costo tampoco llega si nadie lo pasa. | Registrar el costo de cada corrida del conductor (por ejemplo, al avanzar la etapa o con un evento propio) y mostrarlo por job y en total. Arreglo pequeño; buen primer candidato. |
| U7 ✅ | «Avisar y seguir (recomendado)»: el guard negó un heredoc a python3 y `atta work` detuvo el job aunque la Cortadora se adaptó y escribió `build.md` con `STATUS: DONE` (issue #634 de clonai-code/clon-ai). | **Hecho** en `feat/guard-deny-red-base` (`odd/tasks/guard-deny-red-base.md`, S1-S2): un deny del guard es un aviso (`work.log`, `status.json` → `guard`, el hormiguero); decide el artefacto, y si el agente no escribió nada, la regla de spawn repetido detiene el job. Los jobs detenidos dejan su motivo (`stopped`, `conductor_note` en `/api/jobs`) y el hormiguero lo muestra con cómo retomarlos. | — |
| U8 ✅ | «RED contra la base (recomendado)»: `develop` tenía el lint en rojo, el Filtro falló el job por eso, volvió a la Cortadora y esta metió en el PR #635 tres archivos ajenos al issue. | **Hecho** en la misma rama (S3-S5): el Filtro compara cada check que falla con la caché de la base (`checks` por check); si todos ya fallaban allí, `KIND: base`, `needs-human` sin gastar ronda y sin reintento automático; si falla uno nuevo, `KIND: code` con «Ya fallaban en la base». Los prompts de la Cortadora prohiben tocar archivos fuera del alcance. Límite: una base con dos checks en rojo solo registra el primero (corte en el primer fallo). | — |
| U9 ✅ | «Un solo conductor, siempre. Cuando corrimos /atta run y atta work a la vez, se pisaron: atta work mandó el #629 a needs-human leyendo un build.md viejo mientras la Cortadora todavía trabajaba. atta queue avisa del conflicto, pero no lo impide.» | `atta queue` y `atta start` se niegan junto a un conductor en marcha, pero `atta next`, `atta advance` y el resto de los pasos de `/atta run` no. | Que todo comando que maneja jobs se niegue junto a un conductor (salvo sus propios hijos, vía `ATTA_CONDUCTOR`), o que `/atta run` se detenga cuando `atta queue` se niega. |
| U10 ✅ | «Ctrl+C sale caro. Cada reinicio mató lo que estaba corriendo, sea una Cortadora o el Filtro, y el trabajo empezó de cero.» | La primera señal debe esperar a los agentes en curso, pero un Ctrl+C de la terminal llega a todos los procesos del grupo en primer plano: los agentes corren en su propia sesión, los hijos de la espina (por ejemplo `atta gate`) no. | Arrancar los hijos de la espina también en su propia sesión o grupo de procesos, y documentar `atta work --pause` antes de detener el conductor. |
| U11 ✅ | «El #629 esperó 14 h sin que nadie lo viera: hace falta un aviso (Slack o notificación)» | Un job en `needs-human` solo se veía en el hormiguero o en `atta status`; nada avisaba a una persona. | **Hecho** (`odd/tasks/u11-avisos.md`): notificación del sistema (por defecto) y webhook compatible con Slack (`atta watch notify`); avisan `needs-human`, `needs-info` y `awaiting-merge`, con recordatorio cada 4 h (`--remind-hours`, `0` = nunca); envía el supervisor de la máquina (y `atta work` sin supervisor), sin duplicados por canal; la URL del webhook nunca se muestra y `watch.json` queda en `0600`. |
| U12 ✅ | Reintentos del contrato de `build.md` por el formato de `## Acceptance` (#629, rondas 1 y 2; #634: una línea de subtítulo «Tabla «Caso \| Esperado» de issue.md:69-79, fila por fila:» sin ✓/✗ falló el contrato dos veces y escaló aunque ningún criterio estaba ✗). | El contrato exige que cada línea de `## Acceptance` sea un criterio con ✓/✗; una línea que no lo es cuenta como incumplimiento y el reintento no dice cuál. | Que el contrato tolere líneas que no son criterios, o que el prompt del reintento cite la línea exacta que falla; considerar que la Guía escriba los criterios como una lista corta y literal. |
| U13 ✅ | «por que demora tanto los test ?» — la suite tarda ~4 min en macOS y 15-20 min en Windows en el CI. | Medido: ningún test es lento (máx. 3,5 s); el volumen de tests con git y procesos reales: `test_flow` 97 s (~40 %), `test_board` 32 s, `test_baseline` 19 s, `test_gate` 17 s, `test_work` 16 s. | Runner con la librería estándar que reparta los módulos entre núcleos (~4 → ~1,5 min), partir `test_flow` por clases (~1 min) y usarlo en el CI (Windows ~18 → 5-7 min, estimado). Cambio de CI: verificación aparte. Seguimiento hecho en `feat/u13-ci-paralelo`: `test_flow` partido en 5 módulos (`tests/test_flow_*.py`, ~11-35 s cada uno) y CI con `python -m tests.run_parallel`; tiempos reales pendientes. |
| U14 ✅ | «la Exploradora lee el checkout principal de atta-video. Ese checkout estaba en develop, pero en el commit inicial (463f8f2): nunca se había actualizado con lo mergeado» (atta-video #21). | La Exploradora, la Guía y la Vigía leen el checkout principal; nada lo ponía al día (`gate.freshness` y `atta doctor` solo avisan), así que pidió información innecesaria (needs-info). | Hecho en `feat/u14-checkout-fresco`: `fresh.refresh_main` (`git fetch` + `merge --ff-only`, sin forzar; git decide si hay cambios locales) al inicio de cada vuelta de `atta work` y en `atta queue`; si no puede, esas tres etapas esperan con el motivo; log y `status.json` lo registran. |
| U15 ✅ | «Que el Filtro distinga los archivos que generan los propios checks de los cambios reales sin commitear.» (#23 de atta-video: `egg-info`; job 1: `__pycache__/`) | El Filtro exigía el worktree limpio y sus propios checks lo ensuciaban. | **Hecho** (`odd/tasks/hallazgos-atta-video.md`, T1): el Filtro borra solo los archivos sin seguimiento que crearon sus checks y los lista; el baseline avisa si los checks dejan archivos; un job detenido por configuración se reintenta solo cuando cambia `checks.json`. |
| U16 ✅ | «atta feedback y atta advance exigen que no haya ningún conductor en el checkout, aunque esté en pausa.» | U9 negaba todo comando de job junto al conductor. | **Hecho** (T2): `feedback`, `advance`, `label`, `comment` (y `refresh` en needs-info) funcionan con el conductor en marcha sobre jobs que esperan a una persona, bajo el candado del job y con `--from`/`expect_from` contra carreras; mensajes exactos por caso. |
| U17 ✅ | «Un rechazo no tiene vuelta atrás» | `rejected` era final; había que mover la carpeta a mano. | **Hecho** (T3): `atta reopen <issue>` archiva el job en `atta/jobs/.archive/` y crea uno nuevo con el issue releído; ids `-r2`, `-r3` si la rama o el PR viejo siguen. |
| U18 ✅ | «que needs-human también acepte la respuesta como comentario en el issue o en el PR» (decisión inicial: «Solo el operador de Atta»; ampliada en multiusuario T2: el operador o la persona que pidió el ticket, si tiene permiso de escritura) | needs-human solo se respondía por terminal o el hormiguero. | **Hecho** (T4; T2 multiusuario): un comentario del operador (la cuenta de `gh` que opera Atta) o del autor del ticket con permiso `write`/`maintain`/`admin` (consulta cacheada; si falla, solo el operador), posterior a la escalada, en el issue o el PR, cuenta como `atta feedback`, una sola vez. |
| U19 ✅ | «cuando una tarea tenga que intervenir, pueda tener claro que es lo que me esta pidiendo» | El panel decía «La colonia lo deja en tus manos» para 13 causas distintas. | **Hecho** (T7): el hormiguero muestra la causa, la pregunta real, el archivo con el detalle, qué hará la respuesta y botones que actúan (rechazar, reintentar el Filtro, reintentar la entrega) con confirmación. |
| U20 ✅ | Huecos del guard vistos al verificar T7 de `odd/tasks/guard-intentos-p1.md` (L11-L12): `cp`/`mv`/`install` no revisan su destino (`cp a /etc/x` pasa); un destino de escritura de la shell con llaves o backticks después de una ruta temporal literal (`<tmp>/{a,../evil/f}`, `` <tmp>/a`echo /../evil/f` ``) pasa y zsh escribe fuera | Revisar el destino de `cp`/`mv`/`install` como el de `>`; negar llaves, backticks y `$(…)` en cualquier parte de un destino de escritura. Risk: item 2 → verify | Script | El guard es la frontera de los agentes |
| U21 ✅ | «si hay varias personas trabajando en el mismo repo [no tiene sentido] que esten usando varias instancias de la fabrica, todos los usuarios pueden ir creabdo tickes que la fabrica los va procesando» | Atta no guardaba el autor, solo el operador destrababa `needs-human`, el hormiguero no filtraba por persona y dos fábricas sobre un repo no se detectaban | Una fábrica por repo: `job.author` y label `by:@login`, el autor con escritura destraba lo suyo, filtro «Persona», menciones `@autor` y `notify.mentions`, turnos por autor en la cola, `factory=<id>` en los comentarios con negativa en `atta start` y aviso en `atta doctor` ([`multiusuario.md`](../odd/tasks/multiusuario.md)). Fase 2 (tablero con login real) va con U3 | Script | Hecho (PR #132) y probado en vivo con dos cuentas en el sandbox (`multiusuario.md` L12) |
| U22 ✅ | Al probar U21: `atta init` en un clon de un repo que ya tiene fábrica, en una máquina con `atta watch` corriendo, registra el proyecto y el supervisor levanta una segunda fábrica sin que nadie lo pida | La detección de U21 evita que tome issues ya comentados por la otra fábrica, pero un issue nuevo sin comentarios lo pueden tomar las dos | `atta init` no registra el proyecto en `watch` (y lo dice) cuando ve marcas `factory=` de otra fábrica en la cola; README de equipos: los desarrolladores no corren `atta init` sobre el repo compartido. Risk: item 4 → verify | Script | Una fábrica por repo debe ser el camino por defecto, no una regla de memoria |
| U23 ✅ | Al probar U21: `atta init` corrido en una carpeta que no es un repo git (`/tmp`) escribió `.claude/`, `atta/`, `.gitignore` y `AGENTS.md` con solo un aviso | Hoy la raíz del proyecto cae a la carpeta actual sin git | `atta init` se niega fuera de un repo git, sin escribir nada, salvo una opción explícita | Script | Evita proyectos fantasma y limpiezas a mano |
| U24 ✅ | Al probar U21: la Exploradora (Haiku) repitió `<<<ATTA-ARTIFACT` antes del cierre y dejó texto después; `save-artifact` lo rechazó y el conductor detuvo el job sin reintento (#105 del sandbox) | La Cortadora ya tiene un reintento único por artefacto faltante (`missing-build-artifact.md`); los demás roles no | Reintento único del agente cuando falta o está mal formado el artefacto, para todos los roles, y/o `save-artifact` tolerante a una apertura repetida vacía. Risk: item 3 (parser compartido) → verify | Script | Un fallo pasajero del modelo no debería pedir reiniciar el conductor |
| U25 | Tras cerrar U20 (seis rondas de verificación, `odd/tasks/guard-init-reintentos.md` L6-L8): el destino de `cp`/`mv`/`install` aún se esconde detrás de palabras que el tokenizador corta (`cp a ';' /etc/`, backticks, `<(…)`, `a(N)`), de un `{}` entre comillas (`xargs -I{} cp a '{}/x'`), de `~-`/`~+`/`=cmd`, de un `-t` tardío en BSD (`cp a -t x $D`) y de variables que se parten en opciones | Un guard que lee texto no ve lo que la shell expande | Revisar como ruta cada palabra de un copiador en el nivel crudo (que ya segmenta bien), negar `{}` dentro de un destino y destinos que empiecen con `~` o `=`; o reemplazar la lectura de texto por un sandbox del sistema. Risk: item 2 → verify | Script | El guard es la frontera de los agentes |
| U26 | Lecciones de usar Atta en clon-ai (`odd/tasks/atta-lecciones-clonai.md`): rondas y dinero perdidos por el entorno (#668: USD 17,8 en 6 rondas; #666: 9,3; #665: 8,9) | Base en rojo o inestable que hacía caer cada PR; fallos de entorno clasificados como `code`; suite completa en cada control; checkout principal fuera de `develop` | **Hecho (S1, S2, S3, S6):** el baseline corre todos los checks, anota los `flaky` y con `junit` compara test por test; un check que falla se reintenta una vez (`## Flaky`, evento `flaky`) y un timeout o `127` que sobrevive es `KIND: env` (sin ronda); `ATTA_CHANGED_FILES` y `gate.heavy_slots` + `checks[].heavy`; `checks.json` y reglas de ast-grep se leen de `origin/<integración>` cuando el checkout está en otra rama. Pendiente: S4 (conductor al bajar `concurrency`), S5 (PR fusionado en `needs-human`), S7 (skill `atta-ticket`) | Script |
| U27 | Lecciones de clon-ai, segunda parte (`odd/tasks/atta-lecciones-clonai.md`, S4, S5, S7 y A8) | Al bajar `concurrency` la fábrica quedó parada 15 minutos; un PR fusionado a mano con el job en `needs-human` no se detectaba; tickets mal planteados; un job podía mover `origin/develop` y elegir sus checks | **Hecho:** la vuelta del conductor reparte cupos antes de `atta next` y difiere sin bloquear (rotando); `needs-human` con PR fusionado (misma identidad) termina como fusionado; el tablero explica `env`; el gate lee la configuración de un commit fijado con `git ls-remote` y falla cerrado; el guard niega mover `refs/remotes` y editar remotes; la skill `atta-ticket` exige causa probada o marcada como hipótesis, alcance permitido y base verde. Límite conocido: editar `atta/config.json` con `atta work` corriendo sigue deteniendo los agentes hasta reiniciar (guard de integridad). |
| U28 | Hallazgos del monitoreo en vivo (`odd/tasks/hallazgos-monitoreo.md`, S1-S4) | clonai-soporte #97: una respuesta «se fusiona tal cual» volvió a build (US$ 0,80 sin cambios), el PR se fusionó a mano durante build y el job quedó 12 h detenido en gate sin aparecer en «Te necesitan»; con `concurrency=1` un job bloqueado por solapamiento se quedaba con el único cupo | **Hecho:** una respuesta que es exactamente `APPROVE` (señal explícita; ninguna frase ni `APPROVE: nota` aprueba, todo lo demás va a build y los avisos lo dicen) va de `needs-human` a `approve` con `decision.md` de la persona; un PR fusionado a mano cierra el job como `merged` desde spec, spec-review, build, gate, review o approve, y «la base ya contiene HEAD» (o apunta al mismo commit, fast-forward) con PR fusionado también; `atta advance <job> merged` sigue negado desde esas etapas (solo la ruta de cierre tras confirmar GitHub usa `by_hand`); un job detenido aparece en «Te necesitan» con su motivo; un job bloqueado por solapamiento no recibe cupo por adelantado. Límite: adivinar la intención de un texto libre falla siempre; una respuesta como la de #97 va a build, pero el aviso dice que basta con `APPROVE`. |
| U29 | Hallazgos del monitoreo, segunda parte (`odd/tasks/monitoreo-2.md`, S1-S4) | La Cortadora chocaba con la carpeta temporal del sistema (Claude Code no la deja escribir) mientras el guard la mandaba ahí; el riesgo subía a alto por cualquier `await`; el aviso de `APPROVE` faltaba en el comentario de la Reina; `/api/jobs` se colgaba con la máquina cargada | **Hecho:** carpeta `.atta-tmp/` en cada worktree (excluida de git, ignorada por el Filtro) nombrada por el guard y la Cortadora; `concurrency` solo con paralelismo real; aviso `APPROVE` en el comentario de la Reina y en el tablero solo en jobs aprobables; `/api/jobs` con tope de 4 s y caché marcada `stale`. |
| U30 | Bucle de revisión y PR al día (`odd/tasks/bucle-revision.md`, clonai-soporte #101) | #101 tardó 10 rondas y US$ 36: la revisión rompió 5 veces la misma heurística y el PR #110 mostraba un commit viejo | **Hecho:** `review_loop_rounds` (por defecto 3) escala a needs-human cuando las últimas rondas de revisión tienen un hallazgo mayor confirmado en la misma zona (con #101 real habría saltado en la ronda 5), y la escalada se repite si falla el comentario; tras cada Filtro que pasa con PR abierto se sube `atta/<id>` con push normal, y un fallo queda como aviso. |

**Hechos en `feat/backlog-u9-u10-u13-red`** (`odd/tasks/backlog-u9-u10-u13-red.md`): U9, todo comando que crea o modifica un job se niega junto a un conductor en marcha (salvo sus hijos y sus agentes, que heredan `ATTA_CONDUCTOR`); U10, los pasos de la espina corren en su propia sesión o grupo de procesos, así que Ctrl+C los deja terminar (la segunda señal los corta); U13, `python -m tests.run_parallel [-j N]` reparte los módulos entre núcleos (sin tocar el CI todavía: queda partir `test_flow` y usarlo en el CI, con verificación aparte). También quedó la regla opcional «un bugfix empieza en rojo» (`gate.bugfix_red`, `labels.bug`), pendiente desde F3. U6 se hizo en el PR #60 y U12 en el PR #63.

**U4 hecho en `feat/u4-plan-ordenado`** (`odd/tasks/u4-plan-ordenado.md`), con el modelo de Kerni: sin campo de prioridad (dependencias y luego número de issue). La espina lee «Depende de #n» del cuerpo del issue: `atta queue` muestra «espera a #n» sin crear el job ni ocupar cupo, `atta start` se niega mientras el bloqueador no esté mergeado, y `atta queue --plan` muestra las tandas. La skill `atta-ticket` (repo esneyder/atta-skills) tiene modo plan: PR de base en un proyecto vacío, PRs de ≤5-6 archivos en tandas, issues creados en orden con los bloqueadores primero.

**Resueltos del mismo análisis:** permitir comandos a la Cortadora sin pedir aprobación (resuelto con `--allowedTools Bash` para los roles que declaran Bash, PR #52) y ver el costo (resuelto: `atta work` registra `total_cost_usd`, PR #60; `prices_usd_per_mtok` no hace falta para eso).

**U12 (PR #63):** `## Acceptance` de `build.md` tolera líneas en blanco, subtítulos `###` y líneas sin ✓/✗ que no traen un criterio de `spec.md` (#634 escaló por un subtítulo «Tabla «Caso | Esperado»…»); el reintento cita la línea y la regla rota. Hecho en `fix/build-acceptance-contract`.

**Orden sugerido (solo lo pendiente):** U25 (huecos que quedan en el guard, seguridad) y U3 (diseño de producto cloud). U20, U22, U23, U24 y C5 están hechas ([`guard-init-reintentos.md`](../odd/tasks/guard-init-reintentos.md)). Seguimiento de U13 hecho (`test_flow` partido en `tests/test_flow_*.py` y `tests.run_parallel` en el CI). Medido en el CI del PR #109: Windows de ~30 a 14 min y ubuntu de ~6,5 a 1-2 min; el tope del job vuelve a 30 min. U1, U2 y U11 están hechas (PR #88 y #91). Validación pendiente de U1/U2: el servicio en un Linux y un Windows reales.

### 6.9 Ajustes tras la auditoría de atta-video (backlog V1-V10, hechos)

Auditoría de solo lectura del proyecto `atta-video`, creado desde cero por Atta (2026-12-06: 28 jobs,
US$ 172,45, 753 tests). Detalle, specs citadas y evidencia en
[`ajustes-fabrica-atta-video.md`](../odd/tasks/ajustes-fabrica-atta-video.md).

| ID | Hallazgo | Hecho |
|---|---|---|
| V1 | Las respuestas desde `needs-human` abrían rondas invisibles (#50: 7 builds, `total_rounds=3`) | `human_rounds` con carpeta `round-N/` propia, suma en `total_rounds` y no gasta `max_total_rounds`; `atta status` muestra `3/6+2` |
| V2 | Riesgo subestimado (#50, cálculo de tiempos, entró como `low`) | La Exploradora sube a `medium` los cálculos numéricos y de tiempos; el Filtro sube a `medium` los archivos con historial de 2+ rondas en otro job (sin archivos «hub») |
| V3 | Cambios fuera de `FILES:` llegaban al merge | `atta init` deja `scope.enforce=true` en proyectos nuevos; `atta doctor` lo sugiere en los existentes; la Cortadora se detiene con `BLOCKED` en vez de salirse |
| V4 | Lecciones casi repetidas (`-2`/`-3`) y sin consolidar | La cosecha une reglas parecidas (Jaccard ≥ 0,6, o mismo inicio y ≥ 0,4) y sube `Veces`; `atta doctor` avisa duplicados y lecciones con `Veces ≥ 3` para volverlas check. El versionado queda para M2 J2 |
| V5 | `checks.json` sin commitear y Filtro sin lint | `atta doctor` avisa `checks.json`/`config.json` sin commitear y un Filtro sin lint ni ast-grep; `atta init` sugiere el lint del lenguaje |
| V6-V7 | Pruebas que fallan sin una dependencia opcional; helpers duplicados | Reglas nuevas de la Jardinera code (`skipUnless`, helper compartido en un módulo común, despacho `elif` que duplica el parser) |
| V8 | Trabajo fuera de Atta y sin CI | `atta init --ci` genera el workflow que corre `checks.json`; `atta doctor` avisa la falta de CI y los commits de la rama de integración que no vienen de un job |
| V9 | README sin los comandos nuevos | La Guía pide un criterio por subcomando u opción nueva y la Cortadora actualiza README y ayuda en el mismo commit |
| V10 | `cost_usd` vacío en los eventos | El costo de los agentes de cada etapa queda en el evento que la cierra |

## 7. Decisiones

**Tomadas**

| # | Decisión |
|---|---|
| D1 | Roles nuevos: **Vigía** (`spec-review`) y **Cultivadora** (`ratchet`) |
| D2 | Atta funciona en **Windows, macOS y Linux** (sección 4) |
| D3 | La Reina **sí mergea**, siempre a **`develop`**; **`main` prohibida** para merge, push y despliegue (sección 3) |
| D4 | Ejemplos **propios**: fixtures propios en F2 y ejemplos reales en F6 |
| D5 | Repo git con remoto en GitHub (privado) |
| D6 | **Reescritura propia**: Atta se escribe desde cero, sin código ni textos de terceros |
| D7 | En riesgo bajo la Reina decide por **regla determinista, sin LLM**; ante cualquier señal faltante o ambigua deriva a la Reina LLM, escribe el mismo `decision.md`, deja un evento y conserva los frenos (migraciones, CI) |
| D8 | Fallbacks de modelos **solo entre modelos Claude** hasta F5; otros proveedores llegan con Pi |
| D9 | La DoD de Kernia y sus reglas ast-grep se revisaron en F3 (`odd/tasks/f3-calidad.md` L4) |

**Abiertas**

1. Licencia: **resuelta**, MIT (`LICENSE`, PR #72).
2. Proveedores permitidos por repo para F5 y si Claude queda como tier T3 de escalamiento.
