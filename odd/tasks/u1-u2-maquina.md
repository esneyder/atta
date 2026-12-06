# U1 + U2: servicio por máquina (`atta watch`) y hormiguero unificado

Backlog U1 y U2 de `docs/PLAN.md` §6.8, que van como una sola pieza. Rama: `feat/u1-u2-maquina`, desde `develop`. El PR va contra `develop` con CI (incluido Windows). Esto cambia dos decisiones de `docs/design/fabrica-automatica.md`: ahora Atta sí instala el servicio, y el hormiguero unificado entra en esta versión.

## Specs

- **S1** (U1) «demaciados comando para poder usar todo el flujo: atta work, atta-board, y los demas al iniciar con un proyecto, tenemos que revisar que cuando instalemos atta con un solo comando quede todo ya corriendo.»
  - Hay un registro de la máquina en `watch.json`, fuera de los repos.
  - Su carpeta es `$ATTA_HOME`. Si no está definida: `%APPDATA%\atta` en Windows y `$XDG_CONFIG_HOME/atta` o `~/.config/atta` en macOS y Linux.
  - Formato: `{"interval_s": 60, "board_port": 8765, "projects": [{"path": "/abs", "name": "x"}]}`. Una entrada que sea solo una ruta (texto) también vale y toma como nombre el de la carpeta.
- **S2** Decisión del usuario: «`atta init` lo registra solo (Recomendado)».
  - Al inicializar un proyecto, este queda en `watch.json`.
  - `atta watch add/remove/list` lo gestiona a mano.
  - `atta init --no-watch` no lo registra.
- **S3** Decisión del usuario: «Carpeta, con alias opcional (Recomendado)».
  - Por defecto, el nombre es el de la carpeta del checkout.
  - `atta watch add --name X` o el campo `name` de `watch.json` lo cambian.
  - No depende de GitHub.
  - Los nombres son únicos en el registro.
- **S4** Decisión del usuario: «Atta instala el servicio (Recomendado)».
  - `atta watch install` crea el servicio de usuario (LaunchAgent / systemd --user / tarea de Windows) y lo arranca.
  - `atta watch uninstall` lo quita.
  - `atta watch print-service` sigue disponible para hacerlo a mano.
- **S5** El supervisor (`atta watch run`, lo que corre el servicio) es uno por máquina:
  - En cada vuelta relee `watch.json`.
  - Mantiene un `atta work` por proyecto registrado y arranca y mantiene el hormiguero unificado.
  - Un proyecto roto se salta con aviso y no detiene a los demás.
  - Nada en su bucle depende de señales POSIX.
  - Nunca corta a un conductor a mitad de un agente: usa la parada propia del conductor.
- **S6** Hay un latido local: `atta watch status` dice si el supervisor está vivo, el estado de cada proyecto y la URL del hormiguero.
- **S7** (U2) «cuando trabajo en varios proyectos, me toca estar corriendo el atta board en cada proyecto, eso no es viable, debemos unicart todo que cuando este corriendo varios proyecto en la misma maquina, se unifique el board, solo exista un board donde pueda vigiltar todos los proyectos, poder identificarlos por nombre de proyecto.»
  - Hay un hormiguero por máquina: `atta-board --machine`.
  - Cada job se muestra con su proyecto, se puede filtrar por proyecto y se ve el conductor de cada proyecto.
  - Responder o actuar va al job correcto: `gh` corre en el repo de ese proyecto y se mantienen los mismos controles de origen y token.
- **S8** Decisión del usuario: «Sigue funcionando igual (Recomendado)».
  - `atta-board --project X` sirve un solo proyecto, como hoy.
  - El servicio arranca el hormiguero de la máquina con todos los proyectos de `watch.json`.
