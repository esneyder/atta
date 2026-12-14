<p align="center">
  <img src="docs/assets/atta-banner.svg" alt="Atta · Tu colonia de agentes de software" width="100%">
</p>

<p align="center">
  <a href="https://github.com/esneyder/atta/actions/workflows/ci.yml"><img src="https://github.com/esneyder/atta/actions/workflows/ci.yml/badge.svg?branch=develop" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-2F6B35" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-A0381A" alt="Windows, macOS y Linux">
  <img src="https://img.shields.io/badge/dependencias-solo%20stdlib-D39B2A" alt="Sin dependencias">
  <img src="https://img.shields.io/badge/integra%20en-develop-24170F" alt="Integra en develop">
</p>

<p align="center">
  <a href="#instalación">Instalar</a> ·
  <a href="#primeros-pasos">Primeros pasos</a> ·
  <a href="#arquitectura">Arquitectura</a> ·
  <a href="#el-camino-de-un-issue">Flujo</a> ·
  <a href="#uso-diario">Uso diario</a> ·
  <a href="docs/GUIA.md">Guía completa</a>
</p>

<p align="center">
  <a href="https://github.com/esneyder/atta/releases/tag/v0.2.0"><img src="docs/assets/atta-video-poster.png" alt="Video de Atta (44 s): la colonia toma el issue #715 y lo lleva al merge en 22 minutos" width="80%"></a>
  <br>
  <sub>▶ <a href="https://github.com/esneyder/atta/releases/tag/v0.2.0">Mira el video de 44 s</a> (16:9 y 9:16, adjuntos al release v0.2.0)</sub>
</p>

**Tu colonia de agentes de software.** Le pones la label `atta` a un issue y una colonia de agentes
lo evalúa, lo especifica, lo construye, lo prueba, lo revisa, abre el pull request contra `develop`
y lo mergea cuando la Reina lo aprueba.

El nombre viene de *Atta laevigata*, la hormiga culona de Santander: las cortadoras no se comen las
hojas, las llevan al hormiguero y con ellas cultivan su alimento. Aquí los issues son las hojas, el
repositorio es el hormiguero y el código es el jardín.

| | |
|---|---|
| **Lo mecánico es script** | Estados, Filtro, merge y guardas son código determinista (la *espina*): ningún prompt los convence. |
| **El juicio es de los agentes** | Cada rol escribe un solo artefacto cuya primera línea es un veredicto que la espina valida. |
| **Modelo según el riesgo** | Haiku para lo simple, Sonnet para lo normal, Opus solo con riesgo alto o tras una ronda fallida. |
| **`main` nunca** | Atta integra siempre en `develop`; el release a `main` es tuyo. |
| **Todo queda escrito** | Cada job deja sus artefactos y un `events.jsonl` con tiempos, modelos y costo: se puede reanudar. |

<table>
  <tr>
    <td width="50%"><img src="docs/assets/hormiguero-claro.png" alt="El hormiguero, vista Camino: cada job en la etapa de su rol y la columna «te necesitan»"></td>
    <td width="50%"><img src="docs/assets/hormiguero-te-necesita.png" alt="Panel «te necesita»: la causa, lo que pide la Reina y el cuadro para responder"></td>
  </tr>
  <tr>
    <td align="center"><b>Camino</b>: cada job en la etapa de su rol; la hormiga marca el trabajo en curso.</td>
    <td align="center"><b>Te necesita</b>: la causa, la pregunta real y dónde responder.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/assets/hormiguero-detalle.png" alt="Detalle de un job: línea de tiempo por ronda, datos, tiempo por etapa y revisiones"></td>
    <td width="50%"><img src="docs/assets/hormiguero-oscuro.png" alt="El hormiguero en tema oscuro"></td>
  </tr>
  <tr>
    <td align="center"><b>Detalle</b>: rondas, veredictos, tiempo por etapa y costo.</td>
    <td align="center"><b>Tema oscuro</b>: la misma paleta, de noche.</td>
  </tr>
</table>

---

## Arquitectura

Atta separa tres capas: **GitHub** (issues, PR, labels), la **espina** (el CLI `atta`, en Python
sin dependencias, dueño de todo el estado) y los **agentes** de Claude Code, que solo leen archivos y
devuelven un artefacto. El estado vive en archivos dentro de cada proyecto (`atta/jobs/<id>/`).

