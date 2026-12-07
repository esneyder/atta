# Equipo en un repo: una fábrica, varias personas

Varias personas crean tickets en el mismo repositorio y una sola fábrica (`atta watch`/`atta work`) los procesa. Cada job sabe quién lo pidió, el hormiguero filtra por persona, cada persona destraba sus propios jobs desde GitHub y la cola reparte turnos entre personas.
Rama: `feat/multiusuario` (desde `develop`). PR contra `develop`. Fase 2 (tablero con login real) queda fuera: es parte de U3.

## Specs

- **S1** (L2, pedido) «cada issue o ticket deberia quedar etiquedato con el username de quien lo creo». Decisión (L3): «Label `by:@login` + campo en el job (Recomendado)» — «Visible y filtrable en GitHub y en el hormiguero; Atta crea la label al tomar el issue. Una label por persona en el repo.»
- **S2** (L2, pedido) «en el dashboard poder filtrar los tickets que se van procesando en la fabrica de cada usuario». Decisión (L3): «Filtro por persona + responder en GitHub (Recom.)» — «Fase 1: el hormiguero filtra «mis tickets» y enlaza al issue; cada uno responde con su cuenta en GitHub, que ya identifica. Sin exponer el tablero.»
- **S3** (L2, pedido) «asi cada usuario puede responder sus tickets si necesita intervenir». Decisión (L3): «Autor/responsable + operador (Recomendado)» — «Cada persona atiende sus tickets. Si el autor no tiene permiso de escritura en el repo, solo el operador.»
- **S4** (L3, decisión) Reparto: «Turnos por autor en la cola (Recomendado)» — «La cola alterna entre personas en vez de ir solo por número de issue; sin límites duros.»
- **S5** (L1, modelo) «todos los usuarios pueden ir creabdo tickes que la fabrica los va procesando»: una fábrica por repositorio, no una instancia por persona.
- **S6** (L2, propuesta aceptada) «Mencionar al autor del ticket en los avisos y en los comentarios de Atta.»
- **S7** (L2, propuesta aceptada) «Que `atta doctor` avise si detecta otra fábrica sobre el mismo repo.»
- **S8** (L2, propuesta aceptada) «Documentar el modelo en el README como el modo recomendado para equipos.» Más «revisemos todas las opciones y armemos el un plan bien detallado para abordarlo» (L2): las opciones descartadas quedan en `## Diseño`.

## Diseño

Decisiones técnicas del agente (no son requisitos nuevos; se pueden discutir). Evidencia del estado actual en L4.

### D1. Identidad del ticket (S1, S5)
- **Fuente:** `author.login` de `gh issue view`. Se guarda como `job.author` al crear el job (`flow._start_create` → `store.create`). Es un campo nuevo y opcional: los lectores toleran que falte.
- **Jobs viejos:** `atta queue`/`atta refresh` completan `author` cuando falta, porque ya leen el issue. No se reescribe ningún otro campo.
- **Cola:** `QUEUE_FIELDS` suma `author` en la misma llamada a `gh issue list`, sin costo extra. Lo necesitan D5 y la columna de `atta queue`.
- **Label:** `by:@<login>` (`labels.author_prefix`, por defecto `by:@`; vacío la apaga). `atta start` la pone con `github.edit_label`, que crea la label si falta. Un error al ponerla es aviso, no falla del start. La label no se quita al cerrar, para que quede el histórico en GitHub. Un login tiene como máximo 39 caracteres, así que `by:@` + login cabe en los 50 de GitHub.
- **Bots** (autor `app/...` o tipo Bot): sin label, y el autor queda marcado como bot. Solo el operador puede responder por ellos.
- **CLI:** `atta status` y `atta summary` muestran la columna AUTOR y aceptan `--author <login>`. `atta summary` suma el costo por persona cuando hay más de una.

