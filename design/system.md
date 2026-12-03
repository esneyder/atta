# Sistema de diseño · Atta

Sincronizado desde las fuentes del hormiguero y de marca (solo lectura): `atta/board/board.css`,
`atta/board/tokens.css`, `brand/tokens.css`, `brand/tokens.json`. Solo se registran valores presentes en esas
fuentes. `atta/board/tokens.css` es idéntico a `brand/tokens.css` (verificado con `diff`); ambos dicen
«generated from tokens.json». Las reglas de componentes se leen de `atta/board/board.css`.
No hay tokens de sombra: las superficies se separan con `--linea` y `--fondo-elevado`, sin sombras.

Fuentes: ninguna fuente declara `@font-face` ni URLs (`brand/tokens.json` trae `"fonts": []`). Las familias de
marca van primero en cada pila; si no están instaladas, cae a la fuente del sistema (`system-ui`, `ui-monospace`).

Tema: `data-theme="light"` (por defecto, también `:root`) o `data-theme="dark"` sobre `<html>`. El tablero
declara `<meta name="color-scheme" content="light dark">` y el botón «Tema oscuro» alterna el atributo.

## Color · tema claro (por defecto)

Selector: `:root, [data-theme="light"]`.

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--fondo` | `#f7f1e6` | Fondo de página. Crema de fique. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--fondo-elevado` | `#efe5d3` | Tarjetas, paneles y bloques de código sobre fondo. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--tinta` | `#24170f` | Texto principal (≥13.9:1). | `brand/tokens.css`, `atta/board/tokens.css` |
| `--tinta-suave` | `#6b5444` | Texto secundario, metadatos, bordes de inputs y botones secundarios (≥5.6:1). | `brand/tokens.css`, `atta/board/tokens.css` |
| `--culona` | `#a0381a` | Color de marca: botón principal, enlaces, cuerpo de la hormiga. Estado «necesita humano». Texto sobre fondo ≥5.9:1. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--sobre-culona` | `#fff7ee` | Texto e íconos encima de culona (≥6.4:1). | `brand/tokens.css`, `atta/board/tokens.css` |
| `--hoja` | `#2f6b35` | Acento y éxito: PR aprobado, merge hecho, filtro pasado; la hoja del logo. Texto sobre fondo ≥5.1:1. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--chicamocha` | `#d39b2a` | Trabajo en curso y bloques gráficos. En claro NO es texto (2.2:1): fondo con tinta oscura encima (7:1). | `brand/tokens.css`, `atta/board/tokens.css` |
| `--linea` | `#dccdb5` | Separadores decorativos de 1px. No es borde de controles. | `brand/tokens.css`, `atta/board/tokens.css` |

## Color · tema oscuro

Selector: `[data-theme="dark"]` (`brand/tokens.json`, `brand/tokens.css`). `--chicamocha` no se redefine: queda `#d39b2a` en ambos temas.

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--fondo` | `#17110d` | Fondo de página. Tierra de noche. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--fondo-elevado` | `#221913` | Tarjetas y paneles. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--tinta` | `#f4eadb` | Texto principal. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--tinta-suave` | `#bba894` | Texto secundario y bordes de controles. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--culona` | `#e57a52` | Marca, enlaces, «necesita humano». | `brand/tokens.css`, `atta/board/tokens.css` |
| `--sobre-culona` | `#1a0f09` | Texto encima de culona. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--hoja` | `#7cc283` | Éxito y acento. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--chicamocha` | `#d39b2a` | Igual que en claro (sin redefinir en `[data-theme="dark"]`). | `brand/tokens.json`, `brand/tokens.css` |
| `--linea` | `#3a2c22` | Separadores decorativos. | `brand/tokens.css`, `atta/board/tokens.css` |

