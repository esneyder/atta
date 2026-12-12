# Hormiguero responsive (A + C)

Adapt El hormiguero (`atta/board/`) to 13" laptops and phones, following design `design/hormiguero-responsive/`:
direction A (01-cabecera-compacta) for the header, with C (03-detalle-protagonista) for the detail.
Branch `feat/hormiguero-responsive` from `develop` (worktree `../atta-responsive`).

## Specs

- S1 — User request (verbatim): "analicemos el frontend para que se adapte a todas las pantallas, en esta de 13' no se ven bien los elementos. en un telefono tampoco se ve bien." Follow-up: "si me gustan, se adapta bien al mobile. implementalo A con lo de C".
- S2 — Header in one row at ≥901 px (no wrap at 1280×800 and 1440×900): logo + title, then the controls. The project filter (`#projects`, machine mode) and the person filter (`#authors`) become dropdown menus: a button `Proyecto: <b>current</b> ▾` / `Persona: <b>current</b> ▾` that opens a popover holding the existing buttons. Each project button in the menu carries a dot showing its conductor state (running = filled `--hoja`, paused/stopped = hollow), with the state also in `title`. The menu closes on selection, on outside click and on Escape (focus returns to its toggle); toggles expose `aria-expanded`/`aria-controls`.
- S3 — The conductor chip (`#conductor-chip`) lives inside a toggle button that opens a popover. In machine mode the per-project lines (`#conductor-banner .cline`) are shown in that popover instead of the tall box under the header. In single-repo mode the stopped/paused call-to-action strip (`#conductor-banner` with «Arráncalo con atta work.») stays visible in `#strips` as today; the popover shows the single conductor state line.
- S4 — Theme button shows an icon (☾ light / ☀ dark) with its text kept as the accessible name; the «· responde a la colonia» subtitle part may hide below 1280 px.
- S5 — Stats stay one line (no wrap; horizontal scroll if needed).
- S6 — Stage filter bar (`#stagebar`) wraps onto several rows in the list column at >700 px (compact 28–32 px buttons with fine pointer); at ≤700 px it is one horizontally scrollable row with a fade at the right edge.
- S7 — From C: the detail's «Datos» facts render as a horizontal strip right under the detail head (label/value pairs that wrap as pairs), and the timeline takes the full width. Remaining side sections (Tiempo por etapa, Revisiones por ronda, Modelo por etapa, avisos) go after the timeline; at ≥1400 px Mesa they may sit in a right column. `.d-head` reserves the 52 px for ✕ only where ✕ is shown (Camino ≥1100).
- S8 — Phone (≤700 px): no horizontal page overflow at 390 px (list and detail). Project menu, person menu and Mesa/Camino switch sit in a fixed bottom bar (safe-area aware), labels without the «Proyecto:»/«Persona:» prefix; popovers open upward full width; page content gets bottom padding so nothing hides behind the bar. Touch targets 44 px.
- S9 — Short screens (max-height 820 px): tighter detail head (smaller title, less padding).
- S10 — Existing behavior and tests keep passing (`tests/test_board*.py`, `tests/browser/checks.mjs`). Element ids and data attributes the tests and JS use stay (`#projects [data-project]`, `#authors [data-author]`, `#conductor-chip` text, `#conductor-banner .cline`, `#live` text, `#theme`, `#d-back`, `.row`, `#d-title`...). Tests that click buttons now inside a closed menu open it first, like a user would. Add browser checks for S2 (header height ≤ 64 px and no wrap at 1280×800), S8 (no overflow at 390 on the list too) and S7 (Datos strip under the head).

## Tasks

- T1 — S2–S10 · worker (context backstop) · commit: 4407844

## Log

- L1 — User: "analicemos el frontend para que se adapte a todas las pantallas, en esta de 13' no se ven bien los elementos. en un telefono tampoco se ve bien. /gentle:design  analizar y trabajarlo en un worktress apartes sacado de develop"
- L2 — Design `design/hormiguero-responsive/`: artboards 01-cabecera-compacta (A), 02-riel-de-filtros (B), 03-detalle-protagonista (C), each with a -movil copy.
- L3 — User: "si me gustan, se adapta bien al mobile. implementalo A con lo de C". Chosen: A (header) + C (Datos strip, full-width timeline); B is an alternative. Delivery: feature-branch-chain (no human available for the delivery question).
- L4 — T1 implemented (worker), S2–S10, not committed. RED: new browser checks (header ≤64 px, author/project menus, conductor toggle, 390 list overflow/bottom bar, Datos strip) failed on the old UI. GREEN: `python3 -m unittest tests.test_board_browser` (2 tests, OK) and `cd tests && python3 -m unittest discover -s . -p "test_board*.py"` (228 tests, OK, 3 skipped). Screenshots in /tmp/atta-shots (5-laptop-1280, 6-laptop-1440, 7-phone, lista/detalle). Deviations: ≥1400 right column for side sections dropped (single column after the timeline); header wraps below 1100 px (one row guaranteed ≥1100, checked at 1280/1440).
- L5 — Verified by parent: `cd tests && python3 -m unittest discover -s . -p 'test_board*.py'` → 228 OK (3 skipped); screenshots 1280/1440/390 reviewed. Slices: 7706645 design artboards (self-contained HTML, not app code), 4407844 board implementation (~250 lines). Base for the PR: develop.