### D2. Quién destraba un job (S3)
- **`needs-human` por comentario** (`feedback.operator_answer`): acepta al operador **o** al `job.author` cuando el autor tiene permiso `write`, `maintain` o `admin`. El permiso se consulta con `gh api repos/{owner}/{repo}/collaborators/{login}/permission` y se guarda en caché durante la corrida.
- **Si la consulta falla:** solo cuenta el operador (falla cerrada) y se muestra un aviso con el motivo.
- **`needs-info`:** sin cambios. Ya acepta al autor, que es quien escribió el ticket.
- **Comparación de logins:** se unifica sin distinguir mayúsculas. GitHub trata así los logins, y hoy `filter_comments` compara exacto mientras `operator_answer` usa `casefold`.
- **`issue.md`** sigue con autor y operador. No se amplía a terceros: lo que entra al prompt lo controla quien es responsable del ticket.
- **Auditoría:** el evento de la respuesta lleva `answered_by` (login), y la bitácora lo muestra.
- **Botón «Responder» del hormiguero:** sigue siendo del operador, sin cambio de seguridad. Para el resto, el panel muestra «@login responde en el issue» con el enlace.
- **Docs:** el README y PLAN U18 actualizan la regla «Solo el operador de Atta».

### D3. Hormiguero por persona (S2)
- `/api/jobs` suma `author` por job, también en el modo `--machine`.
- El filtro «Persona» es del lado del cliente, igual que el de proyecto: «Todas» más los autores presentes, recordado en `localStorage` (`atta-author-v1`).
- El contador y el panel «te necesita» respetan el filtro, y cada tarjeta muestra `@login`.
- No hay identidad del que mira ni se expone el tablero. «Mis tickets» es un filtro, no un permiso.

### D4. Menciones (S6)
- Los comentarios de Atta en `needs-human`, `needs-info`, `awaiting-merge` y `rejected` empiezan con `@login` cuando el autor no es el operador. GitHub le avisa por su canal habitual, sin configuración extra.
- El aviso de U11 suma `author` al texto y al payload `atta`. Opcionalmente, `notify.mentions` en `watch.json` mapea un login a un ID de Slack (`{"ana": "U0123"}`) para escribir `<@U0123>`. Las claves desconocidas siguen rechazándose.
- `drop_journal` y el filtro por `MARKER` siguen funcionando con la mención al principio (hay que cubrirlo con un test).

### D5. Turnos por autor (S4)
- `plan_queue` ordena los candidatos que pueden arrancar en orden circular por autor.
- Primero va el autor con menos jobs en curso; si empatan, el que tenga el issue más antiguo. Dentro de cada autor, el orden por número de siempre.
- Las dependencias (`Depende de #n`, `BLOCKED-BY`), los archivos compartidos y el cupo se respetan igual que hoy.
- Con un solo autor, el orden es idéntico al actual. Un test lo fija como prueba de no regresión.
- `atta queue --plan` muestra las tandas con el mismo orden y la persona de cada issue.
- Sin topes duros por persona y sin clave nueva de configuración.

### D6. Otra fábrica sobre el mismo repo (S7)
- **Identidad de la fábrica:** `factory_id` estable por checkout, generado una vez en `atta/jobs/.factory` (aleatorio, en `.gitignore` como el resto de `atta/jobs/`).
- **Marca en los comentarios:** los comentarios de Atta llevan `factory=<id>` dentro de la marca que ya usan.
- **Al tomar un issue sin job local:** `atta start` lee los comentarios. Si ve una marca de **otra** fábrica, se niega con «#<n>: lo tomó otra fábrica (<id>); en un repositorio corre una sola fábrica.» y no escribe nada.
- **`atta doctor`:** avisa si en los issues abiertos de la cola hay marcas de otra fábrica.
- **Limitación:** detecta después del primer comentario, no es un candado atómico. Una carrera exacta entre dos fábricas sigue posible; queda escrito en los docs.
- **Comentarios viejos sin `factory=`:** no bloquean nada.

### D7. Docs (S8)
- README: sección «Equipos: una fábrica por repositorio» (quién crea, quién responde, filtro, menciones, turnos, regla de una fábrica), más la ayuda de las opciones nuevas.
- `docs/PLAN.md` §6.8: fila U21 con lo hecho y lo que queda para la fase 2.
- `docs/design/fabrica-automatica.md` §5: corregir la detección de dos fábricas.

