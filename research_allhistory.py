"""research.yml modes daily_allhist / crypto_allhist (and, on Yahoo data, `spy` / `options` from any machine): would each bot do better if it
were trained again every month on ALL history up to then and used for the following month (user request)? Every month after the first
training is a test month. Declared before the first run of this file:
  * small companies: KPI weights = mean rank correlation with the next 21 sessions, negatives dropped (the recipe behind the live weights);
  * crypto: "weights" = the live breakout rule with its KPI weights trained again; "rule" = also the rule itself, best min(Sharpe of the
    first and second half of the past) among the 1,695 rules of research_crypto.py with >= 20 trades so far;
  * daily SPY: best past Sharpe among 27 rules (always in / six averages / none, with or without turn of the month and year end);
  * options: best past Sharpe among the spreads and condors the bot can trade, model prices.
  A training uses only outcomes that were complete on its day. The live rules know 2023-25 from their own development, which favours them.
Replace the live rule only if (1) total return and Sharpe over all test months are better (Sharpe by > 0.05), (2) the return is better in at
least two of the three periods, (3) the lead is positive in >= 80% of resamples of the months (blocks of 6) and, where there are many names,
the Sharpe is better in >= 70% of 40 draws that leave out a random fifth of them, (4) the worst drop is at most 5 points deeper.
The two 5-minute bots are paused and had no method that earned its costs (rows 40, 43), so there is nothing to choose from."""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np


def met(r, year=252):
    e = np.cumprod(1 + r)
    return {"total": e[-1] - 1, "sharpe": r.mean() / r.std() * year ** 0.5 if r.std() else 0.0, "dd": (e / np.maximum.accumulate(np.r_[1.0, e])[1:] - 1).min()}


fmt = lambda x: f"{x['total']*100:+8.1f}% S {x['sharpe']:+5.2f} DD {x['dd']*100:4.0f}%"


def verdict(label, live, new, dts, periods, year=252, names=None):
    """Prints both and applies the declared rule. live/new = daily returns, dts = dates, periods = [(from, to)], names = share of name draws won."""
    lo, hi = periods[0][0], periods[-1][1]
    cut = lambda r, a, b: r[np.array([a <= d <= b for d in dts])]
    L, N = met(cut(live, lo, hi), year), met(cut(new, lo, hi), year)
    won = 0
    for a, b in periods:
        x, y = met(cut(live, a, b), year), met(cut(new, a, b), year)
        won += y["total"] > x["total"]
        print(f"  {label:28s} {a} - {b}: live {fmt(x)} | new {fmt(y)}")
    m = {}
    for d, x, y in zip(dts, live, new):
        if lo <= d <= hi:
            m[(d.year, d.month)] = m.get((d.year, d.month), 0.0) + np.log1p(y) - np.log1p(x)
    d = np.array(list(m.values()))
    rng, k = np.random.default_rng(0), int(np.ceil(len(d) / 6))
    at = (rng.integers(0, len(d), (4000, k))[:, :, None] + np.arange(6)) % len(d)
    p = float((d[at].reshape(4000, -1)[:, :len(d)].mean(1) > 0).mean())
    tests = {"return": N["total"] > L["total"], "Sharpe": N["sharpe"] > L["sharpe"] + 0.05, "periods": won * 3 >= 2 * len(periods), "months": p >= 0.8,
             "names": names is None or names >= 0.7, "drop": N["dd"] >= L["dd"] - 0.05}
    print(f"VERDICT {label}: {'BETTER' if all(tests.values()) else 'not better'} | {len(d)} months | live {fmt(L)} | new {fmt(N)} | periods won {won}/{len(periods)} | "
          f"months resampled {p:.0%}" + (f" | names left out {names:.0%}" if names is not None else "") + f" | failed: {', '.join(k for k, v in tests.items() if not v) or '-'}", flush=True)
    return all(tests.values())