```mermaid
flowchart LR
  subgraph GH["GitHub"]
    I["Issues con label atta"]
    PR["PR contra develop"]
  end

  subgraph M["Tu máquina"]
    W["atta watch<br/>servicio de usuario"]
    C["atta work<br/>conductor, uno por proyecto"]
    B["atta-board<br/>el hormiguero :8765"]
    S["Espina: CLI atta<br/>queue · start · next · gate · merge"]
    G["atta guard<br/>hook PreToolUse"]
    A["Agentes de Claude Code<br/>claude -p --agent atta-*"]
    J[("atta/jobs/ID/<br/>job.json · events.jsonl<br/>artefactos .md")]
    WT[".worktrees/ID<br/>rama atta/ID"]
  end

  W -->|mantiene vivo| C
  W -->|sirve| B
  C -->|pregunta qué sigue| S
  S -->|"acción: spawn agente"| C
  C -->|lanza| A
  A -->|cada herramienta pasa por| G
  A -->|escribe código y tests| WT
  A -->|un artefacto con veredicto| J
  S <-->|único escritor de job.json| J
  S -->|"Filtro: checks.json"| WT
  S <-->|gh: cola, comentarios, labels| I
  S -->|push, PR, merge seguro| PR
  B -->|lee y responde| J
```

| Pieza | Qué es | Dónde |
|---|---|---|
| **Espina** | Estados y transiciones legales, router por riesgo, Filtro, merge, memoria. Decide el siguiente paso con `atta next`. | `atta/spine/` |
| **Conductor** | `atta work`: repite cola → `start`/`refresh` → `next` y lanza cada agente sin una sesión abierta. `/atta run` hace lo mismo dentro de Claude Code. | `atta/spine/work.py` |
| **Colonia** | 12 agentes (`.claude/agents/atta-*.md`) que copia `atta init`, más `/atta` y los menús `/atta:*`. | `atta/templates/claude/` |
| **Guard** | Hook que niega a los agentes push fuera de `atta/*`, `gh pr merge`, rutas protegidas y escrituras por shell. | `atta/spine/guard.py` |
| **Hormiguero** | Dashboard local: vistas Mesa y Camino, detalle por job y respuestas a la colonia. | `atta/board/`, `atta-board` |
| **Máquina** | `atta watch`: un servicio (launchd, systemd o Programador de tareas) con un conductor por proyecto de `watch.json` y un hormiguero para todos. | `atta/spine/supervisor.py` |

La configuración de cada proyecto vive en `atta/config.json` (rondas, ruteo, entrega, riesgo) y
`atta/checks.json` (los checks del Filtro). El registro de proyectos de la máquina está en
`~/.config/atta/watch.json` (`%APPDATA%\atta` en Windows). Runtime soportado: **Claude Code**; Pi
es la fase F5. Detalle y decisiones en [`docs/design/arquitectura.md`](docs/design/arquitectura.md).

---

## El camino de un issue

Cada vuelta `build → gate → review` es una **ronda**: hasta 3 por contador y 6 en total. Al tope, el
job pasa a `needs-human`; tu respuesta abre una ronda propia que no gasta ese tope.

```mermaid
flowchart TD
  Issue(["Issue con label atta"]) --> intake
  intake{"Exploradora<br/>intake"} -->|ACCEPT + riesgo| spec
  intake -->|NEEDS-INFO| info["needs-info<br/>espera al autor"] --> intake
  intake -->|REJECT| rejected([rejected])

  spec["Guía<br/>spec"] -->|riesgo medio o alto| sr{"Vigía<br/>spec-review"}
  spec -->|riesgo bajo| build
  sr -->|REVISE| spec
  sr -->|READY| build

  build["Cortadora<br/>build en atta/ID"] -->|primera vez: PR en borrador| gate
  gate{"Filtro<br/>checks + alcance + riesgo"} -->|FAIL del código| build
  gate -->|FAIL de config, base en rojo o entorno| human
  gate -->|PASS| review

  review{"Jardineras · Soldado · Rastreador<br/>review"} -->|CHANGES blocker o major| ref{"Refutador"}
  ref -->|UPHELD o PARTIAL| build
  ref -->|REFUTED| approve
  review -->|PASS| approve

  approve{"Reina<br/>approve"} -->|riesgo ≤ auto_merge_up_to| merging["merging<br/>sync + gh pr merge"]
  approve -->|riesgo mayor| awaiting["awaiting-merge<br/>tú mergeas"]
  approve -->|ESCALATE| human["needs-human<br/>te necesita"]
  merging --> merged([merged en develop])
  awaiting --> merged
  human -->|tu feedback| build
  human -->|rechazar| rejected
```

