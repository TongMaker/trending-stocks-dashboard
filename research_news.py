"""research.yml mode trending_news (first trending_news_fetch): does live news make the trending-stocks block better? (block trending_5min only)

How a headline becomes a factor: news.py. Declared before the run on these data (Dec 26 2026); the bot is paused, and nothing here switches it on.
A first run used Alpaca's headlines and is no test: they start on Apr 29 2026 (for those 8 months: no effect, all |t| < 2).

E. Events   what a price does after a clear, new headline (|tone| >= 0.8, weight >= 0.5), from the first 5-minute bar one can still buy.
M. Model    the ridge regression of research_memory.py (10 price facts -> which stocks do best until the close) with and without the two news facts;
            the weight is learned again every day from the last 250 sessions.
L. List     the Day-trade score plus W x news at 09:25 ET, W = 0.5, 1, 2 (price facts together: 3.5) -> another top 10 for the bot.
S. Signals  the bot's five methods; a trade's size x (1 + B x side x news), B = 0.5 or 1, or no trade against the news (news x side < -0.3).
Choice: half-life H = 1, 4 or 24 hours, W and B on Jan 2 - Aug 20 2026 alone (the block's usual split; the headlines go back one year).
Second run, Dec 26 2026: the first run on these data passed nothing (model t +0.4, list t -0.2, signals t +1.99), but its reader called "lowers price target"
good news. Ratings and legal trouble are now read by fixed rules (news.tone_of). Because this is a second look at the same months, S must ALSO beat
chance: the news is shuffled among the trades of a month 2,000 times, the best of the nine rules is chosen again each time; at most 5% may do as well.
The factor is adopted where it improves that period AND Aug 21 - Dec 24, and the improvement has t >= 2 over all days.
Result of the second run: only S passes, narrowly: no trade against the news, H = 4 (+4.0 / +4.9 bps per dollar, t 2.03, chance 1.6%).
Mode trending_news_filter, declared before its run: that rule inside the engine (a skipped trade frees the place for another one; the news of the
signal's minute, not of the fill). It goes into the bot if the five methods together do better in both periods, also with headlines 10 minutes late, and
in at least 75% of 40 runs that each leave out a random fifth of the stocks. Limits 0.2 / 0.4, half-lives 2 / 8 h and 30 minutes are shown beside it.
Result: passed. Five methods together after costs +2.61 -> +3.31% (to Aug 20), -1.88 -> -0.59% (since), t +1.99 over all days; 10 minutes late +3.65 / -0.75%;
better in 40 of 40 runs without a random fifth of the stocks. In the bot since Dec 26 2026 (trader.py); both periods positive: no.
Mode trending_news_live: one live round on the Actions machine, compared with these numbers at the same moments.
The bot itself is worth switching on again only if its result after costs (3 bps per side) is positive in both."""
from __future__ import annotations

import gzip
import json
import math
import multiprocessing as mp
import os
import random
import sys
import threading
import time
from bisect import bisect_left
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import numpy as np

import alpaca_api as A
import news as N
import picks as P
import strategy as S

START, SPLIT, END = date(2026, 1, 2), date(2026, 8, 21), date(2026, 12, 24)
NEWS_FROM, PRICES_FROM = date(2025, 12, 26), date(2025, 1, 2)          # the model learns the price facts from the year before
FILE = "finnhub_news.json.gz"                    # the headlines with their tone (Actions cache; never committed: the texts belong to Benzinga)
HALF_LIFE = (1, 4, 24)                            # hours
COST = 3e-4                                       # per side
TIMES = {"10:00": 6, "11:00": 18, "12:00": 30, "13:00": 42, "14:00": 54}


# ---------------------------------------------------------------- headlines
def saved():
    if os.path.exists(FILE):
        with gzip.open(FILE, "rt") as fh:
            return json.load(fh)
    return {"rows": {}, "tone": {}}


def save(x):
    with gzip.open(FILE + ".tmp", "wt") as fh:
        json.dump(x, fh)
    os.replace(FILE + ".tmp", FILE)


