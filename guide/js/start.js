/* ---------- state of every tool, and the data most of them share */
const S = {
  hero: { bot: "daily", k: 0 }, day: { type: "normal", t: 635 }, peek: { n: 5 },
  spy: { n: 200, avg: true, turn: true, year: true, span: "all", day: null },
  rank: { w: null, sel: "SOLV" }, ask: { own: true, rank: 18, gain: 5, up: true, wait: false }, few: { cut: 0 }, sres: { span: "all" },
  coin: { sym: "SOL", n: 20, m: 10, hold: 7, gate: true, cost: true, span: "all" }, cw: { w: null }, fee: { n: 10, c: .8 },
  opt: { s: 740.23, vix: 15.68, days: 7, delta: .2, width: 2 },
  five: { m: "bbmr", won: true, i: 0, play: false }, ind: { k: "bb", n: 20, i: 140 }, size: { eq: 2000, px: 100, risk: 1 }, cost: { bps: 3 },
  walk: { who: "small", i: 92, all: false }, luck: { n: 200, y: 5, seed: 4 }, wait: { s: .6 }, res: { bot: "daily", a: 0, b: 1e9, x: "rule" }, norm: { d: 20 },
  what: 0, map: ["trade", 0], find: ""
};
const SPY = (() => {
  const t = dates(D.spy.d0, D.spy.gap), n = t.length, c = []; let k = 0; for (const x of D.spy.c) c.push((k += x) / 100);
  const r = D.spy.r.map(x => x / 1e5), nth = [], left = [], cum = [0];
  t.forEach((d, i) => nth.push(i && d.slice(0, 7) === t[i - 1].slice(0, 7) ? nth[i - 1] + 1 : 1));                    // 1 = first session of the month
  for (let i = n - 1; i >= 0; i--) left[i] = i === n - 1 ? -1 - D.spy.left : t[i].slice(0, 7) === t[i + 1].slice(0, 7) ? left[i + 1] - 1 : -1;      // -1 = last session of the month
  c.forEach((x, i) => cum.push(cum[i] + x));
  const avg = (i, m) => i >= m ? (cum[i] - cum[i - m]) / m : null;                                                     // of the m closes before day i
  const at = d => { let a = 0, b = n; while (a < b) { const m = (a + b) >> 1; if (t[m] < d) a = m + 1; else b = m; } return a; };
  /* the three reasons to hold SPY from the open of day i to the next open */
  const why = (i, m) => ({ avg: avg(i, m) != null && c[i - 1] > avg(i, m), turn: left[i] === -1 || nth[i] <= 3, year: t[i].slice(5, 7) === "12" && left[i] >= -5 });
  const run = (o, a, b) => { const R = [], on = []; let was = false; for (let i = a; i < b; i++) { const w = why(i, o.n), p = o.avg && w.avg || o.turn && w.turn || o.year && w.year; if (i === a) was = p && a > 0 ? p : false; R.push((p ? r[i] : 0) - (p !== was ? 3e-4 : 0)); on.push(p); was = p; } return { R, on }; };
  return { t, n, c, r, nth, left, avg, at, why, run };
})();
const span = r => r.eq.map(x => x * 10000);
/* results of several series side by side */
function compare(rows, per = 252) {
  const big = rows.some(r => r[2].total > 100), cut = r => big ? r.filter((_, i) => i !== 2) : r;
  return table(cut(["", "Per year", "In total", "Worst fall", "Sharpe"]), rows.map(([name, c, m]) => cut([el("span", { class: "nm" }, el("i", { class: "key", style: `background:${V(c)}` }), name), [pct(m.cagr * 100), tone(m.cagr)], pct(m.total * 100, 0), pct(m.dd * 100, 0), num(m.sharpe)])), { c: "cmp" });
}

