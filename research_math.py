"""research.yml modes math_signals / math_learn / math_funds: do advanced mathematics or quantum models earn money inside one day, after all costs?
(user, Dec 31 2026: "try more different strategies, mathematically or quantum mechanics, to make better margin instead of the current simple strategies")

Data: intraday_data.py. Full-market 5-minute bars Jan 2018 - Dec 30 2026; three groups with a new list every month, made without hindsight: the 100 most
traded companies (trend), the 100 most traded newer companies (small), 40 index and sector funds (fund). Nothing is held overnight.
Decisions at 9:45, 10:00, 10:30 ... 15:30 from bars that are finished at that moment, filled at the first price after it, everything sold at 15:55.
Costs per side: half the gap between bid and ask, measured on real quotes for every stock and month and scaled to the time of day, plus 1 bp (funds 0.5 bp).
(Our own 118 fills since Dec 22: exactly half the gap; SPY 0.1 bp, trending stocks 1.3 bps, small companies 6 to 16 bps.)

Declared before the first run (Dec 31 2026). Nothing here switches a bot on by itself.
1. SIGNALS: 40 of them (function signals): price and volume facts; stochastic processes (Ornstein-Uhlenbeck, Kalman filter, hidden Markov regimes, change points,
   variance ratio, Hawkes self-excitation, jumps); random-matrix factor residuals; Fourier, wavelets, path signatures, permutation entropy; order flow;
   half-hour periodicity; quantum models (harmonic oscillator, quantum price levels, Bohm's quantum potential, tunnelling through the volume profile).
2. SETUPS: each signal, both directions, 11 timetables (new choice every half hour with and without a tolerance band, every hour, or one entry at a fixed time
   held to 15:55): buy the 10 highest, sell the 10 lowest short (funds 5 / 5), equal amounts long and short, 100% of the money in total.
3. SEARCH: every month the 5 setups with the best Sharpe ratio after costs over the last W months trade the next month. W (1, 3, 6, 12, 24) is chosen on
   Mar 2020 - Dec 2022, the check is Jan 2023 - Dec 2026.
4. LEARNING: every month a model learns the next half hour, and the rest of the day, from all signals together over the last W months (trees 3, 12, 24): ridge
   regression; boosted trees; a simulated quantum circuit (8 qubits, a spin model in a magnetic field, measured 144 times) and its classical twin (144 random
   Fourier features of the same inputs). Eight ways to trade a forecast (BOOKS), two of them only when the forecast is larger than the cost.
   Model, W and book are chosen on Mar 2020 - Dec 2022, checked on 2023-26.
5. ONE FUND: the same signals followed on SPY, QQQ, IWM, DIA, the four together or twelve funds (long or short, all or only when stronger than one sigma): search as in 3.
6. INDEX FORECAST: ridge and trees learn the next half hour of SPY, QQQ, IWM and DIA from the last moves of all 40 funds; choice and check as in 4.
A route passes if in 2023-26, after costs, it (a) earns money with t >= 2.5 (eight routes: 5% for all together), (b) still earns with costs x 1.5, (c) beats the same
search on random signals in at least 95% of tries, (d) earns in at least 75% of 40 draws without a random fifth of the stocks (one fund: of the months), (e) earned
in the last 12 months. Printed next to it, without a choice: the published rules exactly as published, also after their publication.
A pass is then checked at real quotes and on the IEX prices a live bot sees, before the user is asked whether it may trade."""
from __future__ import annotations

import multiprocessing as mp
import sys
import time
import warnings
from datetime import date

import numpy as np

from intraday_data import BARS, FILE, GROUPS, MOMENTS

KS = np.array([3, 6, 12, 18, 24, 30, 36, 42, 48, 54, 60, 66, 72])       # decision = start of that 5-minute bar: 9:45, 10:00, 10:30 ... 15:30 ET
EXIT, K, PAST = 77, len(KS), 20                                          # all sold at 15:55; averages over up to 20 days before
NEXT = np.append(KS[1:], EXIT)
SLIP = {"fund": 0.5, "trend": 1.0, "small": 1.0}                         # bps per side on top of half the gap
SIDE = {"fund": 5, "trend": 10, "small": 10}                             # names bought and names sold short
CAP = {"fund": 0.2, "trend": 0.4, "small": 0.6}                          # a move inside one day beyond this is treated as this (counted and printed)
ONCE = {"9:45": 0, "10:00": 1, "10:30": 2, "11:30": 4, "13:00": 7, "14:30": 10, "15:00": 11, "15:30": 12}
PLANS = {"every": (range(K), 0), "band": (range(K), 3), "hour": (range(1, K, 2), 3), **{f"at {t}": ((q,), 0) for t, q in ONCE.items()}}     # times, tolerance
WINDOWS, BEST = (1, 3, 6, 12, 24), 5
START, SPLIT = date(2020, 3, 1), date(2023, 1, 1)


def quiet():
    return np.errstate(divide="ignore", invalid="ignore", over="ignore")


def mean(x, axis=1, least=1):
    """Mean without NaN; NaN where fewer than `least` values exist."""
    ok = np.isfinite(x)
    n = ok.sum(axis)
    with quiet():
        return np.where(n >= least, np.where(ok, x, 0).sum(axis) / n, np.nan).astype(np.float32)


class Market:
    """All 5-minute bars, one row per stock and day. Nothing here looks forward: every array is indexed by the bar in which it becomes known."""
    def __init__(self, z):
        self.days, self.bars_of, self.names = z["days"], z["bars_of"], [str(s) for s in z["names"]]
        self.date = [date.fromordinal(int(x)) for x in self.days]
        self.day, self.name = z["row_day"], z["row_name"]
        self.row = np.full((len(self.names), len(self.days)), -1, np.int32)
        self.row[self.name, self.day] = np.arange(len(self.day))
        o, h, low, c, v = (z["bars"][:, i] for i in range(5))
        seen = np.isfinite(c)
        n, every = len(c), np.arange(len(c))
        first = np.where(seen.any(1), seen.argmax(1), BARS - 1)
        self.open = np.where(seen.any(1), o[every, first], np.nan)
        at = np.maximum.accumulate(np.where(seen, np.arange(BARS, dtype=np.int64), -1), axis=1)
        C = np.take_along_axis(c, np.maximum(at, 0), 1)
        C[at < 0] = np.repeat(self.open[:, None], BARS, 1)[at < 0]                    # before the first trade: no move yet
        before = np.empty_like(C)
        before[:, 0], before[:, 1:] = self.open, C[:, :-1]
        self.px = np.where(seen, o, before)                                         # price at the start of each bar: its first trade, else the last one before
        self.px[np.arange(BARS)[None] < first[:, None]] = np.nan                     # not traded yet today: cannot be bought
        self.C, self.H, self.L, self.V = C, np.where(seen, h, C), np.where(seen, low, C), np.where(seen, v, 0).astype(np.float32)
        with quiet():
            S = np.log(C / self.open[:, None])
            self.S = np.concatenate([np.zeros((n, 1), np.float32), S], 1).astype(np.float32)      # log move since the open, known at the START of bar k
            self.r = np.diff(self.S, axis=1)
            self.on = np.log(self.open / self.past(C[:, -1], 1)[:, 0]).astype(np.float32)          # overnight
        self.rv = (self.r ** 2).sum(1)
        with quiet():
            self.skew = BARS ** .5 * (self.r ** 3).sum(1) / self.rv ** 1.5
        self.daymove = self.S[:, -1]
        half = self.S[:, ::6]
        self.half = np.diff(half, axis=1)                                            # 13 half-hour returns
        self.half[np.arange(13)[None] * 6 >= self.bars_of[self.day][:, None]] = np.nan
        self.cumv = np.concatenate([np.zeros((n, 1), np.float32), np.cumsum(self.V, 1)], 1)[:, KS]     # volume so far at each decision
        with quiet():
            p = np.log(self.px[:, np.append(KS, EXIT)])
        self.step = np.diff(p, axis=1)                                               # past half hours exactly as they are traded
        self.rest = p[:, -1:] - p[:, :-1]
        short = self.bars_of[self.day] < BARS
        self.step[short], self.rest[short] = np.nan, np.nan

    def before(self, rows, n):
        """Row numbers of the same stocks 1..n sessions earlier (-1 = none)."""
        d = self.day[rows][:, None] - np.arange(1, n + 1)[None]
        return np.where(d >= 0, self.row[self.name[rows][:, None], np.maximum(d, 0)], -1)

    def past(self, x, n, rows=None):
        rows = np.arange(len(self.day)) if rows is None else rows
        p = self.before(rows, n)
        out = x[np.maximum(p, 0)].astype(np.float32)
        out[p < 0] = np.nan
        return out


