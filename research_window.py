"""research.yml modes daily_window / crypto_window (and `spy`, `options` on Yahoo data from any machine): from how much past data should each
bot learn, and how fast does old data lose its value? User's principle: the most recent data predicts best, very old data can mislead, and
fast trading needs a shorter memory than slow trading. Declared before the first run of this file (Dec 24 2026):

  Age test      weights trained on 12 months of data that are 0, 1, 2, 3 or 4 years old, all tested on the same months. Same amount of data,
                so any difference is the age alone.
  Memories      all history | last 12, 24, 36, 60 months (crypto 6, 12, 24, 36) | all history with half weight per 12, 24, 36, 60 months of age
                (crypto 6, 12, 24, 36) | blend = mean of the weights learned on the four windows and on all history (Pesaran & Pick 2011: safer
                than any single window when the moment of a change is unknown).
  Test          every month is ranked with weights learned only from outcomes that were complete before it. Measure: rank correlation (IC)
                between the score and the next 21 sessions (crypto: 7 days) over ALL names. A ten-stock portfolio is mostly luck; hundreds of
                names per day are not.
  Choice        1. the memory with the highest average IC over all test months; 2. every memory within one standard error of it (paired months,
                resampled in blocks of 6) counts as equally good; 3. among those the one that leans most on recent data (lowest average age);
                4. passed over if its book's median Sharpe in 40 draws without a random fifth of the names is > 0.10 below that of all history.
  Nested check  picking the memory anew every month by its record so far, to see what such a choice is worth on unseen months.
The live fixed weights are shown for comparison only: they were tuned inside these years."""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from multiprocessing import get_context

import numpy as np

from research_allhistory import fmt, met

G = {}


def memories(months, unit):
    """{name: function(age in rows) -> weight} for windows and half-lives of `months`; `unit` rows are one month."""
    m = {"all history": lambda a: np.ones(len(a))}
    m |= {f"last {k} months": (lambda a, k=k: (a < k * unit).astype(float)) for k in months}
    m |= {f"half weight per {k} months": (lambda a, k=k: 0.5 ** (a / (k * unit))) for k in months}
    return m


def se(d, block=6, n=4000):
    """Standard error of the mean of monthly values, resampled in blocks."""
    d = np.asarray(d, float)
    rng = np.random.default_rng(0)
    at = (rng.integers(0, len(d), (n, int(np.ceil(len(d) / block))))[:, :, None] + np.arange(block)) % len(d)
    return float(d[at].reshape(n, -1)[:, :len(d)].mean(1).std())


def by_month(ic, months, lo):
    """Mean of a daily series per test month (YYYY-MM), from month `lo` on; months without values are left out."""
    out = {}
    for v, m in zip(ic, months):
        if m >= lo and np.isfinite(v):
            out.setdefault(m, []).append(v)
    return {m: float(np.mean(v)) for m, v in out.items()}


def compare(title, IC, age, extra, draws):
    """Table of all memories and the declared choice. IC: {name: {month: mean IC}}, age: {name: mean age in months}, draws: {name: [Sharpe]}."""
    ms = sorted(set.intersection(*(set(v) for v in IC.values())))
    A = {k: np.array([v[m] for m in ms]) for k, v in IC.items()}
    own = [k for k in A if k in age]
    best = max(own, key=lambda k: A[k].mean())
    print(f"\n{title}: {len(ms)} test months {ms[0]} - {ms[-1]}")
    equal = []
    for k in A:
        d = A[best] - A[k]
        s = se(d) if k != best else 0.0
        if k in own and d.mean() <= s:
            equal.append(k)
        half = len(ms) // 2
        print(f"  {k:28s} IC {A[k].mean():+.4f} (t {A[k].mean()/se(A[k]):+.1f}) halves {A[k][:half].mean():+.4f} {A[k][half:].mean():+.4f} | behind best {d.mean():.4f} +- {s:.4f}"
              f" | age {age.get(k, float('nan')):5.1f} m | {extra[k]}" + (f" | draws S {np.median(draws[k]):+.2f}" if k in draws else "") + (" | equally good" if k in equal else ""))
    base = np.median(draws["all history"])
    order = sorted(equal, key=lambda k: age[k])
    pick = next((k for k in order if np.median(draws[k]) >= base - 0.10), "all history")
    print(f"CHOICE {title}: {pick} | best by IC: {best} | equally good, most recent first: {', '.join(order)}", flush=True)
    names, past = list(own), []
    for i in range(12, len(ms)):
        past.append(A[max(names, key=lambda k: A[k][:i].mean())][i])
    print(f"  nested choice (12 months of record first): IC {np.mean(past):+.4f} | all history on the same months {A['all history'][12:].mean():+.4f} | chosen {A[pick][12:].mean():+.4f}")
    return pick


