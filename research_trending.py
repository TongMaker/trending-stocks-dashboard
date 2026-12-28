"""research.yml mode daily_trending: can trending stocks earn a clear margin after all costs when they are held for days or weeks, with everything chosen from
past data only and then traded in the next month? (user, Dec 28 2026: "select all strategies until the backtest of window data to predict the next month
can really make considerable margin based on all costs"). The 5-minute versions are done: 40+ setups, every window loses after costs (PROGRESS rows 20-62).

Trying rules until one looks good always works on past data and says nothing about the next month. So the search itself is part of the test: every month only
the months before it may choose, and the same search is repeated on random rankings to show what searching alone finds. Declared before the first run:

  Stocks     the 50 or 150 most traded US stocks of each day, delisted ones included (not today's list of 40, which already knows who became big)
  Library    20 rankings x 2 stock lists x 10 or 20 positions x fast or slow exchange x full / half / no new money while SPY is under its 200-day average
             = 480 setups; decided after the close, bought at the next open, 0.05% cost a side (measured on the live bot: 0.015%)
  Search     every month from 2020 on: the 5 setups with the best Sharpe ratio over the last 36 months (at least 12), one per ranking, equal money
  Learned    KPI: rank correlations of the 18 price signals with the next 21 sessions over the last 36 months are the weights; TREES: boosted trees on the
             same data. Trained every month, 10 positions kept while in the top 30, half money under the 200-day average
  Pass       one of these three passes if over 2020-26, after costs, it (1) earns at least 10% a year and more than SPY, (2) has a higher Sharpe ratio than SPY,
             (3) has a gain beyond its SPY share with t >= 2.4 (three candidates, so stricter than 2), (4) keeps (2) in 75% of 20 draws without a random fifth
             of the stocks, (5) still earns more than SPY at three times the cost and (6) has a higher gain and Sharpe ratio than each of five searches in
             libraries of random rankings (added after a rehearsal on made-up prices, before the first real run: there even random choices passed 1 to 5).
             Other windows and sizes are shown for information only."""
from __future__ import annotations

import sys
import time
from datetime import date
from multiprocessing import get_context

import numpy as np

import research_daily as R
from research_allhistory import met
from research_window import se

COST, FIRST, DRAWS, WINDOW, TOP = 5e-4, date(2020, 1, 1), 20, 36, 5
G = {}