class Group:
    """One group's stocks: arrays by [day, place in the month's list, decision time], and a flat version with one row per tradable stock-day."""
    def __init__(self, M, z, g):
        self.g, self.M = g, M
        L, months = z["list_" + g], [tuple(int(v) for v in m) for m in z["months"]]
        self.N = N = 40 if g == "fund" else L.shape[1]
        L = L[:, :N]
        at = {m: i for i, m in enumerate(months)}
        self.month = np.array([at.get((d.year, d.month), -1) for d in M.date])
        D = len(M.days)
        idx = np.full((D, N), -1, np.int64)
        for d in np.flatnonzero((self.month >= 0) & (M.bars_of == BARS)):
            who = L[self.month[d]]
            idx[d] = np.where(who >= 0, M.row[np.maximum(who, 0), d], -1)
        d, i = np.nonzero(idx >= 0)
        rows = idx[d, i]
        self.prev = M.before(rows, PAST)
        rv = M.rv[np.maximum(self.prev, 0)]
        rv[self.prev < 0] = np.nan
        ok = (np.isfinite(rv).sum(1) >= 5) & np.isfinite(M.on[rows])
        with quiet():
            self.sig = np.sqrt(mean(rv))
        ok &= self.sig > 1e-4
        self.d, self.i, self.rows, self.prev, self.sig = d[ok], i[ok], rows[ok], self.prev[ok], self.sig[ok]
        self.who = np.where(idx >= 0, M.name[np.maximum(idx, 0)], -1)                  # company in each place
        self.D, self.m = D, self.month[self.d]
        p = M.px[self.rows]
        entry, out = p[:, KS], p[:, NEXT]
        cap = CAP[g]
        with quiet():
            step, rest = out / entry - 1, p[:, [EXIT]] / entry - 1
        self.capped = int((np.abs(rest[:, 0]) > cap).sum())
        self.step, self.rest = self.grid(np.clip(step, -cap, cap)), self.grid(np.clip(rest, -cap, cap))
        self.half_gap, tod = gap_model(z, GROUPS.index(g), len(months))
        per_name = self.half_gap[self.m, M.name[self.rows]]
        self.cost = self.grid((per_name[:, None] * tod[None, :K] + SLIP[g]) / 1e4)
        self.cost_out = np.full((D, N), np.nan, np.float32)
        self.cost_out[self.d, self.i] = (per_name * tod[K] + SLIP[g]) / 1e4
        self.size = self.grid(1 / self.sig[:, None])[:, :, 0] if g == "fund" else None      # funds: equal risk instead of equal amounts (bonds next to 3x funds)

    def size_of_move(self):
        return self.grid(self.sig[:, None])[:, :, 0]

    def grid(self, x):
        """[flat rows, times] -> [day, place, time]"""
        out = np.full((self.D, self.N, x.shape[1]), np.nan, np.float32)
        out[self.d, self.i] = x
        return out

    def past(self, x, n=PAST):
        p = self.prev[:, :n]
        out = x[np.maximum(p, 0)].astype(np.float32)
        out[p < 0] = np.nan
        return out


def gap_model(z, gi, months):
    """Half gap (bps) of every company in every month at 13:00, and the factor for each decision time and for the exit. Company x month = median of its six
    looks after removing the time of day; no look in a month: the company's other months, else 1.5 x the group."""
    at, h = z["quote_at"], z["quote"]
    use = at[:, 0] == gi
    at, h = at[use], np.minimum(h[use], 150.0)
    minutes = np.array([a * 60. + b + 2 for a, b in MOMENTS])
    n = int(z["names"].shape[0])
    X = np.full((months, n, len(MOMENTS)), np.nan, np.float32)
    X[at[:, 1], at[:, 3], at[:, 2]] = h
    with quiet():
        level = np.nanmean(np.log(np.maximum(X, .02)), axis=(0, 1))                   # average log gap by time of day
    tod = np.exp(level - level[3])
    Y = X / tod
    ok = np.isfinite(Y)
    out = np.full((months, n), np.nan, np.float32)
    for m in range(months):
        has = np.flatnonzero(ok[m].any(1))
        if len(has):
            out[m, has] = np.nanmedian(Y[m, has], axis=1)
    own = np.array([np.nanmedian(out[:, j]) if np.isfinite(out[:, j]).any() else np.nan for j in range(n)])
    group = np.array([np.nanmedian(out[m]) if np.isfinite(out[m]).any() else np.nan for m in range(months)])
    fill = np.where(np.isfinite(own)[None], own[None], 1.5 * np.where(np.isfinite(group), group, np.nanmedian(group))[:, None])
    out = np.where(np.isfinite(out), out, fill)
    when = 570 + 5 * np.concatenate([KS, [EXIT]])
    return out, np.exp(np.interp(when, minutes, np.log(tod)))


# ---------------------------------------------------------------- the signals (positive = "goes up"; every one is also tried the other way round)
def regimes(M):
    """P(nervous market) at every decision: two-state hidden Markov model of SPY's 5-minute returns, fitted every month on the 12 months before, then filtered."""
    rows = M.row[M.names.index("SPY")]
    full = np.flatnonzero((rows >= 0) & (M.bars_of == BARS))
    x = M.r[rows[full]].astype(float)
    ym = np.array([M.date[d].year * 12 + M.date[d].month for d in full])
    out = np.full((len(M.days), K), 0.5, np.float32)
    months = [m for m in np.unique(ym) if (ym < m).sum() >= 15]
    if not months:
        return out
    T = min(252, max(((ym < m) & (ym >= m - 12)).sum() for m in months)) * BARS
    seq, shape = np.full((len(months), T), np.nan), np.ones((len(months), BARS))
    for j, m in enumerate(months):
        past = x[(ym < m) & (ym >= m - 12)][-252:]
        shape[j] = np.sqrt((past ** 2).mean(0))                                       # the usual daily pattern of the swings is removed
        past = (past / shape[j]).ravel()
        seq[j, T - len(past):] = past
    s2 = np.nanmean(seq ** 2, 1)
    v = np.stack([.5 * s2, 3 * s2], 1)
    stay = np.full((len(months), 2), .98)

    def likely(o, v):
        p = -.5 * (np.nan_to_num(o)[:, None] ** 2 / v + np.log(v))
        return np.where(np.isfinite(o)[:, None], np.exp(p - p.max(1, keepdims=True)), 1.0)
    for _ in range(4):                                                               # expectation-maximisation, all months at once
        a, f = np.full((len(months), 2), .5), np.zeros((T, len(months), 2))
        for t in range(T):
            pr = np.stack([a[:, 0] * stay[:, 0] + a[:, 1] * (1 - stay[:, 1]), a[:, 1] * stay[:, 1] + a[:, 0] * (1 - stay[:, 0])], 1)
            a = pr * likely(seq[:, t], v)
            a /= a.sum(1, keepdims=True)
            f[t] = a
        b, g_sum, x_sum, stayed = np.ones((len(months), 2)), np.zeros((len(months), 2)), np.zeros((len(months), 2)), np.zeros((len(months), 2))
        for t in range(T - 1, -1, -1):
            g = f[t] * b
            g /= g.sum(1, keepdims=True)
            o = seq[:, t]
            here = np.isfinite(o)[:, None]
            g_sum += g * here
            x_sum += np.where(here, g * np.nan_to_num(o)[:, None] ** 2, 0)
            if t:
                e = likely(o, v) * b
                A = np.stack([f[t - 1][:, 0] * stay[:, 0] * e[:, 0], f[t - 1][:, 1] * stay[:, 1] * e[:, 1]], 1)
                B = np.stack([f[t - 1][:, 0] * (1 - stay[:, 0]) * e[:, 1], f[t - 1][:, 1] * (1 - stay[:, 1]) * e[:, 0]], 1)
                stayed += here * A / (A.sum(1) + B.sum(1))[:, None]
                b = np.stack([stay[:, 0] * e[:, 0] + (1 - stay[:, 0]) * e[:, 1], stay[:, 1] * e[:, 1] + (1 - stay[:, 1]) * e[:, 0]], 1)
                b /= b.sum(1, keepdims=True)
        v = np.maximum(x_sum / np.maximum(g_sum, 1), 1e-12)
        stay = np.clip(stayed / np.maximum(g_sum, 1), .5, .9995)
        flip = v[:, 0] > v[:, 1]
        v[flip], stay[flip] = v[flip][:, ::-1], stay[flip][:, ::-1]
    for j, m in enumerate(months):
        a = np.array([.7, .3])
        for d in np.flatnonzero(ym == m):
            for t in range(BARS):
                q = np.flatnonzero(KS == t)
                if len(q):
                    out[full[d], q[0]] = a[1]
                a = np.array([a[0] * stay[j, 0] + a[1] * (1 - stay[j, 1]), a[1] * stay[j, 1] + a[0] * (1 - stay[j, 0])])
                a = a * likely(x[d, t:t + 1] / shape[j, t], v[j:j + 1])[0]
                a = a / a.sum()
    return out


def residuals(G, z5):
    """5-minute returns without the common factors: principal components of the last 20 days of half-hour returns; how many of them count is decided by the
    Marchenko-Pastur edge of random-matrix theory (from nuclear physics)."""
    H = G.past(G.M.half).reshape(len(G.rows), -1)                                     # [rows, 20 x 13]
    e, factors = np.zeros_like(z5), []
    cut = np.flatnonzero(np.diff(G.d)) + 1
    for a, b in zip(np.append(0, cut), np.append(cut, len(G.d))):
        X = H[a:b]
        keep = np.isfinite(X).sum(0) >= .5 * len(X)
        X = np.nan_to_num(X[:, keep])
        if X.shape[1] < 60 or b - a < 8:
            e[a:b] = z5[a:b] - z5[a:b].mean(0)
            continue
        X = X / np.maximum(X.std(1, keepdims=True), 1e-9)
        w, U = np.linalg.eigh(X @ X.T / X.shape[1])
        n = int(np.clip((w > (1 + (len(X) / X.shape[1]) ** .5) ** 2).sum(), 1, 15))
        U = U[:, -n:]
        factors.append(n)
        e[a:b] = z5[a:b] - U @ (U.T @ z5[a:b])
    return e, factors


def quantum_levels(lam):
    """Energy levels of the quantum anharmonic oscillator, E(n) / E(0) (R. Lee, Quantum Finance, 2020: cubic equation solved by Cardano's formula)."""
    n = np.arange(21)
    k0 = ((1.1924 + 33.2383 * n + 56.2169 * n ** 2) / (1 + 43.6106 * n)) ** (1 / 3)
    p, q = -(2 * n + 1.) ** 2, -lam * (2 * n + 1.) ** 3 * k0 ** 3
    root = np.sqrt((q ** 2 / 4 + p ** 3 / 27).astype(complex))
    E = ((-q / 2 + root) ** (1 / 3) + (-q / 2 - root) ** (1 / 3)).real
    return E / E[0]


