/* ---------- the 5-minute methods */
const METHOD = {
  bbmr: { name: "Bollinger reversal", out: "the price is back at the middle of its range", tf: 15 },
  gapgo: { name: "Gap and go", out: "", tf: 5 }, st: { name: "Supertrend", out: "the Supertrend line turned", tf: 15 }, v3: { name: "VWAP pullback", out: "", tf: 15 }, ema: { name: "EMA cross", out: "the two averages crossed back", tf: 15 }, orb: { name: "Opening breakout", out: "", tf: 5 }
};
const LC = { "Upper band": "--s2", "Middle band": "--mut", "Lower band": "--s1", "Yesterday's close": "--mut", VWAP: "--s7", Supertrend: "--s2", "9-bar average": "--s1", "21-bar average": "--s2", "Range high": "--s1", "Range low": "--s1" };
function buildPlayer() {
  let timer = null;
  const s = S.five, pickEx = () => D.ex.find(e => e.method === s.m && (e.trades[0].pnl > 0) === s.won && (s.m !== "v3" || e.bot === "trending"));
  tool("t-five", (host, ui) => {
    const p = pic(), head = el("h4"), text = el("p", { class: "say", style: "min-height:4.7em" }), list = el("ul", { class: "checks" }), leg = el("div");
    const stop = () => { clearInterval(timer); timer = null; }, last = () => pickEx().bars.length - 1, first = () => Math.max(0, pickEx().trades[0].i - 4), go = i => { s.i = clamp(i, 0, last()); };
    const play = el("button", { type: "button", class: "btn main", onclick: () => { if (timer) stop(); else { if (s.i >= last()) go(0); timer = setInterval(() => { go(s.i + 1); if (s.i >= last()) stop(); ui.redraw(); }, calm ? 900 : pickEx().tf === 5 ? 260 : 620); } ui.redraw(); } });
    const reset = () => { stop(); s.i = first(); };
    const sl = ui.slider({ label: "Time", min: 0, max: 77, get: () => s.i, set: x => { stop(); go(x); }, fmt: x => { const e = pickEx(); return clock(e.start + e.tf * (x + 1)); } }), inp = sl.querySelector("input");
    fill(host, ui.head("Watch a method work, bar by bar", "Real days from the last 60 sessions. The conditions are the ones the bot's own code checked after each bar."),
      ctl(ui.seg({ label: "Method", items: Object.entries(METHOD).map(([k, m]) => [k, m.name]), get: () => s.m, set: k => { s.m = k; reset(); } }), ui.seg({ label: "Example", items: [[true, "A trade that won"], [false, "A trade that lost"]], get: () => s.won, set: k => { s.won = k; reset(); } })),
      ctl(el("div", { class: "row" }, play, ui.btn("One bar back", () => { stop(); go(s.i - 1); }), ui.btn("Next bar", () => { stop(); go(s.i + 1); })), sl),
      cols("", el("div", {}, p, leg), el("div", { class: "stackd", style: "padding-top:12px" }, head, text, list)));
    s.i = first();
    return () => {
      const e = pickEx(), t = e.trades[0], n = e.bars.length, i = Math.min(s.i, n - 1), long = e.side === "long", sg = long ? 1 : -1, at = k => clock(e.start + e.tf * (k + 1)), cut = y => y.map((v, k) => k <= i ? v : null), hi = Math.max(...e.bars.map(b => b[1])), lo = Math.min(...e.bars.map(b => b[2])), in_ = i >= t.i, done = i >= t.x, room = (hi - lo) * .1;
      inp.max = n - 1; inp.style.setProperty("--p", i / (n - 1) * 100 + "%"); play.textContent = timer ? "Pause" : i >= n - 1 ? "Play again" : "Play";
      const near = v => v != null && v > lo - room * 3 && v < hi + room * 3;
      plot(p, { h: 350, n, label: `${e.sym} on ${day(e.day)} in ${e.tf}-minute bars`, candles: e.bars.map((b, k) => k <= i ? b : null), lines: e.lines.map(([name, y]) => ({ name, y: cut(y).map(v => near(v) ? v : null), c: LC[name], w: 1.8, dash: name === "Middle band" || name === "Yesterday's close" })), lo: lo - room, hi: hi + room, yf: v => usd(v, hi < 100 ? 2 : 0), xf: k => clock(e.start + e.tf * k),
        levels: in_ && !done ? [{ y: t.stop, c: "--down", t: "Stop", a: t.i, under: long }, t.target && { y: t.target, c: "--up", t: "Target", a: t.i, under: !long }].filter(Boolean) : [],
        dots: [i >= t.i - 1 && { x: t.i - 1, y: long ? e.bars[t.i - 1][2] - room * .35 : e.bars[t.i - 1][1] + room * .35, c: "--acc", r: 4 }, in_ && { x: t.i, y: t.entry, c: long ? "--up" : "--down", s: long ? "up" : "down", t: long ? "bought" : "sold short", dy: long ? 18 : -6 }, done && { x: t.x, y: t.exit, c: long ? "--down" : "--up", s: long ? "down" : "up", t: long ? "sold" : "bought back", dy: long ? -6 : 18 }].filter(Boolean),
        tip: k => k <= i ? [`${clock(e.start + e.tf * k)} to ${at(k)}`, ["Open", usd(e.bars[k][0], 2)], ["High", usd(e.bars[k][1], 2)], ["Low", usd(e.bars[k][2], 2)], ["Close", usd(e.bars[k][3], 2)], ...e.lines.filter(([, y]) => y[k] != null).map(([nm, y]) => [nm, usd(y[k], 2), "", LC[nm]])] : null });
      fill(leg, legend([...e.lines.map(([nm]) => [nm, LC[nm]]), ["Signal", "--acc", 1]]));
      const ok = e.cond.filter(c => c.ok[i] === "1").length, all = ok === e.cond.length, gain = (e.bars[i][3] - t.entry) * sg * t.qty, why = { stop: "The stop order closed the trade.", target: "The target was reached.", time: "120 minutes are over, so the bot closes the trade.", eod: "The day ends, so the bot closes the trade.", signal: `The bot closes the trade: ${METHOD[e.method].out}.` }[t.why];
      head.textContent = `${e.sym}, ${day(e.day)}, ${at(i)}`;
      text.innerHTML = done ? `${why} Result: <b class="${tone(t.pnl)}">${susd(t.pnl)}</b> after ${usd(t.cost, 2)} of costs, that is ${num(Math.abs(t.r), 1)} times the money at risk ${t.pnl > 0 ? "won" : "lost"}.` : in_ ? `In the trade: ${t.qty} shares ${long ? "bought" : "sold short"} at ${usd(t.entry, 2)}. Right now <b class="${tone(gain)}">${susd(gain)}</b>. The stop at ${usd(t.stop, 2)} limits the loss.` : all ? `<b>All conditions are met.</b> The bot ${long ? "buys" : "sells short"} in the next bar.` : `Waiting: ${ok} of ${e.cond.length} conditions for ${long ? "buying" : "selling short"} are met.`;
      fill(list, e.cond.map(c => { const v = c.v[i], y = c.ok[i] === "1", txt = v == null ? "–" : typeof v === "string" ? v : (c.unit === "%" || c.dec > 1 && /minus|average$/.test(c.name) ? pct(v, c.dec).replace("%", c.unit === "%" ? "%" : "") : num(v, c.dec) + c.unit); return el("li", { class: y ? "ok" : "" }, el("span", { class: "m", text: y ? "✓" : "–" }), el("span", { text: c.name }), el("b", { class: "num", text: c.name === "Closing price" || c.name === "Dip" ? usd(v, 2) : c.name.startsWith("Usual") || c.name === "Opening range" ? num(v, c.dec) + "%" : txt }), el("small", { text: "needs: " + c.need })); }));
    };
  });
}

