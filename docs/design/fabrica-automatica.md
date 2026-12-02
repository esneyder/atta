# Fábrica automática: del plan en gentle-ai al tablero y a la colonia

Estado: **propuesta**, sin implementar. Complementa a [arquitectura.md](arquitectura.md).

## 1. Objetivo

Hoy la fábrica arranca a mano: alguien pone la label `atta` en un issue, abre Claude Code y corre
`/atta run`. Esta propuesta convierte ese flujo en uno continuo:

1. **Planeas** la tarea en tu máquina con gentle-ai (Pi) hasta que el qué y el "terminado" están
   claros.
2. gentle-ai **crea el ticket** como issue de GitHub, ya con el formato que la Exploradora espera,
   y lo agrega al tablero del proyecto.
3. **Mueves la tarjeta** a «Ready» y la **asignas a Atta**.
4. Un vigilante local **detecta** la tarjeta en menos de un minuto y **lanza la fábrica** sin que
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
  Code: sin una sesión de Claude Code no hay fábrica.
- **Frontera de confianza actual** (arquitectura.md): la label `atta` más el issue citado. Quien
  puede poner la label decide qué entra.

## 3. Las cuatro piezas

### P1. Skill de tickets en gentle-ai

Un skill de Pi (fuera de este repositorio, en la configuración de gentle-ai) que:

- conversa contigo hasta tener: contexto (sin prescribir la implementación), 2 a 4 criterios de
  aceptación verificables, lo que queda fuera de alcance y las dependencias (`#n`);
- redacta el cuerpo con la plantilla de ticket de Atta (regla K11);
- te muestra el ticket y, **con tu confirmación**, corre `gh issue create` y
  `gh project item-add` para agregarlo al tablero en «Backlog» (sin depender del workflow
  «Auto-add to project», que no alcanza para muchos repositorios). Nunca lo asigna;
- puede rellenar los campos `Priority` y `Size` de la plantilla con lo acordado en la conversación.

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

- `Priority`: ordenar los candidatos `new` de la cola por prioridad en lugar de por número de
  issue (fase B; el orden actual se conserva cuando el campo está vacío).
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
    "priority_field": "Priority",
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

### P3. Vigilante local: `atta watch`

Proceso de larga duración en tu máquina:

```text
cada intervalo (30-60 s):
  si existe el interruptor de apagado → no hace nada
  si hay una corrida en curso (lock) → no hace nada
  atta queue --json
  si hay filas new o resume → lanza el runner y espera a que termine
```

- **Runner**: Claude Code sin interfaz, `claude -p "/atta run"`, en la raíz del proyecto. El
  vigilante no decide nada del pipeline: solo dispara el mismo bucle que hoy corres a mano.
- **Lock**: una sola corrida por repositorio a la vez (archivo en `atta/jobs/`, como los locks
  existentes de la espina).
- **Interruptor**: un archivo (por ejemplo `atta/jobs/.paused`) o `atta watch --pause`; el
  vigilante lo consulta en cada vuelta.
- **Sin preguntas**: la fábrica trabaja sola. El runner corre el bucle completo sin detenerse a
  pedir permisos: los permisos que necesita la colonia quedan preconfigurados para Claude Code sin
  interfaz, y el guard de Atta sigue siendo la frontera de lo que los agentes pueden hacer. Si aun
  así el runner se queda esperando, un tiempo máximo por corrida lo detiene y queda escrito en el
  registro; la próxima vuelta retoma desde la espina.
- **Sin tope de costo**: Atta no mide ni limita el gasto del vigilante. Cada persona controla el
  costo y las cuotas de su cuenta por su lado; la telemetría existente (`events.jsonl`,
  `atta summary`) sigue disponible para consultarlo.
- **Registro**: cada vuelta con trabajo deja una línea con hora, filas consideradas, salida y
  duración del runner.
- **Actualización del checkout**: `git fetch` antes de cada corrida, para que los jobs nuevos partan
  del `develop` remoto actual.
- **Latido**: cada pocos minutos, el vigilante registra que sigue vivo (sección 3, P5).
- **Arranque**: en primer plano (`atta watch`) para la v1; como servicio del sistema en la
  sección 3, P5.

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
actualizar y vigilar. En su lugar, **un solo `atta watch` por máquina** recorre una lista de
checkouts:

```json
{
  "interval_s": 60,
  "projects": [
    "/Users/esneyder/repos/kerniapp-app",
    "/Users/esneyder/repos/kerniapp-api"
  ]
}
```

- El archivo vive fuera de los repositorios (por ejemplo `~/.config/atta/watch.json`, o la ruta
  equivalente en Windows): describe la máquina, no un proyecto.
- En cada vuelta, el vigilante consulta la cola de cada checkout con su propia configuración
  (`atta/config.json` de ese repositorio) y lanza el runner en el checkout que tenga trabajo.
- Los límites son los de cada repositorio: su `concurrency` y la cuenta de modelos que use (la
  misma o distinta por repositorio). El vigilante no agrega un tope de máquina.
- Un checkout que falla (ruta inexistente, `gh` sin acceso, configuración inválida) se salta con
  un aviso en el registro; no detiene a los demás.

#### Qué necesita cada máquina

```text
Máquina
├── un checkout por repositorio que atiende, cada uno con Atta configurada
├── watch.json   → lista de checkouts e intervalo de consulta
├── gh autenticado como el usuario de Atta, con scope project
├── Claude Code autenticado (para `claude -p "/atta run"`)
├── atta watch   → un solo servicio: arranca con el sistema y se reinicia si cae
└── atta-board   → el hormiguero, uno por checkout (ver «Qué revisas y dónde»)
```

En cada máquina, `gh` está autenticado con tu propio usuario: es el asignado que dispara la
fábrica (P2).