# ---------------------------------------------------------------- small companies
def small():
    import research_daily as R
    import small_caps as SC
    t0 = time.time()
    P = R.panel(R.load())
    days, ok, C, H, keys = P["days"], P["hold"], P["C"], 21, R.R_KEYS
    X = np.stack([np.where(ok, R.score_of(P, {k: 1.0}), np.nan) for k in keys], axis=2) / 100 - 0.5
    fwd = np.full_like(C, np.nan)
    fwd[:-H] = C[H:] / C[:-H] - 1
    y = np.where(ok & np.isfinite(fwd), fwd, np.nan)

    def corr(s, i):
        m = np.isfinite(y[i]) & np.isfinite(s)
        return np.corrcoef(s[m].argsort(kind="stable").argsort(), y[i, m].argsort(kind="stable").argsort())[0, 1] if m.sum() >= 20 and np.ptp(s[m]) > 0 else np.nan
    ics = np.array([[corr(X[i, :, k], i) for k in range(len(keys))] for i in range(len(days))])
    dts = [date.fromordinal(int(d)) for d in days]
    unit = lambda w: w / w.sum()
    live = unit(np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in keys]))

    def train(e, half_life=None, months=None):
        rows = np.arange(0 if not months else max(0, e - 21 * months), e - H + 1)
        rows = rows[np.isfinite(ics[rows]).any(1)] if len(rows) else rows
        if len(rows) < 60:
            return None
        a = 0.5 ** ((rows[-1] - rows) / (252 * half_life)) if half_life else np.ones(len(rows))
        v = ics[rows]
        w = np.maximum(np.nansum(v * a[:, None], 0) / np.maximum((np.isfinite(v) * a[:, None]).sum(0), 1e-9), 0)
        return unit(w) if w.sum() > 0 else None

    def scores(shift=0, **kw):                           # shift: train that many sessions after the month's end (the day must not matter)
        S, w = X @ np.full(len(keys), 1 / len(keys)), None
        fits = [i + shift for i in range(len(days) - 1) if dts[i].month != dts[i + 1].month and i + shift < len(days)]
        for e, nxt in zip(fits, fits[1:] + [len(days)]):
            w = train(e, **kw)
            if w is not None:
                S[e:nxt] = X[e:nxt] @ w
        return S
    rank = lambda S: R.picks(S, ok, 90)
    periods = [(date(2019, 1, 2), date(2021, 12, 31)), (date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), dts[-1])]
    rk_live, rk = rank(X @ live), rank(scores())
    base = R.book(P, rk_live)
    print(f"{C.shape[1]} stocks | {time.time()-t0:.0f}s", flush=True)
    rng, wins = np.random.default_rng(0), []
    for _ in range(40):
        out = np.flatnonzero(rng.random(C.shape[1]) < 0.2).tolist()
        a, b = (met(R.book(P, q, drop=out)[days >= R.IS0]) for q in (rk_live, rk))
        wins.append((a["sharpe"], b["sharpe"], a["total"], b["total"]))
    W = np.array(wins)
    print(f"40 draws without a fifth of the stocks, median: live S {np.median(W[:,0]):+.2f} {np.median(W[:,2])*100:+.0f}% | all history S {np.median(W[:,1]):+.2f} {np.median(W[:,3])*100:+.0f}% | {time.time()-t0:.0f}s", flush=True)
    verdict("small: all history", base, R.book(P, rk), dts, periods, names=float((W[:, 1] > W[:, 0]).mean()))
    print("For information only (cannot be chosen from this run):")
    for nm, kw in [(f"all history, trained {s} sessions later", {"shift": s}) for s in (5, 10, 15)] + [("all history, half weight per 2 years", {"half_life": 2}), ("all history, half weight per year", {"half_life": 1})]:
        verdict(nm, base, R.book(P, rank(scores(**kw))), dts, periods)
    ten = lambda S: np.nanmean(np.where(np.arange(90)[None, :] < 50, np.take_along_axis(np.where(ok, y, np.nan), np.maximum(rank(S), 0), 1), np.nan), 1)
    a, b = ten(X @ live)[::H], ten(scores())[::H]
    m = np.isfinite(a) & np.isfinite(b) & (days[::H] >= R.IS0)
    q = (b - a)[m]
    print(f"top 50 instead of 10, next 21 sessions: live {a[m].mean()*100:+.2f}% | all history {b[m].mean()*100:+.2f}% | difference t {q.mean()/q.std(ddof=1)*len(q)**0.5:+.1f} over {len(q)} months")
    print("live weights         " + " ".join(f"{k} {x:.0%}" for k, x in zip(keys, live)))
    print("trained up to today  " + json.dumps({k: round(float(x) * 15, 2) for k, x in zip(keys, train(len(days) - 1)) if x > 0}))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- crypto
_G = {}


def _one(v):
    import research_crypto as Q
    eq, tr = Q.run(v, _G["bars"], _G["F"], _G["S"], _G["cost"], _G["a"])
    return eq, sorted(t[0] for t in tr)