def quantum_force(x):
    """Bohm's quantum potential Q = -R''/(2R), R = sqrt(density of past moves); returns the force -dQ/dx on a grid: outward near the middle, inward beyond the walls."""
    grid = np.linspace(-6, 6, 121)
    h = np.histogram(np.clip(x, -6, 6), np.append(grid - .05, 6.05))[0].astype(float)
    kern = np.exp(-.5 * (np.arange(-15, 16) * .1 / .4) ** 2)
    R = np.sqrt(np.convolve(h, kern / kern.sum(), "same") + .02 * len(x) / 121)
    Q = -.5 * np.gradient(np.gradient(R, .1), .1) / R
    return grid, -np.gradient(Q, .1)


def monthly_choice(cands, y, month, last=12):
    """[cands][flat, K] -> one array: every month the candidate that ranked the moves of the months before best."""
    ms = np.unique(month)
    fit = np.zeros((len(cands), ms.max() + 1))
    for c, x in enumerate(cands):
        for m in ms:
            a, b = x[month == m].ravel(), y[month == m].ravel()
            ok = np.isfinite(a) & np.isfinite(b)
            fit[c, m] = (np.clip(a[ok], -4, 4) * np.clip(b[ok], -4, 4)).sum() / (np.sqrt((np.clip(a[ok], -4, 4) ** 2).sum() * (np.clip(b[ok], -4, 4) ** 2).sum()) + 1e-9)
    out, choice = np.empty_like(cands[0]), {}
    for m in ms:
        past = fit[:, max(0, m - last):m]
        choice[m] = c = int(past.mean(1).argmax()) if past.shape[1] else len(cands) // 2
        out[month == m] = cands[c][month == m]
    return out, choice


def signals(G, calm=None):
    """{name: array[flat rows, decision times]}; column q uses bars 0 .. KS[q]-1 of the day and earlier days only."""
    M, rows, n = G.M, G.rows, len(G.rows)
    r, S, sig = M.r[rows], M.S[rows], G.sig[:, None]
    C, V = M.C[rows], M.V[rows]
    # size of a normal 5-minute move by time of day, from the month before
    u = np.ones((G.m.max() + 1, BARS))
    for m in np.unique(G.m)[1:]:                                                     # (the very first month has none before it: flat)
        w = G.m == m - 1
        x = (r[w] ** 2 / sig[w] ** 2)
        x = np.minimum(x, np.quantile(x, .999)).mean(0)
        u[m] = x / x.mean()
    U = np.concatenate([np.zeros((len(u), 1)), np.cumsum(u, 1) / BARS], 1)
    G.share = {"next": np.sqrt(U[:, NEXT] - U[:, KS]), "rest": np.sqrt(U[:, [EXIT]] - U[:, KS])}            # size of a normal move of each horizon, in units of sigma, by month
    U = U[G.m].astype(np.float32)                                                                         # share of the day's variance used at the start of bar k
    z5 = np.clip(r / (sig * np.sqrt(np.maximum(u[G.m], .05) / BARS)), -8, 8).astype(np.float32)

    def z(a, b):
        return (S[:, b] - S[:, a]) / (sig[:, 0] * np.sqrt(np.maximum(U[:, b] - U[:, a], 1e-6)))
    ks = [int(k) for k in KS]
    col = lambda f: np.stack([f(k) for k in ks], 1).astype(np.float32)
    with quiet():
        on20, day20 = G.past(M.on), G.past(M.daymove)
        sig_on = np.maximum(np.sqrt(mean(on20 ** 2, least=5)), .2 * G.sig)
        sig_on = np.where(np.isfinite(sig_on), sig_on, .6 * G.sig)
        on = M.on[rows]
        close1 = np.log(G.past(M.C[:, -1], 6))
        s = {}
        s["gap"] = np.repeat((on / sig_on)[:, None], K, 1)
        s["move"] = col(lambda k: z(0, k))
        s["rod"] = col(lambda k: (on + S[:, k]) / np.sqrt(sig_on ** 2 + G.sig ** 2 * U[:, k]))
        s["r5"], s["r30"], s["r60"] = col(lambda k: z(k - 1, k)), col(lambda k: z(max(0, k - 6), k)), col(lambda k: z(max(0, k - 12), k))
        tp = (M.H[rows] + M.L[rows] + C) / 3
        cv, cpv = np.cumsum(V, 1), np.cumsum(V * tp, 1)
        s["vwap"] = col(lambda k: np.log(C[:, k - 1] / (cpv[:, k - 1] / cv[:, k - 1])) / (G.sig * np.sqrt(U[:, k])))
        hi, lo = np.maximum.accumulate(M.H[rows], 1), np.minimum.accumulate(M.L[rows], 1)
        s["place"] = col(lambda k: (C[:, k - 1] - lo[:, k - 1]) / (hi[:, k - 1] - lo[:, k - 1]) - .5)
        scale = np.sqrt(G.sig ** 2 + sig_on ** 2)
        s["day1"] = np.repeat(((close1[:, 0] - close1[:, 1]) / scale)[:, None], K, 1)
        s["day5"] = np.repeat(((close1[:, 0] - close1[:, 5]) / scale / 5 ** .5)[:, None], K, 1)
        cumv, usual = M.cumv[rows], mean(G.past(M.cumv, 10), least=3)
        s["volume"] = np.log(np.maximum(cumv, 1) / np.maximum(usual, 1))
        s["range"] = col(lambda k: np.log(hi[:, k - 1] / lo[:, k - 1]) / (G.sig * np.sqrt(U[:, k])))
        s["noise"] = np.zeros((n, K), np.float32)                                     # Zarattini, Aziz, Barbon 2024: outside the usual distance from the open
        s14 = G.past(M.S[:, KS], 14)
        band = mean(np.abs(s14), least=5)
        top, bottom = np.maximum(0, -on)[:, None] + band, np.minimum(0, -on)[:, None] - band      # above the higher (below the lower) of open and last close
        x = S[:, KS]
        s["noise"] = np.where(x > top, (x - top) / band, np.where(x < bottom, (x - bottom) / band, 0))
        s["skew"] = np.repeat(-mean(G.past(M.skew, 5), least=2)[:, None], K, 1)
        s["period5"], s["period20"] = mean(G.past(M.step, 5), least=3) / sig, mean(G.past(M.step), least=8) / sig     # Heston, Korajczyk, Sadka 2010
        s["periodrest"] = mean(G.past(M.rest), least=8) / sig
        s["tug"] = np.repeat(((mean(day20, least=8) - mean(on20, least=8)) / G.sig)[:, None], K, 1)
    # processes, bar by bar
    kal, cp, cm, hawk = (np.zeros(n, np.float32) for _ in range(4))
    P = (.01 + (.0001 + .04) ** .5) / 2
    out = {k: np.zeros((n, K), np.float32) for k in ("kalman", "cusum", "hawkes", "jump")}
    jump = np.zeros(n, np.float32)
    for t in range(ks[-1]):
        x = z5[:, t]
        kal += P / (P + 1) * (x - kal)                                                # Kalman filter: drift that wanders, hidden in noise
        cp, cm = np.maximum(0, cp + x - .25), np.maximum(0, cm - x - .25)            # Page's change-point test, both ways
        hawk = hawk * np.exp(-1 / 6) + x * (np.abs(x) > 2)                            # Hawkes: big moves excite the next ones, fading over half an hour
        jump = jump + x * (np.abs(x) > 4)                                             # jumps: far beyond what a diffusion does in 5 minutes
        if t + 1 in ks:
            q = ks.index(t + 1)
            out["kalman"][:, q], out["cusum"][:, q], out["hawkes"][:, q], out["jump"][:, q] = kal / P ** .5, cp - cm, hawk, jump / (t + 1) ** .5
    s.update(out)
    # factor residuals and the Ornstein-Uhlenbeck score of their path over the last 78 bars
    e5, factors = residuals(G, z5)
    G.factors = factors
    E = np.concatenate([np.zeros((n, 1), np.float32), np.cumsum(e5, 1)], 1)
    s["resid"], s["residday"] = col(lambda k: -(E[:, k] - E[:, max(0, k - 6)]) / min(k, 6) ** .5), col(lambda k: -E[:, k] / k ** .5)
    place = np.full((G.D, len(M.names)), -1, np.int64)
    place[G.d, M.name[rows]] = np.arange(n)
    y1 = np.where(G.d > 0, place[np.maximum(G.d - 1, 0), M.name[rows]], -1)
    e2 = np.concatenate([np.where((y1 >= 0)[:, None], e5[np.maximum(y1, 0)], 0), e5], 1)

    def ou(k):
        X = np.cumsum(e2[:, k:k + BARS], 1)
        a, b = X[:, :-1], X[:, 1:]
        ma, mb = a.mean(1), b.mean(1)
        va = ((a - ma[:, None]) ** 2).mean(1)
        slope = ((a - ma[:, None]) * (b - mb[:, None])).mean(1) / np.maximum(va, 1e-9)
        icept = mb - slope * ma
        noise = ((b - icept[:, None] - slope[:, None] * a) ** 2).mean(1)
        good = (slope > 0) & (slope < np.exp(-1 / 39))                                # pulls back within half of the window, else it is no such process
        slope = np.clip(slope, 1e-3, .9999)
        return np.where(good, -(X[:, -1] - icept / (1 - slope)) / np.sqrt(np.maximum(noise / (1 - slope ** 2), 1e-9)), 0)
    s["ou"] = col(ou)
    with quiet():
        vr = mean((G.past(M.half, 10) ** 2).sum(2)[..., None], least=5)[:, 0] / mean(G.past(M.rv, 10), least=5)
        s["hurst"] = (np.clip(np.where(np.isfinite(vr), vr, 1), .3, 3) - 1)[:, None] * s["r30"]              # variance ratio: do its moves run on or snap back?
    s["regime"] = s["r30"] * (1 - 2 * (calm if calm is not None else np.full((G.D, K), .5))[G.d])           # hidden Markov model: follow when calm, fade when nervous

    def fourier(k):
        w = min(k, 36)
        t = np.arange(w)
        B = np.cos(np.pi * (t[:, None] + .5) * np.arange(min(4, w - 1))[None] / w)
        path = np.tril(np.ones((w, w)))
        smooth = B @ np.linalg.pinv(B) @ path                                         # slow cosine waves only, then the slope at the end
        return z5[:, k - w:k] @ (smooth[-1] - smooth[-2]).astype(np.float32) * w ** .5
    s["fourier"] = col(fourier)
    s["wavelet"] = col(lambda k: sum(np.tanh(z5[:, max(0, k - w):k].sum(1) / min(k, w) ** .5) for w in (2, 4, 8, 16, 32)) / 5)     # Haar wavelets on five scales
    spy = M.row[M.names.index("SPY")][G.d]

    def scaled(k):                                                                   # SPY's moves in units of today's average so far
        return M.r[spy][:, :k] / np.sqrt(np.maximum((M.r[spy][:, :k] ** 2).mean(1, keepdims=True), 1e-12))

    def area(a, b):
        """Levy area of two paths (second level of the path signature): positive when a moves first and b follows."""
        A, B = np.cumsum(a, 1) - a, np.cumsum(b, 1) - b
        return .5 * (A * b - B * a).sum(1) / a.shape[1]
    s["levy"] = col(lambda k: area(scaled(k)[:, max(0, k - 36):], z5[:, max(0, k - 36):k]) * scaled(k)[:, -6:].sum(1) / 6 ** .5)
    s["pvarea"] = col(lambda k: area(z5[:, max(0, k - 36):k], (V[:, max(0, k - 36):k] / np.maximum(V[:, max(0, k - 36):k].mean(1, keepdims=True), 1) - 1)))
    up, up2 = np.diff(S[:, 1:], axis=1) > 0, S[:, 3:] > S[:, 1:-2]
    code = up[:, :-1] * 4 + up[:, 1:] * 2 + up2                                      # order pattern of three prices in a row, known after the third

    def entropy(k):
        a, b = max(0, k - 36), k - 2
        if b - a < 6:
            return np.zeros(n)
        p = np.stack([(code[:, a:b] == c).mean(1) for c in range(8)], 1)
        with quiet():
            h = -np.where(p > 0, p * np.log(p), 0).sum(1) / np.log(6)
        return (1 - h) * s["r60"][:, ks.index(k)]
    s["entropy"] = col(entropy)
    f = V * np.tanh(.85 * z5)                                                         # order flow from price and volume (Easley, Lopez de Prado, O'Hara)
    cf, cvv = np.concatenate([np.zeros((n, 1)), np.cumsum(f, 1)], 1), np.concatenate([np.zeros((n, 1)), np.cumsum(V, 1)], 1)
    s["flow"] = col(lambda k: (cf[:, k] - cf[:, max(0, k - 12)]) / np.maximum(cvv[:, k] - cvv[:, max(0, k - 12)], 1))
    s["flowday"] = col(lambda k: cf[:, k] / np.maximum(cvv[:, k], 1))
    with quiet():
        now, was = np.diff(np.concatenate([np.zeros((n, 1)), cumv], 1), axis=1), np.diff(np.concatenate([np.zeros((n, 1)), usual], 1), axis=1)
        s["support"] = s["r30"] * np.clip(np.log(np.maximum(now, 1) / np.maximum(was, 1)), -2, 2)            # moves on heavy volume run on, thin ones snap back
    # quantum models
    y = G.M.step[rows] / sig
    cands = [s["vwap"] * (np.cos(a) - 1) + s["r30"] * np.sin(a) / a for a in (.1, .5, 1, 1.5, 2, 2.5, 3)]     # coherent state of the harmonic oscillator, frequency from the past
    s["oscillator"], G.freq = monthly_choice(cands, y, G.m)
    s["levels"], s["potential"] = np.zeros((n, K), np.float32), np.zeros((n, K), np.float32)
    for m in np.unique(G.m)[1:]:
        here, src = G.m == m, (G.m < m) & (G.m >= m - 3)
        cc = np.clip((s["day1"][src, 0] * scale[src])[np.isfinite(s["day1"][src, 0])], -.3, .3)
        sd = cc.std()
        width = 3 * sd / 50
        hist = np.histogram(1 + cc, 1 + width * (np.arange(102) - 50.5))[0].astype(float)
        j = int(np.clip(hist.argmax(), 1, 99))
        r0 = 1 + width * (j - 50)
        a, b = r0 - width, r0 + width
        lam = abs((a ** 2 * hist[j - 1] - b ** 2 * hist[j + 1]) / ((b ** 4 * hist[j + 1] - a ** 4 * hist[j - 1]) or 1e-9))
        E = np.append(0, quantum_levels(float(np.clip(lam, .5, 2)))) * .21
        x = s["rod"][here] * np.sqrt(sig_on[here][:, None] ** 2 + G.sig[here][:, None] ** 2 * U[here][:, KS]) / scale[here][:, None]
        at = np.clip(np.searchsorted(E, np.abs(np.nan_to_num(x))) - 1, 0, len(E) - 2)
        frac = np.clip((np.abs(x) - E[at]) / (E[at + 1] - E[at]), 0, 1)
        s["levels"][here] = np.sign(x) * (1 - 2 * frac)                                # just through a level: goes on; close to the next one: turned back
        for q in range(K):
            v = s["move"][src, q]
            grid, force = quantum_force(v[np.isfinite(v)])
            s["potential"][here, q] = np.interp(np.clip(s["move"][here, q], -5, 5), grid, force)
    price2 = np.concatenate([M.C[np.maximum(G.prev[:, 0], 0)], C], 1)
    vol2 = np.concatenate([np.where((G.prev[:, 0] >= 0)[:, None], M.V[np.maximum(G.prev[:, 0], 0)], 0), V], 1)

    def profile(k):
        """Volume traded at each price of yesterday and today, 10 steps of 0.1 sigma above and 10 below the price now."""
        with quiet():
            x = np.log(price2[:, :BARS + k] / C[:, [k - 1]]) / sig / .1
        b = np.floor(np.where(np.isfinite(x), x, 99)).astype(np.int64) + 10
        ok = (b >= 0) & (b < 20)
        h = np.bincount((np.arange(n)[:, None] * 20 + b)[ok], vol2[:, :BARS + k][ok], n * 20).reshape(n, 20)
        h = h / np.maximum(h.mean(1, keepdims=True), 1e-9)
        wall = np.sqrt(np.maximum(h - 1, 0)) * .1                                      # WKB: the action of a barrier; a smaller one is easier to tunnel through
        return wall[:, :10].sum(1) - wall[:, 10:].sum(1), h[:, :10].sum(1) - h[:, 10:].sum(1)
    two = [profile(k) for k in ks]
    s["tunnel"], s["profile"] = np.stack([a for a, _ in two], 1).astype(np.float32), np.stack([b for _, b in two], 1).astype(np.float32)
    return {k: np.where(np.isfinite(v), v, np.nan).astype(np.float32) for k, v in s.items()}


