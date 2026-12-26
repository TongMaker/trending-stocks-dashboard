"""research.yml mode trending_news: do live headlines make the trending-stocks block better? (block trending_5min only)

Declared before the first run (Dec 26 2026). The bot is paused, and nothing here switches it on.

HOW A HEADLINE BECOMES A FACTOR (all of it known at the minute it is used)
1. Collect   every Alpaca/Benzinga item about the 40 stocks of the list (picks.UNIVERSE); usable from 2 minutes after its release.
2. Tone      a language model for financial news reads the headline: tone = P(good) - P(bad), from -1 to +1.
3. Weight    focus x newness: focus = 1 / number of stocks named (more than 10 = market summary = 0); newness = 1 - the largest word overlap with the
             stock's headlines of the last 24 hours. Headlines that only describe a price move ("shares are trading higher") weigh 0: they repeat
             the price, which the model already sees.
4. Fade      pressure(stock, now) = sum of weight x tone x 0.5^(age / H), half-life H = 1, 4 or 24 hours.
5. Relative  news = tanh((pressure - average pressure of all stocks now) / usual spread of the pressures over the last 20 sessions): -1 = clearly
             worse news than the others, 0 = nothing special, +1 = clearly better.
   Beside it attention = log((1 + weight of the fresh items) / (1 + the stock's usual)), without a direction.

WHERE IT GETS ITS WEIGHT, and the four tests
E. Events   what a price does after a clear, new headline (|tone| >= 0.8, weight >= 0.5), from the first 5-minute bar one can still buy.
M. Model    the ridge regression of research_memory.py (10 price facts -> which stocks do best until the close) with and without the two news facts;
            the weight is learned again every day from the last 250 sessions.
L. List     the Day-trade score plus W x news at 09:25 ET, W = 0.5, 1, 2 (price facts together: 3.5) -> another top 10 for the bot.
S. Signals  the bot's five methods; a trade's size x (1 + B x side x news), B = 0.5 or 1, or no trade against the news (news x side < -0.3).
Choice: H, W and B on 2024-2025 alone. The factor is adopted where it improves 2024-25 AND 2026 and the improvement has t >= 2 over all days.
The bot itself is worth switching on again only if its result after costs (3 bps per side) is positive in both."""
from __future__ import annotations

import gzip
import json
import math
import multiprocessing as mp
import os
import re
import sys
import time
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import numpy as np

import alpaca_api as A
import picks as P
import strategy as S

START, SPLIT, END = date(2024, 1, 2), date(2026, 1, 1), date(2026, 12, 24)
FILE = "trending_news.json.gz"                    # the headlines with their tone (Actions cache; never committed: the texts belong to Benzinga)
MODEL = "mrm8488/distilroberta-finetuned-financial-news-sentiment-analysis"          # Apache 2.0, trained before 2024: it cannot know what came later
DELAY = 120                                       # seconds until an item can be used: the bot looks once a minute
HALF_LIFE = (1, 4, 24)                            # hours
COST = 3e-4                                       # per side
ECHO = re.compile(r"\b(shares?|stocks?)\b.{0,40}\b(trading|moving|falling|rising|gaining|sliding|soaring|jumping|dropping|up|down|higher|lower|surg\w+|plung\w+|tumbl\w+|slip\w*|climb\w*|rall\w+)\b"
                  r"|what'?s going on with|why (is|are|did)\b.{0,60}\b(shares?|stocks?|moving|trading)\b|top (gainers|losers)|\bmovers\b|unusual options|options activity|whale", re.I)
STOP = set("a an and are as at be by for from has have in is it its of on or says that the to was will with after before over new inc corp co".split())
TIMES = {"10:00": 6, "11:00": 18, "12:00": 30, "13:00": 42, "14:00": 54}


# ---------------------------------------------------------------- headlines
def words(text):
    return frozenset(w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP)