# ---------------------------------------------------------------- small companies
def _small_draw(out):
    import research_daily as R
    P, rk = G["P"], G["rk"]
    return {k: met(R.book(P, q, drop=out)[G["lo"]])["sharpe"] for k, q in rk.items()}


def small():
    import research_daily as R
    import retrain as T
    import small_caps as SC
    t0 = time.time()
    M = T.Small()
    P, X, ics, days, H, dts = M.P, M.X, M.ics, M.days, T.H, M.dts
    month = [f"{d:%Y-%m}" for d in dts]
    ends = T.month_ends(dts)
    label = [None] * len(dts)                            # test month of a row: the month after the training that ranks it
    for e, nxt in zip(ends, ends[1:] + [len(dts)]):
        for i in range(e, nxt):
            label[i] = month[e + 1]
    unit = lambda w: w / w.sum() if w.sum() > 0 else None

    def fit(e, f, least=60):
        rows = np.arange(0, e - H + 1)
        if len(rows) < least:
            return None
        a = f(rows[-1] - rows)
        v, a = ics[rows], np.where(np.isfinite(ics[rows]), a[:, None], 0.0)
        if (a[:, 0] > 0).sum() < least:
            return None
        return unit(np.maximum(np.nansum(np.nan_to_num(v) * a, 0) / np.maximum(a.sum(0), 1e-9), 0))
    MEM = memories((12, 24, 36, 60), 21)
    WIN = ["all history"] + [f"last {k} months" for k in (12, 24, 36, 60)]

    def weights(e, name):
        if name != "blend":
            return fit(e, MEM[name])
        w = [x for x in (fit(e, MEM[k]) for k in WIN) if x is not None]
        return unit(np.mean(w, 0)) if w else None

    def walk(get):
        S = np.full(X.shape[:2], np.nan)
        for e, nxt in zip(ends, ends[1:] + [len(dts)]):
            w = get(e)
            if w is not None:
                S[e:nxt] = X[e:nxt] @ w
        return S
    y, ok = M.y, M.ok

    def daily_ic(S):
        out = np.full(len(S), np.nan)
        for i in np.flatnonzero(np.isfinite(S).any(1) & np.isfinite(y).any(1)):
            out[i] = M.corr(S[i], i)
        return out
    lab = np.array([x or "" for x in label])
    ic_m = lambda S: by_month(daily_ic(S), lab, "2019-01")
    # ---- age test
    print(f"{X.shape[1]} stocks, {dts[0]} - {dts[-1]} | {time.time()-t0:.0f}s")
    aged = {}
    for yrs in range(5):
        f = lambda a, k=yrs: ((a >= 252 * k) & (a < 252 * (k + 1))).astype(float)
        aged[yrs] = ic_m(walk(lambda e: fit(e, f, 200)))
    print("AGE small: 12 months of training data, by age (same test months as the fresh ones)")
    for k in range(5):
        ms = sorted(set(aged[0]) & set(aged[k]))
        a, b = (np.array([aged[q][m] for m in ms]) for q in (0, k))
        print(f"  {k} years old: IC {b.mean():+.4f} | fresh {a.mean():+.4f} | fresh minus old {(a-b).mean():+.4f} +- {se(a-b) if k else 0:.4f} | {len(ms)} months from {ms[0]}")
    mic = {}
    for i, m in enumerate(month):
        mic.setdefault(m, []).append(ics[i])
    ks = [m for m in sorted(mic) if np.isfinite(np.array(mic[m])).any()]
    V = np.array([np.nan_to_num(np.nanmean(np.array(mic[m]), 0)) for m in ks])
    print("  agreement of a month's KPI record with the record k months earlier (x1000): " + " | ".join(
        f"{a}-{b}: {1000*np.mean([V[t] @ V[t-k] for k in range(a, b+1) for t in range(k, len(V))]):+.1f}" for a, b in ((2, 4), (5, 7), (8, 12), (13, 24), (25, 36), (37, 60), (61, 84))))
    # ---- memories
    names = list(MEM) + ["blend"]
    fix = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in M.keys])
    S = {k: walk(lambda e, k=k: weights(e, k)) for k in names} | {"fixed (Dec 2026)": np.where(np.isfinite(walk(lambda e: fix / fix.sum())), X @ (fix / fix.sum()), np.nan)}
    IC = {k: ic_m(s) for k, s in S.items()}
    e = ends[-1]
    a = np.arange(e - H, -1, -1)
    ages = {k: float((f(a) * a).sum() / f(a).sum() / 21) for k, f in MEM.items()}
    ages["blend"] = float(np.mean([ages[k] for k in WIN]))
    lo = days >= R.IS0
    dl = [d for d, z in zip(dts, lo) if z]
    G.update(P=P, lo=lo, rk={k: R.picks(np.where(np.isfinite(s), s, -np.inf), ok, 90) for k, s in S.items()})
    periods = [(date(2019, 1, 2), date(2021, 12, 31)), (date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), dts[-1])]
    extra = {}
    for k, q in G["rk"].items():
        r, top = R.book(P, q)[lo], np.where(q[:, :30] >= 0, np.take_along_axis(np.where(ok, y, np.nan), np.maximum(q[:, :30], 0), 1), np.nan)
        with np.errstate(all="ignore"):
            t30 = (np.nanmean(top, 1) - np.nanmean(np.where(ok, y, np.nan), 1))[lo]
        extra[k] = f"top 30 {np.nanmean(t30)*100:+.2f}%/month | book " + " ".join(f"{met(r[np.array([a <= d <= b for d in dl])])['total']*100:+.0f}%" for a, b in periods) + f" = {fmt(met(r))}"
    rng = np.random.default_rng(0)
    outs = [np.flatnonzero(rng.random(X.shape[1]) < 0.2).tolist() for _ in range(40)]
    with get_context("fork").Pool(4) as pool:
        res = pool.map(_small_draw, outs, chunksize=2)
    draws = {k: [r[k] for r in res] for k in G["rk"]}
    pick = compare("small companies", IC, ages, extra, draws)
    print("weights trained up to today, largest = 3 (" + " ".join(M.keys) + ")")
    for k in names:
        w = weights(len(dts) - 1, k)
        print(f"  {k:28s} " + " ".join(f"{z*3/w.max():5.2f}" for z in w) + ("  <- chosen" if k == pick else ""))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- crypto
