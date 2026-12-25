/* ---------- what if something goes wrong */
const WHAT = [
  ["Alpaca does not answer", ["The bot that asked keeps its last good report and shows an error on the dashboard.", "The other bots continue. Each one works on its own.", "It asks again one minute later. Stop orders of the small companies are stored at Alpaca, so they work without the program."]],
  ["The program stops", ["GitHub starts a new run. This happens on purpose every five and a half hours.", "The bots keep nothing in their own memory. Each order carries a tag, so the new run reads its own orders back from Alpaca.", "Weak point: during a gap there are no new decisions, and crypto has no stop order waiting at Alpaca."]],
  ["A price jumps over the stop", ["A stop is not a guaranteed price. If a company opens 30% lower, it is sold 30% lower.", "The worst single trade in the test lost 32.9%, although the stop was set at 15%.", "That is why each small company gets only 1% of the account."]],
  ["An order is not filled", ["Small companies: a new order is only sent when buying and selling prices are close together.", "Crypto: cancelled after ten minutes. Options: a new price every ten minutes, at most four times.", "SPY: if the order for the opening expires, a backup order follows from 9:31 AM. This happened on Dec 24, 2026."]],
  ["The market closes early", ["The bots read the exchange's calendar every day.", "On short days every time limit moves forward, for example the last minutes in which an expiring option is bought back.", "This was used for the first time on Dec 24, 2026, when the market closed at 1:00 PM."]],
  ["Data is missing", ["A download is either complete or it fails. A list with holes is never used.", "If the monthly training fails, the old weights stay, and the dashboard shows the error.", "Two separate downloads of 5,776 stocks gave exactly the same 9.2 million closing prices."]],
  ["Nobody touches the project", ["GitHub switches off scheduled programs after 60 quiet days.", "The monthly training and the daily record save a file, which counts as activity.", "So the app keeps running by itself."]],
  ["The whole market crashes", ["SPY daily sells at the next opening, once SPY closed below its 200-day average and no other reason to hold applies. Small companies: new purchases get half the money.", "Crypto stops buying when Bitcoin is below its 100-day average. Options: a spread cannot lose more than its limit. The old put from Dec 22 can lose much more.", "There is no emergency stop for the whole account. In the tests the worst falls were 25% for SPY daily and 56% for small companies."]]
];
function buildWhat() {
  tool("t-what", (host, ui) => {
    const list = el("div", { class: "stackd", style: "gap:4px", role: "group", "aria-label": "Situation" }), t = el("h3"), ol = el("ol", { class: "stackd", style: "gap:12px" });
    const bs = WHAT.map(([q], i) => el("button", { type: "button", class: "pickb", onclick: () => { S.what = i; ui.redraw(); } }, q)); list.append(...bs);
    fill(host, el("div", { class: "cols rev", style: "padding-top:20px" }, list, el("div", { class: "stackd stick" }, t, ol)));
    return () => { bs.forEach((b, i) => b.setAttribute("aria-pressed", String(i === S.what))); t.textContent = WHAT[S.what][0]; fill(ol, WHAT[S.what][1].map(x => el("li", { style: "margin:0;padding-left:6px", text: x }))); };
  });
}