def crypto():
    from multiprocessing import get_context

    import crypto_trader as T
    import research_crypto as Q
    from crypto_signals import build, days_of, score, scores
    t0 = time.time()
    syms, H1, hs, epoch = Q.load()
    cost, d0 = Q.TAKER + hs, datetime.fromtimestamp(epoch, timezone.utc).date()
    bars = days_of(H1, 0)
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F = build(bars, syms)
    n, a = len(dts), next(i for i, d in enumerate(dts) if d >= Q.T_LO)
    S0 = scores(F, T.FIXED_WEIGHTS)
    month = [i for i in range(a, n) if dts[i].day == 1]                    # first day of a month: trade today with data up to yesterday
    fit, hist = np.full(S0["fitted"].shape, np.nan), {}
    fit[:, :month[0]] = S0["prior"][:, :month[0]]
    for e, nxt in zip(month, month[1:] + [n + 1]):
        ic = Q.ics(F["P"], bars[0], dts, dts[a], dts[max(a, e - 9)], 7)    # the 7 days after the next open were over
        w = {k: round(m, 4) for k, (m, t) in ic.items() if abs(t) >= 1}
        hist[dts[e]] = w
        fit[:, e - 1:nxt - 1] = (score(F["P"], w) if w else S0["prior"])[:, e - 1:nxt - 1]
    S = {**S0, "fitted": fit}
    ret = lambda eq: np.r_[0.0, eq[1:] / eq[:-1] - 1]
    live_v = {**Q.BASE, **{k: T.RULE[k] for k in ("n", "score", "N", "gate", "hold", "stop")}}
    live = ret(Q.run(live_v, bars, F, S0, cost, a)[0])
    print(f"{len(syms)} coins | {time.time()-t0:.0f}s | trained up to today: {hist[dts[month[-1]]]} | live: {T.FIXED_WEIGHTS}", flush=True)
    periods = [(date(2023, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31)), (date(2026, 1, 1), dts[-1])]
    lo = next(i for i, d in enumerate(dts) if d >= periods[0][0])
    rng, W = np.random.default_rng(0), []
    for _ in range(40):
        out = tuple(int(i) for i in np.flatnonzero(rng.random(len(syms)) < 0.2) if i != F["btc"])
        x, z = (met(ret(Q.run(live_v, bars, F, s, cost, a, out)[0])[lo:], 365) for s in (S0, S))
        W.append(z["sharpe"] > x["sharpe"])
    verdict("crypto: weights", live, ret(Q.run(live_v, bars, F, S, cost, a)[0]), dts, periods, 365, float(np.mean(W)))
    _G.update(bars=bars, F=F, S=S, cost=cost, a=a)
    V = list(Q.variants())
    with get_context("fork").Pool(4) as pool:
        res = pool.map(_one, V, chunksize=20)
    R_ = np.array([ret(eq) for eq, _ in res])
    print(f"{len(V)} rules | {time.time()-t0:.0f}s", flush=True)
    sh = lambda x: x.mean(1) / np.where(x.std(1) > 0, x.std(1), np.inf)
    new, used = np.zeros(n), []
    for e, nxt in zip([i for i in month if i >= lo], [i for i in month if i > lo] + [n]):
        mid = (a + e) // 2
        crit = np.minimum(sh(R_[:, a:mid]), sh(R_[:, mid:e]))
        crit[np.array([np.searchsorted(tr, e) for _, tr in res]) < 20] = -9
        j = int(crit.argmax())
        new[e:nxt] = R_[j, e:nxt]
        if used and used[-1][1] != j:
            new[e] -= 2 * float(np.median(cost))                          # everything is sold and bought again
        used.append((dts[e], j))
    print("rules used: " + "; ".join(f"{d}: {Q.name(V[j])}" for k, (d, j) in enumerate(used) if not k or used[k - 1][1] != j))
    verdict("crypto: rule", live, new, dts, periods, 365)
    btc = np.nan_to_num(ret(bars[3][F["btc"]]))
    print("  Bitcoin held: " + " | ".join(fmt(met(btc[np.array([x <= d <= z for d in dts])], 365)) for x, z in periods))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- daily SPY (Yahoo prices since 1993, dividends included)
def pick(R_, starts, first, sh, memory=None):
    """Returns of the row with the best past value, chosen at every start from the last `memory` rows (None = all); and which row it was."""
    out, used = np.zeros(R_.shape[1]), []
    for e, nxt in zip(starts, starts[1:] + [R_.shape[1]]):
        j = int(np.argmax(sh(R_[:, max(first, e - memory) if memory else first:e])))
        out[e:nxt] = R_[j, e:nxt]
        used.append(j)
    return out, used


sharpe = lambda x: x.mean(1) / np.where(x.std(1) > 0, x.std(1), np.inf)
YEARS = (1, 3, 5, 10)                                                       # shorter memories (added Dec 24 2026, same pass rule; four more tries each)


def shorter(label, R_, starts, first, live, dts, periods):
    for y in YEARS:
        new, used = pick(R_, starts, first, sharpe, 252 * y)
        verdict(f"{label}: last {y} years", live, new, dts, periods)
        print(f"  {sum(a != b for a, b in zip(used, used[1:]))} changes of rule")


