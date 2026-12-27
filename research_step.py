"""research.yml modes daily_step / crypto_step (and step 1 in intraday_memory): should the training window move forward every DAY instead of every month?

User's idea (Dec 27 2026): the window should fit the length of the trade (long trades long history, 5-minute trades short history) and, as the bars are
daily or smaller, move forward every day. Lengths alone were studied before (research_window.py, research_memory.py). Declared before the first run:

  Grid      window (small companies 6, 12, 24, 36, 60 months, held for weeks; coins 3, 6, 12, 24, 36, held for days) x new training every
            1 day, 5 days (coins 7) or month. Only outcomes complete on that day are used: 21 sessions (coins 7 days) after the ranking.
  Measure   rank correlation (IC) of the score with what came next, per month, over all names; and the bot's own book after costs.
  Question  live = 36 months, monthly. A cell replaces it only if its IC is higher by 2 standard errors (paired months, blocks of 6) AND its book has
            the better Sharpe in at least 75% of 40 draws without a random fifth of the names. First 36 months daily, then the best cell of the grid.
  5-minute  research_memory.py: A with a new choice of methods every session beside every 5; B always trained every session."""
from __future__ import annotations

import sys
import time
from datetime import date, datetime, timedelta, timezone
from multiprocessing import get_context

import numpy as np

import retrain as T
from research_allhistory import met
from research_window import by_month, se

G = {}


def verdict(title, IC, books, draws):
    """IC {cell: {month: value}}, books {cell: text}, draws [{cell: Sharpe}]; cell = (months, step)."""
    ms = sorted(set.intersection(*(set(v) for v in IC.values())))
    A = {k: np.array([v[m] for m in ms]) for k, v in IC.items()}
    live = (36, "monthly")
    win = {k: float(np.mean([d[k] > d[live] for d in draws])) for k in A}
    gap = {k: (float((A[k] - A[live]).mean()), se(A[k] - A[live]) if k != live else 0.0) for k in A}
    print(f"\n{title}: {len(ms)} test months {ms[0]} - {ms[-1]}")
    for k in A:
        print(f"RESULT {title} {k[0]:2d} months {k[1]:7s} | IC {A[k].mean():+.4f} | against live {gap[k][0]:+.4f} +- {gap[k][1]:.4f} | {books[k]} | draws: Sharpe {np.median([d[k] for d in draws]):+.2f}, better than live {win[k]:.0%}")
    for m in sorted({k[0] for k in A}):
        d = A[m, "daily"] - A[m, "monthly"]
        print(f"DAILY-MONTHLY {title} {m:2d} months: IC {d.mean():+.5f} +- {se(d):.5f} | daily book better in {np.mean([x[m, 'daily'] > x[m, 'monthly'] for x in draws]):.0%} of draws")
    best = max(A, key=lambda k: A[k].mean())
    for name, k in (("36 months daily", (36, "daily")), ("best cell", best)):
        ok = k != live and gap[k][0] >= 2 * gap[k][1] and gap[k][0] > 0 and win[k] >= 0.75
        print(f"VERDICT {title}, {name} {k}: {'REPLACES the live training' if ok else 'no better than the live training'}", flush=True)


def outs(n, keep=()):
    rng = np.random.default_rng(0)
    return [tuple(int(i) for i in np.flatnonzero(rng.random(n) < 0.2) if i not in keep) for _ in range(40)]


def _small_draw(out):
    import research_daily as R
    return {k: met(R.book(G["P"], q, drop=list(out))[G["lo"]])["sharpe"] for k, q in G["rk"].items()}