/* ---------- the real record */
const WHO = { trending_5min: ["Trending 5-minute", "--s1"], small_5min: ["Small 5-minute", "--s2"], small: ["Small companies", "--s3"], daily: ["SPY daily", "--s4"], options: ["Options", "--s5"], crypto: ["Crypto", "--s7"] };
const WHY = { stop: "stop reached", target: "target reached", time: "time over", signal: "signal ended", eod: "end of day", "left top 30": "left the top 30" };
function buildLive() {
  const T = D.live, c = [0]; T.forEach(t => c.push(c[c.length - 1] + t[9])); let all = false;
  tool("t-live", (host, ui) => {
    const p = pic(), t = el("div"), won = T.filter(x => x[9] > 0).length, more = ui.btn("Show all trades", () => { all = !all; });
    fill(host, ui.head("Every closed trade so far", "Real orders in the practice account, Dec 22 to 24, 2026."), cols("", p, stackd(nums([["Closed trades", String(T.length)], ["Won", String(won)], ["Gain", susd(c[T.length]), "all together", tone(c[T.length])]]), say(`Most of these trades came from the two 5-minute bots that are paused now. The profit came from three small companies that left the ranking. <b>${T.length} trades in three days are far too few to judge any rule.</b>`))), el("div", { class: "pad stackd" }, t, el("div", {}, more)));
    return () => {
      plot(p, { h: 230, label: "Gain of all closed trades added up", cols: [{ y: T.map(x => x[9]), c: (_, v) => v > 0 ? "--up" : "--down" }], base: 0, yf: v => usd(v), xt: [[0, "First trade"], [T.length - 1, "Last trade"]], tip: i => [`${T[i][1]}, ${day(T[i][6])}`, ["Bot", WHO[T[i][0]][0]], ["Gain", susd(T[i][9]), tone(T[i][9])], ["All together", susd(c[i + 1])]] });
      const rows = [...T].reverse().slice(0, all ? 99 : 6); more.textContent = all ? "Show fewer" : `Show all ${T.length} trades`;
      fill(t, table(["Stock", "Bot", "Bet on", "Opened at", "Closed at", "Why closed", "Gain"], rows.map(x => [x[1], WHO[x[0]][0], x[2] === "long" ? "rise" : "fall", usd(x[7], 2), usd(x[8], 2), WHY[x[10]] || x[10], [susd(x[9]), tone(x[9])]]), { c: "stack" }));
    };
  });
}
function buildNorm() {
  const months = (r, d) => { const g = {}; r.forEach((x, i) => { const k = d[i].slice(0, 7); g[k] = (g[k] ?? 1) * (1 + x); }); return Object.values(g).map(x => x - 1); }, sd1 = a => { const m = mean(a); return Math.sqrt(sum(a.map(x => (x - m) ** 2)) / (a.length - 1)); };
  const X = {}, get = k => X[k] = X[k] || (r => { const m = months(r.rule, r.d); return { ...r, m: mean(m), sd: sd1(m), days: k === "crypto" ? 30 : 21, n: m.length }; })(RES[k]()); let who = "small";
  tool("t-norm", (host, ui) => {
    const s = S.norm, p = pic(), f = el("div"), text = say(""), xs = seq(253);
    fill(host, ui.head("What is still a normal result?", "The range in which the live result should be, if the test is right."), ctl(ui.seg({ label: "Bot", items: [["small", "Small companies", "--s3"], ["daily", "SPY daily", "--s4"], ["crypto", "Crypto", "--s7"]], get: () => who, set: k => { who = k; } }), ui.slider({ label: "Days of practice trading", min: 1, max: 252, get: () => s.d, set: x => { s.d = x; }, fmt: x => plural(x, "day") })), cols("", el("div", {}, p, legend([["Upper and lower limit", "--mut"], ["Average", "--acc"]])), stackd(f, text)));
    return () => {
      const q = get(who), k = d => d / q.days, lo = d => (q.m * k(d) - 2 * q.sd * Math.sqrt(k(d))) * 100, hi = d => (q.m * k(d) + 2 * q.sd * Math.sqrt(k(d))) * 100, mid = d => q.m * k(d) * 100;
      plot(p, { h: 260, label: "Normal range of the live result by days", lines: [{ name: "Upper", y: xs.map(hi), c: "--mut", dash: 1, w: 1.6 }, { name: "Average", y: xs.map(mid), c: "--acc" }, { name: "Lower", y: xs.map(lo), c: "--mut", dash: 1, w: 1.6 }], base: 0, cur: s.d, yf: v => pct(v, 0), xt: [[0, "Start"], [63, "63 days"], [126, "126"], [189, "189"], [252, "252"]], tip: d => [plural(d, "day"), ["Upper limit", pct(hi(d))], ["Average", pct(mid(d))], ["Lower limit", pct(lo(d))]] });
      fill(f, fx("*range* = *k* × *average month* ± 2 × *σ* × √*k*"), fx(`*k* = {${s.d}|${q.days}} = ${num(k(s.d))}`), fx(`= ${num(k(s.d))} × ${pct(q.m * 100)} ± 2 × ${num(q.sd * 100, 1)}% × ${num(Math.sqrt(k(s.d)))}`));
      text.innerHTML = `After ${plural(s.d, "day")}, anything between <b>${pct(lo(s.d))}</b> and <b>${pct(hi(s.d))}</b> is normal. A result outside this range is a warning: the market changed, or the test was wrong.`;
    };
  });
}

