"""research.yml mode crypto: which coins to hold, chosen by KPIs, with holds from one day to open-ended (long-only spot).

Why: 0 of 792 rules on 5/10-minute bars survived the fees (row 41), so this study trades less and ranks better.
Declared before the run:
  * hourly Alpaca bars since 2021, cut into days that start at 00:00 UTC (other start hours only as a robustness check);
  * decisions at the day boundary from completed days, fills at the next hourly open, stops checked on the day's low;
  * every side pays the 0.25% taker fee plus the coin's own measured half-spread; one slot = equity / N; cash earns nothing;
  * TRAIN = Apr 2021 - Dec 2024 chooses everything; 2025 and 2026 are only reported and can only veto;
  * chosen rule = highest min(Sharpe Apr 2021-2022, Sharpe 2023-24) with at least 40 trades in TRAIN;
  * veto: 2025-26 together must be positive after costs, also without the best coin; ranking must beat random picks.
Result (run 51554473082): the overall choice (top 5 by volume, weekly) failed the veto; the best breakout rule passed it.

Mode crypto_refine, declared before its run: one change at a time to that breakout rule (BASE). A change is adopted only if
it lifts min(Sharpe Apr 2021-2022, 2023-24) by more than 0.05 and leaves the 2025-26 total no worse than 3 points below BASE
(for a stop: train criterion no worse than 0.05 below, because a stop is protection, not profit). The neighbour table only
shows how fragile BASE is; nothing is chosen from it.
"""
from __future__ import annotations

import itertools
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np

import alpaca_api as A
from crypto_signals import KPIS, MAKER, STABLE, TAKER, build, days_of, lag, rolling, rule, scores

START = "2021-01-01"
GONE = ["ALGO/USD", "MATIC/USD", "MKR/USD", "NEAR/USD", "TRX/USD", "WBTC/USD", "ATOM/USD", "EOS/USD", "XLM/USD", "COMP/USD"]   # once listed?
T_LO, T_MID, T_HI, V_HI = date(2021, 4, 1), date(2023, 1, 1), date(2025, 1, 1), date(2026, 1, 1)


BASE = {"kind": "breakout", "n": 20, "score": "fitted", "N": 3, "gate": "BTC>100d", "hold": 7, "stop": 0.0}
CACHE = "crypto_hours.npz"                              # kept between runs by actions/cache; the full download takes long


def load():
    """(symbols, hourly array [coin, hour, ohlcv] with gaps as NaN, half-spreads, first hour as epoch)"""
    assets = A.trade("GET", "/v2/assets", status="active", asset_class="crypto")
    live = sorted(a["symbol"] for a in assets if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in STABLE)
    half = {}
    for _ in range(4):
        for s, q in A.crypto_quotes(live).items():
            if q.get("ap") and q.get("bp"):
                half.setdefault(s, []).append((q["ap"] - q["bp"]) / (q["ap"] + q["bp"]))
        time.sleep(3)
    t0 = int(datetime.fromisoformat(START).replace(tzinfo=timezone.utc).timestamp())
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    n = (int(now.timestamp()) - t0) // 3600
    old = {}
    if os.path.exists(CACHE):
        with np.load(CACHE) as z:
            old = {str(s): z["X"][i] for i, s in enumerate(z["syms"])}

    def fetch(s):
        """What is saved, continued from the last known price. A refused request stops the run: a coin left out would change every rank."""
        x = np.full((n, 5), np.nan)
        if s in old:
            k = min(n, len(old[s]))
            x[:k] = old[s][:k]
        seen = np.flatnonzero(~np.isnan(x[:, 3]))
        start = datetime.fromtimestamp(t0, timezone.utc) + timedelta(hours=max(0, int(seen[-1]) - 48) if len(seen) else 0)
        for r in A.crypto_bars([s], "1Hour", start.strftime("%Y-%m-%dT%H:%M:%SZ"), now.strftime("%Y-%m-%dT%H:%M:%SZ"), long=True).get(s) or []:
            i = (int(datetime.fromisoformat(r["t"].replace("Z", "+00:00")).timestamp()) - t0) // 3600
            if 0 <= i < n:
                x[i] = r["o"], r["h"], r["l"], r["c"], r.get("v") or 0
        return x
    syms = live + [s for s in GONE if s not in live]
    with ThreadPoolExecutor(6) as ex:
        X = np.stack(list(ex.map(fetch, syms)))
    np.savez_compressed(CACHE, X=X.astype(np.float64), syms=np.array(syms))
    keep = [i for i in range(len(syms)) if (~np.isnan(X[i, :, 3])).sum() > 60 * 24]
    print("no longer listed but with history:", [syms[i] for i in keep if syms[i] in GONE and syms[i] not in live])
    typical = float(np.median([np.median(v) for v in half.values()]))
    hs = np.array([max(0.0002, float(np.median(half[syms[i]]))) if syms[i] in half else typical for i in keep])
    return [syms[i] for i in keep], X[keep], hs, t0