def spy():
    import urllib.request
    url = "https://query1.finance.yahoo.com/v8/finance/chart/SPY?period1=725846400&period2=1798156800&interval=1d&events=div"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as f:
        q = json.load(f)["chart"]["result"][0]
    x = q["indicators"]["quote"][0]
    rows = [(datetime.fromtimestamp(t, timezone.utc).date(), o, c, a) for t, o, c, a in zip(q["timestamp"], x["open"], x["close"], q["indicators"]["adjclose"][0]["adjclose"]) if o and c and a]
    dts, op, cl, adj = [r[0] for r in rows], *(np.array([r[k] for r in rows]) for k in (1, 2, 3))
    n, o2 = len(rows), op * adj / cl
    r = np.r_[o2[1:] / o2[:-1] - 1, 0.0]                                   # held from the open of day i to the open of day i+1
    end = np.zeros(n, int)
    for i in range(n - 1, -1, -1):
        end[i] = -1 if i == n - 1 or dts[i].month != dts[i + 1].month else end[i + 1] - 1
    if dts[-1].month == (dts[-1] + timedelta(days=5)).month:              # unfinished last month: count its remaining weekdays
        end[[i for i in range(n) if dts[i].year == dts[-1].year and dts[i].month == dts[-1].month]] -= sum((dts[-1] + timedelta(days=k)).weekday() < 5 and (dts[-1] + timedelta(days=k)).month == dts[-1].month for k in range(1, 12))
    tdm = np.zeros(n, int)
    for i in range(n):
        tdm[i] = 1 if not i or dts[i].month != dts[i - 1].month else tdm[i - 1] + 1
    turn, year_end = (end == -1) | (tdm <= 3), (end >= -5) & np.array([d.month == 12 for d in dts])
    c = np.r_[0.0, np.cumsum(cl)]
    up = lambda k: np.array([i >= k and cl[i - 1] > (c[i] - c[i - k]) / k for i in range(n)])       # known at the previous close
    pos = {}
    for nm, b in [("always in", np.ones(n, bool)), ("no average", np.zeros(n, bool))] + [(f"{k}-day average", up(k)) for k in (50, 100, 150, 200, 250, 300)]:
        for t in (False, True):
            for y in (False, True):
                if nm == "always in" and (t or y) or nm == "no average" and not t:
                    continue
                pos[nm + (" + month turn" if t else "") + (" + year end" if y else "")] = b | (turn & t) | (year_end & y)
    names = list(pos)
    R_ = np.array([p * r - 3e-4 * (np.diff(p.astype(int), prepend=0) != 0) for p in pos.values()])
    first = 300
    starts = [i for i in range(1, n) if dts[i].month != dts[i - 1].month and dts[i] >= date(2000, 1, 1)]
    new, used = pick(R_, starts, first, sharpe)
    live = R_[names.index("200-day average + month turn + year end")]
    print(f"SPY {dts[first]} - {dts[-1]}, {len(names)} rules")
    print("rules used: " + "; ".join(f"{dts[starts[k]]}: {names[j]}" for k, j in enumerate(used) if not k or used[k - 1] != j))
    P3 = [(date(2000, 1, 1), date(2009, 12, 31)), (date(2010, 1, 1), date(2019, 12, 31)), (date(2020, 1, 1), dts[-1])]
    verdict("daily SPY: all history", live, new, dts, P3)
    shorter("daily SPY", R_, starts, first, live, dts, P3)
    print("  SPY held: " + " | ".join(fmt(met(R_[0][np.array([a <= d <= b for d in dts])])) for a, b in P3))


# ---------------------------------------------------------------- options (model prices)
def options():
    import options as O
    days, px, vix = O.load(date(2004, 1, 2), date(2026, 12, 24))
    keys = [k for k, s in O.SPECS.items() if s.sizing == "risk" and not s.shares]
    R_ = []
    for k in keys:
        e = np.array([v for _, v in O.simulate(O.SPECS[k], days, px, vix, (days[0], days[-1]))["curve"]])
        R_.append(np.r_[0.0, e[1:] / e[:-1] - 1])
    R_ = np.array(R_)
    starts = [i for i in range(1, len(days)) if days[i].month != days[i - 1].month and days[i] >= date(2009, 1, 1)]
    new, used = pick(R_, starts, 252, sharpe)
    print(f"{len(keys)} strategies, {days[0]} - {days[-1]}: " + ", ".join(keys))
    print("strategies used: " + "; ".join(f"{days[starts[k]]}: {keys[j]}" for k, j in enumerate(used) if not k or used[k - 1] != j))
    live, P3 = R_[keys.index("bps_20d_7+trend")], [(date(2009, 1, 1), date(2014, 12, 31)), (date(2015, 1, 1), date(2020, 12, 31)), (date(2021, 1, 1), days[-1])]
    verdict("options: all history", live, new, days, P3)
    shorter("options", R_, starts, 252, live, days, P3)


if __name__ == "__main__":
    {"daily_allhist": small, "crypto_allhist": crypto, "spy": spy, "options": options}[sys.argv[1]]()