# ---------------------------------------------------------------- what a signal is worth
def ranks(x):
    """Rank within the day's list for every [day, :, time], -0.5 .. 0.5, NaN stays NaN; equal values in list order."""
    ok = np.isfinite(x)
    o = np.argsort(np.argsort(np.where(ok, x, np.inf), axis=1, kind="stable"), axis=1, kind="stable").astype(np.float32)
    n = ok.sum(1, keepdims=True)
    with quiet():
        return np.where(ok & (n > 5), o / np.maximum(n - 1, 1) - .5, np.nan).astype(np.float32)


def rank_corr(a, b):
    """[day, time] correlation of two rank arrays (NaN = too few)."""
    ok = np.isfinite(a) & np.isfinite(b)
    n = ok.sum(1)
    a, b = np.where(ok, a, 0), np.where(ok, b, 0)
    ma, mb = a.sum(1) / np.maximum(n, 1), b.sum(1) / np.maximum(n, 1)
    cov = (a * b).sum(1) / np.maximum(n, 1) - ma * mb
    va, vb = (a * a).sum(1) / np.maximum(n, 1) - ma ** 2, (b * b).sum(1) / np.maximum(n, 1) - mb ** 2
    with quiet():
        return np.where((n >= 15) & (va > 1e-6) & (vb > 1e-6), cov / np.sqrt(va * vb), np.nan)


def held(sig, ok, n, times, band):
    """[day, place, time] +1 long / -1 short. At each of `times` the n highest and n lowest; with a band a name stays until it leaves the best band x n."""
    D, N, _ = sig.shape
    w, now = np.zeros((D, N, K), np.int8), np.zeros((D, N), np.int8)
    row = np.arange(D)[:, None]
    for q in range(K):
        if q in times:
            s = sig[:, :, q]
            good = np.isfinite(s) & ok[:, :, q]
            enough = good.sum(1) >= 3 * n
            new = np.zeros((D, N), np.int8)
            up = np.argsort(np.argsort(np.where(good, s, np.inf), axis=1, kind="stable"), axis=1, kind="stable")
            for side in (1, -1):
                r = np.where(good, up if side < 0 else good.sum(1)[:, None] - 1 - up, 10 ** 6)
                if band:
                    r = np.where((now == side) & (r < band * n), r - 1000, r)
                top = np.argpartition(r, n, axis=1)[:, :n]
                new[row, top] = side
            now = np.where(enough[:, None], new, 0).astype(np.int8)
        w[:, :, q] = now
    return w


