// Used by check.py: opens the page, runs its own formulas on the questions in ASK.json and prints the answers; then uses every control
// at several widths, light and dark, and lists script errors, broken values, cut-off or tiny text and anything wider than the screen.
//   node guide/check.js PAGE.html ASK.json
const { chromium } = require('playwright'), path = require('path'), fs = require('fs');
const [, , page, ask] = process.argv, SIZES = [[360, 'dark'], [390, 'light'], [768, 'dark'], [1024, 'light'], [1280, 'dark'], [1600, 'light']];
(async () => {
  const browser = await chromium.launch(), bad = new Set(), counts = {}, file = 'file://' + path.resolve(page);
  const open = async (w, theme) => {
    const phone = w < 700, c = await browser.newContext({ viewport: { width: w, height: 850 }, colorScheme: theme, isMobile: phone, hasTouch: phone }), p = await c.newPage();
    p.on('pageerror', e => bad.add(`${w}: script error: ${e.message}`)); p.on('console', m => { if (m.type() === 'error') bad.add(`${w}: ${m.text()}`); });
    await p.goto(file); return p;
  };
  const p0 = await open(1280, 'dark');
  const got = await p0.evaluate(q => {
    const T = window.T, n = T.SPY.n, ind = {};
    for (const [k, m] of q.ind) ind[k + m] = k === 'rsi' ? T.IND.rsi(T.D.avgo.lab, m).v : k === 'vwap' ? T.IND.vwap(T.D.avgo.lab).v : k === 'st' ? T.IND.st(T.D.avgo.lab, m, 3).map(x => x && x.dir) : T.IND[k](T.D.avgo.lab, m);
    return { spy: Array.from({ length: n - 200 }, (_, i) => { const w = T.SPY.why(i + 200, 200); return +(w.avg || w.turn || w.year); }).join(''), spreads: q.spreads.map(T.spread), ind,
      coins: q.coins.map(c => T.breakout(c, 100).map(t => [t.a, t.b, t.g, t.why])), gate: T.GATE.map(Number).join(''),
      measures: Object.fromEntries(Object.entries(T.RES).map(([k, f]) => { const r = f(), m = T.measure(r.rule, r.per), h = T.measure(r.hold, r.per); return [k, [m, h].map(x => [x.total, x.cagr, x.dd, x.sharpe])]; })),
      scores: T.ranked(T.D.rank.trained).map(x => [x.r[0], x.s]), hits: ['small', 'crypto'].map(k => T.hits(k)) };
  }, JSON.parse(fs.readFileSync(ask)));
  const look = () => {
    const W = document.documentElement.clientWidth, out = [], seen = e => { const r = e.getBoundingClientRect(); return r.width && r.height ? r : null; };
    if (document.documentElement.scrollWidth > W) out.push(`the page is ${document.documentElement.scrollWidth} px wide`);
    for (const e of document.querySelectorAll('main *')) { const r = seen(e); if (r && r.right > W + 1 && !e.closest('.scroll,.seg,.fx,svg,.tip')) out.push(`${e.closest('.tool,.sec')?.id}: ${e.tagName}.${e.className} sticks out to ${Math.round(r.right)}`); }
    for (const e of document.querySelectorAll('.pic svg')) { const b = e.getBoundingClientRect(); for (const t of e.querySelectorAll('text')) { const r = t.getBoundingClientRect(); if (r.width && (r.left < b.left - 3 || r.right > b.right + 3)) out.push(`${e.closest('.tool').id}: chart text cut off: ${t.textContent}`); } }
    for (const e of document.querySelectorAll('.scroll')) if (W >= 1200 && e.scrollWidth > e.clientWidth + 1) out.push(`${e.closest('.tool,.sec').id}: table wider than its block`);
    for (const e of document.querySelectorAll('.fx')) if (e.scrollWidth > e.clientWidth + 1) out.push(`${e.closest('.tool,.sec').id}: formula wider than its block: ${e.textContent.slice(0, 40)}`);
    const t = document.querySelector('main').innerText.match(/.{0,30}\b(undefined|NaN|null|Infinity|Invalid Date|\[object).{0,20}/g); if (t) out.push('broken value: ' + t.slice(0, 2).join(' / '));
    for (const e of document.querySelectorAll('main button, main input, main summary, .links a')) { const r = seen(e.type === 'checkbox' ? e.closest('label') : e); if (r && r.height < 34) out.push(`${e.closest('.tool,.sec,nav')?.id || 'nav'}: too small to tap: ${(e.textContent || e.type).slice(0, 30)} ${Math.round(r.height)} px`); }
    return [...new Set(out)].slice(0, 12);
  };
  await Promise.all(SIZES.map(async ([w, theme]) => {
    const p = await open(w, theme), n = { buttons: 0, sliders: 0, boxes: 0 }; for (const x of await p.evaluate(look)) bad.add(`${w} ${theme}: ${x}`);
    for (const id of await p.$$eval('.tool', t => t.map(e => e.id))) {
      const r = await p.evaluate(async ([id, code]) => {
        const look = new Function('return ' + code)(), host = document.getElementById(id), n = { buttons: 0, sliders: 0, boxes: 0 }, out = new Set(), note = s => look().forEach(x => out.add(`${x} (after ${s})`)), nap = () => new Promise(r => setTimeout(r, 0));
        const buttons = [...host.querySelectorAll('.ctl button, .steps button, .rank button, .pickb, .wire button, .row button')];
        for (let i = 0; i < buttons.length; i++) { const now = [...host.querySelectorAll('.ctl button, .steps button, .rank button, .pickb, .wire button, .row button')], b = now[i]; if (!b || b.disabled) continue; const t = b.textContent || b.ariaLabel; b.click(); n.buttons++; if (/^(Play|Play again)$/.test(t)) { await new Promise(r => setTimeout(r, 700)); [...host.querySelectorAll('button')].find(x => x.textContent === 'Pause')?.click(); } note(`"${t}"`); if (i % 8 === 0) await nap(); }
        for (const x of host.querySelectorAll('input[type=range]')) for (const f of [0, 1, .37]) { if (!x.offsetParent) continue; x.value = +x.min + (x.max - x.min) * f; x.dispatchEvent(new Event('input', { bubbles: true })); n.sliders++; note(`slider ${x.closest('.sl').querySelector('.lb').textContent} ${f}`); }
        for (const x of host.querySelectorAll('input[type=checkbox]')) for (let k = 0; k < 2; k++) { x.click(); n.boxes++; note('box ' + x.parentElement.textContent); }
        for (const x of host.querySelectorAll('.pic rect[fill=transparent]')) { const r = x.getBoundingClientRect(); for (const f of [.02, .5, .98]) x.dispatchEvent(new PointerEvent('pointermove', { clientX: r.left + r.width * f, clientY: r.top + 30, bubbles: true })); }
        note('moving over the charts'); return { n, out: [...out] };
      }, [id, look.toString()]);
      for (const k in n) n[k] += r.n[k]; r.out.slice(0, 5).forEach(x => bad.add(`${w} ${theme}: ${x}`));
    }
    counts[w + ' ' + theme] = n;
  }));
  await browser.close(); console.log(JSON.stringify({ got, bad: [...bad], counts }));
})();