def ics(P, o, days, lo, hi, fwd):
    """{kpi: (mean rank IC, t)} against the return from the next open over `fwd` days, on non-overlapping dates."""
    res = {}
    with np.errstate(all="ignore"):
        f = np.full(o.shape, np.nan)
        f[:, :-fwd - 1] = o[:, 1 + fwd:] / o[:, 1:-fwd] - 1
    ts = [t for t in range(0, len(days) - fwd - 1, fwd) if lo <= days[t] < hi]
    for k, p in P.items():
        v = []
        for t in ts:
            i = np.flatnonzero(np.isfinite(p[:, t]) & np.isfinite(f[:, t]))
            if len(i) >= 6:
                a, b = np.argsort(np.argsort(p[i, t])), np.argsort(np.argsort(f[i, t]))
                if a.std() and b.std():
                    v.append(np.corrcoef(a, b)[0, 1])
        v = np.array(v)
        res[k] = (float(v.mean()), float(v.mean() / v.std() * math.sqrt(len(v)))) if len(v) > 5 else (math.nan, math.nan)
    return res


def simulate(bars, cost, want, N, stop, max_hold, lo, drop=(), renew=False, fills=None, size=None):
    """Daily equity and trades. want(t, held) -> (coins to keep, coins to buy in order) from data up to day t-1.
    renew: a coin that breaks out again on its last day is kept for another `max_hold` days instead of sold and rebought.
    fills: ([coin, day] price paid / open, price received / open) including fees; default = open with taker fee and spread.
    size: [coin, day] share of a slot to buy (1 = full)."""
    o, h, l, c, _ = bars
    D = o.shape[1]
    cash, eq, held, trades = 1.0, np.ones(D), {}, []
    last = np.zeros(len(o))
    prev = 1.0
    pays, gets = fills or (np.repeat(1 / (1 - cost[:, None]), D, 1), np.repeat(1 - cost[:, None], D, 1))

    def close(i, px, t, why):
        nonlocal cash
        p = held.pop(i)
        got = p["u"] * px * (gets[i, t] if why == "rule" else 1 - cost[i])
        cash += got
        trades.append((t, i, got / p["paid"] - 1, got - p["paid"], t - p["t"], why))
    for t in range(lo, D):
        for i in [i for i in held if not np.isfinite(o[i, t])]:         # delisted or a gap: out at the last price seen
            close(i, last[i], t, "gap")
        keep, buy = want(t, set(held))
        for i in [i for i in held if i not in keep or (max_hold and t - held[i]["due"] >= max_hold)]:
            if renew and i in keep and i in buy:
                held[i]["due"] = t
            else:
                close(i, o[i, t], t, "rule")
        for i in buy:
            if len(held) >= N or cash < prev / N * 0.5:
                break
            if i in held or i in drop or not np.isfinite(o[i, t]):
                continue
            paid = min(prev / N, cash) * (size[i, t - 1] if size is not None else 1)
            held[i] = {"u": paid / (o[i, t] * pays[i, t]), "paid": paid, "t": t, "due": t, "stop": o[i, t] * (1 - stop) if stop else 0.0}
            cash -= paid
        for i in [i for i, p in held.items() if l[i, t] <= p["stop"]]:
            close(i, min(o[i, t], held[i]["stop"]), t, "stop")
        for i in held:
            last[i] = c[i, t]
        prev = eq[t] = cash + sum(p["u"] * c[i, t] for i, p in held.items())
    return eq, trades


