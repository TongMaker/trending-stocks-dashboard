// Opens the published dashboard like a visitor, inside Hugging Face's own page and by its direct address, on a computer and
// on a phone: no script error, no broken value, and the Guide button opens the explanation (research.yml mode live_page).
const { chromium } = require('playwright-core');
const HUB = 'https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard', DIRECT = 'https://tongmaker-trending-stocks-dashboard.static.hf.space/index.html';
(async () => {
  const browser = await chromium.launch({ channel: 'chrome' }), bad = [];
  for (const [name, url, phone] of [['in the Hub', HUB, false], ['direct', DIRECT, false], ['direct, phone', DIRECT, true]]) {
    const ctx = await browser.newContext({ viewport: phone ? { width: 390, height: 844 } : { width: 1280, height: 900 }, isMobile: phone, hasTouch: phone }), page = await ctx.newPage();
    if (url === DIRECT) page.on('pageerror', e => bad.push(`${name}: script error: ${e.message}`));
    try {
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
      const dash = url === HUB ? page.frameLocator('iframe[src*="hf.space"]') : page, link = dash.locator('#guide');
      await link.waitFor({ timeout: 60000 });
      const text = await dash.locator('#view').innerText(), broken = text.match(/.{0,30}\b(undefined|NaN|Infinity|Invalid Date|\[object).{0,20}/);
      if (text.length < 300 || broken) bad.push(`${name}: ${broken ? 'broken value: ' + broken[0] : 'the page is empty'}`);
      const [guide] = await Promise.all([ctx.waitForEvent('page', { timeout: 20000 }), link.click()]);
      guide.on('pageerror', e => bad.push(`${name}: script error in the guide: ${e.message}`));
      await guide.waitForLoadState('load', { timeout: 60000 });
      const title = await guide.title(), sections = await guide.locator('section').count();
      console.log(`${name}: the Guide button opens "${title}" (${sections} sections) at ${guide.url()}`);
      if (!/How Market Pulse works/.test(title) || sections < 5) bad.push(`${name}: this is not the guide`);
    } catch (e) { bad.push(`${name}: ${e.message.split('\n')[0]}`); }
    await ctx.close();
  }
  await browser.close();
  console.log(bad.join('\n') || 'live page ok'); process.exit(bad.length ? 1 : 0);
})();