- **S9** Regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando». Hay que actualizar el README, `fabrica-automatica.md` y PLAN §6.8.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1-S3, S9 | Registro `atta/spine/registry.py`, `atta watch add/remove/list`, registro desde `atta init` (`--no-watch`); tests aislados con `ATTA_HOME` | inline | hecho (16 tests; sin RED previo: código escrito antes del test) | 0c762ea |
| T2 | S4-S6, S9 | Supervisor `atta watch run`, latido y `status`, `install/uninstall/print-service` por sistema. Risk: item 5 (entorno: servicio del sistema) → verify | writer A | hecho (verify: S4/S5 FAIL → corregido: B1 `PYTHONPATH`, B2 UTF-16, B3 wrapper de Windows, B4 archivo de parada portable; re-verify S4/S6 PASS; S5 FAIL por carpeta movida y recreada → corregido con RED observado) | 8d23d01 |
| T3 | S7-S8, S9 | `atta-board --machine`: jobs por proyecto, filtro, conductor por proyecto, rutas con `?project=`, `gh` en el repo del proyecto. Risk: item 2 (escrituras del tablero hacia el job correcto) → verify | writer B | hecho (verify: S7 FAIL por el filtro «all» → corregido; re-verify S7/S8 PASS) | fb49d8c |
| T4 | S1-S9 | Integración, README, PLAN §6.8, suite completa | inline | hecho (README §3, 4.1, 5.5, 7.5, 7.6, 12 y estado; PLAN §6.8; este documento) | este commit |

## Log

- **L1** (usuario) «perfecto, vamos con U1 y U2» (después de «que sigue ahora en el plan de prioridades?»). Los textos de U1 y U2 se citan en S1 y S7.
- **L2** (usuario) Decisiones:
  - «Atta instala el servicio (Recomendado)»
  - «`atta init` lo registra solo (Recomendado)»
  - «Carpeta, con alias opcional (Recomendado)»
  - «Sigue funcionando igual (Recomendado)»
- **L3** Mapa (exploración):
  - Ni `atta watch` ni `watch.json` existen todavía en el código, y no hay ninguna carpeta de configuración por usuario.
  - El hormiguero es de un solo proyecto (`board.py` `make_server` y `jobs_payload`), con un token por arranque.
  - `github.run` corre sin `cwd`, así que `gh` resuelve el repo desde la carpeta del proceso.
  - El conductor guarda su estado en `<jobs>/.work/` (`.lock`, `status.json`, `paused`).
- **L4** Cierre (T4):
  - Rondas de verify: T2 falló S4/S5 (B1 `PYTHONPATH`, B2 UTF-16, B3 wrapper de Windows, B4 archivo de parada portable) y se corrigió; el re-verify dio S4/S6 PASS y S5 FAIL por una carpeta movida y recreada, corregido con RED observado. T3 falló S7 por el filtro «all» y se corrigió; el re-verify dio S7/S8 PASS.
  - Suite completa: 2248 OK antes de la última corrección.
  - Sin verificar: el servicio nunca se corrió en un Linux ni un Windows reales (solo definición y simulación); en Windows puede abrirse una ventana de consola; los tiempos de punta a punta (arranque, latido, parada esperando agentes) no se midieron.
  - Límites de las rebanadas: los tres commits de código (0c762ea, 8d23d01, fb49d8c) pasan cada uno de ~400 líneas; quedó así porque registro, supervisor y hormiguero se verificaron como piezas completas.
  - S9: README (§3, 4.1, 5.5, 7.5, 7.6 nueva, 12 y la tabla de estado) y PLAN §6.8 (U1 y U2 ✅, orden sugerido: U11 → U3, más el seguimiento de U13); `fabrica-automatica.md` ya estaba al día.
- **L5** CI del PR #88. Windows falló dos veces por los tests, no por el código:
  - rutas con `\`;
  - `\r\n`;
  - el escape de systemd;
  - procesos hijos que dejaban carpetas abiertas en la limpieza de `test_watch_e2e`.

  Se corrigió en `ae1a055` y `1c38a76`, y quedó todo en verde. Se fusionó a `develop`. El usuario instaló el servicio en su Mac (macOS, proyecto `atta-video` dentro de `~/Documents`): «ya levanto si problema», con el hormiguero en http://127.0.0.1:8765/. La instalación real en Linux y Windows sigue sin probarse.