def fetch():
    """Every item about the 40 stocks since Dec 2023: [[id, created, updated, headline, symbols], ...]"""
    names, days = ",".join(P.UNIVERSE), [date(2023, 12, 15) + timedelta(days=i) for i in range(0, (END - date(2023, 12, 15)).days + 1, 7)]

    def week(a):
        out, token = [], None
        while True:
            j = A.patient(A.DATA + "/v1beta1/news" + A._q({"symbols": names, "start": f"{a}T00:00:00Z", "end": f"{min(a + timedelta(days=6), END)}T23:59:59Z", "limit": 50,
                                                          "sort": "asc", "page_token": token}))
            out += [[n["id"], n["created_at"], n["updated_at"], n.get("headline") or "", n.get("symbols") or []] for n in j.get("news") or []]
            token = j.get("next_page_token")
            if not token:
                return out
    with ThreadPoolExecutor(4) as ex:
        rows = [r for part in ex.map(week, days) for r in part]
    return sorted({r[0]: r for r in rows}.values(), key=lambda r: r[1])


def tones(texts):
    """Tone of every headline, -1 to +1."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    tok, net = AutoTokenizer.from_pretrained(MODEL), AutoModelForSequenceClassification.from_pretrained(MODEL).eval()
    label = {v.lower(): int(k) for k, v in net.config.id2label.items()}
    order, out = sorted(range(len(texts)), key=lambda i: len(texts[i])), [0.0] * len(texts)
    with torch.inference_mode():
        for i in range(0, len(order), 64):
            idx = order[i:i + 64]
            p = net(**tok([texts[k] for k in idx], return_tensors="pt", padding=True, truncation=True, max_length=64)).logits.softmax(-1)
            for k, x in zip(idx, (p[:, label["positive"]] - p[:, label["negative"]]).tolist()):
                out[k] = round(x, 3)
    return out


def items():
    if os.path.exists(FILE):
        with gzip.open(FILE, "rt") as fh:
            return json.load(fh)
    rows, t0 = fetch(), time.time()
    texts = sorted({r[3] for r in rows})
    tone = dict(zip(texts, tones(texts)))
    print(f"tone of {len(texts):,} headlines in {time.time()-t0:.0f}s", flush=True)
    rows = [[*r, tone[r[3]]] for r in rows]
    with gzip.open(FILE, "wt") as fh:
        json.dump(rows, fh)
    return rows


def weigh(rows, names=None):
    """{stock: [(usable from, weight, tone, only a price report?), ...] oldest first}"""
    out, seen, names = {}, {}, set(names or P.UNIVERSE)
    for _, made, _, text, syms, tone in rows:
        t, bag, echo = datetime.fromisoformat(made.replace("Z", "+00:00")).timestamp() + DELAY, words(text), bool(ECHO.search(text))
        focus = 1 / len(syms) if 1 <= len(syms) <= 10 else 0.0
        for s in names.intersection(syms):
            old = [x for x in seen.get(s, ()) if x[0] > t - 86400]
            new = 1 - max((len(bag & b) / len(bag | b) for _, b in old if bag | b), default=0.0)
            seen[s] = old + [(t, bag)]
            out.setdefault(s, []).append((t, focus * new, tone, echo))
    return out


class News:
    """Pressure, relative news and attention of the stocks at any second."""

    def __init__(self, weighed, names):
        self.names, self.t, self.wx, self.w = list(names), {}, {}, {}
        for s in names:
            v = [x for x in weighed.get(s, []) if not x[3] and x[1] > 0]
            self.t[s] = np.array([x[0] for x in v])
            self.w[s] = np.array([x[1] for x in v])
            self.wx[s] = np.array([x[1] * x[2] for x in v])

    def sums(self, s, now, h):
        a, b = np.searchsorted(self.t[s], now - 8 * h * 3600, "right"), np.searchsorted(self.t[s], now, "right")
        if a == b:
            return 0.0, 0.0
        fade = 0.5 ** ((now - self.t[s][a:b]) / (h * 3600))
        return float(self.wx[s][a:b] @ fade), float(self.w[s][a:b] @ fade)

    def table(self, moments, h):
        """(news[moment, stock], attention[moment, stock]); moments = seconds, oldest first, the same number per session; the usual = 20 sessions before."""
        raw = np.array([[self.sums(s, t, h) for s in self.names] for t in moments])
        return raw[:, :, 0], raw[:, :, 1]


def relative(p, a, per):
    """Steps 4-5 for a table with `per` moments a session. Only earlier sessions set the scale."""
    x, n = p - p.mean(1, keepdims=True), len(p) // per
    news, att = np.zeros_like(p), np.zeros_like(p)
    for d in range(n):
        lo, i = max(0, d - 20) * per, slice(d * per, (d + 1) * per)
        if d < 5:
            continue
        sd = x[lo:d * per].std()
        news[i] = np.tanh(x[i] / sd) if sd > 1e-9 else 0.0
        att[i] = np.log((1 + a[i]) / (1 + a[lo:d * per].mean(0)))
    return news, att


# ---------------------------------------------------------------- prices
def load(t0):
    import research_smallday as SD
    import swing as W
    end = (END + timedelta(days=1)).isoformat() + "T00:00:00Z"
    names = sorted(set(P.UNIVERSE) | {"SPY"})
    raw = SD.many(names, "1Day", "2022-06-01T00:00:00Z", end, "sip")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    sess = [b["d"] for b in daily["SPY"] if START <= b["d"] <= END]
    months = [(y, m) for y in range(2023, 2027) for m in range(1, 13) if (y, m) >= (2023, 11)]

    def month(ym):
        y, m = ym
        nxt = f"{y + (m == 12)}-{m % 12 + 1:02d}-01T00:00:00Z"
        out = {}
        for i in range(0, len(names), 21):
            for s, r in A.bars(names[i:i + 21], "5Min", f"{y}-{m:02d}-01T00:00:00Z", end=min(nxt, end), feed="iex", long=True).items():
                out[s] = [(x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]) for x in r if "13:30" <= x["t"][11:16] < "21:00"]
        return out
    rows5 = {}
    with ThreadPoolExecutor(3) as ex:
        for got in ex.map(month, months):
            for s, r in got.items():
                rows5.setdefault(s, []).extend(r)
    SD.D.update(rows5=rows5, daily=daily, sess=sess)
    print(f"{len(sess)} sessions, 5-minute bars {sum(map(len, rows5.values())):,} for {len(rows5)} symbols | {time.time()-t0:.0f}s", flush=True)
    return SD.D


def at(d, hh, mm):
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=S.ET).timestamp()


def t_of(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / len(x) ** 0.5)) if len(x) > 2 and x.std() > 0 else 0.0


def by_day(days, x):
    """One average per day: trades of a day move together, so the day is the unit of every t value."""
    g = {}
    for d, v in zip(days, x):
        g.setdefault(d, []).append(v)
    return np.array([np.mean(v) for v in g.values()])


def parts(days, x, scale=1e4, unit="bps"):
    old = np.array([d < SPLIT for d in days])
    x = np.asarray(x, float)
    f = lambda m: f"{x[m].mean()*scale:+.1f} (t {t_of(by_day([d for d, k in zip(days, m) if k], x[m])):+.1f}, n {int(m.sum()):,})" if m.any() else "-"
    return f"2024-25 {f(old)} | 2026 {f(~old)} {unit}"


# ---------------------------------------------------------------- E: after a headline
def part_e(weighed, D):
    import research_memory as RM
    G = RM.grids(sorted(set(P.UNIVERSE) | {"SPY"}))
    spy, sessions = G["SPY"], D["sess"]
    rows = {k: [] for k in ("news", "price reports", "overnight")}
    for s, v in weighed.items():
        for t, w, tone, echo in v:
            if w < 0.5 and not echo or abs(tone) < 0.8:
                continue
            e = datetime.fromtimestamp(t, S.ET)
            k = math.ceil((e.hour * 60 + e.minute + e.second / 60 - 570) / 5)
            d, kind = e.date(), "price reports" if echo else "news"
            if d not in spy or d not in G[s] or not 1 <= k <= 65:
                i = bisect_left(sessions, d if k < 1 else d + timedelta(days=1))
                if echo or i >= len(sessions) or (sessions[i] - d).days > 4:
                    continue
                d, k, kind = sessions[i], 1, "overnight"
            if d not in spy or d not in G.get(s, {}):
                continue
            g, m, side = G[s][d], spy[d], 1 if tone > 0 else -1
            if not (np.isfinite(g[0][k]) and np.isfinite(m[0][k]) and np.isfinite(g[3][k - 1])):
                continue
            ret = lambda j: side * ((RM.lastof(g[3][:j + 1]) / g[0][k] - 1) - (RM.lastof(m[3][:j + 1]) / m[0][k] - 1))
            before = side * (g[0][k] / g[0][max(0, k - 3)] - 1) if k >= 3 and np.isfinite(g[0][max(0, k - 3)]) else np.nan
            rows[kind].append((d, before, *(ret(j) for j in (k + 2, k + 5, k + 11, 77))))
    for kind, r in rows.items():
        if not r:
            continue
        days = [x[0] for x in r]
        print(f"E {kind}: {len(r):,} clear headlines | already gone in the 15 minutes before: {np.nanmean([x[1] for x in r])*1e4:+.1f} bps", flush=True)
        for j, name in enumerate(("15 minutes", "30 minutes", "1 hour", "to the close"), 2):
            print(f"E {kind:13s} then in its direction, against SPY, before costs (6 bps), {name:12s}: {parts(days, [x[j] for x in r])}", flush=True)


# ---------------------------------------------------------------- M: the weighted model
def samples(D, tables, names):
    """[(day, X = ranks of 10 price facts + news and attention per half-life, y, names)] for the 40 stocks at five times a day"""
    import research_memory as RM
    G, before, out = RM.grids(names + ["SPY"]), {}, []
    for s in names:
        b = D["daily"].get(s, [])
        for i in range(12, len(b)):
            r = [(max(x["h"], w["c"]) - min(x["l"], w["c"])) / x["c"] for w, x in zip(b[i - 11:i - 1], b[i - 10:i])]
            before[s, b[i]["d"]] = {"c": b[i - 1]["c"], "ret1": b[i - 1]["c"] / b[i - 2]["c"] - 1, "ret5": b[i - 1]["c"] / b[i - 6]["c"] - 1, "range": sum(r) / len(r)}
    cum = {s: {d: np.nancumsum(g[4]) for d, g in G[s].items()} for s in names}
    order = {s: sorted(cum[s]) for s in names}
    for di, d in enumerate(D["sess"]):
        if d not in G["SPY"] or not np.isfinite(G["SPY"][d][3][70:]).any():
            continue
        for ti, k in enumerate(TIMES.values()):
            X, y, who = [], [], []
            for si, s in enumerate(names):
                if d not in G[s] or (s, d) not in before:
                    continue
                i = bisect_left(order[s], d)
                past = [cum[s][e][k - 1] for e in order[s][max(0, i - 10):i]]
                f = RM.facts(G[s][d], k, before[s, d], sum(past) / len(past) if len(past) >= 3 else 0)
                if f and np.isfinite(f[1]) and abs(f[1]) < 0.6:
                    m = di * len(TIMES) + ti
                    X.append(f[0] + [tables[h][j][m, si] for h in HALF_LIFE for j in (0, 1)])
                    y.append(f[1])
                    who.append(s)
            if len(y) >= 20:
                X = np.array(X)
                R = np.zeros_like(X)
                for j in range(X.shape[1]):
                    ok = np.isfinite(X[:, j])
                    if j < 10:
                        R[ok, j] = RM.ranked(X[ok, j]) / max(1, ok.sum() - 1) - 0.5
                    else:                                                                 # already relative; no news stays "nothing special"
                        R[:, j] = np.clip(X[:, j], -1, 1) / 2
                out.append((d, R, np.array(y), who))
    return out


def part_m(P_, lists):
    import research_memory as RM
    days = sorted({p[0] for p in P_})
    col, m = {d: i for i, d in enumerate(days)}, P_[0][1].shape[1]
    XX, XY = np.zeros((len(days) + 1, m, m)), np.zeros((len(days) + 1, m))
    for d, X, y, _ in P_:
        z = np.clip(y, -0.1, 0.1)
        XX[col[d] + 1] += X.T @ X
        XY[col[d] + 1] += X.T @ (z - z.mean())
    XX, XY = XX.cumsum(0), XY.cumsum(0)
    ic = lambda a, b: np.corrcoef(RM.ranked(a), RM.ranked(b))[0, 1] if a.std() > 0 else 0.0
    dd = [p[0] for p in P_]
    print("M rank correlation of the news alone with the way to the close (40 stocks), x 10,000:", flush=True)
    for i, h in enumerate(HALF_LIFE):
        for j, what in enumerate(("news", "attention")):
            print(f"M alone, {what:9s} half-life {h:2d} h: {parts(dd, [ic(X[:, 10 + 2 * i + j], y) for _, X, y, _ in P_], 1e4, '')}", flush=True)
    sets = {"price facts": list(range(10)), **{f"+ news {h} h": [*range(10), 10 + 2 * i, 11 + 2 * i] for i, h in enumerate(HALF_LIFE)}}
    first, res = 250, {}
    use = [p for p in P_ if col[p[0]] >= first]
    ud = [p[0] for p in use]
    for name, c in sets.items():
        w, r = {}, []
        for d, X, y, who in use:
            i = col[d]
            if i not in w:
                w[i] = np.linalg.solve((XX[i] - XX[i - 250])[np.ix_(c, c)] + RM.RIDGE / 12 * np.eye(len(c)), (XY[i] - XY[i - 250])[c])
            q = X[:, c] @ w[i]
            top = np.array([s in lists[d] for s in who])
            best = np.argsort(-np.where(top, q, -np.inf))[:3]
            r.append((ic(q, y), y[np.argsort(-q)[:3]].mean() - y.mean(), y[best].mean() - 2 * COST if top.sum() >= 5 else 0.0))
        res[name] = np.array(r)
        last = w[max(w)]
        print(f"M {name:13s} | rank correlation x 10,000: {parts(ud, res[name][:, 0], 1e4, '')} | 3 best of 40 minus average: {parts(ud, res[name][:, 1])} | 3 best of the top 10 after costs: "
              f"{parts(ud, res[name][:, 2])}" + (f" | weights now: news {last[10]*1e4:+.0f}, attention {last[11]*1e4:+.0f}, largest price fact {np.abs(last[:10]).max()*1e4:.0f}" if len(c) > 10 else ""), flush=True)
    for name in list(sets)[1:]:
        print(f"M gain from {name[2:]:9s} rank correlation x 10,000: {parts(ud, res[name][:, 0] - res['price facts'][:, 0], 1e4, '')} | t of all days "
              f"{t_of(by_day(ud, res[name][:, 0] - res['price facts'][:, 0])):+.2f} | 3 best of 40: {parts(ud, res[name][:, 1] - res['price facts'][:, 1])}", flush=True)


# ---------------------------------------------------------------- L and S: the bot's list and its five methods
def lists_of(D, news, days, W):
    """Top 10 per day of the Day-trade score with news as a further term of weight W (z-scored like the others)."""
    prep, w0 = P.prepare(D["daily"], P.UNIVERSE), sum(P.PERIODS["day"]["weights"].values())
    all_days = sorted(b["d"] for b in D["daily"]["SPY"])
    col, out = {s: i for i, s in enumerate(news["names"])}, {}
    for i, d in enumerate(days):
        rows = P.rank(prep, all_days[bisect_left(all_days, d) - 1], "day")
        x = np.array([news["pre"][i, col[r["sym"]]] for r in rows])
        z = np.clip((x - x.mean()) / x.std(), -3, 3) if x.std() > 1e-9 else x * 0
        score = {r["sym"]: (r["score"] * w0 + W * k) / (w0 + W) for r, k in zip(rows, z)}
        out[d] = set(sorted(score, key=lambda s: -score[s])[:10])
    return out


def play(job):
    """One quarter: every list variant x every method -> [[(daily returns, trades), ...], ...]. Bars only for the days a stock is on one of the lists."""
    from research_smallday import D
    lo, hi, variants, keys = job
    first, last = (lo - timedelta(days=35)).isoformat(), hi.isoformat()
    ser = {5: {}, 15: {}}
    for s in [*P.UNIVERSE, "SPY"]:
        on = {d for a in variants for d, v in a.items() if s in v or s == "SPY"}
        rows = [dict(zip("tohlcv", r)) for r in D["rows5"].get(s, []) if first <= r[0][:10] <= last]
        for tf in ser if on else ():
            ser[tf][s] = [b for b in S.add_indicators(S.to_bars(rows if tf == 5 else S.resample(rows, tf), tf)) if b["day"] in on]
    out = []
    for allowed in variants:
        out.append([])
        for key in keys:
            v = S.LIVE_VARIANTS.get(key, {})
            m = S.make(key, ser[v.get("tf", 5)]["SPY"], **v.get("cfg", {}))
            m.allowed = allowed
            m.p.costs = S.Costs(slippage_bps=2.0, half_spread_bps=1.0)
            r = S.simulate({s: b for s, b in ser[v.get("tf", 5)].items() if s != "SPY" and b}, m, 100_000.0, days=(lo, hi))
            eq = [100_000.0] + [x[1] for x in r["curve"]]
            out[-1].append(({d: b / a - 1 for (d, _), a, b in zip(r["curve"], eq, eq[1:])},
                            [(t["sym"], t["side"], t["t0"], t["pnl"] / (t["qty"] * t["entry"])) for t in r["trades"]]))
    return out


def figures(r, days):
    r = np.asarray(r)
    f = lambda m: f"{(np.prod(1 + r[m]) - 1)*100:+.2f}% (Sharpe {r[m].mean() / r[m].std() * 252 ** 0.5 if r[m].std() else 0:+.2f})"
    old = np.array([d < SPLIT for d in days])
    return f"2024-25 {f(old)} | 2026 {f(~old)}"


def part_ls(D, N):
    days, keys = D["sess"], ["bbmr", "gapgo", "st", "v3", "ema"]
    t0, pre = time.time(), {}
    for h in HALF_LIFE:
        pre[h] = relative(*N.table([at(d, 9, 25) for d in days], h), 1)[0]
    variants = {"as now": lists_of(D, {"names": N.names, "pre": pre[24]}, days, 0.0)}
    for h in HALF_LIFE:
        for W in (0.5, 1.0, 2.0):
            variants[f"news {h} h x {W}"] = lists_of(D, {"names": N.names, "pre": pre[h]}, days, W)
    quarters = {}
    for d in days:
        quarters.setdefault((d.year, (d.month - 1) // 3), []).append(d)
    jobs = [(q[0], q[-1], [{d: a[d] for d in q} for a in variants.values()], keys) for q in quarters.values()]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        got = ex.map(play, jobs, chunksize=1)
    res = [({d: x for q in got for d, x in q[v][k][0].items()}, [t for q in got for t in q[v][k][1]]) for v in range(len(variants)) for k in range(len(keys))]
    print(f"{len(res)} simulations | {time.time()-t0:.0f}s", flush=True)
    book, base = {}, None
    o2c = {s: {b["d"]: b["c"] / b["o"] - 1 for b in v} for s, v in D["daily"].items()}
    for i, (name, a) in enumerate(variants.items()):
        part = res[5 * i:5 * i + 5]
        r = np.array([np.mean([p[0].get(d.isoformat(), 0.0) for p in part]) for d in days])
        book[name], base = r, r if base is None else base
        same = np.mean([len(a[d] & variants["as now"][d]) for d in days])
        lead = [np.mean([o2c[s].get(d, 0.0) for s in a[d]]) - np.mean([o2c[s].get(d, 0.0) for s in P.UNIVERSE if s in o2c]) for d in days]
        print(f"L {name:16s} | five methods together after costs {figures(r, days)} | gain over now {parts(days, r - base)}, t {t_of(r - base):+.2f} | "
              f"{same:.1f} of 10 stocks as now | list minus all 40, open to close: {parts(days, lead)}", flush=True)
    old = np.array([d < SPLIT for d in days])
    pick = max((n for n in variants if n != "as now"), key=lambda n: book[n][old].mean())
    g = book[pick] - base
    print(f"PICK L: {pick} (best 2024-25) | improvement 2024-25 {g[old].mean()*1e4:+.2f}, 2026 {g[~old].mean()*1e4:+.2f} bps a day, t {t_of(g):+.2f} | "
          f"{'ADOPT' if g[old].mean() > 0 and g[~old].mean() > 0 and t_of(g) >= 2 else 'no pass'}", flush=True)
    # S: the trades of today's list
    T = [(k, *t) for k, p in zip(keys, res[:5]) for t in p[1]]
    grid = [(h, m) for h in range(9, 16) for m in range(0, 60, 5) if (9, 30) <= (h, m)]
    moment = {hm: i for i, hm in enumerate(grid)}
    best = []
    for h in HALF_LIFE:
        news, _ = relative(*N.table([at(d, *hm) for d in days for hm in grid], h), len(grid))
        di, ni, x, y, dd, kk = {d: i for i, d in enumerate(days)}, {s: i for i, s in enumerate(N.names)}, [], [], [], []
        for k, s, side, t, ret in T:
            e = datetime.fromisoformat(t).astimezone(S.ET)
            j = moment.get((e.hour, e.minute))
            if j is None or e.date() not in di:
                continue
            x.append(news[di[e.date()] * len(grid) + j, ni[s]] * (1 if side == "long" else -1))
            y.append(ret)
            dd.append(e.date())
            kk.append(k)
        x, y, o = np.array(x), np.array(y), np.array([d < SPLIT for d in dd])
        print(f"S half-life {h:2d} h, all {len(y):,} trades after costs: {parts(dd, y)}", flush=True)
        for name, m in (("with the news (> +0.3)", x > 0.3), ("neutral", np.abs(x) <= 0.3), ("against the news (< -0.3)", x < -0.3)):
            print(f"S half-life {h:2d} h, {name:26s}: {parts([d for d, q in zip(dd, m) if q], y[m])}", flush=True)
        for name, w in (("size x (1 + 0.5 x news)", 1 + 0.5 * x), ("size x (1 + 1 x news)", 1 + x), ("no trade against the news", (x >= -0.3) * 1.0)):
            gain = w * y - y * 1.0
            f = lambda m: (w[m] * y[m]).sum() / w[m].sum() * 1e4 - y[m].mean() * 1e4
            t = t_of(np.array([sum(v) for v in _group(dd, gain)]))
            best.append((f(o), f(~o), t, f"{h} h, {name}"))
            print(f"S half-life {h:2d} h, {name:26s}: per dollar traded {f(o):+.1f} (2024-25), {f(~o):+.1f} (2026) bps better, t {t:+.2f} | result {(w[o]*y[o]).sum()/w[o].sum()*1e4:+.1f} / {(w[~o]*y[~o]).sum()/w[~o].sum()*1e4:+.1f}", flush=True)
        for k in keys:
            q = np.array([z == k for z in kk])
            c = [np.corrcoef(x[q & m], y[q & m])[0, 1] if (q & m).sum() > 20 and x[q & m].std() > 0 else float("nan") for m in (o, ~o)]
            print(f"S half-life {h:2d} h, {k:5s}: {int(q.sum())} trades, result {y[q].mean()*1e4:+.1f} bps, correlation of news and result {c[0]:+.3f} (2024-25), {c[1]:+.3f} (2026)", flush=True)
    a = max(best)
    print(f"PICK S: {a[3]} (best 2024-25) | better by {a[0]:+.1f}, 2026 {a[1]:+.1f} bps per dollar, t {a[2]:+.2f} | {'ADOPT' if a[0] > 0 and a[1] > 0 and a[2] >= 2 else 'no pass'}", flush=True)


def _group(days, x):
    g = {}
    for d, v in zip(days, x):
        g.setdefault(d, []).append(v)
    return list(g.values())


def describe(rows, weighed):
    sec = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
    late = sorted((sec(r[2]) - sec(r[1])) / 60 for r in rows)
    hours = Counter(datetime.fromtimestamp(sec(r[1]), S.ET).hour for r in rows)
    v = [x for w in weighed.values() for x in w]
    print(f"{len(rows):,} items {rows[0][1][:10]} -> {rows[-1][1][:10]} | changed after release: median {late[len(late)//2]:.1f} min, 90% within {late[int(len(late)*.9)]:.0f} min | in the session "
          f"{sum(hours[h] for h in range(10, 16)) / len(rows):.0%} (10-16 ET)", flush=True)
    print(f"stock-items {len(v):,}: price reports {sum(x[3] for x in v)/len(v):.0%}, market summaries {sum(x[1] == 0 and not x[3] for x in v)/len(v):.0%}, average weight of the rest "
          f"{np.mean([x[1] for x in v if x[1] > 0 and not x[3]]):.2f} | tone good {np.mean([x[2] > .5 for x in v]):.0%}, bad {np.mean([x[2] < -.5 for x in v]):.0%}", flush=True)
    n = sorted(((len([x for x in w if x[1] > 0 and not x[3]]), s) for s, w in weighed.items()), reverse=True)
    print("usable items per stock: " + ", ".join(f"{s} {k}" for k, s in n), flush=True)
    for r in rows[len(rows) // 2::max(1, len(rows) // 40)][:14]:                          # a small sample, to judge the reading
        print(f"SAMPLE tone {r[5]:+.2f}{' price report' if ECHO.search(r[3]) else ''} | {len(r[4])} stocks | {r[3][:90]}", flush=True)


def probe():
    """How far back does each source of headlines go, who writes them, and how exact is their time?"""
    import fundamentals as F
    for sym in ("AAPL", "NVDA", None):
        for a in ("2018-03-05", "2021-03-08", "2023-03-06", "2024-03-04", "2025-03-03", "2025-09-08", "2026-01-12", "2026-03-09", "2026-04-20", "2026-05-04", "2026-12-14"):
            j = A.patient(A.DATA + "/v1beta1/news" + A._q({"symbols": sym, "start": f"{a}T00:00:00Z", "end": f"{date.fromisoformat(a) + timedelta(days=4)}T23:59:59Z", "limit": 50, "sort": "asc"}))
            n = j.get("news") or []
            print(f"ALPACA {sym} week {a}: {len(n)}{'+' if j.get('next_page_token') else ''} | {dict(Counter(x.get('source') for x in n))} | " + " / ".join(f"{x['created_at'][11:]} {len(x['symbols'])} {x['headline'][:60]}" for x in n[:2]), flush=True)
    for a in ("2024-03-04", "2025-03-03", "2025-09-08", "2025-12-29", "2026-01-12", "2026-03-09", "2026-05-04", "2026-12-14"):
        for sym in ("AAPL", "NVDA", "WFC"):
            try:
                n = F._get("/company-news", symbol=sym, **{"from": a, "to": str(date.fromisoformat(a) + timedelta(days=4))})
                z = [datetime.fromtimestamp(x["datetime"], S.ET).strftime("%m-%d %H:%M:%S") for x in n]
                print(f"FINNHUB {sym} week {a}: {len(n)} | {dict(Counter(x['source'] for x in n).most_common(5))} | {z[-1] if z else ''} .. {z[0] if z else ''} | " + " / ".join(x["headline"][:60] for x in n[:2]), flush=True)
            except Exception as e:
                print(f"FINNHUB {sym} week {a}: {type(e).__name__} {str(e)[:80]}", flush=True)
            time.sleep(1.1)


def main():
    t0 = time.time()
    if "--probe" in sys.argv:
        return probe()
    rows = items()
    weighed = weigh(rows)
    print(f"headlines ready | {time.time()-t0:.0f}s", flush=True)
    describe(rows, weighed)
    if "--fetch" in sys.argv:
        return
    D = load(t0)
    names = [s for s in P.UNIVERSE if s in D["rows5"]]
    N = News(weighed, names)
    part_e(weighed, D)
    moments = [at(d, int(t[:2]), 0) for d in D["sess"] for t in TIMES]
    tables = {h: relative(*N.table(moments, h), len(TIMES)) for h in HALF_LIFE}
    base = lists_of(D, {"names": names, "pre": np.zeros((len(D["sess"]), len(names)))}, D["sess"], 0.0)
    part_m(samples(D, tables, names), base)
    print(f"events and model done | {time.time()-t0:.0f}s", flush=True)
    part_ls(D, N)
    print(f"done in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