def collect():
    """Download the year stock by stock (a second run goes on where the first ended), then read the tone of everything that counts."""
    x, t0, lock = saved(), time.time(), threading.Lock()

    def one(s):
        if s in x["rows"]:
            return
        rows, cut = N.fetch(s, NEWS_FROM, END)
        with lock:
            x["rows"][s] = rows
            save(x)
            c = Counter(N.kind(s, r[2]) for r in rows)
            print(f"{s}: {len(rows):,} items from {datetime.fromtimestamp(rows[0][1], S.ET):%b %d %Y} | {dict(c)} | days cut off {cut} | {time.time()-t0:.0f}s", flush=True)
            for k in ("news", "news", "opinion", "price report", "other company"):
                q = [r[2] for r in rows if N.kind(s, r[2]) == k]
                if q:
                    print(f"  SAMPLE {k}: {random.choice(q)[:110]}", flush=True)
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, P.UNIVERSE))
    todo = sorted({r[2] for s, v in x["rows"].items() for r in v if N.kind(s, r[2]) == "news"} - set(x["tone"]))
    t0 = time.time()
    x["tone"].update(zip(todo, N.tones(todo)))
    save(x)
    print(f"tone of {len(todo):,} headlines in {time.time()-t0:.0f}s", flush=True)


CHECK = [("Nvidia beats quarterly estimates and raises its outlook", 1), ("Pfizer cuts full-year guidance after weak vaccine sales", -1), ("Boeing halts 737 deliveries after new quality defect", -1),
         ("Apple sued by Justice Department over monopoly claims", -1), ("Eli Lilly drug wins FDA approval for new use", 1), ("Merck's cancer drug fails in late-stage trial", -1),
         ("Tesla recalls 200,000 vehicles over brake problem", -1), ("Oracle signs $30 billion cloud contract", 1), ("Morgan Stanley upgrades Netflix to Overweight", 1), ("Citi downgrades Nike to Sell", -1),
         ("Barclays raises Broadcom price target to $500", 1), ("UBS lowers Adobe price target to $400", -1), ("Walmart to lay off 1,500 corporate workers", -1), ("Costco raises quarterly dividend by 13%", 1),
         ("UnitedHealth CEO steps down unexpectedly", -1), ("Microsoft announces $60 billion share buyback", 1), ("Disney misses revenue estimates as park visits slow", -1), ("Chevron to hold investor day in March", 0),
         ("Meta fined 800 million euros by EU regulators", -1), ("Qualcomm wins patent case against Arm", 1), ("Amazon opens new office in Austin", 0), ("Caterpillar warns of higher tariff costs", -1),
         ("Salesforce to acquire data company for $8 billion", 0), ("Goldman Sachs profit jumps 45% on trading gains", 1)]


def items():
    x = saved()
    if len(x["rows"]) < len(P.UNIVERSE):
        raise SystemExit("headlines missing: run mode trending_news_fetch first")
    got = [N.tone_of(t, g)[0] for (t, _), g in zip(CHECK, N.tones([t for t, _ in CHECK]))]
    ok = [(g > 0.3) - (g < -0.3) == want for (_, want), g in zip(CHECK, got)]
    print(f"reading test: {sum(ok)} of {len(ok)} invented headlines read correctly; wrong: " + "; ".join(f"{t} {g:+.2f}" for (t, _), g, o in zip(CHECK, got, ok) if not o), flush=True)
    return sorted(([*r, x["tone"].get(r[2], 0.0)] for v in x["rows"].values() for r in v), key=lambda r: r[1])


# ---------------------------------------------------------------- prices
def load(t0):
    import research_smallday as SD
    import swing as W
    end = (END + timedelta(days=1)).isoformat() + "T00:00:00Z"
    names = sorted(set(P.UNIVERSE) | {"SPY"})
    raw = SD.many(names, "1Day", "2022-06-01T00:00:00Z", end, "sip")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    sess = [b["d"] for b in daily["SPY"] if PRICES_FROM <= b["d"] <= END]
    months = [(y, m) for y in range(2024, 2027) for m in range(1, 13) if (y, m) >= (2024, 11)]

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
    old = np.array([d < SPLIT for d in days], bool)
    x = np.asarray(x, float)
    f = lambda m: f"{x[m].mean()*scale:+.1f} (t {t_of(by_day([d for d, k in zip(days, m) if k], x[m])):+.1f}, n {int(m.sum()):,})" if m.any() else "-"
    return f"to Aug 20 {f(old)} | since {f(~old)} {unit}"


