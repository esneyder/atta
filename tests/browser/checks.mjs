// Browser contract checks for the hormiguero. Node >= 22 (global WebSocket), no npm deps.
// Env: ATTA_URL, ATTA_CDP_PORT, ATTA_JOBS, ATTA_SERVER_PID. Prints one line: RESULT:<json>.
import fs from 'node:fs';
const URL0 = process.env.ATTA_URL, CDP = process.env.ATTA_CDP_PORT, JOBS = process.env.ATTA_JOBS;
const ID = { human: '36-cifrar-tokens-de-sesion', human2: '53-politica-reintentos', info: '38-exportar-costo-csv',
  merge: '39-redondeo-carrito', hostile: '43-hostil' };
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
  await c.click(sel(ID.merge));
  a = await c.until(`return document.getElementById('d-title').textContent.startsWith('Corregir')?{list:document.getElementById('v-mesa').offsetParent===null,detail:getComputedStyle(document.getElementById('detail')).display,back:getComputedStyle(document.getElementById('d-back')).display,ovf:document.scrollingElement.scrollWidth-innerWidth}:null`);
  check('390px detail is its own screen with Volver', a && a.list && a.detail === 'flex' && /flex/.test(a.back) && a.ovf <= 0, a);
  await c.click('#d-back');
  a = await c.until(`return document.getElementById('v-mesa').offsetParent!==null?{focus:(${D})(document.activeElement)}:null`);
  check('390px Volver returns to the list with focus on the row', a && a.focus === 'button[row-' + ID.merge + ']', a);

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

try { await run(); } catch (e) { results.push({ name: 'script error', ok: false, detail: String(e && e.stack || e) }); }
console.log('RESULT:' + JSON.stringify(results));
process.exit(0);
