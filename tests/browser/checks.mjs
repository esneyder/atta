// Browser contract checks for the hormiguero. Node >= 22 (global WebSocket), no npm deps.
// Env: ATTA_URL, ATTA_CDP_PORT, ATTA_JOBS, ATTA_SERVER_PID. Prints one line: RESULT:<json>.
import fs from 'node:fs';
const URL0 = process.env.ATTA_URL, CDP = process.env.ATTA_CDP_PORT, JOBS = process.env.ATTA_JOBS;
const ID = { human: '36-cifrar-tokens-de-sesion', human2: '53-politica-reintentos', info: '38-exportar-costo-csv',
  merge: '39-redondeo-carrito', hostile: '43-hostil',
  merge61: '61-merge-fallo', rondas: '62-rondas-agotadas', filtro: '63-filtro-config', reina: '64-rechazar-esto' };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const check = (name, cond, detail) => results.push({ name, ok: !!cond, detail: cond ? undefined : detail });
const D = `(e)=>e?(e.tagName.toLowerCase()+(e.id?'#'+e.id:'')+(e.getAttribute&&e.getAttribute('data-fid')?'['+e.getAttribute('data-fid')+']':'')):null`;

async function connect() {
  const t = await (await fetch(`http://127.0.0.1:${CDP}/json/new?about:blank`, { method: 'PUT' })).json();
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0; const pend = new Map();
  ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { const { res, rej } = pend.get(d.id); pend.delete(d.id); d.error ? rej(new Error(JSON.stringify(d.error))) : res(d.result); } };
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setFocusEmulationEnabled', { enabled: true });
  const api = {
    send,
    async ev(js) {
      const r = await send('Runtime.evaluate', { expression: `(async()=>{${js}})()`, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error('JS: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text) + ' in ' + js.slice(0, 100));
      return r.result.value;
    },
    // Poll an expression until truthy (bounded); returns the last value.
    async until(js, ms = 12000) {
      const end = Date.now() + ms; let v;
      while (Date.now() < end) { try { v = await api.ev(js); if (v) return v; } catch {} await sleep(100); }
      return v;
    },
    async viewport(w, h) { await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false }); },
    async goto(wait) {
      await send('Page.bringToFront'); await send('Page.navigate', { url: URL0 });
      await sleep(100);
      if (!(await api.until(`return document.readyState==='complete' && !!document.querySelector(${JSON.stringify(wait)})`, 15000))) throw new Error('load timeout ' + wait);
    },
    async press(name) {
      const codes = { Tab: 9, Enter: 13, Escape: 27 }; const vk = codes[name];
      const base = { key: name, code: name, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk };
      await send('Input.dispatchKeyEvent', { type: 'keyDown', ...base, text: name === 'Enter' ? '\r' : undefined });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
    },
    async type(text) { await send('Input.insertText', { text }); },
    async click(sel) {
      // A target inside a closed popover menu: open it through its toggle first, like a user would.
      const tog = await api.ev(`const e=document.querySelector(${JSON.stringify(sel)}); const m=e&&!e.classList.contains('menu-t')&&e.closest('.menu:not([data-open])'); const t=m&&m.querySelector('.menu-t'); return t?'#'+t.id:null`);
      if (tog) await api.click(tog);
      const r = await api.ev(`const e=document.querySelector(${JSON.stringify(sel)}); if(!e) return null; e.scrollIntoView({block:'center'}); const b=e.getBoundingClientRect(); return {x:b.x+b.width/2,y:b.y+b.height/2};`);
      if (!r) throw new Error('no element ' + sel);
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: r.x, y: r.y });
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: r.x, y: r.y, button: 'left', clickCount: 1 });
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: r.x, y: r.y, button: 'left', clickCount: 1 });
    },
  };
  return { api, close: () => { try { ws.close(); } catch {} } };
}

const sel = (id) => `[data-id="${id}"]`;
let c;
async function fresh(w, h, view) {
  await c.viewport(w, h);
  await c.goto('body');
  await c.ev(`localStorage.clear(); localStorage.setItem('atta-theme','light'); ${view ? `localStorage.setItem('atta-view','${view}');` : ''} localStorage.setItem('atta-rail','${w >= 1100 ? 'open' : 'closed'}'); history.replaceState(null,'',location.pathname);`);
  await c.goto(view === 'camino' ? '.card' : '.row');
}