/* ---------- map of the dashboard: [name, columns of 12, what it shows] */
const MAP = {
  market: ["Market", "What is going on, for both lists: trending stocks and small companies.", [
    ["Number tiles", 12, "The most important numbers of the list: how many stocks rise, the average gain, the leader. Each tile has a small chart of the last weeks."],
    ["Market map", 7, "All stocks as rectangles. Size is the money traded, colour is the gain. Large and green means that many people buy it."],
    ["List", 5, "Each stock with its price, today's change and its score. Click one and the price chart shows it."],
    ["Price chart", 8, "The chosen stock over the period you select, with its key numbers."],
    ["How much each KPI counts", 4, "The weights of the ranking. You can move them on the dashboard too. The bot keeps using its own trained weights."],
    ["All together", 6, "What you would have if you had put the same money into every stock of the list."],
    ["Returns by period", 6, "A table with colours: one day, one week, one month and more for every stock."],
    ["Relative performance", 6, "All stocks start at zero, so you see at once which one ran ahead."],
    ["Ranked candidates", 6, "The full ranking with every KPI. This is the list the small-company bot buys from."],
    ["Did the ranking help?", 12, "The test of the ranking itself: did better places really have better returns later?"]]],
  trade: ["Trading", "What the bots do right now with the practice money.", [
    ["Bots", 12, "One tile per bot: gain, status and a small chart. Click it to see only this bot."],
    ["Account value", 8, "The value of the whole account over time. All bots share it."],
    ["What happens next", 4, "The next planned action of every bot, with its time in New York."],
    ["Gain since the first trade", 6, "The gain of each bot, starting at zero with its first order."],
    ["Money in use", 6, "How much of its allowed money each bot has invested, and what is still free."],
    ["Gain or loss per position", 6, "One bar per open position. Right and green is a gain."],
    ["How far from the stop?", 6, "How much a price may still fall before the stop order sells."],
    ["Open positions", 12, "All open positions with buying price, price now, stop and gain."],
    ["Closed trades", 6, "Every finished trade with the reason for closing."],
    ["Gain per closed trade", 6, "The same trades as bars, so you see whether single large ones decide the result."],
    ["What it is watching", 6, "The candidates of the chosen bot and what is still missing for a purchase."],
    ["Market filters", 6, "The big questions, such as: is SPY above its 200-day average?"],
    ["How it trades", 6, "The rule of the bot in short sentences."],
    ["Log of the last check", 6, "What the bot wrote in its last minute. Look here first if something seems wrong."]]],
  strat: ["Strategies", "How the rules did in the tests.", [
    ["Rules compared", 12, "The live rule next to its alternatives, after costs."],
    ["Growth in the test", 8, "What $100,000 would have become. The live rule is marked."],
    ["Did it hold up in months it was not tuned on?", 4, "The most important table: results in the check period, which did not choose the rule."],
    ["How far below its peak", 6, "The falls you would have had to live through."],
    ["Return per month", 6, "Every month as a coloured field, so you see good and bad phases."],
    ["Live against the test, same days", 6, "The real account and the test over the same days. If they drift apart, something in the test is not realistic."],
    ["What the costs took", 6, "The gain before costs and what is left after them."],
    ["Profit or loss at expiry", 6, "Options: the gain or loss for every possible price of SPY."],
    ["Explore every option strategy", 6, "Options: all strategies with their picture and their explanation."],
    ["Risk against return", 6, "Options: each strategy as a point. Up is more gain, right is more risk."],
    ["Every trade on real prices", 6, "Options: every weekly trade of the test with real option prices."],
    ["All numbers", 6, "The complete table for people who like details."],
    ["How the test works", 6, "The assumptions of the test: costs, order prices, periods."]]]
};
function buildMap() {
  tool("t-map", (host, ui) => {
    const s = S, lead = foot(""), w = el("div", { class: "wire" }), t = el("h3"), text = say("");
    fill(host, ctl(ui.seg({ label: "Tab of the dashboard", hide: 1, items: Object.entries(MAP).map(([k, x]) => [k, x[0]]), get: () => s.map[0], set: k => { s.map = [k, 0]; } })), cols("", stackd(lead, w), el("div", { class: "stackd stick", style: "gap:8px" }, t, text)));
    return () => {
      const [, l, B] = MAP[s.map[0]], b = B[s.map[1]]; lead.textContent = l; t.textContent = b[0]; text.textContent = b[2];
      fill(w, B.map(([n, c], i) => el("button", { type: "button", style: `grid-column:span ${c}`, "aria-pressed": String(i === s.map[1]), onclick: () => { s.map[1] = i; ui.redraw(); w.children[i].focus(); } }, n)));
    };
  });
}