## Tipografía · familias

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--font-display` | `"Bricolage Grotesque", system-ui, sans-serif` | Solo en `display` y `titulo-1`. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--font-sans` | `"IBM Plex Sans", system-ui, sans-serif` | Interfaz y lectura. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--font-mono` | `"IBM Plex Mono", ui-monospace, monospace` | Comandos, ramas, rutas, ids, costos alineados. | `brand/tokens.css`, `atta/board/tokens.css` |

## Tipografía · estilos

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--text-display` | `700 64px/64px var(--font-display)` | Titulares de portada; letter-spacing -0.02em. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--text-titulo-1` | `700 36px/42px var(--font-display)` | Título de página o cifra principal; letter-spacing -0.01em. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--text-titulo-2` | `600 22px/30px var(--font-sans)` | Subtítulos y encabezados de tarjeta. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--text-cuerpo` | `400 16px/24px var(--font-sans)` | Texto corrido. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--text-pequeno` | `500 13px/18px var(--font-sans)` | Etiquetas, chips, metadatos. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--text-codigo` | `400 14px/22px var(--font-mono)` | Comandos, rutas, ramas, código. | `brand/tokens.css`, `atta/board/tokens.css` |

## Espaciado

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--space-1` | `4px` | Separación entre ícono y texto. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--space-2` | `8px` | Padding de chips y etiquetas; gap en listas compactas. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--space-4` | `16px` | Padding de botones y tarjetas. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--space-6` | `24px` | Gap entre tarjetas; tamaño de la hoja en patrones. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--space-8` | `32px` | Separación entre secciones. | `brand/tokens.css`, `atta/board/tokens.css` |

## Radio

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--radius-sm` | `4px` | Chips, etiquetas, inputs. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--radius-md` | `10px` | Botones y tarjetas. | `brand/tokens.css`, `atta/board/tokens.css` |
| `--radius-hoja` | `24px` | Forma de hoja: dos esquinas opuestas a 24px y dos rectas (`border-radius: 24px 0`). Avatares de agentes, badges, patrones. | `brand/tokens.css`, `atta/board/tokens.css` |

## Sombras

Sin tokens de sombra en `brand/` ni `box-shadow` en `board.css`. No usar sombras; elevar con `--fondo-elevado` y separar con `--linea`.

## Variables locales y de ejecución

No vienen de la marca. `--tinta-oscura` se declara en `:root` de `board.css`; `--dw` y `--hdr` las escribe
`board.js` (`style.setProperty`) y `board.css` las lee con valor de respaldo.

| token | valor | uso | fuente |
| --- | --- | --- | --- |
| `--tinta-oscura` | `#24170f` | Texto sobre `--chicamocha` en ambos temas (= `--tinta` claro). Valor literal duplicado, no alias. | `atta/board/board.css` |
| `--dw` | `460px` | Ancho del cajón de detalle; el valor es el respaldo de CSS (`var(--dw, 460px)`). JS lo fija entre 360px y 85 % del ancho de ventana y lo guarda en `localStorage` (`atta-drawer-width`). | `atta/board/board.css`, `atta/board/board.js` |
| `--hdr` | `97px` | Alto del encabezado, para que el cajón y su asa arranquen debajo (`top: var(--hdr, 97px)`). Respaldo de CSS; JS lo mide. | `atta/board/board.css`, `atta/board/board.js` |

## Capas (z-index)

Valores literales en `atta/board/board.css`, sin tokens: `.skip` 20 · `.drawer` 10 · `.d-handle` 11 · `.d-close` 3 · `.reader-backdrop` 30 · `.col-ant`, `.av` 1.

## Logo y hormiga

Fuente: `brand/assets/Logos/atta-logo.svg`, `atta-logo-oscuro.svg`, `atta-marca.svg` (copias en `atta/board/`; viewBox `0 0 120 100` para la hormiga).

- El encabezado usa dos `<img>` (`.logo-claro`, `.logo-oscuro`) y alterna con `[data-theme="dark"]`; la hormiga de columnas y estados vacíos se inyecta en línea con colores mapeados a tokens: cuerpo y patas `--culona`, hoja `--hoja`, nervaduras `--fondo`, wordmark `--tinta`.
- Margen mínimo: la altura de la cabeza de la hormiga. No se rota (al caminar solo se traslada), no se pone sobre `--chicamocha`, no lleva cara.
- Usos con sentido: marcar la etapa activa, indicar carga mientras corre trabajo real (`.walking`, `.loader`), estado vacío. Nunca como relleno.

## Reglas de componentes

Fuente: `atta/board/board.css` (clases entre paréntesis) y `brand/README.md`. Mínimo táctil: botones 44px (`.btn`), 36px
en el cajón (`.d-tools .btn`, `.reply-row .btn`, `summary`), 32px (`.btn-sm`).

