/* ---------- small companies: weights, score, ranking */
const KPI = [["Calm price", x => `moves ${num(x, 1)}% a day`], ["Near its high", x => x > -.05 ? "at its high" : `${num(-x, 1)}% below it`], ["New on the market", x => `${num(x, 0)} months`], ["Traded a lot", x => `$${num(x, 0)}M a day`],
  ["6-month gain", x => pct(x, 0)], ["Trend", x => `${num(x, x % 1 ? 1 : 0)} of 3 checks`], ["Earlier gain", x => `${pct(x, 0)} before the last month`]];
const PRESET = { trained: ["Trained (live)", D.rank.trained], fixed: ["Fixed weights", D.rank.fixed], equal: ["All equal", [1, 1, 1, 1, 1, 1, 1]], gain: ["Only the biggest gain", [0, 0, 0, 0, 1, 0, 0]] };
const ranked = w => { const W = sum(w) || 1; return D.rank.rows.map((r, i) => ({ r, i, s: sum(w, (x, k) => 0) + r[5].reduce((a, q, k) => a + q * w[k], 0) / W })).sort((a, b) => b.s - a.s || a.i - b.i); };
function buildRank() {
  const s = S.rank; s.w = s.w || [...PRESET.trained[1]];
  const home = new Map(ranked(PRESET.trained[1]).map((x, i) => [x.r[0], i + 1])), same = (a, b) => a.every((x, i) => Math.abs(x - b[i]) < 1e-9);
  tool("t-rank", (host, ui) => {
    const list = el("ol", { class: "rank" }), text = say(""), name = el("h4"), tab = el("div"), f = el("div"), spark = pic();
    const sl = KPI.map(([k], i) => ui.slider({ label: k, min: 0, max: 3, step: .01, get: () => s.w[i], set: x => { s.w[i] = x; }, fmt: x => num(x) }));
    fill(host, ui.head("Rank the 138 real candidates of Dec 24, 2026", "Move a weight and the list changes at once. Click a company to see how its score is made."),
      ctl(ui.seg({ label: "Start from", items: Object.entries(PRESET).map(([k, x]) => [k, x[0]]), get: () => Object.keys(PRESET).find(k => same(PRESET[k][1], s.w)) || "", set: k => { s.w = [...PRESET[k][1]]; } })),
      cols("even", el("div", { class: "stackd", style: "padding-top:10px" }, el("div", { style: "display:grid;gap:0 24px;grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr))" }, ...sl), text), el("div", { style: "padding-top:10px" }, list)),
      cols("rev", stackd(name, spark), stackd(tab, f)));
    return () => {
      const W = sum(s.w), R = ranked(s.w), top = R.slice(0, 10), kept = top.filter(x => home.get(x.r[0]) <= 10).length;
      fill(list, top.map((x, i) => { const h = home.get(x.r[0]), d = h - (i + 1); return el("li", {}, el("button", { type: "button", "aria-pressed": String(x.r[0] === s.sel), onclick: () => { s.sel = x.r[0]; ui.redraw(); } }, el("span", { class: "n", text: i + 1 }), el("span", { class: "s", text: x.r[0] }), el("span", { class: "bar" }, el("i", { style: `width:${x.s}%;background:var(--s3)` })), el("span", { class: "v", text: num(x.s, 1) }), el("span", { class: "d", text: d > 0 ? `up ${d}` : d < 0 ? `down ${-d}` : "" }))); }));
      const at = R.findIndex(x => x.r[0] === s.sel), { r, s: score } = R[at];
      name.textContent = `${r[1]} (${r[0]}), place ${at + 1} of ${R.length}`;
      plot(spark, { h: 130, nox: 1, label: r[0] + " price over its last sessions", lines: [{ name: r[0], y: r[6], c: "--s3" }], yf: v => usd(v, v < 10 ? 1 : 0), tip: i => [`${plural(r[6].length - 1 - i, "session")} before Dec 24`, ["Close", usd(r[6][i], 2)]] });
      text.innerHTML = W ? `<b>${kept} of 10</b> names are the same as in the live list.${kept < 5 ? " Different weights mean a very different portfolio." : ""} The bot buys the first ten and keeps a company until it falls below place 30.` : "All weights are zero, so there is nothing to rank by.";
      fill(tab, table(["KPI", "Its value", "Better than", "Weight", "Points"], KPI.map(([k, fm], i) => [k, fm(r[4][i]), num(r[5][i], 0) + "%", num(s.w[i]), num(r[5][i] * s.w[i], 1)]), { foot: ["Sum", "", "", num(W), num(sum(r[5].map((q, i) => q * s.w[i])), 1)] }));
      fill(f, W ? fx(`*score* = {sum of points|sum of weights} = {${num(sum(r[5].map((q, i) => q * s.w[i])), 1)}|${num(W)}} = ${num(score, 1)}`) : null);
    };
  });
}
function buildAsk() {
  tool("t-ask", (host, ui) => {
    const s = S.ask, out = el("h3"), text = say(""), list = el("ul", { class: "checks" }), rank = ui.slider({ label: "Place in the ranking", min: 1, max: 138, get: () => s.rank, set: x => { s.rank = x; }, fmt: x => String(x) }), gain = ui.slider({ label: "Price since the purchase", min: -30, max: 60, get: () => s.gain, set: x => { s.gain = x; }, fmt: x => pct(x, 0) }), wait = ui.check({ label: "Its stop was hit in the last 7 days", get: () => s.wait, set: x => { s.wait = x; } });
    fill(host, ui.head("What would the bot do?", "Describe a company and read the decision. This is the same order of checks as in the code."),
      ctl(ui.seg({ label: "The bot", items: [[true, "owns it"], [false, "does not own it"]], get: () => s.own, set: k => { s.own = k; } }), rank, gain, wait, ui.check({ label: "SPY is above its 200-day average", get: () => s.up, set: x => { s.up = x; } })),
      el("div", { class: "cols even", style: "padding-top:12px" }, stackd(out, text), list));
    return () => {
      gain.hidden = !s.own; wait.hidden = s.own;
      const slot = 1008 * (s.up ? 1 : .5), Q = s.own
        ? [["Fell 15% or more below the buying price?", s.gain <= -15, "Sold by its stop order", "The stop rests at Alpaca, so it works at any time of the session. The company is then blocked for 7 days."], ["Left the top 30?", s.rank > 30, "Sold", "At 10:35 AM at the earliest, when buying and selling prices are close together again. Its place goes to the best company the bot does not own."], ["Otherwise", true, "Kept", `Place ${s.rank} is good enough. ${s.rank > 10 ? "New companies are only bought from the top 10, but keeping one until place 30 avoids selling and buying back all the time." : ""}`]]
        : [["Stopped out in the last 7 days?", s.wait, "Not bought", "A company that just lost 15% has to wait a week, so the bot does not run into the same fall twice."], ["Outside the top 10?", s.rank > 10, "Not bought", "Only the ten best are bought."], ["Otherwise", true, "Bought, if one of the ten places is free", `For about ${usd(slot)}. ${s.up ? "" : "That is half the usual amount, because SPY is below its 200-day average. "}A stop order 15% below the buying price follows at once.`]];
      const hit = Q.findIndex(q => q[1]);
      out.textContent = Q[hit][2]; out.className = s.own && hit < 2 ? "down" : !s.own && hit === 2 ? "up" : ""; text.textContent = Q[hit][3];
      fill(list, Q.map(([q, yes], i) => el("li", { class: i === hit ? "ok" : "", style: i > hit ? "opacity:.45" : "" }, el("span", { class: "m", text: i + 1 }), el("span", { text: q }), el("b", { text: i > hit ? "" : i === 2 ? "" : yes ? "yes" : "no" }))));
    };
  });
}
function buildFew() {
  const G = D.small.trades.map(t => t[2] * 100).sort((a, b) => b - a), edges = [...seq(27).map(i => -35 + 5 * i), 100, 1000], names = D.small.trades.map(t => t).sort((a, b) => b[2] - a[2]);
  tool("t-few", (host, ui) => {
    const p = pic(), n = el("div"), text = say("");
    fill(host, ui.head("A few winners pay for everything", "All 358 trades of the live rule in the test, 2019 to 2026. Remove the best ones and see what is left."), ctl(ui.slider({ label: "Remove the best trades", min: 0, max: 40, get: () => S.few.cut, set: x => { S.few.cut = x; }, fmt: x => x ? `best ${x} removed` : "none removed" })), cols("", p, stackd(n, text)));
    return () => {
      const g = G.slice(S.few.cut), win = g.filter(x => x > 0), y = seq(edges.length - 1).map(i => g.filter(x => x >= edges[i] && x < edges[i + 1]).length), avg = mean(g);
      plot(p, { h: 250, label: "How many trades ended with which gain", n: y.length, cols: [{ y, c: i => edges[i] < 0 ? "--down" : "--up" }], lo: 0, yf: v => num(v, 0), xt: [[2, "−25%"], [7, "0%"], [12, "+25%"], [17, "+50%"], [27, "over 100%"]], tip: i => [i === 27 ? "More than +100%" : `${pct(edges[i], 0)} to ${pct(edges[i + 1], 0)}`, ["Trades", String(y[i])]] });
      fill(n, nums([["Average gain per trade", pct(avg), "after costs", tone(avg)], ["Trades that won", num(win.length / g.length * 100, 0) + "%"], ["Average winner", pct(mean(win), 0), "", "up"], ["Average loser", pct(mean(g.filter(x => x <= 0)), 0), "", "down"]]));
      text.innerHTML = S.few.cut ? `Without its best ${plural(S.few.cut, "trade")}, the average falls from ${pct(mean(G))} to <b>${pct(avg)}</b>${avg <= 0 ? ": the whole profit came from them" : ""}.` : `Most trades lose. The profit comes from rare big winners such as ${names[0][1]} (${pct(names[0][2] * 100, 0)}). That is normal for this kind of rule, but it also means that luck plays a large part.`;
    };
  });
}
/* growth chart with a table for several stored series of daily returns */
function growth(id, title, sub, src, names, spans, st, per, note) {
  const X = src === "small" ? dates(D.small.d0, D.small.days) : seq(D.crypto.ret.trained.length).map(i => new Date(Date.parse(D.crypto.d0 + "T12:00:00Z") + i * 864e5).toISOString().slice(0, 10)), R = D[src].ret;
  tool(id, (host, ui) => {
    const p = pic(), tab = el("div"), text = say("");
    fill(host, ui.head(title, sub), ctl(ui.seg({ label: "Period", items: Object.entries(spans).map(([k, x]) => [k, x[0]]), get: () => st.span, set: k => { st.span = k; } })), cols("", el("div", {}, p, legend(names.map(([, t, c]) => [t, c]))), stackd(tab, text)));
    return () => {
      const [, d0, d1] = spans[st.span], a = X.findIndex(d => d >= d0), e = d1 ? X.findIndex(d => d >= d1) : -1, b = e < 0 ? X.length : e, M = names.map(([k, t, c]) => [t, c, measure(R[k].slice(a, b).map(x => x / 1e5), per)]), at = i => X[clamp(a + i - 1, a, b - 1)];
      plot(p, { h: 310, log: per === 365 || b - a > 1200, label: "Growth of $10,000", lines: [...M].reverse().map(([t, c, m], i) => ({ name: t, y: span(m), c, w: i === M.length - 1 ? 2.6 : 1.7 })), yf: v => v >= 1000 ? "$" + num(v / 1000, v % 1000 ? 1 : 0) + "k" : usd(v), xf: i => mon(at(i)), tip: i => [day(at(i)), ...M.map(([t, c, m]) => [t, usd(m.eq[i] * 1e4), "", c])] });
      fill(tab, compare(M, per)); text.innerHTML = note(M.map(x => x[2]), st.span);
    };
  });
}
function buildSmallResults() {
  growth("t-sres", "Eight years of testing", "Trained: every month the weights are learned from the 36 months before, then used for the next month. All costs included, companies that disappeared too.", "small",
    [["trained", "Trained weights (live)", "--s3"], ["fixed", "Fixed weights", "--s2"], ["nostop", "Trained, without a stop", "--s7"], ["all", "All newer companies", "--s6"], ["spy", "Just holding SPY", "--mut"]],
    { all: ["All, 2019 to today", "2019-01-01"], old: ["2019–2023", "2019-01-01", "2024-01-01"], new: ["2024 to today", "2024-01-01"] }, S.sres, 252,
    (m, k) => k === "new" ? `Since 2024 the ranking earned more than SPY. In the years before it earned much less. Two periods with opposite answers are not a proof.` : `The trained rule made <b>${pct(m[0].total * 100, 0)}</b>, simply holding SPY made <b>${pct(m[4].total * 100, 0)}</b> with a smaller worst fall. Buying every newer company made only ${pct(m[3].total * 100, 0)}, so the ranking does help, but not enough to beat SPY.`);
}

