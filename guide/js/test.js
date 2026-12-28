/* ---------- the monthly training, month by month */
const KN = { lowvol: "Calm price", high: "Near its high", new: "New on the market", liq: "Traded a lot", mom6: "6-month gain", momx: "Earlier gain", trend: "Trend", rev: "Fell last month",
  mom7: "7-day gain", mom30: "30-day gain", mom90: "90-day gain", smooth: "Steady climb", calm: "Calm price", liquid: "Traded a lot", nolotto: "No huge jump", rev1: "Fell yesterday", resid: "Gain beyond Bitcoin's" };
const mAdd = (iso, k) => { const d = new Date(iso.slice(0, 7) + "-15T12:00:00Z"); d.setUTCMonth(d.getUTCMonth() + k); return d.toISOString().slice(0, 7); };
const mNum = iso => +iso.slice(0, 4) + (+iso.slice(5, 7) - 1 + (iso.length > 7 ? (+iso.slice(8, 10) - 1) / 31 : 0)) / 12;
const parts = (y, k) => seq(k).map(i => y.slice(Math.round(i * y.length / k), Math.round((i + 1) * y.length / k)).filter(v => v != null)).map(a => a.length ? mean(a) / 10 : null);
const WALK = { small: { name: "Small companies", first: "2018-02", k: 5, ahead: "21 trading days", what: "companies", groups: ["Best fifth", "2nd", "3rd", "4th", "Worst fifth"], c: "--s3" }, crypto: { name: "Crypto", first: "2021-04", k: 3, ahead: "7 days", what: "coins", groups: ["Best third", "Middle", "Worst third"], c: "--s7" } };
/* hit score = rank correlation between the places of the ranking (y is in that order, best first) and the later returns */
function places(v) { const o = seq(v.length).sort((a, b) => v[a] - v[b]), r = Array(v.length); for (let i = 0; i < o.length;) { let j = i; while (j + 1 < o.length && v[o[j + 1]] === v[o[i]]) j++; for (let k = i; k <= j; k++) r[o[k]] = (i + j) / 2; i = j + 1; } return r; }
function hit(y) { const k = seq(y.length).filter(i => y[i] != null); if (k.length < 5) return null; const a = places(k.map(i => -i)), b = places(k.map(i => y[i])), ma = mean(a), mb = mean(b); return sum(k.map((_, i) => (a[i] - ma) * (b[i] - mb))) / Math.sqrt(sum(a, x => (x - ma) ** 2) * sum(b, x => (x - mb) ** 2)); }
const HITS = {}, hits = who => HITS[who] = HITS[who] || D[who].months.map(m => hit(m.y));
function stairs(host, M, W, i, pick) {
  const rows = seq(7).map(k => clamp(i - 3, 0, M.length - 7) + k), wide = Math.max(250, host.clientWidth), left = 78, H = rows.length * 34 + 28, x0 = Math.max(mNum(W.first), mNum(mAdd(M[rows[0]].to, -36))), x1 = mNum(mAdd(M[rows[6]].m, 1)), X = v => left + (v - x0) / (x1 - x0) * (wide - left - 4), svg = sv("svg", { viewBox: `0 0 ${wide} ${H}`, height: H, role: "img", "aria-label": "Seven trainings, each one month later than the one before" });
  for (let y = Math.ceil(x0); y <= x1; y++) svg.append(sv("line", { class: "gridl", x1: X(y), x2: X(y), y1: 0, y2: H - 24 }), sv("text", { x: X(y), y: H - 6, "text-anchor": X(y) > wide - 18 ? "end" : "middle" }, String(y)));
  rows.forEach((r, k) => {
    const m = M[r], y = k * 34 + 7, on = r === i, a = X(Math.max(x0, mNum(mAdd(m.to, -36)) + (+m.to.slice(8) - 1) / 372)), b = X(mNum(m.to)), c = X(mNum(m.m + "-01")), d = X(mNum(mAdd(m.m, 1))), g = sv("g", { opacity: on ? 1 : .38, style: "cursor:pointer" });
    g.append(sv("rect", { x: 0, y: y - 7, width: wide, height: 34, fill: "transparent" }), sv("text", { x: 0, y: y + 14, class: on ? "t" : "" }, mon(m.m + "-01")), sv("rect", { x: a, y, width: Math.max(2, b - a), height: 20, rx: 4, fill: V(W.c), opacity: .45 }), sv("rect", { x: b + 1, y: y + 8, width: Math.max(1, c - b - 2), height: 4, fill: V("--edge") }), sv("rect", { x: c, y, width: Math.max(4, d - c), height: 20, rx: 3, fill: V("--acc") }));
    g.addEventListener("click", () => pick(r)); svg.append(g);
  });
  host.replaceChildren(svg);
}
function buildWalk() {
  tool("t-walk", (host, ui) => {
    const s = S.walk, p = pic(), p2 = pic(), p3 = pic(), w = el("div", { class: "stackd", style: "gap:10px" }), text = say(""), t1 = el("h4"), t2 = el("h4"), M = () => D[s.who].months;
    const sl = ui.slider({ label: "Month", min: 0, max: 95, get: () => s.i, set: x => { s.i = x; }, fmt: x => mon(M()[Math.min(x, M().length - 1)].m + "-01") }), inp = sl.querySelector("input"), pick = i => { s.i = i; ui.redraw(); };
    fill(host, ui.head("Go through every training", "Each row is one training. The light bar is what the model learned from, the blue block is the month in which it was tested. Click a row or a month."),
      ctl(ui.seg({ label: "Ranking", items: Object.entries(WALK).map(([k, x]) => [k, x.name, x.c]), get: () => s.who, set: k => { s.who = k; s.i = M().length - 2; } }), sl, el("div", { class: "row" }, ui.btn("Month back", () => { s.i = Math.max(0, s.i - 1); }), ui.btn("Next month", () => { s.i = Math.min(M().length - 1, s.i + 1); })), ui.seg({ label: "Result of", items: [[false, "This month"], [true, "All months"]], get: () => s.all, set: k => { s.all = k; } })),
      cols("", el("div", {}, p, legend([["Learned from", "--mut", 1], ["Waiting: results not known yet", "--edge"], ["Tested in", "--acc", 1]])), el("div", { class: "stackd", style: "padding-top:12px" }, t1, w)),
      cols("", el("div", {}, t2, p2, p3), el("div", { class: "stackd" }, text)));
    return () => {
      const L = M(), W = WALK[s.who], i = s.i = clamp(s.i, 0, L.length - 1), m = L[i], keys = D[s.who].keys, W1 = sum(m.w.map(Math.abs)) || 1, prev = i ? L[i - 1].w : null, W0 = prev ? sum(prev.map(Math.abs)) || 1 : 1, H = hits(s.who), all = s.all, known = all || m.y.some(v => v != null), done = L.filter(x => x.y.some(v => v != null)), g = all ? seq(W.k).map(k => mean(done.map(x => parts(x.y, W.k)[k]))) : parts(m.y, W.k);
      inp.max = L.length - 1; inp.style.setProperty("--p", i / (L.length - 1) * 100 + "%");
      stairs(p, L, W, i, pick); t1.textContent = `Weights learned up to ${day(m.to)}`;
      const row = keys.map((k, j) => [KN[k], m.w[j] / W1 * 100, prev ? prev[j] / W0 * 100 : null]).filter(r => r[1] || r[2]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])), mx = Math.max(...row.map(r => Math.abs(r[1])));
      fill(w, row.map(([n, v, o]) => el("div", { style: "display:grid;grid-template-columns:minmax(104px,1fr) minmax(0,1.5fr) 44px;gap:10px;align-items:center;font-size:15px" }, el("span", { text: n }), el("div", { class: "bar", style: "overflow:visible" }, el("i", { style: `width:${Math.max(.8, Math.abs(v) / mx * 100)}%;background:${v < 0 ? "var(--down)" : V(W.c)}` }), o != null && el("i", { title: "month before", style: `left:${clamp(Math.abs(o) / mx * 100, 0, 100)}%;width:2px;top:-3px;bottom:-3px;background:var(--txt)` })), el("b", { class: "num", style: "text-align:right", text: num(v, 0) + "%" }))), foot(`Thin line: the month before.${row.some(r => r[1] < 0) ? " Red: more of it counts against the coin." : ""}`));
      t2.textContent = all ? `Average gain in the next ${W.ahead}, all ${done.length} months` : `What happened in the ${W.ahead} after the start of ${mon(m.m + "-01")}`;
      if (known) plot(p2, { h: 200, n: W.k, label: "Average return by place in the ranking", cols: [{ y: g, c: (_, v) => v >= 0 ? "--up" : "--down" }], base: 0, yf: v => pct(v, Math.max(...g.map(Math.abs)) < 3 ? 1 : 0), xt: W.groups.map((t, k) => [k, p2.clientWidth < 460 ? t.replace(/ (fifth|third)$/, "") : t]), tip: k => [W.groups[k], ["Average return", pct(g[k]), tone(g[k])]] });
      else fill(p2, foot(`Not known yet. These ${W.ahead} are not over, so this month cannot teach anything either.`));
      plot(p3, { h: 150, label: "Hit score of the ranking in every month", cols: [{ y: H, c: (_, v) => v >= 0 ? "--up" : "--down" }], on: all ? null : i, base: 0, yf: v => num(v, 1), xf: k => mon(L[k].m + "-01"), pick, tip: k => [mon(L[k].m + "-01"), ["Hit score", H[k] == null ? "not known yet" : num(H[k], 2), tone(H[k] || 0)]] });
      const ic = H.filter(x => x != null), good = ic.filter(x => x > 0).length, h = H[i];
      text.innerHTML = (all ? (s.who === "small" ? `Over all months, the best fifth gained <b>${pct(g[0])}</b> in the next ${W.ahead}, the worst fifth <b>${pct(g[4])}</b>. This difference is what the bot tries to earn.` : `The best third did <b>not</b> gain more than the worst third. Most coins with good places did a little better, but a few coins with bad places had huge gains. So for coins the ranking alone is not enough: the 20-day high and the Bitcoin filter do most of the work.`)
        : h == null ? "The result of this month is still open." : `Hit score of this ranking: <b class="${tone(h)}">${num(h)}</b>. ${h > .05 ? "It was useful: better places mostly did better." : h < -.05 ? "It was wrong this time: worse places did better." : "It said almost nothing about what followed."}`)
        + `<br><br>The hit score compares the order of the ranking with the order of the results: +1 is perfect, 0 is a coin toss, −1 is upside down. Over ${ic.length} months it was <b>${num(mean(ic), 2)}</b> on average, and above zero in <b>${good}</b> of them. That is a small advantage, not a crystal ball.`;
    };
  });
}