#### Servicio del sistema en los tres sistemas operativos

Atta ya es multiplataforma (solo librería estándar). El vigilante también debe serlo: nada en su
bucle depende de señales POSIX (el interruptor es un archivo, el lock es el de la espina).

| Sistema | Servicio | Para que no se detenga |
|---|---|---|
| macOS | `LaunchAgent` de usuario (`~/Library/LaunchAgents`) con `RunAtLoad` y `KeepAlive` | Inicio de sesión automático, sin reposo (`pmset`), reinicio tras corte de luz |
| Linux | Servicio de usuario de systemd con `Restart=on-failure` y `loginctl enable-linger` | Suspensión desactivada (`systemd-inhibit` o configuración del sistema) |
| Windows | Tarea del Programador de tareas «al iniciar sesión», con reinicio si falla | Inicio de sesión automático, plan de energía sin suspensión |

Se usa un servicio **de usuario**, no del sistema: Claude Code y `gh` guardan sus credenciales en
la sesión del usuario.

`atta watch --print-service` imprime la definición del servicio para el sistema actual, con las
rutas de esa máquina, y el comando para instalarla. Atta **no** la instala sola: instalar un
servicio es un cambio en el entorno que hace la persona.

#### Latido y máquinas caídas

- El vigilante escribe un latido local (hora de la última vuelta y de la última corrida por
  checkout). `atta watch --status` lo muestra: si está vivo, pausado o qué checkout falló.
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
| Detalle de un job (rondas, costo, veredictos) | El hormiguero de la máquina que lo corrió |

El hormiguero sigue igual: de solo lectura y escuchando solo en `127.0.0.1`. Hoy muestra un
proyecto por proceso, así que con varios repositorios en una máquina hay un hormiguero por
checkout, cada uno en su puerto. Un hormiguero que reúna todos los checkouts de `watch.json` es
una mejora futura, no parte de la v1. Para verlo desde otra máquina se usa un túnel
(`ssh -L 8765:localhost:8765 <máquina>`) o una red privada como Tailscale; nunca se expone el
puerto a la red. Si la tarjeta y el hormiguero no coinciden, manda la espina: el hormiguero la lee
directamente y la tarjeta es un reflejo que puede atrasarse.

#### Cuotas, costo y actualizaciones

- Cuotas y costo son responsabilidad de cada repositorio y de la cuenta que use; Atta no los
  limita (P3).
- Actualizar Atta es un paso explícito por máquina: `atta watch --pause`, actualizar, reanudar.

### P4. Linear (fuera de la v1)

Cuando P2 funcione, la lectura y escritura de columnas se extrae a una interfaz de tracker con dos
adaptadores (GitHub Projects y Linear). Requiere API key de Linear y su propia regla de
autorización. Se diseña aparte.

## 4. Autorización

Con el vigilante, mover una tarjeta dispara código y gasto de modelos sin nadie mirando. La regla de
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
| Dos fábricas sobre el mismo repositorio | En una máquina: lock del vigilante (`/atta run` manual también lo respeta). Entre máquinas: regla de operación (cada repositorio en una sola máquina), sin detección en la v1 |
| Una máquina se cae a mitad de un job | El estado vive en la espina y se reanuda al volver; `atta watch --status` muestra el latido local |
| Un checkout roto detiene la máquina | El vigilante lo salta con aviso y sigue con los demás |
| La máquina entra en reposo o cierra la sesión | Servicio de usuario por sistema operativo y configuración de energía (sec. 3, P5) |
| Runner sin interfaz bloqueado por permisos de herramientas | Requisito de P3: permisos preconfigurados y probados en macOS, Linux y Windows; tiempo máximo por corrida como red de seguridad |
| Cambio de contrato para quien usa labels | `source: "label"` por defecto; tests que fijan el comportamiento actual de `atta queue` |
| `gh` sin scope `project` | `atta doctor` lo detecta y da el comando exacto |
| Un workflow del proyecto mueve tarjetas a «Ready» por su cuenta | Revisión obligatoria de workflows antes de activar `source: "project"` (sección 3, P2) |
| Columnas renombradas en el tablero | `atta doctor` compara `columns` con las opciones reales del campo `Status` y nombra las que faltan |
| Costo de consultar el tablero cada pocos segundos | Intervalo mínimo de 30 s; una sola consulta por vuelta |
| La máquina se apaga a mitad de un job | El estado vive en la espina: la próxima vuelta reanuda con `resume` |

## 6. Orden de entrega

| Fase | Entrega | Riesgo | Depende de |
|---|---|---|---|
| A | P1: skill de tickets en gentle-ai | Bajo | — |
| B | P2: `trigger.source = project` en `atta queue` y sincronización de columnas | Medio (toca la cola) | — |
| C | P3: `atta watch` con lock, interruptor, runner sin preguntas y tiempo máximo por corrida | Alto (ejecución sin supervisión) | B |
| C2 | P5: `watch.json` con varios checkouts, servicio por sistema operativo y latido local; primero una máquina, luego las demás | Alto (entorno y ejecución sin supervisión) | C |
| D | P4: interfaz de tracker y adaptador de Linear | Medio | B |

A y B son independientes. C no empieza hasta que B esté probada con `/atta run` manual. C2 empieza
con una sola máquina en primer plano; cuando trabaje una semana sin intervención, pasa a servicio,
y solo después se suma la segunda máquina.

## 7. Preguntas abiertas

Ninguna. Decididas: tablero personal `esneyder/2` con la plantilla «Iterative development» y sus
columnas confirmadas; asignado = tu propio usuario de `gh`; sin tope de costo; el runner corre completo sin
preguntas (requisito de la fase C); cuotas y cuentas de modelos las maneja cada repositorio.