### Opciones descartadas (S8)
- **Solo campo en el job, sin label:** menos ruido en GitHub, pero no se puede filtrar en GitHub.
- **Override `Responsable: @login`:** queda para después, si alguien abre tickets en nombre de otros.
- **Cualquier colaborador con escritura responde cualquier job:** más flexible, pero rompe el «cada uno lo suyo».
- **Lista `team.responders`:** hay que mantenerla. El permiso de GitHub ya es la lista.
- **Tablero compartido por Tailscale con token:** todo saldría como la cuenta operadora, y cualquiera con el token respondería cualquier job.
- **Tablero con login real (GitHub OAuth):** es la fase 2, dentro de U3.
- **Tope de jobs por persona:** puede dejar cupo libre sin usar.
- **Una instancia por desarrollador con reclamo atómico:** GitHub no ofrece un reclamo atómico, y contradice S5.

## Tasks

| ID | Specs | Tarea | Ruta | Estado | Commit |
|---|---|---|---|---|---|
| T1 | S1, S5 | D1: `job.author`, `author` en la cola, completar jobs viejos, label `by:@login` (aviso si falla), columna AUTOR y `--author` en `status`/`summary`, tests (fakegh con `author`) y README. Risk: none previsto (campo y label nuevos; la falla de la label solo avisa) | worker (context backstop), test-first | hecho (L5); suite 2821 OK | ver git log |
| T2 | S3 | D2: el autor con permiso de escritura destraba `needs-human` por comentario; falla cerrada si `gh` falla; logins sin distinguir mayúsculas; `answered_by`; panel «responde en el issue»; README/U18. Risk: item 2 (quién reanuda un job; lo comentado entra al prompt) → verify, commit propio | worker, test-first | hecho; verify FAIL (1 bloqueante: el diario atribuía al autor una respuesta posterior del operador; 4 menores) → corregido; re-verify PASS (L6) | 77e1a8c, 13cdfbe, 755bf82 (menores) |
| T3 | S2 | D3: `author` en `/api/jobs` (también `--machine`), filtro «Persona», tarjetas con `@login`, «te necesita» filtrado; pruebas del tablero. Risk: none previsto (filtro de solo lectura; el endpoint de respuesta no cambia) | worker en paralelo a T2 | hecho; pruebas de navegador reales (L6) | efd8e44 |
| T4 | S6 | D4: `@login` en los comentarios de espera y rechazo, `author` en U11, `notify.mentions` opcional; test de `drop_journal`/`MARKER` con mención | worker | hecho; suite 2873 OK (L6) | d99f644 |
| T5 | S4 | D5: turnos por autor en `plan_queue` y `queue --plan`; test de no regresión con un solo autor. Risk: item 3 (cambia qué arranca la cola que usan `atta work` y `/atta run`) → verify | worker | hecho; verify PASS con 1 mayor (tandas del plan sin turnos) y 3 menores → corregidos; re-verify PASS con 2 menores (skill y `turn` en filas retenidas) corregidos inline (L7) | ec5af84, 755bf82, ver git log |
| T6 | S7 | D6: `factory_id`, marca `factory=` en los comentarios, `atta start` se niega ante otra fábrica, aviso en `atta doctor`. Risk: item 4 (dos procesos sobre el mismo repo) e item 3 (cambia la marca que leen `drop_journal` y `filter_comments`) → verify, commit propio | worker | hecho; verify PASS con 2 mayores de diseño (`.factory` perdido; cualquiera bloqueaba con una marca invisible) y menores → corregidos (L8); re-verify PASS; menores n1-n6 corregidos (L10) | 8852365, 818ddf3, ver git log |
| T7 | S1-S8 | D7: README, PLAN U21, `fabrica-automatica.md`; suite completa; corrida en el sandbox con **dos cuentas de GitHub** (operador + una segunda colaboradora) que crean tickets, filtran y destraban cada una lo suyo | inline + usuario | hecho: S1-S7 en vivo en el sandbox con dos cuentas (L12); S4 solo por tests | PR #132; sandbox #99, #100, #102, #105 |

Orden: T1 primero (todo lo demás usa `job.author`). Luego T2 inline con T3 en un worker en paralelo (superficies disjuntas), y después T4, T5 y T6 en secuencia porque tocan `flow.py`/`github.py`. T7 cierra.

## Log