/* ---------- how much history to learn from */
const WINDOWS = {
  small: { name: "Small companies", c: "--s3", rows: [["12 months", .076], ["24 months", .076], ["36 months, live", .072], ["60 months", .071], ["All history", .068], ["Fixed weights", .063]], text: "Recent data was slightly better than old data for the small companies: weights learned from the newest year beat weights from older years by about 0.02. All windows are close together, and the uncertainty is about 0.015. <b>So the choice between 12 and 60 months hardly matters.</b> Three years keeps the weights calm and still drops old market behaviour." },
  crypto: { name: "Crypto", c: "--s7", rows: [["6 months", .055], ["12 months", .067], ["24 months", .077], ["36 months, live", .079], ["All history", .08]], text: "Coins need more data, because there are only about 30 of them. <b>Six months was clearly too short.</b> From two years on, it stops getting better." },
  five: { name: "5-minute methods", c: "--s2", rows: [["10 days", -27, -30], ["20 days", -18, -21], ["60 days", -7, -4], ["250 days", -7, -1], ["All history", -4, -7]], text: "Here the bot always traded the three setups that had been best recently. <b>The shorter the memory, the bigger the loss.</b> What worked in the last two weeks was mostly luck, so chasing it only adds costs. No window made money, and only 1 of 208 setups was positive in both years." }
};
function buildWindow() {
  let who = "small";
  tool("t-window", (host, ui) => {
    const p = pic(), leg = el("div"), text = say("");
    fill(host, ui.head("How much history should a model learn from?", "The same test with different training windows."), ctl(ui.seg({ label: "Bot", items: Object.entries(WINDOWS).map(([k, x]) => [k, x.name, x.c]), get: () => who, set: k => { who = k; } })), cols("", el("div", {}, p, leg), stackd(text)));
    return () => {
      const W = WINDOWS[who], two = who === "five", R = W.rows, y = two ? R.flatMap(r => [r[1], r[2], null]).slice(0, -1) : R.map(r => r[1]), lb = R.map((r, i) => [two ? i * 3 + .5 : i, r[0]]);
      plot(p, { h: 260, n: y.length, label: "Test result for each training window", cols: [{ y, c: i => two && i % 3 === 1 ? "--s1" : W.c }], base: 0, lo: two ? -32 : 0, hi: two ? 2 : .09, yf: v => two ? pct(v, 0) : num(v, 2), xt: lb.map(([i, t]) => [i, host.clientWidth < 560 ? t.replace(/ (months|history|weights)/, "").replace(", live", "*").replace(" days", " d") : t]), tip: i => { const r = R[two ? Math.floor(i / 3) : i]; return two ? [r[0], ["2025", pct(r[1], 0), "down", W.c], ["2026", pct(r[2], 0), "down", "--s1"]] : [r[0], ["Hit score", num(r[1], 3), "", W.c]]; } });
      fill(leg, two ? legend([["Result in 2025", "--s2", 1], ["Result in 2026", "--s1", 1]]) : legend([["Average hit score in months the model had not seen, all days", W.c, 1]])); text.innerHTML = W.text;
    };
  });
}