/* ---------- crypto */
const coinDay = i => new Date(Date.parse(D.coins.BTC.d0 + "T12:00:00Z") + i * 864e5).toISOString().slice(0, 10);
const GATE = (() => { const c = D.coins.BTC.c; return c.map((x, i) => i >= 99 && x > mean(c.slice(i - 99, i + 1))); })();
function breakout({ sym, n, m, hold, gate, cost }, from = 100) {
  const { c, h, l } = D.coins[sym], fee = cost ? D.crypto.cost[sym] / 1e5 : 0, T = []; let p = null;
  for (let i = Math.max(from, n); i < c.length - 1; i++) {                                                   // the last day is not finished
    if (p != null) { const why = c[i] < Math.min(...l.slice(i - m, i)) ? "low" : i - p >= hold ? "time" : ""; if (why) { T.push({ a: p, b: i, g: c[i] / c[p] * (1 - fee) ** 2 - 1, why }); p = null; } else continue; }
    if (c[i] > Math.max(...h.slice(i - n, i)) && (!gate || GATE[i])) p = i;
  }
  if (p != null) T.push({ a: p, b: c.length - 2, g: c[c.length - 2] / c[p] * (1 - fee) ** 2 - 1, why: "open" });
  return T;
}
function buildCoin() {
  const SP = { all: ["All", "2024-01-01"], y24: ["2024", "2024-01-01", "2025-01-01"], y25: ["2025", "2025-01-01", "2026-01-01"], y26: ["2026", "2026-01-01"] };
  tool("t-coin", (host, ui) => {
    const s = S.coin, p = pic(), n = el("div"), text = say(""), k = el("div");
    fill(host, ui.head("Follow the rule on one coin", "A green triangle is a purchase, a red one a sale. The real bot compares 32 coins and holds at most three."),
      ctl(ui.seg({ label: "Coin", items: [["BTC", "Bitcoin"], ["ETH", "Ether"], ["SOL", "Solana"], ["DOGE", "Dogecoin"]], get: () => s.sym, set: x => { s.sym = x; } }), ui.seg({ label: "Period", items: Object.entries(SP).map(([a, b]) => [a, b[0]]), get: () => s.span, set: x => { s.span = x; } })),
      ctl(ui.slider({ label: "Buy above the high of", min: 5, max: 60, get: () => s.n, set: x => { s.n = x; }, fmt: x => x + " days" }), ui.slider({ label: "Sell below the low of", min: 3, max: 40, get: () => s.m, set: x => { s.m = x; }, fmt: x => x + " days" }), ui.slider({ label: "Hold at most", min: 1, max: 60, get: () => s.hold, set: x => { s.hold = x; }, fmt: x => plural(x, "day") }), ui.check({ label: "Only while Bitcoin is above its 100-day average", get: () => s.gate, set: x => { s.gate = x; } }), ui.check({ label: "Count fees", get: () => s.cost, set: x => { s.cost = x; } })),
      cols("", el("div", {}, p, k), stackd(n, text)));
    return () => {
      const [, d0, d1] = SP[s.span], C = D.coins[s.sym], a = Math.round((Date.parse(d0) - Date.parse(D.coins.BTC.d0)) / 864e5), b = Math.min(C.c.length - 1, d1 ? Math.round((Date.parse(d1) - Date.parse(D.coins.BTC.d0)) / 864e5) : 1e9), T = breakout(s).filter(t => t.a >= a && t.a < b), x = seq(b - a);
      const zones = []; if (s.gate) { let z = null; for (const i of [...x, b - a]) { const off = i < b - a && !GATE[a + i]; if (off && z == null) z = i; if (!off && z != null) { zones.push({ a: z, b: i, c: "--mut", o: .13 }); z = null; } } }
      const hi = x.map(i => Math.max(...C.h.slice(a + i - s.n, a + i))), few = b - a < 500, tot = T.reduce((e, t) => e * (1 + t.g), 1) - 1, win = T.filter(t => t.g > 0), hold = C.c[b - 1] / C.c[a] - 1;
      plot(p, { h: 330, label: `${s.sym} price with the purchases and sales of the rule`, zones, lines: [few && { name: "High", y: hi, c: "--up", dash: 1, w: 1.2 }, few && { name: "Low", y: x.map(i => Math.min(...C.l.slice(a + i - s.m, a + i))), c: "--down", dash: 1, w: 1.2 }, { name: s.sym, y: x.map(i => C.c[a + i]), c: "--s7" }].filter(Boolean), yf: v => v < 5 ? usd(v, 2) : usd(v), xf: i => mon(coinDay(a + i)),
        dots: T.flatMap(t => [{ x: t.a - a, y: C.c[t.a], c: "--up", s: "up" }, t.why !== "open" && t.b < b && { x: t.b - a, y: C.c[t.b], c: "--down", s: "down" }].filter(Boolean)), tip: i => { const t = T.find(t => a + i >= t.a && a + i <= t.b); return [day(coinDay(a + i)), ["Close", price(C.c[a + i]), "", "--s7"], [`High of ${s.n} days`, price(hi[i])], t && ["Trade", pct(t.g * 100), tone(t.g)]]; } });
      fill(k, legend([[s.sym, "--s7"], ...(few ? [[`High of ${s.n} days`, "--up"], [`Low of ${s.m} days`, "--down"]] : []), ...(s.gate ? [["No buying: Bitcoin below its average", "--mut", 1]] : [])]));
      fill(n, nums([["The rule, all trades", pct(tot * 100, 0), s.cost ? "after fees" : "without fees", tone(tot)], ["Holding the coin", pct(hold * 100, 0), "", tone(hold)], ["Trades", String(T.length), T.length ? `${win.length} won` : ""], ["Cost per trade", s.cost ? num(D.crypto.cost[s.sym] / 1e5 * 200, 2) + "%" : "0%", "buy and sell"]]));
      const live = s.n === 20 && s.m === 10 && s.hold === 7 && s.gate;
      text.innerHTML = `${live ? "This is the live rule, here with one coin." : "You changed the rule. The live one uses 20 days, 10 days, at most 7 days and the Bitcoin filter."} ${s.gate ? "Switch the Bitcoin filter off to see the trades it avoids." : "Without the filter the rule also buys short rallies in a falling market."}`;
    };
  });
}
function buildCoinScore() {
  const N = { calm: ["Calm", "Small daily moves"], nolotto: ["No huge jump", "No single day with an extreme gain"], liquid: ["Volume", "A lot of money is traded"], high: ["Near its high", "Close to the highest price of 30 days"], smooth: ["No steady climb", "It has not already climbed in a straight line"] }, K = ["calm", "nolotto", "liquid", "high", "smooth"], w = K.map(k => D.crank.weights[k]), W = sum(w.map(Math.abs)); let sel = D.crank.rows[0][0];
  tool("t-cscore", (host, ui) => {
    const list = el("ol", { class: "rank" }), tab = el("div"), t = el("h4"), f = el("div");
    fill(host, ui.head("Which coin first?", "The ranking of Dec 24, 2026. If more than three coins reach a new high, the best score is bought first."), el("div", { class: "cols even", style: "padding-top:10px" }, list, stackd(t, tab, f)));
    return () => {
      fill(list, D.crank.rows.slice(0, 10).map((r, i) => el("li", {}, el("button", { type: "button", "aria-pressed": String(r[0] === sel), onclick: () => { sel = r[0]; ui.redraw(); } }, el("span", { class: "n", text: i + 1 }), el("span", { class: "s", text: r[0] }), el("span", { class: "bar" }, el("i", { style: `width:${r[1]}%;background:var(--s7)` })), el("span", { class: "v", text: num(r[1], 0) }), el("span", { class: "d", text: pct(r[2], 0) })))));
      const r = D.crank.rows.find(x => x[0] === sel), pts = K.map((k, i) => r[3][k] * Math.abs(w[i])); t.textContent = `${sel}: ${num(-r[2], 1)}% below its 20-day high`;
      fill(tab, table(["KPI", "Better than", "Weight", "Points"], K.map((k, i) => [el("span", { title: N[k][1] }, N[k][0]), num(r[3][k], 0) + "%", num(Math.abs(w[i]), 3), num(pts[i], 1)]), { foot: ["Sum", "", num(W, 3), num(sum(pts), 1)] })); fill(f, fx(`*score* = {${num(sum(pts), 1)}|${num(W, 3)}} = ${num(sum(pts) / W, 0)}`), foot("Right column of the list: how far the coin is below its 20-day high."));
    };
  });
}
function buildFee() {
  tool("t-fee", (host, ui) => {
    const s = S.fee, p = pic(), text = say(""), x = seq(101);
    fill(host, ui.head("Why the bot does not trade every few minutes", "Money left after one year if the trades themselves neither win nor lose, only by paying costs."), ctl(ui.slider({ label: "Trades a month (buy and sell)", min: 0, max: 100, get: () => s.n, set: v => { s.n = v; }, fmt: v => String(v) }), ui.slider({ label: "Cost of one coin trade", min: .3, max: 1.5, step: .05, get: () => s.c, set: v => { s.c = v; }, fmt: v => num(v) + "%" })), cols("", el("div", {}, p, legend([["Coins", "--s7"], ["Large US stocks, 0.06% a trade", "--s1"]])), stackd(text)));
    return () => {
      const left = (c, n) => 100 * (1 - c / 100) ** (12 * n), a = left(s.c, s.n), b = left(.06, s.n);
      plot(p, { h: 250, label: "Money left after a year by number of trades", lines: [{ name: "Stocks", y: x.map(n => left(.06, n)), c: "--s1" }, { name: "Coins", y: x.map(n => left(s.c, n)), c: "--s7", w: 2.5 }], lo: 0, hi: 100, yf: v => "$" + num(v, 0), xt: [0, 20, 40, 60, 80, 100].map(v => [v, v ? String(v) : "0 trades"]), cur: s.n, dots: [{ x: s.n, y: a, c: "--s7", t: "$" + num(a, 0) }], tip: i => [`${plural(i, "trade")} a month`, ["Coins", "$" + num(left(s.c, i), 1), "", "--s7"], ["Large stocks", "$" + num(left(.06, i), 1), "", "--s1"]] });
      text.innerHTML = `With ${plural(s.n, "trade")} a month, $100 in coins shrinks to <b>$${num(a, 0)}</b> in a year, in large stocks to $${num(b, 0)}. The method has to win this back before it earns anything. In the study, <b>none of 792</b> rules on 5- and 10-minute bars managed that with coins. So the bot decides once a day and trades rarely.`;
    };
  });
}
function buildCryptoResults() {
  S.cres = S.cres || { span: "new" };
  growth("t-cres", "Good years and bad years", "The rule was tuned on 2021 to 2024. The years after that are the real check.", "crypto",
    [["trained", "Trained weights (live)", "--s7"], ["fixed", "Fixed weights", "--s2"], ["nofilter", "Without the Bitcoin filter", "--s1"], ["btc", "Just holding Bitcoin", "--mut"]],
    { all: ["All, Apr 2021 to today", "2021-04-01"], old: ["2021–2024, tuned here", "2021-04-01", "2025-01-01"], new: ["2025 to today, check", "2025-01-01"] }, S.cres, 365,
    (m, k) => k === "new" ? `Since 2025 Bitcoin lost ${num(-m[3].total * 100, 0)}%. The rule made <b>${pct(m[0].total * 100, 0)}</b> because the filter kept it in cash most of the time. That is a good sign, but only ${num(m[0].years, 0)} years long.` : `The large numbers of 2021 to 2024 are partly the result of choosing this rule on exactly these years. Look at the check period before you believe them.`);
}

