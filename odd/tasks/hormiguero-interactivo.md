# Hormiguero interactivo: responder desde el panel y leer mejor el trabajo de la colonia

Responder a la colonia desde el hormiguero sin abrir Claude, y un panel de detalle que se pueda leer.
Rama: `feat/hormiguero-interactivo` (desde `develop`). PR contra `develop`.

## Specs

- **S1** (usuario, textual): «cuando me toca el flujo de la colonia pide que intervenga, me toca hacerlo desde la terminar con un claude abierto. no podemos agregar eso ahi mismo en el board, que me de la opcion de agregar el comentario de lo que me esta preguntando y que de una el jobs tome esa respuesta ?». Decisión: «Sí, needs-human y needs-info».
- **S2** Comando determinista `atta feedback <job> "<texto>"`: hace lo que hoy hace el LLM en `/atta <texto>` (SKILL.md: escribe el texto sin cambios en `atta/jobs/<job>/feedback-<k>.md`, `k` el siguiente libre, y corre `atta advance <job> build`), solo para jobs que esperan a una persona; `/atta` pasa a usarlo.
- **S3** El hormiguero deja de ser solo lectura con una única acción de escritura: responder a un job que espera a una persona. Protecciones: solo loopback (como hoy), token generado al arrancar que solo conoce la página, verificación de `Origin`/`Host`, y rechazo de cualquier otra acción. `needs-human` → `atta feedback`; `needs-info` → la respuesta se publica como comentario del issue con `gh` (el autor del issue es quien la responde; `atta refresh` la toma).
- **S4** (usuario, textual): «mejorar la distribucion del panel, es muy pequeno para leer lo que va haciendo el flujo, puede ser mas grande o con la opcion de ampliar un poco mas para poder leer a detalle lo que hizo la colombia». Panel de ancho ajustable (arrastrar el borde, botón «Ampliar»; se recuerda el ancho; en pantallas angostas sigue a todo el ancho).
- **S5** Modo lectura de cada artefacto: vista amplia, Markdown con formato y todo el HTML escapado, anterior/siguiente, `Esc` cierra; sin la caja de 320 px.
- **S6** Línea de tiempo del job: artefactos agrupados por etapa y ronda con el rol que los escribió y su veredicto; la ronda actual abierta, las anteriores plegadas. Cabecera fija con estado, «sin avance», «Abrir PR», «Abrir issue» y, si el job espera, la pregunta de la colonia con el cuadro «Responder».
- **S7** (usuario, textual): «en los casos qque ya he dado merge a los pr, no los quita de forma autonoma del board, no esta detectando que ya fue mergeado». Causa vista: el job pasa a `merged` solo cuando una vuelta de `atta work` corre `atta merge`; sin conductor corriendo no pasa nada. El hormiguero avisa cuando el conductor está detenido («nadie va a detectar tus merges ni tomar trabajo nuevo») con el estado de `atta work --status`.

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S2 | `atta feedback` en la espina + `/atta` lo usa + docs | hecho (L3); README pendiente | 6536ff4, 3d96e80 |
| T2 | S1, S3 | Endpoint de respuesta del hormiguero (token, Origin, una sola acción) y cuadro «Responder» para `needs-human` y `needs-info`. Risk: item 2 → verify | pendiente | |
| T3 | S4 | Panel ajustable y «Ampliar» | hecho (L4) | 9416f71 |
| T4 | S5 | Modo lectura con Markdown seguro. Risk: item 2 (escapado de HTML) → verify | hecho (L4); verify con T2 | 9416f71 |
| T5 | S6 | Línea de tiempo y cabecera fija | hecho (L4) | 9416f71 |
| T6 | S7 | Aviso de conductor detenido en el hormiguero | hecho (L4) | 9416f71 |

## Log

- **L1** (usuario) S1, S4 y S7 citados arriba. Respuestas: «Sí, needs-human y needs-info» (responder desde el hormiguero); «Implementar T1-T5 directamente» (sobre la propuesta T1 `atta feedback`, T2 endpoint, T3 panel ajustable, T4 modo lectura, T5 línea de tiempo y cabecera). T6 agregada por S7.
- **L2** Hechos: el hormiguero (`atta/spine/board.py`) hoy no tiene endpoints de escritura, valida `Host` en loopback y sirve `atta/board/`; el panel mide 460 px y «Ver completo» abre un `<pre>` de 320 px (`atta/board/board.css`). El feedback humano hoy lo escribe el LLM de `/atta` (`atta/templates/claude/skills/atta/SKILL.md`, sección `/atta <text>`). El conductor guarda su estado en `atta/jobs/.work/status.json`. En el sandbox, PR #52 mergeado a las 00:41 y el issue #51 seguía abierto con `atta:needs-review`: ningún `atta merge` había corrido.
- **L3** T1 (worker, S2): `atta feedback <job> <texto|-|--from-file>` en `atta/spine/feedback.py`. Solo `needs-human`; `needs-info` (responder en el issue y `atta refresh`) y `awaiting-merge` (revisar y mergear el PR) se rechazan con exit 2. Texto byte a byte en `feedback-<k>.md` (k = mayor existente + 1), creado exclusivo bajo `job_lock`; como `machine.advance` toma el mismo lock y no es reentrante, se suelta antes y, si `advance` falla, se borra el archivo. `/atta <text>` en SKILL.md usa `atta feedback <job> -` con heredoc. 14 tests. Hallazgo del parent: el guard dejaba a un agente de la colonia correr `atta feedback` (respondería como la persona); `feedback` pasa a solo-persona (`_ATTA_DRIVER_ONLY`), RED→GREEN con `FeedbackCommandTests`.
- **L4** T3-T6 (worker, S4-S7): `/api/jobs` expone `conductor{state,last_pass_at,pid?}` (misma vivacidad que `atta work --status`, sonda no bloqueante) e `issue_url` (solo https). Panel ajustable (asa con puntero y teclado, «Ampliar/Reducir», ancho en `localStorage`, 360 px a 85 vw), modo lectura con Markdown construido con `textContent` (HTML literal; solo enlaces http/https), línea de tiempo por etapa y ronda con rol (ronda actual abierta), cabecera fija con estado, «sin avance», «Abrir PR/issue» y hueco `#reply-slot` para T2, aviso y chip del conductor. Sin endpoints de escritura. Chrome headless: 70+ aserciones DOM sin fallos, incluido XSS (`<img onerror>`, `<script>`, `javascript:`) como texto literal. Pendiente para T2: el subtítulo «solo lectura» de `index.html`.