async function run() {
  c = (await connect()).api;

  // 1. Mesa is the default view; conductor stopped banner has no «null».
  await fresh(1440, 900);
  let a = await c.ev(`const b=document.getElementById('conductor-banner'); return {mesa:document.getElementById('view-mesa').getAttribute('aria-pressed'), camino:document.getElementById('view-camino').getAttribute('aria-pressed'), groups:[...document.querySelectorAll('.grp-h')].map(h=>h.textContent.trim()), detail:getComputedStyle(document.getElementById('detail')).display, banner:b.textContent, hidden:b.hidden, chip:document.getElementById('conductor-chip').textContent}`);
  check('mesa is the default view', a.mesa === 'true' && a.camino === 'false' && a.groups.length === 3 && /^Te necesitan/.test(a.groups[0]), a);
  check('conductor stopped banner without null', !a.hidden && a.banner.includes('atta work') && !/null/.test(a.banner) && /detenido/.test(a.chip), a);

  // 1b. «Persona» (D3): filter built like the project one, remembered, applied to every view, the
  // rail, the counter and the stats; @login on cards and detail; «responde en el issue».
  const api = async () => (await (await fetch(`${URL0}api/jobs`)).json()).jobs;
  const jobsApi = await api();
  const ana = jobsApi.filter((j) => j.author === 'ana');
  const needs = (j) => ['needs-human', 'needs-info', 'awaiting-merge'].includes(j.stage);
  a = await c.ev(`const bar=document.getElementById('authors'); return {hidden:bar.hidden, btns:[...bar.querySelectorAll('button')].map(b=>b.textContent.trim()), pressed:[...bar.querySelectorAll('button')].filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.textContent.trim()), label:bar.getAttribute('aria-label'), chip:(document.querySelector('.row[data-id="${ID.human}"] .chip.who')||{}).textContent, inj:document.querySelectorAll('.chip.who b, .chip.who img, .row img, .row b').length, pwn:window.__pwn}`);
  check('author filter lists Todas and each author (case-insensitive order), only Todas pressed',
    a && !a.hidden && a.btns.join('|') === 'Todas|@<img src=x onerror=window.__pwn=9>|@ana|@Zoe' && a.pressed.join() === 'Todas' && a.label === 'Filtrar por persona', a);
  check('author on the card as text, hostile login never becomes markup', a && a.chip === '@ana' && a.inj === 0 && a.pwn === undefined, a);
  await c.click('#authors [data-author="ana"]');
  a = await c.until(`const ids=[...document.querySelectorAll('.row')].map(r=>r.dataset.id); return ids.length?{ids, stored:localStorage.getItem('atta-author-v1'), active:document.getElementById('s-active').textContent, human:document.getElementById('s-human').textContent, closed:document.getElementById('s-closed').textContent, pressed:[...document.querySelectorAll('#authors button')].filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.dataset.author)}:null`);
  const wantIds = ana.map((j) => j.id).sort().join();
  const wantNeeds = ana.filter(needs).length;
  check('author filter shows only that person\'s jobs and is remembered', a && a.ids.slice().sort().join() === wantIds && a.stored === 'ana' && a.pressed.join() === 'ana', { a, wantIds });
  check('author filter drives the counter and the stats',
    a && a.human === `+ ${wantNeeds} te necesitan` && a.active === String(ana.length - wantNeeds) && a.closed === 'sin cerrados', { a, wantNeeds });
  await c.goto('.row');
  a = await c.ev(`return {ids:[...document.querySelectorAll('.row')].map(r=>r.dataset.id).sort().join(), pressed:[...document.querySelectorAll('#authors button')].filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.dataset.author).join()}`);
  check('author filter survives a reload', a && a.ids === wantIds && a.pressed === 'ana', { a, wantIds });
  await c.click('#view-camino');
  a = await c.until(`const cards=[...document.querySelectorAll('.card')]; return cards.length?{ids:cards.map(k=>k.dataset.id).sort().join(), mini:document.querySelectorAll('#rail-list li:not(.empty-l)').length, railN:(document.querySelector('#rail-h .chip')||{}).textContent}:null`);
  check('author filter also filters Camino and its «te necesitan» rail',
    a && a.ids === wantIds && a.mini === wantNeeds && a.railN === String(wantNeeds), { a, wantIds, wantNeeds });
  await c.click('#view-mesa');
  await c.click('#authors [data-author=""]');
  a = await c.until(`return document.querySelectorAll('.row').length>${ana.length}?{n:document.querySelectorAll('.row').length,stored:localStorage.getItem('atta-author-v1')}:null`);
  check('Todas shows every job again', a && a.n > ana.length && a.stored === '', a);
  await c.click(sel(ID.human));
  a = await c.until(`const n=document.getElementById('who-note'); return n?{t:n.textContent, href:(n.querySelector('a')||{}).href, reply:!!document.getElementById('reply-text'), meta:(document.querySelector('.d-head .chip.who')||{}).textContent}:null`);
  check('needs-human detail: «@login responde en el issue» links to the issue and keeps the operator reply box',
    a && a.t === '@ana responde en el issue' && a.href === `https://github.com/colonia/tienda/issues/36` && a.reply && a.meta === '@ana', a);
  await c.click(sel(ID.info));
  a = await c.until(`const n=document.getElementById('who-note'); return n&&n.textContent.startsWith('@Zoe')?{t:n.textContent, reply:!!document.getElementById('reply-text')}:null`);
  check('needs-info detail also points to the issue', a && a.t === '@Zoe responde en el issue' && a.reply, a);
  await fresh(1440, 900);

  // 1c. S2 (header in one row, menus) at 13" and 15" laptops.
  for (const [w, h] of [[1280, 800], [1440, 900]]) {
    await fresh(w, h);
    a = await c.ev(`const t=document.getElementById('top'); const kids=[...t.querySelectorAll('.logo-claro,.ctx,.hd-ctl')].map(e=>e.getBoundingClientRect().top); return {h:t.getBoundingClientRect().height, tops:Math.max(...kids)-Math.min(...kids), ovf:document.scrollingElement.scrollWidth-innerWidth}`);
    check(`header is one row at ${w}x${h} (<= 64 px, no wrap)`, a && a.h <= 64 && a.ovf <= 0 && a.tops < 40, a);
  }
  await fresh(1280, 800);
  a = await c.ev(`const t=document.getElementById('authors-toggle'); const p=document.getElementById('authors'); return t?{exp:t.getAttribute('aria-expanded'), ctl:t.getAttribute('aria-controls'), txt:t.textContent, shown:p.getBoundingClientRect().height>0}:null`);
  check('author menu: toggle «Persona: Todas», closed, aria-controls the popover', a && a.exp === 'false' && a.ctl === 'authors' && /^Persona:\s*Todas/.test(a.txt) && !a.shown, a);
  await c.click('#authors-toggle');
  a = await c.ev(`const t=document.getElementById('authors-toggle'); return {exp:t.getAttribute('aria-expanded'), shown:document.getElementById('authors').getBoundingClientRect().height>0}`);
  check('author menu opens on click', a.exp === 'true' && a.shown, a);
  await c.press('Escape');
  a = await c.ev(`return {exp:document.getElementById('authors-toggle').getAttribute('aria-expanded'), focus:document.activeElement.id}`);
  check('Escape closes the menu and returns focus to its toggle', a.exp === 'false' && a.focus === 'authors-toggle', a);
  await c.click('#authors-toggle');
  await c.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 600, y: 600, button: 'left', clickCount: 1 });
  await c.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 600, y: 600, button: 'left', clickCount: 1 });
  a = await c.ev(`return document.getElementById('authors-toggle').getAttribute('aria-expanded')`);
  check('outside click closes the menu', a === 'false', a);
  await c.click('#authors [data-author="ana"]');
  a = await c.until(`const t=document.getElementById('authors-toggle'); return t.getAttribute('aria-expanded')==='false'&&/@ana/.test(t.textContent)?t.textContent:null`);
  check('selecting closes the menu and the toggle shows the person', a, a);
  await c.click('#authors-toggle'); await c.click('#authors [data-author=""]');

  // 1d. S3/S4: the conductor chip opens a popover; the theme button is an icon with its text as name.
  a = await c.ev(`const t=document.getElementById('conductor-toggle'); const th=document.getElementById('theme'); return {t:!!t&&t.contains(document.getElementById('conductor-chip')), exp:t&&t.getAttribute('aria-expanded'), strip:!document.getElementById('conductor-banner').hidden && !!document.getElementById('conductor-banner').closest('#strips'), theme:th.textContent, icon:th.querySelector('[aria-hidden]')&&th.querySelector('[aria-hidden]').textContent}`);
  check('conductor chip lives in a toggle; the stopped strip stays in #strips; theme has icon + name', a && a.t && a.exp === 'false' && a.strip && /Tema oscuro/.test(a.theme) && a.icon === '☾', a);
  await c.click('#conductor-toggle');
  a = await c.ev(`const p=document.getElementById('conductor-pop'); return {shown:p.getBoundingClientRect().height>0, txt:p.textContent}`);
  check('conductor popover shows the single conductor state line', a.shown && /detenido/.test(a.txt), a);
  await c.press('Escape');

  // 1e. S7: Datos as a strip right under the head; the timeline takes the full width.
  await c.click(sel(ID.merge));
  a = await c.until(`const f=document.querySelector('#detail .facts-strip'); const hd=document.querySelector('#detail .d-head'); const tl=document.getElementById('arts'); if(!f||!hd||!tl) return null; const fb=f.getBoundingClientRect(), hb=hd.getBoundingClientRect(), bb=document.querySelector('#detail .d-body').getBoundingClientRect(), tb=tl.getBoundingClientRect(); return {gap:fb.top-hb.bottom, fh:fb.height, tlw:tb.width, bw:bb.width, pairs:f.querySelectorAll('dt').length}`);
  check('detail: Datos strip right under the head, timeline full width', a && a.gap >= -1 && a.gap <= 2 && a.fh < 90 && a.pairs >= 5 && a.tlw / a.bw > 0.85, a);
  await fresh(1440, 900);

  // 2. Selection is shared across views; view choice persists.
  await c.click(sel(ID.human)); await c.until(`return document.getElementById('d-title').textContent==='Cifrar tokens de sesión'`);
  await c.click('#view-camino');
  a = await c.until(`const k=document.querySelector('.card${sel(ID.human)}'); return k&&k.classList.contains('sel')?{title:document.getElementById('d-title').textContent,hash:location.hash,stored:localStorage.getItem('atta-view'),detail:document.getElementById('board').dataset.detail}:null`);
  check('selection is shared across views', a && a.title === 'Cifrar tokens de sesión' && a.hash === '#job=' + ID.human && a.detail === 'open', a);
  await c.goto('.card');
  a = await c.ev(`return document.getElementById('view-camino').getAttribute('aria-pressed')`);
  check('view switch persists across reload', a === 'true', a);

  // 3. ✕ closes the detail and returns focus to the card.
  await fresh(1440, 900, 'camino');
  await c.click('.card' + sel(ID.human)); await c.until(`return document.getElementById('board').dataset.detail==='open'`);
  await c.click('#d-close');
  a = await c.until(`return document.getElementById('board').dataset.detail==='closed'?{hash:location.hash,focus:(${D})(document.activeElement)}:null`);
  check('✕ closes the detail and returns focus to the card', a && a.hash === '' && a.focus === 'button[card-' + ID.human + ']', a);

  // 4. Camino rail collapses to 64px.
  await fresh(1440, 900, 'camino');
  await c.click('#rail-t');
  a = await c.until(`const w=Math.round(document.getElementById('rail').getBoundingClientRect().width); return w===64?{w,mini:[...document.querySelectorAll('.mini .btn')].map(b=>b.textContent),stored:localStorage.getItem('atta-rail')}:null`);
  check('camino rail collapses to 64px with #n shortcuts', a && a.mini.length > 0 && a.mini.every((x) => /^#\d+$/.test(x)) && a.stored === 'closed', a);

  // 5. Reply error keeps text (needs-info, issue missing in fake gh).
  await fresh(1440, 900, 'mesa');
  await c.click(sel(ID.info));
  await c.until(`return !!document.getElementById('reply-text')`);
  await c.ev(`document.getElementById('reply-text').focus()`); await c.type('Incluye solo los activos.');
  await c.ev(`document.getElementById('reply-send').click()`);
  a = await c.until(`const m=document.getElementById('reply-msg'); return m.className.includes('err')?{msg:m.textContent,val:document.getElementById('reply-text').value,dis:document.getElementById('reply-send').disabled}:null`);
  check('reply error keeps the text and allows retry', a && a.val === 'Incluye solo los activos.' && !a.dis && a.msg.length > 5, a);

  // 6. Reply success (needs-human): feedback written, job back to build.
  await c.click(sel(ID.human));
  await c.until(`return document.getElementById('d-title').textContent==='Cifrar tokens de sesión' && !!document.getElementById('reply-text')`);
  await c.ev(`document.getElementById('reply-text').focus()`); await c.type('Doble escritura durante dos semanas.');
  await c.ev(`document.getElementById('reply-send').click()`);
  a = await c.until(`const m=document.getElementById('reply-msg'); return m.className.includes('ok')?m.textContent:null`);
  const fb = fs.readdirSync(`${JOBS}/${ID.human}`).filter((f) => /^feedback-/.test(f));
  const stage = JSON.parse(fs.readFileSync(`${JOBS}/${ID.human}/job.json`, 'utf8')).stage;
  check('reply success writes feedback and moves the job to build', /Respuesta guardada/.test(a || '') && fb.length >= 1 && stage === 'build', { a, fb, stage });

  // 7. Typed text, focus and selection survive a poll that repaints the list.
  await c.click(sel(ID.human2));
  await c.until(`return document.getElementById('d-title').textContent.startsWith('Revisar la política') && !!document.getElementById('reply-text')`);
  await c.ev(`document.getElementById('reply-text').focus()`); await c.type('Borrador largo para el sondeo');
  await c.ev(`const t=document.getElementById('reply-text'); t.setSelectionRange(3,9); window.__ta=t;`);
  const jp = `${JOBS}/${ID.merge}/job.json`; const j = JSON.parse(fs.readFileSync(jp, 'utf8')); j.cost_usd = 9.99; fs.writeFileSync(jp, JSON.stringify(j, null, 2));
  a = await c.until(`return document.querySelector('${sel(ID.merge)}').textContent.includes('9.99')?(()=>{const t=document.getElementById('reply-text');return {same:t===window.__ta,val:t.value,focus:document.activeElement===t,s:t.selectionStart,e:t.selectionEnd}})():null`, 20000);
  check('typed text survives a poll repaint', a && a.same && a.val === 'Borrador largo para el sondeo' && a.focus && a.s === 3 && a.e === 9, a);

  // 8. Reader: modal with tabs; Esc returns focus.
  await c.ev(`document.getElementById('d-read').focus()`);
  await c.press('Enter');
  a = await c.until(`const r=document.getElementById('reader'); if(r.hidden) return null; const d=r.querySelector('.reader'); return {role:d.getAttribute('role'),modal:d.getAttribute('aria-modal'),tabs:[...document.querySelectorAll('.r-tabs .btn')].map(b=>b.textContent),inert:document.getElementById('top').inert&&document.getElementById('board').inert}`);
  check('reader opens as a modal with tabs', a && a.role === 'dialog' && a.modal === 'true' && a.inert && a.tabs.join() === 'Lectura,Línea de tiempo,Modelos y costo', a);
  await c.press('Escape');
  a = await c.until(`return document.getElementById('reader').hidden?{focus:(${D})(document.activeElement),inert:document.getElementById('top').inert}:null`);
  check('Esc closes the reader and returns focus to Leer', a && a.focus === 'button#d-read[d-read]' && !a.inert, a);

  // 9. Hostile Markdown renders as text.
  await c.click(sel(ID.hostile));
  await c.until(`return !!document.getElementById('d-read') && document.getElementById('d-title').textContent.startsWith('Título hostil')`);
  await c.ev(`document.getElementById('d-read').click()`);
  a = await c.until(`const m=document.querySelector('#r-body .md'); return m?{pwn:window.__pwn,scripts:m.querySelectorAll('script').length,imgs:m.querySelectorAll('img').length,onerror:m.querySelectorAll('[onerror]').length,text:m.textContent,anchors:[...m.querySelectorAll('a')].map(x=>x.getAttribute('href'))}:null`);
  check('hostile markdown renders as text, only http(s) links', a && a.pwn === undefined && a.scripts === 0 && a.imgs === 0 && a.onerror === 0 &&
    a.text.includes('<script>window.__pwn=1</script>') && a.anchors.length === 1 && a.anchors[0].startsWith('https://example.org/x') && a.text.includes('javascript:window.__pwn=3'), a);
  await c.press('Escape');
  await c.until(`return document.getElementById('reader').hidden`);

  // 10. 390 px: list and detail are two screens with Volver.
  await fresh(390, 844, 'mesa');
  a = await c.ev(`const bar=document.getElementById('mbar'); const r=bar&&bar.getBoundingClientRect(); const cs=bar&&getComputedStyle(bar); const last=document.querySelector('#v-mesa .row:last-child'); return {ovf:document.scrollingElement.scrollWidth-innerWidth, pos:cs&&cs.position, bottom:r&&Math.round(innerHeight-r.bottom), h:r&&r.height, pre:(document.querySelector('#authors-toggle .pre')||{}).offsetWidth, pb:parseFloat(getComputedStyle(document.body).paddingBottom), btn:Math.min(...[...bar.querySelectorAll('button')].filter(b=>b.offsetWidth).map(b=>b.getBoundingClientRect().height)), sw:!!bar.querySelector('#view-camino')}`);
  check('390px list: no horizontal overflow, bottom bar with menus and Mesa/Camino, 44px targets', a && a.ovf <= 0 && a.pos === 'fixed' && a.bottom === 0 && a.pre === 0 && a.pb >= 56 && a.btn >= 44 && a.sw, a);
  await c.click('#authors-toggle');
  a = await c.ev(`const p=document.getElementById('authors').getBoundingClientRect(); const b=document.getElementById('mbar').getBoundingClientRect(); return {w:Math.round(p.width), iw:document.documentElement.clientWidth, above:p.bottom<=b.top+1}`);
  // Full width of the visible viewport: a fixed menu stops at a classic scrollbar (15px on
  // Linux/Windows CI), so compare to clientWidth, not innerWidth, which includes it.
  check('390px: menu opens upward, full width', a.w >= a.iw - 2 && a.above, a);
  await c.press('Escape');
  await c.click(sel(ID.merge));
  a = await c.until(`return document.getElementById('d-title').textContent.startsWith('Corregir')?{list:document.getElementById('v-mesa').offsetParent===null,detail:getComputedStyle(document.getElementById('detail')).display,back:getComputedStyle(document.getElementById('d-back')).display,ovf:document.scrollingElement.scrollWidth-innerWidth}:null`);
  check('390px detail is its own screen with Volver', a && a.list && a.detail === 'flex' && /flex/.test(a.back) && a.ovf <= 0, a);
  await c.click('#d-back');
  a = await c.ev(`const s=document.getElementById('stagebar'); return {oy:getComputedStyle(s).overflowX, wrap:getComputedStyle(s).flexWrap}`);
  check('390px stage bar is one scrollable row', a.wrap === 'nowrap' && a.oy === 'auto', a);
  a = await c.until(`return document.getElementById('v-mesa').offsetParent!==null?{focus:(${D})(document.activeElement)}:null`);
  check('390px Volver returns to the list with focus on the row', a && a.focus === 'button[row-' + ID.merge + ']', a);

  // 10b. T7 (S9): the «te necesita» panel says what is asked and why, per cause, with buttons.
  const SHOTS = process.env.ATTA_SHOTS;
  const shot = async (name) => {
    if (!SHOTS) return;
    fs.mkdirSync(SHOTS, { recursive: true });
    const r = await c.send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(`${SHOTS}/${name}.png`, Buffer.from(r.data, 'base64'));
  };
  const panel = (id) => c.until(`const h=document.querySelector('.need-h'); const d=document.getElementById('d-title'); if(!h || !d || d.textContent==='' ) return null; const rows=[...document.querySelectorAll('.act-row button')].map(b=>b.textContent); return {job:document.getElementById('detail').querySelector('.meta.mono')?.textContent, head:h.textContent, q:document.getElementById('reply-q').textContent, detail:(document.querySelector('[data-act=read-file]')||{}).textContent||null, actions:rows, ta:!!document.getElementById('reply-text'), guide:(document.getElementById('reply-guide')||{}).textContent||null, label:(document.querySelector('.reply-l')||{}).textContent||null, why:(document.querySelector('.need-why')||{}).textContent||null}`);
  await fresh(1440, 900, 'mesa');
  await c.click(sel(ID.merge61)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Fusionar')`);
  a = await panel();
  check('panel: merge failed', a && a.head === '⚑ Te necesita · El merge falló' && /conflicto en export\/pdf\.py/.test(a.q) && a.detail === 'Detalle: merge.md' && a.actions.join() === 'Rechazar el job' && a.ta && /Cortadora/.test(a.label), a);
  await shot('1-merge-fallo');
  a = await c.ev(`const t=document.getElementById('reply-text'); const l=document.querySelector('.reply-l').textContent; return {aria:t.getAttribute('aria-label')===l, ph:t.placeholder===l, noRetry:!/Reintentar la entrega/.test(l)}`);
  check('panel: textarea aria-label and placeholder are the reply label', a && a.aria && a.ph && a.noRetry, a);
  await c.click('[data-act=read-file]');
  a = await c.until(`const r=document.getElementById('reader'); const b=document.getElementById('r-body'); return !r.hidden && b && /MERGE: FAIL|conflicto en export/.test(b.textContent)?b.textContent.length:null`);
  check('panel: Detalle opens the artifact in the reader', a, a);
  await c.press('Escape'); await c.until(`return document.getElementById('reader').hidden`);

  await c.click(sel(ID.reina)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Migrar')`);
  a = await panel();
  check('panel: Reina question', a && /La Reina necesita una decisión/.test(a.head) && a.q === '¿Aplicamos la migración en producción esta semana?' && /migrations\/004\.sql/.test(a.why) && a.detail === 'Detalle: decision.md' && a.ta, a);
  await shot('2-reina-pregunta');

  await c.click(sel(ID.rondas)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Validar')`);
  a = await panel();
  check('panel: rounds exhausted', a && /Se acabaron las rondas/.test(a.head) && /Fallan 2 tests/.test(a.q) && a.detail === 'Detalle: round-3/checks.md' && /Tres rondas/.test(a.why), a);
  await shot('3-rondas-agotadas');

  await c.click(sel(ID.filtro)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Agregar')`);
  a = await panel();
  check('panel: Filtro config has retry, no reply box', a && /El Filtro está mal configurado/.test(a.head) && /tests/.test(a.q) && a.actions.join() === 'Reintentar el Filtro,Rechazar el job' && !a.ta && /Reintentar el Filtro/.test(a.guide), a);
  await shot('4-filtro-config');

  // Confirm step: cancel changes nothing; confirming rejects and records the event.
  await c.click(sel(ID.reina)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Migrar')`);
  await panel();
  await c.click('#act-reject');
  a = await c.until(`const t=document.getElementById('act-confirm-t'); return t?{t:t.textContent,focus:document.activeElement.id}:null`);
  check('confirm: asks before acting and focuses Cancelar', a && /rechazar|rechazas/i.test(a.t) && a.focus === 'act-no', a);
  await c.click('#act-no');
  a = await c.until(`return document.getElementById('act-reject')?{focus:document.activeElement.id,confirm:!!document.getElementById('act-confirm-t')}:null`);
  const st0 = JSON.parse(fs.readFileSync(`${JOBS}/${ID.reina}/job.json`, 'utf8')).stage;
  check('confirm: Cancelar changes nothing', a && a.focus === 'act-reject' && !a.confirm && st0 === 'needs-human', { a, st0 });
  await c.click('#act-reject'); await c.until(`return !!document.getElementById('act-yes')`);
  await c.click('#act-yes');
  a = await c.until(`const m=document.getElementById('act-msg'); return m&&m.className.includes('ok')?{msg:m.textContent,role:m.getAttribute('role'),live:m.getAttribute('aria-live')}:null`);
  const st1 = JSON.parse(fs.readFileSync(`${JOBS}/${ID.reina}/job.json`, 'utf8')).stage;
  const ev1 = fs.readFileSync(`${JOBS}/${ID.reina}/events.jsonl`, 'utf8').trim().split('\n').map((l) => JSON.parse(l)).pop();
  check('confirm: reject moves the job to rejected and announces it', a && /rechazado/i.test(a.msg) && a.role === 'status' && a.live === 'polite' && st1 === 'rejected' && ev1.from === 'needs-human' && ev1.to === 'rejected', { a, st1, ev1 });

  await c.click(sel(ID.filtro)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Agregar')`);
  await panel();
  await c.click('#act-retry-gate'); await c.until(`return !!document.getElementById('act-yes')`);
  await c.click('#act-yes');
  a = await c.until(`const m=document.getElementById('act-msg'); return m&&m.className.includes('ok')?m.textContent:null`);
  const st2 = JSON.parse(fs.readFileSync(`${JOBS}/${ID.filtro}/job.json`, 'utf8')).stage;
  check('confirm: retry-gate sends the job back to gate and says who runs it', /conductor/.test(a || '') && st2 === 'gate', { a, st2 });

  // 10c. Optional screenshots of the responsive layout (ATTA_SHOTS).
  for (const [w, h, name] of [[1280, 800, '5-laptop-1280'], [1440, 900, '6-laptop-1440'], [390, 844, '7-phone']]) {
    await fresh(w, h, 'mesa');
    await shot(name + '-lista');
    await c.click(sel(ID.merge)); await c.until(`return document.getElementById('d-title').textContent.startsWith('Corregir')`);
    await shot(name + '-detalle');
  }

  // 11. Offline chip + draft kept (last: kills the server).
  await fresh(1440, 900, 'mesa');
  await c.click(sel(ID.human2));
  await c.until(`return !!document.getElementById('reply-text')`);
  await c.ev(`document.getElementById('reply-text').focus()`); await c.type('Respuesta sin red');
  process.kill(Number(process.env.ATTA_SERVER_PID), 'SIGKILL');
  a = await c.until(`const l=document.getElementById('live'); return /^⚠ Sin conexión/.test(l.textContent)?{cls:l.className,strip:document.getElementById('conn-strip').hidden,rows:document.querySelectorAll('.row').length}:null`, 25000);
  check('offline chip shown and data kept', a && a.cls.includes('warn') && !a.strip && a.rows > 3, a);
  await c.ev(`document.getElementById('reply-send').click()`);
  a = await c.until(`const m=document.getElementById('reply-msg'); return m.className.includes('err')?{msg:m.textContent,val:document.getElementById('reply-text').value}:null`);
  check('offline reply stays as a draft', a && /Sin conexión: no se envió/.test(a.msg) && a.val === 'Respuesta sin red', a);
}

// Machine mode (`atta-board --machine`, two projects «alfa» and «beta» with the same fixture jobs).
// Env: ATTA_MACHINE=1, ATTA_JOBS_ALFA, ATTA_JOBS_BETA.
async function runMachine() {
  c = (await connect()).api;
  const JA = process.env.ATTA_JOBS_ALFA, JB = process.env.ATTA_JOBS_BETA;
  const KEY = 'atta-project-v2';
  const MERGED = '31-exportar-pedidos-a-csv';
  const rowChips = `[...document.querySelectorAll('.row .chip.proj')].map(x=>x.textContent)`;
  const pressed = `[...document.querySelectorAll('#projects button')].filter(b=>b.getAttribute('aria-pressed')==='true').map(b=>b.textContent.trim())`;
  await fresh(1440, 900, 'mesa');
  let a = await c.ev(`const bar=document.getElementById('projects'); return {hidden:bar.hidden, btns:[...bar.querySelectorAll('button')].map(b=>b.textContent.trim()), pressed:${pressed}, chips:${rowChips}, lines:[...document.querySelectorAll('#conductor-banner .cline')].map(x=>x.textContent), chip:document.getElementById('conductor-chip').textContent}`);
  check('machine: project filter lists Todos and each project, only Todos pressed', a && !a.hidden && a.btns.join() === 'Todos,alfa,beta,all' && a.pressed.join() === 'Todos', a);
  const count = (n) => (a ? a.chips.filter((x) => x === n).length : -1);
  check('machine: every card shows its project', a && a.chips.length > 9 && count('alfa') > 0 && count('alfa') === count('beta') && count('beta') === count('all'), a);
  check('machine: one conductor line per project', a && a.lines.length === 3 && /^alfa/.test(a.lines[0]) && /^beta/.test(a.lines[1]) && !/null/.test(a.lines.join()) && /Conductores 0 de 3/.test(a.chip), a);
  a = await c.ev(`const t=document.getElementById('projects-toggle'); const dots=[...document.querySelectorAll('#projects button[data-project] .dot')].map(d=>d.parentElement.dataset.project+':'+d.className+':'+d.parentElement.title); return {txt:t&&t.textContent, exp:t&&t.getAttribute('aria-expanded'), ctl:t&&t.getAttribute('aria-controls'), dots, popShown:document.getElementById('projects').getBoundingClientRect().height>0, lines:document.getElementById('conductor-banner').closest('#conductor-pop')?1:0, bannerShown:document.getElementById('conductor-banner').getBoundingClientRect().height>0}`);
  check('machine: project menu toggle, state dots with title, conductor lines in the popover', a && /^Proyecto:\s*Todos/.test(a.txt) && a.exp === 'false' && a.ctl === 'projects' && !a.popShown && a.dots.length === 3 && a.dots.every((d) => /hollow/.test(d) && /detenido/.test(d)) && a.lines === 1 && !a.bannerShown, a);
  const activeAll = await c.ev(`return Number(document.getElementById('s-active').textContent)`);

  await c.click('#projects [data-project="beta"]');
  a = await c.until(`const chips=${rowChips}; return chips.length&&chips.every(x=>x==='beta')?{n:chips.length,stored:localStorage.getItem('${KEY}'),pressed:${pressed}}:null`);
  check('machine: the filter hides the other projects and is remembered', a && a.stored === 'beta' && a.pressed.join() === 'beta', a);
  const activeBeta = await c.ev(`return Number(document.getElementById('s-active').textContent)`);
  check('machine: the stats cards follow the filter', activeBeta > 0 && activeAll === 3 * activeBeta, { activeAll, activeBeta });
  await c.goto('.row');
  a = await c.until(`const chips=${rowChips}; return chips.length&&chips.every(x=>x==='beta')?true:null`);
  check('machine: the filter survives a reload', a, a);

  // «mergeado a X» uses the job's own project branch (beta: trunk; alfa: develop).
  await c.click('[data-act="closed-toggle"]');
  a = await c.until(`const r=document.querySelector('.row[data-id="beta/${MERGED}"]'); return r?r.textContent:null`);
  check('machine: merged label uses the project branch', /mergeado a trunk/.test(a || ''), a);
  await c.click('#projects [data-project="alfa"]');
  a = await c.until(`const r=document.querySelector('.row[data-id="alfa/${MERGED}"]'); return r?r.textContent:null`);
  check('machine: another project keeps its own branch', /mergeado a develop/.test(a || ''), a);

  // «Persona» composes with the project filter (D3).
  await c.click('#projects [data-project="beta"]');
  await c.click('#authors [data-author="ana"]');
  a = await c.until(`const r=[...document.querySelectorAll('.row')]; return r.length?{ids:r.map(x=>x.dataset.id).sort(), n:r.length, chips:[...document.querySelectorAll('.row .chip.proj')].map(x=>x.textContent)}:null`);
  check('machine: author and project filters compose', a && a.ids.join() === `beta/${ID.human},beta/${ID.human2}` && a.chips.every((x) => x === 'beta'), a);
  await c.click('#authors [data-author=""]');
  await c.click('#projects [data-project=""]');

  // A project named «all» is isolated by its own button, never confused with Todos.
  await c.click('#projects [data-project="all"]');
  a = await c.until(`const chips=${rowChips}; return chips.length&&chips.every(x=>x==='all')?{n:chips.length,pressed:${pressed}}:null`);
  check('machine: a project named «all» can be isolated', a && a.pressed.join() === 'all', a);

  // A deep link opens its job even when the stored filter is another project.
  await c.ev(`localStorage.setItem('${KEY}','beta'); history.replaceState(null,'','#job=alfa/${ID.human}'); location.reload();`);
  await sleep(300);
  a = await c.until(`const r=document.querySelector('.row.sel'); return r&&document.getElementById('d-title').textContent==='Cifrar tokens de sesión'?{id:r.getAttribute('data-id'),pressed:${pressed}}:null`, 20000);
  check('machine: a #job=project/id link opens even under another filter', a && a.id === `alfa/${ID.human}` && a.pressed.join() === 'alfa', a);

  await c.click('#projects [data-project=""]');
  await c.until(`return document.querySelector('.row[data-id="alfa/${ID.human}"]')`);
  await c.click(`.row[data-id="beta/${ID.human}"]`);
  a = await c.until(`return document.getElementById('d-title').textContent==='Cifrar tokens de sesión' && document.querySelector('#detail .chip.proj') ? document.querySelector('#detail .chip.proj').textContent : null`);
  check('machine: the detail names the project', a === 'beta', a);
  await c.until(`return !!document.getElementById('reply-text')`);
  await c.ev(`document.getElementById('reply-text').focus()`); await c.type('Doble escritura durante dos semanas.');
  await c.ev(`document.getElementById('reply-send').click()`);
  a = await c.until(`const m=document.getElementById('reply-msg'); return m.className.includes('ok')?m.textContent:null`);
  const stageOf = (dir) => JSON.parse(fs.readFileSync(`${dir}/${ID.human}/job.json`, 'utf8')).stage;
  const fbs = (dir) => fs.readdirSync(`${dir}/${ID.human}`).filter((f) => /^feedback-/.test(f));
  check('machine: the reply reaches the job of the named project only',
    /Respuesta guardada/.test(a || '') && stageOf(JB) === 'build' && fbs(JB).length === 1 && stageOf(JA) === 'needs-human' && fbs(JA).length === 0,
    { a, beta: stageOf(JB), alfa: stageOf(JA), fbB: fbs(JB), fbA: fbs(JA) });

  // Reading an artifact asks the right project.
  await c.click('#projects [data-project="alfa"]');
  await c.click(`.row[data-id="alfa/${ID.hostile}"]`);
  await c.until(`return !!document.getElementById('d-read')`);
  await c.click('#d-read');
  a = await c.until(`const b=document.getElementById('r-body'); return b&&b.textContent.length>20?document.getElementById('r-meta').textContent:null`);
  check('machine: the reader opens the artifact of the selected project', /^alfa · /.test(a || ''), a);
}

try { await (process.env.ATTA_MACHINE ? runMachine() : run()); } catch (e) { results.push({ name: 'script error', ok: false, detail: String(e && e.stack || e) }); }
console.log('RESULT:' + JSON.stringify(results));
process.exit(0);