/* ---------- the opening example: one real decision of each bot, step by step */
const BOTC = { daily: ["SPY daily", "--s4"], small: ["Small companies", "--s3"], crypto: ["Crypto", "--s7"], options: ["Options", "--s5"], five: ["5-minute", "--s1"] };
const rankOf = s => D.rank.rows.findIndex(r => r[0] === s) + 1;
function heroSteps() {
  const N = SPY.n - 1, avg = SPY.avg(N, 200), y = SPY.c[N - 1], slot = 100817.67 * .1 / 10, solv = D.rank.rows[rankOf("SOLV") - 1], sh = Math.floor(slot / solv[2]);
  const B = D.coins.BTC, b = B.c.slice(0, -1), bl = b[b.length - 1], ba = mean(b.slice(-100)), A = D.avgo;
  const spyPic = k => host => {
    const a = N - 250, e = k >= 4 ? N : N - 1, wide = N - a + 26, c = seq(N - a + 1).map(i => a + i <= e ? SPY.c[a + i] : null), v = seq(N - a + 1).map(i => a + i <= e ? SPY.avg(a + i + 1, 200) : null);
    plot(host, { h: 330, label: "SPY's daily closing price over the last year" + (k ? " with its 200-day average" : ""), lines: [k && { name: "Average of 200 closes", y: v, c: "--txt", dash: 1, w: 1.6 }, { name: "SPY", y: c, c: "--s4" }].filter(Boolean), lo: 625, hi: 790, n: wide, yf: x => usd(x), xf: i => a + i <= N ? mon(SPY.t[a + i]) : "",
      dots: [k < 4 ? { x: N - 1 - a, y, c: "--s4", t: usd(y, 2), dy: k ? 22 : 5 } : { x: N - a, y: k === 4 ? 737.15 : SPY.c[N], c: "--up", t: k === 4 ? "Bought at $737.15" : "$740.23 at the close", dy: -10 }],
      tip: i => a + i <= e ? [day(SPY.t[a + i]), ["SPY", usd(SPY.c[a + i], 2), "", "--s4"], k && ["200-day average", usd(SPY.avg(a + i + 1, 200), 2), "", "--txt"]] : null });
  };
  const btcPic = k => host => { const a = b.length - 300, x = seq(300); plot(host, { h: 330, label: "Bitcoin's daily closing price" + (k ? " with its 100-day average" : ""), lines: [k && { name: "Average", y: x.map(i => mean(b.slice(a + i - 99, a + i + 1))), c: "--txt", dash: 1, w: 1.6 }, { name: "Bitcoin", y: b.slice(a), c: "--s7" }].filter(Boolean), yf: v => usd(v), xf: i => mon(coinDay(a + i)), dots: [{ x: 299, y: bl, c: "--s7", t: usd(bl) }, k && { x: 299, y: ba, c: "--txt", t: usd(ba) }].filter(Boolean), tip: i => [day(coinDay(a + i)), ["Bitcoin", usd(b[a + i]), "", "--s7"], k && ["100-day average", usd(mean(b.slice(a + i - 99, a + i + 1))), "", "--txt"]] }); };
  const bars = (rows, c, max) => host => fill(host, el("ul", { class: "rank num" }, ...rows.map(([n, name, share, v, d]) => el("li", { style: "display:grid;grid-template-columns:minmax(90px,1.1fr) minmax(0,2fr) minmax(58px,auto);gap:12px;align-items:center;min-height:38px;font-size:15px" }, el("span", {}, el("b", { text: n }), name && el("span", { class: "mut", text: " " + name })), el("div", { class: "bar" }, el("i", { style: `width:${clamp(share / (max || 1) * 100, .6, 100)}%;background:${V(d || c)}` })), el("span", { style: "text-align:right;font-weight:600", text: v })))));
  const kname = ["Calm price", "Near its high", "New on the market", "Traded a lot", "6-month gain", "Trend"], unit = [x => `moves ${num(x, 1)}% a day`, x => `${num(-x, 1)}% below it`, x => `${num(x, 0)} months`, x => `$${num(x, 0)}M a day`, x => pct(x, 0), x => `${x} of 3 checks`];
  const avgo = k => host => {
    const n = [3, 3, 3, 5, 18][k], bars_ = seq(26).map(i => i < n ? A.bars[i] : null), cut = y_ => y_.map((v, i) => i < n && i < 26 ? v : null);
    plot(host, { h: 330, label: "Broadcom's price in 15-minute bars on Dec 22, 2026", n: 26, candles: bars_, lo: 374, hi: 396, yf: v => usd(v), xf: i => clock(570 + 15 * i), lines: k ? [{ name: "Middle band", y: cut(A.mid), c: "--mut", dash: 1, w: 1.5 }, { name: "Lower band", y: cut(A.lo), c: "--s1", w: 2 }] : [],
      levels: k === 3 ? [{ y: 380.78 - 1.5 * A.atr, c: "--down", t: "Stop $375.93", a: 3 }] : [], dots: [k === 2 && { x: 2, y: 379.96, c: "--s1", t: "Signal" }, k >= 3 && { x: 3, y: 380.78, c: "--up", s: "up", t: "Bought $380.78", dy: 20 }, k === 4 && { x: 16, y: 386.6, c: "--down", s: "down", t: "Sold $386.60", dy: -8 }].filter(Boolean),
      tip: i => i < n ? [clock(570 + 15 * i) + " to " + clock(585 + 15 * i), ["Open", usd(A.bars[i][0], 2)], ["Close", usd(A.bars[i][3], 2)], k && ["Lower band", usd(A.lo[i], 2), "", "--s1"], k && ["RSI", num(A.rsi[i], 0)]] : null });
  };
  const putPic = k => host => {
    if (k < 3) { const a = SPY.at("2026-10-01"), e = SPY.at("2026-12-22"), x = seq(N + 21 - a); plot(host, { h: 330, label: "SPY's price and the strike of the option", n: x.length, lines: [{ name: "SPY", y: x.map(i => a + i <= e ? SPY.c[a + i] : null), c: "--s4" }], lo: 660, hi: 790, yf: v => usd(v), xt: [["2026-10-01", 0], ["2026-11-02", SPY.at("2026-11-02") - a], ["2026-12-01", SPY.at("2026-12-01") - a], ["2027-01-22", x.length - 1]].map(([d, i]) => [i, dayS(d)]), levels: k ? [{ y: 726, c: "--s5", t: "Strike $726", under: 1 }] : [], zones: k ? [{ a: e - a, b: x.length - 1, c: "--s5", t: "31 days" }] : [], dots: [{ x: e - a, y: SPY.c[e], c: "--s4", t: k ? "" : usd(SPY.c[e], 2) }], tip: i => a + i <= e ? [day(SPY.t[a + i]), ["SPY", usd(SPY.c[a + i], 2), "", "--s4"]] : null }); return; }
    const xs = seq(101).map(i => 690 + i * .7), g = xs.map(p => (10.52 - Math.max(0, 726 - p)) * 100);
    plot(host, { h: 330, label: "Gain or loss of the sold put at expiry for every price of SPY", xs, lines: [{ name: "Gain", y: g, c: "--s5", fill: 1, w: 2.5 }], base: 0, yf: v => usd(v), xt: [700, 715.48, 726, 740, 755].map(p => [p, usd(p, p === 715.48 ? 2 : 0)]), dots: [{ x: 715.48, y: 0, c: "--txt", t: "Break-even", dy: 20 }, k === 4 && { x: 740.23, y: 547, c: "--up", t: "+$547 so far", dy: 22 }].filter(Boolean), tip: i => ["SPY at " + usd(xs[i], 2), ["Gain or loss", susd(g[i], 0), tone(g[i])]] });
  };
  const coinsBy = (f, n) => [...D.crank.rows].sort(f).slice(0, n);
  return {
    daily: ["Thursday, Dec 24, 2026, 8:00 AM in New York", [
      ["Read the prices", `The bot reads every daily closing price up to yesterday. <b>SPY closed at ${usd(y, 2)}.</b> Nothing from today is used, because today has not happened yet.`, spyPic(0)],
      ["Calculate the long-term direction", `The average of the last 200 closes is <b>${usd(avg, 2)}</b>. It smooths out the daily ups and downs.`, spyPic(1)],
      ["Ask three questions", `Is SPY above its average? <b>No.</b> Is it the turn of the month? <b>No.</b> Is it one of the last five trading days of the year? <b>Yes.</b> One yes is enough, so the bot wants to own SPY.`, spyPic(1)],
      ["Set the size", `This bot may use 70% of the $100,454 account. That is 95 shares. The open option position keeps money aside, so only <b>68 shares</b> fit.`, spyPic(1)],
      ["Send the order", `The first order waited for the opening bell but expired unfilled. The bot noticed and sent its backup order: <b>68 shares bought at $737.15</b>, 9:34 AM.`, spyPic(4)],
      ["Result so far", `SPY closed the day at $740.23: <b class="up">+$209</b> on this position. The bot decides again each morning and holds at least until the open of Jan 7.`, spyPic(5)]]],
    small: ["Planned for Monday, Dec 28, 2026, 10:35 AM in New York", [
      ["Start with every US company", `Alpaca lists 4,977 shares of US companies. <b>779</b> are less than three years on the market. <b>138</b> of those are also liquid and lively enough to trade.`, bars([["All companies", "", 4977, "4,977"], ["Under 3 years old", "", 779, "779"], ["Pass the limits", "", 138, "138"], ["Bot buys", "", 10, "10"]], "--s3", 4977)],
      ["Measure each company", `Example: Solventum (SOLV). Each number is compared with the other 137 companies. <b>100 means better than nearly all of them.</b>`, bars(kname.map((k, i) => [k, unit[i](solv[4][i]), solv[5][i], num(solv[5][i], 0)]), "--s3", 100)],
      ["Score and rank", `The six numbers are combined, the important ones count more. Solventum scores <b>${num(solv[3], 1)}</b> and lands on <b>place ${rankOf("SOLV")} of 138</b>.`, bars(D.rank.rows.slice(0, 10).map((r, i) => [`${i + 1}. ${r[0]}`, "", r[3], num(r[3], 1), r[0] === "SOLV" ? "--s3" : "--edge"]), "--s3", 100)],
      ["Compare with what it owns", `A company stays until it leaves the top 30. <b>WHK and AII are no longer on the list, so they are sold.</b> SOLV and MDLN are new in the top 10, so they are bought.`, bars(D.held.map(h => [h[0], rankOf(h[0]) ? `place ${rankOf(h[0])}` : "not on the list", rankOf(h[0]) ? 139 - rankOf(h[0]) : 0, rankOf(h[0]) ? "keep" : "sell", rankOf(h[0]) ? "--s3" : "--down"]).concat([["SOLV", "place 3", 136, "buy", "--up"], ["MDLN", "place 8", 131, "buy", "--up"]]), "--s3", 138)],
      ["Set the size and the stop", `Each of the ten places gets 1% of the account, ${usd(slot)}. That buys <b>${sh} shares of SOLV</b> at about ${usd(solv[2], 2)}. A stop order at <b>${usd(solv[2] * .85, 2)}</b>, 15% lower, then waits at Alpaca and works even if this program stops.`, bars([["Place in the portfolio", "", slot, usd(slot)], [`${sh} SOLV`, "", sh * solv[2], usd(sh * solv[2])], ["Loss at the stop", "", sh * solv[2] * .15, usd(-sh * solv[2] * .15), "--down"]], "--s3", slot)]]],
    crypto: ["Thursday, Dec 24, 2026, 7:00 PM in New York (midnight UTC)", [
      ["Read the prices", `Crypto never closes, so the bot uses full days in world time (UTC). <b>Bitcoin's last finished day closed at ${usd(bl)}.</b>`, btcPic(0)],
      ["Check the weather", `Coins rise and fall together with Bitcoin. Its average over 100 days is <b>${usd(ba)}</b>. Bitcoin is ${num((1 - bl / ba) * 100, 0)}% below it, so the bot may not buy any coin today.`, btcPic(1)],
      ["Look for new highs", `A coin is only interesting on the day it closes above every price of the last 20 days. None does: the closest one is still ${num(Math.min(...D.crank.rows.map(r => -r[2])), 1)}% below its high.`, bars(coinsBy((p, q) => q[2] - p[2], 8).map(r => [r[0], "", 100 + r[2] * 3, pct(r[2], 1)]), "--s7", 100)],
      ["Rank the coins", `All ${D.crank.rows.length} coins still get a score every day, so the bot knows whom to buy first when good times return. <b>${D.crank.rows[0][0]} leads with ${num(D.crank.rows[0][1], 0)} of 100.</b>`, bars(D.crank.rows.slice(0, 8).map((r, i) => [`${i + 1}. ${r[0]}`, "", r[1], num(r[1], 0)]), "--s7", 100)],
      ["Decide", `<b>Nothing is bought.</b> The $2,016 for crypto stays in cash. Waiting is a decision too: without this filter, the same rule lost half of its money since 2025.`, btcPic(1)]]],
    options: ["Tuesday, Dec 22, 2026, 1:19 PM in New York", [
      ["Read the price", `SPY trades near ${usd(SPY.c[SPY.at("2026-12-22")], 0)}. The bot wants to earn money by selling insurance against a fall.`, putPic(0)],
      ["Choose the promise", `It promises to buy 100 shares of SPY for <b>$726 each</b> until Jan 22, whatever they cost then. This promise is called a put option.`, putPic(1)],
      ["Get paid now", `Someone pays <b>$10.52 per share, $1,052 in total</b>, for this promise. The bot sets $72,600 aside, in case it really has to buy.`, putPic(2)],
      ["Know the limits", `If SPY ends above $726, the bot keeps all $1,052. Below <b>$715.48</b> it loses $100 for every dollar SPY falls further.`, putPic(3)],
      ["Result so far", `SPY rose, so the insurance is now worth $5.05 instead of $10.52: <b class="up">+$547</b>. The bot's newer rule only sells spreads, where the possible loss is limited from the start.`, putPic(4)]]],
    five: ["Tuesday, Dec 22, 2026, 10:15 AM in New York", [
      ["Watch the day", `The trending bot looks at ten large companies in bars of 15 minutes. Here is Broadcom (AVGO): each candle shows where the price started, ended, and how far it went.`, avgo(0)],
      ["Draw the normal range", `The blue line is the lower edge of the normal range, the dashed line its middle. Both come from the last 20 bars.`, avgo(1)],
      ["Check the rule", `Close under the lower edge? <b>Yes</b>, $379.96 against $383.05. RSI under 30? <b>Yes</b>, 29.7. Daily trend not down? <b>Yes.</b> All three together are a signal to buy.`, avgo(2)],
      ["Buy with a stop", `The bot buys <b>1 share at $380.78</b> a minute later. A stop order at $375.93 limits the loss.`, avgo(3)],
      ["Sell at the middle", `At 1:30 PM the price is back above the middle line. The bot sells at $386.60: <b class="up">+$5.82</b>. Good single trades like this one were not enough: over many trades this method did not beat its costs, so it is paused.`, avgo(4)]]]
  };
}
function buildHero() {
  const steps = heroSteps();
  tool("t-hero", (host, ui) => {
    const p = pic(), when = foot(""), title = el("h3"), body = el("p", { class: "say", style: "min-height:7.8em" }), dots = el("ol", { class: "steps", "aria-label": "Steps" });
    const h = S.hero, n = () => steps[h.bot][1].length, back = ui.btn("Back", () => { h.k = Math.max(0, h.k - 1); }), next = ui.btn("Next step", () => { h.k = h.k < n() - 1 ? h.k + 1 : 0; }, true);
    fill(host, ui.head("Follow one real decision"), ctl(ui.seg({ label: "Bot", hide: 1, items: Object.entries(BOTC).map(([k, [t, c]]) => [k, t, c]), get: () => h.bot, set: k => { h.bot = k; h.k = 0; } })), cols("", p, el("div", { class: "stackd", style: "padding-top:14px" }, when, title, body, dots, el("div", { class: "row" }, back, next))));
    return () => {
      const [w, list] = steps[h.bot], [t, text, draw] = list[h.k];
      when.textContent = w; title.textContent = `${h.k + 1}. ${t}`; body.innerHTML = text;
      fill(dots, list.map((x, i) => el("li", { style: "margin:0" }, el("button", { type: "button", "aria-label": `Step ${i + 1}: ${x[0]}`, "aria-current": i === h.k ? "step" : null, class: i < h.k ? "done" : "", onclick: () => { h.k = i; ui.redraw(); } }))));
      back.disabled = !h.k; next.textContent = h.k < n() - 1 ? "Next step" : "Start again"; draw(p);
    };
  });
}

