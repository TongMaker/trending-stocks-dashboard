/* ---------- elements, numbers, dates */
const D = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id), NS = "http://www.w3.org/2000/svg", V = name => `var(${name})`;
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v; else if (k === "html") e.innerHTML = v;      // html: only texts written in this file
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c);
  return e;
}
function sv(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}
const sum = (a, f = x => x) => a.reduce((s, x) => s + f(x), 0), mean = a => sum(a) / a.length;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x)), seq = n => Array.from({ length: n }, (_, i) => i);
const num = (x, d = 2) => x == null ? "–" : (+x.toFixed(d) < 0 ? "−" : "") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x, d = 1) => (+x.toFixed(d) > 0 ? "+" : +x.toFixed(d) < 0 ? "−" : "") + Math.abs(x).toFixed(d).replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "%";
const usd = (x, d = 0) => (x < 0 ? "−$" : "$") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const susd = (x, d = 2) => (x > 0 ? "+" : "") + usd(x, d), price = x => usd(x, x < 1 ? 4 : 2), tone = x => (x > 0 ? "up" : x < 0 ? "down" : "");
const plural = (n, one, many = one + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
const dfmt = o => { const f = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...o }); return iso => f.format(new Date(iso.slice(0, 10) + "T12:00:00Z")); };
const day = dfmt({ month: "short", day: "numeric", year: "numeric" }), dayS = dfmt({ month: "short", day: "numeric" }), mon = dfmt({ month: "short", year: "numeric" }), year = dfmt({ year: "numeric" });
const clock = m => { m = Math.round(m); const h = Math.floor(m / 60) % 24; return `${h % 12 || 12}:${String(m % 60).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
const dates = (d0, gaps) => { let t = Date.parse(d0 + "T12:00:00Z"); const out = [d0]; for (const g of gaps) { t += +g * 864e5; out.push(new Date(t).toISOString().slice(0, 10)); } return out; };
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ---------- formulas: *x* italic, _{low}, ^{high}, {top|bottom} fraction */
function fxNodes(s) {
  let i = 0;
  const read = stop => {
    const out = []; let t = "";
    const push = () => { if (t) { out.push(document.createTextNode(t)); t = ""; } };
    while (i < s.length && !stop.includes(s[i])) {
      const c = s[i];
      if (c === "*") { push(); const j = s.indexOf("*", i + 1); out.push(el("i", { text: s.slice(i + 1, j) })); i = j + 1; }
      else if ((c === "_" || c === "^") && s[i + 1] === "{") { push(); i += 2; const x = el(c === "_" ? "sub" : "sup", {}, ...read("}")), last = out[out.length - 1]; i++; if (last && last.nodeType === 1) out.push(el("span", { class: "nb" }, out.pop(), x)); else out.push(x); }
      else if (c === "{") { push(); i++; const a = read("|"); i++; const b = read("}"); i++; out.push(el("span", { class: "fr" }, el("span", {}, ...a), el("span", {}, ...b))); }
      else { t += c; i++; }
    }
    push(); return out;
  };
  return read("");
}
const said = s => s.replace(/\{([^{}|]*)\|([^{}]*)\}/g, "($1) divided by ($2)").replace(/\{([^{}|]*)\|([^{}]*)\}/g, "($1) divided by ($2)").replace(/[*{}]/g, "").replace(/[_^]/g, " ");
const fx = s => el("div", { class: "fx", role: "math", "aria-label": said(s) }, ...fxNodes(s));

/* ---------- controls. Every tool is built once; redraw() shows the state again and draws its pictures */
function tool(id, build) {
  const host = $(id), shows = [], ui = {};
  let draw, width = 0;
  ui.redraw = () => { shows.forEach(f => f()); draw(); };
  ui.slider = ({ label, min, max, step = 1, get, set, fmt = String, c = "" }) => {
    const out = el("output", { class: "num" }), inp = el("input", { type: "range", min, max, step, oninput: () => { set(+inp.value); ui.redraw(); } });
    shows.push(() => { const v = get(); inp.value = v; out.textContent = fmt(v); inp.setAttribute("aria-valuetext", fmt(v)); inp.style.setProperty("--p", (v - min) / (max - min) * 100 + "%"); });
    return el("label", { class: "sl " + c }, el("span", { class: "lb", text: label }), out, inp);
  };
  ui.seg = ({ label, items, get, set, hide }) => {
    const bs = items.map(([k, t, col]) => el("button", { type: "button", onclick: () => { set(k); ui.redraw(); } }, col && el("i", { class: "key sq", style: `background:${V(col)};margin:0` }), t));
    shows.push(() => bs.forEach((b, i) => b.setAttribute("aria-pressed", String(items[i][0] === get()))));
    return el("div", { class: "fld" }, !hide && el("span", { class: "lb", text: label }), el("div", { class: "seg", role: "group", "aria-label": label }, ...bs));
  };
  ui.check = ({ label, get, set }) => {
    const inp = el("input", { type: "checkbox", onchange: () => { set(inp.checked); ui.redraw(); } });
    shows.push(() => { inp.checked = get(); });
    return el("label", { class: "chk" }, inp, el("span", { text: label }));
  };
  ui.btn = (text, go, main) => el("button", { type: "button", class: "btn" + (main ? " main" : ""), onclick: () => { go(); ui.redraw(); } }, text);
  ui.show = f => shows.push(f);
  ui.head = (title, text) => el("header", {}, el("h3", { text: title }), text && el("p", { text }));
  draw = build(host, ui);
  ui.redraw(); width = host.clientWidth;
  new ResizeObserver(() => { if (host.clientWidth !== width) { width = host.clientWidth; draw(); } }).observe(host);
  return ui;
}
const pic = () => el("div", { class: "pic" }), ctl = (...k) => el("div", { class: "ctl" }, ...k), cols = (c, ...k) => el("div", { class: "cols " + c }, ...k), pad = (...k) => el("div", { class: "pad stackd" }, ...k), stackd = (...k) => el("div", { class: "stackd" }, ...k);
const fill = (host, ...kids) => host.replaceChildren(...kids.flat(3).filter(x => x != null && x !== false));
const nums = rows => el("dl", { class: "nums num" }, ...rows.map(([l, v, s, c]) => el("div", {}, el("dt", { text: l }), el("dd", { class: c || "" }, v, s && el("small", { text: s })))));
const say = html => el("p", { class: "say", html }), foot = text => el("p", { class: "foot", text });
const legend = items => el("div", { class: "legend" }, ...items.map(([t, c, sq]) => el("span", {}, el("i", { class: "key" + (sq ? " sq" : ""), style: `background:${V(c)}` }), t)));
function table(heads, rows, { c = "", foot: last } = {}) {
  const line = (r, tag = "td") => el("tr", {}, ...r.map((x, i) => { const [v, k] = Array.isArray(x) ? x : [x], e = el(tag, { class: k || "" }, v); if (tag === "td") e.setAttribute("data-label", heads[i]); return e; }));
  return el("div", { class: "scroll" }, el("table", { class: c, style: `--n:${heads.length - 1}` }, el("thead", {}, line(heads, "th")), el("tbody", {}, ...rows.map(r => line(r))), last && el("tfoot", {}, line(last))));
}

/* ---------- one chart for everything
   x runs over 0..n-1, or over the numbers xs. lines [{name, y, c, w, dash, fill}], candles [[o,h,l,c]], cols [{y, c(i)}], dots [{x, y, c, t, s}],
   zones [{a, b, c, t}] shaded spans, levels [{y, c, t}] horizontal lines, strip {on, c, t} a bar below, cur a vertical line, tip(i) -> [title, [label, value, class, colour]...], pick(i) on click */
function plot(host, o) {
  host.replaceChildren();
  const W = Math.max(250, host.clientWidth), H = (o.h || 280) + (o.strip ? 24 : 0), xs = o.xs, L = o.lines || [], n = o.n ?? (xs ? xs.length : Math.max((o.candles || []).length, ...L.map(l => l.y.length), ...(o.cols || []).map(l => l.y.length)));
  const x0 = o.x0 ?? (xs ? xs[0] : 0), x1 = o.x1 ?? (xs ? xs[n - 1] : n - 1), yf = o.yf || (v => num(v, 0)), T = o.log ? Math.log10 : x => x, bars = !!(o.candles || o.cols);
  let lo = o.lo ?? Infinity, hi = o.hi ?? -Infinity;
  const see = v => { if (v != null && isFinite(v) && (!o.log || v > 0)) { if (o.lo == null && v < lo) lo = v; if (o.hi == null && v > hi) hi = v; } };
  for (const l of L) if (!l.free) for (const v of l.y) see(v);
  for (const c of o.candles || []) if (c) { see(c[1]); see(c[2]); }
  for (const c of o.cols || []) for (const v of c.y) see(v);
  for (const d of o.dots || []) see(d.y);
  for (const l of o.levels || []) if (!l.free) see(l.y);
  if (o.base != null) see(o.base);
  if (!isFinite(lo)) { lo = 0; hi = 1; }
  let a = T(lo), b = T(hi); const gap = (b - a) * .07 || Math.abs(b) * .05 || 1;
  if (o.lo == null) a -= gap; if (o.hi == null) b += gap;
  const ticks = o.yt || (o.log ? logTicks(a, b) : niceTicks(a, b, H < 200 ? 3 : 5)).filter(t => T(t) >= a - 1e-9 && T(t) <= b + 1e-9);
  const m = { l: 2, r: Math.max(30, ...ticks.map(t => yf(t).length * 7.4 + 12)), t: o.top ?? 16, b: o.nox ? 6 : 26 + (o.strip ? 24 : 0) }, pw = W - m.l - m.r, ph = H - m.t - m.b, bw = bars ? pw / Math.max(1, n) : 0;
  const X = v => m.l + bw / 2 + (v - x0) / ((x1 - x0) || 1) * (pw - bw), Y = v => m.t + (1 - (T(v) - a) / (b - a)) * ph, at = i => X(xs ? xs[i] : i);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": o.label || "Chart" }), add = (...e) => svg.append(...e), txt = (x, y, s, at_ = {}) => sv("text", { x, y, ...at_ }, s);
  host.append(svg);
  for (const z of o.zones || []) { const l = clamp(X(z.a) - (bars ? bw / 2 : 0), m.l, m.l + pw), r = clamp(X(z.b) + (bars ? bw / 2 : 0), m.l, m.l + pw); if (r > l) { add(sv("rect", { x: l, y: m.t, width: r - l, height: ph, fill: V(z.c || "--acc"), opacity: z.o || .09 })); if (z.t && r - l > z.t.length * 7) add(txt((l + r) / 2, m.t + 15, z.t, { "text-anchor": "middle", class: "o" })); } }
  for (const t of ticks) add(sv("line", { class: o.base != null && Math.abs(t - o.base) < 1e-9 ? "zero" : "gridl", x1: m.l, x2: m.l + pw, y1: Y(t), y2: Y(t) }), txt(m.l + pw + 8, Y(t) + 4.5, yf(t)));
  if (o.base != null && !ticks.some(t => Math.abs(t - o.base) < 1e-9)) add(sv("line", { class: "zero", x1: m.l, x2: m.l + pw, y1: Y(o.base), y2: Y(o.base) }));
  if (!o.nox) {
    const want = o.xt || [], step = Math.max(1, Math.round((n - 1) / clamp(Math.floor(pw / 105), 2, 7))), list = want.length ? want : seq(n).filter(i => i % step === 0 && (i === n - 1 || n - 1 - i >= step * .55)).map(i => [xs ? xs[i] : i, o.xf ? o.xf(i) : String(xs ? xs[i] : i)]);
    let end = -99, seen = "";
    for (const [x, s] of list) { const px = X(x), w = s.length * 7, l = clamp(px - w / 2, 0, W - w); if (l > end + 10 && s !== seen) { add(txt(l + w / 2, H - 6, s, { "text-anchor": "middle" })); end = l + w; seen = s; } }
  }
  const clip = "c" + Math.random().toString(36).slice(2), def = sv("defs"), cp = sv("clipPath", { id: clip }); cp.append(sv("rect", { x: m.l, y: m.t - 8, width: pw, height: ph + 16 })); def.append(cp); add(def);
  const g = sv("g", { "clip-path": `url(#${clip})` }); add(g);
  for (const c of o.cols || []) c.y.forEach((v, i) => { if (v == null) return; const y = Y(Math.max(v, 0)), h = Math.max(1, Math.abs(Y(v) - Y(0))); g.append(sv("rect", { x: at(i) - bw * .39, y, width: Math.max(1, bw * .78), height: h, rx: Math.min(4, bw * .2), fill: V(c.c(i, v)), opacity: o.on != null && o.on !== i ? .45 : 1 })); });
  (o.candles || []).forEach((k, i) => { if (!k) return; const c = V(k[3] >= k[0] ? "--up" : "--down"), w = clamp(bw * .66, 1.5, 15), t = Y(Math.max(k[0], k[3])), x = at(i); g.append(sv("line", { x1: x, x2: x, y1: Y(k[1]), y2: Y(k[2]), stroke: c, "stroke-width": w > 4 ? 1.5 : 1 }), sv("rect", { x: x - w / 2, y: t, width: w, height: Math.max(1.2, Y(Math.min(k[0], k[3])) - t), rx: w > 6 ? 1.5 : 0, fill: c })); });
  const path = y => { let d = "", up = true; const k = Math.max(1, Math.floor(n / (pw * 1.3))); for (let i = 0; i < y.length; i += k) { let q = i; if (k > 1) { let p = i; for (let j = i; j < Math.min(y.length, i + k); j++) { if (y[j] < y[p]) p = j; if (y[j] > y[q]) q = j; } if (p !== q) { const [s, e] = p < q ? [p, q] : [q, p]; d += (up ? "M" : "L") + at(s).toFixed(1) + "," + Y(y[s]).toFixed(1); up = false; q = e; } } if (y[q] == null) { up = true; continue; } d += (up ? "M" : "L") + at(q).toFixed(1) + "," + Y(y[q]).toFixed(1); up = false; } return d; };
  for (const l of L) {
    const d = path(l.y); if (!d) continue;
    if (l.fill) for (const [k, c] of [["u", "--up"], ["d", "--down"]]) { const id = clip + k, q = sv("clipPath", { id }), yb = clamp(Y(o.base ?? 0), m.t, m.t + ph); q.append(sv("rect", { x: 0, y: k === "u" ? 0 : yb, width: W, height: k === "u" ? yb : H - yb })); def.append(q); g.append(sv("path", { d: `${d}L${at(l.y.length - 1)},${yb}L${at(0)},${yb}Z`, fill: V(c), opacity: .2, "clip-path": `url(#${id})` })); }
    g.append(sv("path", { d, fill: "none", stroke: V(l.c), "stroke-width": l.w || 2, "stroke-dasharray": l.dash ? "5 4" : null, opacity: l.o ?? 1, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  }
  for (const l of o.levels || []) { const y = Y(l.y); if (y < m.t - 1 || y > m.t + ph + 1) continue; add(sv("line", { x1: l.a != null ? X(l.a) : m.l, x2: m.l + pw, y1: y, y2: y, stroke: V(l.c || "--mut"), "stroke-width": 1.5, "stroke-dasharray": "6 4" })); if (l.t) add(txt(m.l + 6, y + (l.under ? 16 : -6), l.t, { class: "o t" })); }
  for (const p of o.dots || []) {
    const x = X(p.x), y = Y(p.y), r = p.r || 5;
    add(p.s === "up" || p.s === "down" ? sv("path", { d: p.s === "up" ? `M${x},${y - 7}l7,12h-14z` : `M${x},${y + 7}l7,-12h-14z`, fill: V(p.c), stroke: V("--panel"), "stroke-width": 1.5 }) : sv("circle", { cx: x, cy: y, r, fill: V(p.c), stroke: V("--panel"), "stroke-width": r > 3 ? 2 : .5, opacity: p.o ?? 1 }));
    if (p.t) { const w = p.t.length * 7.3, left = x + 12 + w > m.l + pw; add(txt(left ? x - 11 : x + 11, y + (p.dy || 5), p.t, { class: "o t", "text-anchor": left ? "end" : "start" })); }
  }
  if (o.strip) { const y = m.t + ph + 12, on = o.strip.on; add(sv("rect", { x: m.l, y, width: pw, height: 9, rx: 3, fill: V("--panel2") })); let s = -1; for (let i = 0; i <= n; i++) { if (i < n && on[i]) { if (s < 0) s = i; } else if (s >= 0) { const l = at(s), r = at(Math.min(n - 1, i)); add(sv("rect", { x: l, y, width: Math.max(.7, r - l), height: 9, fill: V(o.strip.c) })); s = -1; } } }
  const line = sv("line", { y1: m.t, y2: m.t + ph, stroke: V("--mut"), "stroke-dasharray": "2 3", opacity: 0 }), hold = o.cur != null ? sv("line", { x1: X(o.cur), x2: X(o.cur), y1: m.t, y2: m.t + ph, stroke: V("--txt"), "stroke-width": 1.5 }) : null;
  if (hold) add(hold); add(line);
  if (o.tip || o.pick) {
    const box = el("div", { class: "tip num", "aria-hidden": "true" }), hit = sv("rect", { x: m.l, y: 0, width: pw, height: H, fill: "transparent", style: o.pick ? "cursor:pointer" : "" }), marks = L.map(l => sv("circle", { r: 4, fill: V(l.c), stroke: V("--panel"), "stroke-width": 2, opacity: 0 }));
    host.append(box); add(...marks, hit);
    const idx = e => { const r = svg.getBoundingClientRect(), f = ((e.clientX - r.left) * W / r.width - m.l - bw / 2) / (pw - bw), v = x0 + clamp(f, 0, 1) * (x1 - x0); if (!xs) return clamp(Math.round(v), 0, n - 1); let k = 0; for (let i = 1; i < n; i++) if (Math.abs(xs[i] - v) < Math.abs(xs[k] - v)) k = i; return k; };
    const move = e => { const i = idx(e), t = i >= 0 && o.tip && o.tip(i); if (!t) return; const x = at(i), r = svg.getBoundingClientRect(), k = r.width / W; line.setAttribute("x1", x); line.setAttribute("x2", x); line.setAttribute("opacity", 1);
      L.forEach((l, j) => { const y = l.y[i]; marks[j].setAttribute("opacity", y == null || l.free ? 0 : 1); if (y != null) { marks[j].setAttribute("cx", x); marks[j].setAttribute("cy", Y(y)); } });
      fill(box, el("div", { class: "h", text: t[0] }), t.slice(1).filter(Boolean).map(([a_, b_, c, col]) => el("div", { class: "r" }, el("span", {}, col && el("i", { class: "key", style: `background:${V(col)}` }), a_), el("b", { class: c || "", text: b_ })))); box.style.opacity = 1;
      box.style.left = (x * k + box.offsetWidth + 18 > host.clientWidth ? Math.max(0, x * k - box.offsetWidth - 14) : x * k + 14) + "px"; box.style.top = "18px"; };
    const out = () => { line.setAttribute("opacity", 0); marks.forEach(c => c.setAttribute("opacity", 0)); box.style.opacity = 0; };
    let drag = false;
    hit.addEventListener("pointerdown", e => { drag = !!o.pick; move(e); if (o.pick) o.pick(idx(e)); });
    hit.addEventListener("pointermove", e => { move(e); if (drag && e.buttons && o.pick) o.pick(idx(e)); });
    for (const e of ["pointerleave", "pointercancel"]) hit.addEventListener(e, out);
  }
}
function niceTicks(a, b, count) {
  const s0 = (b - a) / count, mag = 10 ** Math.floor(Math.log10(s0)), e = s0 / mag, s = (e >= 7.5 ? 10 : e >= 3.5 ? 5 : e >= 1.5 ? 2 : 1) * mag, t = [];
  for (let v = Math.ceil(a / s) * s; v <= b + s * 1e-6; v += s) t.push(+v.toFixed(10));
  return t;
}
function logTicks(a, b) {
  const t = []; for (let k = Math.floor(a); k <= Math.ceil(b); k++) for (const m of [1, 2, 5]) t.push(m * 10 ** k);
  const in_ = t.filter(v => Math.log10(v) >= a && Math.log10(v) <= b), first = v => String(v).replace(/[0.]/g, "")[0];
  if (in_.length < 3) return niceTicks(10 ** a, 10 ** b, 4).filter(v => v > 0);
  if (in_.length <= 7) return in_;
  const two = in_.filter(v => first(v) !== "5"), ten = in_.filter(v => first(v) === "1"), step = Math.ceil(ten.length / 6);
  return two.length <= 7 ? two : ten.filter((_, i) => i % step === 0);
}

/* ---------- results of a series of returns r (one per day, `per` days a year) */
function measure(r, per = 252) {
  let e = 1, top = 1, dd = 0, ddAt = 0; const eq = [1]; let topAt = 0, from = 0;
  r.forEach((x, i) => { e *= 1 + x; eq.push(e); if (e > top) { top = e; topAt = i + 1; } if (e / top - 1 < dd) { dd = e / top - 1; ddAt = i + 1; from = topAt; } });
  const m = mean(r), sd = Math.sqrt(mean(r.map(x => (x - m) ** 2))), years = r.length / per;
  return { eq, total: e - 1, years, cagr: e ** (1 / years) - 1, dd, ddFrom: from, ddTo: ddAt, mean: m, sd, sharpe: sd ? m / sd * Math.sqrt(per) : 0 };
}