### La colonia

| Rol | Etapa | Artefacto · primera línea |
|---|---|---|
| **Exploradora** | Decide si el issue vale la pena, lo acota y mide el riesgo | `intake.md` · `DECISION: ACCEPT\|REJECT\|NEEDS-INFO` |
| **Guía** | Escribe la especificación con criterios verificables | `spec.md` · `STATUS: READY` |
| **Vigía** | Revisa el spec contra el código real (riesgo medio y alto) | `spec-review.md` · `VERDICT: READY\|REVISE` |
| **Cortadora** | Código, tests y commits en su worktree | `round-N/build.md` · `STATUS: DONE\|BLOCKED` |
| **Filtro** *(script)* | Checks del proyecto, rutas protegidas, alcance del diff y riesgo efectivo | `round-N/checks.md` · `GATE: PASS\|FAIL` |
| **Jardineras** | Revisan calidad con lentes: code, ux, ui, resilience | `round-N/review-<lente>.md` · `VERDICT: PASS\|CHANGES` |
| **Soldado** | Revisa seguridad | `round-N/review-security.md` |
| **Rastreador** | Revisor adversarial, solo en riesgo alto | `round-N/review-rastreador.md` |
| **Refutador** | Comprueba los hallazgos graves contra el diff antes de abrir otra ronda | `round-N/refute.md` · `REFUTE: UPHELD\|REFUTED\|PARTIAL` |
| **Reina** | Aprueba o escala a una persona; nunca mergea ella misma | `decision.md` · `APPROVE\|ESCALATE` |
| **Cultivadora** *(script)* | Convierte las `PREVENTION:` de las revisiones en lecciones que viajan en el PR | `atta/memory/lessons/*.md` |

### Riesgo, reviewers y modelos

La Exploradora fija un riesgo inicial; el Filtro lo **sube** (nunca lo baja) según el diff real:
datos irreversibles, seguridad, contratos y concurrencia suben a alto; CI y código sin test, a medio.

| Riesgo | Reviewers | Vigía | Modelos |
|---|---|---|---|
| `low` | code (reliability) | no | Haiku y Sonnet; la Reina puede ser una regla determinista |
| `medium` | code (reliability + readability) | sí | Sonnet; la Cortadora pasa a Opus desde la ronda 2 |
| `high` | code + security + resilience + Rastreador | sí | Opus en Cortadora, Soldado, Rastreador, Refutador y Reina |

La superficie `ui` suma las Jardineras ux y ui. Tiers por defecto: T0-T1 `haiku`, T2 `sonnet`, T3
`opus` (`atta models` o `/atta:models` para cambiarlos).

### Cómo elige el modelo

La regla es **barato donde un error es barato, potente donde un error es caro**. La espina decide el
modelo de cada agente sin LLM (`atta/spine/models.py`), en este orden:

1. **Tier del rol.** Exploradora T1, Guía T2, Cortadora T2, Reina T2. Los reviewers usan el tier que
   les asigna el router según el riesgo.
2. **Riesgo efectivo (matriz etapa × riesgo).** En `low`, la Guía y la Jardinera ux bajan un tier.
   En `high`, la Cortadora, la Reina, el Soldado y el Refutador suben a T3. Un riesgo desconocido
   cuenta como `high`. Como el Filtro solo sube el riesgo, un job puede ganar modelos más fuertes a
   mitad de camino, pero nunca perderlos.
3. **Intento.** Si la primera ronda no alcanzó, la Cortadora corre en T3 desde la ronda 2.
4. **Ojos independientes.** La Vigía usa un modelo distinto al de la Guía. Cada reviewer evita el
   modelo de la Cortadora de esa ronda (sin encarecer la revisión por debajo de `high`). El
   Refutador nunca usa un modelo más débil que el revisor que juzga, porque puede anular un
   hallazgo.
5. **Fallback.** Si un modelo falla por cuota, límite de uso o red, el agente reintenta con el
   siguiente de la cadena de ese tier (`atta models fallback`).

Cada proyecto calibra sus modelos con `atta models set T2 haiku` o
`atta models set --role soldado opus`. Las escaladas de riesgo e intento se respetan igual.
`atta models` muestra el modelo que usará cada etapa en cada nivel de riesgo.

### Cómo cuida los tokens

