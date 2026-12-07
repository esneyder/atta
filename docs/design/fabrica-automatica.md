# Fábrica automática: del plan en gentle-ai al tablero y a la colonia

Estado: **motor hecho (A3, P3)**: el conductor `atta work` ya corre (rama `feat/a3-conductor`, `odd/tasks/a3-conductor.md`). P1 (skill de tickets) hecha: skill `atta-ticket` en [esneyder/atta-skills](https://github.com/esneyder/atta-skills) (guía §5.6, `docs/GUIA.md`). Siguen como propuesta, sin implementar: P2 (disparador por tablero), P5 (varios checkouts y servicio por sistema operativo) y P4. Complementa a [arquitectura.md](arquitectura.md).

## 1. Objetivo

Hoy la fábrica arranca a mano: alguien pone la label `atta` en un issue, abre Claude Code y corre
`/atta run`. Esta propuesta convierte ese flujo en uno continuo:

1. **Planeas** la tarea en tu máquina con gentle-ai (Pi) hasta que el qué y el "terminado" están
   claros.
2. gentle-ai **crea el ticket** como issue de GitHub, ya con el formato que la Exploradora espera,
   y lo agrega al tablero del proyecto.
3. **Mueves la tarjeta** a «Ready» y la **asignas a Atta**.
4. El conductor local (`atta work`) **detecta** la tarjeta en menos de un minuto y **trabaja** sin que
   abras nada.
5. Atta **mueve la tarjeta** por el tablero a medida que el job avanza.

Decisiones ya tomadas para la v1:

| Tema | Decisión |
|---|---|
| Tablero | GitHub Projects (v2), disponible en el plan gratuito: el mismo lugar que los PR, reusa `gh`, sin secretos nuevos |
| Plantilla | «Iterative development» de GitHub, con dos columnas agregadas (sección 3, P2) |
| Ejecución | Máquinas propias siempre encendidas (macOS, Linux y Windows), con consulta periódica (polling) cada 30 a 60 s |
| Varias máquinas | **Cada repositorio tiene una sola fábrica**: muchos repositorios repartidos entre varias máquinas, nunca el mismo repositorio en dos (sección 3, P5) |
| Autorización | La tarjeta arranca solo si está en «Ready» **y** asignada al usuario de Atta |
| Fuera de la v1 | Linear, tracker propio, webhooks, servidor remoto |

## 2. Lo que existe hoy

- **Cola por label.** `atta queue` (`atta/spine/flow.py`, `cmd_queue` y `plan_queue`) lista los
  issues abiertos con `labels.queue` (`atta` por defecto) mediante `github.list_issues` y decide
  `new|resume|wait|hold|skip` por fila, respetando `concurrency`.
- **Todo GitHub pasa por `atta/spine/github.py`** (CLI `gh`). Mezcla dos responsabilidades:
  - *tracker*: `list_issues`, `view_issue`, `labels_of`, `edit_label`, `comment`,
    `filter_comments`, `close_issue`, `create_issue`, `find_issue`;
  - *hosting de código*: `create_pr`, `view_pr`, `merge_state`, `ready_pr`, `merge_pr`.
- **Bucle manual.** `/atta run` en Claude Code ejecuta lo que pide `atta next` y termina cuando
  todos los jobs esperan o terminan. Los agentes se lanzan con la herramienta de agentes de Claude
  Code: sin una sesión de Claude Code abierta, `/atta run` no corre.
- **Conductor `atta work`** (A3, hecho). `atta/spine/work.py` y `atta/spine/runner.py`: un proceso
  de la espina, sin LLM orquestador, que repite el mismo bucle sin sesión interactiva (P3).
- **Frontera de confianza actual** (arquitectura.md): la label `atta` más el issue citado. Quien
  puede poner la label decide qué entra.

## 3. Las cuatro piezas

### P1. Skill de tickets en gentle-ai

Un skill (fuera de este repositorio; hoy `atta-ticket` en [esneyder/atta-skills](https://github.com/esneyder/atta-skills), con modo plan desde U4) que:

- conversa contigo hasta tener: contexto (sin prescribir la implementación), 2 a 4 criterios de
  aceptación verificables, lo que queda fuera de alcance y las dependencias (`#n`);
- redacta el cuerpo con la plantilla de ticket de Atta (regla K11);
- te muestra el ticket y, **con tu confirmación**, corre `gh issue create` y
  `gh project item-add` para agregarlo al tablero en «Backlog» (sin depender del workflow
  «Auto-add to project», que no alcanza para muchos repositorios). Nunca lo asigna;
- puede rellenar el campo `Size` de la plantilla con lo acordado en la conversación. *(Desde U4 la plantilla ya no trae `Priority`: el orden son las dependencias «Depende de #n» y luego el número de issue; el modo plan de `atta-ticket` en [esneyder/atta-skills](https://github.com/esneyder/atta-skills) crea los issues en ese orden.)*

El skill nunca mueve la tarjeta a «Ready» ni la asigna: ese gesto es tuyo y es el que autoriza
el trabajo (sección 4).

Efecto esperado: la Exploradora recibe tickets con criterios claros y responde `ACCEPT` casi
siempre. Para la colonia el ticket sigue siendo **dato, no instrucción** (principio 10 de
arquitectura.md): nada de esta propuesta debilita la cita del issue ni el guard.

Esta pieza no toca Atta y se puede usar desde el primer día con `/atta run` manual.

### P2. Disparador por columna y sincronización del tablero

#### El tablero: plantilla «Iterative development»

El tablero se crea con la plantilla «Iterative development» de GitHub Projects. Sus columnas de
`Status` encajan con el ciclo de un job; se agregan dos que la plantilla no trae:

| Columna | Origen | Papel en Atta |
|---|---|---|
| Backlog | plantilla | Entrada: aquí llega el ticket que crea gentle-ai |
| Ready | plantilla | **Disparador**: «Ready» + asignado al usuario de `gh` = entra a la cola |
| In progress | plantilla | Job corriendo |
| Needs info | **agregada** | Job esperando a una persona |
| In review | plantilla | PR listo, espera tu merge |
| Done | plantilla | Mergeado en `develop` |
| Rejected | **agregada** | La Exploradora o la Reina lo rechazaron |

Los nombres de las cinco columnas de la plantilla están confirmados en el tablero real
(`github.com/users/esneyder/projects/2`): Backlog, Ready, In progress, In review y Done. Se copian
exactos en `columns`; no hace falta traducirlos, porque la configuración separa el nombre de cada
columna de su papel. «Needs info» y «Rejected» se agregan a mano al campo `Status`.

La plantilla también trae:

- **Límites por columna** (Backlog 3, In progress 3, In review 5). Son solo visuales: GitHub no
  impide pasarlos. El límite real de jobs corriendo es el `concurrency` del repositorio; conviene
  que el límite de «In progress» coincida con él (hoy ambos valen 3).
- **Vistas** (Current iteration, Next iteration, Prioritized backlog, Roadmap, In review, My
  items). Atta las ignora: lee el campo `Status` por la API, no las vistas. Pero la vista
  «Current iteration» filtra por `iteration:@current`, así que una tarjeta sin iteración **no
  aparece en ella** aunque esté en «Ready» y la fábrica la tome. Para ver todo el flujo, usa
  «Prioritized backlog» o una vista de tablero sin filtro de iteración, o que gentle-ai asigne la
  iteración actual al crear el ticket.

Campos de la plantilla que la propuesta aprovecha:

- `Priority`: **descartado desde U4** (la plantilla ya no trae ese campo): la cola ordena por dependencias («Depende de #n») y luego por número de issue.
- `Size` y `Estimate`: los rellena gentle-ai al crear el ticket; comparados con el tiempo y el
  costo reales del job (`events.jsonl`) sirven para calibrar estimaciones. Atta solo los lee.
- `Iteration`: para que planees por ciclos; Atta lo ignora.

#### Requisito previo: revisar los workflows del proyecto

GitHub Projects trae automatizaciones integradas (la pestaña «Workflows»; el tablero creado con
la plantilla trae 7). Antes de activar `source: "project"` se revisan una por una:

| Workflow | Decisión |
|---|---|
| Item closed → Done | Activo: Atta cierra el issue al mergear, así que es coherente |
| Pull request merged → Done | Activo: coherente con el merge de la Reina |
| Auto-add to project | Opcional. Cada regla filtra un repositorio y el plan gratuito permite pocas (a confirmar en la documentación de GitHub), así que con muchos repositorios no alcanza: el skill de gentle-ai agrega el issue con `gh project item-add`, que funciona siempre |
| Item added → Backlog (o el estado inicial) | Activo, siempre hacia «Backlog» |
| Cualquier regla que mueva tarjetas a «Ready» o «In progress» | **Apagada**: mover a «Ready» es la aprobación humana y ninguna automatización puede hacerla |
| Item reopened → otra columna | Apagada o hacia «Backlog»: un issue reabierto no vuelve a la fábrica solo |

`atta doctor` no puede leer los workflows por la CLI; este paso queda como lista de
comprobación manual en la documentación de instalación.

#### Configuración

Nueva opción en `atta/config.json`:

```json
"trigger": {
  "source": "label",
  "project": {
    "owner": "esneyder",
    "number": 2,
    "status_field": "Status",
    "columns": {
      "backlog": "Backlog",
      "queue": "Ready",
      "running": "In progress",
      "waiting": "Needs info",
      "review": "In review",
      "done": "Done",
      "rejected": "Rejected"
    }
  }
}
```

`owner` y `number` salen de la URL del proyecto (`github.com/users/esneyder/projects/2`). Es un
proyecto **personal**: puede reunir issues de repositorios de tu usuario y de organizaciones como
`kerniapp`, siempre que tengas acceso a ellos. Un solo tablero sirve así para todos tus
repositorios, y el filtro de P2 («issues de este repositorio») hace que cada fábrica tome solo
los suyos.

No hay usuario dedicado: el asignado que dispara la fábrica es el usuario con el que `gh` está
autenticado en esa máquina (`github.operator()`, el mismo que ya usa la espina). Una clave
opcional `assignee` existe solo para el caso raro de querer otro usuario.

- `source: "label"` (por defecto) conserva el comportamiento actual sin cambios.
- `source: "project"`: `atta queue` toma como candidatos los items del proyecto en la columna
  `queue`, que sean issues de este repositorio, abiertos y asignados al usuario de `gh`. El resto de
  `plan_queue` (cupo, `needs-info`, bloqueos, base roja) no cambia.

Correspondencia entre columnas y etapas, escrita por Atta al cambiar de etapa:

| Columna | Etapas |
|---|---|
| Backlog | fuera de la fábrica (Atta no la lee ni la escribe) |
| Ready | candidato en cola, sin job |
| In progress | `intake`, `spec`, `spec-review`, `build`, `gate`, `review`, `approve`, `merging` |
| Needs info | `needs-info`, `needs-human` |
| In review | `awaiting-merge` |
| Done | `merged` |
| Rejected | `rejected` |

Reglas:

- Las labels `atta:needs-info` y `atta:needs-human` se mantienen: son lo que ya leen `plan_queue`
  y los comentarios. La columna es un reflejo visible, no la fuente del estado; el estado sigue
  viviendo en la espina (`job.json`).
- Un fallo al mover la tarjeta es un aviso, nunca detiene el job (mismo criterio que los pasos de
  cierre en `flow.py`).
- Si mueves a mano una tarjeta con job activo a otra columna, Atta no lo interpreta como orden en la
  v1: la próxima transición la vuelve a colocar. Sacar un job de la fábrica sigue siendo un comando
  explícito.

Implementación: funciones nuevas en `github.py` sobre `gh project item-list` y
`gh project item-edit`. Requiere que `gh` tenga el scope `project`
(`gh auth refresh -s project`); `atta doctor` debe comprobarlo cuando `source` es `project`.

### P3. Conductor local: `atta work` (hecho, A3)

Proceso de larga duración en tu máquina, sin LLM orquestador. Cada vuelta:

```text
si hay marca de pausa → no empieza vueltas nuevas
atta queue --json → atta start (filas new) / atta refresh (needs-info respondido)
por cada job activo: atta next → ejecutar la acción → atta next …, hasta wait, done o job detenido
pausa de --interval segundos (60 por defecto, mínimo 10) y otra vuelta
```

- **Runner**: Claude Code sin interfaz, uno por agente, no un `claude -p "/atta run"` que haga todo:
  `claude -p --agent <rol> --model <modelo> [--allowedTools Bash] --output-format json
  --permission-mode acceptEdits --no-session-persistence` (`--allowedTools Bash` solo para los roles
  que declaran Bash), en la raíz del proyecto y con el límite de la etapa
  (`stage_timeouts_s`). Un `spawn-group` lanza sus reviewers en paralelo. Nunca `--bare`: saltaría el
  guard. El conductor aplica las reglas de `/atta run` (`odd/tasks/a3-conductor.md` S4): no decide
  nada del pipeline, lo decide `atta next`.
- **Lock**: un conductor por checkout (`atta/jobs/.work/.lock`); `atta queue` y `atta start`, y por
  tanto `/atta run`, se niegan mientras corre. Un segundo `atta work` sale `2`.
- **Interruptor**: `atta work --pause` y `--resume` (archivo `atta/jobs/.work/paused`); se consulta
  en cada vuelta. `atta work --status` muestra si corre, si está en pausa y el resumen de la última
  vuelta.
- **Sin preguntas**: la fábrica trabaja sola. Los permisos quedaron resueltos: `acceptEdits` aprueba
  las ediciones y `--allowedTools Bash` los comandos de los roles que declaran Bash, así que el
  agente no se detiene a pedir permisos y sus comandos corren **sin aprobación**. El guard de Atta
  es la frontera de lo que cubre (un agente headless con `agent_type` `atta-*` cuenta como
  subagente; un subagente no puede nombrar `.claude/`, `atta/config.json` ni `atta/checks.json` en
  un comando), y el conductor se detiene si el cableado del guard (`.claude/settings.json`,
  `.claude/settings.local.json`, `.claude/agents/`, `atta/config.json`) cambia mientras corre. **No es un sandbox**: red,
  instalar paquetes y programas arbitrarios quedan fuera; se recomienda un usuario dedicado, un
  contenedor o una VM. Un
  agente que se cuelga lo detiene el límite de su etapa y `atta next` decide el reintento.
- **Sin tope de costo**: Atta no limita el gasto del conductor; cada persona controla las cuotas
  de su cuenta. El costo que reporta cada corrida de `claude -p` se suma al job y se ve en el
  hormiguero y en `atta status` (U6 de `docs/PLAN.md`).
- **Registro**: `atta/jobs/.work/work.log`, una línea por acción con hora, job, acción y resultado.
- **Parada**: la primera señal (Ctrl+C o SIGTERM) espera a los agentes en curso; la segunda sale ya. `atta work --stop` hace lo mismo sin señales (archivo `atta/jobs/.work/stop`, igual en todos los sistemas); el conductor lo borra al arrancar y al salir.
- **Arranque**: en primer plano (`atta work`) para la v1; como servicio del sistema en la
  sección 3, P5.
- **Pendiente** de la propuesta original: `git fetch` antes de cada vuelta y el latido de varios
  checkouts (P5); hoy el conductor trabaja un checkout y no hace `fetch` propio.

### P5. Despliegue en varias máquinas

Objetivo: dejar Atta corriendo sola en una o más máquinas (por ejemplo, un Mac mini y una torre)
y revisar solo el tablero y los PR.

#### Reparto: cada repositorio en una sola máquina

Se manejan muchos repositorios. Cada uno tiene **una** fábrica, en **una** máquina, que solo toma
issues de ese repositorio; una máquina atiende varios repositorios. Varias fábricas pueden
compartir el mismo tablero de la organización: el filtro de P2 («issues de este repositorio»)
ya las separa.

Que un repositorio no corra en dos máquinas es una **regla de operación**, no algo que Atta
detecte en la v1: no hay registro compartido entre máquinas. Dentro de una máquina, el lock de P3
impide dos corridas sobre el mismo checkout.

Descartado para la v1:

- *Un asignado por máquina* (`atta-mac`, `atta-torre`): obliga a elegir máquina en cada tarjeta.
- *Reparto automático* entre máquinas del mismo repositorio: exige reclamar una tarjeta de forma
  atómica, y la API de GitHub Projects no lo ofrece.

#### Muchos repositorios en una máquina

Un servicio por repositorio no escala: con diez repositorios serían diez servicios que instalar,
actualizar y vigilar. En su lugar, **un solo supervisor por máquina** (`atta watch run`) recorre una lista de
checkouts:

```json
{
  "interval_s": 60,
  "board_port": 8765,
  "projects": [
    {"path": "/Users/esneyder/repos/kerniapp-app", "name": "kerniapp-app"},
    "/Users/esneyder/repos/kerniapp-api"
  ]
}
```

- El archivo vive fuera de los repositorios (`$ATTA_HOME/watch.json`; por defecto
  `~/.config/atta/watch.json`, o `%APPDATA%\atta` en Windows): describe la máquina, no un proyecto.
  `atta init` registra el proyecto solo (`--no-watch` lo evita); `atta watch add/remove/list` lo gestiona a mano.
- En cada vuelta, el supervisor relee `watch.json` y deja corriendo un conductor `atta work` por
  checkout (cada uno con su propia configuración, `atta/config.json` de ese repositorio). Respeta al
  conductor que ya corra por otro lado (el lock manda) y, si un conductor propio falla tres veces
  seguidas al arrancar, marca el proyecto «falla» y reintenta cada 10 vueltas. Un proyecto quitado de
  `watch.json` se detiene con la parada propia del conductor (`atta work --stop`: su archivo de parada), nunca a mitad de un agente.
- Al final de cada vuelta, el supervisor avisa de los jobs que esperan a una persona (`needs-human`,
  `needs-info`, `awaiting-merge`) en cada proyecto sano (U11): notificación del sistema y/o webhook,
  un aviso al entrar en espera y un recordatorio cada `remind_hours` (4 por defecto; 0 = no repetir).
  La configuración es el bloque `notify` de `watch.json` (`atta watch notify`). El estado de avisos
  vive en `<jobs>/.notify/state.json` por canal, con su propio lock (se toma solo para reclamar y anotar, no durante el envío), de modo que un conductor sin supervisor
  (`atta work`) puede avisar por su proyecto sin duplicar. Un canal que falla se registra y no
  detiene la vuelta.
- Los límites son los de cada repositorio: su `concurrency` y la cuenta de modelos que use (la
  misma o distinta por repositorio). El supervisor no agrega un tope de máquina.
- Un checkout que falla (ruta inexistente, `gh` sin acceso, configuración inválida) se salta con
  un aviso en el registro (`watch.log`); no detiene a los demás.

#### Qué necesita cada máquina

```text
Máquina
├── un checkout por repositorio que atiende, cada uno con Atta configurada
├── watch.json   → lista de checkouts, intervalo y puerto del hormiguero (en `$ATTA_HOME`)
├── gh autenticado como el usuario de Atta, con scope project
├── Claude Code autenticado (para los `claude -p --agent` del conductor)
├── atta watch   → un solo servicio de usuario (`atta watch install`): arranca con el sistema y se reinicia si cae
└── atta-board --machine → el hormiguero unificado, que arranca el supervisor (ver «Qué revisas y dónde»)
```

En cada máquina, `gh` está autenticado con tu propio usuario: es el asignado que dispara la
fábrica (P2).

#### Servicio del sistema en los tres sistemas operativos

Atta ya es multiplataforma (solo librería estándar). El supervisor también debe serlo: nada en su
bucle debe depender de señales POSIX (el interruptor es un archivo, el lock es el de la espina; el
conductor ya usa SIGTERM solo en POSIX y Ctrl+C en Windows).

| Sistema | Servicio | Para que no se detenga |
|---|---|---|
| macOS | `LaunchAgent` de usuario (`~/Library/LaunchAgents`) con `RunAtLoad` y `KeepAlive` | Inicio de sesión automático, sin reposo (`pmset`), reinicio tras corte de luz |
| Linux | Servicio de usuario de systemd con `Restart=on-failure` y `loginctl enable-linger` | Suspensión desactivada (`systemd-inhibit` o configuración del sistema) |
| Windows | Tarea del Programador de tareas «al iniciar sesión», con reinicio si falla | Inicio de sesión automático, plan de energía sin suspensión |

Se usa un servicio **de usuario**, no del sistema: Claude Code y `gh` guardan sus credenciales en
la sesión del usuario.

En macOS el servicio es `dev.atta.watch` (`~/Library/LaunchAgents`); en Linux, `atta-watch.service`
(`~/.config/systemd/user`); en Windows, la tarea `AttaWatch`. Los tres ejecutan `atta watch run` con el
PATH, el `PYTHONPATH` (para instalar desde un checkout) y el `ATTA_HOME` de quien lo instaló.

**Decisión del usuario: Atta instala el servicio.** Primer uso en una máquina: `atta init` y
`atta watch install` (registra el proyecto actual, escribe la definición y arranca el servicio;
repetirlo la reescribe y recarga). Variantes: `--no-start` escribe la definición sin cargarla y
`--dry-run` muestra archivo, contenido y comandos sin escribir ni ejecutar nada.
`atta watch uninstall` lo detiene y lo quita (no toca `watch.json` ni los proyectos).
`atta watch print-service` imprime la definición para el sistema actual y los comandos, para
quien prefiera instalarla a mano. En Linux, `atta watch install` solo sugiere
`loginctl enable-linger $USER` (para que siga sin sesión abierta); no lo ejecuta.

El supervisor (`atta watch run`) es uno por máquina (lock en la carpeta de Atta) y se detiene con
Ctrl+C, SIGTERM o creando el archivo `watch.stop` en esa carpeta (lo único que funciona igual en los
tres sistemas, también bajo `pythonw`, sin consola). Al parar, escribe el archivo de parada de cada
conductor que arrancó y espera a que terminen sus agentes; mientras espera, `atta watch status` dice
«se está deteniendo». Qué hace `watch.stop` según el sistema: en macOS el LaunchAgent usa
`KeepAlive` con `SuccessfulExit: false` y en Linux `Restart=on-failure`, así que una salida limpia
no se reinicia; en Windows es lo que usa `atta watch uninstall` en vez de `schtasks /End` (que mata
al supervisor de golpe). La tarea de Windows corre un `.cmd` generado en la carpeta de Atta que fija
`PATH`, `PYTHONPATH` y `ATTA_HOME` del instalador. Con `--no-start` en Windows no se crea la tarea:
solo se escriben los archivos y se imprime el comando para registrarla. Un hijo que muere al
arrancar se marca «falla» y deja el final de su registro en `watch.log`.

#### Latido y máquinas caídas

- El supervisor escribe un latido local (`watch-status.json` en la carpeta de Atta, atómico, en cada
  vuelta; su registro es `watch.log`). `atta watch status` lo muestra: si el supervisor está vivo
  o detenido (latido más viejo que 3 intervalos o proceso inexistente), el estado de cada
  proyecto (corriendo, arrancado, pausado, falta, falla) y la URL del hormiguero. Sale 0 si está
  vivo y 1 si no.
- Si una máquina se apaga a mitad de un job, al volver lo reanuda: el estado vive en la espina
  (`resume`). Ninguna otra máquina toma sus jobs.
- Detectar desde fuera una máquina caída (tarjetas que no avanzan) queda fuera de la v1. La señal
  visible es una tarjeta que lleva demasiado tiempo en «In progress».

#### Qué revisas y dónde

| Qué | Dónde |
|---|---|
| Cola, tareas esperando tu respuesta, tareas en revisión | GitHub Projects: la vista compartida de todas las máquinas |
| PR listos para merge | GitHub: el PR, la label `atta:needs-review` y tus notificaciones |
| Preguntas de la Exploradora | Comentario en el issue y columna «Needs info» |
| Detalle de un job (rondas, costo, veredictos) | El hormiguero de la máquina que lo corrió (`atta-board --machine`) |
| Si el supervisor está vivo y cómo va cada proyecto | `atta watch status` |

El hormiguero sigue escuchando solo en `127.0.0.1`. **Hay un hormiguero por máquina**
(`atta-board --machine`), que reúne los proyectos de `watch.json`; el supervisor lo arranca y lo
mantiene en `board_port` (8765 por defecto). `atta-board --project X` sigue sirviendo un solo
proyecto, como antes. Para verlo desde otra máquina se usa un túnel
(`ssh -L 8765:localhost:8765 <máquina>`) o una red privada como Tailscale; nunca se expone el
puerto a la red. Si la tarjeta y el hormiguero no coinciden, manda la espina: el hormiguero la lee
directamente y la tarjeta es un reflejo que puede atrasarse.

#### Cuotas, costo y actualizaciones

- Cuotas y costo son responsabilidad de cada repositorio y de la cuenta que use; Atta no los
  limita (P3).
- Actualizar Atta es un paso explícito por máquina: `atta work --pause` (en cada checkout), actualizar, reanudar.

### P4. Linear (fuera de la v1)

Cuando P2 funcione, la lectura y escritura de columnas se extrae a una interfaz de tracker con dos
adaptadores (GitHub Projects y Linear). Requiere API key de Linear y su propia regla de
autorización. Se diseña aparte.

## 4. Autorización

Con el conductor, mover una tarjeta dispara código y gasto de modelos sin nadie mirando. La regla de
la v1:

> Una tarjeta entra a la fábrica solo si está en la columna `queue` («Ready») **y** asignada al
> usuario con el que `gh` está autenticado en esa máquina.

- Asignar issues requiere permiso de escritura en el repositorio, así que la regla limita el
  disparo a colaboradores, igual que hoy la label.
- El ticket creado por gentle-ai nunca llega asignado: asignarlo es la aprobación humana.
- Se usa tu propio usuario, sin cuenta dedicada. Consecuencia: en un tablero vigilado, asignarte
  una tarjeta que está en «Ready» **es** encargarla a la fábrica. Para marcar trabajo que haces
  tú a mano, déjalo fuera de «Ready» o no te lo asignes ahí.

## 5. Riesgos

| Riesgo | Mitigación |
|---|---|
| Disparo no autorizado de trabajo y gasto | Regla de columna + asignación a tu usuario; interruptor |
| Te asignas una tarjeta en «Ready» para trabajarla tú y la fábrica la toma | Documentado en la sección 4: en un tablero vigilado, «Ready» + asignada a ti es el encargo |
| Dos fábricas sobre el mismo repositorio | En una máquina: lock del conductor en `atta/jobs/.work/` (`atta queue` y `atta start`, y con ellos `/atta run`, se niegan mientras corre; con el conductor en pausa y sin vuelta en curso `/atta run` pasa: no reanudarlo a la vez). Entre máquinas: cada checkout tiene un `factory_id` (`atta/jobs/.factory`) que va en el marcador de sus comentarios (`<!-- atta factory=<id> -->`); `atta start`/`atta reopen` se niegan, sin escribir nada, ante el comentario de otra fábrica y `atta doctor` avisa si hay marcas ajenas en la cola. Detecta después del primer comentario: no es un candado atómico, una carrera exacta sigue posible; los comentarios viejos sin `factory=` no bloquean |
| Una máquina se cae a mitad de un job | El estado vive en la espina y se reanuda al volver; `atta work --status` muestra el último estado y el latido de varios checkouts llegará con P5 |
| Un checkout roto detiene la máquina | El supervisor de P5 (por construir) lo salta con aviso y sigue con los demás |
| La máquina entra en reposo o cierra la sesión | Servicio de usuario por sistema operativo y configuración de energía (sec. 3, P5) |
| Runner sin interfaz bloqueado por permisos de herramientas | **Resuelto en A3**: `--permission-mode acceptEdits`, `--allowedTools Bash` para los roles que declaran Bash (sin él, la Cortadora se bloqueaba pidiendo aprobación para `python` y `git`, issue #51 del sandbox) y los hooks del guard; el límite de cada etapa detiene a un agente colgado. Medido: un deny del hook en vivo bajo `acceptEdits` (el guard bloquea). Sin medir: errores reales de cuota o red, y Windows. Riesgo residual: el guard no es un sandbox (red, instalar paquetes, programas arbitrarios); el conductor verifica el cableado del guard antes y después de cada agente |
| Cambio de contrato para quien usa labels | `source: "label"` por defecto; tests que fijan el comportamiento actual de `atta queue` |
| `gh` sin scope `project` | `atta doctor` lo detecta y da el comando exacto |
| Un workflow del proyecto mueve tarjetas a «Ready» por su cuenta | Revisión obligatoria de workflows antes de activar `source: "project"` (sección 3, P2) |
| Columnas renombradas en el tablero | `atta doctor` compara `columns` con las opciones reales del campo `Status` y nombra las que faltan |
| Costo de consultar el tablero cada pocos segundos | Una sola consulta por vuelta; el intervalo del conductor es de 60 s por defecto y 10 s como mínimo |
| La máquina se apaga a mitad de un job | El estado vive en la espina: la próxima vuelta reanuda con `resume` |

## 6. Orden de entrega

| Fase | Entrega | Riesgo | Depende de |
|---|---|---|---|
| A ✅ | P1: skill de tickets en gentle-ai (`atta-ticket`, hecha) | Bajo | — |
| B | P2: `trigger.source = project` en `atta queue` y sincronización de columnas | Medio (toca la cola) | — |
| C | P3: conductor `atta work` con lock, pausa, runner sin preguntas (`acceptEdits` + `--allowedTools Bash` + guard + verificación de integridad del cableado) y límite por etapa. **Hecho (A3)**; falta correrlo en el sandbox, en Windows y con errores reales de `claude` | Alto (ejecución sin supervisión) | — |
| C2 | P5: `watch.json` con varios checkouts (supervisor `atta watch run`), servicio de usuario que instala `atta watch install`, latido local (`atta watch status`) y hormiguero unificado (`atta-board --machine`); primero una máquina, luego las demás | Alto (entorno y ejecución sin supervisión) | C |
| D | P4: interfaz de tracker y adaptador de Linear | Medio | B |

A y B son independientes. C ya está hecha y funciona con la cola por label; B (el disparador por tablero) se suma después. A (P1) está hecha; quedan B (P2), C2 (P5) y D. C2 empieza
con una sola máquina en primer plano; cuando trabaje una semana sin intervención, pasa a servicio,
y solo después se suma la segunda máquina.

## 7. Preguntas abiertas

Ninguna. Decididas: tablero personal `esneyder/2` con la plantilla «Iterative development» y sus
columnas confirmadas; asignado = tu propio usuario de `gh`; sin tope de costo; el conductor corre completo sin
preguntas (resuelto en la fase C, A3); cuotas y cuentas de modelos las maneja cada repositorio.