### Base
- **Foco visible** (`:focus-visible`): `outline: 2px solid var(--tinta); outline-offset: 2px`. Selección ≠ foco: la tarjeta abierta (`.card[aria-expanded="true"]`) lleva borde izquierdo 4px `--tinta`.
- **Botón** (`.btn`): `--text-pequeno`, alto mínimo 44px, padding `--space-2`/`--space-4`, `--radius-md`, borde 1px `--tinta-suave`, transparente, texto `--tinta`. `aria-pressed="true"` → fondo `--fondo-elevado`. Deshabilitado en «Enviar»: `opacity: .5`. Enlaces «Abrir PR #n» / «Abrir issue #n» son `.btn` con `text-decoration: none`.
- **Chip** (`.chip`): `--text-pequeno`, padding 0/`--space-1`, `--radius-sm`, borde 1px `--tinta-suave`. `.ok`: borde y texto `--hoja`. `.run`: fondo y borde `--chicamocha`, texto `--tinta-oscura`.
- **Enlace «Saltar al camino de hormigas»** (`.skip`): fondo `--culona`, texto `--sobre-culona`, aparece al enfocar. `.sr` es solo para lectores.
- **Movimiento**: solo mientras corre trabajo real; con `prefers-reduced-motion: reduce` se detienen las patas y el `.loader`.

### Estados del pipeline (`.st`, siempre color + ícono + palabra)
  - en curso (`.st-run`): fondo `--chicamocha`, texto `--tinta-oscura`. Ícono `◐`.
  - aprobado / merge / filtro pasado (`.st-ok`): fondo `--hoja`, texto `--fondo`. Ícono `✓`.
  - necesita humano (`.st-human`): fondo `--culona`, texto `--sobre-culona`. Ícono `⚑`.
  - rechazado / cerrado sin merge (`.st-off`): fondo `--fondo`, texto y borde `--tinta-suave`. Ícono `✕`.
  - ronda fallida (`.st-retry`): transparente, borde `--tinta-suave`, texto `--tinta`. Ícono `↻`. En espera (`.st-wait`): igual con borde discontinuo.
  - `.st-mini`: padding 0/`--space-1` para tarjetas.

### Tablero
- **Encabezado** (`header.top`): logo 96×38, título `--text-titulo-1`, contexto en `.meta`, chip del conductor, estado «en vivo» y botón de tema; borde inferior `--linea`.
- **Camino de hormigas** (`.board`): 7 columnas `minmax(150px, 1fr)`, gap `--space-2`; en ≤900px columnas de 78vw con `scroll-snap`. Cabecera de columna: avatar (`.av`, 32px, `--radius-hoja` `0`), línea punteada `2px dotted --tinta-suave`, cuerpo con borde superior `--linea` (discontinuo en columnas laterales).
- **Avatar** (`.av`): fondo `--fondo-elevado`, borde 1px `--tinta-suave`, iniciales `--tinta`. Trabajando (`.av.now`): fondo/borde `--chicamocha`, texto `--tinta-oscura`. Fuera del camino (`.av.out`): borde discontinuo.
- **Tarjeta de job** (`.card`): `--fondo-elevado`, `--radius-md`, padding `--space-2`, borde transparente que pasa a `--tinta-suave` en hover; título `--text-pequeno` 600.
- **Cifras** (`.stats`): etiquetas `.meta`, valores `--text-titulo-2` (costo en mono).
- **Estado vacío** (`.empty`): hormiga 56×46 y texto `--tinta-suave`.

### Conductor
- **Chip del conductor** (`.chip.conductor`, en el encabezado, oculto si está detenido): «● Conductor en marcha» (`.ok`, hoja) o «⏸ Conductor en pausa» (chip base).
- **Aviso de conductor detenido** (`.banner`, `role="region"`): borde 1px `--tinta-suave`, borde izquierdo 4px `--culona`, `--radius-md`; texto en negrita «El conductor está detenido: nadie va a detectar tus merges ni tomar trabajo nuevo. Arráncalo con atta work.» y, si existe, «Última vuelta: …» en `.meta`. Aparece solo si está detenido y hay jobs activos o esperando merge.
- **Aviso «te necesita»** (`.alert`): borde 1px `--culona`, izquierdo 4px, botón con borde y texto `--culona`.