- **Lo que no necesita un modelo no usa un modelo.** El conductor, el router, el Filtro (checks,
  alcance y riesgo), la bitácora y la Cultivadora son código de la espina: no gastan tokens. En
  riesgo `low`, la decisión de la Reina puede ser una regla determinista.
- **Revisión proporcional al riesgo.** Un cambio `low` lleva un solo reviewer. La Vigía solo entra
  en `medium` y `high`, y el Rastreador solo en `high`.
- **Menos rondas.** Antes de abrir otra ronda, el Refutador comprueba contra el diff los hallazgos
  graves; un hallazgo refutado no le cuesta otra pasada a la Cortadora. Cada corrección se limita a
  los hallazgos, y `max_total_rounds` (6 por defecto) pone un tope por job.
- **Contexto medido.** Cada agente arranca en una sesión nueva, con su prompt y su artefacto. Los
  agentes nunca leen la memoria entera: la espina les inyecta un único bloque «Contexto previo» de
  a lo sumo 2.000 caracteres (~500 tokens), con las lecciones relevantes y hasta 3 resúmenes de una
  línea de jobs relacionados, sin importar cuánto haya crecido el repo.
- **Costo a la vista.** El conductor suma el costo que reporta cada corrida (`cost_usd`) por job y
  por etapa. `atta status`, `atta summary` y el hormiguero lo muestran por job, por persona y en total.