/* ---------- the indicators, calculated here from Broadcom's 5-minute bars with the same steps as strategy.py */
const IND = {
  ema(b, n) { const k = 2 / (n + 1), out = []; b.forEach((x, i) => out.push(i ? out[i - 1] + k * (x[3] - out[i - 1]) : x[3])); return out; },
  sma: (b, n) => b.map((_, i) => i < n - 1 ? null : mean(b.slice(i - n + 1, i + 1).map(x => x[3]))),
  sd: (b, n) => b.map((_, i) => { if (i < n - 1) return null; const c = b.slice(i - n + 1, i + 1).map(x => x[3]), m = mean(c); return Math.sqrt(mean(c.map(x => (x - m) ** 2))); }),
  tr: b => b.map((x, i) => i ? Math.max(x[1] - x[2], Math.abs(x[1] - b[i - 1][3]), Math.abs(x[2] - b[i - 1][3])) : x[1] - x[2]),
  wilder(v, n, from) { const out = Array(v.length).fill(null); let a = null; for (let i = from; i < v.length; i++) { if (i === from + n - 1) a = mean(v.slice(from, from + n)); else if (a != null) a = (a * (n - 1) + v[i]) / n; out[i] = a; } return out; },
  atr(b, n) { let a = null; return IND.tr(b).map((t, i) => { a = a == null ? t : (a * (n - 1) + t) / n; return i >= n - 1 ? a : null; }); },
  rsi(b, n) { const d = b.map((x, i) => i ? x[3] - b[i - 1][3] : 0), g = IND.wilder(d.map(x => Math.max(x, 0)), n, 1), l = IND.wilder(d.map(x => Math.max(-x, 0)), n, 1); return { g, l, v: g.map((x, i) => x == null ? null : l[i] === 0 ? 100 : 100 - 100 / (1 + x / l[i])) }; },
  vwap(b) { let pv = 0, vv = 0; const sums = []; const out = b.map((x, i) => { if (i % 78 === 0) pv = vv = 0; pv += (x[1] + x[2] + x[3]) / 3 * x[4]; vv += x[4]; sums.push([pv, vv]); return vv ? pv / vv : x[3]; }); return { v: out, sums }; },
  st(b, n, k) { const a = IND.atr(b, n); let up = null, dn = null, dir = 1; return b.map((x, i) => { if (a[i] == null) return null; const h = (x[1] + x[2]) / 2, u = h + k * a[i], d = h - k * a[i], pc = i ? b[i - 1][3] : x[3]; up = up == null || u < up || pc > up ? u : up; dn = dn == null || d > dn || pc < dn ? d : dn; dir = x[3] > up ? 1 : x[3] < dn ? -1 : dir; return { v: dir > 0 ? dn : up, dir, a: a[i], h }; }); }
};
function buildInd() {
  const B = D.avgo.lab, from = 78, names = { bb: "Bollinger bands", rsi: "RSI", ema: "Moving average (EMA)", vwap: "VWAP", atr: "ATR", st: "Supertrend" }, days = ["Dec 18", "Dec 21", "Dec 22"], label = i => `${days[Math.floor(i / 78)]}, ${clock(570 + 5 * (i % 78 + 1))}`, P = v => num(v, 2);
  tool("t-ind", (host, ui) => {
    const s = S.ind, p = pic(), low = pic(), f = el("div"), text = say(""), used = foot(""), n = ui.slider({ label: "Number of bars", min: 3, max: 60, get: () => s.n, set: x => { s.n = x; }, fmt: x => `${x} bars` });
    fill(host, ui.head("The six indicators, with real numbers", "Broadcom in 5-minute bars. Click a bar: the formula below is filled in with its numbers."), ctl(ui.seg({ label: "Indicator", items: Object.entries(names), get: () => s.k, set: k => { s.k = k; s.n = { bb: 20, rsi: 14, ema: 9, atr: 14, st: 14, vwap: 20 }[k]; } }), n), cols("", el("div", {}, p, low), stackd(text, f, used)));
    return () => {
      n.style.visibility = s.k === "vwap" ? "hidden" : ""; low.hidden = !["rsi", "atr"].includes(s.k);
      const N = s.n, i = s.i + from, x = B[i], w = seq(B.length - from), W = y => w.map(j => y[from + j]), pre = B[i - 1]; let lines = [], sub = null, F = [], T = "", U = "";
      if (s.k === "bb") { const m = IND.sma(B, N), d = IND.sd(B, N), lo = m.map((v, j) => v - 2 * d[j]), hi = m.map((v, j) => v + 2 * d[j]); lines = [["Upper band", hi, "--s2"], ["Middle", m, "--mut", 1], ["Lower band", lo, "--s1"]]; F = [`*middle* = average of ${N} closes = ${P(m[i])}`, "*σ* = √( {Σ (*C* − *middle*)^{2}|*n*} ) = " + P(d[i]), `*lower* = ${P(m[i])} − 2 × ${P(d[i])} = ${P(lo[i])}`, `*upper* = ${P(m[i])} + 2 × ${P(d[i])} = ${P(hi[i])}`]; T = `The normal range of a price. About 9 of 10 closes stay inside. This close, ${usd(x[3], 2)}, is ${x[3] < lo[i] ? "<b>below</b> the range" : x[3] > hi[i] ? "<b>above</b> the range" : "<b>inside</b> it"}.`; U = "Used by: Bollinger reversal."; }
      if (s.k === "ema") { const e = IND.ema(B, N), k = 2 / (N + 1); lines = [["Average", e, "--s1"]]; F = [`*k* = {2|*n* + 1} = {2|${N + 1}} = ${num(k, 3)}`, `*EMA* = *EMA*_{before} + *k* × (*C* − *EMA*_{before})`, `= ${P(e[i - 1])} + ${num(k, 3)} × (${P(x[3])} − ${P(e[i - 1])}) = ${P(e[i])}`]; T = `An average that forgets slowly: the newest close counts ${num(k * 100, 0)}%, older ones less and less. <b>Fewer bars follow the price faster, but react to every small move.</b>`; U = "Used by: EMA cross (9 against 21 bars), VWAP pullback."; }
      if (s.k === "vwap") { const v = IND.vwap(B), q = v.sums[i]; lines = [["VWAP", v.v, "--s7"]]; F = ["*VWAP* = {Σ (*typical price* × *volume*)|Σ *volume*}", `*typical price* = {*H* + *L* + *C*|3} = ${P((x[1] + x[2] + x[3]) / 3)}`, `= {${usd(q[0] / 1e6)} million|${num(q[1] / 1e6, 2)} million shares} = ${P(v.v[i])}`]; T = `The average price everybody paid today, starting new each morning. The price is ${x[3] > v.v[i] ? "<b>above</b> it: today's buyers are winning" : "<b>below</b> it: today's buyers are losing"}.`; U = "Used by: Supertrend, EMA cross, VWAP pullback and Opening breakout, as a direction check."; }
      if (s.k === "rsi") { const r = IND.rsi(B, N); sub = { y: r.v, lo: 0, hi: 100, levels: [{ y: 70, c: "--down", t: "70: rose very fast" }, { y: 30, c: "--up", t: "30: fell very fast", under: 1 }], c: "--s1", f: v => num(v, 0), yt: [0, 30, 50, 70, 100] }; F = [`*RSI* = 100 − {100|1 + {*average gain*|*average loss*}}`, `= 100 − {100|1 + {${num(r.g[i], 3)}|${num(r.l[i], 3)}}} = ${num(r.v[i], 0)}`]; T = `Compares the size of the last gains with the last losses. 50 means balance. <b>Now ${num(r.v[i], 0)}.</b>`; U = "Used by: Bollinger reversal (under 30 or over 70) and VWAP pullback (45 to 70)."; }
      if (s.k === "atr") { const tr = IND.tr(B), a = IND.atr(B, N); sub = { y: a, c: "--s2", f: v => usd(v, 2), lo: 0 }; F = ["*TR* = largest of *H* − *L*, |*H* − *C*_{before}|, |*L* − *C*_{before}|".replace(/\|/g, "∣"), `= largest of ${P(x[1] - x[2])}, ${P(Math.abs(x[1] - pre[3]))}, ${P(Math.abs(x[2] - pre[3]))} = ${P(tr[i])}`, `*ATR* = {${N - 1} × *ATR*_{before} + *TR*|${N}} = ${P(a[i])}`]; T = `How far the price usually travels in one bar: <b>${usd(a[i], 2)}</b> here. The bots set their stops in multiples of it, so a wild stock gets more room than a calm one.`; U = "Used by: every method, for the stop."; }
      if (s.k === "st") { const q = IND.st(B, N, 3), z = q[i]; lines = [["Supertrend", q.map(v => v && v.v), "--s2"]]; F = [`*lower line* = {*H* + *L*|2} − 3 × *ATR* = ${P(z.h)} − 3 × ${P(z.a)} = ${P(z.h - 3 * z.a)}`, `*upper line* = ${P(z.h)} + 3 × ${P(z.a)} = ${P(z.h + 3 * z.a)}`]; T = `A line that follows the price like a stop. In a rise it only moves up, in a fall only down. When a close crosses it, the line changes sides. <b>Now it points ${z.dir > 0 ? "up" : "down"}.</b>`; U = "Used by: Supertrend."; }
      const cur = s.i, pick = j => { s.i = j; ui.redraw(); };
      plot(p, { h: 290, label: "Broadcom in 5-minute bars with the indicator", candles: w.map(j => B[from + j]), lines: lines.map(([nm, y, c, dash]) => ({ name: nm, y: W(y), c, dash, w: 1.9 })), yf: v => usd(v), xt: [[0, "Dec 21"], [39, "12:45 PM"], [78, "Dec 22"], [117, "12:45 PM"]], cur, pick, tip: j => [label(from + j), ["Close", usd(B[from + j][3], 2)], ...lines.map(([nm, y, c]) => [nm, usd(y[from + j], 2), "", c])] });
      if (sub) plot(low, { h: 150, label: names[s.k], lines: [{ name: names[s.k], y: W(sub.y), c: sub.c }], lo: sub.lo, hi: sub.hi, yt: sub.yt, levels: sub.levels, yf: sub.f, nox: 1, cur, pick, tip: j => [label(from + j), [names[s.k], sub.f(sub.y[from + j])]] });
      text.innerHTML = T; fill(f, el("h4", { text: label(i) }), ...F.map(fx)); used.textContent = U;
    };
  });
}
function buildSize() {
  tool("t-size", (host, ui) => {
    const s = S.size, bars = el("div", { class: "stackd" }), n = el("div"), text = say("");
    fill(host, ui.head("How many shares?", "Three limits apply at the same time. The smallest one wins."), ctl(ui.slider({ label: "Money of the method", min: 1000, max: 100000, step: 500, get: () => s.eq, set: x => { s.eq = x; }, fmt: x => usd(x) }), ui.slider({ label: "Share price", min: 5, max: 1000, step: 5, get: () => s.px, set: x => { s.px = x; }, fmt: x => usd(x) }), ui.slider({ label: "Distance to the stop", min: .2, max: 8, step: .1, get: () => s.risk, set: x => { s.risk = x; }, fmt: x => num(x, 1) + "% of the price" })), cols("even", bars, stackd(n, text)));
    return () => {
      const d = s.px * s.risk / 100, L = [["At most 0.5% of the money may be lost", s.eq * .005 / d], ["At most 20% of the money in one stock", s.eq * .2 / s.px], ["Not more than the cash that is there", s.eq / s.px]], q = Math.min(...L.map(x => x[1])), k = L.findIndex(x => x[1] === q), sh = Math.floor(q), mx = Math.max(...L.map(x => x[1]));
      fill(bars, L.map(([t, v], i) => el("div", {}, el("div", { style: "display:flex;justify-content:space-between;gap:12px;margin-bottom:6px" }, el(i === k ? "b" : "span", { text: t }), el("b", { class: "num nb", text: `${num(v, 1)} shares` })), el("div", { class: "bar" }, el("i", { style: `width:${v / mx * 100}%;background:${i === k ? "var(--acc)" : "var(--edge)"}` })))), fx(`*shares* = ⌊ smallest limit ⌋ = ⌊ ${num(q, 2)} ⌋ = ${sh}`));
      fill(n, nums([["Shares", String(sh)], ["Position", usd(sh * s.px)], ["Lost at the stop", usd(-sh * d, 2), num(sh * d / s.eq * 100, 2) + "% of the money", "down"]]));
      text.innerHTML = sh ? `The limit "${L[k][0].toLowerCase()}" decides. ${k === 0 ? "A wide stop means fewer shares, so every trade risks about the same." : "The stop is so close that the risk alone would allow more shares."}` : "<b>No trade.</b> Not even one share fits, so the bot skips the signal.";
    };
  });
}
function buildCost() {
  const M = ["bbmr", "gapgo", "st", "v3", "ema"], N = { bbmr: "Bollinger reversal", gapgo: "Gap and go", st: "Supertrend", v3: "VWAP pullback", ema: "EMA cross" };
  tool("t-cost", (host, ui) => {
    const s = S.cost, t = el("div"), text = say("");
    fill(host, ui.head("Costs decide", "One year of the five methods with $100,000. Every buy and every sale loses a little, because buyers pay slightly more than sellers get."), ctl(ui.slider({ label: "Cost of each buy or sale", min: 0, max: 10, step: .5, get: () => s.bps, set: x => { s.bps = x; }, fmt: x => num(x / 100, 3) + "%" + (x === 3 ? ", as in the test" : "") })), el("div", { class: "pad stackd" }, t, text));
    return () => {
      const R = M.map(k => { const [n, g, c] = D.costs[k], cost = c / 1000 * s.bps / 3; return [N[k], n, g * 100, cost, g * 100 - cost]; }), good = R.filter(r => r[4] > 0).length;
      fill(t, table(["Method", "Trades", "Before costs", "Costs", "After costs"], R.map(([a, n, g, c, v]) => [a, num(n, 0), pct(g), num(-c, 1) + "%", [el("b", { text: pct(v) }), tone(v)]]), { c: "cmp" }));
      text.innerHTML = `At ${num(s.bps / 100, 3)}% per order, <b>${good} of 5</b> methods end the year with a gain. ${s.bps === 0 ? "Without costs all of them look good. That is why tests without costs are worthless." : "The more often a method trades, the more it needs from each trade."} And these are the methods that were best in the first eight months. In the last four months, which were not used to choose them, <b>all five lost</b>.`;
    };
  });
}