### Cajón de detalle (`.drawer`)
- Panel fijo a la derecha bajo el encabezado (`top: var(--hdr)`), ancho `var(--dw)` (mín. 360px, defecto 460px, máx. 85 % de ventana), fondo `--fondo`, borde izquierdo 1px `--tinta-suave`; `role="dialog"` con `aria-modal="false"`. Con el cajón abierto, `.board`, `.alert` y `.banner` reservan `--dw` + `--space-4` a la derecha. En ≤900px ocupa 100vw.
- **Asa de redimensión** (`.d-handle`, `role="separator"`, `tabindex="0"`, `aria-valuemin/max/now`): 10px de ancho centrado en el borde, `cursor: col-resize`; marca interior de 4×48px `--tinta-suave` que pasa a `--tinta` en hover, foco o arrastre. Flechas izquierda/derecha ajustan. Oculta en ≤900px.
- **«Ampliar» / «Reducir»** (`#d-wide`, `.btn`, `aria-pressed`): alterna entre 460px y 66 % de la ventana. Oculto en ≤900px.
- **Cabecera fija** (`.d-head`, fuera de `.d-body` que es lo único que hace scroll): título `--text-titulo-2`, chips de estado (`.st`), marcador «⚠ sin avance», barra `.d-tools` con «Abrir PR #n», «Abrir issue #n» y «Ampliar»; borde inferior `--linea`; padding derecho para el botón ✕ (44×44, `--radius-md`, borde `--tinta-suave`, `z-index: 3`).
- **Marcador «⚠ sin avance»** (`.stall`): texto y borde 1px `--culona`, `--radius-sm`, `--text-pequeno`; el mensaje completo va en `title`.
- **Secciones del cuerpo** (`.d-body`): encabezados `h3` en `--text-pequeno`, mayúsculas, `letter-spacing: .04em`, `--tinta-suave`; datos en `dl.facts`; rondas en `.rounds`; artefactos en `.art` (`--fondo-elevado`, `--radius-md`).
- **Línea de tiempo** (`.tl` con `details.grp`): grupos plegables con borde 1px `--linea`, `--radius-md`; `summary` de 36px con título y conteo en `--tinta-suave`.

### Cuadro «Responder» (`.reply-box`, dentro de `.reply-slot` en la cabecera fija)
- Borde 1px `--culona`, `--radius-md`, padding `--space-4`. Encabezado `.meta`: «La colonia pide tu decisión:» (needs-human) o «La Exploradora pregunta:» (needs-info). Pregunta (`.reply-q`, máx. 8rem con scroll; mientras carga: «Leyendo la pregunta…»).
- `textarea` (etiqueta `.sr` «Responder»): `--fondo`, borde 1px `--tinta-suave`, `--radius-md`, 4.5rem–10rem, `resize: vertical`; placeholder «Tu respuesta se publica como comentario en el issue.» o «Tu respuesta vuelve a la colonia como feedback.».
- Botón «Enviar» (`.btn`, 36px). Mensajes (`.reply-msg`): confirmación «Respuesta guardada: el conductor la toma en su próxima vuelta.» en `--tinta`; error (`.err`) en `--culona`: «Escribe una respuesta antes de enviar.», «No pude enviar la respuesta.» o el `error` del servidor. Una respuesta por entrada de etapa; un error permite reintentar.

### Modo lectura (`.reader-backdrop` + `.reader`)
- Fondo atenuado `rgb(0 0 0 / .55)` a pantalla completa (`z-index: 30`), padding 2vh 2vw (0 en ≤900px). Diálogo de máx. 1100px, `--fondo`, borde 1px `--tinta-suave`, `--radius-md`.
- Cabecera `.r-head` (título `--text-titulo-2`, botones; `aria-disabled="true"` → `opacity: .45`), borde inferior `--linea`; cuerpo `.r-body` con scroll.
- Markdown (`.md`): máx. 80ch, encabezados `--text-titulo-2`, citas con borde izquierdo 3px `--tinta-suave`, código sobre `--fondo-elevado` con borde `--linea`, enlaces `--tinta` subrayados. Texto plano (`.r-plain`) máx. 100ch en mono.

### Tarjetas y paneles generales
- `--fondo-elevado`, `--radius-md`. Chips e inputs `--radius-sm`. Bordes de controles en `--tinta-suave`, nunca `--linea`.
- **Máximo dos colores de marca por componente.** Sin gradientes azul-morado, brillos «de IA» ni robots.
- **Terminal**: mapeo ANSI de tokens en `design/hormiguero/terminal-frames.json`.
