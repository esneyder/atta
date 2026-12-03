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
| T1 | S2 | Sincronizar el sistema de diseño | hecho | 2f97ef9 |
| T2 | S3 | Auditoría del hormiguero en Chrome | hecho (28 hallazgos) | 2f97ef9 |
| T3 | S4 | Direcciones en `design/hormiguero-v2/` | hecho (L2, L3: elegidas B + C) | 4197845 |
| T4 | S5 | Implementar dos vistas (Mesa = B, Camino = C) con detalle, Responder y lector compartidos + pruebas de navegador (L3) | en curso | |

## Log

- **L1** (usuario) S1 citado arriba; sobre el plan de U5 (sincronizar, auditar, 2-3 direcciones, implementar la elegida): «si dale» y «Sí, sincronizar y seguir». `gentle_design list`: existe `design/hormiguero/` (01 camino de hormigas, 02 mesa de operación, 03 mapa de la colonia, 04 terminal); `design/system.md` desactualizado respecto de `atta/board/board.css`. PR #57 (✕ del panel) mergeado.
- **L2** (T3, S4) Diseño `design/hormiguero-v2/` (`design.json`, feature `odd/tasks/hormiguero-ux.md`), tres direcciones de 1440×900 con adaptación propia a 1024×768 y 390×844, tema claro/oscuro y estados de demostración (conductor, servidor caído): `01-bandeja-primero.html` (A · Bandeja primero: lo que te necesita arriba con acción en la fila, camino debajo), `02-mesa-dividida.html` (B · Mesa dividida: lista densa + panel de detalle permanente con Responder), `03-camino-enfocado.html` (C · Camino enfocado: carriles, riel plegable y lector de altura completa). Cada una resuelve los hallazgos de `audit.md` anotados en su `tradeoff`. Pendiente: que el usuario elija una (T4); al entregarla se registrará aquí la elegida y que las otras son alternativas.
- **L3** (usuario) Sobre las direcciones de `design/hormiguero-v2/`: «esta genial ese diseno. [...] me gustan la B y C». Sobre qué sumar de C a la base B (lector de altura completa, vista «Camino» alternativa, riel de atención plegable): «me gusta todo. podemos tener las dos vistas ?». Siguiente paso: «Implementar directamente». Decisión: el hormiguero tiene **dos vistas** que se alternan y comparten el mismo detalle: **Mesa** (B: lista densa agrupada «Te necesitan / En el camino / Cerrados», filtros por etapa con conteo, panel de detalle fijo con Responder) y **Camino** (C: 7 carriles por etapa con riel de atención plegable); el **lector de altura completa** de C (pestañas Lectura, Línea de tiempo, Modelos y costo) es el modo de lectura de ambas. Capturas de las tres direcciones en `/Users/esneyder/Downloads/Atta disenos`. Corrección de contenido: ningún ejemplo debe hablar de «presupuesto» o tope de costo (Atta no tiene tope).
- **L4** (T4, S1, S5) Implementado en `atta/board/`: el hormiguero tiene dos vistas, **Mesa** (lista agrupada «Te necesitan / En el camino / Cerrados», filtros por etapa con conteo, detalle fijo a ≥1100 px, dos pantallas con «Volver a la lista» por debajo) y **Camino** (7 carriles y riel «Te necesitan» plegable a 64 px con `#n`), con selector en la cabecera recordado en localStorage. Comparten datos, selección, detalle, «Responder» (endpoint, token, confirmación de 60 s y conservación entre sondeos intactos) y el lector de altura completa (Lectura con el Markdown seguro, Línea de tiempo, Modelos y costo). Añade chip del conductor (en marcha / en pausa / detenido), aviso sin «null», estado «Sin conexión · datos de hace N s» con Reintentar, borrador de respuestas sin red y notas del conductor y «sin avance» en filas, tarjetas y detalle. `board.py` solo añade el campo de lectura `from_stage`. Probado en Chrome headless por CDP (128 aserciones DOM, 3 viewports, claro/oscuro) y con la suite completa (1859 pruebas, OK). Pendiente: pruebas de navegador dentro de la suite (S5, T4b).