def met(eq, a, b):
    """(total, Sharpe, worst drop) from the close of day a-1 to the close of day b-1"""
    x = eq[max(a - 1, 0):b]
    r = x[1:] / x[:-1] - 1
    return float(x[-1] / x[0] - 1), float(r.mean() / r.std() * math.sqrt(365)) if r.std() else 0.0, float((x / np.maximum.accumulate(x) - 1).min())


def variants():
    for sc, N, k, ev, g, st in itertools.product(["mom7", "mom30", "mom90", "smooth", "high", "trend", "resid", "liquid", "prior", "fitted"], (3, 5), (1, 2), (1, 3, 7),
                                                 ("none", "BTC>50d", "coin>20d", "coin>20d+BTC>50d", "BTC>100d"), (0.15, 0.0)):
        yield {"kind": "rank", "score": sc, "N": N, "keep": N * k, "every": ev, "gate": g, "stop": st, "hold": 0}
    for n, sc, N, g, hold, st in itertools.product((5, 10, 20, 40), ("liquid", "fitted"), (3, 5), ("none", "BTC>50d", "coin>20d+BTC>50d", "BTC>100d"), (1, 3, 7, 0), (0.15, 0.0)):
        yield {"kind": "breakout", "n": n, "score": sc, "N": N, "gate": g, "hold": hold, "stop": st}


def run(v, bars, F, S, cost, lo, drop=(), **kw):
    return simulate(bars, cost, rule(v, F, S, lo), v["N"], v["stop"], v["hold"], lo, drop, **kw)


def name(v):
    a = f"top {v['N']} by {v['score']}, keep {v['keep']}, every {v['every']}d" if v["kind"] == "rank" else f"{v['n']}d breakout, {v['N']} slots by {v['score']}, hold {v['hold'] or 'open'}"
    return f"{a} | {v['gate']} | stop {v['stop']:.0%}"


def patient(X, hs):
    """Fills of a resting order that waits one hour at the better side of the price gap, then trades at the market.
    It only counts as filled when the price goes a full gap beyond it (Alpaca's own book is thin)."""
    D = X.shape[1] // 24
    Y = X[:, :D * 24].reshape(len(X), D, 24, 5)
    o, h = hs[:, None], Y[:, :, 0]
    with np.errstate(all="ignore"):
        nxt = np.where(np.isfinite(Y[:, :, 1, 0]), Y[:, :, 1, 0], h[..., 3]) / h[..., 0]
        buy = np.where(h[..., 2] < h[..., 0] * (1 - 2 * o), (1 - o) / (1 - MAKER), nxt * (1 + o) / (1 - TAKER))
        sell = np.where(h[..., 1] > h[..., 0] * (1 + 2 * o), (1 + o) * (1 - MAKER), nxt * (1 - o) * (1 - TAKER))
    late = ~np.isfinite(h[..., 0])                                     # no price in the first hour: plain market order later
    buy[late], sell[late] = np.broadcast_to((1 + o) / (1 - TAKER), buy.shape)[late], np.broadcast_to((1 - o) * (1 - TAKER), sell.shape)[late]
    return buy, sell