# ---------------------------------------------------------------- E: after a headline
def part_e(weighed, D):
    import research_memory as RM
    G = RM.grids(sorted(set(P.UNIVERSE) | {"SPY"}))
    spy, sessions = G["SPY"], [d for d in D["sess"] if d >= START]
    rows = {k: [] for k in ("news", "overnight")}
    for s, v in weighed.items():
        for t, w, tone, _, what in v:
            if w < 0.5 or abs(tone) < 0.8:
                continue
            e = datetime.fromtimestamp(t, S.ET)
            k = math.ceil((e.hour * 60 + e.minute + e.second / 60 - 570) / 5)
            d, kind = e.date(), "news"
            if d < START:
                continue
            if d not in spy or d not in G[s] or not 1 <= k <= 65:
                i = bisect_left(sessions, d if k < 1 else d + timedelta(days=1))
                if i >= len(sessions) or (sessions[i] - d).days > 4:
                    continue
                d, k, kind = sessions[i], 1, "overnight"
            if d not in spy or d not in G.get(s, {}):
                continue
            g, m, side = G[s][d], spy[d], 1 if tone > 0 else -1
            if not (np.isfinite(g[0][k]) and np.isfinite(m[0][k]) and np.isfinite(g[3][k - 1])):
                continue
            ret = lambda j: side * ((RM.lastof(g[3][:j + 1]) / g[0][k] - 1) - (RM.lastof(m[3][:j + 1]) / m[0][k] - 1))
            before = side * (g[0][k] / g[0][max(0, k - 3)] - 1) if k >= 3 and np.isfinite(g[0][max(0, k - 3)]) else np.nan
            rows[kind].append((d, what, before, *(ret(j) for j in (k + 2, k + 5, k + 11, 77))))
    for kind, r in rows.items():
        gone = "" if kind == "overnight" else f"| already gone in the 15 minutes before: {np.nanmean([x[2] for x in r])*1e4:+.1f} bps"
        print(f"E {kind}: {len(r):,} clear headlines {gone}", flush=True)
        for j, name in enumerate(("15 minutes", "30 minutes", "1 hour", "to the close"), 3):
            print(f"E {kind:9s} then in its direction, against SPY, before costs (6 bps), {name:12s}: {parts([x[0] for x in r], [x[j] for x in r])}", flush=True)
        for what in ("rating", "results", "legal", "other"):
            q = [x for x in r if x[1] == what]
            if len(q) > 30:
                print(f"E {kind:9s} {what:8s} 1 hour: {parts([x[0] for x in q], [x[5] for x in q])} || to the close: {parts([x[0] for x in q], [x[6] for x in q])}", flush=True)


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
    live = [p for p in P_ if p[0] >= START]                                                # the year with headlines
    dd = [p[0] for p in live]
    print("M rank correlation of the news alone with the way to the close (40 stocks), x 10,000:", flush=True)
    for i, h in enumerate(HALF_LIFE):
        for j, what in enumerate(("news", "attention")):
            print(f"M alone, {what:9s} half-life {h:2d} h: {parts(dd, [ic(X[:, 10 + 2 * i + j], y) for _, X, y, _ in live], 1e4, '')}", flush=True)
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
    old, best = np.array([d < SPLIT for d in ud]), []
    for name in list(sets)[1:]:
        g = res[name][:, 0] - res["price facts"][:, 0]
        best.append((g[old].mean(), g[~old].mean(), t_of(by_day(ud, g)), name))
    a = max(best)
    print(f"PICK M: {a[3]} (best to Aug 20) | rank correlation better by {a[0]*1e4:+.0f}, since {a[1]*1e4:+.0f} (x 10,000), t {a[2]:+.2f} | {'ADOPT' if a[0] > 0 and a[1] > 0 and a[2] >= 2 else 'no pass'}", flush=True)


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


SLOT = {hm: i for i, hm in enumerate(N.GRID)}
DROPS = 40
VETO = {}                                          # name -> (news[day * len(N.GRID) + slot, stock], {day: number}, {stock: number}, limit); set before the workers start