/* ---------- the trading day */
const DAY = {
  normal: { name: "Normal day", close: 960, text: "The market opens at 9:30 AM and closes at 4:00 PM." },
  short: { name: "Short day", close: 780, text: "On a few days, such as Christmas Eve, the market closes at 1:00 PM. The bots read the exchange's calendar, so everything ends earlier by itself." },
  closed: { name: "Weekend or holiday", close: 0, text: "Only crypto trades. The stock bots wait, and their stop orders stay at Alpaca until the next opening." }
};
/* [from, to, kind, text] per lane; kind: act = may trade, watch, off = paused */
function lanes(type) {
  const c = DAY[type].close, open = c > 0, m = (a, b) => [a, Math.min(b, c)], keep = L => open ? L.filter(([a, b]) => b > a) : [];
  return [
    ["SPY daily", "--s4", keep([[...m(480, 567), "act", "Decides with yesterday's close and places its order for the opening bell."], [...m(571, 930), "act", "Order already done. If it was not filled, a backup order goes out now."]]), "Holds its position. The next decision comes on the next trading morning."],
    ["Small companies", "--s3", keep([[...m(570, 635), "watch", "Only watches. Right after the opening, buying costs about seven times more than an hour later. The stop orders already work."], [...m(635, 930), "act", "Sells companies that left the top 30 and buys new ones from the top 10. The stop orders work all session."], [...m(930, 960), "watch", "No new orders so close to the end of the day. The stop orders still work."]]), "The stop orders wait at Alpaca. They work again when the market opens."],
    ["Options", "--s5", keep([[...m(570, 600), "watch", "Checks the open position every minute."], [...m(600, 900), "act", "May open one new spread, if SPY is above its 200-day average and enough money is free."], [...m(900, 960), "watch", "Checks the open position. On its last day it is bought back in the final 30 minutes."]]), "Options do not trade now."],
    ["Crypto", "--s7", [[0, 1140, "watch", "Checks prices, open orders and exits every minute, day and night."], [1140, 1150, "act", "A new day starts in world time. The coins are ranked again and the bot decides whether to buy."], [1150, 1440, "watch", "Checks prices, open orders and exits every minute, day and night."]], ""],
    ["5-minute bots", "--s1", keep([[...m(575, Math.min(955, c - 5)), "off", "Paused since Dec 24, 2026. When switched on, they look for signals here and sell everything five minutes before the close."]]), "Paused since Dec 24, 2026."],
    ["New lists and tests", "--s6", open ? [[480, 510, "act", "The company list, the day-trade picks and the backtests on the dashboard are calculated again."]] : [], "Next update before the next opening."],
    ["Permanent record", "--s2", [[1003, 1013, "act", "All orders, fills, costs and holdings of the day are saved in the project."], [1097, 1107, "act", "Second try, in case the first save failed."]], "Everything of the last trading day is already saved."]
  ];
}
function buildDay() {
  tool("t-day", (host, ui) => {
    const d = S.day, grid = el("div", { class: "lanes" }), now = el("h3"), list = el("ul", { class: "now-list" }), note = foot("");
    fill(host, ctl(ui.seg({ label: "Kind of day", items: Object.entries(DAY).map(([k, x]) => [k, x.name]), get: () => d.type, set: k => { d.type = k; } }), ui.slider({ label: "New York time", min: 0, max: 1435, step: 5, get: () => d.t, set: x => { d.t = x; }, fmt: clock })), el("div", { class: "pad stackd", style: "padding-top:10px" }, grid, legend([["May trade or updates", "--acc", 1]]), now, list, note));
    grid.addEventListener("pointerdown", e => { const l = e.target.closest(".ln"); if (!l) return; const r = l.getBoundingClientRect(); d.t = clamp(Math.round((e.clientX - r.left) / r.width * 288) * 5, 0, 1435); ui.redraw(); });
    return () => {
      const L = lanes(d.type), p = x => x / 14.4 + "%", at = p(d.t), c = DAY[d.type].close;
      fill(grid, L.map(([n, col, segs]) => [el("div", { class: "n" }, el("i", { class: "key sq", style: `background:${V(col)};margin:0` }), n), el("div", { class: "ln" }, ...segs.map(([a, b, k]) => el("i", { class: k === "off" ? "off" : k === "watch" ? "dim" : "", style: `left:${p(a)};width:${p(b - a)};background:${V(col)}` })), el("span", { class: "cur", style: `left:${at}` }))]),
        el("div", { class: "n" }), el("div", { class: "ax" }, ...(host.clientWidth < 560 ? [360, 720, 1080] : [180, 360, 570, 720, 960, 1140, 1320]).map(x => el("span", { style: `left:${p(x)}`, text: clock(x).replace(":00", "") }))));
      grid.nextSibling.replaceChildren(el("span", {}, el("i", { class: "key sq", style: "background:var(--mut)" }), "may trade, or updates"), el("span", {}, el("i", { class: "key sq", style: "background:var(--mut);opacity:.35" }), "watches"), el("span", {}, el("i", { class: "key sq", style: "border:1px dashed var(--edge)" }), "paused"));
      now.textContent = `${clock(d.t)}: the market is ${c && d.t >= 570 && d.t < c ? "open" : "closed"}`;
      fill(list, L.map(([n, col, segs, rest]) => { const x = segs.find(s => d.t >= s[0] && d.t < s[1]); return el("li", {}, el("i", { class: "dot", style: x && x[2] !== "off" ? `background:${V(col)}` : "" }), el("span", {}, el("b", { text: n + ": " }), x ? x[3] : rest)); }));
      note.textContent = DAY[d.type].text;
    };
  });
}