/* ---------- words */
const WORDS = [
  ["Account value", "All cash plus everything the account owns at today's prices. Also called equity."], ["Alpaca", "The broker behind this app. It gives prices, keeps the practice account and carries out the orders."], ["ATR", "Average true range: how far a price usually travels in one bar. The 5-minute bots measure their stops with it."],
  ["Backtest", "Letting a rule trade on old prices, to see what it would have earned."], ["Bar", "One piece of time in a chart, for example 5 minutes or one day, with its first, highest, lowest and last price."], ["Bid and ask", "The price buyers offer and the price sellers want. You buy at the higher one and sell at the lower one. The gap between them is a cost."], ["Black-Scholes", "The standard formula that estimates what an option is worth."], ["Bollinger bands", "The usual range of a price: its average plus and minus two standard deviations."], ["Break-even", "The price at which a trade ends with zero gain."], ["Breakout", "A price that rises above its highest level of a certain time."],
  ["Candle", "The picture of one bar. Green closed higher than it opened, red lower. The thin line shows the highest and lowest price."], ["Check period", "Months that were not used to choose a rule. Only results from there tell something about the future."], ["Correlation", "How strongly two things move together: +1 always together, 0 not at all, −1 opposite."],
  ["Delta", "How much an option changes when SPY moves by $1. It is also a rough chance that the option ends with a loss for its seller."], ["Dividend", "Money a company pays to its owners. SPY pays about 1% a year."], ["Drawdown", "The fall from the highest value so far. The worst one shows what an owner had to live through."],
  ["EMA", "An average that gives new prices more weight than old ones."], ["Entry and exit", "Opening and closing a position."], ["ETF", "A fund that is traded like a stock. SPY is one."], ["Expiry", "The last day of an option."],
  ["Fill", "An order that was carried out, with its real price."], ["Filter", "A condition that switches a rule off in bad times, for example: buy coins only while Bitcoin is above its average."],
  ["Gap", "A price that opens far away from yesterday's close."], ["GitHub", "The service that stores the code and runs the bots around the clock."],
  ["Hit score", "In the training part: how well the order of the ranking agrees with the order of the later results. The technical name is rank correlation, or information coefficient."],
  ["KPI", "Key performance indicator: one measured property of a company or coin, for example how calm its price is."],
  ["Limit order", "Buy or sell only at this price or better. It can stay unfilled."], ["Long and short", "Long earns when the price rises. Short earns when it falls, but can lose a lot when it rises."],
  ["Market order", "Buy or sell at once at the best available price."], ["Moving average", "The average of the last closing prices. It shows the direction without the daily noise."],
  ["Overfitting", "A rule that fits the past so closely that it only repeats its accidents. It fails on new data."],
  ["Paper trading", "Trading with pretend money at real prices. All bots here do this."], ["Percentile", "The share of the others that are worse. 90 means better than 90 of 100."], ["Position", "What a bot owns, or owes, in one stock, option or coin."], ["Profit factor", "All gains divided by all losses. Above 1 is a profit."], ["Put option", "The right to sell a stock at a fixed price until a fixed day. Who sells a put gives insurance and gets paid for it."],
  ["R", "The gain of a trade divided by the money at risk. +2 R means it earned twice what it could have lost at its stop."], ["RSI", "A number from 0 to 100. Under 30 means the price fell very fast, over 70 that it rose very fast."],
  ["SEC and FINRA fees", "Very small official fees on selling US stocks. The tests include them."], ["Sharpe ratio", "Gain compared with the ups and downs on the way. Higher is better, 1 is good."], ["Slippage", "The difference between the expected and the real price of an order."], ["SPY", "A fund that holds the 500 largest US companies. It stands for the US stock market."], ["Spread (options)", "Selling one option and buying another one, so the possible loss is limited."], ["Standard deviation", "The usual distance from the average, written σ."], ["Stop order", "An order that sells by itself when a price falls to a level."], ["Strike", "The fixed price in an option contract."], ["Supertrend", "A line that follows the price at a distance of three ATR and changes sides when it is crossed."],
  ["Target", "The price at which a winning trade is closed."], ["Time zones", "The page uses New York time. The crypto day starts at midnight UTC, which is 7:00 PM in New York in winter."], ["Training", "Calculating the weights of a ranking from past prices and past results."],
  ["VIX", "The market's fear level: how large a movement of the stock market option prices expect for the next month."], ["Volume", "How many shares or coins changed hands."], ["VWAP", "The average price of the day, where large trades count more."],
  ["Walk-forward test", "Learning on one window, testing on the next month, then moving both forward and starting again."], ["Weight", "How much one KPI counts in the score."], ["Win rate", "The share of trades with a gain. It says little alone: many small wins can be smaller than one big loss."]
];
function buildWords() {
  tool("t-words", (host, ui) => {
    const inp = el("input", { type: "search", id: "find", placeholder: "For example: Sharpe", autocomplete: "off", oninput: () => { S.find = inp.value; ui.redraw(); } }), list = el("dl", { class: "pairs", style: "margin:0;max-width:none" }), n = foot("");
    fill(host, el("div", { class: "ctl" }, el("label", { class: "fld", style: "flex:1 1 260px;max-width:420px" }, el("span", { class: "lb", text: "Find a word" }), inp), n), el("div", { class: "pad", style: "padding-top:12px" }, list));
    ui.show(() => { if (inp.value !== S.find) inp.value = S.find; });
    return () => { const q = S.find.trim().toLowerCase(), hit = WORDS.filter(([w, t]) => !q || (w + " " + t).toLowerCase().includes(q)).sort((a, b) => q ? b[0].toLowerCase().includes(q) - a[0].toLowerCase().includes(q) : 0); n.textContent = q ? plural(hit.length, "word") + " found" : plural(WORDS.length, "word"); fill(list, hit.flatMap(([w, t]) => [el("dt", { text: w }), el("dd", { text: t })])); };
  });
}