def small():
    import research_daily as R
    t0, M = time.time(), T.Small()
    n, S = len(M.dts), {}
    for m in (6, 12, 24, 36, 60):
        T.MEMORY["small"] = m
        S[m, "monthly"] = M.walk()
        for name, step in (("daily", 1), ("weekly", 5)):
            x = M.X @ np.full(len(M.keys), 1 / len(M.keys))
            for e in range(0, n, step):
                w = M.train(e)
                if w is not None:
                    x[e:e + step] = M.X[e:e + step] @ w
            S[m, name] = x
    print(f"{M.X.shape[1]} stocks, {M.dts[0]} - {M.dts[-1]} | {time.time()-t0:.0f}s", flush=True)
    lab, lo = [f"{d:%Y-%m}" for d in M.dts], M.days >= R.IS0
    dl = [d for d, z in zip(M.dts, lo) if z]
    IC = {k: by_month([M.corr(s[i], i) for i in range(n)], lab, "2019-07") for k, s in S.items()}
    G.update(P=M.P, lo=lo, rk={k: M.rank(s) for k, s in S.items()})
    books = {}
    for k, q in G["rk"].items():
        acct = {"costs": 0.0, "deals": []}
        r = R.book(M.P, q, acct=acct)[lo]
        y = [met(r[np.array([a <= d <= b for d in dl])])["total"] * 100 for a, b in ((date(2019, 1, 1), date(2021, 12, 31)), (date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), dl[-1]))]
        books[k] = "book " + " ".join(f"{v:+.0f}%" for v in y) + f" = {met(r)['total']*100:+.0f}%, {len(acct['deals'])} trades"
    with get_context("fork").Pool(4) as pool:
        draws = pool.map(_small_draw, outs(M.X.shape[1]), chunksize=2)
    verdict("small", IC, books, draws)
    print(f"done in {time.time()-t0:.0f}s")


def _crypto_draw(out):
    import crypto_trader as C
    import research_crypto as Q
    r = {}
    for k, S in G["S"].items():
        eq = Q.run(C.RULE, G["bars"], G["F"], S, G["cost"], G["a"], out, renew=C.RULE["renew"])[0]
        r[k] = met((eq[1:] / eq[:-1] - 1)[G["lo"] - 1:], 365)["sharpe"]
    return r


def crypto():
    import crypto_trader as C
    import research_crypto as Q
    from crypto_signals import TAKER, build, days_of, score, scores
    t0 = time.time()
    syms, H1, hs, epoch = Q.load()
    bars, d0 = days_of(H1, 0), datetime.fromtimestamp(epoch, timezone.utc).date()
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F, a, cost, n = build(bars, syms), dts.index(Q.T_LO), TAKER + hs, len(dts)
    S0, M, o, S = scores(F, C.FIXED_WEIGHTS), T.Coins(F, bars[0], dts, a), bars[0], {}
    for m in (3, 6, 12, 24, 36):
        T.MEMORY["crypto"] = m
        S[m, "monthly"] = M.walk(S0["prior"])
        for name, step in (("daily", 1), ("weekly", 7)):
            x = S0["prior"].copy()
            for e in range(a + 1, n + 1, step):
                w = M.train(e)
                if w:
                    x[:, e - 1:e - 1 + step] = score({k: v[:, e - 1:e - 1 + step] for k, v in M.P.items()}, w)
            S[m, name] = x
    fwd = np.full(o.shape, np.nan)
    fwd[:, :-M.H - 1] = o[:, 1 + M.H:] / o[:, 1:-M.H] - 1
    lab, lo = [f"{d + timedelta(days=1):%Y-%m}" for d in dts], dts.index(date(2022, 1, 1))
    IC = {k: by_month([M.corr(s[:, t], fwd[:, t]) for t in range(n)], lab, "2022-01") for k, s in S.items()}
    G.update(bars=bars, F=F, cost=cost, a=a, lo=lo, S={k: {**S0, "fitted": s} for k, s in S.items()})
    books = {}
    for k, s in G["S"].items():
        eq = Q.run(C.RULE, bars, F, s, cost, a, renew=C.RULE["renew"])[0]
        r = np.r_[0.0, eq[1:] / eq[:-1] - 1]
        y = [met(r[np.array([p <= d <= q for d in dts])], 365)["total"] * 100 for p, q in ((date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), dts[-1]))]
        books[k] = "book " + " ".join(f"{v:+.0f}%" for v in y)
    print(f"{len(syms)} coins to {dts[-1]} | {time.time()-t0:.0f}s", flush=True)
    with get_context("fork").Pool(4) as pool:
        draws = pool.map(_crypto_draw, outs(len(syms), (F["btc"],)), chunksize=2)
    verdict("crypto", IC, books, draws)
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    {"daily_step": small, "crypto_step": crypto}[sys.argv[1]]()