/* ---------- options */
const ncdf = x => { const t = 1 / (1 + .3275911 * Math.abs(x) / Math.SQRT2), e = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - .284496736) * t + .254829592) * t * Math.exp(-x * x / 2); return x >= 0 ? .5 * (1 + e) : .5 * (1 - e); };
const RF = .04, DIV = .013, SMILE = D.options.model;                                                              // SMILE: expected movement = k x VIX, skew a and b
const evenRound = x => { const r = Math.round(x); return Math.abs(x % 1) === .5 && r % 2 ? r - 1 : r; };             // as Python rounds: an exact half goes to the even number
const ivAt = (k, s, t, atm) => { const m = Math.log(k / (s * Math.exp((RF - DIV) * t))) / (atm * Math.sqrt(Math.max(t, 1e-6))); return Math.max(.03, atm * (1 - SMILE.a * m + SMILE.b * m * m)); };
function put(s, k, t, vol) { const q = vol * Math.sqrt(t), d1 = (Math.log(s / k) + (RF - DIV + vol * vol / 2) * t) / q, d2 = d1 - q; return { d1, d2, price: k * Math.exp(-RF * t) * ncdf(-d2) - s * Math.exp(-DIV * t) * ncdf(-d1), delta: -Math.exp(-DIV * t) * ncdf(-d1) }; }
function spread({ s, vix, days, delta, width }) {
  const t = Math.max(1, days) / 365, atm = SMILE.k * vix / 100, P = k => put(s, k, t, ivAt(k, s, t, atm)); let lo = Math.max(Math.floor(s * .6), Math.ceil(s * Math.exp((RF - DIV) * t - atm * Math.sqrt(t / SMILE.b)))), hi = Math.floor(s * 1.4);
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (Math.abs(P(m).delta) < delta) lo = m; else hi = m; }
  const k1 = Math.abs(Math.abs(P(lo).delta) - delta) <= Math.abs(Math.abs(P(hi).delta) - delta) ? lo : hi, k2 = evenRound(k1 - width / 100 * s), a = P(k1), b = P(k2), half = x => Math.max(.01, .015 * x) + .0002;                    // half the gap between bid and ask, and a fee of 2 cents per 100 shares
  const credit = a.price - b.price - half(a.price) - half(b.price), loss = k1 - k2 - credit;
  return { k1, k2, a, b, t, atm, iv1: ivAt(k1, s, t, atm), iv2: ivAt(k2, s, t, atm), credit, loss, even: k1 - credit, n: Math.floor(100818 * .25 * .1 / (loss * 100)) };
}
function weeksBelow(fall, sessions) { let all = 0, bad = 0, up = 0, badUp = 0; for (let i = SPY.at("1994-01-03"); i + sessions < SPY.n; i++) { const f = SPY.c[i + sessions] / SPY.c[i] - 1 < -fall, u = SPY.c[i] > SPY.avg(i + 1, 200); all++; bad += f; up += u; badUp += f && u; } return [bad / all, badUp / up, up]; }
function buildSpread() {
  tool("t-opt", (host, ui) => {
    const o = S.opt, p = pic(), n = el("div"), text = say(""), f = el("div", { class: "fgrid two" });
    fill(host, ui.head("Build the weekly spread yourself", "Two options at once: sell the insurance, and buy a cheaper one further down that limits the loss."),
      ctl(ui.slider({ label: "SPY now", min: 600, max: 850, get: () => Math.round(o.s), set: x => { o.s = x; }, fmt: x => usd(x) }), ui.slider({ label: "VIX, the market's fear level", min: 10, max: 60, step: .5, get: () => o.vix, set: x => { o.vix = x; }, fmt: x => num(x, 1) }), ui.slider({ label: "Days until expiry", min: 2, max: 45, get: () => o.days, set: x => { o.days = x; }, fmt: x => x + " days" }), ui.slider({ label: "Delta of the sold option", min: .05, max: .5, step: .01, get: () => o.delta, set: x => { o.delta = x; }, fmt: x => num(x) }), ui.slider({ label: "Distance to the bought option", min: .5, max: 6, step: .5, get: () => o.width, set: x => { o.width = x; }, fmt: x => num(x, 1) + "% of SPY" })),
      cols("", p, stackd(n, text)), el("div", { class: "pad" }, f));
    return () => {
      const q = spread(o), lo = Math.floor(Math.min(q.k2 - (q.k1 - q.k2) * .7, o.s * .95)), hi = Math.ceil(o.s * 1.03), xs = seq(161).map(i => lo + (hi - lo) * i / 160), pay = x => (q.credit - Math.max(0, q.k1 - x) + Math.max(0, q.k2 - x)) * 100, g = xs.map(pay), ses = Math.max(1, Math.round(o.days * 5 / 7)), fall = 1 - q.k1 / o.s, [w, wu] = weeksBelow(fall, ses);
      plot(p, { h: 330, label: "Gain or loss of one spread at expiry for every price of SPY", xs, base: 0, lines: [{ name: "Gain", y: g, c: "--s5", w: 2.6, fill: 1 }], yf: v => usd(v), xt: [q.k2, q.k1, Math.round(o.s)].sort((a, b) => a - b).map(v => [v, usd(v)]), zones: [], dots: [{ x: q.k1, y: pay(q.k1), c: "--down", t: "sell", dy: -10 }, { x: q.k2, y: pay(q.k2), c: "--up", t: "buy", dy: 20 }, { x: o.s, y: pay(o.s), c: "--s4", t: "", dy: 20 }], cur: o.s, tip: i => ["SPY at " + usd(xs[i], 1), ["One spread", susd(g[i], 0), tone(g[i])]] });
      fill(n, nums([["You receive now", usd(q.credit * 100), "per spread, after costs", "up"], ["Most you can lose", usd(q.loss * 100), "", "down"], ["Break-even", usd(q.even, 2), `${num((1 - q.even / o.s) * 100, 1)}% below SPY`], ["Spreads in this account", q.credit > 0 ? String(q.n) : "0", `risk ${usd(q.n * q.loss * 100)}`]]));
      text.innerHTML = q.credit <= 0 ? "The costs are higher than the payment. No trade." : `The full gain needs SPY to end above ${usd(q.k1)}. The formula gives that a <b>${num(ncdf(q.a.d2) * 100, 0)}%</b> chance. Since 1994, SPY fell more than ${num(fall * 100, 1)}% within ${plural(ses, "trading day")} in <b>${num(w * 100, 1)}%</b> of all cases, and in ${num(wu * 100, 1)}% when it started above its 200-day average. One full loss costs as much as <b>${num(q.loss / q.credit, 0)}</b> full gains.`;
      const F = (t, x, s, now) => el("div", { class: "fbox" }, el("h4", { text: t }), ...x.map(fx), s && el("p", { text: s }), now && el("p", { class: "now num", text: now }));
      fill(f, F("Expected movement", [`*σ*_{0} = ${num(SMILE.k)} × {*VIX*|100}`, `*σ* = *σ*_{0} × (1 − ${num(SMILE.a)} *m* + ${num(SMILE.b)} *m*^{2})`], "Lower strikes get a higher value, because people pay extra for protection against big falls. m says how far the strike is from today's price.", `σ₀ = ${num(q.atm * 100, 1)}%, sold option ${num(q.iv1 * 100, 1)}%, bought option ${num(q.iv2 * 100, 1)}% a year`),
        F("Black-Scholes price of a put", ["*d*_{1} = {ln(*S*/*K*) + (*r* − *q* + *σ*^{2}/2) *T*|*σ*√*T*}", "*d*_{2} = *d*_{1} − *σ*√*T*", "*put* = *K e*^{−*rT*} *N*(−*d*_{2}) − *S e*^{−*qT*} *N*(−*d*_{1})"], "S price of SPY, K strike, T time in years, r interest 4%, q dividends 1.3%, N the normal distribution.", `Sold: ${usd(q.a.price, 2)} (d₁ ${num(q.a.d1)}), bought: ${usd(q.b.price, 2)}`),
        F("Limits of the trade", ["*payment* = *put*_{sold} − *put*_{bought} − *costs*", "*largest loss* = *K*_{sold} − *K*_{bought} − *payment*"], "Costs per option: 1.5% of its price, at least 1 cent a share. The payment is after these costs.", `${q.k1} − ${q.k2} − ${num(q.credit)} = ${num(q.loss)} per share`),
        F("How many spreads", ["*number* = {*account* × 25% × 10%|*largest loss* × 100}"], "Rounded down. One bad week can cost at most 2.5% of the account.", `$100,818 × 2.5% ÷ ${usd(q.loss * 100)} = ${num(100818 * .025 / (q.loss * 100), 1)}, so ${q.n}`));
    };
  });
}
function buildWeeks() {
  tool("t-weeks", (host, ui) => {
    const w = D.options.weeks, gain = k => { const e = D.options.e[k]; return pct((e[e.length - 1] / e[0] - 1) * 100, 0); }, y = w.map(x => x[1] / 100), win = y.filter(x => x > 0), los = y.filter(x => x <= 0), p = pic();
    fill(host, ui.head("What selling insurance feels like", `Every weekly spread the rule would have sold on real option prices, Feb 2024 to Dec 2026, in % of the money of this strategy.`), cols("", p, stackd(nums([["Weeks that won", num(win.length / y.length * 100, 0) + "%"], ["Average winner", pct(mean(win)), "", "up"], ["Average loser", pct(mean(los)), "", "down"], ["Worst week", pct(Math.min(...y)), "", "down"]]), say(`Many small gains, then one week takes back the gain of ${num(-mean(los) / mean(win), 0)} good ones. Over these three years the strategy made about ${gain("bps_20d_7+trend")}, holding SPY about ${gain("spy")}. A longer test from 2009 to 2026 had to calculate the option prices and made about nothing. It is only a rough guide: on nearly the same trades since 2024, calculated prices gave +12% and real ones +23%.`))));
    return () => plot(p, { h: 260, label: "Result of every weekly spread", cols: [{ y, c: (i, v) => v > 0 ? "--up" : "--down" }], base: 0, yf: v => pct(v, 0), xf: i => mon(w[i][0]), tip: i => ["Week from " + day(w[i][0]), ["Result", pct(y[i], 2), tone(y[i])]] });
  });
}