/* ---------- looking into the future */
function buildPeek() {
  const a = SPY.at("2016-01-04"), move = SPY.c.map((x, i) => i ? x / SPY.c[i - 1] - 1 : 0);
  tool("t-peek", (host, ui) => {
    const p = pic(), out = el("div"), text = say("");
    fill(host, ui.head("Same rule, one day apart", "Own SPY while it is above its average. $10,000 at the start of 2016, prices without dividends."), ctl(ui.slider({ label: "Length of the average", min: 2, max: 200, get: () => S.peek.n, set: x => { S.peek.n = x; }, fmt: x => x + " days" })), cols("", el("div", {}, p, legend([["Peeks: decides with today's close", "--down"], ["Honest: decides with yesterday's close", "--s4"], ["Just holding SPY", "--mut"]])), stackd(text, out)));
    return () => {
      const n = S.peek.n, H = [], P = [], B = [];
      for (let i = a; i < SPY.n; i++) { H.push(SPY.c[i - 1] > SPY.avg(i, n) ? move[i] : 0); P.push(SPY.c[i] > SPY.avg(i + 1, n) ? move[i] : 0); B.push(move[i]); }
      const h = measure(H), q = measure(P), b = measure(B), y = span(q);
      plot(p, { h: 320, label: "Growth of $10,000 with and without looking into the future", log: 1, lines: [{ name: "Holding", y: span(b), c: "--mut", w: 1.5 }, { name: "Peeks", y, c: "--down" }, { name: "Honest", y: span(h), c: "--s4" }], yf: v => v >= 1e9 ? "$" + num(v / 1e9, 0) + "B" : v >= 1e6 ? "$" + num(v / 1e6, 0) + "M" : v >= 1000 ? "$" + num(v / 1000, 0) + "k" : usd(v), xf: i => year(SPY.t[Math.min(SPY.n - 1, a + i)]),
        tip: i => [day(SPY.t[Math.min(SPY.n - 1, a + i)]), ["Peeks", usd(y[i]), "", "--down"], ["Honest", usd(h.eq[i] * 1e4), "", "--s4"], ["Holding", usd(b.eq[i] * 1e4), "", "--mut"]] });
      fill(out, compare([["Peeks", "--down", q], ["Honest", "--s4", h], ["Holding", "--mut", b]]));
      text.innerHTML = `With a ${n}-day average, peeking turns ${pct(h.cagr * 100)} a year into <b>${pct(q.cagr * 100)} a year</b>. The extra gain is not real: it uses a price before anybody could know it. ${n < 30 ? "The shorter the average, the bigger the lie." : "Try a shorter average: the lie grows."}`;
    };
  });
}