def with_news(m, name):
    """The method m without its signals against the news."""
    news, di, ni, limit = VETO[name]
    plain = m.decide

    def decide(b, sym=None):
        side = plain(b, sym)
        j = SLOT.get((b["end"].hour, b["end"].minute))
        if side and j is not None and b["day"] in di and news[di[b["day"]] * len(N.GRID) + j, ni[sym]] * (1 if side == "long" else -1) < -limit:
            return None
        return side
    m.decide = decide
    return m


def play(job):
    """One quarter: every list variant x every method -> [[(daily returns, trades), ...], ...]. Bars only for the days a stock is on one of the lists."""
    from research_smallday import D
    lo, hi, variants, keys = job                    # a variant: {day: stocks}, or (that, the name of a VETO)
    variants = [v if isinstance(v, tuple) else (v, None) for v in variants]
    first, last = (lo - timedelta(days=35)).isoformat(), hi.isoformat()
    ser = {5: {}, 15: {}}
    for s in [*P.UNIVERSE, "SPY"]:
        on = {d for a, _ in variants for d, v in a.items() if s in v or s == "SPY"}
        rows = [dict(zip("tohlcv", r)) for r in D["rows5"].get(s, []) if first <= r[0][:10] <= last]
        for tf in ser if on else ():
            ser[tf][s] = [b for b in S.add_indicators(S.to_bars(rows if tf == 5 else S.resample(rows, tf), tf)) if b["day"] in on]
    out = []
    for allowed, veto in variants:
        out.append([])
        for key in keys:
            v = S.LIVE_VARIANTS.get(key, {})
            m = S.make(key, ser[v.get("tf", 5)]["SPY"], **v.get("cfg", {}))
            m.allowed = allowed
            m.p.costs = S.Costs(slippage_bps=2.0, half_spread_bps=1.0)
            if veto:
                with_news(m, veto)
            r = S.simulate({s: b for s, b in ser[v.get("tf", 5)].items() if s != "SPY" and b}, m, 100_000.0, days=(lo, hi))
            eq = [100_000.0] + [x[1] for x in r["curve"]]
            out[-1].append(({d: b / a - 1 for (d, _), a, b in zip(r["curve"], eq, eq[1:])},
                            [(t["sym"], t["side"], t["t0"], t["pnl"] / (t["qty"] * t["entry"])) for t in r["trades"]]))
    return out


def figures(r, days):
    r = np.asarray(r)
    f = lambda m: f"{(np.prod(1 + r[m]) - 1)*100:+.2f}% (Sharpe {r[m].mean() / r[m].std() * 252 ** 0.5 if r[m].std() else 0:+.2f})"
    old = np.array([d < SPLIT for d in days])
    return f"to Aug 20 {f(old)} | since {f(~old)}"


def simulate(days, variants, keys):
    """[(daily returns, trades)] of every variant x method, the months in parallel."""
    months = {}
    for d in days:
        months.setdefault((d.year, d.month), []).append(d)
    jobs = [(q[0], q[-1], [({d: a[d] for d in q}, v) for a, v in variants], keys) for q in months.values()]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        got = ex.map(play, jobs, chunksize=1)
    return [({d: x for q in got for d, x in q[v][k][0].items()}, [t for q in got for t in q[v][k][1]]) for v in range(len(variants)) for k in range(len(keys))]


