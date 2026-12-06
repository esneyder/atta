# U11: aviso cuando un job espera a una persona

Backlog U11 de `docs/PLAN.md` §6.8. Rama: `feat/u11-avisos`, desde `develop` (ya con U1 y U2, PR #88). El PR va contra `develop` con CI (incluido Windows).

## Specs

- **S1** (U11) «El #629 esperó 14 h sin que nadie lo viera: hace falta un aviso (Slack o notificación)». Hoy un job en `needs-human` solo se ve en el hormiguero o en `atta status`.
- **S2** Canales. Decisión del usuario: «Notificación del sistema (Recomendado)» y «Webhook (Slack u otro)».
  - **Notificación del sistema:** nativa de macOS, Linux (`notify-send`) o Windows. No sale nada de la máquina y está activada por defecto.
  - **Webhook:** un POST a una URL que configuras, compatible con el webhook de Slack. Envía el proyecto, el issue, la causa y un enlace; nunca archivos del job. Está apagado hasta que pongas la URL.
- **S3** Eventos. Decisión del usuario: «Todo lo que espera a una persona (Recomendado)». Avisan tres casos:
  - `needs-human`;
  - `needs-info`: la Exploradora pregunta;
  - un PR listo para tu merge: `awaiting-merge`.
- **S4** Repetición. Decisión del usuario: «Recordatorio cada 4 h (Recomendado)». Hay un aviso al entrar en espera y un recordatorio cada 4 h mientras el job siga esperando. Es configurable, y `0` significa no repetir nunca.
  - Un job que sale de la espera y vuelve a entrar es una espera nueva.
  - Nunca se manda un aviso duplicado de la misma espera, aunque avisen el supervisor y el conductor a la vez.
- **S5** Quién avisa. Decisión del usuario: «El supervisor de la máquina (Recomendado)».
  - `atta watch run` revisa todos los proyectos en cada vuelta: un solo lugar y sin avisos duplicados.
  - Sin servicio, `atta work` avisa por su proyecto.
- **S6** El aviso dice el proyecto, el job o issue y la causa en una línea (la misma que muestra el panel «te necesita» del hormiguero), con el enlace al issue o PR y la URL del hormiguero. Un canal que falla se registra en el log y no detiene al supervisor ni al conductor.
- **S7** Regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando». Hay que actualizar el README, PLAN §6.8 y la ayuda de los comandos.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1-S7 | `atta/spine/notify.py`: qué jobs esperan, estado de avisos sin duplicados, canales sistema y webhook; configuración en `watch.json` y comandos para configurarla y probarla; llamada desde el supervisor y desde `atta work` sin supervisor; tests y docs. Risk: item 2 (la URL del webhook es un secreto y hay datos que salen de la máquina) → verify | writer (context backstop) | hecho; 2 rondas de verify + corrección de B3 (ver L4) | d723926 |
| T2 | S1-S7 | Integración, suite (2317 OK), PLAN | inline | hecho; PR pendiente de decisión del usuario | 0ec0c21 |

## Log

- **L1** (usuario) «perfecto si, vamos con la recomendacion», después de que el agente recomendara U11 («tiene impacto directo ahora que la fábrica corre sola en segundo plano»).
- **L2** (usuario) Decisiones:
  - «Notificación del sistema (Recomendado)»
  - «Webhook (Slack u otro)»
  - «Todo lo que espera a una persona (Recomendado)»
  - «Recordatorio cada 4 h (Recomendado)»
  - «El supervisor de la máquina (Recomendado)»
- **L3** Mapa:
  - Las etapas están en `atta/spine/machine.py:49-57`.
  - La causa de un `needs-human` sale de `board.build_human` (`atta/spine/board.py:~530`); `_human_origin` (`:455`) da cuándo empezó la espera.
  - El supervisor está en `atta/spine/supervisor.py` y el registro en `atta/spine/registry.py`.
- **L4** Verificación de T1:
  - **Primera ronda:** S2 y S7 FAIL. B1: `--test --project` chocaba con el `--project` global y pasó a ser `--name`. B2: una URL con corchetes rota daba traceback; ahora es un error claro con salida 2. Mejoras: estado por canal; envío fuera del candado; caracteres de control eliminados del texto; markup escapado en `notify-send`; finales de línea de `watch.json`.
  - **Segunda ronda:** S4 FAIL. B3: en una pasada lenta (más de 120 s) o con un supervisor muerto a mitad de pasada, se reenviaban avisos ya entregados. Se corrigió con reclamar → enviar → registrar de a un aviso, y el RED se observó en «caller killed midway».
  - **Después de la segunda ronda:** S1-S3 y S5-S7 PASS. La corrección de B3 no tuvo una verificación independiente propia: la cubren sus tests (RED observado) y la suite completa.
  - **Sin verificar con un envío real:** `osascript`, `notify-send` y el toast de Windows (probados con un runner simulado), y Slack.