def refine():
    syms, X, hs, t0 = load()
    cost, d0 = TAKER + hs, datetime.fromtimestamp(t0, timezone.utc).date()
    bars = days_of(X, 0)
    days = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F = build(bars, syms)
    a, m, b, e = (next(i for i, x in enumerate(days) if x >= d) for d in (T_LO, T_MID, T_HI, V_HI))
    z = len(days)
    S = scores(F, {k: round(x, 4) for k, (x, t) in ics(F["P"], bars[0], days, T_LO, T_HI, 7).items() if abs(t) >= 1})
    with np.errstate(all="ignore"):
        c = bars[3]
        vol = rolling(c / lag(c, 1) - 1, 30, np.std) * math.sqrt(365)
        size = np.nan_to_num(np.clip(0.60 / vol, 0.2, 1), nan=0.5)
    show = lambda x: f"{x[0]*100:+7.1f}% S{x[1]:+5.2f} DD{x[2]*100:6.1f}%"

    def line(label, v=None, **kw):
        eq, tr = run({**BASE, **(v or {})}, bars, F, S, cost, a, **kw)
        crit, late = min(met(eq, a, m)[1], met(eq, m, b)[1]), met(eq, b, z)
        print(f"{label:46s} crit {crit:+.2f} | train {show(met(eq, a, b))} | 2025 {show(met(eq, b, e))} | 2026 {show(met(eq, e, z))} | 2025-26 {late[0]*100:+6.1f}% | "
              f"{len(tr)} trades, worst {min(x[2] for x in tr)*100:.0f}%", flush=True)
        return crit, late[0]
    c0, l0 = line("BASE")
    fills, on = patient(X, hs), {}
    for label, v, kw, prot in (("renew when it breaks out again", {}, {"renew": True}, False), ("orders wait an hour at the better price", {}, {"fills": fills}, False),
                               ("smaller slots for wild coins", {}, {"size": size}, False), ("stop 15%", {"stop": 0.15}, {}, True), ("stop 25%", {"stop": 0.25}, {}, True), ("stop 35%", {"stop": 0.35}, {}, True)):
        c1, l1 = line("CHANGE " + label, v, **kw)
        ok = l1 >= l0 - 0.03 and (c1 >= c0 - 0.05 if prot else c1 > c0 + 0.05)
        print(f"   -> {'ADOPT' if ok else 'keep BASE'} ({c1-c0:+.2f} train criterion, {(l1-l0)*100:+.1f} points in 2025-26)")
        if ok and not (prot and any(p for *_, p in on.values())):      # the tightest stop that passes
            on[label] = (v, kw, prot)
    v, kw = {}, {}
    for x, y, _ in on.values():
        v, kw = {**v, **x}, {**kw, **y}
    line("ALL ADOPTED: " + (", ".join(on) or "none"), v, **kw)
    line("  the same with market orders", v, **{k: x for k, x in kw.items() if k != "fills"})
    eq, tr = run({**BASE, **v}, bars, F, S, cost, a, **kw)
    by = {}
    for t, i, _, g, _, _ in tr:
        if t >= b:
            by[i] = by.get(i, 0) + g
    best = sorted(by, key=lambda i: -by[i])
    for k in (1, 2):
        line(f"  without {' '.join(syms[i].split('/')[0] for i in best[:k])}", v, drop=tuple(best[:k]), **kw)
    for y in range(2021, 2027):
        i, j = max(a, next(k for k, d in enumerate(days) if d.year == y)), next((k for k, d in enumerate(days) if d.year > y), z)
        print(f"  {y}: {show(met(eq, i, j))}")
    print("NEIGHBOURS (one setting moved, same changes)")
    for x in ({"n": 10}, {"n": 40}, {"hold": 3}, {"hold": 0}, {"N": 5}, {"gate": "BTC>50d"}, {"gate": "coin>20d+BTC>50d"}, {"gate": "none"}, {"score": "calm"}, {"score": "liquid"}, {"score": "high"},
              {"score": "nolotto"}, {"score": "prior"}):
        line("  " + ", ".join(f"{k}={y}" for k, y in x.items()), {**v, **x}, **kw)
    now = {k: round(float(p[F['btc'], -1]), 3) for k, p in F["ma"].items()}
    print("Bitcoin above its averages today:", now, "| breakouts at the last close:", [syms[i] for i in np.flatnonzero(F["B"][BASE["n"]][:, -1])])