def part_filter(D, weighed, names):
    """The adopted rule inside the engine, and how much it depends on details."""
    days, keys, t0 = [d for d in D["sess"] if d >= START], ["bbmr", "gapgo", "st", "v3", "ema"], time.time()
    moments, di, ni = [N.at(d, *hm) for d in days for hm in N.GRID], {d: i for i, d in enumerate(days)}, {s: i for i, s in enumerate(names)}
    for name, late, h, limit in (("rule", 0, 4, 0.3), ("10 minutes late", 480, 4, 0.3), ("30 minutes late", 1680, 4, 0.3), ("limit 0.2", 0, 4, 0.2), ("limit 0.4", 0, 4, 0.4), ("half-life 2 h", 0, 2, 0.3), ("half-life 8 h", 0, 8, 0.3)):
        w = {s: [(x[0] + late, *x[1:]) for x in v] for s, v in weighed.items()}
        VETO[name] = (N.relative(*N.News(w, names).table(moments, h), len(N.GRID))[0], di, ni, limit)
    print(f"news tables ready | {time.time()-t0:.0f}s", flush=True)
    base = lists_of(D, {"names": names, "pre": np.zeros((len(days), len(names)))}, days, 0.0)
    rnd = random.Random(11)
    drops = [set(rnd.sample(names, len(names) // 5)) for _ in range(DROPS)]
    variants = [(base, None)] + [(base, n) for n in VETO]
    for x in drops:
        less = {d: v - x for d, v in base.items()}
        variants += [(less, None), (less, "rule")]
    res, old = simulate(days, variants, keys), np.array([d < SPLIT for d in days])
    daily = lambda i: np.array([np.mean([p[0].get(d.isoformat(), 0.0) for p in res[5 * i:5 * i + 5]]) for d in days])
    now, gains = daily(0), {}
    print(f"F as now           | {figures(now, days)} | {sum(len(p[1]) for p in res[:5])} trades | {len(res)} simulations, {time.time()-t0:.0f}s", flush=True)
    for i, name in enumerate(VETO, 1):
        r = daily(i)
        gains[name] = g = r - now
        print(f"F {name:16s} | {figures(r, days)} | {sum(len(p[1]) for p in res[5*i:5*i+5])} trades | gain bps a day {parts(days, g)}, t {t_of(g):+.2f}", flush=True)
    for what, pick in [(k, lambda t, j, k=k: keys[j] == k) for k in keys] + [(s, lambda t, j, s=s: t[1] == s) for s in ("long", "short")]:
        q = [[(datetime.fromisoformat(t[2]).astimezone(S.ET).date(), t[3]) for j, p in enumerate(res[5 * i:5 * i + 5]) for t in p[1] if pick(t, j)] for i in (0, 1)]
        print(f"F {what:6s} per trade after costs: as now {parts([x[0] for x in q[0]], [x[1] for x in q[0]])} || with the rule {parts([x[0] for x in q[1]], [x[1] for x in q[1]])}", flush=True)
    a = len(VETO) + 1
    left = [(daily(a + 2 * k + 1) - daily(a + 2 * k)) for k in range(len(drops))]
    share, both = np.mean([g.mean() > 0 for g in left]), np.mean([g[old].mean() > 0 and g[~old].mean() > 0 for g in left])
    ok = all(gains[n][m].mean() > 0 for n in ("rule", "10 minutes late") for m in (old, ~old)) and share >= 0.75
    print(f"F without a random fifth of the stocks: better in {share:.0%} of {len(left)} runs, in both periods in {both:.0%}; gain bps a day from {min(g.mean() for g in left)*1e4:+.2f} to {max(g.mean() for g in left)*1e4:+.2f}", flush=True)
    r = now + gains["rule"]
    print(f"VERDICT rule: {'goes into the bot' if ok else 'does not go into the bot'} | bot worth switching on (positive after costs in both periods): "
          f"{'yes' if np.prod(1 + r[old]) > 1 and np.prod(1 + r[~old]) > 1 else 'no'}", flush=True)


def part_live():
    """The live factor (news.refresh, just loaded from Finnhub) against the study's own numbers at the same moments."""
    N.refresh()
    print("LIVE " + json.dumps(N.read_run("news")), flush=True)
    live, study = N.rows_of(N.cached()), items()
    days = [date.fromisoformat(d["date"]) for d in A.trade("GET", f"/v2/calendar?start=2026-10-01&end={END}")]
    a, b = [], []
    for d in days[-3:]:
        for hm in ((9, 45), (11, 0), (12, 30)):
            now, before = N.at(d, *hm), [x for x in days if x < d]
            x, y = (N.values([r for r in rows if r[1] + N.DELAY <= now], before, now) for rows in (live, study))
            a += x.values()
            b += y.values()
            print(f"LIVE {d} {hm[0]}:{hm[1]:02d} largest difference {max(abs(x[s] - y[s]) for s in x):.3f}", flush=True)
    a, b = np.array(a), np.array(b)
    veto = [((v < -N.LIMIT) * 1 - (v > N.LIMIT)) for v in (a, b)]
    print(f"LIVE against the study: {len(a)} values, correlation {np.corrcoef(a, b)[0, 1]:.4f}, average difference {np.abs(a - b).mean():.4f}, the same decision in {np.mean(veto[0] == veto[1]):.1%}", flush=True)


def part_ls(D, flow):
    days, keys = [d for d in D["sess"] if d >= START], ["bbmr", "gapgo", "st", "v3", "ema"]
    t0, pre = time.time(), {}
    for h in HALF_LIFE:
        pre[h] = N.relative(*flow.table([N.at(d, 9, 25) for d in days], h), 1)[0]
    variants = {"as now": lists_of(D, {"names": flow.names, "pre": pre[24]}, days, 0.0)}
    for h in HALF_LIFE:
        for W in (0.5, 1.0, 2.0):
            variants[f"news {h} h x {W}"] = lists_of(D, {"names": flow.names, "pre": pre[h]}, days, W)
    res = simulate(days, [(a, None) for a in variants.values()], keys)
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
    print(f"PICK L: {pick} (best to Aug 20) | improvement to Aug 20 {g[old].mean()*1e4:+.2f}, since {g[~old].mean()*1e4:+.2f} bps a day, t {t_of(g):+.2f} | "
          f"{'ADOPT' if g[old].mean() > 0 and g[~old].mean() > 0 and t_of(g) >= 2 else 'no pass'}", flush=True)
    # S: the trades of today's list
    T = [(k, *t) for k, p in zip(keys, res[:5]) for t in p[1]]
    best, xs = [], []
    for h in HALF_LIFE:
        news, _ = N.relative(*flow.table([N.at(d, *hm) for d in days for hm in N.GRID], h), len(N.GRID))
        di, ni, x, y, dd, kk = {d: i for i, d in enumerate(days)}, {s: i for i, s in enumerate(flow.names)}, [], [], [], []
        for k, s, side, t, ret in T:
            e = datetime.fromisoformat(t).astimezone(S.ET)
            j = SLOT.get((e.hour, e.minute))
            if j is None or e.date() not in di:
                continue
            x.append(news[di[e.date()] * len(N.GRID) + j, ni[s]] * (1 if side == "long" else -1))
            y.append(ret)
            dd.append(e.date())
            kk.append(k)
        x, y, o = np.array(x), np.array(y), np.array([d < SPLIT for d in dd])
        xs.append(x)
        print(f"S half-life {h:2d} h, all {len(y):,} trades after costs: {parts(dd, y)}", flush=True)
        for name, m in (("with the news (> +0.3)", x > 0.3), ("neutral", np.abs(x) <= 0.3), ("against the news (< -0.3)", x < -0.3)):
            print(f"S half-life {h:2d} h, {name:26s}: {parts([d for d, q in zip(dd, m) if q], y[m])}", flush=True)
        for name, w in (("size x (1 + 0.5 x news)", 1 + 0.5 * x), ("size x (1 + 1 x news)", 1 + x), ("no trade against the news", (x >= -0.3) * 1.0)):
            gain = w * y - y * 1.0
            f = lambda m: (w[m] * y[m]).sum() / w[m].sum() * 1e4 - y[m].mean() * 1e4
            t = t_of(np.array([sum(v) for v in _group(dd, gain)]))
            best.append((f(o), f(~o), t, f"{h} h, {name}"))
            print(f"S half-life {h:2d} h, {name:26s}: per dollar traded {f(o):+.1f} (to Aug 20), {f(~o):+.1f} (since) bps better, t {t:+.2f} | result {(w[o]*y[o]).sum()/w[o].sum()*1e4:+.1f} / {(w[~o]*y[~o]).sum()/w[~o].sum()*1e4:+.1f}", flush=True)
        for k in keys:
            q = np.array([z == k for z in kk])
            c = [np.corrcoef(x[q & m], y[q & m])[0, 1] if (q & m).sum() > 20 and x[q & m].std() > 0 else float("nan") for m in (o, ~o)]
            print(f"S half-life {h:2d} h, {k:5s}: {int(q.sum())} trades, result {y[q].mean()*1e4:+.1f} bps, correlation of news and result {c[0]:+.3f} (to Aug 20), {c[1]:+.3f} (since)", flush=True)
    a = max(best)

    def rules(X):
        """[(gain per dollar to Aug 20, since, all)] of the nine rules for news values X[half-life, trade]"""
        W = [w for x in X for w in (1 + 0.5 * x, 1 + x, (x >= -0.3) * 1.0)]
        g = lambda w, m: (w[m] * y[m]).sum() / w[m].sum() - y[m].mean()
        return [(g(w, o), g(w, ~o), g(w, o | ~o)) for w in W]
    real = max(rules(xs))
    rng, month, X = np.random.default_rng(1), np.array([d.year * 12 + d.month for d in dd]), np.array(xs)
    groups, as_good = [np.flatnonzero(month == m) for m in np.unique(month)], 0
    for _ in range(2000):
        i = np.arange(len(y))
        for q in groups:
            i[q] = rng.permutation(q)
        z = max(rules(X[:, i]))
        as_good += z[0] > 0 and z[1] > 0 and z[2] >= real[2]
    chance = as_good / 2000
    print(f"CHANCE S: shuffled news does as well in {chance:.1%} of 2,000 tries (best rule: {real[0]*1e4:+.1f} to Aug 20, {real[1]*1e4:+.1f} since, {real[2]*1e4:+.1f} bps per dollar in all)", flush=True)
    print(f"PICK S: {a[3]} (best to Aug 20) | better by {a[0]:+.1f}, since {a[1]:+.1f} bps per dollar, t {a[2]:+.2f}, chance {chance:.1%} | "
          f"{'ADOPT' if a[0] > 0 and a[1] > 0 and a[2] >= 2 and chance <= 0.05 else 'no pass'}", flush=True)


def _group(days, x):
    g = {}
    for d, v in zip(days, x):
        g.setdefault(d, []).append(v)
    return list(g.values())


def describe(rows, weighed):
    hours = Counter(datetime.fromtimestamp(r[1], S.ET).hour for r in rows)
    v = [x for w in weighed.values() for x in w]
    c, use = Counter(x[3] for x in v), [x for x in v if x[1] > 0]
    print(f"{len(rows):,} items {datetime.fromtimestamp(rows[0][1], S.ET):%b %d %Y} -> {datetime.fromtimestamp(rows[-1][1], S.ET):%b %d %Y} | released 10-16 ET {sum(hours[h] for h in range(10, 16))/len(rows):.0%} | "
          f"name the company {len(v):,}: {dict(c)} | average weight {np.mean([x[1] for x in use]):.2f} | tone good {np.mean([x[2] > .5 for x in use]):.0%}, bad {np.mean([x[2] < -.5 for x in use]):.0%}", flush=True)
    n = sorted(((sum(x[1] > 0 for x in w), s) for s, w in weighed.items()), reverse=True)
    print("usable items per stock: " + ", ".join(f"{s} {k}" for k, s in n), flush=True)
    use = [r for r in rows if N.kind(r[4], r[2]) == "news"]
    for r in random.Random(5).sample(use, min(len(use), 24)):                              # a small sample, to judge the reading
        print(f"SAMPLE tone {N.tone_of(r[2], r[5])[0]:+.2f} (model {r[5]:+.2f}) | {r[4]} | {r[2][:100]}", flush=True)


def main():
    t0 = time.time()
    if "--fetch" in sys.argv:
        return collect()
    if "--live" in sys.argv:
        return part_live()
    rows = items()
    weighed = N.weigh(rows, P.UNIVERSE)
    describe(rows, weighed)
    D = load(t0)
    names = [s for s in P.UNIVERSE if s in D["rows5"]]
    if "--filter" in sys.argv:
        return part_filter(D, weighed, names)
    flow = N.News(weighed, names)
    part_e(weighed, D)
    moments = [N.at(d, int(t[:2]), 0) for d in D["sess"] for t in TIMES]
    tables = {h: N.relative(*flow.table(moments, h), len(TIMES)) for h in HALF_LIFE}
    base = lists_of(D, {"names": names, "pre": np.zeros((len(D["sess"]), len(names)))}, D["sess"], 0.0)
    part_m(samples(D, tables, names), base)
    print(f"events and model done | {time.time()-t0:.0f}s", flush=True)
    part_ls(D, flow)
    print(f"done in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
