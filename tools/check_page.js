// Opens every view of a rendered page (tools/preview.py or tools/live_page.py) at ten screen widths and reports:
// script errors, broken values (undefined, NaN), a page wider than the screen, cut-off texts and tables, rules without a description.
//   node tools/check_page.js /path/page.html          exit code 1 if anything is wrong
const { chromium } = require('playwright'), path = require('path');
const VIEWS = ['v=market', 'v=market&m=small', ...['all', 'trending_5min', 'small', 'small_5min', 'daily', 'options', 'crypto'].map(b => 'v=trade&b=' + b),
  ...['trending_5min', 'small', 'daily', 'options', 'crypto'].map(r => 'v=strat&r=' + r)];
const WIDTHS = [360, 390, 430, 600, 768, 941, 1024, 1280, 1440, 1920], wait = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const file = 'file://' + path.resolve(process.argv[2]), browser = await chromium.launch(), bad = new Set(), todo = [...WIDTHS];
  const look = () => {
    const page = Math.max(document.documentElement.scrollWidth, innerWidth), cut = e => e.offsetParent && e.scrollWidth > e.clientWidth + 1, all = s => [...document.querySelectorAll(s)];
    return { page, texts: all('#mkttxt,.bot small,.bot .v,.tile .v,.tile .l,.pill,.b h2').filter(cut).map(e => e.textContent), blocks: all('#view > *').length,
      tables: innerWidth < 1200 ? [] : all('.tscroll').filter(cut).map(e => (e.closest('.b').querySelector('h2') || e).textContent.slice(0, 40)),
      values: (document.body.innerText.match(/.{0,30}\b(undefined|NaN|null|Infinity|Invalid Date|\[object).{0,20}/g) || []).slice(0, 3), plain: all('.about').filter(e => !e.querySelector('b')).length };
  };
  const one = async w => {
    const mobile = w < 900, ctx = await browser.newContext({ viewport: { width: w, height: 800 }, isMobile: mobile, hasTouch: mobile }), p = await ctx.newPage();
    p.on('pageerror', e => bad.add(`${w}: script error: ${e.message}`));
    await p.goto(file);
    for (const v of VIEWS) {
      await p.evaluate(v => { location.hash = v; init(); document.querySelectorAll('details').forEach(d => { d.open = true; }); }, v);       // a section is built when it opens
      await wait(120);
      const r = await p.evaluate(look);
      if (r.page > w) bad.add(`${w} ${v}: the page is ${r.page} px wide`);
      if (r.blocks < 3) bad.add(`${w} ${v}: the page is empty`);
      r.texts.forEach(t => bad.add(`${w} ${v}: cut off: "${t}"`));
      r.tables.forEach(t => bad.add(`${w} ${v}: table wider than its block: "${t}"`));
      r.values.forEach(t => bad.add(`${v}: broken value: "${t}"`));
      if (r.plain) bad.add(`${v}: a rule without a description`);
    }
    await ctx.close();
  };
  await Promise.all([1, 2, 3, 4].map(async () => { while (todo.length) await one(todo.shift()); }));                 // four widths at a time
  await browser.close();
  console.log([...bad].sort().join('\n') || `ok: ${VIEWS.length} views at ${WIDTHS.length} widths`); process.exit(bad.size ? 1 : 0);
})();
