// El hormiguero · dos vistas que comparten datos, selección, detalle, «Responder» y lector:
// «Mesa» (lista densa agrupada + detalle fijo) y «Camino» (7 carriles por etapa + riel de atención).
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
  const ICON = table({ run: "◐", ok: "✓", human: "⚑", off: "✕", retry: "↻", wait: "…", stop: "■" });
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
  // Etapa de la que viene un job a los carriles: para los que esperan a una persona (needs-human) el
  // spine manda `from_stage`, la etapa que lo escaló.
  const LANE_OF = table({ "intake": "intake", "needs-info": "intake", "spec": "spec", "spec-review": "spec",
    "build": "build", "gate": "gate", "review": "review", "approve": "approve", "merging": "approve" });
  const RISK = table({ low: "bajo", medium: "medio", high: "alto" });
  const VIEW_KEY = "atta-view", RAIL_KEY = "atta-rail";

  const $ = (id) => document.getElementById(id);
  const shell = $("board");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const wide = window.matchMedia("(min-width: 1100px)");   // detalle fijo / dos pantallas
  const tall = window.matchMedia("(min-width: 901px)");    // paneles con scroll propio / página que baja

  let data = null;
  let lastText = "";
  let lastOk = 0;
  let online = true;       // el último /api/jobs respondió bien
  let timer = null;
  let view = "mesa";
  let selId = null;        // job seleccionado: lo comparten las dos vistas
  let detailOpen = false;  // el detalle está a la vista (en Mesa ancha siempre lo está)
  let openerFid = null;    // data-fid del control que abrió el detalle, para devolver el foco
  let filter = "all";      // filtro de etapa de Mesa
  let closedOpen = false;  // grupo «Cerrados» de Mesa desplegado
  let railOpen = true;
  let allJobs = [];        // modo máquina: todos los jobs; data.jobs es lo que deja pasar el filtro de proyecto
  let projFilter = "";     // modo máquina: "" (Todos) o el nombre de un proyecto; «all» es un nombre válido
  let authFilter = "";     // filtro «Persona»: "" (Todas) o un login en minúsculas (GitHub no distingue mayúsculas)
  const AUTHOR_KEY = "atta-author-v1";
  const PROJECT_KEY = "atta-project-v2";  // la clave anterior guardaba «all» para Todos: se descarta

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
      case "needs-info": return "te pregunta";
      case "spec": return "escribiendo spec";
      case "spec-review": return "revisando el spec";
      case "build": return j.state === "retry" ? "vuelve a la Cortadora" : "construyendo";
      case "gate": return "pasando el Filtro";
      case "review": return "en revisión";
      case "approve": return "con la Reina";
      case "merging": return "mergeando a " + branch(j);
      case "awaiting-merge": return "te toca mergear";
      case "needs-human": return "te necesita";
      case "merged": return "mergeado a " + branch(j);
      case "rejected": return "rechazado";
      default: return j.stage;
    }
  }
  // Rama de integración y rondas máximas: las del proyecto del job en modo máquina; las del payload si no.
  const pinfo = (j) => (j && machine() ? data.projects.find((p) => p.name === j.project) : null) || data;
  const branch = (j) => (pinfo(j) && pinfo(j).integration_branch) || "develop";
  function headerBranch() {
    if (!machine()) return branch();
    const shown = projFilter ? data.projects.filter((p) => p.name === projFilter) : data.projects.filter((p) => p.ok);
    const names = [...new Set(shown.map((p) => p.integration_branch || "develop"))];
    return names.length === 1 ? names[0] : "la rama de cada proyecto";
  }

  // Modo máquina (`atta-board --machine`): el payload trae `projects` y cada job su `project`. El id
  // de un job pasa a ser «proyecto/id» (dos proyectos pueden tener el mismo id); `jid` es el original.
  const machine = () => !!(data && Array.isArray(data.projects));
  // URL de la API de un job: en modo máquina lleva siempre ?project=<nombre>.
  function jobUrl(id, tail, params) {
    let name = null, jid = id;
    if (machine()) { const k = String(id).indexOf("/"); name = String(id).slice(0, k); jid = String(id).slice(k + 1); }
    const q = (name === null ? [] : ["project=" + encodeURIComponent(name)]).concat(params || []);
    return "/api/jobs/" + encodeURIComponent(jid) + (tail || "") + (q.length ? "?" + q.join("&") : "");
  }
  // La etiqueta del proyecto de un job (solo en modo máquina).
  const projChip = (j) => (typeof j.project === "string" ? h("span", { class: "chip proj", title: "Proyecto " + j.project }, j.project) : null);
  // Persona (D3): quién pidió el ticket. Los logins se comparan sin distinguir mayúsculas.
  const authorKey = (j) => (typeof j.author === "string" ? j.author.toLowerCase() : "");
  // «@login» de un job: texto (nunca HTML); un bot lleva su marca en el título.
  const authorChip = (j) => (j.author ? h("span", { class: "chip who", title: (j.author_is_bot ? "Bot: " : "Pidió ") + j.author }, "@" + j.author) : null);
  function authorList() {
    const seen = new Map();
    for (const j of allJobs) if (authorKey(j) && !seen.has(authorKey(j))) seen.set(authorKey(j), j.author);
    return [...seen].sort((a, b) => a[0].localeCompare(b[0])).map(([key, login]) => ({ key, login }));
  }
  function applyProject() {
    if (machine() && projFilter && !data.projects.some((p) => p.name === projFilter)) projFilter = "";
    // Un login que ya no está entre los jobs vuelve a «Todas» (sin borrar lo recordado: puede volver).
    const names = authorList();
    const who = names.length >= 2 && names.some((a) => a.key === authFilter) ? authFilter : "";
    data.jobs = allJobs.filter((j) => (!machine() || !projFilter || j.project === projFilter) && (!who || authorKey(j) === who));
    data.author = who;
  }
  // Con un filtro de persona las cifras salen de sus jobs (el servidor no las separa por persona).
  function authorStats(jobs) {
    const merged = jobs.filter((j) => j.stage === "merged").length;
    const closed = jobs.filter((j) => j.stage === "merged" || j.stage === "rejected").length;
    const human = jobs.filter((j) => j.stage === "needs-human" || j.stage === "awaiting-merge" ||
      (j.stage !== "merged" && j.stage !== "rejected" && !!j.conductor_note && j.conductor_note.kind === "stopped")).length;
    const costs = jobs.filter((j) => typeof j.cost_usd === "number").map((j) => j.cost_usd);
    const median = (xs) => { const v = xs.slice().sort((a, b) => a - b), m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; };
    const pick = (field) => {
      const out = {};
      for (const k of ["intake", "spec", "spec-review", "build", "gate", "review", "approve", "merging"]) {
        const xs = jobs.filter((j) => j[field] && typeof j[field][k] === "number").map((j) => j[field][k]);
        if (xs.length) out[k] = median(xs);
      }
      return out;
    };
    return { active: jobs.length - closed - human, needs_human: human, merged, closed,
      merge_rate: closed ? Math.round(100 * merged / closed) : null,
      cost_usd: costs.length ? costs.reduce((a, b) => a + b, 0) : null, p50: pick("durations"), blocked: pick("blocked") };
  }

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
    return "R " + j.round + " de " + ((pinfo(j) && pinfo(j).max_rounds) || 3);
  }


  // --- clasificación: qué te necesita, en qué carril cae ----------------------------------------

  const isClosed = (j) => j.column === "closed";
  const isStopped = (j) => !isClosed(j) && !!j.conductor_note && j.conductor_note.kind === "stopped" &&
    typeof j.conductor_note.text === "string";
  // 0 te necesita · 1 te pregunta · 2 detenido por el conductor · 3 te toca mergear · -1 sigue solo.
  function attnRank(j) {
    if (isClosed(j)) return -1;
    if (j.stage === "needs-human") return 0;
    if (j.stage === "needs-info") return 1;
    if (isStopped(j)) return 2;
    if (j.stage === "awaiting-merge") return 3;
    return -1;
  }
  const needsYou = (j) => attnRank(j) >= 0;
  function laneOf(j) {
    if (j.column !== "human") return j.column;
    if (j.stage === "awaiting-merge") return "approve";
    return lookup(LANE_OF, j.from_stage) || (j.round ? "build" : "spec");
  }
  const byIssue = (a, b) => (a.issue ?? 0) - (b.issue ?? 0) || String(a.id).localeCompare(String(b.id));
  const byAttention = (a, b) => attnRank(a) - attnRank(b) || byIssue(a, b);
  const byEnded = (a, b) => String(b.ended || "").localeCompare(String(a.ended || "")) || byIssue(a, b);
  const stageIdx = (j) => STAGES.findIndex((st) => st.key === laneOf(j));
  const byRoad = (a, b) => (b.stall ? 1 : 0) - (a.stall ? 1 : 0) || stageIdx(a) - stageIdx(b) || byIssue(a, b);
  const jobById = (id) => (data && id ? data.jobs.find((x) => x.id === id) : undefined) || null;
  const stageName = (j) => lookup(STAGE_ROLE, j.stage) || String(j.stage);
  const clip = (text, max) => (text.length > max ? text.slice(0, max).trimEnd() + "…" : text);

  // --- piezas compartidas por las dos vistas -------------------------------------------------------

  // La insignia de estado: «te pregunta» y «detenido» también son de persona, no «espera».
  function badge(j, mini) {
    if (isStopped(j)) return status("stop", "detenido", mini);
    return status(j.stage === "needs-info" ? "human" : j.state, stateLabel(j), mini);
  }
  const issueTag = (j) => "#" + (j.issue ?? "—") + (j.pr ? " · PR #" + j.pr : "");
  function metaLine(j, withStage) {
    const parts = [issueTag(j)];
    if (withStage) parts.push(stageName(j));
    if (j.round) parts.push(roundText(j));
    parts.push(money(j.cost_usd), dur(j.elapsed_s));
    return parts.join(" · ");
  }
  const stallChip = (j) => (j.stall ? h("span", { class: "stall", title: j.stall.message }, "⚠ sin avance") : null);

  // Un borrador es lo escrito en «Responder» que aún no se envió (sigue ahí aunque no haya red).
  const replies = new Map(); // id del job -> estado del cuadro «Responder»
  const hasDraft = (j) => {
    const r = replies.get(j.id);
    return !!(r && !r.done && r.ta && r.ta.value.trim());
  };
  const draftChip = (j) => (hasDraft(j) ? h("span", { class: "chip" }, "borrador") : null);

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

  // C3: un job que espera a otro (BLOCKED-BY o archivos compartidos) dice por qué y a quién (solo texto).
  function waitingNote(j, compact) {
    const w = j.waiting;
    if (!w || typeof w.reason !== "string" || !w.reason) return null;
    return h("p", { class: "cnote cnote-wait", role: "note" }, compact ? "⏳ " + clip(w.reason, 90) : "Espera: " + w.reason);
  }

  function humanReason(j) {
    if (j.stage === "awaiting-merge") {
      return "La Reina aprobó el PR" + (j.pr ? " #" + j.pr : "") + " (riesgo " + risk(j.risk) +
        "): te toca revisarlo y mergearlo en " + branch(j) + ".";
    }
    if (j.stage === "needs-info") return "La Exploradora necesita más información del issue.";
    return (j.human && j.human.title) || j.human_reason || "La colonia lo deja en tus manos.";
  }
  // S13: link to the PR a person has to merge. The spine only sends https URLs; checked again.
  function prLink(j) {
    if (j.stage !== "awaiting-merge" || typeof j.pr_url !== "string" || !/^https:\/\/[^\s"'<>]+$/.test(j.pr_url)) return null;
    return h("a", { class: "btn btn-main", href: j.pr_url, target: "_blank", rel: "noopener noreferrer" },
      "⚑ Abrir el PR" + (j.pr ? " #" + j.pr : ""));
  }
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

  // --- Mesa: lista agrupada + filtros por etapa -----------------------------------------------------

  function row(j) {
    const sel = j.id === selId;
    const why = needsYou(j) && !isStopped(j) ? clip(humanReason(j), 140) : null;
    return h("button", { class: "row" + (sel ? " sel" : ""), type: "button", "data-id": j.id, "data-fid": "row-" + j.id,
        "aria-current": sel ? "true" : null, "aria-controls": "detail" },
      h("span", { class: "r-t" }, j.title),
      h("span", { class: "r-m" }, projChip(j), authorChip(j), badge(j, true), stallChip(j), draftChip(j), h("span", null, metaLine(j, true))),
      why ? h("span", { class: "r-why" }, why) : null,
      waitingNote(j, true),
      conductorNote(j, true));
  }
  function group(title, jobs, alert) {
    return [h("h3", { class: "grp-h" }, title + " ", h("span", { class: "chip" + (alert && jobs.length ? " warn" : "") }, String(jobs.length))),
      jobs.map(row)];
  }
  function closedGroup(jobs) {
    const btn = h("button", { class: "grp-t", type: "button", "data-act": "closed-toggle", "data-fid": "closed-t",
        "aria-expanded": String(closedOpen), "aria-controls": "closed-rows" },
      h("span", { "aria-hidden": "true" }, closedOpen ? "▾ " : "▸ "), "Cerrados ", h("span", { class: "chip" }, String(jobs.length)));
    const rows = h("div", { id: "closed-rows" }, closedOpen ? jobs.map(row) : null);
    if (!closedOpen) rows.hidden = true;
    return [h("h3", { class: "grp-h" }, btn), rows];
  }

  function renderMesa() {
    const jobs = data.jobs;
    const att = jobs.filter(needsYou).sort(byAttention);
    const road = jobs.filter((j) => !needsYou(j) && !isClosed(j)).sort(byRoad);
    const closed = jobs.filter((j) => !needsYou(j) && isClosed(j)).sort(byEnded);
    const count = (name) => jobs.filter((j) => laneOf(j) === name).length;
    const chips = [];
    const fb = (name, label, n, cls) => chips.push(h("button", { class: "btn " + (cls || ""), type: "button", "data-act": "filter",
        "data-filter": name, "data-fid": "f-" + name, "aria-pressed": String(filter === name) }, label + " ", h("span", { class: "n" }, String(n))));
    fb("all", "Todos", jobs.length);
    fb("needs", "Te necesitan", att.length, "need-f");
    chips.push(h("span", { class: "sep", "aria-hidden": "true" }));
    STAGES.forEach((st) => fb(st.key, st.role, count(st.key)));
    $("stagebar").replaceChildren(...chips);

    let out;
    if (!jobs.length) out = [h("p", { class: "empty-l" }, "Aún no hay jobs. Etiqueta un issue con atta y la Exploradora lo recoge.")];
    else if (filter === "all") out = [group("Te necesitan", att, true), group("En el camino", road), closedGroup(closed)];
    else if (filter === "needs") {
      out = att.length ? [group("Te necesitan", att, true)] : [h("p", { class: "empty-l" }, "Nada te espera. La colonia sigue sola.")];
    } else {
      const st = STAGES.find((x) => x.key === filter) || STAGES[0];
      const js = jobs.filter((j) => laneOf(j) === st.key).sort(st.side ? byEnded : (a, b) => byAttention(a, b) || byRoad(a, b));
      out = js.length ? [group(st.role, js)] : [h("p", { class: "empty-l" }, st.empty)];
    }
    $("list-in").replaceChildren(...out.flat(2));
  }

  // --- Camino: riel de atención + 7 carriles -----------------------------------------------------------

  function card(j) {
    const sel = j.id === selId;
    return h("button", { class: "card" + (sel ? " sel" : ""), type: "button", "data-id": j.id, "data-fid": "card-" + j.id,
        "aria-current": sel ? "true" : null, "aria-controls": "detail" },
      h("span", { class: "c-title" }, j.title),
      h("span", { class: "c-meta" }, metaLine(j, false)),
      h("span", { class: "c-state" }, projChip(j), authorChip(j), badge(j, true), stallChip(j), draftChip(j)),
      waitingNote(j, true),
      conductorNote(j, true));
  }

  function lane(st, jobs) {
    const busy = jobs.some((j) => j.state === "run" && !needsYou(j));
    const av = h("span", { class: "av" + (busy ? " now" : "") + (st.side ? " out" : ""), "aria-hidden": "true" }, st.av);
    const name = h("div", { class: "lane-n" },
      h("h3", { id: "h-" + st.key }, st.role),
      h("span", { class: "meta" }, jobs.length + (jobs.length === 1 ? " job" : " jobs") + (busy ? " · " : ""), busy ? status("run", "en curso", true) : null),
      h("span", { class: "tech" }, st.tech));
    const head = h("div", { class: "lane-h" }, av, name);
    if (busy) {
      const holder = h("span", { class: "col-ant" });
      holder.appendChild(ant(st.role + " trabajando ahora", !reduceMotion.matches));
      head.appendChild(holder);
    }
    const body = h("div", { class: "lane-c" });
    if (jobs.length) append(body, jobs.map(card));
    else {
      const empty = h("div", { class: "empty" });
      if (st.ant) empty.appendChild(ant("", false));
      empty.appendChild(h("span", null, st.empty));
      body.appendChild(empty);
    }
    return h("section", { class: "lane" + (st.side ? " side" : ""), "aria-labelledby": "h-" + st.key }, head, body);
  }

  function railItem(j) {
    const acts = [];
    if (j.stage === "needs-human" || j.stage === "needs-info") {
      acts.push(h("button", { class: "btn btn-main", type: "button", "data-act": "reply", "data-id": j.id, "data-fid": "rr-" + j.id }, "Responder"));
    }
    const pr = prLink(j);
    if (pr) acts.push(pr);
    acts.push(h("button", { class: "btn" + (isStopped(j) ? " btn-main" : ""), type: "button", "data-act": "read", "data-id": j.id, "data-fid": "rl-" + j.id }, "Leer"));
    return h("li", { class: "ri" },
      h("div", { class: "ri-top" }, badge(j, true), draftChip(j), h("span", { class: "meta mono" }, issueTag(j))),
      h("strong", { class: "ri-title" }, j.title),
      isStopped(j) ? conductorNote(j, true) : h("span", { class: "meta" }, clip(humanReason(j), 140)),
      h("div", { class: "ri-acts" }, acts));
  }

  function renderRail(att) {
    const open = railOpen, n = att.length;
    $("v-camino").dataset.rail = open ? "open" : "closed";
    const toggle = h("button", { class: "btn", type: "button", id: "rail-t", "data-act": "rail", "data-fid": "rail-t",
        "aria-expanded": String(open), "aria-controls": open ? "rail-list" : "rail-mini",
        "aria-label": open ? "Plegar lo que te necesita" : "Mostrar lo que te necesita (" + n + ")" },
      open ? "Plegar" : h("span", null, h("span", { "aria-hidden": "true" }, "⚑ "), String(n)));
    if (open) {
      $("rail").replaceChildren(
        h("div", { class: "rail-h" }, h("h2", { id: "rail-h" }, "Te necesitan ", h("span", { class: "chip" + (n ? " warn" : "") }, String(n))), toggle),
        h("ul", { id: "rail-list", "aria-labelledby": "rail-h" },
          n ? att.map(railItem) : [h("li", { class: "empty-l" }, "Nada te espera. La colonia sigue sola.")]));
    } else {
      $("rail").replaceChildren(
        h("div", { class: "rail-h" }, toggle),
        h("ul", { class: "mini", id: "rail-mini", "aria-label": "Jobs que te necesitan" },
          att.map((j) => h("li", null, h("button", { class: "btn", type: "button", "data-act": "mini", "data-id": j.id, "data-fid": "mg-" + j.id,
              "aria-label": (j.project ? j.project + " " : "") + (j.author ? "@" + j.author + " " : "") + "#" + (j.issue ?? j.jid) + " " + j.title + ": " + stateLabel(j) }, "#" + (j.issue ?? "—"))))));
    }
  }

  function renderCamino() {
    renderRail(data.jobs.filter(needsYou).sort(byAttention));
    const lanes = STAGES.map((st) => {
      const js = data.jobs.filter((j) => laneOf(j) === st.key)
        .sort(st.side ? byEnded : (a, b) => byAttention(a, b) || byRoad(a, b));
      return lane(st, js);
    });
    $("lanes-in").replaceChildren(...lanes);
  }

  // Repinta la vista activa conservando scroll y foco (el sondeo lo hace cada 5 s).
  function renderView() {
    const ids = view === "mesa" ? ["list"] : ["lanes", "rail-list"];
    const ae = document.activeElement;
    const fid = ae && ae !== document.body && $("v-" + view).contains(ae) ? ae.getAttribute("data-fid") : null;
    const keep = ids.map((id) => [id, $(id) ? [$(id).scrollTop, $(id).scrollLeft] : null]);
    if (view === "mesa") renderMesa(); else renderCamino();
    for (const [id, pos] of keep) if (pos && $(id)) { $(id).scrollTop = pos[0]; $(id).scrollLeft = pos[1]; }
    if (fid) {
      const again = $("v-" + view).querySelector('[data-fid="' + CSS.escape(fid) + '"]');
      if (again) again.focus({ preventScroll: true });
    }
  }

  // --- detalle compartido (Mesa lo tiene fijo; Camino lo abre al elegir una tarjeta) --------------

  function facts(pairs) {
    const dl = h("dl", { class: "facts" });
    for (const [k, v, mono] of pairs) {
      dl.appendChild(h("dt", null, k));
      dl.appendChild(h("dd", mono ? { class: "mono" } : null, v));
    }
    return dl;
  }
  // Franja «Datos»: pares etiqueta/valor que envuelven de a par.
  function factsStrip(pairs) {
    const dl = h("dl", { class: "facts-strip", "aria-label": "Datos" });
    for (const [k, v, mono] of pairs) dl.appendChild(h("div", null, h("dt", null, k), h("dd", mono ? { class: "mono" } : null, v)));
    return dl;
  }
  function section(title, ...kids) { return h("div", { class: "sec" }, h("h3", null, title), ...kids); }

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

  // Los artefactos del job agrupados por etapa/ronda y en el orden en que se ven: ese mismo
  // orden (seq) es el de Anterior/Siguiente del lector.
  function orderFiles(files) {
    const groups = new Map();
    for (const f of files) {
      const r = artRole(f.path);
      if (!groups.has(r.group)) groups.set(r.group, { id: r.group, round: r.round, items: [] });
      groups.get(r.group).items.push({ f, who: r.who, i: 0 });
    }
    const rank = (g) => (g.id === "Prep" ? 0 : g.round ? 1 : g.id === "Dec" ? 2 : g.id === "Feedback" ? 3 : 4);
    const ordered = Array.from(groups.values()).sort((a, b) => rank(a) - rank(b) || (a.round || 0) - (b.round || 0));
    const seq = [];
    ordered.forEach((g) => g.items.forEach((it) => { it.i = seq.length; seq.push(it.f); }));
    return { groups: ordered, seq };
  }

  const filesCache = new Map(); // id del job -> { tag, promise }
  const filesTag = (j) => j.id + "|" + j.stage + "|" + j.stage_since + "|" + j.round;
  function getFiles(j) {
    const tag = filesTag(j), hit = filesCache.get(j.id);
    if (hit && hit.tag === tag) return hit.promise;
    const promise = fetch(jobUrl(j.id, "/files"), { cache: "no-store" })
      .then((res) => { if (!res.ok) throw new Error(String(res.status)); return res.json(); })
      .then((payload) => orderFiles(Array.isArray(payload.files) ? payload.files : []));
    const entry = { tag, promise };
    filesCache.set(j.id, entry);
    promise.catch(() => { if (filesCache.get(j.id) === entry) filesCache.delete(j.id); });
    return promise;
  }

  function artItem(it, onPick) {
    const btn = h("button", { class: "btn btn-sm", type: "button", "data-path": it.f.path, "data-fid": "art-" + it.f.path }, "Ver completo");
    btn.addEventListener("click", () => onPick(it.i, btn));
    return h("li", { class: "art" },
      h("div", { class: "path" }, h("span", { class: "file" }, h("span", { class: "who" }, it.who + " · "), it.f.path), btn),
      it.f.first_line ? h("div", { class: "first" }, it.f.first_line) : null,
      it.f.summary ? h("p", { class: "sum" }, it.f.summary) : null);
  }

  function timelineEls(j, model, onPick) {
    const hasRounds = model.groups.some((g) => g.round);
    return model.groups.map((g) => {
      const title = g.round ? "Ronda " + g.round + (g.round === j.round ? " · actual" : "") : lookup(GROUP_TITLE, g.id);
      // La ronda actual y lo que decide o pide algo a una persona van abiertos; lo viejo, plegado.
      const open = g.round ? g.round === j.round : g.id === "Prep" ? !hasRounds : true;
      const det = h("details", { class: "grp" }, h("summary", null, h("b", null, title),
        h("span", { class: "count" }, g.items.length + (g.items.length === 1 ? " archivo" : " archivos"))));
      if (open) det.open = true;
      det.appendChild(h("ul", { class: "arts" }, g.items.map((it) => artItem(it, onPick))));
      return det;
    });
  }

  const isActive = (j) => j.state === "run" && ["intake", "spec", "spec-review", "build", "gate", "review", "approve", "merging"].includes(j.stage);
  function sinceSec(j) {
    const t = Date.parse(j.stage_since || "");
    const now = Date.parse((data && data.generated) || "") || Date.now();
    return isNaN(t) ? null : Math.max((now - t) / 1000, 0);
  }

  let artsEl = null; // la lista de artefactos del detalle: se conserva entre sondeos (y sus <details>)
  let artsTag = null;
  async function loadArtifacts(j, list) {
    list.replaceChildren(loadingRow("La hormiga trae los artefactos…"));
    try {
      const model = await getFiles(j);
      if (artsEl !== list) return;
      const items = timelineEls(j, model, (i, btn) => openReader(j.id, { index: i, trigger: btn }));
      if (isActive(j)) items.push(loadingRow(stageName(j) + " está trabajando · " + dur(sinceSec(j))));
      list.replaceChildren(...(items.length ? items : [h("p", { class: "art meta" }, "Todavía no hay artefactos.")]));
    } catch (err) {
      if (artsEl === list) list.replaceChildren(h("p", { class: "art meta" }, "No pude leer los artefactos de este job."));
    }
  }

  // S3: la espera por BLOCKED-BY va aparte; el p50 y el tiempo por etapa ya la excluyen.
  function blockedNote(map, stage) {
    const sec = map ? lookup(map, stage) : undefined;
    return typeof sec === "number" ? " · bloqueado " + dur(sec) : "";
  }

  function detailHead(j) {
    const back = h("button", { class: "btn d-back", type: "button", id: "d-back", "data-act": "back" },
      h("span", { "aria-hidden": "true" }, "← "), view === "mesa" ? "Volver a la lista" : "Volver al camino");
    const close = h("button", { class: "d-close", type: "button", id: "d-close", "data-act": "close", "aria-label": "Cerrar detalle" }, "✕");
    return h("div", { class: "d-head" }, back, close,
      h("span", { class: "meta mono" }, projChip(j), j.project ? " " : null, authorChip(j), j.author ? " " : null, issueTag(j) + " · rama ", h("code", null, j.branch || "—")),
      h("h2", { id: "d-title", tabindex: "-1" }, j.title),
      h("div", { class: "d-tools" }, badge(j), stallChip(j), draftChip(j)),
      h("div", { class: "d-tools" },
        h("button", { class: "btn btn-main", type: "button", id: "d-read", "data-act": "read", "data-id": j.id, "data-fid": "d-read" }, "Leer"),
        extLink(j.pr_url, "Abrir PR" + (j.pr ? " #" + j.pr : "")),
        extLink(issueUrl(j), "Abrir issue" + (j.issue ? " #" + j.issue : ""))));
  }

  function detailBody(j) {
    const c = j.counters || {};
    const body = h("div", { class: "d-body" });
    // Lo que te pide el job, arriba: aviso del conductor, «sin avance», merge, y el cuadro «Responder».
    const top = h("div", { class: "d-top" });
    const note = conductorNote(j, false);
    if (note) top.appendChild(note);
    const waiting = waitingNote(j, false);
    if (waiting) top.appendChild(waiting);
    if (j.stall) top.appendChild(h("div", { class: "need soft" }, h("p", null, h("b", null, "⚠ " + j.stall.message))));
    if (j.stage === "awaiting-merge") {
      top.appendChild(h("div", { class: "need merge" },
        h("p", null, h("b", null, "⚑ " + humanReason(j))),
        h("p", null, prLink(j) || "Abre el PR en GitHub, revísalo y mergealo; /atta run cierra el ciclo cuando lo veas mergeado.")));
    }
    // Cuadro «Responder» (needs-human / needs-info): lo llena fillReplySlot.
    top.appendChild(h("div", { class: "reply-slot", id: "reply-slot", "data-slot": "reply" }));
    const humanRounds = typeof c.human_rounds === "number" ? c.human_rounds : 0;
    const autoRounds = typeof c.total_rounds === "number" ? Math.max(c.total_rounds - humanRounds, 0) : null;
    if (j.stage === "needs-human" && j.human_round === true && typeof c.max_total_rounds === "number" && autoRounds !== null) {
      top.appendChild(h("p", { class: "meta" }, "Tu respuesta abre una ronda propia que no gasta el tope (" +
        "van " + humanRounds + " tuyas; la colonia usó " + autoRounds + " de " + c.max_total_rounds + " rondas)."));
    }
    body.appendChild(top);

    const side = h("div", { class: "d-side" });
    // «Datos» va como franja justo bajo la cabecera (fuera del cuerpo con scroll) y la línea de tiempo ocupa todo el ancho.
    const strip = factsStrip([
      ["Riesgo", risk(j.risk)],
      ["Etapa", j.stage, true],
      ["Ronda", roundText(j).replace(/^R /, "")],
      ["Rondas totales", (autoRounds ?? "—") + " de " + (c.max_total_rounds ?? "—") +
        (humanRounds ? " + " + humanRounds + " tuyas" : "")],
      ["Costo", money(j.cost_usd), true],
      ["Tiempo", dur(j.elapsed_s)]
    ]);
    if (j.state === "retry") side.appendChild(h("p", { class: "meta note" }, "↻ La Cortadora retoma en la ronda " + (j.round + 1) + "."));
    const stages = Object.keys(j.durations);
    if (stages.length) {
      side.appendChild(section("Tiempo por etapa",
        facts(stages.map((k) => [(lookup(STAGE_ROLE, k) || k) + " · " + k, dur(j.durations[k]) + blockedNote(j.blocked, k)]))));
    }
    if (j.rounds.length) side.appendChild(section("Revisiones por ronda", roundsList(j)));
    if (j.models.length) {
      side.appendChild(section("Modelo por etapa",
        facts(j.models.map((m) => [lookup(STAGE_ROLE, m.stage) || String(m.stage), (m.tier ? m.tier + " · " : "") + m.model, true]))));
    }
    if (j.warnings.length) side.appendChild(h("p", { class: "meta note" }, "Avisos: " + j.warnings.join(" · ")));

    const key = filesTag(j);
    if (artsEl && artsTag === key) { /* se conserva la lista y su estado */ }
    else { artsEl = h("div", { class: "tl", id: "arts" }); artsTag = key; loadArtifacts(j, artsEl); }
    body.appendChild(h("div", { class: "d-cols" },
      h("div", { class: "d-main" }, section("Línea de tiempo · atta/jobs/" + j.jid + "/", artsEl)), side));
    body.factsEl = strip;
    return body;
  }
  const roundsList = (j) => h("ol", { class: "rounds" },
    j.rounds.map((r, i) => h("li", null, h("b", null, "Ronda " + r.n), roundChips(j, r, i === j.rounds.length - 1).map(chip))));

  let detailFor = null; // id del job que el detalle mostró la última vez
  function renderDetail() {
    const el = $("detail");
    let j = selId ? jobById(selId) : null;
    if (selId && !j) { selId = null; detailOpen = false; setHash(); }
    shell.dataset.detail = j && detailOpen ? "open" : "closed";
    if (!j) {
      detailFor = null;
      el.replaceChildren(h("p", { class: "pane-empty" }, "Elige un job de la lista para ver su detalle y responderle."));
      return;
    }
    const old = el.querySelector(".d-body");
    const scroll = old && detailFor === j.id ? old.scrollTop : 0;
    const ae = document.activeElement;
    const had = ae && ae !== document.body && el.contains(ae) ? ae : null;
    const hadId = had && had.id ? had.id : null;
    const typing = replyFocus();
    const head = detailHead(j), body = detailBody(j);
    el.replaceChildren(head, body.factsEl, body);
    detailFor = j.id;
    fillReplySlot(j, typing);
    body.scrollTop = scroll;
    // Lo que se conserva (lista de artefactos, cuadro de respuesta) pierde el foco al moverlo.
    if (had && !typing) {
      const back = hadId ? $(hadId) : (artsEl.contains(had) ? had : null);
      if (back && back.isConnected) back.focus({ preventScroll: true });
    }
  }

  const setHash = () => {
    try { history.replaceState(null, "", selId ? "#job=" + encodeURIComponent(selId) : location.pathname); } catch (err) { /* sin historial */ }
  };

  // --- selección: la comparten las dos vistas ---------------------------------------------------------

  function selectJob(id, o) {
    o = o || {};
    selId = id;
    detailOpen = true;
    if (o.opener) openerFid = o.opener;
    setHash();
    renderView();
    renderDetail();
    if (!tall.matches) window.scrollTo(0, 0);
    if (o.reply) { const ta = $("reply-text"); if (ta) { ta.focus(); return; } }
    if (o.focus !== false) { const t = $("d-title"); if (t) t.focus({ preventScroll: true }); }
  }

  function closeDetail() {
    // El foco vuelve a la fila o tarjeta del job en la vista actual (o al control del riel que lo abrió).
    const own = (view === "mesa" ? "row-" : "card-") + selId;
    const fid = openerFid && !/^(row|card)-/.test(openerFid) ? openerFid : own;
    detailOpen = false;
    if (view === "camino") selId = null;   // en Camino cerrar es soltar la selección
    setHash();
    renderView();
    renderDetail();
    const back = document.querySelector('[data-fid="' + CSS.escape(fid) + '"]') || document.querySelector('[data-fid="' + CSS.escape(own) + '"]');
    if (back) back.focus({ preventScroll: true });
  }

  function setView(next, persist) {
    if (next !== "mesa" && next !== "camino") next = "mesa";
    view = next;
    shell.dataset.view = view;
    $("v-mesa").hidden = view !== "mesa";
    $("v-camino").hidden = view !== "camino";
    for (const name of ["mesa", "camino"]) $("view-" + name).setAttribute("aria-pressed", String(view === name));
    if (persist) { try { localStorage.setItem(VIEW_KEY, view); } catch (err) { /* sin almacenamiento */ } }
    if (data) { renderView(); renderDetail(); }
  }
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


  // --- lector de altura completa (Lectura · Línea de tiempo · Modelos y costo) ------------------------
  // Es el modo de lectura de las dos vistas: un diálogo modal con el resto de la página inerte.

  const readerEl = $("reader");
  const TABS = [["lectura", "Lectura"], ["tiempo", "Línea de tiempo"], ["modelos", "Modelos y costo"]];
  let reading = null; // { id, model, failed, index, tab, plain, trigger, token, inerted, text }

  async function openReader(id, opts) {
    opts = opts || {};
    const j = jobById(id);
    if (!j || reading) return;
    const st = reading = { id, model: null, failed: false, index: 0, tab: opts.tab || "lectura", plain: false,
      trigger: opts.trigger || null, token: 0, inerted: [], text: null };
    const tabs = TABS.map(([name, label]) => {
      const b = h("button", { class: "btn", type: "button", id: "tab-" + name, "data-tab": name, "aria-pressed": "false" }, label);
      b.addEventListener("click", () => setTab(name));
      return b;
    });
    const close = h("button", { class: "btn", type: "button", id: "r-close" }, "Cerrar (Esc)");
    close.addEventListener("click", closeReader);
    const panel = h("div", { class: "reader", role: "dialog", "aria-modal": "true", "aria-labelledby": "r-title", tabindex: "-1" },
      h("div", { class: "r-head" },
        h("div", { class: "r-id" }, h("p", { class: "meta mono", id: "r-meta" }), h("h2", { id: "r-title" })), close),
      h("div", { class: "r-tabs", role: "group", "aria-label": "Vistas del job" }, tabs),
      h("div", { class: "r-tools", id: "r-tools" }),
      h("div", { class: "r-body", id: "r-body", tabindex: "0" }));
    readerEl.replaceChildren(panel);
    // Todo lo demás de la página queda inerte mientras el lector está abierto.
    for (const el of Array.from(document.body.children)) {
      if (el === readerEl || el.tagName === "SCRIPT" || el.inert) continue;
      el.inert = true;
      st.inerted.push(el);
    }
    readerEl.hidden = false;
    panel.focus();
    renderReader();
    try { st.model = await getFiles(j); } catch (err) { st.failed = true; }
    if (reading !== st) return;
    if (st.model) {
      const at = opts.path ? st.model.seq.findIndex((f) => f.path === opts.path) : -1;
      st.index = at >= 0 ? at : typeof opts.index === "number" ? opts.index : defaultIndex(j, st.model);
    }
    renderReader();
  }

  // Qué abrir primero: lo que el job te pide leer, o la spec.
  function defaultIndex(j, model) {
    const seq = model.seq;
    const find = (test) => seq.findIndex(test);
    let at = -1;
    if (j.stage === "needs-info") at = find((f) => f.path === "intake.md");
    else if (j.stage === "needs-human") {
      const want = j.human && typeof j.human.artifact === "string" ? j.human.artifact : null;
      if (want) at = find((f) => f.path === want);
      if (at < 0) at = find((f) => f.path === "decision.md");
      if (at < 0) at = find((f) => /^[^/]*timeout[^/]*\.md$/.test(f.path));
      if (at < 0) {
        const blocked = seq.map((f, i) => [f, i]).filter(([f]) => /^round-[0-9]+\/build\.md$/.test(f.path) && /BLOCKED/.test(f.first_line || ""));
        if (blocked.length) at = blocked[blocked.length - 1][1];
      }
    }
    if (at < 0) at = find((f) => f.path === "spec.md");
    return at >= 0 ? at : Math.max(seq.length - 1, 0);
  }

  function setTab(name) {
    if (!reading || reading.tab === name) return;
    reading.tab = name;
    renderReader();
  }

  function renderReader() {
    const st = reading;
    if (!st) return;
    const j = jobById(st.id);
    if (!j) { closeReader(); return; }
    $("r-meta").textContent = (j.project ? j.project + " · " : "") + issueTag(j) + " · " + stageName(j);
    $("r-title").textContent = j.title;
    for (const [name] of TABS) $("tab-" + name).setAttribute("aria-pressed", String(st.tab === name));
    st.token++; // una lectura de archivo en vuelo ya no es la actual
    const tools = $("r-tools"), body = $("r-body");
    if (st.tab === "lectura") { renderReading(); return; }
    tools.replaceChildren();
    body.replaceChildren(st.tab === "tiempo" ? timelineTab(j) : modelsTab(j));
    body.scrollTop = 0;
  }

  function renderReading() {
    const st = reading, tools = $("r-tools"), body = $("r-body");
    if (!st.model || !st.model.seq.length) {
      tools.replaceChildren();
      body.replaceChildren(h("p", { class: "meta", role: "status" },
        st.failed ? "No pude leer los artefactos de este job." : st.model ? "Todavía no hay artefactos." : "Leyendo…"));
      return;
    }
    const prev = h("button", { class: "btn", type: "button", id: "r-prev" }, "← Anterior");
    const next = h("button", { class: "btn", type: "button", id: "r-next" }, "Siguiente →");
    const plain = h("button", { class: "btn", type: "button", id: "r-plain", "aria-pressed": String(st.plain) }, "Texto plano");
    const pick = h("select", { id: "r-file", "aria-label": "Archivo a leer" },
      st.model.seq.map((f, i) => h("option", { value: i, selected: i === st.index ? "selected" : null }, artRole(f.path).who + " · " + f.path)));
    // aria-disabled (no disabled): el foco no se pierde al llegar al primero o al último.
    prev.addEventListener("click", () => stepReader(-1));
    next.addEventListener("click", () => stepReader(1));
    plain.addEventListener("click", () => {
      st.plain = !st.plain;
      plain.setAttribute("aria-pressed", String(st.plain));
      showReader();
    });
    pick.addEventListener("change", () => { st.index = pick.selectedIndex; loadReaderFile(); });
    tools.replaceChildren(pick, h("span", { class: "meta", id: "r-count" }), prev, next, plain);
    loadReaderFile();
  }

  function stepReader(delta) {
    const to = reading.index + delta;
    if (to < 0 || to >= reading.model.seq.length) return;
    reading.index = to;
    loadReaderFile();
  }

  async function loadReaderFile() {
    const st = reading, f = st.model.seq[st.index], mine = ++st.token;
    st.text = null;
    $("r-file").selectedIndex = st.index;
    $("r-count").textContent = (st.index + 1) + " de " + st.model.seq.length;
    $("r-prev").setAttribute("aria-disabled", String(st.index === 0));
    $("r-next").setAttribute("aria-disabled", String(st.index === st.model.seq.length - 1));
    $("r-body").replaceChildren(h("p", { class: "meta", role: "status" }, "Leyendo…"));
    $("r-body").scrollTop = 0;
    try {
      const res = await fetch(jobUrl(st.id, "/file", ["path=" + encodeURIComponent(f.path)]), { cache: "no-store" });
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

  // Línea de tiempo por etapa y ronda, con el rol de cada artefacto.
  function timelineTab(j) {
    const st = reading;
    const wrap = h("div", { class: "r-tab" }, h("div", { class: "rdp-job" }, badge(j), " ", h("strong", null, j.title)));
    if (j.rounds.length) wrap.appendChild(section("Revisiones por ronda", roundsList(j)));
    const stages = Object.keys(j.durations);
    if (stages.length) {
      wrap.appendChild(section("Tiempo por etapa",
        facts(stages.map((k) => [(lookup(STAGE_ROLE, k) || k) + " · " + k, dur(j.durations[k]) + blockedNote(j.blocked, k)]))));
    }
    const pick = (i) => { st.tab = "lectura"; st.index = i; renderReader(); $("r-body").focus({ preventScroll: true }); };
    wrap.appendChild(section("Artefactos por etapa y ronda",
      st.model ? h("div", { class: "tl" }, timelineEls(j, st.model, pick))
        : h("p", { class: "meta", role: "status" }, st.failed ? "No pude leer los artefactos de este job." : "Leyendo…")));
    return wrap;
  }

  // Modelos y costo: un modelo por etapa. El costo se registra por job, no por etapa.
  function modelsTab(j) {
    const rows = new Map();
    for (const m of j.models) {
      const k = [m.stage, m.model, m.tier].join("\u0000");
      if (!rows.has(k)) rows.set(k, { m, n: 0 });
      rows.get(k).n++;
    }
    const seen = new Set();
    const trs = Array.from(rows.values()).map(({ m, n }) => {
      const first = !seen.has(m.stage);
      seen.add(m.stage);
      const t = first && typeof j.durations[m.stage] === "number" ? dur(j.durations[m.stage]) + blockedNote(j.blocked, m.stage) : "";
      return h("tr", null,
        h("td", null, (lookup(STAGE_ROLE, m.stage) || String(m.stage)) + " · " + String(m.stage)),
        h("td", { class: "mono" }, m.model + (n > 1 ? " ×" + n : "")),
        h("td", null, m.tier || "—"),
        h("td", { class: "n" }, t));
    });
    const th = (text, cls) => h("th", { scope: "col", class: cls || null }, text);
    return h("div", { class: "r-tab" },
      h("div", { class: "rdp-job" }, badge(j), " ", h("strong", null, j.title)),
      trs.length
        ? h("table", { class: "models" },
            h("thead", null, h("tr", null, th("Etapa"), th("Modelo"), th("Nivel"), th("Tiempo", "n"))),
            h("tbody", null, trs),
            h("tfoot", null, h("tr", null, h("td", { colspan: "3" }, h("strong", null, "Costo del job")), h("td", { class: "n" }, h("strong", null, money(j.cost_usd))))))
        : h("p", { class: "meta" }, "Todavía no hay modelos registrados. Costo del job: " + money(j.cost_usd) + "."),
      h("p", { class: "meta" }, "El costo se registra por job, no por etapa."));
  }

  function closeReader() {
    const st = reading;
    if (!st) return;
    reading = null;
    readerEl.hidden = true;
    readerEl.replaceChildren();
    for (const el of st.inerted) el.inert = false;
    // Vuelve al control que abrió el lector; si el detalle se repintó, al mismo por su data-fid.
    let back = st.trigger && st.trigger.isConnected ? st.trigger : null;
    if (!back && st.trigger) {
      const fid = st.trigger.getAttribute("data-fid");
      back = fid ? document.querySelector('[data-fid="' + CSS.escape(fid) + '"]') : null;
    }
    back = back || $("d-title") || shell;
    back.focus({ preventScroll: true });
  }

  function readerKey(e) {
    if (e.key === "Escape") { e.preventDefault(); closeReader(); return; }
    if (e.key !== "Tab") return;
    const items = Array.from(readerEl.querySelectorAll("button, select, [href], [tabindex]:not([tabindex='-1'])"))
      .filter((el) => !el.hidden && el.offsetParent !== null);
    if (!items.length) return;
    const first = items[0], lastEl = items[items.length - 1], now = document.activeElement;
    if (e.shiftKey && (now === first || !readerEl.contains(now) || now.classList.contains("reader"))) { e.preventDefault(); lastEl.focus(); }
    else if (!e.shiftKey && now === lastEl) { e.preventDefault(); first.focus(); }
  }

  // --- responder a la colonia (S1, S3) -------------------------------------------------------------
  // Única escritura del hormiguero: POST /api/jobs/<id>/reply con el token de la página (meta
  // atta-token) y Content-Type application/json. El cuadro vive entre repintados (el sondeo de
  // 5 s reconstruye el detalle): se conserva el mismo elemento, su texto, el foco y la selección.
  // Sin conexión, lo escrito queda como borrador y no se envía.

  const replyEpisode = (j) => j.id + "|" + j.stage + "|" + j.stage_since;
  // El panel «te necesita» se reconstruye si cambia la causa o qué acciones están disponibles.
  const replyKey = (j) => replyEpisode(j) + "|" + (j.human ? j.human.cause + "|" + (j.human.actions || []).map((a) => a.id + ":" + (a.available ? 1 : 0)).join(",") + "|" + (j.human.reply ? j.human.reply.ok + ":" + j.human.reply.label : "") : "");
  const pageToken = () => {
    const m = document.querySelector('meta[name="atta-token"]');
    return (m && m.getAttribute("content")) || "";
  };

  function replyFocus() {
    const r = selId ? replies.get(selId) : null;
    if (!r || !r.ta || document.activeElement !== r.ta) return null;
    return { start: r.ta.selectionStart, end: r.ta.selectionEnd, scroll: r.ta.scrollTop };
  }

  const REPLY_SHOWN_MS = 60000;
  function fillReplySlot(j, typing) {
    const slot = $("reply-slot");
    if (!slot) return;
    const waiting = j.stage === "needs-human" || j.stage === "needs-info";
    let reply = replies.get(j.id);
    // Ya enviada la respuesta, la confirmación se queda un minuto aunque el job cambie de etapa;
    // después el cuadro desaparece (la respuesta queda en la línea de tiempo como feedback-<k>.md).
    const recent = reply && reply.done && Date.now() - (reply.doneAt || 0) < REPLY_SHOWN_MS;
    if (!waiting && !recent) { replies.delete(j.id); return; }
    if (waiting && (!reply || reply.key !== replyKey(j)) && !(reply && reply.done && reply.episode === replyEpisode(j))) {
      const old = reply && reply.episode === replyEpisode(j) ? reply : null;
      reply = newReply(j);
      // Mismo episodio: lo escrito sigue ahí aunque el panel cambie de forma.
      if (old && old.ta && old.ta.value && reply.ta) { reply.ta.value = old.ta.value; reply.draft = old.draft; reply.sent = old.sent; if (old.sent) { reply.btn.disabled = true; } }
      replies.set(j.id, reply);
    }
    if (waiting && reply.refresh) reply.refresh(j);
    slot.appendChild(reply.el);
    if (typing && reply.ta) {
      reply.ta.focus({ preventScroll: true });
      reply.ta.setSelectionRange(typing.start, typing.end);
      reply.ta.scrollTop = typing.scroll;
    }
  }

  // Primeras líneas de un texto, acotadas: lo que se muestra de un artefacto como «la pregunta».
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
    let text = null;
    try {
      if (j.stage === "needs-info") {
        const res = await fetch(jobUrl(j.id, "/file", ["path=intake.md"]), { cache: "no-store" });
        if (res.ok) text = questionsOf(await res.text());
        text = text || "La Exploradora necesita más información del issue; mira intake.md.";
      } else {
        const res = await fetch(jobUrl(j.id, "/files"), { cache: "no-store" });
        text = clip(humanQuestion(j, res.ok ? (await res.json()).files : []), 1500);
      }
    } catch (err) {
      text = j.human_reason || "La colonia espera tu respuesta.";
    }
    box.textContent = text;
  }

  // --- panel «te necesita» de needs-human (T7, S9): qué pide, por qué y qué se puede hacer --------

  const ACTION_PATH = { "reject": "reject", "retry-gate": "retry-gate", "retry-handoff": "retry-handoff" };

  async function postAction(jid, id) {
    try {
      const res = await fetch(jobUrl(jid, "/" + (lookup(ACTION_PATH, id) || "none")), {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-Atta-Token": pageToken() },
        body: JSON.stringify({ confirm: true })
      });
      let payload = null;
      try { payload = await res.json(); } catch (err) { payload = null; }
      if (res.ok && payload && payload.ok) return { ok: true, text: typeof payload.message === "string" ? payload.message : "Hecho." };
      return { ok: false, text: payload && typeof payload.error === "string" ? payload.error : "No pude ejecutar la acción." };
    } catch (err) { return { ok: false, text: "No pude conectar con el hormiguero." }; }
  }

  // Botones de acción con paso de confirmación; el resultado se anuncia en una región aria-live.
  function actionsBox(j, human, state) {
    const row = h("div", { class: "act-row", role: "group", "aria-label": "Acciones" });
    const msg = h("p", { class: "act-msg", id: "act-msg", role: "status", "aria-live": "polite", tabindex: "-1" });
    const box = h("div", { class: "act-box" }, row, msg);
    const say = (text, cls) => { msg.textContent = text; msg.className = "act-msg" + (cls ? " " + cls : ""); };
    const setBusy = (busy) => { state.busy = busy; for (const b of box.querySelectorAll("button")) b.disabled = busy || b.hasAttribute("data-off"); };
    function showButtons() {
      row.replaceChildren(...human.actions.map((a) => {
        const btn = h("button", { class: "btn" + (a.id === "reject" ? "" : " btn-main"), type: "button", id: "act-" + a.id, "data-action": a.id,
          "aria-disabled": a.available ? null : "true", title: !a.available && a.reason ? a.reason : null }, a.label);
        if (!a.available) { btn.setAttribute("data-off", ""); btn.disabled = true; }
        else btn.addEventListener("click", () => askConfirm(a));
        return h("span", { class: "act-item" }, btn, !a.available && a.reason ? h("span", { class: "meta" }, a.reason) : null);
      }));
    }
    function askConfirm(a) {
      const text = h("p", { class: "act-confirm-t", id: "act-confirm-t" }, a.confirm);
      const yes = h("button", { class: "btn btn-main", type: "button", id: "act-yes" }, "Sí: " + a.label.toLowerCase());
      const no = h("button", { class: "btn", type: "button", id: "act-no" }, "Cancelar");
      const bar = h("div", { class: "act-confirm", role: "group", "aria-labelledby": "act-confirm-t" }, text, h("div", { class: "act-row" }, yes, no));
      row.replaceChildren(bar);
      say("");
      no.focus({ preventScroll: true });
      no.addEventListener("click", () => { showButtons(); const back = box.querySelector('[data-action="' + a.id + '"]'); if (back) back.focus({ preventScroll: true }); });
      yes.addEventListener("click", async () => {
        if (!online) { say("Sin conexión: no se ejecutó. Reintenta cuando vuelva la conexión.", "err"); return; }
        setBusy(true);
        say("Ejecutando…");
        const out = await postAction(j.id, a.id);
        if (out.ok) {
          say(out.text, "ok");
          $("announce").textContent = out.text;
          if (a.id === "retry-handoff") { showButtons(); setBusy(true); state.busy = true; }
          else { state.done = out.text; state.doneAt = Date.now(); row.replaceChildren(); if (state.ta) state.ta.disabled = true; if (state.btn) state.btn.disabled = true; if (data) renderView(); }
          msg.focus({ preventScroll: true });
        } else {
          say(out.text, "err");
          showButtons();
          setBusy(false);
          msg.focus({ preventScroll: true });
        }
      });
    }
    showButtons();
    return box;
  }

  // D3: quien pidió el ticket responde con su cuenta en GitHub; el cuadro de abajo es del operador.
  function authorNote(j) {
    if (!j.author || j.author_is_bot) return null;
    const url = issueUrl(j);
    const text = "@" + j.author + " responde en el issue";
    const link = typeof url === "string" && SAFE_URL.test(url)
      ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text) : text;
    return h("p", { class: "meta who-note", id: "who-note" }, link);
  }

  function humanPanel(j, state) {
    const human = j.human;
    const head = h("p", { class: "need-h" }, h("b", null, "⚑ Te necesita · " + human.title));
    const question = h("p", { class: "reply-q", id: "reply-q" }, human.question);
    const parts = [head, h("p", { class: "meta" }, "Lo que pide:"), question];
    if (human.why) parts.push(h("p", { class: "meta need-why" }, "Por qué: " + human.why));
    if (human.artifact) {
      parts.push(h("p", { class: "meta" }, h("button", { class: "btn btn-sm", type: "button", "data-act": "read-file",
        "data-id": j.id, "data-path": human.artifact, "data-fid": "rf-" + j.id }, "Detalle: " + human.artifact)));
    }
    const run = h("p", { class: "meta act-run", id: "act-run", role: "status" });
    state.refresh = (now) => {
      const r = now.human && now.human.handoff_run;
      run.textContent = r ? (r.state === "running" ? "La entrega está en marcha…" : "Última entrega: " + r.message) : "";
      if (r && r.state === "running") state.busy = true;
      else if (state.busy && !state.done) { state.busy = false; for (const b of state.el.querySelectorAll(".act-row button:not([data-off])")) b.disabled = false; }
    };
    parts.push(run);
    if (human.actions && human.actions.length) parts.push(actionsBox(j, human, state));
    return parts;
  }

  function newReply(j) {
    const info = j.stage === "needs-info";
    const state = { jid: j.id, key: replyKey(j), episode: replyEpisode(j), stage: j.stage, sent: false, done: null, draft: false };
    const panel = !info && j.human && typeof j.human.question === "string";
    const canReply = !panel || (j.human.reply && j.human.reply.ok);
    const lead = h("p", { class: "meta" }, info ? "La Exploradora pregunta:" : "La colonia pide tu decisión:");
    const question = h("p", { class: "reply-q", id: "reply-q" }, "Leyendo la pregunta…");
    const replyLabel = panel && j.human.reply ? j.human.reply.label : "Responder";
    const ta = h("textarea", { id: "reply-text", rows: 3, maxlength: 20000, "aria-describedby": "reply-q",
      "aria-label": replyLabel, placeholder: info ? "Tu respuesta se publica como comentario en el issue." : (panel && j.human.reply ? j.human.reply.label : "Tu respuesta vuelve a la colonia como feedback.") });
    // S1: el aviso (texto de feedback.APPROVE_HINT, viene en el payload) solo en jobs donde APPROVE fusiona.
    const hint = !info && canReply && j.approvable === true && data && typeof data.approve_hint === "string" && data.approve_hint ? h("p", { class: "meta reply-hint", id: "reply-hint" }, data.approve_hint) : null;
    const btn = h("button", { class: "btn btn-main", type: "button", id: "reply-send" }, "Enviar");
    const msg = h("p", { class: "reply-msg", id: "reply-msg", role: "status", tabindex: "-1" });
    const row = h("div", { class: "reply-row" }, btn, h("span", { class: "meta" }, "Lo que escribes se conserva como borrador mientras esta página siga abierta."), msg);
    const kids = panel
      ? [...humanPanel(j, state), authorNote(j),
        canReply ? h("label", { class: "reply-l", for: "reply-text" }, replyLabel) : h("p", { class: "meta reply-guide", id: "reply-guide" }, replyLabel),
        ...(canReply ? [...(hint ? [hint] : []), ta, row] : [])]
      : [lead, question, authorNote(j), h("label", { class: "sr", for: "reply-text" }, "Responder"), ...(hint ? [hint] : []), ta, row];
    const el = h("div", { class: "reply-box" + (panel ? " need-box" : "") }, ...kids);
    Object.assign(state, { el, ta: canReply ? ta : null, btn: canReply ? btn : null, msg });
    if (canReply) {
      btn.addEventListener("click", () => sendReply(j.id, j.stage, j.issue, state));
      // El chip «borrador» de la lista aparece (o se va) cuando el cuadro pasa de vacío a con texto.
      ta.addEventListener("input", () => {
        const now = !!ta.value.trim();
        if (now !== state.draft) { state.draft = now; if (data) renderView(); }
      });
    }
    if (!panel) loadQuestion(j, question);
    return state;
  }

  async function sendReply(jid, stage, issue, st) {
    if (st.sent || st.done) return;
    const text = st.ta.value;
    if (!text.trim()) { st.msg.textContent = "Escribe una respuesta antes de enviar."; st.msg.className = "reply-msg err"; return; }
    if (!online) {
      st.msg.className = "reply-msg err";
      st.msg.textContent = "Sin conexión: no se envió. Tu respuesta queda como borrador; reintenta cuando vuelva la conexión.";
      return;
    }
    st.sent = true; // una sola respuesta por entrada de etapa
    st.btn.disabled = true;
    st.msg.className = "reply-msg";
    st.msg.textContent = "Enviando…";
    let ok = false, text2 = "No pude enviar la respuesta.";
    try {
      const res = await fetch(jobUrl(jid, "/reply"), {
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
    } catch (err) { text2 = "No pude conectar con el hormiguero. Tu respuesta queda como borrador."; }
    st.msg.textContent = text2;
    if (ok) {
      st.done = text2;
      st.doneAt = Date.now();
      st.ta.disabled = true;
      st.msg.className = "reply-msg ok";
      $("announce").textContent = text2;
      st.msg.focus({ preventScroll: true }); // el botón se deshabilita: el foco no se pierde
      if (data) renderView();                // el chip «borrador» de la lista se va
    } else {
      st.sent = false; // un error se puede reintentar; el texto sigue ahí
      st.btn.disabled = false;
      st.msg.className = "reply-msg err";
    }
  }

  // --- cabecera: cifras, conductor, conexión, avisos ---------------------------------------------------

  function renderStats() {
    // Con un filtro de proyecto, las cifras son las de ese proyecto.
    const mine = machine() && projFilter ? data.projects.find((p) => p.name === projFilter) : null;
    let st = mine ? (mine.stats || { active: 0, needs_human: 0, merged: 0, closed: 0, merge_rate: null, cost_usd: null, p50: {}, blocked: {} }) : data.stats;
    if (data.author) st = authorStats(data.jobs);
    const waiting = data.jobs.filter(needsYou).length;
    $("branch").textContent = headerBranch();
    $("s-active").textContent = String(st.active);
    $("s-human").textContent = waiting ? "+ " + waiting + (waiting === 1 ? " te necesita" : " te necesitan") : "";
    $("s-rate").textContent = st.merge_rate === null ? "—" : st.merge_rate + " %";
    $("s-closed").textContent = st.closed ? st.merged + " de " + st.closed + " cerrados" : "sin cerrados";
    $("s-cost").textContent = money(st.cost_usd);
    const list = [["intake", "Exploradora"], ["spec", "Guía"], ["spec-review", "Vigía"], ["build", "Cortadora"],
      ["gate", "Filtro"], ["review", "Jardineras"], ["approve", "Reina"]]
      .filter(([k]) => k in st.p50)
      .map(([k, name]) => h("li", null, h("span", { class: "meta" }, name), h("span", null, dur(st.p50[k]) + blockedNote(st.blocked, k))));
    $("s-p50").replaceChildren(...(list.length ? list : [h("li", null, h("span", { class: "meta" }, "Sin datos todavía"))]));
  }

  // Modo máquina: un conductor por proyecto, una línea compacta cada uno.
  function renderConductors() {
    const chipEl = $("conductor-chip"), banner = $("conductor-banner");
    const all = data.projects;
    const running = all.filter((p) => p.ok && p.conductor && p.conductor.state === "running").length;
    chipEl.hidden = false;
    $("menu-conductor").hidden = false;
    $("conductor-line").hidden = true;
    $("conductor-pop").appendChild(banner);   // en modo máquina las líneas por proyecto viven en el popover
    chipEl.textContent = "Conductores " + running + " de " + all.length + " en marcha";
    chipEl.className = "chip conductor" + (all.length && running === all.length ? " ok" : " warn");
    const label = { running: "● en marcha", paused: "⏸ en pausa" };
    banner.className = "strip" + (running === all.length ? "" : " stop");
    banner.replaceChildren(...all.map((p) => {
      const c = p.conductor || { state: "stopped" };
      const text = !p.ok ? "⚠ " + (typeof p.error === "string" ? p.error : "no se pudo leer")
        : (lookup(label, c.state) || "■ detenido") + (c.state !== "running" && c.state !== "paused" && typeof c.last_pass_at === "string" ? " · última vuelta " + c.last_pass_at : "");
      return h("p", { class: "cline", "data-project": p.name }, h("b", null, p.name), " · " + text);
    }));
    banner.hidden = !all.length;
  }

  // Filtro de proyecto: «Todos» y un botón por proyecto.
  function renderProjects() {
    const box = $("projects");
    if (!machine()) { box.hidden = true; box.replaceChildren(); $("menu-projects").hidden = true; closeMenus(false); return; }
    const keep = focusedFid(box);
    // El punto lleva el estado del conductor (relleno: en marcha; hueco: en pausa o detenido); también va en title.
    const mk = (name, label, state) => {
      const text = { running: "en marcha", paused: "en pausa" };
      const btn = h("button", { class: "btn", type: "button", "data-act": "project", "data-project": name,
        "data-fid": name ? "p-" + name : "p--todos", "aria-pressed": String(projFilter === name) },
        state ? h("span", { class: "dot " + (state === "running" ? "full" : "hollow"), "aria-hidden": "true" }) : null, label);
      if (state) btn.title = name + " · conductor " + (lookup(text, state) || "detenido");
      return btn;
    };
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Filtrar por proyecto");
    box.replaceChildren(mk("", "Todos"), ...data.projects.map((p) => mk(p.name, p.name, p.ok && p.conductor && p.conductor.state ? p.conductor.state : "stopped")));
    box.hidden = false;
    $("menu-projects").hidden = false;
    $("projects-toggle").querySelector("b").textContent = projFilter || "Todos";
    restoreFid(keep);
  }

  // Menús desplegables de la cabecera: un solo abierto a la vez.
  function closeMenus(focusToggle) {
    for (const m of document.querySelectorAll(".menu[data-open]")) {
      m.removeAttribute("data-open");
      const t = m.querySelector(".menu-t");
      t.setAttribute("aria-expanded", "false");
      if (focusToggle) t.focus({ preventScroll: true });
    }
  }
  function toggleMenu(m) {
    const was = m.hasAttribute("data-open");
    closeMenus(false);
    if (!was) { m.setAttribute("data-open", ""); m.querySelector(".menu-t").setAttribute("aria-expanded", "true"); }
  }
  function focusedFid(box) {
    const ae = document.activeElement;
    return ae && box.contains(ae) ? ae.getAttribute("data-fid") : null;
  }
  function restoreFid(fid) {
    const again = fid ? document.querySelector('[data-fid="' + CSS.escape(fid) + '"]') : null;
    if (again) again.focus({ preventScroll: true });
  }

  // Filtro de persona: «Todas» y un botón por autor; se oculta con menos de dos autores.
  function renderAuthors() {
    const box = $("authors");
    const names = authorList();
    if (names.length < 2) { box.hidden = true; box.replaceChildren(); $("menu-authors").hidden = true; closeMenus(false); return; }
    const keep = focusedFid(box);
    const mk = (key, label) => h("button", { class: "btn", type: "button", "data-act": "author", "data-author": key,
      "data-fid": key ? "a-" + key : "a--todas", "aria-pressed": String((data.author || "") === key) }, label);
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Filtrar por persona");
    box.replaceChildren(mk("", "Todas"), ...names.map((a) => mk(a.key, "@" + a.login)));
    box.hidden = false;
    $("menu-authors").hidden = false;
    const cur = names.find((a) => a.key === (data.author || ""));
    $("authors-toggle").querySelector("b").textContent = cur ? "@" + cur.login : "Todas";
    restoreFid(keep);
  }

  function renderConductor() {
    if (machine()) { renderConductors(); return; }
    const c = data.conductor || { state: "stopped" };
    const chipEl = $("conductor-chip"), banner = $("conductor-banner");
    const label = { running: "● Conductor en marcha", paused: "⏸ Conductor en pausa" };
    chipEl.hidden = false;
    $("menu-conductor").hidden = false;
    // Modo simple: el aviso de detenido/en pausa se queda en #strips; el popover trae la línea de estado.
    const strips = $("strips");
    if (banner.parentNode !== strips) strips.insertBefore(banner, strips.firstChild);
    chipEl.textContent = lookup(label, c.state) || "■ Conductor detenido";
    const lineEl = $("conductor-line");
    lineEl.hidden = false;
    lineEl.textContent = chipEl.textContent + (typeof c.last_pass_at === "string" ? " · última vuelta " + c.last_pass_at : "");
    chipEl.className = "chip conductor" + (c.state === "running" ? " ok" : c.state === "paused" ? "" : " warn");
    const waiting = data.jobs.some((j) => j.stage === "awaiting-merge");
    const stopped = c.state !== "running" && c.state !== "paused";
    if (stopped && (data.stats.active > 0 || waiting)) {
      banner.className = "strip stop";
      // «Última vuelta» solo cuando hay dato: nada de «null».
      banner.replaceChildren(...[
        h("p", null, h("b", null, "El conductor está detenido: nadie va a detectar tus merges ni tomar trabajo nuevo. Arráncalo con atta work.")),
        typeof c.last_pass_at === "string" ? h("p", { class: "meta" }, "Última vuelta: " + c.last_pass_at) : null
      ].filter(Boolean));
      banner.hidden = false;
    } else if (c.state === "paused" && data.stats.active > 0) {
      banner.className = "strip";
      banner.replaceChildren(h("p", null, h("b", null, "⏸ El conductor está en pausa: los jobs en curso no avanzan hasta que lo reanudes.")));
      banner.hidden = false;
    } else { banner.hidden = true; banner.replaceChildren(); }
  }

  function renderWarnings() {
    const el = $("warnings");
    // S3: la espina tardó en leer y el servidor mandó el último resultado bueno, marcado como viejo.
    const old = data.stale && typeof data.age_s === "number" ? ["Datos de hace " + Math.round(data.age_s) + " s: la lectura tarda."] : [];
    const all = [...old, ...data.warnings];
    if (all.length) {
      el.textContent = "Avisos: " + all.join(" · ");
      el.hidden = false;
    } else el.hidden = true;
  }

  const ago = () => Math.max(Math.round((Date.now() - lastOk) / 1000), 0);
  let connShown = "";
  // Estado de la conexión: visible en la cabecera y, si falla, en un aviso con «Reintentar».
  function renderConn() {
    const live = $("live"), strip = $("conn-strip"), msg = $("app-msg");
    const state = document.hidden ? "hidden" : !lastOk && online ? "first" : online ? "ok" : lastOk ? "off" : "down";
    if (state !== connShown) {
      connShown = state;
      $("retry").hidden = online;
      strip.hidden = state !== "off";
      msg.hidden = state !== "down";
      if (state === "off") {
        strip.replaceChildren(h("strong", null, "Sin conexión con el hormiguero."),
          " Lo que ves es de hace ", h("span", { "data-ago": "" }, ""), "; tus respuestas no se envían hasta reconectar. ",
          h("button", { class: "btn", type: "button", "data-act": "retry", "data-fid": "retry-s" }, "Reintentar"));
      }
      if (state === "down") {
        msg.replaceChildren(h("strong", null, "No pude leer los jobs del hormiguero."), " Reintento cada 5 s. ",
          h("button", { class: "btn", type: "button", "data-act": "retry", "data-fid": "retry-m" }, "Reintentar"));
      }
    }
    live.className = "chip live" + (state === "ok" ? " ok" : state === "off" || state === "down" ? " warn" : "");
    if (state === "hidden") live.textContent = "En pausa con la pestaña oculta";
    else if (state === "first") live.textContent = "Buscando jobs…";
    else if (state === "down") live.textContent = "⚠ Sin conexión";
    else if (state === "off") live.textContent = "⚠ Sin conexión · datos de hace " + dur(ago());
    else live.textContent = "● En vivo · hace " + dur(ago());
    for (const n of strip.querySelectorAll("[data-ago]")) n.textContent = dur(ago());
  }

  // --- datos ---------------------------------------------------------------------------------

  function render() {
    renderProjects();
    renderAuthors();
    renderStats();
    renderConductor();
    renderView();
    renderDetail();
    renderWarnings();
  }

  async function poll() {
    const was = online;
    try {
      const res = await fetch("/api/jobs", { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      const text = await res.text();
      lastOk = Date.now();
      online = true;
      if (text !== lastText) {
        const first = !data;
        lastText = text;
        data = JSON.parse(text);
        if (machine()) {
          for (const j of data.jobs) { j.jid = j.id; j.id = j.project + "/" + j.id; }
          allJobs = data.jobs;
          if (first) {
            // Un enlace #job=proyecto/id abre ese job aunque el filtro guardado sea otro proyecto.
            const link = /^#job=([0-9A-Za-z._%/-]+)$/.exec(location.hash);
            let want = null;
            try { want = link ? decodeURIComponent(link[1]) : null; } catch (err) { want = null; }
            const at = want ? want.indexOf("/") : -1;
            if (at > 0 && data.projects.some((p) => p.name === want.slice(0, at))) projFilter = want.slice(0, at);
          }
          applyProject();
        } else {
          for (const j of data.jobs) j.jid = j.id;
          allJobs = data.jobs;
          applyProject();
        }
        render();
        if (first) {
          $("announce").textContent = data.jobs.length + " jobs en el hormiguero.";
          const m = /^#job=([0-9A-Za-z._%/-]+)$/.exec(location.hash);
          let want = null;
          try { want = m ? decodeURIComponent(m[1]) : null; } catch (err) { want = null; }
          if (want && jobById(want)) selectJob(want, { focus: false });
        }
      }
      if (!was) $("announce").textContent = "Conexión restablecida. Datos al día.";
    } catch (err) {
      online = false;
      if (was) $("announce").textContent = lastOk
        ? "Sin conexión con el hormiguero. Los datos son de hace " + dur(ago()) + "."
        : "No pude leer los jobs. Reintento en 5 s.";
    }
    renderConn();
  }

  function start() {
    stop();
    poll();
    timer = setInterval(poll, POLL_MS);
  }
  function stop() { if (timer) { clearInterval(timer); timer = null; } }

  // --- eventos -------------------------------------------------------------------------------

  shell.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]");
    const item = e.target.closest(".row, .card");
    const kb = e.detail === 0; // un clic de teclado (Enter o Espacio) lleva el foco al detalle
    if (act && act.getAttribute("aria-disabled") !== "true") {
      const id = act.getAttribute("data-id");
      switch (act.getAttribute("data-act")) {
        case "retry": poll(); return;
        case "filter": filter = act.getAttribute("data-filter"); renderView(); return;
        case "closed-toggle": closedOpen = !closedOpen; renderView(); return;
        case "rail": railOpen = !railOpen; try { localStorage.setItem(RAIL_KEY, railOpen ? "open" : "closed"); } catch (err) { /* sin almacenamiento */ } renderView(); return;
        case "mini": selectJob(id, { opener: act.getAttribute("data-fid"), reply: true }); return;
        case "reply": selectJob(id, { opener: act.getAttribute("data-fid"), reply: true }); return;
        case "read": {
          if (id !== selId) selectJob(id, { opener: act.getAttribute("data-fid"), focus: false });
          openReader(id, { trigger: act });
          return;
        }
        case "read-file": {
          if (id !== selId) selectJob(id, { opener: act.getAttribute("data-fid"), focus: false });
          openReader(id, { trigger: act, path: act.getAttribute("data-path") });
          return;
        }
        case "back": closeDetail(); return;
        case "close": closeDetail(); return;
        default: break;
      }
    }
    if (item) selectJob(item.dataset.id, { opener: item.getAttribute("data-fid"), focus: kb || view === "camino" || !wide.matches });
  });
  document.addEventListener("keydown", (e) => {
    if (reading) { readerKey(e); return; }
    if (e.key === "Escape" && document.querySelector(".menu[data-open]")) { closeMenus(true); return; }
    if (e.key !== "Escape" || shell.dataset.detail !== "open") return;
    // Con la lista y el detalle a la vez (Mesa ancha) no hay nada que cerrar; y escribiendo no se descarta nada.
    if (view === "mesa" && wide.matches) return;
    const ta = document.activeElement;
    if (ta && ta.tagName === "TEXTAREA" && ta.value.trim()) return;
    closeDetail();
  });
  for (const name of ["mesa", "camino"]) $("view-" + name).addEventListener("click", () => setView(name, true));
  $("retry").addEventListener("click", () => poll());
  document.addEventListener("visibilitychange", () => { if (document.hidden) { stop(); renderConn(); } else start(); });
  // «Reintentar» del aviso de conexión y del mensaje de primera carga (los dos fuera de <main>).
  for (const id of ["conn-strip", "app-msg"]) $(id).addEventListener("click", (e) => { if (e.target.closest('[data-act="retry"]')) poll(); });
  setInterval(() => { if (!document.hidden) renderConn(); }, 1000);

  const themeBtn = $("theme");
  function setTheme(dark) {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    themeBtn.setAttribute("aria-pressed", String(dark));
    // Icono visible; el texto sigue siendo el nombre accesible.
    themeBtn.replaceChildren(h("span", { "aria-hidden": "true", class: "ti" }, dark ? "☀" : "☾"), h("span", { class: "tt" }, dark ? "Tema claro" : "Tema oscuro"));
  }
  let stored = null;
  try { stored = localStorage.getItem("atta-theme"); } catch (err) { stored = null; }
  setTheme(stored === "dark");
  themeBtn.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    setTheme(dark);
    try { localStorage.setItem("atta-theme", dark ? "dark" : "light"); } catch (err) { /* sin almacenamiento */ }
  });

  // Filtro de proyecto (modo máquina): recordado entre visitas; un nombre que ya no existe vuelve a «Todos».
  try {
    projFilter = localStorage.getItem(PROJECT_KEY) || "";
    localStorage.removeItem("atta-project");   // clave anterior: «all» significaba Todos
  } catch (err) { /* sin almacenamiento */ }
  $("projects").addEventListener("click", (e) => {
    const b = e.target.closest('[data-act="project"]');
    if (!b || !machine()) return;
    projFilter = b.getAttribute("data-project") || "";
    try { localStorage.setItem(PROJECT_KEY, projFilter); } catch (err) { /* sin almacenamiento */ }
    applyProject();
    render();
    closeMenus(true);
  });

  // Filtro de persona: recordado entre visitas, como el de proyecto.
  try { authFilter = (localStorage.getItem(AUTHOR_KEY) || "").toLowerCase(); } catch (err) { /* sin almacenamiento */ }
  $("authors").addEventListener("click", (e) => {
    const b = e.target.closest('[data-act="author"]');
    if (!b || !data) return;
    authFilter = b.getAttribute("data-author") || "";
    try { localStorage.setItem(AUTHOR_KEY, authFilter); } catch (err) { /* sin almacenamiento */ }
    applyProject();
    render();
    closeMenus(true);
  });
  for (const m of document.querySelectorAll(".menu")) m.querySelector(".menu-t").addEventListener("click", () => toggleMenu(m));
  document.addEventListener("click", (e) => { if (!e.target.closest(".menu")) closeMenus(false); });

  // Vista y riel recordados; el riel arranca plegado en pantallas estrechas.
  let storedView = null, storedRail = null;
  try { storedView = localStorage.getItem(VIEW_KEY); storedRail = localStorage.getItem(RAIL_KEY); } catch (err) { /* sin almacenamiento */ }
  railOpen = storedRail ? storedRail === "open" : wide.matches;
  setView(storedView === "camino" ? "camino" : "mesa", false);

  if (!document.hidden) start(); else renderConn();
})();
