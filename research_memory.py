"""research.yml mode intraday_memory: how much recent data should a 5-minute algorithm learn from, and does learning make it pay?

Declared before the run (Dec 24 2026); both 5-minute bots are paused, and nothing here switches them on by itself.
Data: every session Jan 2024 - Dec 22 2026, 5-minute bars, the 8 small-company lists of research_smallday.py plus the trending top 10, lists made
from data up to the previous close, costs per side = 2 bps + the half-spread measured on each list's own names.

A. Learning WHICH method works. All methods (default and tuned) on every list = the setups. Every 5 sessions the 3 setups with the best Sharpe ratio
   over the last N sessions are traded for the next 5, equally weighted. N = 10, 20, 40, 60, 120, 250, all. (Also 1 and 10 setups, and monthly.)
B. Learning WHAT moves next. At 10:00, 11:00, 12:00, 13:00 and 14:00 ET a ridge regression on 10 facts known at that minute (gap, move since the
   open, last 30 minutes, distance from the average price, place in the day's range, volume, yesterday, 5 days, usual range, range used) predicts
   which names of the lists do best until the close; trained every day on the last N sessions; buys the 3 best, sells at the close.
Choice and pass rule, for small companies and trending stocks separately: the memory N is picked on 2025 alone (A: best Sharpe of the 3-setup book,
   B: best rank correlation). It passes if that N then makes money after costs in 2026 AND 2025-26 together has t >= 2. Reported next to it: the
   average setup or name, results at the costs measured live (6.1 bps small, 1.3 bps trending), and how fast old data loses its use."""
from __future__ import annotations

import base64
import gzip
import json
import multiprocessing as mp
import statistics as stt
import time
from bisect import bisect_left
from datetime import datetime, timezone

import numpy as np

import research_smallday as SD
import strategy as S

MEMORY = [10, 20, 40, 60, 120, 250, 9999]
TIMES = {"10:00": 6, "11:00": 18, "12:00": 30, "13:00": 42, "14:00": 54}          # -> index of the 5-minute bar that starts then
FACTS = ["gap", "move", "last30", "vwap", "place", "volume", "ret1", "ret5", "range", "used"]
LIVE_COST = {"small": 6.1, "trending": 1.3}                                           # bps per side, measured by the journal on Dec 22-23
RIDGE = 1000.0                                                                       # pulls the weights to zero as if 1,000 more names had shown nothing


def trending(sess, top, daily):
    """The trending bot's list: the 10 best day picks at the previous close."""
    import picks as P
    import swing as W
    raw = SD.many(sorted(set(P.UNIVERSE) | {"SPY"}), "1Day", "2022-06-01T00:00:00Z", "2026-12-23T00:00:00Z", "sip")
    D = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    lists = P.allowed_by_day(P.prepare(D, P.UNIVERSE), sorted(b["d"] for b in D["SPY"]), "day", 10)
    top["trending"] = {d: sorted(lists.get(d, ())) for d in sess}
    for s, v in D.items():
        daily.setdefault(s, [{k: b[k] for k in "dohlcv"} for b in v])


# ---------------------------------------------------------------- A: which method
def table(rules, cfgs):
    """(setups, net[setup, session], cost[setup, session], trades[setup])"""
    jobs = [(r, y, cfgs) for r in rules for y in SD.YEARS]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        res = ex.map(SD.task, jobs, chunksize=1)
    col = {d.isoformat(): i for i, d in enumerate(SD.D["sess"])}
    net, cost, n = (np.zeros((len(rules) * len(cfgs), len(col))) for _ in range(3))
    for j, (r, _, _) in enumerate(jobs):
        for k, part in enumerate(res[j]):
            i = rules.index(r) * len(cfgs) + k
            for d, x in part[0]:
                net[i, col[d]] = x
            for d, x in part[5].items():
                cost[i, col[d]] = x
            n[i, 0] += part[1]
    return [(r, *c[:2]) for r in rules for c in cfgs], net, cost, n[:, 0]