/* ---------- SPY daily */
const SPANS = { all: ["1994 to today", "1994-01-03", null], train: ["1994–2009, tuned here", "1994-01-03", "2010-01-01"], t1: ["2010–2019, check", "2010-01-04", "2020-01-01"], t2: ["2020–2026, check", "2020-01-02", null], y1: ["Last 12 months", "2025-12-24", null] };
function buildSpy() {
  tool("t-spy", (host, ui) => {
    const s = S.spy, p = pic(), p2 = pic(), tab = el("div"), facts = el("div"), text = say(""), dayT = el("h4"), checks = el("ul", { class: "checks" });
    fill(host, ui.head("Try the rule on 33 years of SPY", "Change the rule and see what $10,000 would have become. Trades cost 0.03% each. Click a day in the lower chart to see why the bot was in or out."),
      ctl(ui.seg({ label: "Period", items: Object.entries(SPANS).map(([k, x]) => [k, x[0]]), get: () => s.span, set: k => { s.span = k; s.day = null; } })),
      ctl(ui.slider({ label: "Length of the average", min: 20, max: 300, step: 5, get: () => s.n, set: x => { s.n = x; }, fmt: x => x + " days" + (x === 200 ? ", as live" : "") }), ui.check({ label: "Above the average", get: () => s.avg, set: x => { s.avg = x; } }), ui.check({ label: "Turn of the month", get: () => s.turn, set: x => { s.turn = x; } }), ui.check({ label: "End of the year", get: () => s.year, set: x => { s.year = x; } })),
      cols("", el("div", {}, p, legend([["The rule", "--s4"], ["Just holding SPY", "--mut"]])), stackd(tab, facts, text)), cols("", el("div", {}, p2, legend([["SPY", "--s4"], ["Average", "--txt"], ["Bar below: days with SPY", "--s4", 1]])), stackd(dayT, checks)));
    return () => {
      const [, d0, d1] = SPANS[s.span], a = SPY.at(d0), b = d1 ? SPY.at(d1) : SPY.n - 1, { R, on } = SPY.run(s, a, b), m = measure(R), h = measure(SPY.r.slice(a, b)), swaps = on.filter((x, i) => i && x !== on[i - 1]).length, long = b - a > 3000, dt = i => SPY.t[Math.min(b, a + i)];
      const live = s.n === 200 && s.avg && s.turn && s.year;
      plot(p, { h: 300, log: long, label: "Growth of $10,000 with the rule and with holding SPY", lines: [{ name: "Holding SPY", y: span(h), c: "--mut", w: 1.6 }, { name: "The rule", y: span(m), c: "--s4", w: 2.4 }], yf: v => v >= 1000 ? "$" + num(v / 1000, v % 1000 ? 1 : 0) + "k" : usd(v), xf: i => long ? year(dt(i)) : mon(dt(i)), tip: i => [day(dt(i)), ["The rule", usd(m.eq[i] * 1e4), "", "--s4"], ["Holding SPY", usd(h.eq[i] * 1e4), "", "--mut"]] });
      fill(tab, compare([["The rule", "--s4", m], ["Holding SPY", "--mut", h]])); fill(facts, nums([["Days with SPY", num(sum(on) / on.length * 100, 0) + "%"], ["Buys and sells", num(swaps, 0), num(swaps / m.years, 0) + " a year"]]));
      const less = m.dd - h.dd > .02, more = m.cagr > h.cagr;
      text.innerHTML = (live ? "This is the live rule. " : "You changed the rule. ") + (more ? "It earned more than holding SPY here" : "It earned less than holding SPY here") + (less ? `, and its worst fall was ${num((m.dd - h.dd) * 100, 0)} points smaller.` : ", without a clearly smaller worst fall.") + (!live && more ? " Careful: a setting that wins on the past may just be lucky. That is why the check periods exist." : "");
      const e = Math.min(SPY.n - 1, b), from = Math.max(a, e - 750), k = seq(e - from + 1), i = s.day == null || s.day < from || s.day > e ? e : s.day, w = SPY.why(i, s.n), av = SPY.avg(i, s.n), pos = k.map(j => { const x = SPY.why(from + j, s.n); return s.avg && x.avg || s.turn && x.turn || s.year && x.year; });
      plot(p2, { h: 260, label: "SPY, its average and the days the rule holds it", lines: [{ name: "Average", y: k.map(j => SPY.avg(from + j + 1, s.n)), c: "--txt", dash: 1, w: 1.5 }, { name: "SPY", y: k.map(j => SPY.c[from + j]), c: "--s4" }], yf: v => usd(v), xf: j => mon(SPY.t[from + j]), cur: i - from, strip: { on: pos, c: "--s4" }, pick: j => { s.day = from + j; ui.redraw(); }, tip: j => [day(SPY.t[from + j]), ["SPY close", usd(SPY.c[from + j], 2), "", "--s4"], ["Average", usd(SPY.avg(from + j + 1, s.n), 2), "", "--txt"], ["The bot", pos[j] ? "holds SPY" : "in cash"]] });
      const yes = pos[i - from], rows = [[s.avg, w.avg, "Closed above its average the day before?", `${usd(SPY.c[i - 1], 2)} against ${usd(av, 2)}`], [s.turn, w.turn, "Turn of the month?", SPY.nth[i] <= 3 ? `trading day ${SPY.nth[i]} of the month` : w.turn ? "last trading day of the month" : `${-SPY.left[i] - 1} trading days left in the month`], [s.year, w.year, "One of the year's last five trading days?", w.year ? `${["last", "second last", "third last", "fourth last", "fifth last"][-SPY.left[i] - 1]} one` : "no"]].filter(r => r[0]);
      dayT.textContent = `${day(SPY.t[i])}: ${yes ? "holds SPY" : "stays in cash"}`;
      fill(checks, rows.map(([, ok, q, v]) => el("li", { class: ok ? "ok" : "" }, el("span", { class: "m", text: ok ? "✓" : "–" }), el("span", { text: q }), el("b", { text: ok ? "yes" : "no" }), el("small", { text: v }))));
    };
  });
}
