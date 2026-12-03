// El hormiguero · dirección A «Camino de hormigas».
// Datos: GET /api/jobs cada 5 s (en pausa con la pestaña oculta). Todo dato de un job entra al
// DOM como texto (textContent / createTextNode); nunca se interpreta como HTML.
"use strict";

(function () {
  const POLL_MS = 5000;
  const SVG_NS = "http://www.w3.org/2000/svg";
  // Tablas consultadas con valores de un job: sin prototipo y solo propiedades propias, para que
  // "constructor" o "__proto__" sean datos y no rompan la vista.
  const table = (o) => Object.freeze(Object.assign(Object.create(null), o));
  const lookup = (map, key) => (typeof key === "string" && Object.hasOwn(map, key) ? map[key] : undefined);
  const ICON = table({ run: "◐", ok: "✓", human: "⚑", off: "✕", retry: "↻", wait: "…" });
  const STAGES = [
    { key: "intake", role: "Exploradora", av: "Ex", tech: "intake", ant: true,
      empty: "Sin issues nuevos. La Exploradora espera la etiqueta atta." },
    { key: "spec", role: "Guía · Vigía", av: "Gu", tech: "spec", empty: "Nada que especificar." },
    { key: "build", role: "Cortadora", av: "Co", tech: "build", empty: "La Cortadora no tiene trabajo ahora." },
    { key: "gate", role: "Filtro", av: "Fi", tech: "gate", empty: "Nada por filtrar." },
    { key: "review", role: "Jardineras · Soldado", av: "Ja", tech: "review", empty: "Nada en revisión." },
    { key: "approve", role: "Reina", av: "Re", tech: "approve", empty: "Nada por aprobar." },
    { key: "closed", role: "Cerrados", av: "✓", tech: "merged · rejected", side: true, empty: "Ningún job cerrado todavía." }
  ];
  const STAGE_ROLE = table({
    "intake": "Exploradora", "needs-info": "Exploradora", "spec": "Guía", "spec-review": "Vigía",
    "build": "Cortadora", "gate": "Filtro", "review": "Jardineras", "approve": "Reina",
    "merging": "Merge", "awaiting-merge": "Tú", "needs-human": "Humano", "merged": "Mergeado",
    "rejected": "Rechazado"
  });
  const RISK = table({ low: "bajo", medium: "medio", high: "alto" });

  const $ = (id) => document.getElementById(id);
  const board = $("board");
  const drawer = $("drawer");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  let data = null;
  let lastText = "";
  let lastOk = 0;
  let timer = null;
  let openId = null;
  let opener = null;
  let artsFor = null; // "<id>|<stage_since>|<round>" whose artifacts are on screen

  // --- DOM helpers (sin HTML) ---------------------------------------------------------------

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else el.setAttribute(k, String(v));
    }
    append(el, kids);
    return el;
  }
  function append(el, kids) {
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false || kid === "") continue;
      el.appendChild(typeof kid === "string" || typeof kid === "number"
        ? document.createTextNode(String(kid)) : kid);
    }
  }
  function svg(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    return el;
  }

  // La hormiga: silueta de brand/assets/Logos/atta-marca.svg (sin el wordmark).
  function ant(label, walking) {
    const s = svg("svg", { viewBox: "0 0 120 100" });
    if (walking) s.setAttribute("class", "walking");
    if (label) { s.setAttribute("role", "img"); s.setAttribute("aria-label", label); }
    else s.setAttribute("aria-hidden", "true");
    const group = (cls, paths, extra) => {
      const g = svg("g", { class: cls });
      for (const d of paths) g.appendChild(svg("path", Object.assign({ d }, extra || {})));
      return g;
    };
    s.appendChild(group("a-leg a-legs-a", ["M56 61 L44 68 L34 85", "M68 60 L81 66 L90 82"]));
    s.appendChild(group("a-leg a-legs-b", ["M62 63 L67 74 L63 89"]));
    s.appendChild(group("a-leg", ["M88 44 L98 35 L107 40"]));
    s.appendChild(svg("path", { class: "a-leaf", d: "M90 56 C100 36 80 12 52 6 C50 26 64 46 90 56 Z" }));
    const vein = svg("g", { class: "a-vein" });
    vein.appendChild(svg("path", { d: "M87 53 C78 38 66 22 55 10", "stroke-width": "2.6" }));
    vein.appendChild(svg("path", { d: "M78 39 L87 33 M78 39 L69 39 M69 27 L77 20 M69 27 L60 27", "stroke-width": "1.8" }));
    s.appendChild(vein);
    const body = svg("g", { class: "a-body" });
    body.appendChild(svg("ellipse", { cx: "27", cy: "62", rx: "19", ry: "15" }));
    body.appendChild(svg("circle", { cx: "49.5", cy: "60", r: "4.5" }));
    body.appendChild(svg("ellipse", { cx: "62", cy: "57", rx: "11", ry: "7", transform: "rotate(-14 62 57)" }));
    body.appendChild(svg("circle", { cx: "83", cy: "51", r: "10" }));
    s.appendChild(body);
    return s;
  }

  // --- formato -------------------------------------------------------------------------------

  function dur(sec) {
    if (typeof sec !== "number" || !isFinite(sec)) return "—";
    sec = Math.round(sec);
    if (sec < 60) return sec + " s";
    const hrs = Math.floor(sec / 3600), min = Math.floor((sec % 3600) / 60), s = sec % 60;
    if (hrs >= 24) { const d = Math.floor(hrs / 24); return d + " d " + (hrs % 24) + " h"; }
    if (hrs) return hrs + " h " + min + " min";
    return min < 10 && s ? min + " min " + s + " s" : min + " min";
  }
  const money = (v) => (typeof v === "number" ? "US$ " + v.toFixed(2) : "US$ —");
  const risk = (r) => lookup(RISK, r) || "sin medir";
  const role = (lens) => (lens === "security" ? "Soldado" : "Jardinera " + lens);

  function stateLabel(j) {
    switch (j.stage) {
      case "intake": return "explorando";
      case "needs-info": return "espera información";
      case "spec": return "escribiendo spec";
      case "spec-review": return "revisando el spec";
      case "build": return j.state === "retry" ? "vuelve a la Cortadora" : "construyendo";
      case "gate": return "pasando el Filtro";
      case "review": return "en revisión";
      case "approve": return "con la Reina";
      case "merging": return "mergeando a " + branch();
      case "awaiting-merge": return "te toca mergear";
      case "needs-human": return "te necesita";
      case "merged": return "mergeado a " + branch();
      case "rejected": return "rechazado";
      default: return j.stage;
    }
  }
  const branch = () => (data && data.integration_branch) || "develop";

  function status(state, label, mini) {
    return h("span", { class: "st st-" + state + (mini ? " st-mini" : "") },
      h("span", { "aria-hidden": "true" }, lookup(ICON, state) || "·"), " " + label);
  }

  // Chips de una ronda: [quién, estado visual, palabra].
  function roundChips(j, r, isCurrent) {
    const out = [];
    if (r.gate) out.push(["Filtro", r.gate.verdict === "PASS" ? "ok" : "retry", r.gate.verdict || "?"]);
    else if (isCurrent && j.stage === "gate") out.push(["Filtro", "run", "corriendo"]);
    for (const rv of r.reviews) out.push([role(rv.lens), rv.verdict === "PASS" ? "ok" : "retry", rv.verdict || "?"]);
    if (isCurrent && j.stage === "review") out.push(["Jardineras", "run", "revisando"]);
    return out;
  }
  function chip(c) {
    const cls = c[1] === "ok" ? "chip ok" : c[1] === "run" ? "chip run" : "chip";
    return h("span", { class: cls }, (lookup(ICON, c[1]) || "·") + " " + c[0] + " · " + c[2]);
  }
  function roundText(j) {
    if (!j.round) return "R —";
    return "R " + j.round + " de " + ((data && data.max_rounds) || 3);
  }

  // --- tablero -------------------------------------------------------------------------------

  // U7: lo que el conductor dejó en status.json para este job (solo texto, vía textContent).
  function conductorNote(j, compact) {
    const n = j.conductor_note;
    if (!n || typeof n.text !== "string") return null;
    const stopped = n.kind === "stopped";
    const text = stopped
      ? "Detenido por el conductor: " + n.text + ". Para retomarlo, reinicia atta work o mueve el job."
      : "El guard negó un comando: " + n.text;
    return h("p", { class: "cnote " + (stopped ? "cnote-stop" : "cnote-guard"), role: "note",
        title: n.at ? String(n.at) : null }, compact ? (stopped ? "⏸ Detenido por el conductor" : "ⓘ El guard negó un comando") : text);
  }

  function card(j) {
    const last = j.latest;
    const chips = last ? roundChips(j, last, true) : [];
    return h("button", { class: "card", type: "button", "data-id": j.id,
        "aria-expanded": String(j.id === openId), "aria-controls": "drawer" },
      h("span", { class: "row1" },
        h("span", { class: "mono" }, "#" + (j.issue ?? "—") + (j.pr ? " · PR #" + j.pr : "")),
        h("span", { class: "meta" }, "riesgo " + risk(j.risk))),
      h("h3", null, j.title),
      status(j.state, stateLabel(j)),
      j.stall ? h("span", { class: "stall", title: j.stall.message }, "⚠ " + j.stall.message) : null,
      conductorNote(j, true),
      chips.length ? h("span", { class: "revs", "aria-label": "Ronda " + last.n }, chips.map(chip)) : null,
      h("span", { class: "foot" },
        h("span", null, roundText(j) + (j.tier ? " · " + j.tier : "")),
        h("span", { class: "mono" }, money(j.cost_usd) + " · " + dur(j.elapsed_s))));
  }

  function column(s, jobs) {
    const busy = jobs.some((j) => j.state === "run");
    const head = h("div", { class: "col-head" },
      h("div", { class: "path-row" },
        h("span", { class: "av" + (busy ? " now" : "") + (s.side ? " out" : ""), "aria-hidden": "true" }, s.av),
        h("span", { class: "dots" })));
    if (busy) {
      const holder = h("span", { class: "col-ant" });
      holder.appendChild(ant(s.role + " trabajando ahora", true));
      head.appendChild(holder);
    }
    head.appendChild(h("h2", { id: "h-" + s.key }, s.role + " ",
      h("span", { class: "count" }, String(jobs.length)),
      busy ? " " : null, busy ? status("run", "en curso", true) : null));
    head.appendChild(h("span", { class: "tech" }, s.tech));
    const body = h("div", { class: "col-body" });
    if (jobs.length) append(body, jobs.map(card));
    else {
      const empty = h("div", { class: "empty" });
      if (s.ant) empty.appendChild(ant("", false));
      empty.appendChild(h("span", null, s.empty));
      body.appendChild(empty);
    }
    return h("section", { class: "col" + (s.side ? " side" : ""), "aria-labelledby": "h-" + s.key }, head, body);
  }

  function renderBoard() {
    const focused = document.activeElement && document.activeElement.closest
      ? document.activeElement.closest(".card") : null;
    const focusId = focused ? focused.dataset.id : null;
    const scroll = board.scrollLeft;
    const cols = STAGES.map((s) => {
      let jobs = data.jobs.filter((j) => j.column === s.key);
      if (s.side) jobs = jobs.slice().sort((a, b) => String(b.ended || "").localeCompare(String(a.ended || "")));
      return column(s, jobs);
    });
    board.replaceChildren(...cols);
    board.scrollLeft = scroll;
    if (focusId) {
      const again = board.querySelector('.card[data-id="' + CSS.escape(focusId) + '"]');
      if (again) again.focus();
    }
  }

  function renderStats() {
    const st = data.stats;
    $("branch").textContent = branch();
    $("s-active").textContent = String(st.active);
    $("s-human").textContent = st.needs_human ? "+ " + st.needs_human + (st.needs_human === 1 ? " te necesita" : " te necesitan") : "";
    $("s-rate").textContent = st.merge_rate === null ? "—" : st.merge_rate + " %";
    $("s-closed").textContent = st.closed ? st.merged + " de " + st.closed + " cerrados" : "sin cerrados";
    $("s-cost").textContent = money(st.cost_usd);
    const list = [["intake", "Exploradora"], ["spec", "Guía"], ["spec-review", "Vigía"], ["build", "Cortadora"],
      ["gate", "Filtro"], ["review", "Jardineras"], ["approve", "Reina"]]
      .filter(([k]) => k in st.p50)
      .map(([k, name]) => h("li", null, h("span", { class: "meta" }, name), h("span", null, dur(st.p50[k]) + blockedNote(st.blocked, k))));
    $("s-p50").replaceChildren(...(list.length ? list : [h("li", null, h("span", { class: "meta" }, "Sin datos todavía"))]));
  }

  // S3: la espera por BLOCKED-BY va aparte; el p50 y el tiempo por etapa ya la excluyen.
  function blockedNote(map, stage) {
    const sec = map ? lookup(map, stage) : undefined;
    return typeof sec === "number" ? " · bloqueado " + dur(sec) : "";
  }

  function renderAlerts() {
    const humans = data.jobs.filter((j) => j.column === "human");
    $("alerts").replaceChildren(...humans.map((j) => h("div", { class: "alert", role: "region", "aria-label": "Necesita humano: #" + (j.issue ?? j.id) },
      status("human", stateLabel(j)),
      h("p", null, h("b", null, "#" + (j.issue ?? "—") + " " + j.title), " — " + humanReason(j)),
      prLink(j),
      h("button", { class: "btn", type: "button", "data-open": j.id }, "Ver #" + (j.issue ?? j.id)))));
  }
  function humanReason(j) {
    if (j.stage === "awaiting-merge") {
      return "La Reina aprobó el PR" + (j.pr ? " #" + j.pr : "") + " (riesgo " + risk(j.risk) +
        "): te toca revisarlo y mergearlo en " + branch() + ".";
    }
    return j.human_reason || "La colonia lo deja en tus manos.";
  }
  // S13: link to the PR a person has to merge. The spine only sends https URLs; checked again.
  function prLink(j) {
    if (j.stage !== "awaiting-merge" || typeof j.pr_url !== "string" || !/^https:\/\/[^\s"'<>]+$/.test(j.pr_url)) return null;
    return h("a", { class: "btn", href: j.pr_url, target: "_blank", rel: "noopener noreferrer" },
      "⚑ Abrir el PR" + (j.pr ? " #" + j.pr : ""));
  }

  function renderWarnings() {
    const el = $("warnings");
    if (data.warnings.length) {
      el.textContent = "Avisos: " + data.warnings.join(" · ");
      el.hidden = false;
    } else el.hidden = true;
  }

  // --- cajón ---------------------------------------------------------------------------------

  function facts(pairs) {
    const dl = h("dl", { class: "facts" });
    for (const [k, v, mono] of pairs) {
      dl.appendChild(h("dt", null, k));
      dl.appendChild(h("dd", mono ? { class: "mono" } : null, v));
    }
    return dl;
  }

  function section(title, ...kids) { return h("div", null, h("h3", null, title), ...kids); }

  function drawerContent(j) {
    const c = j.counters || {};
    // Cabecera fija (fuera de .d-body, que es lo único que hace scroll): estado, «sin avance»,
    // enlaces y el hueco del cuadro «Responder».
    const wide = h("button", { class: "btn", id: "d-wide", type: "button" }, "Ampliar");
    wide.addEventListener("click", toggleWide);
    const head = h("div", { class: "d-head" },
      h("span", { class: "meta mono" }, "issue #" + (j.issue ?? "—") + (j.pr ? " · PR #" + j.pr : "") + " · rama ",
        h("code", null, j.branch || "—")),
      h("h2", { id: "d-title" }, j.title),
      h("div", { class: "d-tools" }, status(j.state, stateLabel(j)),
        j.stall ? h("span", { class: "stall", title: j.stall.message }, "⚠ sin avance") : null,
        extLink(j.pr_url, "Abrir PR" + (j.pr ? " #" + j.pr : "")),
        extLink(issueUrl(j), "Abrir issue" + (j.issue ? " #" + j.issue : "")),
        wide),
      // Cuadro «Responder» (needs-human / needs-info): lo llena fillReplySlot.
      conductorNote(j, false),
      h("div", { class: "reply-slot", id: "reply-slot", "data-slot": "reply" }));
    const body = h("div", { class: "d-body" });
    if (j.state === "human") {
      const left = typeof c.max_total_rounds === "number" && typeof c.total_rounds === "number"
        ? Math.max(c.max_total_rounds - c.total_rounds, 0) : null;
      body.appendChild(h("div", { class: "human-box" },
        h("p", null, h("b", null, "⚑ " + humanReason(j))),
        j.stage === "awaiting-merge" ? h("p", null, prLink(j) || "Abre el PR en GitHub, revísalo y mergealo; /atta run cierra el ciclo cuando lo veas mergeado.")
          : j.pr ? h("p", null, "Revisa el PR #" + j.pr + " y decide si vuelve a la Cortadora o se cierra.") : null,
        left === null ? null : h("p", { class: "meta" }, "Tu feedback no reinicia el tope: quedan " + left + " de " + c.max_total_rounds + " rondas totales.")));
    }
    if (j.stall) body.appendChild(h("div", { class: "human-box stall-box" }, h("p", null, h("b", null, "⚠ " + j.stall.message))));
    body.appendChild(facts([
      ["Riesgo", risk(j.risk)],
      ["Etapa", j.stage, true],
      ["Ronda", roundText(j).replace(/^R /, "")],
      ["Rondas totales", (c.total_rounds ?? "—") + " de " + (c.max_total_rounds ?? "—")],
      ["Costo", money(j.cost_usd), true],
      ["Tiempo", dur(j.elapsed_s)]
    ]));
    if (j.state === "retry") body.appendChild(h("p", { class: "meta note" }, "↻ La Cortadora retoma en la ronda " + (j.round + 1) + "."));
    const stages = Object.keys(j.durations);
    if (stages.length) {
      body.appendChild(section("Tiempo por etapa",
        facts(stages.map((s) => [(lookup(STAGE_ROLE, s) || s) + " · " + s, dur(j.durations[s]) + blockedNote(j.blocked, s)]))));
    }
    if (j.rounds.length) {
      body.appendChild(section("Revisiones por ronda", h("ol", { class: "rounds" },
        j.rounds.map((r, i) => h("li", null, h("b", null, "Ronda " + r.n),
          roundChips(j, r, i === j.rounds.length - 1).map(chip))))));
    }
    if (j.models.length) {
      body.appendChild(section("Modelo por etapa",
        facts(j.models.map((m) => [lookup(STAGE_ROLE, m.stage) || String(m.stage), (m.tier ? m.tier + " · " : "") + m.model, true]))));
    }
    if (j.warnings.length) body.appendChild(h("p", { class: "meta note" }, "Avisos: " + j.warnings.join(" · ")));
    const arts = h("div", { class: "tl", id: "arts" });
    body.appendChild(section("Línea de tiempo · atta/jobs/" + j.id + "/", arts));
    return { head, body, arts };
  }

  function loadingRow(text) {
    const loader = h("span", { class: "loader" });
    loader.appendChild(ant("", !reduceMotion.matches));
    return h("p", { class: "art loading", role: "status" }, loader, h("span", { class: "meta" }, text));
  }

  // Quién escribió cada artefacto y en qué grupo de la línea de tiempo cae. Convenciones de
  // spine/next.py y spine/board.py: raíz del job y `round-N/`. Lo desconocido va a «Otros».
  const ROOT_ROLE = table({ "issue.md": ["Prep", "Issue"], "intake.md": ["Prep", "Exploradora"],
    "spec.md": ["Prep", "Guía"], "spec-review.md": ["Prep", "Vigía"], "decision.md": ["Dec", "Reina"],
    "handoff.md": ["Dec", "Reina"], "merge-checks.md": ["Dec", "Filtro"] });
  const ROUND_ROLE = table({ "build.md": "Cortadora", "build-missing.md": "Cortadora", "checks.md": "Filtro" });
  function artRole(path) {
    const m = /^(?:round-([0-9]+)\/)?([^/]+)$/.exec(path) || [];
    const round = m[1] ? Number(m[1]) : null, name = m[2] || path;
    if (/^feedback-[0-9]+\.md$/.test(name)) return { group: round ? "r" + round : "Feedback", round, who: "Tú" };
    if (round === null) {
      const hit = lookup(ROOT_ROLE, name);
      if (hit) return { group: hit[0], round, who: hit[1] };
      if (/^decision-[0-9]+\.md$/.test(name)) return { group: "Dec", round, who: "Reina" };
      return { group: "Otros", round, who: "Otros" };
    }
    const fixed = lookup(ROUND_ROLE, name);
    if (fixed) return { group: "r" + round, round, who: fixed };
    const rv = /^review-([0-9a-z][0-9a-z-]*?)(-retry)?\.md$/.exec(name);
    if (rv) return { group: "r" + round, round, who: role(rv[1]) };
    if (/^refute(-retry)?\.md$/.test(name)) return { group: "r" + round, round, who: "Refutador" };
    return { group: "Otros", round, who: "Otros" };
  }
  const GROUP_TITLE = table({ Prep: "Preparación · Exploradora, Guía, Vigía", Dec: "Decisión y cierre",
    Feedback: "Feedback", Otros: "Otros" });

  function timeline(j, files) {
    const groups = new Map();
    files.forEach((f, i) => {
      const r = artRole(f.path);
      if (!groups.has(r.group)) groups.set(r.group, { key: r.group, round: r.round, items: [] });
      groups.get(r.group).items.push({ f, i, who: r.who });
    });
    const rank = (g) => (g.key === "Prep" ? 0 : g.round ? 1 : g.key === "Dec" ? 2 : g.key === "Feedback" ? 3 : 4);
    const ordered = Array.from(groups.values()).sort((a, b) => rank(a) - rank(b) || (a.round || 0) - (b.round || 0));
    const hasRounds = ordered.some((g) => g.round);
    // Anterior/siguiente del lector siguen el orden que se ve en la línea de tiempo.
    const seq = [];
    ordered.forEach((g) => g.items.forEach((it) => { it.i = seq.length; seq.push(it.f); }));
    return ordered.map((g) => {
      const title = g.round ? "Ronda " + g.round + (g.round === j.round ? " · actual" : "") : lookup(GROUP_TITLE, g.key);
      // La ronda actual y lo que decide o pide algo a una persona van abiertos; lo viejo, plegado.
      const open = g.round ? g.round === j.round : g.key === "Prep" ? !hasRounds : true;
      const det = h("details", { class: "grp" }, h("summary", null, h("b", null, title),
        h("span", { class: "count" }, g.items.length + (g.items.length === 1 ? " archivo" : " archivos"))));
      if (open) det.open = true;
      det.appendChild(h("ul", { class: "arts" }, g.items.map((it) => artItem(j, seq, it.i, it.who))));
      return det;
    });
  }

  async function loadArtifacts(j, list) {
    list.replaceChildren(loadingRow("La hormiga trae los artefactos…"));
    try {
      const res = await fetch("/api/jobs/" + encodeURIComponent(j.id) + "/files", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const payload = await res.json();
      if (openId !== j.id) return;
      const items = timeline(j, payload.files);
      if (isActive(j)) items.push(loadingRow((lookup(STAGE_ROLE, j.stage) || String(j.stage)) + " está trabajando · " + dur(sinceSec(j))));
      list.replaceChildren(...(items.length ? items : [h("p", { class: "art meta" }, "Todavía no hay artefactos.")]));
    } catch (err) {
      if (openId === j.id) list.replaceChildren(h("p", { class: "art meta" }, "No pude leer los artefactos de este job."));
    }
  }
  const isActive = (j) => j.state === "run" && ["intake", "spec", "spec-review", "build", "gate", "review", "approve", "merging"].includes(j.stage);
  function sinceSec(j) {
    const t = Date.parse(j.stage_since || "");
    const now = Date.parse((data && data.generated) || "") || Date.now();
    return isNaN(t) ? null : Math.max((now - t) / 1000, 0);
  }

  function artItem(j, files, index, who) {
    const f = files[index];
    const btn = h("button", { class: "btn btn-sm", type: "button", "data-path": f.path }, "Ver completo");
    btn.addEventListener("click", () => openReader(j, files, index, btn));
    return h("li", { class: "art" },
      h("div", { class: "path" }, h("span", { class: "file" }, h("span", { class: "who" }, who + " · "), f.path), btn),
      f.first_line ? h("div", { class: "first" }, f.first_line) : null,
      f.summary ? h("p", { class: "sum" }, f.summary) : null);
  }

  // --- enlaces de la cabecera --------------------------------------------------------------------
  // Solo http(s) sin espacios ni comillas llega a un href; el resto no es enlace.
  const SAFE_URL = /^https?:\/\/[^\s"'<>]+$/i;
  function extLink(url, label) {
    if (typeof url !== "string" || !SAFE_URL.test(url)) return null;
    return h("a", { class: "btn", href: url, target: "_blank", rel: "noopener noreferrer" }, label);
  }
  // El issue sale de job.json (issue_url); si falta, de la URL del PR del mismo repo.
  function issueUrl(j) {
    if (typeof j.issue_url === "string") return j.issue_url;
    const m = /^(https:\/\/[^\s"'<>]+?)\/pull\/[0-9]+$/.exec(j.pr_url || "");
    return m && j.issue ? m[1] + "/issues/" + j.issue : null;
  }

  function openJob(id, trigger) {
    const j = data && data.jobs.find((x) => x.id === id);
    if (!j) return;
    openId = id;
    artsFor = null;
    if (trigger) opener = trigger;
    renderDrawer(true);
    try { history.replaceState(null, "", "#job=" + encodeURIComponent(id)); } catch (err) { /* sin historial */ }
    if (trigger) $("d-close").focus();
  }

  function renderDrawer(fresh) {
    const j = openId && data.jobs.find((x) => x.id === openId);
    if (!j) { if (!drawer.hidden) closeDrawer(); return; }
    const keepArts = !fresh && artsFor === j.id + "|" + j.stage_since + "|" + j.round ? $("arts") : null;
    const scroll = drawer.querySelector(".d-body") ? drawer.querySelector(".d-body").scrollTop : 0;
    const hadFocus = drawer.contains(document.activeElement) && document.activeElement.id === "d-close";
    // Moving the kept list out of the old drawer resets scroll and focus: the scroll of the body
    // and the focused button of the list are put back below (the <details> keep their own state).
    const artFocus = keepArts && keepArts.contains(document.activeElement) ? document.activeElement : null;
    const close = h("button", { class: "d-close", id: "d-close", type: "button", "aria-label": "Cerrar detalle" }, "✕");
    close.addEventListener("click", closeDrawer);
    const { head, body, arts } = drawerContent(j);
    if (keepArts) arts.replaceWith(keepArts);
    const typing = replyFocus();
    drawer.replaceChildren(close, head, body);
    fillReplySlot(j, typing);
    if (!fresh) body.scrollTop = scroll;
    if (artFocus) artFocus.focus({ preventScroll: true });
    drawer.hidden = false;
    $("d-handle").hidden = false;
    document.body.classList.add("drawer-open");
    applyWidth(false);
    document.documentElement.style.setProperty("--hdr", document.querySelector("header.top").offsetHeight + "px");
    board.querySelectorAll(".card").forEach((c) => c.setAttribute("aria-expanded", String(c.dataset.id === j.id)));
    if (hadFocus) close.focus();
    if (!keepArts) {
      artsFor = j.id + "|" + j.stage_since + "|" + j.round;
      loadArtifacts(j, arts);
    }
  }

  function closeDrawer() {
    drawer.hidden = true;
    $("d-handle").hidden = true;
    drawer.replaceChildren();
    openId = null;
    artsFor = null;
    document.body.classList.remove("drawer-open");
    board.querySelectorAll(".card").forEach((c) => c.setAttribute("aria-expanded", "false"));
    if (opener && document.contains(opener)) opener.focus();
    else if (opener && opener.dataset && opener.dataset.id) {
      const again = board.querySelector('.card[data-id="' + CSS.escape(opener.dataset.id) + '"]');
      if (again) again.focus();
    }
    opener = null;
    try { history.replaceState(null, "", location.pathname); } catch (err) { /* sin historial */ }
  }


  // --- conductor (S7) ------------------------------------------------------------------------------

  function renderConductor() {
    const c = data.conductor || { state: "stopped" };
    const chipEl = $("conductor-chip"), banner = $("conductor-banner");
    const live = c.state === "running" || c.state === "paused";
    chipEl.hidden = !live;
    chipEl.textContent = live ? (c.state === "paused" ? "⏸ Conductor en pausa" : "● Conductor en marcha") : "";
    chipEl.className = "chip conductor" + (c.state === "running" ? " ok" : "");
    const waiting = data.jobs.some((j) => j.stage === "awaiting-merge");
    const need = c.state === "stopped" && (data.stats.active > 0 || waiting);
    banner.hidden = !need;
    if (need) {
      banner.replaceChildren(
        h("p", null, h("b", null, "El conductor está detenido: nadie va a detectar tus merges ni tomar trabajo nuevo. Arráncalo con atta work.")),
        typeof c.last_pass_at === "string" ? h("p", { class: "meta" }, "Última vuelta: " + c.last_pass_at) : null);
    } else banner.replaceChildren();
  }

  // --- ancho del cajón (S4) ------------------------------------------------------------------------

  const DRAWER_MIN = 360, DRAWER_DEFAULT = 460, WIDE_RATIO = 0.66, WIDTH_KEY = "atta-drawer-width";
  const handle = $("d-handle");
  const maxWidth = () => Math.max(DRAWER_MIN, Math.floor(window.innerWidth * 0.85));
  const clampWidth = (w) => Math.min(Math.max(Math.round(w), DRAWER_MIN), maxWidth());
  let drawerWidth = DRAWER_DEFAULT;
  try {
    const saved = parseInt(localStorage.getItem(WIDTH_KEY), 10);
    if (isFinite(saved)) drawerWidth = saved;
  } catch (err) { /* sin almacenamiento */ }
  const wideTarget = () => clampWidth(window.innerWidth * WIDE_RATIO);
  const isWide = () => drawerWidth >= wideTarget() - 2;

  function applyWidth(save) {
    drawerWidth = clampWidth(drawerWidth);
    document.documentElement.style.setProperty("--dw", drawerWidth + "px");
    handle.setAttribute("aria-valuemin", String(DRAWER_MIN));
    handle.setAttribute("aria-valuemax", String(maxWidth()));
    handle.setAttribute("aria-valuenow", String(drawerWidth));
    handle.setAttribute("aria-valuetext", drawerWidth + " píxeles");
    const btn = $("d-wide");
    if (btn) { btn.textContent = isWide() ? "Reducir" : "Ampliar"; btn.setAttribute("aria-pressed", String(isWide())); }
    if (save) { try { localStorage.setItem(WIDTH_KEY, String(drawerWidth)); } catch (err) { /* sin almacenamiento */ } }
  }
  function toggleWide() {
    drawerWidth = isWide() ? DRAWER_DEFAULT : wideTarget();
    applyWidth(true);
  }
  let dragging = false;
  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    dragging = true;
    handle.setPointerCapture(e.pointerId);
    document.body.classList.add("resizing");
    e.preventDefault();
  });
  handle.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    drawerWidth = window.innerWidth - e.clientX;
    applyWidth(false);
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("resizing");
    applyWidth(true);
  };
  handle.addEventListener("pointerup", endDrag);
  handle.addEventListener("pointercancel", endDrag);
  handle.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 96 : 24;
    if (e.key === "ArrowLeft") drawerWidth += step;
    else if (e.key === "ArrowRight") drawerWidth -= step;
    else if (e.key === "Home") drawerWidth = DRAWER_MIN;
    else if (e.key === "End") drawerWidth = maxWidth();
    else return;
    e.preventDefault();
    applyWidth(true);
  });
  window.addEventListener("resize", () => {
    applyWidth(false);
    if (!drawer.hidden) document.documentElement.style.setProperty("--hdr", document.querySelector("header.top").offsetHeight + "px");
  });
  applyWidth(false);

  // --- Markdown seguro (S5) ------------------------------------------------------------------------
  // Todo se construye con nodos y textContent: el texto de un artefacto (issues, agentes) nunca
  // se interpreta como HTML, así que `<img onerror>` o `<script>` se ven como texto literal.

  const MD_LINE_MAX = 2000; // una línea más larga se muestra tal cual, sin formato (coste acotado)
  const MD_DEPTH_MAX = 6;
  // The code span takes the whole backtick run ((?<!`) ... (?!`)): without it an unclosed run
  // backtracks over every start and length and freezes the page on hostile text.
  const INLINE = /(?<!`)(`+)(?!`)([\s\S]*?[^`])\1(?!`)|\*\*(?=\S)([\s\S]+?)(?<=\S)\*\*|__(?=\S)([\s\S]+?)(?<=\S)__|\*(?=[^\s*])([\s\S]*?[^\s*])\*|(?<!\w)_(?=\S)([\s\S]+?)(?<=\S)_(?!\w)|\[([^\]\n]+)\]\(((?:[^()\s]|\([^()\s]*\))+)(?:\s+"[^"]*")?\)/g;

  function mdInline(parent, text, depth) {
    if (text.length > MD_LINE_MAX || depth > 3) { parent.appendChild(document.createTextNode(text)); return; }
    const re = new RegExp(INLINE.source, "g");
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      last = re.lastIndex;
      if (m[2] !== undefined) {
        const code = document.createElement("code");
        code.textContent = m[2];
        parent.appendChild(code);
      } else if (m[3] !== undefined || m[4] !== undefined) {
        const el = document.createElement("strong");
        mdInline(el, m[3] !== undefined ? m[3] : m[4], depth + 1);
        parent.appendChild(el);
      } else if (m[5] !== undefined || m[6] !== undefined) {
        const el = document.createElement("em");
        mdInline(el, m[5] !== undefined ? m[5] : m[6], depth + 1);
        parent.appendChild(el);
      } else {
        const label = m[7], url = m[8];
        if (SAFE_URL.test(url)) {
          const a = h("a", { href: url, target: "_blank", rel: "noopener noreferrer" });
          a.textContent = label;
          parent.appendChild(a);
          parent.appendChild(h("span", { class: "url" }, " (" + url + ")"));
        } else parent.appendChild(document.createTextNode(label + " (" + url + ")"));
      }
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
  }

  const MD_FENCE = /^ {0,3}(`{3,}|~{3,})/;
  const MD_HEAD = /^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$/;
  const MD_HR = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
  const MD_QUOTE = /^ {0,3}>[ \t]?(.*)$/;
  const MD_ITEM = /^( *)([-*+]|[0-9]{1,9}[.)])[ \t]+(.*)$/;
  const MD_TABLE = /^[ \t]*\|.*\|[ \t]*$/;
  const startsBlock = (line) => MD_FENCE.test(line) || MD_HEAD.test(line) || MD_HR.test(line) ||
    MD_QUOTE.test(line) || MD_ITEM.test(line) || MD_TABLE.test(line);

  function mdLines(parent, lines, depth) {
    lines.forEach((line, i) => {
      if (i) parent.appendChild(document.createElement("br"));
      mdInline(parent, line.trim(), depth);
    });
  }

  function mdList(parent, lines, depth) {
    const base = MD_ITEM.exec(lines[0])[1].length;
    const list = document.createElement(/^[0-9]/.test(MD_ITEM.exec(lines[0])[2]) ? "ol" : "ul");
    const items = [];
    for (const line of lines) {
      const m = MD_ITEM.exec(line);
      if (m && m[1].length < base + 2) items.push({ text: m[3], sub: [] });
      else if (items.length) items[items.length - 1].sub.push(line);
    }
    for (const it of items) {
      const li = document.createElement("li");
      mdInline(li, it.text.trim(), depth);
      const body = it.sub.filter((l) => l.trim());
      if (body.length) {
        const cut = Math.min(...body.map((l) => /^ */.exec(l)[0].length));
        const inner = it.sub.map((l) => l.slice(Math.min(cut, /^ */.exec(l)[0].length)));
        if (depth < MD_DEPTH_MAX) mdBlocks(li, inner, depth + 1);
        else li.appendChild(document.createTextNode(" " + body.join(" ").trim()));
      }
      list.appendChild(li);
    }
    parent.appendChild(list);
  }

  function mdBlocks(parent, lines, depth) {
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if (!line.trim()) { i++; continue; }
      if ((m = MD_FENCE.exec(line))) {
        const fence = m[1], body = [];
        i++;
        while (i < lines.length && !(new RegExp("^ {0,3}" + (fence[0] === "`" ? "`" : "~") + "{" + fence.length + ",}[ \\t]*$").test(lines[i]))) body.push(lines[i++]);
        i++;
        const pre = document.createElement("pre"), code = document.createElement("code");
        code.textContent = body.join("\n");
        pre.appendChild(code);
        parent.appendChild(pre);
      } else if ((m = MD_HEAD.exec(line))) {
        const el = document.createElement("h" + Math.min(m[1].length + 2, 6));
        mdInline(el, m[2], depth);
        parent.appendChild(el);
        i++;
      } else if (MD_HR.test(line)) {
        parent.appendChild(document.createElement("hr"));
        i++;
      } else if (MD_QUOTE.test(line)) {
        const inner = [];
        while (i < lines.length && (m = MD_QUOTE.exec(lines[i]))) { inner.push(m[1]); i++; }
        const el = document.createElement("blockquote");
        if (depth < MD_DEPTH_MAX) mdBlocks(el, inner, depth + 1);
        else el.textContent = inner.join("\n");
        parent.appendChild(el);
      } else if (MD_ITEM.test(line)) {
        const block = [];
        const head = MD_ITEM.exec(line), ordered = /^[0-9]/.test(head[2]);
        while (i < lines.length) {
          const l = lines[i];
          const it = MD_ITEM.exec(l);
          // Otro tipo de marcador al mismo nivel (- frente a 1.) abre otra lista.
          if (it && it[1].length < head[1].length + 2 && /^[0-9]/.test(it[2]) !== ordered) break;
          if (l.trim() === "") {
            const next = lines[i + 1];
            if (next !== undefined && (MD_ITEM.test(next) || /^ {2,}\S/.test(next))) { block.push(l); i++; continue; }
            break;
          }
          if (!MD_ITEM.test(l) && !/^ {2,}\S/.test(l)) break;
          block.push(l);
          i++;
        }
        mdList(parent, block, depth);
      } else if (MD_TABLE.test(line)) {
        const rows = [];
        while (i < lines.length && MD_TABLE.test(lines[i])) rows.push(lines[i++]);
        const pre = document.createElement("pre");
        pre.textContent = rows.join("\n");
        parent.appendChild(pre);
      } else {
        const para = [line];
        i++;
        while (i < lines.length && lines[i].trim() && !startsBlock(lines[i])) para.push(lines[i++]);
        const p = document.createElement("p");
        mdLines(p, para, depth);
        parent.appendChild(p);
      }
    }
  }

  function renderMarkdown(text) {
    const root = h("div", { class: "md" });
    mdBlocks(root, text.replace(/\t/g, "    ").split(/\r\n|\r|\n/), 0);
    return root;
  }

  // --- modo lectura (S5) ---------------------------------------------------------------------------

  const readerEl = $("reader");
  let reading = null; // { job, files, index, trigger, plain, token, inerted }

  function openReader(j, files, index, trigger) {
    reading = { job: j, files, index, trigger, plain: false, token: 0, inerted: [] };
    const prev = h("button", { class: "btn", type: "button", id: "r-prev" }, "← Anterior");
    const next = h("button", { class: "btn", type: "button", id: "r-next" }, "Siguiente →");
    const plain = h("button", { class: "btn", type: "button", id: "r-plain", "aria-pressed": "false" }, "Texto plano");
    const close = h("button", { class: "btn", type: "button", id: "r-close" }, "Cerrar (Esc)");
    // aria-disabled (no disabled): el foco no se pierde al llegar al primero o al último.
    prev.addEventListener("click", () => stepReader(-1));
    next.addEventListener("click", () => stepReader(1));
    plain.addEventListener("click", () => {
      reading.plain = !reading.plain;
      plain.setAttribute("aria-pressed", String(reading.plain));
      showReader();
    });
    close.addEventListener("click", closeReader);
    const panel = h("div", { class: "reader", role: "dialog", "aria-modal": "true", "aria-labelledby": "r-title", tabindex: "-1" },
      h("div", { class: "r-head" }, h("h2", { id: "r-title" }), h("span", { class: "meta", id: "r-count" }), prev, next, plain, close),
      h("div", { class: "r-body", id: "r-body", tabindex: "0" }));
    readerEl.replaceChildren(panel);
    // Todo lo demás de la página queda inerte mientras el lector está abierto.
    for (const el of Array.from(document.body.children)) {
      if (el === readerEl || el.tagName === "SCRIPT" || el.inert) continue;
      el.inert = true;
      reading.inerted.push(el);
    }
    readerEl.hidden = false;
    panel.focus();
    loadReader();
  }

  function stepReader(delta) {
    const to = reading.index + delta;
    if (to < 0 || to >= reading.files.length) return;
    reading.index = to;
    loadReader();
  }

  async function loadReader() {
    const st = reading, f = st.files[st.index], mine = ++st.token;
    st.text = null;
    $("r-title").textContent = artRole(f.path).who + " · " + f.path;
    $("r-count").textContent = (st.index + 1) + " de " + st.files.length;
    $("r-prev").setAttribute("aria-disabled", String(st.index === 0));
    $("r-next").setAttribute("aria-disabled", String(st.index === st.files.length - 1));
    $("r-body").replaceChildren(h("p", { class: "meta", role: "status" }, "Leyendo…"));
    $("r-body").scrollTop = 0;
    try {
      const res = await fetch("/api/jobs/" + encodeURIComponent(st.job.id) + "/file?path=" + encodeURIComponent(f.path), { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const text = await res.text();
      if (reading !== st || st.token !== mine) return;
      st.text = text;
    } catch (err) {
      if (reading !== st || st.token !== mine) return;
      st.text = null;
      $("r-body").replaceChildren(h("p", { class: "meta", role: "status" }, "No pude leer " + f.path + "."));
      return;
    }
    showReader();
  }

  function showReader() {
    const st = reading;
    if (st.text === null) return;
    const body = $("r-body");
    if (st.plain) {
      const pre = h("pre", { class: "r-plain" });
      pre.textContent = st.text;
      body.replaceChildren(pre);
    } else body.replaceChildren(renderMarkdown(st.text));
  }

  function closeReader() {
    const st = reading;
    reading = null;
    readerEl.hidden = true;
    readerEl.replaceChildren();
    for (const el of st.inerted) el.inert = false;
    // Vuelve al botón que abrió el lector; si el cajón se repintó, al mismo archivo o al cierre.
    let back = st.trigger && document.contains(st.trigger) ? st.trigger : null;
    if (!back) {
      const path = st.trigger && st.trigger.dataset.path;
      back = (path && Array.from(document.querySelectorAll("#arts [data-path]")).find((b) => b.dataset.path === path)) || $("d-close");
    }
    if (back) back.focus();
  }

  function readerKey(e) {
    if (e.key === "Escape") { e.preventDefault(); closeReader(); return; }
    if (e.key !== "Tab") return;
    const items = Array.from(readerEl.querySelectorAll("button, [href], [tabindex]:not([tabindex='-1'])"))
      .filter((el) => !el.hidden && el.offsetParent !== null);
    if (!items.length) return;
    const first = items[0], lastEl = items[items.length - 1], now = document.activeElement;
    if (e.shiftKey && (now === first || !readerEl.contains(now) || now.classList.contains("reader"))) { e.preventDefault(); lastEl.focus(); }
    else if (!e.shiftKey && now === lastEl) { e.preventDefault(); first.focus(); }
  }

  // --- responder a la colonia (S1, S3) -------------------------------------------------------------
  // Única escritura del hormiguero: POST /api/jobs/<id>/reply con el token de la página (meta
  // atta-token) y Content-Type application/json. El cuadro vive entre repintados (el sondeo de
  // 5 s reconstruye el cajón): se conserva el mismo elemento, su texto, el foco y la selección.

  let reply = null; // { jid, key, el, ta, btn, msg, sent, done }
  const replyKey = (j) => j.id + "|" + j.stage + "|" + j.stage_since;
  const pageToken = () => {
    const m = document.querySelector('meta[name="atta-token"]');
    return (m && m.getAttribute("content")) || "";
  };

  function replyFocus() {
    if (!reply || !reply.ta || document.activeElement !== reply.ta) return null;
    return { start: reply.ta.selectionStart, end: reply.ta.selectionEnd, scroll: reply.ta.scrollTop };
  }

  const REPLY_SHOWN_MS = 60000;
  function fillReplySlot(j, typing) {
    const slot = $("reply-slot");
    if (!slot) return;
    const waiting = j.stage === "needs-human" || j.stage === "needs-info";
    if (reply && reply.jid !== j.id) reply = null;
    // Ya enviada la respuesta, la confirmación se queda un minuto aunque el job cambie de etapa;
    // después el cuadro desaparece (la respuesta queda en la línea de tiempo como feedback-<k>.md).
    const recent = reply && reply.done && Date.now() - (reply.doneAt || 0) < REPLY_SHOWN_MS;
    if (!waiting && !recent) { reply = null; return; }
    if (waiting && (!reply || reply.key !== replyKey(j))) reply = newReply(j);
    slot.appendChild(reply.el);
    if (typing && reply.ta) {
      reply.ta.focus({ preventScroll: true });
      reply.ta.setSelectionRange(typing.start, typing.end);
      reply.ta.scrollTop = typing.scroll;
    }
  }

  // Primeras líneas de un texto, acotadas: lo que se muestra de un artefacto como «la pregunta».
  const clip = (text, max) => (text.length > max ? text.slice(0, max).trimEnd() + "…" : text);
  function questionsOf(md) {
    const lines = String(md || "").split(/\r\n|\r|\n/);
    const at = lines.findIndex((l) => /^##\s+questions\s*$/i.test(l.trim()));
    if (at < 0) return null;
    const out = [];
    for (const l of lines.slice(at + 1)) { if (/^#/.test(l)) break; out.push(l); }
    const text = out.join("\n").trim();
    return text ? clip(text, 1500) : null;
  }
  function humanQuestion(j, files) {
    const by = (name) => files.find((f) => f.path === name);
    const say = (f) => f && (f.summary || f.first_line);
    const decision = by("decision.md");
    if (decision && /ESCALATE/.test(decision.first_line || "") && say(decision)) return say(decision);
    const timeout = files.find((f) => /^[^/]*timeout[^/]*\.md$/.test(f.path));
    if (timeout && say(timeout)) return say(timeout);
    const builds = files.filter((f) => /^round-[0-9]+\/build\.md$/.test(f.path) && /BLOCKED/.test(f.first_line || ""));
    const blocked = builds[builds.length - 1];
    if (blocked && say(blocked)) return say(blocked);
    return j.human_reason || "La colonia lo deja en tus manos: dime cómo seguir.";
  }
  async function loadQuestion(j, box) {
    const base = "/api/jobs/" + encodeURIComponent(j.id);
    let text = null;
    try {
      if (j.stage === "needs-info") {
        const res = await fetch(base + "/file?path=intake.md", { cache: "no-store" });
        if (res.ok) text = questionsOf(await res.text());
        text = text || "La Exploradora necesita más información del issue; mira intake.md.";
      } else {
        const res = await fetch(base + "/files", { cache: "no-store" });
        text = clip(humanQuestion(j, res.ok ? (await res.json()).files : []), 1500);
      }
    } catch (err) {
      text = j.human_reason || "La colonia espera tu respuesta.";
    }
    box.textContent = text;
  }

  function newReply(j) {
    const info = j.stage === "needs-info";
    const state = { jid: j.id, key: replyKey(j), stage: j.stage, sent: false, done: null };
    const lead = h("p", { class: "meta" }, info ? "La Exploradora pregunta:" : "La colonia pide tu decisión:");
    const question = h("p", { class: "reply-q", id: "reply-q" }, "Leyendo la pregunta…");
    const ta = h("textarea", { id: "reply-text", rows: 3, maxlength: 20000, "aria-describedby": "reply-q",
      "aria-label": "Responder", placeholder: info ? "Tu respuesta se publica como comentario en el issue." : "Tu respuesta vuelve a la colonia como feedback." });
    const btn = h("button", { class: "btn", type: "button", id: "reply-send" }, "Enviar");
    const msg = h("p", { class: "reply-msg", id: "reply-msg", role: "status" });
    const row = h("div", { class: "reply-row" }, btn, msg);
    const el = h("div", { class: "reply-box" }, lead, question, h("label", { class: "sr", for: "reply-text" }, "Responder"), ta, row);
    Object.assign(state, { el, ta, btn, msg });
    btn.addEventListener("click", () => sendReply(j.id, j.stage, j.issue, state));
    loadQuestion(j, question);
    return state;
  }

  async function sendReply(jid, stage, issue, st) {
    if (st.sent || st.done) return;
    const text = st.ta.value;
    if (!text.trim()) { st.msg.textContent = "Escribe una respuesta antes de enviar."; st.msg.className = "reply-msg err"; return; }
    st.sent = true; // una sola respuesta por entrada de etapa
    st.btn.disabled = true;
    st.msg.className = "reply-msg";
    st.msg.textContent = "Enviando…";
    let ok = false, text2 = "No pude enviar la respuesta.";
    try {
      const res = await fetch("/api/jobs/" + encodeURIComponent(jid) + "/reply", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-Atta-Token": pageToken() },
        body: JSON.stringify({ text })
      });
      let payload = null;
      try { payload = await res.json(); } catch (err) { payload = null; }
      if (res.ok && payload && payload.ok) {
        ok = true;
        text2 = stage === "needs-info"
          ? "Comentario publicado en el issue #" + (payload.issue ?? issue ?? "—") + "." + (typeof payload.note === "string" ? " " + payload.note : "")
          : "Respuesta guardada: el conductor la toma en su próxima vuelta.";
      } else if (payload && typeof payload.error === "string") text2 = payload.error;
    } catch (err) { text2 = "No pude conectar con el hormiguero."; }
    st.msg.textContent = text2;
    if (ok) {
      st.done = text2;
      st.doneAt = Date.now();
      st.ta.disabled = true;
      st.msg.className = "reply-msg ok";
      $("announce").textContent = text2;
    } else {
      st.sent = false; // un error se puede reintentar; el texto sigue ahí
      st.btn.disabled = false;
      st.msg.className = "reply-msg err";
    }
  }

  // --- datos ---------------------------------------------------------------------------------

  function render() {
    renderStats();
    renderConductor();
    renderAlerts();
    renderBoard();
    renderWarnings();
    if (openId) renderDrawer(false);
  }

  async function poll() {
    try {
      const res = await fetch("/api/jobs", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const text = await res.text();
      lastOk = Date.now();
      if (text !== lastText) {
        const first = !data;
        lastText = text;
        data = JSON.parse(text);
        render();
        if (first) {
          $("announce").textContent = data.jobs.length + " jobs en el hormiguero.";
          const m = /^#job=([0-9a-z-]+)$/.exec(location.hash);
          if (m) openJob(m[1], null);
        }
      }
    } catch (err) {
      $("announce").textContent = "No pude leer los jobs. Reintento en 5 s.";
    }
    tick();
  }

  function tick() {
    const live = $("live");
    if (document.hidden) { live.textContent = "En pausa con la pestaña oculta"; return; }
    if (!lastOk) { live.textContent = "Buscando jobs…"; return; }
    const ago = Math.max(Math.round((Date.now() - lastOk) / 1000), 0);
    live.textContent = "Actualizado hace " + ago + " s · cada 5 s";
  }

  function start() {
    stop();
    poll();
    timer = setInterval(poll, POLL_MS);
  }
  function stop() { if (timer) { clearInterval(timer); timer = null; } }

  // --- eventos -------------------------------------------------------------------------------

  board.addEventListener("click", (e) => {
    const c = e.target.closest(".card");
    if (c) openJob(c.dataset.id, c);
  });
  $("alerts").addEventListener("click", (e) => {
    const b = e.target.closest("[data-open]");
    if (b) openJob(b.dataset.open, b);
  });
  document.addEventListener("keydown", (e) => {
    if (reading) { readerKey(e); return; }
    if (e.key === "Escape" && !drawer.hidden) closeDrawer();
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) { stop(); tick(); } else start(); });
  setInterval(tick, 1000);

  const themeBtn = $("theme");
  function setTheme(dark) {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    themeBtn.setAttribute("aria-pressed", String(dark));
  }
  let stored = null;
  try { stored = localStorage.getItem("atta-theme"); } catch (err) { stored = null; }
  setTheme(stored === "dark");
  themeBtn.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    setTheme(dark);
    try { localStorage.setItem("atta-theme", dark ? "dark" : "light"); } catch (err) { /* sin almacenamiento */ }
  });

  if (!document.hidden) start(); else tick();
})();
