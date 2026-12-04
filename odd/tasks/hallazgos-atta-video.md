# Hallazgos de atta-video: Filtro, candado, reopen, needs-human por comentario y skill

Reporte del usuario tras una sesión en atta-video (L1). Rama: `feat/hallazgos-atta-video` (desde `develop`), cada tarea en su worktree `.worktrees/<id>` y rama `feat/<id>`; la skill en `esneyder/atta-skills`. PRs contra `develop` con CI (incluido Windows) antes de fusionar. El punto 3 del reporte (checkout desactualizado) ya está hecho: U14, PR #83.

## Specs

- **S1** (punto 5, Filtro) «Que el Filtro distinga los archivos que generan los propios checks de los cambios reales sin commitear. Por ejemplo, mirando el estado del árbol antes y después de los checks, o limpiando los que no se rastrean en git.» Caso real: el merge del #23 falló por la carpeta `egg-info` que creaba un check; antes, el job 1 por `__pycache__/` («El Filtro no pasó: el worktree tiene cambios sin commitear»).
- **S2** (punto 5) «Que el baseline confirme que el árbol queda limpio después de correr los checks. Así un checks.json defectuoso se detecta antes de afectar a los jobs.»
- **S3** (punto 5) «Que si checks.json cambia, los jobs detenidos por una falla de configuración se reintenten solos.»
- **S4** (punto 1, candado) «atta feedback y atta advance exigen que no haya ningún conductor en el checkout, aunque esté en pausa. Responder a un job en needs-human obliga a detener todo el sistema, responder y volver a arrancarlo.» «el conductor no toca los jobs que esperan a una persona, así que no hay riesgo de que los dos escriban a la vez.» Mejora: «Que el candado sea por job y no por checkout, para que feedback y advance funcionen con el conductor corriendo.» «Que --pause también suelte el candado.» «Que el mensaje no diga «Páusalo» si pausar no basta.»
- **S5** (punto 2) «que needs-human también acepte la respuesta como comentario en el issue o en el PR, verificando que el autor sea una persona autorizada. Así no haría falta tocar la terminal.» Decisión del usuario: «Solo el operador de Atta» — «Cuenta solo un comentario de la cuenta autenticada en gh (quien corre Atta) escrito después de la escalada.»
- **S6** (punto 4) «Un rechazo no tiene vuelta atrás […] Para relanzar el #21 hubo que mover a mano la carpeta del job y correr atta start otra vez.» Mejora: «un comando atta reopen <issue> que archive el job anterior y cree uno nuevo, sobre todo cuando el issue se editó después del rechazo.»
- **S7** (skill) «añadir una sección «Decisiones tomadas» que obligue a resolver antes de crear el issue las dependencias nuevas, el comportamiento al sobrescribir datos y las herramientas externas con su versión. También aprendí que las notas de los issues deben nombrar archivos concretos de este repo; una nota ambigua sobre otro repo causó el rechazo del #21.»
- **S8** Documentación al día con cada capacidad (regla del usuario: «manten la documentacion al dia con todas las capacidades que se vayan agregando»).

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S1-S3, S8 | Filtro y baseline: artefactos de los checks, árbol limpio tras el baseline, reintento de fallas de config al cambiar checks.json. Risk: item 3 (Filtro compartido) → verify | pendiente | — |
| T2 | S4, S8 | Responder con el conductor corriendo: feedback/advance sobre jobs que esperan a una persona, bajo el candado del job; mensaje. Risk: item 4 (concurrencia) → verify | pendiente | — |
| T3 | S6, S8 | `atta reopen <issue>`. Risk: item 1 (mueve datos del job: archivar, no borrar) → verify | pendiente | — |
| T4 | S5, S8 | needs-human por comentario del operador (issue o PR) después de la escalada. Risk: item 2 (quién puede reanudar un job) → verify | pendiente | — |
| T5 | S7 | Skill `atta-ticket`: «Decisiones tomadas» y notas con archivos concretos (atta-skills + copia instalada) | pendiente | — |
| T6 | S1-S8 | Integración, PLAN §6.8, suite, PRs | pendiente | — |

## Log

- **L1** (usuario) «revisemo estos que me cabo de pasar en el el proyecto atta-video:» — reporte de su agente con cinco limitaciones (candado del conductor, needs-human solo por terminal, checkout desactualizado, rechazo sin vuelta atrás, error de configuración sin reintento) y la mejora de la skill; texto citado en S1-S7.
- **L2** (usuario) Alcance: «Filtro: archivos generados por los checks (5)», «Responder sin detener el conductor (1)», «atta reopen <issue> (4)», «Skill: sección «Decisiones tomadas»»; needs-human por comentario: «Solo el operador de Atta».
