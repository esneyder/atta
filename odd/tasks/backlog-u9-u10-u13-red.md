# U9, U10, U13 y «un bugfix empieza en rojo»

Backlog §6.8 de `docs/PLAN.md` (U9, U10, U13) y la idea pendiente de F3 (`odd/tasks/f3-calidad.md` :44). Rama: `feat/backlog-u9-u10-u13-red` (desde `develop`); cada tarea en su worktree `.worktrees/<id>` y rama `feat/<id>`, fusionadas luego en la rama de la feature. PR contra `develop`. Implementación directa (no con Atta), decisión del usuario (L2).

## Specs

Los criterios son los borradores de issue que el usuario aprobó (L1, L2), copiados tal cual.

- **S1** (U13, T1) Contexto: «hoy la suite (`python -m unittest discover -s tests`) tarda unos 4 min en macOS y 15–20 min en el CI de Windows. Ningún test es lento por sí solo (el máximo es 3,5 s); el tiempo se va en el volumen de tests que usan git y procesos reales. Queremos un runner, solo con la librería estándar, que reparta los 44 módulos de `tests/` entre los núcleos.»
  1. «Un comando documentado en la sección «### Tests» del README corre la suite completa en paralelo y ejecuta exactamente los mismos tests que `python -m unittest discover -s tests`.»
  2. «Si todos pasan, sale con 0. Si un test falla, sale distinto de 0 y la salida muestra el nombre del test que falló y su traceback.»
  3. «Una opción permite fijar el número de procesos, y con 1 se comporta como la corrida secuencial.»
  4. «Los tests existentes siguen pasando.»
  Fuera de alcance: «cambiar los workflows de CI (se hará en otro issue, con verificación aparte), partir `test_flow` por clases y agregar dependencias.»
- **S2** (U9, T2) Contexto: «hoy solo `atta queue` y `atta start` se niegan si hay un conductor `atta work` en marcha; `atta next`, `atta advance`, `atta gate`, `atta publish`, `atta merge` y el resto no. Cuando corrimos `/atta run` y `atta work` a la vez se pisaron: un job terminó en needs-human leyendo un `build.md` viejo.»
  1. «Con un conductor en marcha, `atta next <job>` desde otra terminal sale con código 2 e imprime en stderr «Hay un conductor `atta work` en marcha en este checkout (pid <pid>, desde <hora>): no corras /atta run a la vez. Páusalo con `atta work --pause` o detenlo.». Lo mismo vale para todo comando que crea o modifica un job.»
  2. «Los hijos del propio conductor (con `ATTA_CONDUCTOR` igual a su pid) no se niegan, y tampoco se niega nada mientras el conductor esté en pausa sin una vuelta en curso.»
  3. «Los comandos de solo lectura (`atta status`, `atta summary`, `atta doctor`, `atta baseline`) siguen funcionando junto al conductor.»
  4. «Los tests existentes siguen pasando.»
  Fuera de alcance: «cambiar la skill `/atta run`.»
- **S3** (U10, T3) Contexto: «la primera señal debería esperar a los agentes en curso. Pero un Ctrl+C en la terminal llega a todo el grupo de procesos en primer plano. Los agentes corren en su propia sesión; los hijos de la espina (por ejemplo `atta gate`) no, así que mueren y el trabajo empieza de cero.»
  1. «Con el conductor corriendo un paso de la espina, por ejemplo el Filtro, un Ctrl+C no interrumpe ese paso: termina, su resultado queda guardado en el job y luego el conductor registra «conductor detenido».»
  2. «Una segunda señal sigue saliendo de inmediato, como hoy.»
  3. «En el README, la tabla de `atta work` recomienda `atta work --pause` antes de detener el conductor.»
  4. «Los tests existentes siguen pasando, en POSIX y en Windows.»
  Fuera de alcance: «reanudar un paso que ya se cortó.»