def main():
    t1 = time.time()
    syms, X, hs, t0 = load()
    cost = TAKER + hs
    d0 = datetime.fromtimestamp(t0, timezone.utc).date()
    print(f"{len(syms)} coins | {time.time()-t1:.0f}s | round-trip cost %: " + " ".join(f"{s.split('/')[0]} {200*c:.2f}" for s, c in zip(syms, cost)), flush=True)

    def setup(off, w=None):
        bars = days_of(X, off)
        days = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
        F = build(bars, syms)
        ix = lambda d: next((i for i, x in enumerate(days) if x >= d), len(days))
        if w is None:
            ic = ics(F["P"], bars[0], days, T_LO, T_HI, 7)
            w = {k: round(m, 4) for k, (m, t) in ic.items() if abs(t) >= 1}
        return bars, days, F, scores(F, w), w, [ix(d) for d in (T_LO, T_MID, T_HI, V_HI)] + [len(days)]
    bars, days, F, S, w, cut = setup(0)
    a, m, b, e, z = cut
    print("coins with prices on 1 Apr 2021 / 1 Jan 2023 / 1 Jan 2025 / 1 Jan 2026 / now:", [int(np.isfinite(bars[3][:, min(i, z - 1)]).sum()) for i in cut])
    for fwd in (1, 3, 7):
        T, V, O = (ics(F["P"], bars[0], days, x, y, fwd) for x, y in ((T_LO, T_HI), (T_HI, V_HI), (V_HI, date(2099, 1, 1))))
        for k in KPIS:
            print(f"IC {fwd}d {k:8s} train {T[k][0]:+.3f} (t {T[k][1]:+.1f}) | 2025 {V[k][0]:+.3f} (t {V[k][1]:+.1f}) | 2026 {O[k][0]:+.3f} (t {O[k][1]:+.1f})  {KPIS[k]}")
    print("fitted weights (train, 7-day IC, |t| >= 1):", w, flush=True)
    show = lambda x: f"{x[0]*100:+7.1f}% S{x[1]:+5.2f} DD{x[2]*100:6.1f}%"
    btc = F["btc"]

    def bench(label, wt, N, st=0.0):
        eq, tr = simulate(bars, cost, wt, N, st, 0, a)
        print(f"BENCH {label:28s} train {show(met(eq, a, b))} | 2025 {show(met(eq, b, e))} | 2026 {show(met(eq, e, z))} | {len(tr)} trades")
        return eq
    bench("hold Bitcoin", lambda t, h: ({btc}, [btc]), 1)
    for n in (20, 50, 100, 200):
        bench(f"Bitcoin above {n}-day avg", lambda t, h, n=n: (({btc}, [btc]) if F["ma"][n][btc, t - 1] else (set(), [])), 1)
    rows = []
    for v in variants():
        eq, tr = run(v, bars, F, S, cost, a)
        k = sum(x[0] < b for x in tr)
        r = {"v": v, "t1": met(eq, a, m), "t2": met(eq, m, b), "train": met(eq, a, b), "y25": met(eq, b, e), "y26": met(eq, e, z), "late": met(eq, b, z), "n": k, "n2": len(tr) - k,
             "days": float(np.mean([x[4] for x in tr])) if tr else 0}
        r["crit"] = min(r["t1"][1], r["t2"][1]) if k >= 40 else -99
        rows.append(r)
    print(f"{len(rows)} variants | {time.time()-t1:.0f}s", flush=True)
    ok = [r for r in rows if r["n"] >= 40]
    p = lambda f: sum(f(r) for r in ok)
    print(f"SUMMARY {len(ok)} with 40+ train trades: positive train {p(lambda r: r['train'][0]>0)}, 2025 {p(lambda r: r['y25'][0]>0)}, 2026 {p(lambda r: r['y26'][0]>0)}, "
          f"2025-26 {p(lambda r: r['late'][0]>0)}, train and both later years {p(lambda r: r['train'][0]>0 and r['y25'][0]>0 and r['y26'][0]>0)}")
    line = lambda r: (f"{name(r['v']):74s} {r['days']:4.0f}d/trade | train {show(r['train'])} ({r['n']}) [{r['t1'][1]:+.2f} {r['t2'][1]:+.2f}] | "
                      f"2025 {show(r['y25'])} | 2026 {show(r['y26'])} ({r['n2']})")
    rank = sorted(ok, key=lambda r: -r["crit"])
    for r in rank[:25]:
        print("TOP", line(r))
    med = lambda q, k, j: float(np.median([r[k][j] for r in q])) if q else math.nan
    print(f"TOP50 median train {med(rank[:50],'train',0):+.1%} | 2025 {med(rank[:50],'y25',0):+.1%} | 2026 {med(rank[:50],'y26',0):+.1%} | 2025-26 positive {sum(r['late'][0]>0 for r in rank[:50])}/50")
    for key in ("kind", "score", "n", "N", "keep", "every", "gate", "hold", "stop"):
        for x in dict.fromkeys(r["v"].get(key) for r in ok):
            q = [r for r in ok if r["v"].get(key) == x]
            if x is not None:
                print(f"FACTOR {key}={x}: ({len(q)}) median Sharpe train {med(q,'train',1):+.2f} 2025 {med(q,'y25',1):+.2f} 2026 {med(q,'y26',1):+.2f} | median total train {med(q,'train',0):+.0%} 2025 {med(q,'y25',0):+.0%} 2026 {med(q,'y26',0):+.0%}")
    for kind in ("rank", "breakout"):                                  # the pick overall is the better of the two
        c = next(r for r in rank if r["v"]["kind"] == kind)
        v = c["v"]
        print(f"CHOSEN {kind}{' (OVERALL)' if c is rank[0] else ''}", line(c))
        eq, tr = run(v, bars, F, S, cost, a)
        for y in range(2021, 2027):
            i, j = max(a, next(k for k, d in enumerate(days) if d.year == y)), next((k for k, d in enumerate(days) if d.year > y), z)
            print(f"  {y}: {show(met(eq, i, j))}")
        by = {}
        for t, i, _, g, _, _ in tr:
            if t >= b:
                by[i] = by.get(i, 0) + g
        print("  2025-26 by coin:", " ".join(f"{syms[i].split('/')[0]} {x/eq[b-1]*100:+.1f}%" for i, x in sorted(by.items(), key=lambda q: -q[1])))
        R = lambda lab, q: print(f"  {lab:32s} train {show(met(q, a, b))} | 2025 {show(met(q, b, e))} | 2026 {show(met(q, e, z))}")
        for k in (1, 2):
            top = tuple(i for i, _ in sorted(by.items(), key=lambda q: -q[1])[:k])
            R(f"without best {k} ({' '.join(syms[i].split('/')[0] for i in top)})", run(v, bars, F, S, cost, a, top)[0])
        R("maker fee both sides, no spread", run(v, bars, F, S, np.full(len(syms), MAKER), a)[0])
        R("costs x1.5", run(v, bars, F, S, cost * 1.5, a)[0])
        for off in (6, 12, 18):
            b2, _, F2, S2, _, c2 = setup(off, w)
            q = run(v, b2, F2, S2, cost, c2[0])[0]
            print(f"  day starts {off:02d}:00 UTC{'':15s} train {show(met(q, c2[0], c2[2]))} | 2025 {show(met(q, c2[2], c2[3]))} | 2026 {show(met(q, c2[3], c2[4]))}")
        rng, L = np.random.default_rng(1), []
        for _ in range(60):
            S3 = {**S, v["score"]: np.where(np.isfinite(S[v["score"]]), rng.random((len(syms), 1)) if v["kind"] == "rank" else rng.random(S[v["score"]].shape), np.nan)}
            q = run(v, bars, F, S3, cost, a)[0]
            L.append((met(q, a, b)[1], met(q, b, z)[1], met(q, b, z)[0]))
        L = np.array(L)
        me = (met(eq, a, b)[1], met(eq, b, z)[1])
        print(f"  random picks, same gate: Sharpe train median {np.median(L[:,0]):+.2f} (rule beats {np.mean(L[:,0]<me[0]):.0%}) | 2025-26 median {np.median(L[:,1]):+.2f}, total {np.median(L[:,2]):+.1%} (rule beats {np.mean(L[:,1]<me[1]):.0%})", flush=True)
    print(f"done in {time.time()-t1:.0f}s")


