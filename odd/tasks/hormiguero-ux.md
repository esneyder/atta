# U5: revisión de UI/UX del hormiguero

Backlog U5 de `docs/PLAN.md` §6.8. Auditar el hormiguero real, proponer direcciones y implementar la elegida con pruebas de navegador.
Rama: `feat/hormiguero-ux` (desde `develop`). PR contra `develop`.

## Specs

- **S1** (usuario, textual): «el board aun tiene fallas, la X no funciona, tiene comportamientos de ui/uix muy regulares, toca revisarlo a detalle para mejorar la experiencua.»
- **S2** Sincronizar `design/system.md` y `design/system.html` con los estilos actuales (`atta/board/board.css`, `atta/board/tokens.css`, `brand/tokens.css`, `brand/tokens.json`) antes de diseñar (decisión del usuario: «Sí, sincronizar y seguir»).
- **S3** Auditoría del hormiguero real en Chrome, vista por vista (tablero, panel de detalle, modo lectura, cuadro «Responder», aviso del conductor, estados vacíos y de error, tema claro y oscuro, pantallas angostas, teclado), con cada problema anotado y su evidencia.
- **S4** 2 o 3 direcciones en `design/hormiguero-v2/` (sin tocar `design/hormiguero/`), cada una con su compromiso, que resuelvan los problemas de S3; el usuario elige una.
- **S5** Implementar la dirección elegida en `atta/board/` con pruebas de navegador automatizadas en la suite (Chrome si está disponible, omitidas si no), sin perder lo que ya funciona (responder, modo lectura seguro, conservación de scroll y foco).

## Tasks

| ID | Specs | Tarea | Estado | Commit |
|---|---|---|---|---|
| T1 | S2 | Sincronizar el sistema de diseño | pendiente | |
| T2 | S3 | Auditoría del hormiguero en Chrome | pendiente | |
| T3 | S4 | Direcciones en `design/hormiguero-v2/` | pendiente | |
| T4 | S5 | Implementar la dirección elegida + pruebas de navegador | pendiente (espera la elección del usuario) | |

## Log

- **L1** (usuario) S1 citado arriba; sobre el plan de U5 (sincronizar, auditar, 2-3 direcciones, implementar la elegida): «si dale» y «Sí, sincronizar y seguir». `gentle_design list`: existe `design/hormiguero/` (01 camino de hormigas, 02 mesa de operación, 03 mapa de la colonia, 04 terminal); `design/system.md` desactualizado respecto de `atta/board/board.css`. PR #57 (✕ del panel) mergeado.
- **L2** (T3, S4) Diseño `design/hormiguero-v2/` (`design.json`, feature `odd/tasks/hormiguero-ux.md`), tres direcciones de 1440×900 con adaptación propia a 1024×768 y 390×844, tema claro/oscuro y estados de demostración (conductor, servidor caído): `01-bandeja-primero.html` (A · Bandeja primero: lo que te necesita arriba con acción en la fila, camino debajo), `02-mesa-dividida.html` (B · Mesa dividida: lista densa + panel de detalle permanente con Responder), `03-camino-enfocado.html` (C · Camino enfocado: carriles, riel plegable y lector de altura completa). Cada una resuelve los hallazgos de `audit.md` anotados en su `tradeoff`. Pendiente: que el usuario elija una (T4); al entregarla se registrará aquí la elegida y que las otras son alternativas.