def _crypto_draw(out):
    import crypto_trader as T
    import research_crypto as Q
    r = {}
    for k, S in G["S"].items():
        eq = Q.run(T.RULE, G["bars"], G["F"], S, G["cost"], G["a"], out, renew=T.RULE["renew"])[0]
        r[k] = met((eq[1:] / eq[:-1] - 1)[G["first"]:], 365)["sharpe"]
    return r


def crypto():
    import crypto_trader as T
    import research_crypto as Q
    from crypto_signals import build, days_of, score, scores
    t0, H = time.time(), 7
    syms, H1, hs, epoch = Q.load()
    bars, d0 = days_of(H1, 0), datetime.fromtimestamp(epoch, timezone.utc).date()
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F, a0, cost, n = build(bars, syms), dts.index(Q.T_LO), Q.TAKER + hs, len(dts)
    P, o, keys = F["P"], bars[0], list(F["P"])
    fwd = np.full(o.shape, np.nan)
    fwd[:, :-H - 1] = o[:, 1 + H:] / o[:, 1:-H] - 1       # bought at the next open, sold H days later

    def corr(x, t):
        i = np.flatnonzero(np.isfinite(x[:, t]) & np.isfinite(fwd[:, t]))
        if len(i) < 6:
            return np.nan
        a, b = (z.argsort().argsort() for z in (x[i, t], fwd[i, t]))
        return np.corrcoef(a, b)[0, 1] if np.ptp(x[i, t]) > 0 else np.nan
    ics = np.array([[corr(P[k], t) for k in keys] for t in range(n)])
    starts = [i for i in range(a0, n) if dts[i].day == 1]

    def fit(e, f, least=60):
        """On the morning of day e: outcomes are complete up to day e-H-2. Every day counts, so the choice of weekday cannot matter."""
        rows = np.arange(a0, e - H - 1)
        if len(rows) < least:
            return None
        w = f(rows[-1] - rows)
        if (w > 0).sum() < least:
            return None
        v, w = ics[rows], np.where(np.isfinite(ics[rows]), w[:, None], 0.0)
        m = (np.nan_to_num(v) * w).sum(0) / np.maximum(w.sum(0), 1e-9)
        sd = np.sqrt((np.nan_to_num(v - m) ** 2 * w).sum(0) / np.maximum(w.sum(0), 1e-9))
        t = m / np.where(sd > 0, sd, np.inf) * np.sqrt(w.sum(0) ** 2 / np.maximum((w ** 2).sum(0), 1e-9) / H)
        return {k: float(x) for k, x, z in zip(keys, m, t) if abs(z) >= 1}
    MEM = memories((6, 12, 24, 36), 30.4)
    WIN = ["all history"] + [f"last {k} months" for k in (6, 12, 24, 36)]

    def weights(e, name):
        if name != "blend":
            return fit(e, MEM[name])
        w = [x for x in (fit(e, MEM[k]) for k in WIN) if x]
        return {k: float(np.mean([x.get(k, 0.0) for x in w])) for k in keys if any(k in x for x in w)} if w else None

    def walk(get):
        S = np.full(o.shape, np.nan)
        for e, nxt in zip(starts, starts[1:] + [n + 1]):
            w = get(e)
            if w:
                S[:, e - 1:nxt - 1] = score(P, w)[:, e - 1:nxt - 1]
        return S
    lab = np.array([f"{d + timedelta(days=1):%Y-%m}" for d in dts])
    ic_m = lambda S: by_month([corr(S, t) for t in range(n)], lab, "2022-01")
    print(f"{len(syms)} coins, {dts[a0]} - {dts[-1]} | {time.time()-t0:.0f}s")
    aged = {}
    for k in range(4):
        f = lambda a, k=k: ((a >= 365 * k) & (a < 365 * (k + 1))).astype(float)
        aged[k] = ic_m(walk(lambda e: fit(e, f, 300)))
    print("AGE crypto: 12 months of training data, by age (same test months as the fresh ones)")
    for k in range(4):
        ms = sorted(set(aged[0]) & set(aged[k]))
        a, b = (np.array([aged[q][m] for m in ms]) for q in (0, k))
        print(f"  {k} years old: IC {b.mean():+.4f} | fresh {a.mean():+.4f} | fresh minus old {(a-b).mean():+.4f} +- {se(a-b) if k else 0:.4f} | {len(ms)} months from {ms[0]}")
    names = list(MEM) + ["blend"]
    S0 = scores(F, T.FIXED_WEIGHTS)
    raw = {k: walk(lambda e, k=k: weights(e, k)) for k in names} | {"fixed (Dec 2026)": S0["fitted"]}
    IC = {k: ic_m(s) for k, s in raw.items()}
    a = np.arange(n - a0 - H - 1)
    ages = {k: float((f(a) * a).sum() / f(a).sum() / 30.4) for k, f in MEM.items()}
    ages["blend"] = float(np.mean([ages[k] for k in WIN]))
    lo = dts.index(date(2022, 1, 1))
    G.update(bars=bars, F=F, cost=cost, a=a0, first=lo - 1, S={k: {**S0, "fitted": np.where(np.isfinite(s), s, S0["prior"])} for k, s in raw.items()})
    periods, extra = [(date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), dts[-1])], {}
    for k, S in G["S"].items():
        eq = Q.run(T.RULE, bars, F, S, cost, a0, renew=T.RULE["renew"])[0]
        r = np.r_[0.0, eq[1:] / eq[:-1] - 1]
        extra[k] = "book " + " ".join(f"{met(r[np.array([x <= d <= z for d in dts])], 365)['total']*100:+.0f}%" for x, z in periods) + f" = {fmt(met(r[lo:], 365))}"
    rng = np.random.default_rng(0)
    outs = [tuple(int(i) for i in np.flatnonzero(rng.random(len(syms)) < 0.2) if i != F["btc"]) for _ in range(40)]
    with get_context("fork").Pool(4) as pool:
        res = pool.map(_crypto_draw, outs, chunksize=2)
    pick = compare("crypto", IC, ages, extra, {k: [r[k] for r in res] for k in G["S"]})
    print("weights trained up to today")
    for k in names:
        w = weights(n, k)
        print(f"  {k:28s} " + json.dumps({q: round(z, 3) for q, z in (w or {}).items()}) + ("  <- chosen" if k == pick else ""))
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    {"daily_window": small, "crypto_window": crypto}[sys.argv[1]]()
