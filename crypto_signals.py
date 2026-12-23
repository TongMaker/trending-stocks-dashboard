"""Signals and coin lists of the crypto bot: one implementation for the research (research_crypto.py) and the live paper
bot (crypto_trader.py). Arrays of bars are (n, 5) = open, high, low, close, volume, gap-free, starting at a UTC midnight."""
from __future__ import annotations

import math

import numpy as np

TAKER, MAKER, SLOTS = 0.0025, 0.0015, 5                 # Alpaca fee tier 1 per side; equal slots
STABLE = {"USDT", "USDC", "USDG", "DAI", "PYUSD", "USD1", "RLUSD", "PAXG", "XAUT"}
DAY = 288                                              # 5-minute bars per UTC day


def stop_frac(sd):
    return min(0.15, max(0.01, sd))


def tenmin(x):
    q = x[:len(x) // 2 * 2].reshape(-1, 2, 5)
    return np.stack([q[:, 0, 0], q[:, :, 1].max(1), q[:, :, 2].min(1), q[:, 1, 3], q[:, :, 4].sum(1)], 1)


def ema(x, n):
    """EMA that starts at the first finite value."""
    out, k, e = np.full(len(x), np.nan), 2 / (n + 1), math.nan
    for i, v in enumerate(x.tolist()):
        if v == v:
            e = v if e != e else e + k * (v - e)
        out[i] = e
    return out


def roll(x, n, f):
    """Rolling max / min / mean over the last n values, the current one included."""
    if f == "mean":
        c = np.cumsum(np.nan_to_num(np.insert(x, 0, 0.0)))
        r = np.full(len(x), np.nan)
        r[n - 1:] = (c[n:] - c[:-n]) / n
    else:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        r = np.full(len(x), np.nan)
        for a in range(0, len(w), 20000):
            r[n - 1 + a:n - 1 + a + len(w[a:a + 20000])] = (w[a:a + 20000].max(1) if f == "max" else w[a:a + 20000].min(1))
    r[:np.argmax(~np.isnan(x)) + n] = np.nan
    return r


def lag(x, n=1):
    return np.concatenate([np.full(n, np.nan), x[:-n]])


def signals(x, tf):
    """{method: (enter, exit, stop distance as a fraction)} — booleans at bar closes. Lengths are in hours."""
    o, h, l, c, v = x.T
    H = 60 // tf
    d = 24 * H
    tr = np.maximum(h, lag(c)) - np.minimum(l, lag(c))
    atr = ema(tr, 14 * H // 4) / c                                     # ~3.5-hour ATR
    out = {}
    up = lambda a, b: (a > b) & (lag(a) <= lag(b))
    for hrs in (4, 12, 24):
        hi, lo = lag(roll(h, hrs * H, "max")), lag(roll(l, hrs * H // 2, "min"))
        out[f"breakout {hrs}h"] = (up(c, hi) | ((c > hi) & (lag(c) <= hi)), c < lo, 4 * atr)
    for a, b in ((2, 8), (6, 24)):
        ea, eb = ema(c, a * H), ema(c, b * H)
        out[f"EMA {a}h/{b}h"] = (up(ea, eb), ea < eb, 4 * atr)
    ref = float(np.nanmedian(c))                                       # scale only (the live arrays end in NaN)
    for hrs, z in ((4, 2.5), (12, 3.0)):
        m = roll(c, hrs * H, "mean")
        sd = np.sqrt(np.maximum(roll((c / ref) ** 2, hrs * H, "mean") - (m / ref) ** 2, 0)) * ref
        out[f"dip {hrs}h {z}sd"] = ((c < m - z * sd) & (lag(c) >= lag(m - z * sd)), c > m, 5 * atr)
    day = np.arange(len(c)) // d
    first = day * d
    cv = np.insert(np.cumsum(np.nan_to_num(v)), 0, 0)
    cp = np.insert(np.cumsum(np.nan_to_num(v * (h + l + c) / 3)), 0, 0)
    vol = cv[1:] - cv[first]
    vwap = np.where(vol > 0, (cp[1:] - cp[first]) / np.where(vol > 0, vol, 1), c)
    late = np.arange(len(c)) % d >= H
    out["VWAP cross"] = (up(c, vwap * 1.003) & late, c < vwap * 0.997, 4 * atr)
    nd = len(c) // d
    dh, dl = h[:nd * d].reshape(nd, d).max(1), l[:nd * d].reshape(nd, d).min(1)
    rng = np.concatenate([[np.nan], (dh - dl)[:-1]])[day]              # yesterday's range (Larry Williams)
    eod = np.arange(len(c)) % d == d - 1
    for k in (0.5, 0.8):
        lvl = o[first] + k * rng
        out[f"range breakout {k}"] = (up(c, lvl) & ~eod, eod, 5 * atr)
    r1 = c / lag(c, d) - 1
    out["24h momentum"] = ((r1 > 0.03) & (lag(r1) <= 0.03), r1 < 0, 5 * atr)
    ma = roll(c, 20 * d, "mean")
    return out, c > ma


def lists(data, days):
    """{rule: {coin: bool per day}} — five coins a day, ranked on data up to the previous UTC close."""
    syms = list(data)
    close = np.stack([data[s][DAY - 1::DAY, 3][:days] for s in syms])
    dvol = np.stack([(data[s][:days * DAY, 4] * data[s][:days * DAY, 3]).reshape(days, DAY).sum(1) for s in syms])
    hi = np.stack([data[s][:days * DAY, 1].reshape(days, DAY).max(1) for s in syms])
    lo = np.stack([data[s][:days * DAY, 2].reshape(days, DAY).min(1) for s in syms])
    rng = (hi - lo) / close
    out = {}

    def top(score, name):
        m = np.zeros((len(syms), days), bool)
        for t in range(31, days):
            x = score(t)                                               # uses days <= t-1
            ok = np.flatnonzero(np.isfinite(x))
            m[ok[np.argsort(-x[ok])][:SLOTS], t] = True
        out[name] = {s: m[i] for i, s in enumerate(syms)}
    with np.errstate(all="ignore"):
        top(lambda t: np.where(np.isfinite(close[:, t - 30]), np.nan_to_num(dvol[:, t - 30:t]).mean(1), np.nan), "most traded")
        top(lambda t: close[:, t - 1] / close[:, t - 8] - 1, "strongest 7 days")
        top(lambda t: close[:, t - 1] / close[:, t - 31] - 1, "strongest 30 days")
        top(lambda t: rng[:, t - 14:t].mean(1), "widest daily range")
        top(lambda t: (close[:, t - 1] / close[:, t - 31] - 1) / rng[:, t - 30:t].mean(1), "smoothest 30-day rise")
    out["all coins"] = {s: np.ones(days, bool) for s in syms}
    return out, syms