/* ---------- which years were used to choose, and which to check */
const PLAN = [
  ["daily", "SPY daily", "--s4", [["1994-01", "2010-01", "tune"], ["2010-01", "2020-01", "check"], ["2020-01", "2026-12", "check"]], "The rule was chosen on 1994 to 2009 and checked twice, on 2010 to 2019 and on 2020 to today. It is the best-tested rule of all."],
  ["small", "Small companies", "--s3", [["2018-02", "2018-12", "tune"], ["2019-01", "2026-12", "roll"]], "The weights are learned again every month from the 36 months before, so every month since 2019 is a test month. The rest of the rule (ten companies, keep until place 30, 15% stop) was chosen on Nov 2023 to Jun 2025, so this part is less strictly tested."],
  ["options", "Options", "--s5", [["2018-01", "2024-01", "tune"], ["2024-02", "2026-12", "check"]], "Chosen on 2018 to 2023 with calculated option prices, checked with real option prices since Feb 2024. Later I also calculated 2009 to 2026: about zero."],
  ["crypto", "Crypto", "--s7", [["2021-04", "2025-01", "tune"], ["2025-01", "2026-12", "check"]], "The rule was chosen on Apr 2021 to 2024 and checked on 2025 and 2026. The coin weights are learned again every month."],
  ["small5", "Small 5-minute", "--s2", [["2024-01", "2026-01", "tune"], ["2026-01", "2026-12", "check"]], "205 setups were compared. None was positive after costs in both periods, and none of 36 ways to trade them made money in both 2025 and 2026, so this bot is paused."],
  ["trend5", "Trending stocks", "--s1", [["2025-12", "2026-08", "tune"], ["2026-08", "2026-12", "check"]], "Only one year of 5-minute data was used. All five methods lost in the months after they were chosen, so this bot is paused."]
];
function buildPlan() {
  let sel = "daily";
  tool("t-plan", (host, ui) => {
    const p = pic(), text = say("");
    fill(host, ui.head("Which years chose the rule, and which checked it?", "Click a bot. The years before 2018 are drawn narrower."), el("div", { class: "pad stackd", style: "gap:12px" }, p, el("div", { class: "legend" }, el("span", {}, el("i", { class: "key sq", style: "background:var(--mut);opacity:.35" }), "Chosen on these years"), el("span", {}, el("i", { class: "key sq", style: "background:var(--mut)" }), "Checked on these years"), el("span", {}, el("i", { class: "key sq", style: "background:var(--txt)" }), "Practice trading since Dec 22, 2026")), text));
    return () => {
      const wide = Math.max(250, p.clientWidth), small = wide < 560, left = small ? 0 : 140, rh = small ? 48 : 36, H = PLAN.length * rh + 28, cut = .22, X = v => left + (wide - left - 12) * (v < 2018 ? (v - 1994) / 24 * cut : cut + (v - 2018) / 9 * (1 - cut)), svg = sv("svg", { viewBox: `0 0 ${wide} ${H}`, height: H, role: "img", "aria-label": "Tuning and checking periods of every bot" });
      for (const y of small ? [1994, 2018, 2021, 2024, 2027] : [1994, 2010, 2018, 2020, 2022, 2024, 2026]) svg.append(sv("line", { class: "gridl", x1: X(y), x2: X(y), y1: 0, y2: H - 24 }), sv("text", { x: X(y), y: H - 6, "text-anchor": y === 1994 ? "start" : y > 2026 ? "end" : "middle" }, String(y)));
      PLAN.forEach(([k, name, c, segs], r) => {
        const y = r * rh + (small ? 22 : 9), on = k === sel, g = sv("g", { style: "cursor:pointer", opacity: on ? 1 : .55 });
        g.append(sv("rect", { x: 0, y: r * rh, width: wide, height: rh, fill: on ? V("--panel2") : "transparent", rx: 8 }), sv("text", { x: 8, y: small ? y - 6 : y + 14, class: on ? "t" : "" }, name));
        for (const [a, b, kind] of segs) { const l = X(mNum(a + "-01")), w = X(mNum(b + "-24")) - l; g.append(sv("rect", { x: l + .5, y, width: Math.max(2, w - 1.5), height: 18, rx: 3, fill: V(c), opacity: kind === "tune" ? .35 : 1 })); if (kind === "roll") for (let q = l + 7; q < l + w - 3; q += 7) g.append(sv("line", { x1: q, x2: q, y1: y, y2: y + 18, stroke: V("--panel"), opacity: .5 })); }
        g.append(sv("rect", { x: X(2026.99), y: y - 2, width: 5, height: 22, rx: 2, fill: V("--txt") })); g.addEventListener("click", () => { sel = k; ui.redraw(); }); svg.append(g);
      });
      p.replaceChildren(svg); const x = PLAN.find(r => r[0] === sel); text.innerHTML = `<b>${x[1]}.</b> ${x[4]}`;
    };
  });
}