- **L1** (usuario) «creo que si no tendria sentido que si hay varias personas trabajando en el mismo repo esten usando varias instancias de la fabrica, todos los usuarios pueden ir creabdo tickes que la fabrica los va procesando»
- **L2** (usuario, sobre la propuesta de cinco puntos: respuestas de una lista de personas, comentarios de esas personas en el job, mencionar al autor, aviso de otra fábrica en `atta doctor`, README) «si harma un documento y planeemos como podriamos trabaja este tema de varios usuarios trabajando sobre el mismo repo. me imagino que cada issue o ticket deberia quedar etiquedato con el username de quien lo creo y en el dashboard poder filtrar los tickets que se van procesando en la fabrica de cada usuario, asi cada usuario puede responder sus tickets si necesita intervenir. revisemos todas las opciones y armemos el un plan bien detallado para abordarlo»
- **L3** (usuario, decisiones) Etiqueta: «Label `by:@login` + campo en el job (Recomendado)». Quién responde: «Autor/responsable + operador (Recomendado)». Hormiguero: «Filtro por persona + responder en GitHub (Recom.)». Reparto: «Turnos por autor en la cola (Recomendado)».
- **L4** Mapa del estado actual (explore, solo lectura):
  - **Autor:** se lee en `gh issue view` (`github.py:25`) pero no en `gh issue list` (`QUEUE_FIELDS`, `github.py:26`), y no se guarda en `job.json` (`store.py:25-50`).
  - **Comentarios:** `filter_comments` deja pasar autor + operador comparando exacto (`github.py:159-172`).
  - **`needs-human`:** solo lo destraba el operador, comparando con `casefold` (`feedback.py:151-180`; `flow.py:670-710`).
  - **Permisos:** no hay ninguna consulta de permisos de colaborador en `atta/spine`.
  - **Hormiguero:**
    - No conoce a quien mira, y no hay campo `author` en `/api/jobs` (`board.py:777-823`).
    - El único filtro de servidor es `?project=` (`board.py:1464-1483`); los filtros de proyecto y etapa son del cliente (`board.js:53-58`).
    - La respuesta sale como la cuenta operadora con token y `Origin` local (`board.py:1159-1219`, `:1450-1513`).
  - **Avisos y telemetría:** U11 no incluye el autor (`notify.py:110-151`) y la configuración es de la máquina (`registry.py:109-127`). Ni los eventos (`events.py:51-73`) ni `status`/`summary` (`cli.py:197`) tienen autor.
  - **Labels:** no hay label por persona (`initcmd.py:61-67`).
  - **fakegh:** `api user` devuelve «operador», y los comentarios que publica no llevan autor (`tests/fakegh/fakegh.py:88-118`).