El detalle está en la guía: [§2.6 Ruteo por riesgo](docs/GUIA.md#26-ruteo-por-riesgo) y
[§5.4 Modelos por tier](docs/GUIA.md#54-modelos-por-tier).

---

## Instalación

Requisitos: **Python 3.10+**, **git**, **GitHub CLI** (`gh auth login`) y **Claude Code** con sesión
iniciada. Funciona en Windows, macOS y Linux.

```bash
pipx install "git+https://github.com/esneyder/atta@develop"   # lo último; sin @develop, la versión de main
```

`atta` tiene que estar en el `PATH`: el hook del guard lo llama, y si no lo encuentra no bloquea nada.

**En cada proyecto** (desde la raíz, en `develop`):

```bash
atta init            # agentes, comandos /atta, hook del guard, config, labels y registro en la máquina
atta doctor          # verifica PATH, configuración, checks, gh, labels y hook
```

Después llena `atta/checks.json` con los checks reales del proyecto, de rápido a lento (sin checks el
Filtro siempre falla; opcional por check: `junit`, `heavy`), y commitea `atta/`, `.claude/` y `.gitignore` en `develop`:

```json
{ "checks": [{ "name": "tests", "run": "python -m unittest discover -s tests -t ." }], "timeout_s": 900 }
```

**Una vez por máquina**, para que la fábrica corra sola en todos los proyectos registrados:

```bash
atta watch install   # servicio de usuario: un atta work por proyecto y el hormiguero en http://127.0.0.1:8765/
atta watch status
```

---

## Primeros pasos

La secuencia de punta a punta, de una máquina sin Atta a tu primer PR mergeado. Cada paso
explica lo siguiente; los detalles están en la [guía](docs/GUIA.md).

1. **Instala Atta** (una vez por máquina) y comprueba que `atta` está en el `PATH`:
   ```bash
   pipx install "git+https://github.com/esneyder/atta@develop"
   ```
2. **Prepara el proyecto** (desde su raíz, en `develop`): `atta init` copia los agentes, el guard y
   la config, crea las labels y registra el proyecto en la máquina.
   ```bash
   atta init
   ```
3. **Llena `atta/checks.json`** con los checks reales del proyecto y commitea `atta/`, `.claude/` y
   `.gitignore` en `develop` (sin checks el Filtro siempre falla).
4. **Verifica** que todo quedó bien:
   ```bash
   atta doctor
   ```
5. **(Opcional) Dale a la fábrica su propia cuenta de Claude**, para no gastar tu sesión personal
   (ver [«Cuenta de la fábrica»](#cuenta-de-la-fábrica)). Sin este paso, la fábrica usa tu sesión activa.
   ```bash
   atta account link claude                        # método login (por defecto): abre el login con carpeta propia
   atta account link claude --method token         # token de larga duración de `claude setup-token`
   atta account link claude --method api-key       # API key de Anthropic Console
   atta account status                             # comprueba qué cuenta usa y si tiene sesión
   ```
   **(Opcional) Fija la cuenta de GitHub del proyecto**, si no es la activa de `gh` (ver
   [«Cuenta de GitHub por proyecto»](#cuenta-de-github-por-proyecto)):
   ```bash
   atta account link github <usuario>              # en la raíz del proyecto (o --project <carpeta>)
   atta init --github-account <usuario>            # lo mismo, al preparar el proyecto
   ```
6. **Activa la fábrica** (una vez por máquina): instala el servicio de usuario, que corre un
   `atta work` por proyecto y el hormiguero en <http://127.0.0.1:8765/>.
   ```bash
   atta watch install
   atta watch status
   ```
   Para **más proyectos**, solo `atta init` en cada uno (o `atta watch add` en uno que ya tenía Atta);
   no hace falta reinstalar ni reiniciar: `atta watch list` los muestra.
7. **Crea issues**: a mano o con la skill [`atta-ticket`](https://github.com/esneyder/atta-skills), y
   ponles la label `atta` (esa label es la que autoriza a la fábrica a trabajar).
8. **Sigue los jobs** en el hormiguero (`atta-board`, o el del servicio) o en la terminal:
   ```bash
   atta status
   atta queue --plan
   ```
9. **Responde cuando un job te necesita** (`needs-human`): desde el hormiguero, comentando el issue o
   el PR, o con `atta feedback <job> <texto>` (solo `APPROVE` para aprobar sin cambios).
10. **Merge**: en riesgo bajo Atta mergea a `develop`; por encima de `delivery.auto_merge_up_to`, el PR
    queda aprobado y lo mergeas tú. El release a `main` siempre es tuyo.

### Cuenta de la fábrica

Por defecto la fábrica usa la sesión activa de Claude Code. `atta account link claude` la enlaza a
otra cuenta (`atta account unlink claude` vuelve a la tuya):

- **El enlace es de la máquina, no del proyecto**: vive en `$ATTA_HOME/accounts.json`. No hay nada
  que configurar por proyecto ni hace falta `atta init`; rige para todos los proyectos registrados.
- **Se lee al lanzar cada agente**: aplica desde el siguiente agente, sin reiniciar el servicio.
- **Requisitos con el servicio ya instalado**: (1) el servicio debe correr el Atta actualizado:
  actualiza la instalación y reinicia el servicio una vez (`atta watch install`); (2) debe usar el
  mismo `ATTA_HOME` que guardó `atta watch install` (sin definirlo, ambos usan `~/.config/atta`;
  `%APPDATA%\atta` en Windows).
- **Una sola cuenta por máquina** y por proveedor (hoy, solo `claude`).

Detalle, métodos y advertencias en la [guía, §7.4](docs/GUIA.md#account).

### Cuenta de GitHub por proyecto

Sin enlace, la fábrica trabaja con la cuenta activa de `gh`, como siempre. Con
`atta account link github <usuario>` (o `atta init --github-account <usuario>`) ese **proyecto**
trabaja con esa cuenta, sin cambiar tu cuenta activa:

- **Es por proyecto**: `$ATTA_HOME/accounts.json` guarda, por ruta de proyecto, solo el usuario
  (nunca el token). El token se pide a `gh` en cada uso (`gh auth token --user`): la cuenta debe
  tener sesión en `gh` (`gh auth login`). Sin sesión, Atta falla con un mensaje claro y nunca usa
  otra cuenta.
- **Varios repos de cuentas distintas a la vez**: cada proyecto aplica la suya (cada conductor es
  un proceso por proyecto; el hormiguero la aplica en cada llamada). No hay que cambiar de cuenta
  con `gh auth switch`.
- **Para `gh` y para `git`**: la espina pasa el token a cada `gh` y a cada `git` que habla con el
  remoto (un credential helper solo para el proceso; no toca tu configuración de git ni la del repo).
- **Límites**: con `origin` por SSH, git empuja con tu llave SSH, no con el token (`atta doctor`
  avisa; usa HTTPS para que el push use la cuenta enlazada). La cuenta enlazada es la que opera:
  una cuenta bot aparte de la persona queda fuera de alcance.
- `atta account unlink github` vuelve a la cuenta activa; `atta account status` muestra el enlace
  del proyecto actual y `atta doctor` verifica sesión, acceso al repo y permiso de escritura.

---

## Uso diario

1. Crea un issue (a mano o con la skill [`atta-ticket`](https://github.com/esneyder/atta-skills)) y ponle la label `atta`.
2. La fábrica lo toma en su siguiente vuelta (cada 60 s) y lo lleva por el pipeline.
3. Cuando un job **te necesita**, lo ves en el hormiguero y en el issue (con mención `@autor`). Respondes
   desde el hormiguero, comentando el issue o el PR, o con `atta feedback`.
4. En riesgo bajo Atta mergea a `develop`; por encima de `delivery.auto_merge_up_to`, el PR queda
   aprobado para que tú lo mergees.

| Comando | Para qué |
|---|---|
| `/atta run [n]` | Dentro de Claude Code: trabaja la cola y empieza a lo sumo `n` issues nuevos |
| `/atta <texto>` | Pregunta por un job o deja tu feedback |
| `atta work` · `--once` · `--pause` · `--stop` | El conductor sin sesión abierta (lo que corre el servicio) |
| `atta status [job]` · `atta summary` | Estado, rondas, autor y costo por job |
| `atta queue --plan` | La cola con dependencias («Depende de #n») y turnos por autor |
| `atta feedback <job> <texto>` | Responder a un job en `needs-human` o `needs-info` |
| `atta reopen <issue>` | Relanzar un job rechazado |
| `atta-board` | El hormiguero de un proyecto (`--machine`: todos) |
| `atta doctor` | Diagnóstico de la instalación del proyecto |
| `atta account link claude` | Darle a la fábrica su propia cuenta de Claude (por defecto usa tu sesión activa) |
| `atta account link github <usuario>` | Fijar la cuenta de GitHub de este proyecto (por defecto, la activa de `gh`) |

**En equipo:** una sola fábrica por repositorio. Cualquiera con permiso de escritura crea tickets; cada
job guarda su autor (label `by:@login`), la cola alterna turnos entre personas y el autor puede
destrabar sus propios jobs. Los demás desarrolladores no corren `atta init` ni `atta watch` sobre el
repo compartido: eso levantaría una segunda fábrica.

La referencia de cada comando, opción y regla está en la [guía completa](docs/GUIA.md).

---

## Estado

Hechas y validadas en el repo de prueba `esneyder/atta-sandbox`: **F1-F4.x** (espina, colonia,
calidad, ruteo de modelos), el conductor `atta work`, memoria entre jobs (M2), la máquina con
`atta watch` y el hormiguero unificado, avisos cuando un job espera a una persona y el modo equipo
(U21, probado en vivo con dos cuentas). Con tests, sin correr aún en vivo: los huecos del guard
con `cp`/`mv`/`install` y cada agente atado a su job (U20, C5), `atta init` seguro (U22, U23) y un
reintento por artefacto mal formado (U24).

| Pendiente | |
|---|---|
| **F5** Pi como segundo runtime · **F6** benchmark · **F7** conductor sin LLM | [`docs/PLAN.md`](docs/PLAN.md) |
| **U3** hormiguero en la nube | backlog de uso |
| Sin correr aún: el servicio en Linux y Windows reales, el conductor en Windows y con errores reales de cuota o red | |

---

## Desarrollo

```bash
python -m tests.run_parallel        # toda la suite en paralelo (los tests de navegador piden Chrome y Node 22+)
./atta.sh <comando>                 # el CLI desde el checkout (.\atta en Windows)
```

## Documentos

| Documento | Contenido |
|---|---|
| [`docs/GUIA.md`](docs/GUIA.md) | Guía completa: pipeline, comandos, Filtro, merge, configuración, seguridad y solución de problemas |
| [`docs/design/arquitectura.md`](docs/design/arquitectura.md) | Principios, roles y contratos, ruteo de modelos, runtimes y riesgos |
| [`docs/design/fabrica-automatica.md`](docs/design/fabrica-automatica.md) | La fábrica que corre sola: conductor y disparadores |
| [`docs/PLAN.md`](docs/PLAN.md) | Fases, backlog y estado |
| [`brand/README.md`](brand/README.md) | Identidad de marca |

## Referencias

- [*Unhobbling agent harnesses*](https://claude.dev/blog/unhobbling-agent-harnesses/) (Anthropic):
  qué estructura del harness sobra con modelos más capaces. Atta ya aplica parte: cada prompt dice el
  límite de tiempo de su etapa, cualquier agente puede reportar un entorno roto en `env-*.md` sin
  tocar su veredicto, y las plantillas no piden rituales de autorrevisión. Lo estructural (menos
  revisores por ronda, roles fijos) queda para medirlo en el benchmark: [`docs/PLAN.md`](docs/PLAN.md) §6.7.
- [*Learn Harness Engineering*](https://walkinglabs.github.io/learn-harness-engineering/en/): de ahí
  salen las ideas H1-H8 del plan (§6.6).

Licencia: [MIT](LICENSE).