/* ---------- luck: the best of many useless rules */
function rng(a) { return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function buildLuck() {
  tool("t-luck", (host, ui) => {
    const s = S.luck, p = pic(), n = el("div"), text = say("");
    fill(host, ui.head("Why the best backtest is often just lucky", "Simulated: every line is a rule that tosses coins and has no advantage at all. The best one of the test is then used for the next years."), ctl(ui.slider({ label: "Rules tried", min: 1, max: 1000, get: () => s.n, set: x => { s.n = x; }, fmt: x => num(x, 0) }), ui.slider({ label: "Years of testing", min: 1, max: 10, get: () => s.y, set: x => { s.y = x; }, fmt: x => plural(x, "year") }), ui.btn("Toss again", () => { s.seed++; }, true)), cols("", el("div", {}, p, legend([["Best rule of the test", "--acc"], ["Some of the others", "--edge"]])), stackd(n, text)));
    return () => {
      const M = s.y * 12, R = rng(s.seed * 7919 + s.y), norm = () => { let u = 0; while (!u) u = R(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * R()); }, all = seq(s.n).map(() => { const r = seq(M * 2).map(() => norm() * .04), a = r.slice(0, M), m = mean(a), sd = Math.sqrt(mean(a.map(x => (x - m) ** 2))); return { r, q: m / sd * Math.sqrt(12) }; });
      const best = all.reduce((a, b) => b.q > a.q ? b : a), curve = r => { let e = 1; return [100, ...r.map(x => (e *= 1 + x) * 100)]; }, rest = all.filter(x => x !== best).slice(0, 24), c = curve(best.r), t1 = c[M] / 100 - 1, t2 = c[2 * M] / c[M] - 1, m2 = measure(best.r.slice(M), 12);
      plot(p, { h: 300, log: 1, label: "Simulated growth of rules without any advantage", lines: [...rest.map(x => ({ name: "", y: curve(x.r), c: "--edge", w: 1, o: .45, free: false })), { name: "Best", y: c, c: "--acc", w: 2.8 }], zones: [{ a: M, b: 2 * M, c: "--acc", t: "Afterwards" }], yf: v => "$" + num(v, 0), xt: seq(2 * s.y + 1).filter(k => k % Math.max(1, Math.round(s.y / 3)) === 0).map(k => [k * 12, k === 0 ? "Start" : `Year ${k}`]), tip: i => [i ? `Month ${i}` : "Start", ["Best rule", usd(c[i]), "", "--acc"]] });
      fill(n, nums([["In the test", pct(t1 * 100, 0), `Sharpe ${num(best.q, 1)}`, tone(t1)], ["Afterwards", pct(t2 * 100, 0), `Sharpe ${num(m2.sharpe, 1)}`, tone(t2)]]));
      text.innerHTML = `The best of ${plural(s.n, "useless rule")} shows a Sharpe ratio of <b>${num(best.q, 1)}</b> in the test. Nothing about it is real. More rules or shorter tests make the lie bigger. For this app, 792 crypto setups on short bars, 1,712 daily crypto rules and 205 setups for small companies were compared. So a good test result means little until it holds up in other years.`;
    };
  });
}

/* ---------- how long until live trading proves something */
function buildWait() {
  const days = dates(D.small.d0, D.small.days), sh = { daily: (() => { const a = SPY.at("1994-01-03"); return measure(SPY.run({ n: 200, avg: 1, turn: 1, year: 1 }, a, SPY.n - 1).R).sharpe; })(), small: measure(D.small.ret.trained.map(x => x / 1e5)).sharpe, crypto: measure(D.crypto.ret.trained.slice(1371).map(x => x / 1e5), 365).sharpe, options: (() => { const e = D.options.e["bps_20d_7+trend"]; return measure(e.slice(1).map((x, i) => x / e[i] - 1), 52).sharpe; })() };
  const P = [["SPY daily", sh.daily, "--s4"], ["Small companies", sh.small, "--s3"], ["Crypto, since 2025", sh.crypto, "--s7"], ["Options, real prices", sh.options, "--s5"]];
  tool("t-wait", (host, ui) => {
    const p = pic(), f = el("div"), text = say(""), xs = seq(181).map(i => .2 + i * .01), T = x => (2 / x) ** 2;
    fill(host, ui.head("How long until we know?", "Practice trading must run until a good result is unlikely to be luck."), ctl(ui.slider({ label: "Sharpe ratio of the rule", min: .2, max: 2, step: .01, get: () => S.wait.s, set: x => { S.wait.s = x; }, fmt: x => num(x) })), cols("", p, stackd(f, text, table(["Bot", "Sharpe in the test", "Years"], P.map(([n, v, c]) => [el("span", { class: "nm" }, el("i", { class: "key sq", style: `background:${V(c)}` }), n), num(v), num(T(v), 0)])))));
    return () => {
      const y = T(S.wait.s);
      plot(p, { h: 290, xs, log: 1, lo: 1, hi: 100, label: "Years of trading until a result is unlikely to be luck", lines: [{ name: "Years", y: xs.map(T), c: "--acc", w: 2.4 }], cur: S.wait.s, yf: v => num(v, 0) + " y", xt: [.25, .5, .75, 1, 1.5, 2].map(v => [v, num(v, v % .5 ? 2 : 1)]), dots: P.map(([, v, c]) => ({ x: v, y: T(v), c, r: 6 })), tip: i => [`Sharpe ${num(xs[i])}`, ["Years needed", num(T(xs[i]), 1)]] });
      fill(f, fx(`*years* = ({2|*Sharpe*})^{2} = ({2|${num(S.wait.s)}})^{2} = ${num(y, 1)}`));
      text.innerHTML = `Two days of practice trading say nothing about these rules. Even with a Sharpe ratio of 1, which is good, it takes about four years. But live trading shows <b>quickly</b> whether orders, costs and data behave as in the test.`;
    };
  });
}

/* ---------- results: choose a bot and a period, and see how the key numbers are made */
const RES = {
  daily: () => { const a = SPY.at("1994-01-03"); return { name: "SPY daily", c: "--s4", per: 252, d: SPY.t.slice(a, SPY.n - 1), rule: SPY.run({ n: 200, avg: 1, turn: 1, year: 1 }, a, SPY.n - 1).R, hold: SPY.r.slice(a), hn: "Just holding SPY" }; },
  small: () => ({ name: "Small companies", c: "--s3", per: 252, d: dates(D.small.d0, D.small.days.slice(1)), rule: D.small.ret.trained.map(x => x / 1e5), hold: D.small.ret.spy.map(x => x / 1e5), hn: "Just holding SPY" }),
  crypto: () => ({ name: "Crypto", c: "--s7", per: 365, d: seq(D.crypto.ret.trained.length).map(i => new Date(Date.parse(D.crypto.d0 + "T12:00:00Z") + i * 864e5).toISOString().slice(0, 10)), rule: D.crypto.ret.trained.map(x => x / 1e5), hold: D.crypto.ret.btc.map(x => x / 1e5), hn: "Just holding Bitcoin" }),
  options: () => { const o = D.options, r = k => o.e[k].slice(1).map((x, i) => x / o.e[k][i] - 1); return { name: "Options", c: "--s5", per: 52, d: o.d.slice(1), rule: r("bps_20d_7+trend"), hold: r("spy"), hn: "Just holding SPY" }; }
};
function buildRes() {
  const got = {}, R = k => got[k] = got[k] || (r => ({ ...r, ms: [...new Set(r.d.map(d => d.slice(0, 7)))] }))(RES[k]());
  tool("t-res", (host, ui) => {
    const s = S.res, p = pic(), p2 = pic(), tab = el("div"), leg = el("div"), f = el("div", { class: "fgrid two" }), ms = () => R(s.bot).ms;
    const A = ui.slider({ label: "From", min: 0, max: 400, get: () => clamp(s.a, 0, ms().length - 2), set: x => { s.a = Math.min(x, ms().length - 2); if (s.b <= s.a) s.b = s.a + 1; }, fmt: x => mon(ms()[x] + "-01") }), B = ui.slider({ label: "To", min: 0, max: 400, get: () => clamp(s.b, 1, ms().length - 1), set: x => { s.b = Math.max(1, x); if (s.a >= s.b) s.a = s.b - 1; }, fmt: x => mon(ms()[x] + "-01") });
    fill(host, ui.head("Results lab", "Choose a bot and any period. The four key numbers are calculated again, with their formulas filled in."),
      ctl(ui.seg({ label: "Bot", items: ["daily", "small", "crypto", "options"].map(k => [k, R(k).name, R(k).c]), get: () => s.bot, set: k => { s.bot = k; s.a = 0; s.b = 1e9; } }), ui.seg({ label: "Formulas for", items: [["rule", "The bot"], ["hold", "Just holding"]], get: () => s.x, set: k => { s.x = k; } })), ctl(A, B),
      cols("", el("div", {}, p, leg, p2), stackd(tab)), el("div", { class: "pad" }, f));
    return () => {
      const r = R(s.bot), n = r.ms.length, a = clamp(s.a, 0, n - 2), b = clamp(s.b, 1, n - 1), i = r.d.findIndex(d => d.slice(0, 7) >= r.ms[a]), j0 = r.d.findIndex(d => d.slice(0, 7) > r.ms[b]), j = j0 < 0 ? r.d.length : j0, m = measure(r.rule.slice(i, j), r.per), h = measure(r.hold.slice(i, j), r.per), at = k => r.d[clamp(i + k - 1, i, j - 1)];
      for (const [x, v] of [[A, a], [B, b]]) { const q = x.querySelector("input"); q.max = n - 1; q.value = v; q.style.setProperty("--p", v / (n - 1) * 100 + "%"); }
      const long = m.years > 6 || s.bot === "crypto";
      plot(p, { h: 290, log: long, label: "Growth of $10,000", lines: [{ name: r.hn, y: span(h), c: "--mut", w: 1.6 }, { name: r.name, y: span(m), c: r.c, w: 2.5 }], yf: v => v >= 1000 ? "$" + num(v / 1000, v % 1000 ? 1 : 0) + "k" : usd(v), xf: k => mon(at(k)), tip: k => [day(at(k)), [r.name, usd(m.eq[k] * 1e4), "", r.c], [r.hn, usd(h.eq[k] * 1e4), "", "--mut"]] });
      const dd = m.eq.map((_, k) => k).reduce((o, k) => { o.t = Math.max(o.t, m.eq[k]); o.y.push((m.eq[k] / o.t - 1) * 100); o.u = Math.max(o.u, h.eq[k]); o.z.push((h.eq[k] / o.u - 1) * 100); return o; }, { t: 0, u: 0, y: [], z: [] });
      plot(p2, { h: 150, label: "How far below the last peak", lines: [{ name: r.hn, y: dd.z, c: "--mut", w: 1.4 }, { name: r.name, y: dd.y, c: r.c }], hi: 0, yf: v => pct(v, 0), nox: 1, tip: k => [day(at(k)), [r.name, pct(dd.y[k]), "", r.c], [r.hn, pct(dd.z[k]), "", "--mut"]] });
      fill(leg, legend([[r.name, r.c], [r.hn, "--mut"]])); fill(tab, compare([[r.name, r.c, m], [r.hn, "--mut", h]], r.per), foot("Lower chart: how far the money was below its last peak."));
      const q = s.x === "rule" ? m : h, nm = s.x === "rule" ? r.name : r.hn, end = q.eq[q.eq.length - 1] * 1e4, pk = q.eq[q.ddFrom] * 1e4, lo = q.eq[q.ddTo] * 1e4, unit = r.per === 52 ? "weekly" : "daily", box = (t, x, d) => el("div", { class: "fbox" }, el("h4", { text: t }), ...x.map(fx), el("p", { text: d }));
      fill(f, box("In total", [`*total* = {*end*|*start*} − 1 = {${usd(end)}|$10,000} − 1 = ${pct(q.total * 100)}`], `${nm}: what $10,000 became.`), box("Per year", [`*per year* = ({*end*|*start*})^{1 / *years*} − 1 = ${num(end / 1e4, 3)}^{1 / ${num(q.years, 1)}} − 1 = ${pct(q.cagr * 100)}`], "The same steady gain every year that would lead to the same end."), box("Worst fall", [`*worst fall* = {*low*|*peak before*} − 1 = {${usd(lo)}|${usd(pk)}} − 1 = ${pct(q.dd * 100)}`], `From ${day(at(q.ddFrom))} to ${day(at(q.ddTo))}. You must be able to live through this.`), box("Sharpe ratio", [`*Sharpe* = {*average return*|*typical movement*} × √${r.per} = {${num(q.mean * 100, 3)}%|${num(q.sd * 100, 2)}%} × ${num(Math.sqrt(r.per), 1)} = ${num(q.sharpe)}`], `Gain for each unit of ups and downs, from ${unit} returns. Above 1 is good, holding SPY since 1994 gives about 0.6.`));
    };
  });
}