def sharpe(x, axis=-1):
    sd = x.std(axis=axis)
    return np.where(sd > 1e-9, x.mean(axis=axis) / np.where(sd > 1e-9, sd, 1) * 252 ** 0.5, 0.0)


def ranked(x):
    return np.argsort(np.argsort(x)).astype(float)


def follow(net, a, N, K, step):
    """Daily returns from session `a` on: every `step` sessions the K setups with the best Sharpe over the last N; and how well the past ranked the future."""
    out, ic = np.zeros(net.shape[1] - a), []
    for t in range(a, net.shape[1], step):
        past, nxt = net[:, max(0, t - N):t], net[:, t:t + step]
        ok = (past != 0).sum(1) >= min(5, N // 3)
        s = np.where(ok, sharpe(past), -np.inf)
        best = np.argsort(-s)[:K]
        best = best[np.isfinite(s[best])]
        if len(best):
            out[t - a:t - a + step] = nxt[best].mean(0)
        if ok.sum() > 10 and nxt.shape[1] == step:
            ic.append(np.corrcoef(ranked(s[ok]), ranked(nxt[ok].mean(1)))[0, 1])
    return out, np.array(ic)


def summary(r, days):
    y = {k: np.array([d.year == k for d in days]) for k in (2025, 2026)}
    t = r.mean() / (r.std(ddof=1) / len(r) ** 0.5) if r.std() > 0 else 0.0
    return {**{k: round(float(np.prod(1 + r[m]) - 1), 4) for k, m in y.items()}, "t": round(float(t), 2), "s25": round(float(sharpe(r[y[2025]])), 2)}


def part_a(name, setups, net, cost, a, days, half):
    keep = np.flatnonzero((net != 0).any(1))
    net, cost = net[keep], cost[keep]
    use = LIVE_COST[name] / (2 + np.array([half[setups[i][0]] for i in keep]))[:, None]
    cheap = net + cost * (1 - np.minimum(use, 1))                                        # the same trades at the costs measured live
    avg = lambda x: summary(x[:, a:].mean(0), days)
    print(f"A {name}: {len(keep)} setups | average setup {avg(net)} | at live costs {avg(cheap)} | without costs {avg(net + cost)} | positive after costs in both years "
          f"{int(((np.prod(1 + net[:, a:][:, [d.year == 2025 for d in days]], axis=1) > 1) & (np.prod(1 + net[:, a:][:, [d.year == 2026 for d in days]], axis=1) > 1)).sum())}", flush=True)
    rows = {}
    for N in MEMORY:
        for K, step in ((3, 5), (3, 1), (1, 5), (10, 5), (3, 21)):
            r, ic = follow(net, a, N, K, step)
            c, _ = follow(cheap, a, N, K, step)
            g, _ = follow(net + cost, a, N, K, step)
            rows[N, K, step] = (summary(r, days), r)
            print(f"A {name} memory {N if N < 9999 else 'all':>4} | {K:2d} setups, new choice every {step:2d} | after costs {summary(r, days)} | live costs {summary(c, days)} | no costs {summary(g, days)}"
                  + (f" | past ranks future {ic.mean():+.3f} +- {ic.std(ddof=1)/len(ic)**.5:.3f}" if K == 3 and step > 1 else ""), flush=True)
    N = max(MEMORY, key=lambda N: rows[N, 3, 5][0]["s25"])
    for M in MEMORY:                                                                     # Dec 27 2026: the window moved every session instead of every 5
        d = rows[M, 3, 1][1] - rows[M, 3, 5][1]
        print(f"DAILY A {name} memory {M if M < 9999 else 'all':>4}: new choice every session minus every 5: {d.mean()*1e4:+.2f} +- {d.std(ddof=1)/len(d)**.5*1e4:.2f} bps a day", flush=True)
    D = max(MEMORY, key=lambda N: rows[N, 3, 1][0]["s25"])
    x = rows[D, 3, 1][0]
    print(f"PICK A daily {name}: memory {D if D < 9999 else 'all'} (best in 2025) -> {x} | {'PASS' if x[2026] > 0 and x['t'] >= 2 else 'no pass'}", flush=True)
    x = rows[N, 3, 5][0]
    print(f"PICK A {name}: memory {N if N < 9999 else 'all'} (best in 2025) -> {x} | {'PASS' if x[2026] > 0 and x['t'] >= 2 else 'no pass'}", flush=True)
    age = []
    for lo, hi in ((0, 20), (20, 60), (60, 120), (120, 250)):                             # how useful are results of that age?
        ic = []
        for t in range(a, net.shape[1] - 19, 20):
            p = net[:, t - hi:t - lo]
            ok = (p != 0).sum(1) >= 5
            ic.append(np.corrcoef(ranked(sharpe(p[ok])), ranked(net[ok, t:t + 20].mean(1)))[0, 1])
        age.append(f"{lo}-{hi}: {np.mean(ic):+.3f} +- {np.std(ic, ddof=1)/len(ic)**.5:.3f}")
    print(f"AGE A {name}, results from so many sessions ago against the next 20: " + " | ".join(age), flush=True)


# ---------------------------------------------------------------- B: what moves next
def grids(names):
    """{symbol: {day: array[5, 78] of o, h, l, c, v}} for the 5-minute slots from 09:30 ET."""
    shift, out = {}, {}
    for s in names:
        g = out[s] = {}
        for t, *row in SD.D["rows5"].get(s, ()):
            d = t[:10]
            if d not in shift:
                x = datetime(int(d[:4]), int(d[5:7]), int(d[8:]), 17, tzinfo=timezone.utc)
                shift[d] = (x.date(), 570 - int(x.astimezone(S.ET).utcoffset().total_seconds() // 60))        # minute of the day (UTC) of 09:30 ET
            day, open_ = shift[d]
            k = (int(t[11:13]) * 60 + int(t[14:16]) - open_) // 5
            if 0 <= k < 78:
                if day not in g:
                    g[day] = np.full((5, 78), np.nan)
                g[day][:, k] = row
    return out


def lastof(x):
    ok = np.flatnonzero(np.isfinite(x))
    return x[ok[-1]] if len(ok) else np.nan


def facts(g, k, before, vol):
    """The 10 facts at the start of bar k, and the return from there to the close."""
    o, h, l, c, v = (x[:k] for x in g)
    first = o[:3][np.isfinite(o[:3])]
    p, later = lastof(c), g[0][k:k + 3][np.isfinite(g[0][k:k + 3])]
    if not len(first) or not np.isfinite(p) or not len(later):
        return None
    hi, lo, pc = np.nanmax(h), np.nanmin(l), before["c"]
    now = np.nansum(v)
    x = [first[0] / pc - 1, p / first[0] - 1, p / lastof(c[:k - 6]) - 1 if k > 6 else p / first[0] - 1, p / (np.nansum(c * v) / now) - 1 if now else 0.0,
         (p - lo) / (hi - lo) if hi > lo else 0.5, now / vol if vol else np.nan, before["ret1"], before["ret5"], before["range"], (hi - lo) / p / before["range"] if before["range"] else np.nan]
    return x, lastof(g[3][k:77]) / later[0] - 1


def samples(lists):
    """[(day, X[name, fact] as ranks -0.5..0.5, y raw return, number of the hour)]"""
    names = sorted({s for v in lists.values() for s in v})
    G, before = grids(names), {}
    for s in names:
        b = SD.D["daily"].get(s, [])
        for i in range(5, len(b)):
            r = [(max(x["h"], w["c"]) - min(x["l"], w["c"])) / x["c"] for w, x in zip(b[max(0, i - 11):i - 1], b[max(1, i - 10):i])]
            before[s, b[i]["d"]] = {"c": b[i - 1]["c"], "ret1": b[i - 1]["c"] / b[i - 2]["c"] - 1, "ret5": b[i - 1]["c"] / b[max(0, i - 6)]["c"] - 1, "range": sum(r) / len(r)}
    sums = {s: {d: np.nancumsum(g[4]) for d, g in v.items()} for s, v in G.items()}
    order, spy, out = {s: sorted(v) for s, v in sums.items()}, grids(["SPY"])["SPY"], []
    for d in SD.D["sess"]:
        if d not in spy or not np.isfinite(spy[d][3][70:]).any():                              # half days have no afternoon
            continue
        for ti, k in enumerate(TIMES.values()):
            X, y = [], []
            for s in lists[d]:
                if d not in G[s] or (s, d) not in before:
                    continue
                i = bisect_left(order[s], d)
                past = [sums[s][e][k - 1] for e in order[s][max(0, i - 10):i]]
                f = facts(G[s][d], k, before[s, d], sum(past) / len(past) if len(past) >= 3 else 0)
                if f and np.isfinite(f[1]) and abs(f[1]) < 0.6:
                    X.append(f[0])
                    y.append(f[1])
            if len(y) >= 6:
                X = np.array(X)
                R = np.zeros_like(X)
                for j in range(X.shape[1]):
                    ok = np.isfinite(X[:, j])
                    if ok.sum() > 1:
                        R[ok, j] = ranked(X[ok, j]) / (ok.sum() - 1) - 0.5
                out.append((d, R, np.array(y), ti))
    return out


def part_b(name, lists, half):
    P = samples(lists)
    days = sorted({p[0] for p in P})
    col, m = {d: i for i, d in enumerate(days)}, len(FACTS)
    XX, XY, n = np.zeros((len(days) + 1, m, m)), np.zeros((len(days) + 1, m)), np.zeros(len(days) + 1)
    for d, X, y, _ in P:                                                                      # sums per day: any memory is then a difference of two rows
        z = np.clip(y, -0.1, 0.1)
        z = z - z.mean()
        i = col[d] + 1
        XX[i] += X.T @ X
        XY[i] += X.T @ z
        n[i] += len(y)
    XX, XY = XX.cumsum(0), XY.cumsum(0)
    by = [[] for _ in days]
    for p in P:
        by[col[p[0]]].append(p)
    fit = lambda i, j: np.linalg.solve(XX[j] - XX[i] + RIDGE / 12 * np.eye(m), XY[j] - XY[i])        # sessions i..j-1
    a = next(i for i, d in enumerate(days) if d.year == 2025)
    side = (2 + half) / 1e4

    def test(weights):
        """weights(i) -> model for day i. Per day: rank correlation, return of the 3 best, of all names."""
        ic, best, every = [], [], []
        for i in range(a, len(days)):
            w = weights(i)
            q = [(np.corrcoef(ranked(X @ w), ranked(y))[0, 1], y[np.argsort(-(X @ w))[:3]].mean(), y.mean()) for _, X, y, _ in by[i]]
            ic.append(np.mean([x[0] for x in q]))
            best.append(np.mean([x[1] for x in q]))
            every.append(np.mean([x[2] for x in q]))
        return np.array(ic), np.array(best), np.array(every)
    D2 = days[a:]
    y25 = np.array([d.year == 2025 for d in D2])
    print(f"B {name}: {len(P):,} moments, {int(n.sum()):,} names, {len(days)} days, {np.mean([len(p[2]) for p in P]):.0f} names each | cost per trade (in and out) {2*side*1e4:.0f} bps", flush=True)
    rows = {}
    for N in MEMORY:
        ic, best, every = test(lambda i: fit(max(0, i - N), i))
        rows[N] = (ic, best)
        se = lambda x: x.std(ddof=1) / len(x) ** .5
        net = best - 2 * side
        print(f"B {name} memory {N if N < 9999 else 'all':>4} | rank correlation {ic.mean():+.4f} +- {se(ic):.4f} (2025 {ic[y25].mean():+.4f}, 2026 {ic[~y25].mean():+.4f}) | per trade before costs, bps: "
              f"3 best {best.mean()*1e4:+.1f} +- {se(best)*1e4:.1f}, all names {every.mean()*1e4:+.1f}, difference {(best-every).mean()*1e4:+.1f} +- {se(best-every)*1e4:.1f} | after costs {net.mean()*1e4:+.1f} "
              f"(2025 {net[y25].mean()*1e4:+.1f}, 2026 {net[~y25].mean()*1e4:+.1f}, t {net.mean()/se(net):+.2f}) | at live costs {(best.mean() - 2*LIVE_COST[name]/1e4)*1e4:+.1f}", flush=True)
    N = max(MEMORY, key=lambda N: rows[N][0][y25].mean())
    net = rows[N][1] - 2 * side
    t = net.mean() / (net.std(ddof=1) / len(net) ** .5)
    print(f"PICK B {name}: memory {N if N < 9999 else 'all'} (best in 2025) -> after costs 2026 {net[~y25].mean()*1e4:+.1f} bps a trade, 2025-26 t {t:+.2f} | {'PASS' if net[~y25].mean() > 0 and t >= 2 else 'no pass'}", flush=True)
    ages, res = (0, 60, 120, 250, 500), {}
    a0, a = a, next(i for i in range(a, len(days)) if i >= 560)                               # the same test days for every age
    for g in ages:
        res[g] = test(lambda i: fit(i - g - 60, i - g))[0]
    a = a0
    print(f"AGE B {name}, 60 sessions of training data that old: " + " | ".join(f"{g}: {res[g].mean():+.4f} (fresh minus this {(res[0]-res[g]).mean():+.4f} +- {(res[0]-res[g]).std(ddof=1)/len(res[g])**.5:.4f})" for g in ages), flush=True)
    w = fit(max(0, len(days) - 250), len(days))
    print(f"B {name} weights, last 250 sessions: " + ", ".join(f"{f} {x*1e4:+.0f}" for f, x in zip(FACTS, w)), flush=True)


def main():
    t0 = time.time()
    SD.load(t0, trending)
    half, top, sess = SD.HALF, SD.D["top"], SD.D["sess"]
    small = [r for r in top if r != "trending"]
    lists = {"small": {d: sorted({s for r in small for s in top[r][d]}) for d in sess}, "trending": top["trending"]}
    for name in lists:
        part_b(name, lists[name], stt.mean(half[r] for r in small) if name == "small" else half["trending"])
    print(f"model part done | {time.time()-t0:.0f}s", flush=True)
    cfgs = [(k, t, {}) for k in SD.METHODS for t in ("default", "improved") if t == "default" or S.IMPROVED.get(k) or S.LIVE_VARIANTS.get(k, {}).get("cfg")]
    a = next(i for i, d in enumerate(sess) if d.year == 2025)
    keep = {}
    for name, rules in (("trending", ["trending"]), ("small", small)):
        setups, net, cost, n = table(rules, cfgs)
        part_a(name, setups, net, cost, a, sess[a:], half)
        keep[name] = {"setups": setups, "trades": n.tolist(), "net": np.round(net, 5).tolist(), "cost": np.round(cost, 5).tolist()}
        print(f"methods of {name} done | {time.time()-t0:.0f}s", flush=True)
    blob = base64.b64encode(gzip.compress(json.dumps({"days": [d.isoformat() for d in sess], "half": half, **keep}).encode(), 9)).decode()
    for i in range(0, len(blob), 4000):
        print("FILE memory " + blob[i:i + 4000])
    print(f"done in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