- **S4** (bugfix en rojo, T4) Contexto: «los prompts ya piden que un bugfix traiga un test que falle sin el arreglo, pero nada lo comprueba: la espina no sabe si un issue es un bug. Queremos que el Filtro lo verifique.»
  1. «Una clave nueva de configuración, visible en `atta settings`, define la label que marca un issue como bug (por defecto «bug») y si la regla está activa. Viene desactivada por defecto.»
  2. «Con la regla activa y un issue con esa label, si los tests que el job agrega o cambia pasan contra la base (`origin/develop`), el Filtro falla con un mensaje que explica que el test no reproduce el bug.»
  3. «Si esos tests fallan contra la base y pasan en la rama del job, el Filtro sigue como hoy. Un issue sin la label tampoco cambia nada.»
  4. «Los tests existentes siguen pasando.»
  Fuera de alcance: «detectar bugs sin label y cambiar los prompts.»

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S1 | Runner paralelo con la librería estándar + README «### Tests». Risk: none previsto (no toca CI) | hecho (L3); suite 1900 OK en 117 s | a6d7a87 |
| T2 | S2 | Negativa junto al conductor en todo comando que maneja jobs. Risk: item 4 (concurrencia) e item 3 (cambia el contrato de comandos existentes) → verify | hecho (L3); verify PASS (L4) | 792c39e |
| T3 | S3 | Hijos de la espina en su propia sesión/grupo + README. Risk: item 4 (señales y procesos) → verify | hecho (L3); verify PASS (L4); carrera corregida (L5) | 2027194, 445ff40 |
| T4 | S4 | Filtro: bugfix empieza en rojo (opcional, apagado por defecto). Risk: item 3 (el Filtro es compartido) → verify | hecho (L3); verify: 1 bloqueante corregido (L5) | 3e2d513, 8b84e7f |
| T5 | S1-S4 | Integración en la rama de la feature, `docs/PLAN.md` §6.8 (U9, U10, U13 y filas U6/U12 ya hechas), `f2-colonia.md` T14 y `missing-build-artifact.md` T2 al día, suite completa | hecho (L5); suite 1906 OK | e70728c + este commit |

Entrega: `ask-on-risk`. Resultado: ~1270 líneas en la rama (pasa las ~400); cada tarea en su commit, así que un PR encadenado puede cortarse por tarea (T1 | T2 | T3 | T4 + correcciones). La forma se decide al publicar.

## Log

- **L1** (usuario) «ahora si continuemos con otras tareas que podamos ir trabajando, usemos atta para implementarlas. analicemos que prioridad hay y creemos los issues para que atta los haga» — luego: «dale, trabajemos en esas 4 tarareas» (U13, U9, U10, bugfix en rojo; borradores de issue mostrados en la conversación).
- **L2** (usuario) «no lo vamos hacer con atta, hazlo usted mismo». Sin issues en GitHub; los borradores quedan como especificación (S1-S4).
- **L3** Cuatro workers en paralelo, un worktree y una rama cada uno (`.worktrees/<id>`, `feat/<id>`), fusionados en la rama de la feature (conflicto en `runner.py` resuelto: `own_group_kwargs()` de U10 + `env` con `ATTA_CONDUCTOR` de U9). T1: `python -m tests.run_parallel [-j N] [--list]` (1869 → 1900 tests, mismos que `discover`; 293 s → 117 s en 12 núcleos). T2: guard central en `cli.main` (`JOB_COMMANDS`, `_mutates_jobs`), los agentes del conductor heredan `ATTA_CONDUCTOR`. T3: `_run` con `Popen` en su propia sesión/grupo, `kill_inflight` en la salida forzada. T4: `labels.bug`, `gate.bugfix_red` (off|enforce), `atta start` guarda `labels` en `job.json`, sección `## Bugfix en rojo`. RED de T4 observado después (sin la implementación: 7 fallos y 4 errores en `test_bugfix_red`). El fallo de `test_cli.GateInProcessTest.test_pass_exit_0` que vieron los workers solo ocurre dentro de un worktree (compara con la ruta del checkout principal); en el checkout principal pasa.
- **L4** Verificación independiente: S2 PASS (19 comandos rechazados con el texto exacto y sin cambiar el job; hijos, agentes, `run_group`, `run_spine`, `guard` y el hormiguero pasan). S3 PASS en POSIX (sin Windows real). S4 cumplido con un bloqueante: un symlink a directorio bajo `tests/` tiraba el Filtro (`IsADirectoryError`), y el README metía la sección nueva en medio del texto de U8.
- **L5** Correcciones: el Filtro solo superpone archivos regulares y conserva el modo (`copy2`) (8b84e7f, RED→GREEN); `kill_inflight` marca el cierre y `_run` no lanza ni deja vivo un hijo que se registra tarde (445ff40); README: con el conductor en marcha se responde desde el hormiguero o se pausa antes (`advance`, `feedback`, `refresh`, base en rojo), y la sección del bugfix va después del «Límite» de U8 (e70728c). PLAN §6.8 al día (U6, U9, U10, U12, U13), `f2-colonia.md` T14 y `missing-build-artifact.md` T2 marcados. Suite completa: 1906 OK (7 omitidos) en 121 s. Quedan como avisos: la regla del bugfix es indulgente (cualquier rojo en la base cuenta, la base corre todos los checks y no solo los del riesgo, base_sha vs base_ref tras un merge, un rename cuenta como test nuevo); SIGHUP o `kill -9` al conductor todavía pueden dejar hijos sueltos; Windows sin probar en real (lo cubre el CI).
