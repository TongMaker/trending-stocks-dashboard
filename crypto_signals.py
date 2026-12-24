"""Coin KPIs, ranking and rules of the crypto bot: one implementation for the study (research_crypto.py) and the live
paper bot (crypto_trader.py). Arrays are [coin, day]; a rule for day t only sees days up to t-1."""
from __future__ import annotations

import warnings

import numpy as np

TAKER, MAKER = 0.0025, 0.0015                           # Alpaca fee tier 1, per side
STABLE = {"USDT", "USDC", "USDG", "DAI", "PYUSD", "USD1", "RLUSD", "PAXG", "XAUT"}
KPIS = {"mom7": "7-day return", "mom30": "30-day return", "mom90": "90-day return", "smooth": "30-day return / path length",
        "high": "close to its 30-day high", "trend": "above its 50-day average", "calm": "small daily moves", "liquid": "dollar volume",
        "nolotto": "no single huge up day", "rev1": "fell yesterday", "resid": "30-day return beyond Bitcoin's"}
PRIOR = {"mom30": 1, "high": 1, "smooth": 1, "trend": 1}


def days_of(X, off):
    """Daily (open, high, low, close, $volume), each [coin, day]; days start `off` hours after midnight UTC."""
    Y = X[:, off:]
    D = Y.shape[1] // 24
    Y = Y[:, :D * 24].reshape(len(X), D, 24, 5)
    ok = ~np.isnan(Y[..., 3])
    n = ok.sum(2)
    f, l = ok.argmax(2), 23 - ok[:, :, ::-1].argmax(2)
    g = lambda k, i: np.take_along_axis(Y[..., k], i[..., None], 2)[..., 0]
    with np.errstate(all="ignore"):
        warnings.simplefilter("ignore")
        o, h, lo, c = g(0, f), np.nanmax(Y[..., 1], 2), np.nanmin(Y[..., 2], 2), g(3, l)
        v = np.nansum(Y[..., 4] * Y[..., 3], 2)
    bad = n < 6                                                        # a day with hardly any prices is a gap
    for a in (o, h, lo, c, v):
        a[bad] = np.nan
    return o, h, lo, c, v


def rolling(a, n, f):
    """f over the last n days (today included); NaN unless all n are there."""
    out = np.full(a.shape, np.nan)
    if a.shape[1] >= n:
        out[:, n - 1:] = f(np.lib.stride_tricks.sliding_window_view(a, n, axis=1), axis=2)
    return out


def lag(a, n):
    out = np.full(a.shape, np.nan)
    out[:, n:] = a[:, :-n]
    return out


def kpis(o, h, l, c, v, btc):
    """{name: [coin, day]} known at that day's close; higher = better."""
    with np.errstate(all="ignore"):
        r = c / lag(c, 1) - 1
        m30, sd = c / lag(c, 30) - 1, rolling(r, 30, np.std)
        rb = np.repeat(r[btc:btc + 1], len(c), 0)
        beta = (rolling(r * rb, 30, np.mean) - rolling(r, 30, np.mean) * rolling(rb, 30, np.mean)) / rolling(rb, 30, np.var)
        return {"mom7": c / lag(c, 7) - 1, "mom30": m30, "mom90": c / lag(c, 90) - 1, "smooth": m30 / rolling(np.abs(r), 30, np.sum),
                "high": c / rolling(h, 30, np.max), "trend": c / rolling(c, 50, np.mean), "calm": -sd, "liquid": rolling(v, 30, np.mean),
                "nolotto": -rolling(r, 30, np.max), "rev1": -r, "resid": m30 - beta * m30[btc]}


def pct(a):
    """Percentile rank across the coins of each day, 0..1, NaN kept."""
    out = np.full(a.shape, np.nan)
    for t in range(a.shape[1]):
        i = np.flatnonzero(np.isfinite(a[:, t]))
        if len(i) >= 4:
            out[i, t] = np.argsort(np.argsort(a[i, t])) / (len(i) - 1)
    return out


def score(P, w):
    num = sum(x * np.nan_to_num(P[k] - 0.5) for k, x in w.items())
    den = sum(abs(x) * np.isfinite(P[k]) for k, x in w.items())
    with np.errstate(all="ignore"):
        return np.where(np.isfinite(P["mom30"]) & (den > 0), num / den, np.nan)


def build(bars, syms):
    """Everything the rules need, as [coin, day] known at the close of that day."""
    o, h, l, c, v = bars
    btc = syms.index("BTC/USD")
    K = kpis(*bars, btc)
    with np.errstate(all="ignore"):
        ma = {n: c > rolling(c, n, np.mean) for n in (20, 50, 100, 200)}
        G = {"none": np.isfinite(c), "BTC>50d": np.isfinite(c) & ma[50][btc], "coin>20d": ma[20], "coin>20d+BTC>50d": ma[20] & ma[50][btc],
             "BTC>100d": np.isfinite(c) & ma[100][btc]}
        B = {n: c > lag(rolling(h, n, np.max), 1) for n in (5, 10, 20, 40)}
        X = {n: c < lag(rolling(l, max(2, n // 2), np.min), 1) for n in B}
    return {"btc": btc, "P": {k: pct(x) for k, x in K.items()}, "G": G, "B": B, "X": X, "ma": ma}


def ranker(sc, gate, N, keep_n, every, lo):
    def want(t, held):
        g = gate[:, t - 1]
        if (t - lo) % every:
            return {i for i in held if g[i]}, []
        s = np.where(g, sc[:, t - 1], np.nan)
        i = np.argsort(-np.nan_to_num(s, nan=-9))[:int(np.isfinite(s).sum())]
        return set(i[:keep_n].tolist()), i[:N].tolist()
    return want


def breaker(b, x, gate, sc):
    def want(t, held):
        g = gate[:, t - 1]
        s = np.where(g & b[:, t - 1], sc[:, t - 1], np.nan)
        i = np.argsort(-np.nan_to_num(s, nan=-9))[:int(np.isfinite(s).sum())]
        return {j for j in held if not x[j, t - 1]}, i.tolist()
    return want


def scores(F, weights):
    """Every ranking a rule can name: the single KPIs, the equal-weight mix and the fitted mix."""
    return {**F["P"], "prior": score(F["P"], PRIOR), "fitted": score(F["P"], weights or PRIOR)}


def rule(v, F, S, lo):
    """want(t, held) of one rule: {"kind": "rank", score, N, keep, every, gate} or {"kind": "breakout", n, score, gate}."""
    if v["kind"] == "rank":
        return ranker(S[v["score"]], F["G"][v["gate"]], v["N"], v["keep"], v["every"], lo)
    return breaker(F["B"][v["n"]], F["X"][v["n"]], F["G"][v["gate"]], S[v["score"]])
