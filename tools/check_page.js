// Opens every view of a rendered page (tools/preview.py or tools/live_page.py) at ten screen widths and reports:
// script errors, broken values (undefined, NaN), a page wider than the screen, cut-off texts, methods without a description.
//   node tools/check_page.js /path/page.html          exit code 1 if anything is wrong
const { chromium } = require('playwright'), path = require('path');
const VIEWS = ['v=market', 'v=market&m=small', ...['all', 'intraday', 'small', 'daily', 'options', 'crypto'].map(b => 'v=trade&b=' + b),
  ...['intraday', 'small', 'daily', 'options', 'crypto'].map(r => 'v=strat&r=' + r)];
(async () => {
  const file = 'file://' + path.resolve(process.argv[2]), browser = await chromium.launch(), bad = new Set();
  await Promise.all([360, 390, 430, 600, 768, 860, 1024, 1280, 1440, 1920].map(async w => {
    const mobile = w < 900, ctx = await browser.newContext({ viewport: { width: w, height: 800 }, isMobile: mobile, hasTouch: mobile }), p = await ctx.newPage();
    p.on('pageerror', e => bad.add(`${w}: script error: ${e.message}`));
    for (const v of VIEWS) {
      await p.goto('about:blank'); await p.goto(file + '#' + v); await p.waitForTimeout(150);
      const r = await p.evaluate(() => {
        const page = Math.max(document.documentElement.scrollWidth, innerWidth), cut = e => e.offsetParent && e.scrollWidth > e.clientWidth + 1;
        const texts = [...document.querySelectorAll('#mkttxt,.botr small,.kpi .v,.pill')].filter(cut).map(e => e.textContent);
        document.querySelectorAll('details').forEach(d => d.open = true);
        return { page, texts, values: (document.body.innerText.match(/.{0,30}\b(undefined(?! risk)|NaN|null|Invalid Date|\[object).{0,20}/g) || []).slice(0, 3),
          plain: [...document.querySelectorAll('.mlist li')].filter(l => l.offsetParent && !l.querySelector('b')).map(l => l.innerText.slice(0, 40)) };
      });
      if (r.page > w) bad.add(`${w} ${v}: the page is ${r.page} px wide`);
      r.texts.forEach(t => bad.add(`${w} ${v}: cut off: "${t}"`));
      r.values.forEach(t => bad.add(`${v}: broken value: "${t}"`));
      r.plain.forEach(t => bad.add(`${v}: no description: "${t}"`));
    }
    await ctx.close();
  }));
  await browser.close();
  console.log([...bad].sort().join('\n') || `ok: ${VIEWS.length} views at 10 widths`); process.exit(bad.size ? 1 : 0);
})();