- **L5** T1: RED 18/19 en `tests/test_author.py`; GREEN 19/19; suite completa 2821 OK (9 omitidos). Tests existentes ajustados solo por la columna AUTOR, la llamada de label y la label que queda tras el merge (`flow_support.assert_post_merge_done`, `test_reopen`, `test_flow_*`, `test_cli`, `test_settings`). `labels.author_prefix` vacío se pone editando `config.json` (`atta settings` no acepta vacío).
- **L6** T2: worker (RED 15 tests); verify independiente FAIL por un bloqueante (`journal.py`: tomaba el último evento con `answered_by` y atribuía al autor una respuesta posterior del operador) y menores (caché de permisos sin cwd, login sin validar en la ruta de la API, `refresh` sin recargar el job, mensajes «tu comentario»). Corregido en 13cdfbe; re-verify PASS (S3). Menores restantes corregidos en 755bf82: logins con `_` (EMU) y `atta feedback` lee el login del operador solo si el job espera (15 s). T3: filtro «Persona» con pruebas reales de navegador (efd8e44). T4: menciones `@autor` solo en comentarios de espera y rechazo (`atta comment --file`, escalada y entrega), `author` y `notify.mentions` en U11 (d99f644).
- **L7** T5: verify PASS (4000 escenarios aleatorios contra un oráculo de D5; con un solo autor idéntico a la base) con un mayor (tandas 2+ de `--plan` sin turnos) y menores (job sin autor, `needs-info` respondido sin contar, filas reordenadas). Decisión técnica: las filas vuelven al orden por número y las `new` llevan `turn`; el conductor y `/atta run` arrancan por `turn` (755bf82). Re-verify PASS; n1 (la skill decía `atta queue` sin `--json`) y n2 (`turn` en filas que `enforce` retiene) corregidos inline con 2 tests de regresión.
- **L8** T6: verify PASS con dos mayores de diseño. M1: si se pierde `atta/jobs/.factory`, la fábrica ve sus propios comentarios como de otra; ahora la negativa y `atta doctor` dicen cómo recuperarlo. M2: cualquiera bloqueaba un issue pegando una marca invisible; decisión técnica: la marca cuenta solo en la posición en que firma Atta (inicio del cuerpo, tras una mención) y de alguien con escritura (si la consulta falla, cuenta y lo dice). Menores: `.factory` ilegible falla claro, firmar sin id si no se puede leer (aviso), id de 12 hex exactos, línea de salteo en doctor, aviso de 100 filas, README con las dos formas de la marca (818ddf3).
- **L9** Docs: README §5.7 «Un equipo en un repositorio», fila U21 en el estado y en PLAN §6.8 (f62bbf0). Slices: la rama suma ~3000 líneas en 12 commits (cada riesgo alto en su commit: T2 77e1a8c/13cdfbe, T5 ec5af84/755bf82, T6 8852365/818ddf3); al publicar, decidir si va en un PR o encadenado.
- **L10** T6: re-verify de 818ddf3 PASS sin bloqueantes ni mayores. Menores corregidos test-first: `.factory` dañado con llamadas simultáneas ya no reparte dos ids (reemplazo bajo lock y relectura); `start` con `.factory` ilegible da el error de lectura y no la pista de recuperación; un solo `gh api user` por start; la pista nombra la ruta real de los jobs; la nota «No pude verificar los permisos» solo en los ids de comentarios sin verificar. n2 (comentario sin autor cuenta) documentado. Suite completa 2970 OK (9 omitidos). Pendiente T7: corrida en el sandbox con dos cuentas.
- **L11** (usuario) «manda pr a develop». PR #132 (`feat/multiusuario` → `develop`), un solo PR. El primer push dejó la rama remota en el commit de `develop` (la rama local seguía a `origin/develop`); se corrigió empujando `HEAD:refs/heads/feat/multiusuario`. Pendiente de T7: la corrida en el sandbox con dos cuentas.
- **L12** Corrida en `esneyder/atta-sandbox` con el operador `esneyder` y la colaboradora `esneyderclonai` (permiso `write`), fábrica `f9326fa61ac7`:
  - **S1/S5:** #99 (esneyder) y #100, #102, #105 (esneyderclonai) recibieron `by:@<login>` al tomarlos; la label queda tras el cierre.
  - **S2:** el hormiguero `--machine` muestra el filtro «Persona» con las dos cuentas y el chip `@esneyderclonai`.
  - **S6:** el `needs-info` del #102 empezó con `@esneyderclonai`, la marca `factory=` justo después; los comentarios de entrega del PR también mencionan al autor; los que no esperan a nadie no mencionan.
  - **S3:** #105 llevado a mano de `awaiting-merge` a `needs-human` (03:23:55); la respuesta de esneyderclonai en el issue (03:24:29) devolvió el job a build: la Cortadora agregó el docstring pedido (PR #106, commits 03:25), nueva aprobación de la Reina y merge humano. La bitácora del repo dice «Respuesta de @esneyderclonai: …». La consulta de permisos fue contra la API real.
  - **S7:** desde un clon con `atta init --no-watch`, `atta start 102` salió con 2 y «#102: lo tomó otra fábrica (f9326fa61ac7); en un repositorio corre una sola fábrica. Si ese id era de esta fábrica …», sin crear `atta/jobs/` ni tocar GitHub; `atta doctor` avisó con la pista de recuperación.
  - **S4:** no hubo dos personas compitiendo por un cupo en vivo; queda cubierto por los tests y la verificación (4000 escenarios).
  - **Hallazgos (seguimiento en PLAN U22-U24):** (1) `atta init` en un clon de un repo compartido, con `atta watch` corriendo en esa máquina, registra el proyecto y el supervisor levanta una segunda fábrica (pasó en la primera prueba de S7); (2) `atta init` fuera de un repo git escribió `.claude/`, `atta/`, `.gitignore` y `AGENTS.md` en `/tmp` con solo un aviso; (3) la Exploradora (Haiku) repitió `<<<ATTA-ARTIFACT` antes del cierre y dejó texto después: `save-artifact` lo rechazó y el conductor detuvo el job sin reintento; un `atta work --stop` (el supervisor lo relanza) lo destrabó.