def live_ranking():
    """research.yml mode crypto_live: the bot's ranking of today next to the one of the test, on real prices with the same weights."""
    import crypto_trader as T
    syms, X, hs, epoch = load()
    for i, s in enumerate(syms):                         # two copies of the history can be compared line by line
        c = X[i, :, 3]
        k = np.flatnonzero(~np.isnan(c))
        print(f"HISTORY {s:10s} {len(k):6d} hours from {datetime.fromtimestamp(epoch + int(k[0]) * 3600, timezone.utc):%Y-%m-%d}, longest gap {np.diff(k).max()} h, sum {np.nansum(c):.6g}, "
              f"volume {np.nansum(X[i, :, 4]):.6g}, gap between buying and selling price {200 * hs[i]:.2f}%")
    F, day = build(days_of(X, 0), syms), datetime.fromtimestamp(epoch, timezone.utc).date() + timedelta(days=X.shape[1] // 24 - 1)
    now = datetime.now(timezone.utc)
    pairs = sorted(a["symbol"] for a in A.trade("GET", "/v2/assets", status="active", asset_class="crypto")
                   if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in STABLE)
    keep, buy, G, S, _ = T.plan(*T.load_hours(pairs, now), pairs, {})
    live, test = S["fitted"][:, -1], scores(F, T.WEIGHTS)["fitted"][:, -1]
    k2, b2 = rule(T.RULE, F, scores(F, T.WEIGHTS), T_LO.toordinal() - (day.toordinal() - X.shape[1] // 24 + 1))(X.shape[1] // 24, set())
    for s in [s for s in syms if s not in pairs]:
        seen = np.flatnonzero(~np.isnan(X[syms.index(s), :, 3]))
        print(f"no longer tradable: {s} last price {datetime.fromtimestamp(epoch + int(seen[-1]) * 3600, timezone.utc):%Y-%m-%d}, score in the test {test[syms.index(s)]:.4f}")
    place = lambda v, names: [names[i] for i in np.argsort(-np.nan_to_num(v, nan=-9)) if np.isfinite(v[i])]
    a, b = place(live, pairs), place(test, syms)
    print(f"LIVE COINS after {day}: {len(a)} live, {len(b)} in the test | same place: {sum(x == y for x, y in zip(a, b))} | only live {sorted(set(a) - set(b))} | only test {sorted(set(b) - set(a))} | "
          f"to buy live {buy}, test {[syms[i] for i in b2]}")
    for n, s in enumerate(a, 1):
        i, j = pairs.index(s), syms.index(s) if s in syms else None
        print(f"{n:3d} {s:10s} live {live[i]:+.4f} test " + (f"{test[j]:+.4f} place {b.index(s) + 1 if s in b else 0:3d} | " + " ".join(f"{k} {G['P'][k][i, -1]:.2f}/{F['P'][k][j, -1]:.2f}" for k in T.WEIGHTS) if j is not None else "-"))


if __name__ == "__main__":
    {"refine": refine, "live": live_ranking}.get("".join(sys.argv[1:]), main)()