def result(G, w, n):
    """Per day: gain before costs of 100% of the money (half long, half short), and the costs."""
    x = w.astype(np.float32) / (2 * n)
    if G.size is not None:
        x = w * np.nan_to_num(G.size)[:, :, None]
        for side in (1, -1):
            here = w == side
            x = np.where(here, .5 * x / np.maximum(np.where(here, np.abs(x), 0).sum(1, keepdims=True), 1e-12), x)
    gain = (x * np.nan_to_num(G.step)).sum((1, 2))
    turn = np.abs(np.diff(x, axis=2, prepend=0)) * np.nan_to_num(G.cost)
    return gain, turn.sum((1, 2)) + (np.abs(x[:, :, -1]) * np.nan_to_num(G.cost_out)).sum(1), np.abs(np.diff(x, axis=2, prepend=0)).sum((1, 2)) + np.abs(x[:, :, -1]).sum(1)


def sharpe(x, axis=-1):
    sd = x.std(axis=axis)
    return np.where(sd > 1e-12, x.mean(axis=axis) / np.where(sd > 1e-12, sd, 1) * 252 ** .5, 0.)


def tstat(x):
    return float(x.mean() / (x.std(ddof=1) / len(x) ** .5)) if len(x) > 2 and x.std() > 0 else 0.


G_: dict = {}                                                                         # shared with the worker processes (fork)


def one_signal(name):
    """All timetables of one signal: gains, costs (both directions share them)."""
    G, sig, drop = G_["G"], G_["sig"][name], G_.get("drop")
    ok = np.isfinite(G.cost) & np.isfinite(G.step)
    if drop is not None:
        ok = ok & ~drop[:, :, None]
    out = []
    for times, band in PLANS.values():
        out.append(result(G, held(sig, ok, SIDE[G.g], times, band), SIDE[G.g])[:2])
    return np.stack([o[0] for o in out]), np.stack([o[1] for o in out])


def library(G, sig, drop=None, procs=4):
    """(setups, gain[setup, day], cost[setup, day]); a setup = (signal, direction, timetable)."""
    G_.update(G=G, sig=sig, drop=drop)
    with mp.get_context("fork").Pool(procs) as ex:
        res = ex.map(one_signal, list(sig), chunksize=1)
    names, gain, cost = [], [], []
    for s, (g, c) in zip(sig, res):
        for d in (1, -1):
            names += [(s, d, p) for p in PLANS]
            gain.append(d * g)
            cost.append(c)
    return names, np.concatenate(gain).astype(np.float32), np.concatenate(cost).astype(np.float32)


def month_ids(M):
    return np.array([d.year * 12 + d.month - 1 for d in M.date])


def search(net, trade, ym, window, best=BEST):
    """Every month from `first` on: the `best` setups by Sharpe ratio of net over the `window` months before trade the month; returns daily gains of `trade`
    (a list of versions of the same setups: other costs) and the setups chosen."""
    f = START.year * 12 + START.month - 1
    out, picks = [np.zeros(net.shape[1]) for _ in trade], {}
    for m in np.unique(ym[ym >= f]):
        past, now = (ym < m) & (ym >= m - window), ym == m
        x = net[:, past]
        x = x[:, (x != 0).any(0)] if past.any() else x
        s = np.where((x != 0).sum(1) >= 10, sharpe(x), -np.inf) if x.shape[1] else np.full(len(net), -np.inf)
        top = np.argsort(-s, kind="stable")[:best]
        top = top[np.isfinite(s[top])]
        picks[m] = top
        for o, t in zip(out, trade):
            if len(top):
                o[now] = t[top][:, now].mean(0)
    return out, picks


def parts(M):
    d = np.array([x.toordinal() for x in M.date])
    a, b = d >= START.toordinal(), d >= SPLIT.toordinal()
    return a & ~b, b


def line(x, days=None):
    """Return of the period, a year, Sharpe ratio, t, worst loss."""
    if not len(x):
        return "no days"
    eq = np.cumprod(1 + x)
    dd = (eq / np.maximum.accumulate(np.append(1, eq))[1:] - 1).min()
    return f"{eq[-1]-1:+.1%} (a year {eq[-1] ** (252 / len(x)) - 1:+.1%}) S {float(sharpe(x)):+.2f} t {tstat(x):+.2f} worst fall {dd:.1%}"


def show_signals(G, sig):
    """Does a signal rank the next moves? (all days; only to understand, nothing is chosen from it)"""
    y = {"next": ranks(G.step), "rest": ranks(G.rest)}
    ok = np.isfinite(G.cost)
    late = np.array([d >= SPLIT for d in G.M.date])
    n = SIDE[G.g]
    print(f"SIGNALS {G.g}: rank correlation x 1000 with the next half hour | with the rest of the day | 2018-22 / 2023-26 | gain per $1 bought (or sold short), bps: next half hour, rest of the day "
          f"(10:00 to 15:00) | cost in and out {2e4*np.nanmean(G.cost[:, :, 1:]):.1f} bps on average, {2e4*np.nanmedian(G.cost[:, :, 1:]):.1f} median", flush=True)
    rows = []
    for name, x in sig.items():
        rx = ranks(np.where(ok, x, np.nan))
        ic = {h: np.nanmean(rank_corr(rx, y[h]), 1) for h in y}
        c = {h: v[np.isfinite(v)] for h, v in ic.items()}
        parts_ = {h: (np.nanmean(ic[h][~late]), np.nanmean(ic[h][late])) for h in ic}
        w = held(x, ok, n, range(K), 0)
        a = {h: np.nansum(w[:, :, 1:12] * np.nan_to_num(v[:, :, 1:12])) / max(np.abs(w[:, :, 1:12]).sum(), 1) * 1e4 for h, v in (("next", G.step), ("rest", G.rest))}
        rows.append((abs(tstat(c["next"])), f"  {name:10s} next {c['next'].mean()*1e3:+6.1f} (t {tstat(c['next']):+5.1f}) | rest {c['rest'].mean()*1e3:+6.1f} (t {tstat(c['rest']):+5.1f}) | next {parts_['next'][0]*1e3:+5.1f} / "
                     f"{parts_['next'][1]*1e3:+5.1f} rest {parts_['rest'][0]*1e3:+5.1f} / {parts_['rest'][1]*1e3:+5.1f} | gain next {a['next']:+5.2f} rest {a['rest']:+5.2f}"))
    for _, t in sorted(rows, key=lambda r: -r[0]):
        print(t, flush=True)


def noise_signals(G, count, seed):
    """Random signals of three kinds: fixed for the day, new at every decision, and slowly changing."""
    rng = np.random.default_rng(seed)
    out = {}
    for i in range(count):
        x = rng.normal(size=(G.D, G.N, K)).astype(np.float32)
        out[f"random{i}"] = np.repeat(x[:, :, :1], K, 2) if i % 3 == 0 else x if i % 3 == 1 else np.cumsum(x, 2)
    return out


def judge(title, base, dear, rand, draws, M):
    """The declared rule; base, dear: daily gains at normal costs and at costs x 1.5; rand: 2023-26 totals of the random searches; draws: totals without a fifth."""
    a, b = parts(M)
    last = np.flatnonzero(b)[-252:]
    total = lambda x: float(np.prod(1 + x) - 1)
    c = {"t >= 2.5": total(base[b]) > 0 and tstat(base[b]) >= 2.5, "costs x 1.5": total(dear[b]) > 0, "better than random": np.mean([total(base[b]) > r for r in rand]) >= .95,
         "without a fifth": np.mean([d > 0 for d in draws]) >= .75, "last 12 months": total(base[last]) > 0}
    print(f"RESULT {title} | 2020-22 {line(base[a])} | 2023-26 {line(base[b])} | costs x 1.5: {total(dear[b]):+.1%} | last 12 months {total(base[last]):+.1%}"
          f" | random searches 2023-26 {min(rand):+.1%} to {max(rand):+.1%}, beaten {np.mean([total(base[b]) > r for r in rand]):.0%}"
          f" | without a random fifth positive in {np.mean([d > 0 for d in draws]):.0%}", flush=True)
    print(f"  {'PASS' if all(c.values()) else 'no pass'}: " + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in c.items()), flush=True)
    return all(c.values())