/* ---------- start */
function start(kept) {
  if (kept && kept.hero) for (const k of Object.keys(S)) if (kept[k] !== undefined) S[k] = kept[k];
  for (const e of document.querySelectorAll("[data-fx]")) e.replaceWith(fx(e.dataset.fx));
  for (const t of document.querySelectorAll("table.stack")) { const h = [...t.querySelectorAll("thead th")].map(x => x.textContent); for (const r of t.tBodies[0].rows) [...r.cells].forEach((c, i) => { c.dataset.label = h[i]; }); }
  for (const b of [buildHero, buildDay, buildPeek, buildSpy, buildRank, buildAsk, buildFew, buildSmallResults, buildCoin, buildCoinScore, buildFee, buildCryptoResults, buildSpread, buildWeeks, buildPlayer, buildInd, buildSize, buildCost, buildWalk, buildWindow, buildPlan, buildLuck, buildWait, buildRes, buildWhat, buildLive, buildNorm, buildMap, buildWords]) b();
  const links = [...document.querySelectorAll(".links a")], spot = new Map(links.map(a => [document.querySelector(a.getAttribute("href")), a]));
  const mark = () => { let cur = null; for (const [s] of spot) if (s.getBoundingClientRect().top < innerHeight * .35) cur = s; for (const [s, a] of spot) { const on = s === cur; if (on !== a.hasAttribute("aria-current")) { if (on) { a.setAttribute("aria-current", "true"); const box = a.parentElement; box.scrollTo({ left: a.offsetLeft - box.offsetLeft - 60, behavior: calm ? "auto" : "smooth" }); } else a.removeAttribute("aria-current"); } } };
  let wait = 0; const onScroll = () => { if (!wait) wait = requestAnimationFrame(() => { wait = 0; mark(); }); };
  addEventListener("scroll", onScroll, { passive: true }); mark();
  if (window.claude?.hot?.snapshot) window.claude.hot.snapshot(() => S);
}
if (window.claude?.hot?.ready) window.claude.hot.ready(start); else start(window.claude?.hot?.data ?? {});