def signals(P):
    """{name: sessions x stocks}, higher = bought first; known at the close of the session."""
    C, V, sg, atr = P["C"], P["V"], P["sig"], P["atr"]
    r = np.where(np.isfinite(P["cc"]), P["cc"], np.nan)
    sd = lambda n: np.sqrt(np.maximum(R.roll(r * r, n) - R.roll(r, n) ** 2, 1e-8))
    s50, s200 = R.roll(C, 50, 50), R.roll(C, 200, 200)
    r252 = R.back(C, 252)
    up = np.where(np.isfinite(r), np.maximum(r, 0), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        rsi2 = R.roll(up, 2, 2) / R.roll(np.abs(r), 2, 2)
        rising = (C > s200) & (sg["r126"] > 0)
        jump = np.where(V >= 2 * R.roll(R.lag(V), 20, 10), r / atr, 0.0)
        s = {"r5": sg["r5"], "r20": sg["r20"], "r60": sg["r60"], "r126": sg["r126"], "momx": sg["momx"], "r252x": (1 + r252) / (1 + sg["r20"]) - 1,
             "high": sg["high"], "surge": np.where(sg["r5"] > 0, sg["surge"], np.nan), "calm": -atr, "mom60/risk": sg["r60"] / sd(60), "mom126/risk": sg["r126"] / sd(126),
             "steady": R.roll(np.where(np.isfinite(r), r > 0, np.nan).astype(float), 60), "speeding up": sg["r20"] - sg["r60"] / 3,
             "night": sg["on60"], "nightday": sg["tug60"], "jump": R.rollmax(np.nan_to_num(jump), 10), "dip in trend": np.where(rising, -sg["r5"], np.nan),
             "rsi2 dip": np.where(rising, -rsi2, np.nan)}
    return s, (C > s50).astype(float) + (s50 > s200)


def library(P, sig, trend, lists):
    """{(signal, list): columns best first per session}; the last two are mixes, as the dashboard's swing and position scores."""
    pct = {}
    for u, ok in lists.items():
        p = {k: R.pct_rank(np.where(ok, x, np.nan)) for k, x in sig.items()}
        f = lambda *ks: np.nanmean(np.stack([np.where(np.isfinite(p[k]), p[k], 50.0) for k in ks]), axis=0)
        t = R.pct_rank(np.where(ok, trend, np.nan))
        p["swing mix"] = np.where(ok, (f("r20") + f("mom60/risk") + np.nan_to_num(t, nan=50.0)) / 3, np.nan)
        p["position mix"] = np.where(ok, (f("momx") + f("r252x") + f("calm") + np.nan_to_num(t, nan=50.0)) / 4, np.nan)
        pct[u] = p
    return {(k, u): R.picks(x, lists[u] & np.isfinite(x), 80) for u, p in pct.items() for k, x in p.items()}, pct


SHAPES = [(n, k * n, w) for n in (10, 20) for k in (1.5, 4) for w in (1.0, 0.5, 0.0)]      # positions, kept while in the top ..., money under the 200-day average


def _books(job):
    """Daily returns of one ranking in every shape."""
    key, cost, drop = job
    return [R.book(G["P"], G["rk"][key], n=n, keep=int(k), stop=0, weak=w, cost=cost, drop=drop)[G["lo"]] for n, k, w in SHAPES]


def grid(pool, keys, cost=COST, drop=None):
    """(names of the setups, days x setups)."""
    res = pool.map(_books, [(k, cost, drop) for k in keys], chunksize=1)
    return [(k, s) for k in keys for s in SHAPES], np.array([r for x in res for r in x]).T


def search(X, names, starts, window=WINDOW, top=TOP, cost=COST):
    """Every month the best setups of the months before, one per ranking -> (daily returns from the first test month on, [(row, chosen setups)])."""
    out, log, old = np.zeros(len(X)), [], {}
    for a, b in zip(starts, starts[1:] + [len(X)]):
        w = X[max(0, a - 21 * window) if window else 0:a]
        s = w.mean(0) / np.maximum(w.std(0), 1e-9)
        pick, seen = [], set()
        for j in np.argsort(-s, kind="stable"):
            if names[j][0][0] not in seen:
                pick.append(j)
                seen.add(names[j][0][0])
            if len(pick) == top:
                break
        out[a:b] = X[a:b][:, pick].mean(1)
        new = {j: 1 / len(pick) for j in pick}
        out[a] -= cost * sum(abs(new.get(j, 0) - old.get(j, 0)) for j in {*new, *old})      # leaving a setup sells its stocks, joining one buys them
        old = new
        log.append((a, pick))
    return out[starts[0]:], log


def learned(P, pct, ok, dts, starts0, how, window=WINDOW):
    """Scores of a ranking that is trained again every month on what the last `window` months showed."""
    H, C = 21, P["C"]
    keys = [k for k in pct if "mix" not in k]
    X = np.stack([np.where(np.isfinite(pct[k]), pct[k], 50.0) for k in keys], axis=2) / 100 - 0.5
    fwd = np.full_like(C, np.nan)
    fwd[:-H] = C[H:] / C[:-H] - 1
    y = R.pct_rank(np.where(ok, fwd, np.nan)) / 100 - 0.5
    S = np.full(C.shape, np.nan)
    if how == "KPI":
        ic = np.array([[R.rank_corr(np.where(ok[i], X[i, :, k], np.nan), y[i]) for k in range(len(keys))] for i in range(len(C))])
    for a, b in zip(starts0, starts0[1:] + [len(C) + 1]):                                    # decided on the evening of row a-1 (the last session of a month)
        rows = np.arange(max(0, a - 1 - H + 1 - 21 * window), a - H)                         # outcomes complete by then
        rows = rows[np.isfinite(y[rows]).sum(1) >= 20]
        z = slice(a - 1, b - 1)
        if how == "KPI":
            v = ic[rows]
            m, t = np.nanmean(v, 0), np.nanmean(v, 0) / np.nanstd(v, 0) * np.sqrt(len(rows) / H)
            S[z] = X[z] @ np.where(np.abs(t) >= 1, m, 0.0)
        else:
            from sklearn.ensemble import HistGradientBoostingRegressor
            q = rows[::5]
            m = np.isfinite(y[q])
            f = HistGradientBoostingRegressor(max_iter=80, learning_rate=0.05, max_depth=3, min_samples_leaf=300, random_state=0).fit(X[q][m], y[q][m])
            g = ok[z]
            S[z] = np.where(g, 0.0, np.nan)
            S[z][g] = f.predict(X[z][g])
    return np.where(ok, S, np.nan)


def line(r, dts):
    """Gain per calendar year and over all of it."""
    m, n = met(r), len(r) / 252
    yr = " ".join(f"{y % 100}:{(np.prod(1 + r[np.array([d.year == y for d in dts])]) - 1) * 100:+.0f}" for y in range(dts[0].year, dts[-1].year + 1))
    return f"{m['total']*100:+6.0f}% = {((1 + m['total']) ** (1 / n) - 1) * 100:+5.1f}% a year, S {m['sharpe']:+.2f}, DD {m['dd']*100:.0f}% | {yr}"


def beyond(r, spy, months):
    """Gain a year beyond the part that SPY explains, and its t value (monthly, resampled in blocks of 6)."""
    ids = np.unique(months)
    a, b = (np.array([np.log1p(x[months == m]).sum() for m in ids]) for x in (r, spy))
    beta = np.cov(a, b)[0, 1] / b.var(ddof=1)
    e = a - beta * b
    return e.mean() * 12, e.mean() / se(e), beta


def study():
    t0 = time.time()
    P = R.panel(R.load())
    days, C = P["days"], P["C"]
    dts = [date.fromordinal(int(d)) for d in days]
    dv = np.where(P["group"]["active"], P["dv"], -np.inf)
    place = (-dv).argsort(1, kind="stable").argsort(1, kind="stable")
    lists = {50: P["group"]["active"] & (place < 50), 150: P["group"]["active"]}
    sig, trend = signals(P)
    rk, pct = library(P, sig, trend, lists)
    keys = list(rk)
    lo = days >= R.IS0
    dl = [d for d, z in zip(dts, lo) if z]
    starts = [i for i in range(1, len(dl)) if dl[i] >= FIRST and dl[i].month != dl[i - 1].month]
    shift = int(np.argmax(lo))
    G.update(P=P, lo=lo)
    test = dl[starts[0]:]
    months = np.array([d.year * 12 + d.month for d in test])
    rng = np.random.default_rng(0)
    fake = []                                            # five libraries of random rankings: half the stocks' places are fixed, half drawn again every month
    mon = np.array([d.year * 12 + d.month for d in dts])
    for b in range(5):
        for s in range(20):
            x = rng.random(C.shape[1])[None, :] + (rng.random((mon.max() - mon.min() + 1, C.shape[1]))[mon - mon.min()] if s % 2 else 0)
            for u, ok in lists.items():
                rk[(f"random {b}.{s}", u)] = R.picks(np.where(ok, np.broadcast_to(x, C.shape), np.nan), ok, 80)
                fake.append((f"random {b}.{s}", u))
    for how in ("KPI", "TREES"):
        rk[(how, 150)] = R.picks(s := learned(P, pct[150], lists[150], dts, [a + shift for a in starts], how), lists[150] & np.isfinite(s), 80)
    G["rk"] = rk
    print(f"{C.shape[1]} stocks, most traded 150 of a day: {len(np.flatnonzero(lists[150][lo].any(0)))} names, {int(P['dead'][lists[150][lo].any(0)].sum())} of them delisted | "
          f"{len(keys) * len(SHAPES)} setups, test {test[0]} - {test[-1]} | {time.time()-t0:.0f}s", flush=True)
    ret = lambda x: np.r_[0.0, x[1:] / x[:-1] - 1][lo][starts[0]:]
    spy = ret(P["bench"]["SPY"][1])
    print("YARDSTICK SPY            " + line(spy, test))
    print("YARDSTICK QQQ            " + line(ret(P["bench"]["QQQ"][1]), test))
    fwd = np.vstack([P["cc"][1:], np.full((1, C.shape[1]), np.nan)])
    for u, ok in lists.items():
        r = np.r_[0.0, np.nan_to_num(np.nanmean(np.where(ok, fwd, np.nan), axis=1))[:-1]][lo][starts[0]:]
        print(f"YARDSTICK all {u:3d} equally  {line(r, test)} (no costs)")
    LEARN = (10, 30, 0.5)
    one = lambda how, **kw: R.book(P, rk[(how, 150)], n=LEARN[0], keep=LEARN[1], stop=0, weak=LEARN[2], **{"cost": COST, **kw})[lo][starts[0]:]
    with get_context("fork").Pool(4) as pool:
        names, X = grid(pool, keys)
        print(f"library ready | {time.time()-t0:.0f}s", flush=True)
        half = np.array([d.year <= 2022 for d in test])
        T = X[starts[0]:]
        better = [np.array([met(T[m, j])["sharpe"] for j in range(T.shape[1])]) > met(spy[m])["sharpe"] for m in (half, ~half)]
        print(f"LIBRARY better Sharpe than SPY: 2020-22 {better[0].mean():.0%}, 2023-26 {better[1].mean():.0%}, both {(better[0] & better[1]).mean():.0%} of {len(names)} setups")
        sh = np.array([met(T[:, j])["sharpe"] for j in range(T.shape[1])])
        for j in np.argsort(-sh)[:8]:
            print(f"HINDSIGHT (not tradable, chosen after the fact) {names[j]}: {line(T[:, j], test)}")
        by = {}
        for (k, s), x in zip(names, sh):
            by.setdefault(k[0], []).append(x)
        print("LIBRARY mean Sharpe by ranking: " + ", ".join(f"{k} {np.mean(v):.2f}" for k, v in sorted(by.items(), key=lambda kv: -np.mean(kv[1]))))
        cand = {}
        for w in (6, 12, 24, 36, 60, 0):
            for top in (1, 5, 10):
                r, log = search(X, names, starts, w, top)
                a, t, beta = beyond(r, spy, months)
                main = (w, top) == (WINDOW, TOP)
                print(f"{'MAIN  ' if main else '      '} SEARCH window {w or 'all':>3} months, best {top:2d}: {line(r, test)} | beyond SPY {a*100:+.1f}% a year (t {t:+.1f}), moves {beta:.2f} for 1", flush=True)
                if main:
                    cand["SEARCH"], chosen = r, log
        for how in ("KPI", "TREES"):
            cand[how] = one(how)
            a, t, beta = beyond(cand[how], spy, months)
            print(f"MAIN   {how:6s}: {line(cand[how], test)} | beyond SPY {a*100:+.1f}% a year (t {t:+.1f}), moves {beta:.2f} for 1")
        luck = []
        for b in range(5):
            n2, X2 = grid(pool, [k for k in fake if k[0].startswith(f"random {b}.")])
            luck.append(met(x := search(X2, n2, starts)[0]))
            print(f"RANDOM library {b}, same search: {line(x, test)}", flush=True)
        r3 = {"SEARCH": search(grid(pool, keys, 3 * COST)[1], names, starts, cost=3 * COST)[0], **{h: one(h, cost=3 * COST) for h in ("KPI", "TREES")}}
        ahead = {k: 0 for k in cand}
        for d in range(DRAWS):
            out = np.flatnonzero(rng.random(C.shape[1]) < 0.2).tolist()
            got = {"SEARCH": search(grid(pool, keys, drop=out)[1], names, starts)[0], **{h: one(h, drop=out) for h in ("KPI", "TREES")}}
            for k, r in got.items():
                ahead[k] += met(r)["sharpe"] > met(spy)["sharpe"]
        print(f"draws done | {time.time()-t0:.0f}s", flush=True)
    s, years = met(spy), len(spy) / 252
    for k, r in cand.items():
        m, (a, t, beta) = met(r), beyond(r, spy, months)
        yearly = (1 + m["total"]) ** (1 / years) - 1
        checks = {"10% a year and more than SPY": yearly >= 0.10 and m["total"] > s["total"], "Sharpe above SPY": m["sharpe"] > s["sharpe"], "beyond SPY t >= 2.4": t >= 2.4,
                  f"without a fifth of the stocks {ahead[k]}/{DRAWS}": ahead[k] >= 0.75 * DRAWS, f"three times the cost {met(r3[k])['total']*100:+.0f}%": met(r3[k])["total"] > s["total"],
                  "better than random choices": all(m["total"] > x["total"] and m["sharpe"] > x["sharpe"] for x in luck)}
        print(f"VERDICT {k:6s} {'PASS' if all(checks.values()) else 'no pass'} | " + " | ".join(f"{n}: {'yes' if v else 'no'}" for n, v in checks.items()))
    use = {}
    for _, p in chosen:
        for j in p:
            use[names[j][0][0]] = use.get(names[j][0][0], 0) + 1
    print("CHOSEN rankings, months in use: " + ", ".join(f"{k} {v}" for k, v in sorted(use.items(), key=lambda kv: -kv[1])))
    print("CHOSEN for the last month: " + "; ".join(str(names[j]) for j in chosen[-1][1]))
    for h in ("KPI", "TREES"):
        print(f"TODAY {h}: " + " ".join(str(P["syms"][j]) for j in rk[(h, 150)][-1][:10] if j >= 0))
    print(f"done in {time.time()-t0:.0f}s")


def inside():
    """mode daily_trending_inside: how well each signal, and the trained rankings, ordered the 150 most traded stocks (rank correlation with the next 21 sessions)."""
    P = R.panel(R.load())
    dts, ok = [date.fromordinal(int(d)) for d in P["days"]], P["group"]["active"]
    sig, _ = signals(P)
    pct = {k: R.pct_rank(np.where(ok, x, np.nan)) for k, x in sig.items()}
    C, fwd = P["C"], np.full_like(P["C"], np.nan)
    fwd[:-21] = C[21:] / C[:-21] - 1
    y, yr = np.where(ok, fwd, np.nan), np.array([d.year for d in dts])
    lo = int(np.argmax(P["days"] >= R.IS0))
    starts = [i for i in range(lo + 1, len(dts)) if dts[i] >= FIRST and dts[i].month != dts[i - 1].month]
    for k, x in {**{h: learned(P, pct, ok, dts, starts, h) for h in ("KPI", "TREES")}, **pct}.items():
        ic = np.array([R.rank_corr(x[i], y[i]) for i in range(len(dts))])
        m = np.array([np.nanmean(ic[np.array([d.year == a and d.month == b for d in dts])]) for a in range(2020, 2027) for b in range(1, 13) if (a, b) < (2026, 12)])
        print(f"IC {k:13s} {np.nanmean(m):+.3f} (t {np.nanmean(m) / se(m[np.isfinite(m)]):+.1f}) | " + " ".join(f"{q % 100}:{np.nanmean(ic[yr == q]):+.2f}" for q in range(2019, 2027)), flush=True)


if __name__ == "__main__":
    inside() if "--inside" in sys.argv else study()