def route_search(G, sig, t0, placebo=20, drops=40):
    """Route 3 for one group."""
    M, ym = G.M, month_ids(G.M)
    names, gain, cost = library(G, sig)
    a, b = parts(M)
    net = gain - cost
    whole = np.array([START <= d for d in M.date])
    yrs = np.stack([np.prod(1 + net[:, a], 1), np.prod(1 + net[:, b], 1)])
    print(f"LIBRARY {G.g}: {len(names)} setups | before costs positive in both periods {int(((np.prod(1+gain[:, a], 1) > 1) & (np.prod(1+gain[:, b], 1) > 1)).sum())} | after costs positive in "
          f"2020-22 {int((yrs[0] > 1).sum())}, 2023-26 {int((yrs[1] > 1).sum())}, both {int(((yrs[0] > 1) & (yrs[1] > 1)).sum())} | {time.time()-t0:.0f}s", flush=True)
    s_all = sharpe(net[:, whole])
    for i in np.argsort(-s_all)[:12]:
        print(f"  best afterwards (not tradable knowledge): {names[i][0]:10s} {'follow' if names[i][1] > 0 else 'against'} {names[i][2]:8s} | 2020-22 {line(net[i, a])} | 2023-26 {line(net[i, b])} | before costs S {float(sharpe(gain[i, whole])):+.2f}", flush=True)
    s_gross = sharpe(gain[:, whole])
    for i in np.argsort(-s_gross)[:12]:
        print(f"  best before costs: {names[i][0]:10s} {'follow' if names[i][1] > 0 else 'against'} {names[i][2]:8s} | before costs {gain[i, whole].mean()*1e4:+.1f} bps a day, S {s_gross[i]:+.2f}, 2020-22 {float(sharpe(gain[i, a])):+.2f}, "
              f"2023-26 {float(sharpe(gain[i, b])):+.2f} | cost {cost[i, whole].mean()*1e4:.1f} bps a day | after costs S {s_all[i]:+.2f}", flush=True)
    rows = {}
    for w in WINDOWS:
        (x, dear, free), picks = search(net, [net, gain - 1.5 * cost, gain], ym, w)
        rows[w] = (x, dear, picks)
        print(f"SEARCH {G.g}, last {w:2d} months, 5 best | 2020-22 {line(x[a])} | 2023-26 {line(x[b])} | without costs {line(free[b])}", flush=True)
    W = max(WINDOWS, key=lambda w: float(sharpe(rows[w][0][a])))
    x, dear, picks = rows[W]
    used = {}
    for m, top in picks.items():
        for i in top:
            used[names[i][0]] = used.get(names[i][0], 0) + 1
    print(f"  window chosen on 2020-22: {W} months | signals used most: " + ", ".join(f"{k} {v}" for k, v in sorted(used.items(), key=lambda kv: -kv[1])[:10]), flush=True)
    rand = []
    for i in range(placebo):
        _, g, c = library(G, noise_signals(G, len(sig), 100 + i))
        (r,), _ = search(g - c, [g - c], ym, W)
        rand.append(float(np.prod(1 + r[b]) - 1))
    print(f"  random searches done | {time.time()-t0:.0f}s", flush=True)
    draws, rng = [], np.random.default_rng(3)
    if np.prod(1 + x[b]) > 1:                                                         # only a gain needs this test
        companies = np.unique(G.who[G.who >= 0])
        for _ in range(drops):
            out = np.isin(G.who, rng.choice(companies, len(companies) // 5, replace=False))
            _, g, c = library(G, sig, out)
            (r,), _ = search(g - c, [g - c], ym, W)
            draws.append(float(np.prod(1 + r[b]) - 1))
    return judge(f"search {G.g}", x, dear, rand, draws or [-1], M)


# ---------------------------------------------------------------- route 4: models that learn from all signals together
INPUTS = [["r30", "resid", "vwap", "move", "gap", "volume", "day1", "period20"], ["ou", "kalman", "flow", "levy", "support", "regime", "hurst", "place"],
          ["jump", "hawkes", "tug", "skew", "range", "rod", "r5", "day5"], ["levels", "potential", "tunnel", "profile", "oscillator", "entropy", "noise", "periodrest"]]
BOOKS = ["next band", "next hour", "next pays", "rest at 9:45", "rest at 10:00", "rest at 10:30", "rest at 13:00", "rest pays"]
TREES = (3, 12, 24)


class Circuit:
    """Eight simulated qubits: the inputs turn the qubits, a spin model in a magnetic field (transverse-field Ising, random couplings) mixes them, twice; read out are
    the 8 means and 28 pair correlations of the spins, as in quantum reservoir computing. Computed exactly, as a perfect quantum computer would."""
    Q = 8

    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        n = 2 ** self.Q
        bits = (np.arange(n)[:, None] >> np.arange(self.Q)[::-1]) & 1
        self.spin = 1. - 2 * bits
        H = np.zeros((n, n))
        pairs = [(i, j) for i in range(self.Q) for j in range(i + 1, self.Q)]
        H[np.arange(n), np.arange(n)] = sum(rng.uniform(-1, 1) * self.spin[:, i] * self.spin[:, j] for i, j in pairs)
        for i in range(self.Q):
            H[np.arange(n), np.arange(n) ^ (1 << (self.Q - 1 - i))] += 1.
        w, v = np.linalg.eigh(H)
        self.U = ((v * np.exp(-1j * w)) @ v.T).astype(np.complex64)
        self.read = np.concatenate([self.spin, np.stack([self.spin[:, i] * self.spin[:, j] for i, j in pairs], 1)], 1).astype(np.float32)

    def turn(self, state, x):
        for i in range(self.Q):
            s = state.reshape(len(state), 2 ** i, 2, -1)
            c, d = np.cos(np.pi * x[:, i] / 2).astype(np.float32)[:, None, None], np.sin(np.pi * x[:, i] / 2).astype(np.float32)[:, None, None]
            a, b = s[:, :, 0], s[:, :, 1]
            state = np.stack([c * a - d * b, d * a + c * b], 2).reshape(len(state), -1)
        return state

    def __call__(self, X, chunk=16384):
        out = np.empty((len(X), self.read.shape[1]), np.float32)
        for a in range(0, len(X), chunk):
            x = X[a:a + chunk]
            state = np.zeros((len(x), 2 ** self.Q), np.complex64)
            state[:, 0] = 1
            for _ in range(2):
                state = self.turn(state, x) @ self.U
            out[a:a + chunk] = (state.real ** 2 + state.imag ** 2) @ self.read
        return out


def twin(X, seed, n=36):
    """The classical counterpart: as many random Fourier features of the same inputs."""
    rng = np.random.default_rng(seed)
    W, b = rng.normal(0, np.pi / 2, (X.shape[1], n)).astype(np.float32), rng.uniform(0, 2 * np.pi, n).astype(np.float32)
    return np.cos(X @ W + b)


def rolling_ridge(F, y, month, windows, first, strength=1e-3):
    """Forecasts of every month from a ridge regression on the `w` months before; F is centred by month, sums per month make every window cheap."""
    ms = np.unique(month)
    p = F.shape[1]
    XX, XY, n = np.zeros((len(ms) + 1, p, p)), np.zeros((len(ms) + 1,) + (p,) + y.shape[1:]), np.zeros(len(ms) + 1)
    where = [np.flatnonzero(month == m) for m in ms]
    for i, w in enumerate(where):
        A = F[w].astype(np.float64)
        XX[i + 1], XY[i + 1], n[i + 1] = A.T @ A, A.T @ y[w], len(w)
    XX, XY, n = XX.cumsum(0), XY.cumsum(0), n.cumsum()
    out = {w: np.zeros(y.shape, np.float32) for w in windows}
    for i, m in enumerate(ms):
        if m < first:
            continue
        for w in windows:
            a = max(0, i - w)
            if i == a:
                continue
            S = XX[i] - XX[a]
            lam = strength * np.trace(S) / p * max(1, 3e5 / (n[i] - n[a]))              # less data, stronger pull to zero
            out[w][where[i]] = F[where[i]] @ np.linalg.solve(S + lam * np.eye(p), XY[i] - XY[a])
    return out


def rolling_trees(X, y, month, windows, first):
    from sklearn.ensemble import HistGradientBoostingRegressor
    out = {w: np.zeros(y.shape, np.float32) for w in windows}
    for m in np.unique(month[month >= first]):
        now = month == m
        for w in windows:
            past = (month < m) & (month >= m - w)
            for t in range(y.shape[1]):
                f = HistGradientBoostingRegressor(max_iter=100, learning_rate=.05, max_leaf_nodes=16, min_samples_leaf=1000, l2_regularization=50, early_stopping=False)
                out[w][now, t] = f.fit(X[past], y[past, t]).predict(X[now])
    return out


def held_if_pays(pred, need, ok, n):
    """Opens a position only when the expected move is larger than the cost of a round trip; keeps it while the forecast has the same sign. At most n per side."""
    D, N, _ = pred.shape
    w, now = np.zeros((D, N, K), np.int8), np.zeros((D, N), np.int8)
    for q in range(K):
        p = np.where(ok[:, :, q], np.nan_to_num(pred[:, :, q]), 0)
        now = np.where(now * p > 0, now, 0)
        for side in (1, -1):
            over = side * p - np.nan_to_num(need[:, :, q], nan=np.inf)
            over = np.where((over > 0) & (now == 0), over, -np.inf)
            free = n - (now == side).sum(1)
            r = np.argsort(np.argsort(-over, axis=1, kind="stable"), axis=1, kind="stable")
            now = np.where(np.isfinite(over) & (r < free[:, None]), side, now)
        now = now.astype(np.int8)
        w[:, :, q] = now
    return w


def trade_forecast(G, nxt, rest, need, ok):
    """{book: positions} of one pair of forecasts (expected moves, as shares of the price)."""
    n = SIDE[G.g]
    out = {"next band": held(nxt, ok, n, *PLANS["band"]), "next hour": held(nxt, ok, n, *PLANS["hour"]), "next pays": held_if_pays(nxt, need, ok, n)}
    for t in ("9:45", "10:00", "10:30", "13:00"):
        out[f"rest at {t}"] = held(rest, ok, n, *PLANS[f"at {t}"])
    out["rest pays"] = held_if_pays(rest, need, ok, n)
    return out


def last_known_cost(G):
    """Cost of a round trip as known at the time: measured in the month before."""
    m = np.maximum(G.m - 1, 0)
    c = np.full((G.D, G.N, 1), np.nan, np.float32)
    c[G.d, G.i, 0] = 2 * (G.half_gap[m, G.M.name[G.rows]] + SLIP[G.g]) / 1e4
    return np.repeat(c, K, 2)


def route_learn(G, sig, calm, t0, placebo=20, drops=40, trees=True):
    M, need = G.M, last_known_cost(G)
    a, b = parts(M)
    ok = np.isfinite(G.cost) & np.isfinite(G.step)
    names = list(sig)
    X = np.stack([np.nan_to_num(ranks(np.where(ok, sig[k], np.nan)))[ok] for k in names], 1)
    d, i, q = np.nonzero(ok)
    month = G.month[d]
    first = int(G.month[[x >= START for x in M.date].index(True)])
    unit = np.stack([G.share["next"][month, q], G.share["rest"][month, q]], 1) * G.size_of_move()[d, i][:, None]

    def centred(x):
        x = np.where(ok, x, np.nan)
        return (x - np.nanmean(x, axis=1, keepdims=True))[ok]
    with quiet():
        y = np.clip(np.stack([centred(G.step), centred(G.rest)], 1) / unit, -4, 4).astype(np.float32)
    print(f"LEARN {G.g}: {len(X):,} examples, {len(names)} signals | {time.time()-t0:.0f}s", flush=True)
    fc = {("ridge", w): p for w, p in rolling_ridge(X, y, month, WINDOWS, first).items()}
    for label, make in (("quantum", lambda x, j: Circuit(j)(x)), ("twin", twin)):
        F = np.empty((len(X), len(names) + 36 * len(INPUTS)), np.float32)              # the signals themselves and 144 measurements
        F[:, :len(names)] = X
        for j, g in enumerate(INPUTS):
            F[:, len(names) + 36 * j:][:, :36] = make(2 * X[:, [names.index(s) for s in g]], 1 + j)
        more = F[:, len(names):]
        more -= more[month < first].mean(0)
        more /= 3
        fc.update({(label, w): p for w, p in rolling_ridge(F, y, month, WINDOWS, first).items()})
        del F, more
        print(f"  {label} done | {time.time()-t0:.0f}s", flush=True)
    if trees:
        extra = np.stack([q, calm[d, q], np.nan_to_num(ranks(np.repeat(G.size_of_move()[:, :, None], K, 2)))[ok], np.nan_to_num(ranks(need))[ok]], 1).astype(np.float32)
        for w, p in rolling_trees(np.concatenate([X, extra], 1), y, month, TREES, first).items():
            fc["trees", w] = p
        print(f"  trees done | {time.time()-t0:.0f}s", flush=True)
    live = np.array([x >= START for x in M.date])
    Y = {"next": ranks(G.step), "rest": ranks(G.rest)}

    def spread(p, t):
        out = np.full((G.D, G.N, K), np.nan, np.float32)
        out[ok] = p[:, t] * unit[:, t]
        return out
    G_.update(G=G, need=need, ok=ok, fc={k: (spread(p, 0), spread(p, 1)) for k, p in fc.items()})
    with mp.get_context("fork").Pool(4) as ex:
        res = dict(zip(fc, ex.map(books_of, list(fc), chunksize=1)))
    rows = {}
    for k in fc:
        ic = [np.nanmean(rank_corr(ranks(G_["fc"][k][t]), Y[h]), 1)[live] for t, h in enumerate(("next", "rest"))]
        ic = [v[np.isfinite(v)] for v in ic]
        print(f"MODEL {G.g} {k[0]:7s} last {k[1]:2d} months | rank correlation x 1000: next {ic[0].mean()*1e3:+.1f} (t {tstat(ic[0]):+.1f}), rest {ic[1].mean()*1e3:+.1f} (t {tstat(ic[1]):+.1f}) | S after costs 2020-22 / 2023-26 (before costs): "
              + ", ".join(f"{n} {float(sharpe((g-c)[a])):+.2f} / {float(sharpe((g-c)[b])):+.2f} ({float(sharpe(g[a])):+.2f} / {float(sharpe(g[b])):+.2f})" for n, (g, c) in res[k].items()), flush=True)
        for n, (g, c) in res[k].items():
            rows[k + (n,)] = (g - c, g - 1.5 * c, g)
    pick = max(rows, key=lambda r: float(sharpe(rows[r][0][a])))
    best = max(rows, key=lambda r: float(sharpe(rows[r][0][b])))
    print(f"  chosen on 2020-22: {pick} | best afterwards in 2023-26 (not tradable knowledge): {best} {line(rows[best][0][b])}", flush=True)
    rand, row = [], np.arange(G.D)[:, None]
    for j in range(placebo):                                                          # the chosen forecasts handed to the wrong stocks: as many trades, no knowledge
        swap = np.argsort(np.random.default_rng(500 + j).random((G.D, G.N)), axis=1)
        G_["fc"]["random"] = tuple(p[row, swap] for p in G_["fc"][pick[:2]])
        g, c = books_of("random", (pick[2],))[pick[2]]
        rand.append(float(np.prod(1 + (g - c)[b]) - 1))
    draws, rng, companies = [], np.random.default_rng(3), np.unique(G.who[G.who >= 0])
    for _ in range(drops):
        G_["drop"] = np.isin(G.who, rng.choice(companies, len(companies) // 5, replace=False))
        g, c = books_of(pick[:2], (pick[2],))[pick[2]]
        draws.append(float(np.prod(1 + (g - c)[b]) - 1))
    G_["drop"] = None
    return judge(f"learning {G.g} {pick}", rows[pick][0], rows[pick][1], rand, draws, M)


def books_of(k, only=None):
    G, ok, drop = G_["G"], G_["ok"], G_.get("drop")
    if drop is not None:
        ok = ok & ~drop[:, :, None]
    return {n: result(G, w, SIDE[G.g])[:2] for n, w in trade_forecast(G, *G_["fc"][k], G_["need"], ok).items() if only is None or n in only}


# ---------------------------------------------------------------- routes 5 and 6: single index funds
TWELVE = "SPY QQQ IWM DIA XLK SMH XLF XLE XLV XLI TLT GLD".split()
SETS = {"SPY": ["SPY"], "QQQ": ["QQQ"], "IWM": ["IWM"], "DIA": ["DIA"], "four": TWELVE[:4], "twelve": TWELVE}


def on_fund(s, theta, times, band):
    """[day, time] position +1 / 0 / -1: with the sign of the signal where it is stronger than theta; with a band it is kept until it is weaker than half of that or turns."""
    p, now = np.zeros(s.shape, np.float32), np.zeros(len(s), np.float32)
    for q in range(K):
        if q in times:
            x = np.nan_to_num(s[:, q])
            new = np.sign(x) * (np.abs(x) > theta)
            now = np.where((now != 0) & (np.sign(x) == now) & (np.abs(x) > theta / 2), now, new) if band else new
        p[:, q] = now
    return p


def fund_result(G, j, p):
    """Gain before costs and costs per day of positions p[day, time] in fund j, 100% of the money."""
    ok = np.isfinite(G.step[:, j]) & np.isfinite(G.cost[:, j])
    p = np.where(ok, p, 0)
    turn = np.abs(np.diff(p, axis=1, prepend=0)) * np.nan_to_num(G.cost[:, j])
    return (p * np.nan_to_num(G.step[:, j])).sum(1), turn.sum(1) + np.abs(p[:, -1]) * np.nan_to_num(G.cost_out[:, j])


def fund_library(G, sig, col):
    names, gain, cost = [], [], []
    size = {f: np.nan_to_num(G.size[:, col[f]]) for f in TWELVE}
    for s in sig:
        for theta in (0, 1):
            for plan, (times, band) in PLANS.items():
                one = {f: fund_result(G, col[f], on_fund(sig[s][:, col[f]], theta, times, band)) for f in TWELVE}
                for label, funds in SETS.items():
                    w = np.stack([size[f] for f in funds])
                    w = w / np.maximum(w.sum(0), 1e-12)
                    g, c = (sum(w[i] * one[f][k] for i, f in enumerate(funds)) for k in (0, 1))
                    for d in (1, -1):
                        names.append((s, d, plan, theta, label))
                        gain.append(d * g)
                        cost.append(c)
    return names, np.array(gain, np.float32), np.array(cost, np.float32)


def fund_part(names_of_signals):
    return fund_library(G_["G"], {k: G_["sig"][k] for k in names_of_signals}, G_["col"])


def big_fund_library(G, sig, col):
    G_.update(G=G, sig=sig, col=col)
    keys = list(sig)
    with mp.get_context("fork").Pool(4) as ex:
        res = ex.map(fund_part, [keys[i::8] for i in range(8)], chunksize=1)
    return [n for r in res for n in r[0]], np.concatenate([r[1] for r in res]), np.concatenate([r[2] for r in res])


def yearly(M, x):
    y = np.array([d.year for d in M.date])
    return " ".join(f"{k}: {np.prod(1 + x[y == k]) - 1:+.1%}" for k in np.unique(y))


def noise_lines(G, j, at=KS, last=14, width=1.0):
    """What the noise-area rule looks at, for fund j at the start of the bars `at`: price, upper line, lower line, the day's average price so far (VWAP),
    each as log distance from the day's open [day of the fund, time]. The two lines are known in the morning, the other two at that moment."""
    M, flat = G.M, np.flatnonzero(G.i == j)
    rows = G.rows[flat]
    on, x = M.on[rows][:, None], M.S[rows][:, at]
    band = width * mean(np.abs(G.past(M.S[:, at], last)[flat]), least=min(10, last))
    tp, V = (M.H[rows] + M.L[rows] + M.C[rows]) / 3, M.V[rows]
    w = np.log(np.cumsum(tp * V, 1) / np.maximum(np.cumsum(V, 1), 1) / M.open[rows][:, None])[:, at - 1]
    return x, np.maximum(0, -on) + band, np.minimum(0, -on) - band, w


def noise_area(G, j, last=14, width=1.0, vwap=True, times=range(1, K)):
    """The published noise-area rule on fund j -> positions [day, time], and the factor that sizes a day to 2% risk (at most 4 x): long while the price is above
    both the usual distance from the open (of the last `last` days, at that time of day) and the day's average price, short below both; looked at every half hour from 10:00."""
    M, flat = G.M, np.flatnonzero(G.i == j)
    d, rows = G.d[flat], G.rows[flat]
    S, on = M.S[rows], M.on[rows]
    x, top, bottom, w = noise_lines(G, j, KS, last, width)
    if vwap:
        top, bottom = np.maximum(top, w), np.minimum(bottom, w)
    p, now = np.zeros((G.D, K), np.float32), np.zeros(len(d))
    for q in range(K):
        if q in times:
            now = (x[:, q] > top[:, q]) * 1. - (x[:, q] < bottom[:, q])
        p[d, q] = now
    risk = np.full(G.D, np.nan, np.float32)
    risk[d] = np.sqrt(mean((G.past(M.on)[flat] + G.past(M.daymove)[flat])[:, :14] ** 2, least=10))
    return p, np.nan_to_num(np.minimum(4, .02 / risk)), (S, on, d)


def published(G, col):
    """The best-known rules for index funds exactly as published, 100% of the money and (noise area) sized to 2% daily risk with up to 4 x."""
    M = G.M
    after = lambda d: np.array([x >= d for x in M.date])
    for f in ("SPY", "QQQ", "IWM"):
        j = col[f]
        p, lev, (S, on, d) = noise_area(G, j)
        g, c = fund_result(G, j, p)
        first30, rod = np.zeros((G.D, K), np.float32), np.zeros((G.D, K), np.float32)
        first30[d, K - 1], rod[d, K - 1] = np.sign(on + S[:, 6]), np.sign(on + S[:, 72])
        for label, (g_, c_), day in (("noise area (Zarattini 2024), 1 x", (g, c), date(2024, 5, 1)), ("noise area, 2% risk, up to 4 x", (g * lev, c * lev), date(2024, 5, 1)),
                                     ("first half hour -> last (Gao 2018)", fund_result(G, j, first30), date(2018, 6, 1)), ("whole day -> last half hour (Baltussen 2021)", fund_result(G, j, rod), date(2021, 11, 1))):
            use = after(day)
            print(f"PUBLISHED {f} {label} | since publication {line((g_-c_)[use])} | before costs {line(g_[use])} | cost {c_[use].mean()*1e4:.2f} bps a day | {yearly(M, g_ - c_)}", flush=True)


def route_funds(G, sig, t0, placebo=20):
    M, ym = G.M, month_ids(G.M)
    col = {M.names[k]: i for i, k in enumerate(G.who[np.flatnonzero(G.month >= 0)[5]]) if k >= 0}
    a, b = parts(M)
    whole = a | b
    print("half gap of the funds, bps: " + ", ".join(f"{f} {np.nanmedian(G.half_gap[:, M.names.index(f)]):.2f}" for f in TWELVE), flush=True)
    published(G, col)
    names, gain, cost = big_fund_library(G, sig, col)
    net = gain - cost
    print(f"LIBRARY single funds: {len(names)} setups | after costs positive in 2020-22 {int((np.prod(1+net[:, a], 1) > 1).sum())}, 2023-26 {int((np.prod(1+net[:, b], 1) > 1).sum())}, both "
          f"{int(((np.prod(1+net[:, a], 1) > 1) & (np.prod(1+net[:, b], 1) > 1)).sum())} | {time.time()-t0:.0f}s", flush=True)
    s_all = sharpe(net[:, whole])
    for i in np.argsort(-s_all)[:15]:
        n = names[i]
        print(f"  best afterwards (not tradable knowledge): {n[4]:6s} {n[0]:10s} {'follow' if n[1] > 0 else 'against'} {n[2]:8s} over {n[3]} sigma | 2020-22 {line(net[i, a])} | 2023-26 {line(net[i, b])}", flush=True)
    rows = {}
    for w in WINDOWS:
        (x, dear, free), picks = search(net, [net, gain - 1.5 * cost, gain], ym, w)
        rows[w] = (x, dear, picks)
        print(f"SEARCH single funds, last {w:2d} months, 5 best | 2020-22 {line(x[a])} | 2023-26 {line(x[b])} | without costs {line(free[b])}", flush=True)
    W = max(WINDOWS, key=lambda w: float(sharpe(rows[w][0][a])))
    x, dear, _ = rows[W]
    rand = []
    for i in range(placebo):
        _, g, c = big_fund_library(G, noise_signals(G, len(sig), 100 + i), col)
        (r,), _ = search(g - c, [g - c], ym, W)
        rand.append(float(np.prod(1 + r[b]) - 1))
    judge(f"single funds, {W} months", x, dear, rand, without_months(x, ym, b), M)
    route_index(G, sig, col, t0, placebo)


def without_months(x, ym, b, draws=40):
    rng, ms, out = np.random.default_rng(3), np.unique(ym[b]), []
    for _ in range(draws):
        gone = np.isin(ym, rng.choice(ms, len(ms) // 5, replace=False))
        out.append(float(np.prod(1 + x[b & ~gone]) - 1))
    return out


def route_index(G, sig, col, t0, placebo):
    """The next half hour of the four index funds from the last moves of all 40 funds."""
    M, ym = G.M, month_ids(G.M)
    a, b = parts(M)
    days = np.flatnonzero((G.month >= 0) & np.isfinite(G.step[:, col["SPY"], 0]))
    F = np.concatenate([np.nan_to_num(np.clip(sig[k][days], -5, 5)) for k in ("r5", "r30", "move", "gap", "vwap", "resid")] + [np.nan_to_num(sig["regime"][days][:, [col["SPY"]]])], 1)
    n = len(days)
    F = F.transpose(0, 2, 1).reshape(n * K, -1).astype(np.float32)                      # [day x time, facts]
    month, q = np.repeat(G.month[days], K), np.tile(np.arange(K), n)
    F = np.concatenate([F, (q[:, None] == np.arange(K)).astype(np.float32)], 1)
    scale = np.maximum(F.std(0), 1e-6)
    F /= scale
    first = int(G.month[[x >= START for x in M.date].index(True)])
    four, rows = TWELVE[:4], {}
    size = np.stack([1 / np.maximum(np.nan_to_num(G.size[days][:, col[f]]), 1e-9) for f in four], 1)
    unit = np.repeat(size, K, 0) * G.share["next"][month, q][:, None]
    y = np.stack([np.nan_to_num(G.step[days][:, col[f]]).ravel() for f in four], 1)
    Y = np.clip(y / np.maximum(unit, 1e-9), -4, 4).astype(np.float32)
    fc = {("ridge", w, lam): rolling_ridge(F, Y, month, (w,), first, lam)[w] for w in (6, 12, 24, 48) for lam in (.03, .3, 3.)}
    fc.update({("trees", w, 0): p for w, p in rolling_trees(F, Y, month, (12, 24), first).items()})

    def book(p, theta):
        g, c = np.zeros(G.D), np.zeros(G.D)
        for k, f in enumerate(four):
            e = (p[:, k] * unit[:, k]).reshape(n, K)
            pos = np.zeros((G.D, K), np.float32)
            pos[days] = np.sign(e) * (np.abs(e) > theta * 2 * np.nan_to_num(G.cost[days][:, col[f]], nan=1))
            x, y_ = fund_result(G, col[f], pos)
            g, c = g + x / 4, c + y_ / 4
        return g, c
    live = month >= first
    for k, p in fc.items():
        ic = float(np.corrcoef(p[live].ravel(), Y[live].ravel())[0, 1]) if p[live].std() > 0 else 0
        for theta in (0, 1, 2):
            g, c = book(p, theta)
            rows[k + (theta,)] = (g - c, g - 1.5 * c, g)
        print(f"INDEX {k} correlation of forecast and move {ic*1e3:+.1f} x 1000 | S after costs 2020-22 / 2023-26 (before): "
              + ", ".join(f"over {t} costs {float(sharpe(rows[k + (t,)][0][a])):+.2f} / {float(sharpe(rows[k + (t,)][0][b])):+.2f} ({float(sharpe(rows[k + (t,)][2][a])):+.2f} / {float(sharpe(rows[k + (t,)][2][b])):+.2f})" for t in (0, 1, 2)), flush=True)
    pick = max(rows, key=lambda r: float(sharpe(rows[r][0][a])))
    rand = []
    for j in range(placebo):                                                          # the chosen forecasts on the wrong days: as many trades, no knowledge
        order = np.random.default_rng(900 + j).permutation(n)
        g, c = book(fc[pick[:3]].reshape(n, K, 4)[order].reshape(n * K, 4), pick[3])
        rand.append(float(np.prod(1 + (g - c)[b]) - 1))
    x, dear, _ = rows[pick]
    print(f"  index forecast chosen on 2020-22: {pick} | {yearly(M, x)} | {time.time()-t0:.0f}s", flush=True)
    judge(f"index forecast {pick}", x, dear, rand, without_months(x, ym, b), M)


# ---------------------------------------------------------------- runs
def prepare(t0, groups):
    z = np.load(FILE)
    z = {k: z[k] for k in z.files}
    M = Market(z)
    del z["bars"]
    print(f"{len(M.day):,} stock-days, {len(M.names)} names, {M.date[0]} - {M.date[-1]} | {time.time()-t0:.0f}s", flush=True)
    calm = regimes(M)
    print(f"nervous share of time {calm.mean():.0%} | {time.time()-t0:.0f}s", flush=True)
    for g in groups:
        G = Group(M, z, g)
        sig = {k: G.grid(v) for k, v in signals(G, calm).items()}
        print(f"{g}: {len(G.rows):,} tradable stock-days, {len(sig)} signals, common factors {np.mean(G.factors):.1f} on average, moves cut at {CAP[g]:.0%}: {G.capped} | "
              f"half gap now {np.nanmedian(G.half_gap[-1][np.unique(G.who[G.month == G.month.max()].clip(0))]):.1f} bps (median) | {time.time()-t0:.0f}s", flush=True)
        yield G, sig, calm


def main(mode, groups):
    t0 = time.time()
    warnings.filterwarnings("ignore", "Mean of empty slice|All-NaN slice")
    for G, sig, calm in prepare(t0, groups):
        if mode == "math_signals":
            show_signals(G, sig)
            route_search(G, sig, t0)
        elif mode == "math_learn":
            route_learn(G, sig, calm, t0)
        elif mode == "math_funds":
            route_funds(G, sig, t0)
        print(f"{G.g} done | {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:] or (["fund"] if sys.argv[1] == "math_funds" else list(GROUPS)))
