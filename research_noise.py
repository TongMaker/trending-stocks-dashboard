"""research.yml mode math_noise: the one rule that stood out in research_math.py, tested on prices nobody here has looked at.

Seen on Dec 31 2026 (run 52975793923), as one of 12 published rule-and-fund pairs printed there: the "noise area" rule (Zarattini, Aziz, Barbon, May 2024) on the
Nasdaq fund QQQ earned money after costs in each of the nine years 2018-2026. On SPY it has earned nothing since it was published, on IWM it lost. The authors named
QQQ themselves (Aug 2024). The rule: every half hour from 10:00 to 15:30, long while the price is above both the usual distance from the open (average of the last
14 days at that time of day, counted from the higher of open and last close) and the day's average price (VWAP); short below both the other way round; else out.
Everything is closed at 15:55, nothing is held overnight.

Declared before the run. The rule may be proposed to the user as a paper bot if QQQ, always after costs and with 100% of the money, meets all of these:
 A. earns money in 2016-2017, two years whose intraday prices no study of this project has read (Alpaca's full-market prices begin in Jan 2016);
 B. has t >= 3.0 over 2016-2026 together (5% shared by the 12 pairs would need 2.9);
 C. beats at least 99% of 1,000 runs with its positions on the wrong days, and as many with a coin toss for the direction of every day;
 D. still earns with costs x 3, and keeps at least half of its gain when every order is filled five minutes late;
 E. pays at most 1.5 bps per order at real quotes 5 and 60 seconds after the decision, price drift included (the test charges about 0.7);
 F. keeps at least 75% of its gain when it decides on the prices of the IEX exchange, which are all that a bot on the free data plan sees in time (since Aug 2020).
Printed for understanding only: the same rule on all 40 funds, its neighbours (other averages, bands, times), long and short apart, and the version sized by risk."""
from __future__ import annotations

import os
import random
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import numpy as np

import alpaca_api as A
import research_math as R
from intraday_data import BARS, ET, FILE, FUNDS, MOMENTS, sessions, slots, utc

EARLY, MINE, LIVE = "noise.npz", "QQQ", ("QQQ", "SPY")


def pace():
    """Seconds between two requests: 140 a minute at night, 30 a minute while the market is open, because the live bots share the limit of 200."""
    now = datetime.now(ET)
    return 2.0 if now.weekday() < 5 and 565 <= now.hour * 60 + now.minute < 962 else .42


def fetch(until):
    """5-minute bars of the 40 funds 2016-2017 (full market) and of QQQ and SPY since Aug 2020 (IEX only): {name: array}."""
    get = lambda url: A.patient(url, pace())
    out = {}
    for label, names, feed, start, end in (("early", FUNDS, "sip", "2016-01-04", "2017-12-29"), ("iex", list(LIVE), "iex", "2020-08-03", until)):
        cal = sessions(end, start)
        step = 1 if feed == "sip" else 20                                            # sessions per request

        def one(i):
            part = cal[i:i + step]
            got = A._pages("/v2/stocks/bars", names, get, timeframe="5Min", start=utc(part[0][0], 570), end=utc(part[-1][0], 955), adjustment="split", feed=feed)
            return np.stack([np.stack([slots(d, [r for r in got.get(s, []) if r["t"][:10] == utc(d, 570)[:10]], n) for s in names]) for d, n in part])
        with ThreadPoolExecutor(4) as ex:
            bars = np.concatenate(list(ex.map(one, range(0, len(cal), step))))
        out.update({label + "_days": np.array([d.toordinal() for d, _ in cal]), label + "_bars_of": np.array([n for _, n in cal]), label + "_bars": bars})
        print(f"{label}: {len(cal)} sessions {cal[0][0]} - {cal[-1][0]}, bars there {np.isfinite(bars[:, :, 3]).mean():.1%}", flush=True)
    return out


def as_group(days, bars_of, names, bars, half):
    """A Group of research_math.py from bars[day, fund, 5, 78]; half(fund, month) = half the gap in bps, the same all day."""
    ds = [date.fromordinal(int(x)) for x in days]
    months = sorted({(d.year, d.month) for d in ds})
    n = len(names)
    listed = np.full((len(months), 100), -1, np.int32)
    listed[:, :n] = np.arange(n)
    at = np.array([(0, m, k, j) for m in range(len(months)) for k in range(len(MOMENTS)) for j in range(n)], np.int32)
    keep = np.isfinite(bars[:, :, 3]).any(2)
    row_day, row_name = np.nonzero(keep)
    z = {"days": np.asarray(days), "bars_of": np.asarray(bars_of), "names": np.array(names), "row_day": row_day.astype(np.int32), "row_name": row_name.astype(np.int32),
         "bars": bars[keep], "months": np.array(months), "list_fund": listed, "quote_at": at, "quote": np.array([half(j, months[m]) for _, m, _, j in at], np.float32)}
    M = R.Market(z)
    return R.Group(M, z, "fund")


def late_gain(G, j, p, bars=1):
    """Gain per day before costs when every order is filled `bars` five-minute bars later (the exit at 15:55 stays)."""
    flat = np.flatnonzero(G.i == j)
    px = G.M.px[G.rows[flat]][:, np.append(np.minimum(R.KS + bars, R.EXIT), R.EXIT)]
    step = np.zeros((G.D, R.K))
    step[G.d[flat]] = np.nan_to_num(px[:, 1:] / px[:, :-1] - 1)
    return (np.where(np.isfinite(G.step[:, j]), p, 0) * step).sum(1)


def orders(p):
    """[(day, time index, -2..2)] every change of position, K = the exit at 15:55."""
    turn = np.diff(np.concatenate([np.zeros((len(p), 1)), p, np.zeros((len(p), 1))], 1), axis=1)
    d, q = np.nonzero(turn)
    return [(int(a), int(b), float(turn[a, b])) for a, b in zip(d, q)]


def quoted(G, j, p, sample=250):
    """What real orders would have paid against the price the test uses, bps per order: 5 and 60 seconds after the decision, last 250 sessions."""
    M, name = G.M, G.M.names[G.who[-1, j]]
    ask = [o for o in orders(p) if o[0] >= len(p) - 250]
    ask = random.Random(4).sample(ask, min(sample, len(ask)))

    def one(o):
        d, q, side = o
        minute = 570 + 5 * int(np.append(R.KS, R.EXIT)[q])
        ref = float(M.px[M.row[M.names.index(name), d], (minute - 570) // 5])
        out = [side]
        for sec in (5, 60):
            j_ = A.patient(A.DATA + "/v2/stocks/quotes" + A._q({"symbols": name, "start": utc(M.date[d], minute, sec), "end": utc(M.date[d], minute, sec + 2), "feed": "sip", "limit": 200}), pace())
            v = [(x["bp"], x["ap"]) for x in (j_.get("quotes") or {}).get(name) or [] if x["ap"] >= x["bp"] > 0]
            b, a = np.median(v, axis=0) if v else (np.nan, np.nan)
            out += [np.sign(side) * ((a if side > 0 else b) / ref - 1) * 1e4, 1e4 * (a - b) / (a + b)]
        return out
    with ThreadPoolExecutor(4) as ex:
        x = np.array(list(ex.map(one, ask)))
    w = np.abs(x[:, 0])

    def mean_of(k):
        ok = np.isfinite(x[:, k])
        return float((w * x[:, k])[ok].sum() / w[ok].sum())
    show = lambda k: f"{mean_of(k):+.2f} bps an order (+- {np.nanstd(x[:, k]) / len(x) ** .5:.2f}, median {np.nanmedian(x[:, k]):+.2f}), half the gap {np.nanmean(x[:, k + 1]):.2f}"
    print(f"QUOTES {name}: {len(x)} orders of the last 250 sessions, {int(np.isnan(x[:, 1]).sum())} without a quote | 5 seconds after the decision {show(1)} | 60 seconds {show(3)}", flush=True)
    return [mean_of(1), mean_of(3)]


def total(x):
    return float(np.prod(1 + x) - 1)


def main():
    t0 = time.time()
    warnings.filterwarnings("ignore", "Mean of empty slice|All-NaN slice")
    z = np.load(FILE)
    z = {k: z[k] for k in z.files}
    M = R.Market(z)
    G = R.Group(M, z, "fund")
    if not os.path.exists(EARLY):
        np.savez(EARLY, **fetch(M.date[-1].isoformat()))
    e = np.load(EARLY)
    col = {M.names[k]: i for i, k in enumerate(G.who[-1]) if k >= 0}
    first = {f: np.nanmedian(G.half_gap[:12, M.names.index(f)]) * np.nanmedian(M.open[M.row[M.names.index(f), :250]]) for f in FUNDS}     # gap in money, 2018
    price = np.nanmedian(np.where(np.isfinite(e["early_bars"][:, :, 3]), e["early_bars"][:, :, 3], np.nan), axis=(0, 2))
    early = as_group(e["early_days"], e["early_bars_of"], FUNDS, e["early_bars"], lambda j, m: first[FUNDS[j]] / price[j])                   # the same gap in money at the price then
    print("half gap 2016-17, bps: " + ", ".join(f"{f} {np.nanmedian(early.half_gap[:, FUNDS.index(f)]):.2f}" for f in R.TWELVE) + f" | {time.time()-t0:.0f}s", flush=True)

    # one fund after the other, both periods
    book, rows = {}, []
    for f in FUNDS:
        p0, lev0, _ = R.noise_area(early, FUNDS.index(f))
        p1, lev1, _ = R.noise_area(G, col[f])
        g0, c0 = R.fund_result(early, FUNDS.index(f), p0)
        g1, c1 = R.fund_result(G, col[f], p1)
        live = np.array([d >= date(2018, 3, 1) for d in M.date])                       # the first weeks of 2018 have no 14 days before them in this file
        book[f] = dict(p0=p0, p1=p1, g0=g0, c0=c0, g1=g1, c1=c1, lev0=lev0, lev1=lev1, live=live)
        a, b = g0 - c0, (g1 - c1)[live]
        rows.append((R.tstat(np.concatenate([a, b])), f"  {f:5s} 2016-17 {total(a):+6.1%} (S {float(R.sharpe(a)):+.2f}) | 2018-26 {total(b):+7.1%} (S {float(R.sharpe(b)):+.2f}) | together t {R.tstat(np.concatenate([a, b])):+.2f}"
                     f" | before costs S {float(R.sharpe(np.concatenate([g0, g1[live]]))):+.2f} | cost {np.concatenate([c0, c1[live]]).mean()*1e4:.1f} bps a day"))
    print("ALL FUNDS, the same rule, best first:")
    for _, t in sorted(rows, key=lambda r: -r[0]):
        print(t, flush=True)
    b = book[MINE]
    dates = [date.fromordinal(int(x)) for x in e["early_days"]] + [d for d, k in zip(M.date, b["live"]) if k]
    join = lambda k0, k1: np.concatenate([k0, k1[b["live"]]])
    gain, cost = join(b["g0"], b["g1"]), join(b["c0"], b["c1"])
    net, old = gain - cost, np.array([d.year < 2018 for d in dates])
    years = np.array([d.year for d in dates])
    print(f"{MINE} | 2016-17 {R.line(net[old])} | 2016-26 {R.line(net)} | before costs {R.line(gain)} | by year " + " ".join(f"{y}: {total(net[years == y]):+.1%}" for y in np.unique(years)), flush=True)
    ok = {"A money in 2016-17": total(net[old]) > 0, "B t >= 3.0": R.tstat(net) >= 3.0}
    # C: wrong days, coin toss
    j0, j1 = FUNDS.index(MINE), col[MINE]
    P = np.concatenate([b["p0"], b["p1"][b["live"]]])
    stepx = np.nan_to_num(np.concatenate([early.step[:, j0], G.step[b["live"], j1]]))
    costx = np.nan_to_num(np.concatenate([np.c_[early.cost[:, j0], early.cost_out[:, j0]], np.c_[G.cost[:, j1], G.cost_out[:, j1]][b["live"]]]))

    def run(p):
        turn = np.abs(np.diff(np.concatenate([np.zeros((len(p), 1)), p, np.zeros((len(p), 1))], 1), axis=1))
        return (p * stepx).sum(1) - (turn * costx).sum(1)
    rng = np.random.default_rng(11)
    full = np.flatnonzero((stepx != 0).any(1))
    wrong, coin = [], []
    for _ in range(1000):
        q = P.copy()
        q[full] = P[rng.permutation(full)]
        wrong.append(total(run(q)))
        coin.append(total(run(P * rng.choice([-1, 1], len(P))[:, None])))
    real = total(run(P))
    print(f"RANDOM: real {real:+.1%} | on wrong days median {np.median(wrong):+.1%}, best {max(wrong):+.1%}, beaten {np.mean(np.array(wrong) < real):.1%} | coin toss median {np.median(coin):+.1%}, best {max(coin):+.1%}, beaten {np.mean(np.array(coin) < real):.1%}", flush=True)
    ok["C better than chance"] = min(np.mean(np.array(wrong) < real), np.mean(np.array(coin) < real)) >= .99
    # D: dearer, later
    late = [join(late_gain(early, j0, b["p0"], n), late_gain(G, j1, b["p1"], n)) - cost for n in (1, 2, 3)]
    print(f"COSTS x 1.5 {R.line(gain - 1.5 * cost)} | x 3 {R.line(gain - 3 * cost)} | FILLED 5 minutes late {R.line(late[0])} | 10 minutes {R.line(late[1])} | 15 minutes {R.line(late[2])}", flush=True)
    ok["D dearer and later"] = total(gain - 3 * cost) > 0 and np.log1p(total(late[0])) >= .5 * np.log1p(total(net))
    # E: real quotes
    paid = quoted(G, j1, b["p1"])
    ok["E real quotes"] = max(paid) <= 1.5
    # F: decided on IEX prices, filled at the full market
    x = as_group(e["iex_days"], e["iex_bars_of"], list(LIVE), e["iex_bars"], lambda j, m: .3)
    px, _, _ = R.noise_area(x, 0)
    where = {int(d): i for i, d in enumerate(M.days)}
    seen = np.zeros_like(b["p1"])
    for i, d in enumerate(e["iex_days"]):
        if int(d) in where:
            seen[where[int(d)]] = px[i]
    since = np.array([d >= date(2020, 9, 1) for d in M.date])
    gi, ci = R.fund_result(G, j1, seen)
    same = (seen == b["p1"])[since & (M.bars_of == BARS)].mean()
    print(f"IEX prices since Sep 2020: same position in {same:.1%} of the half hours | decided on IEX {R.line((gi - ci)[since])} | on the full market {R.line((b['g1'] - b['c1'])[since])}", flush=True)
    ok["F on IEX prices"] = np.log1p(total((gi - ci)[since])) >= .75 * np.log1p(total((b["g1"] - b["c1"])[since]))
    print(f"RESULT {MINE} noise area: {'PASS' if all(ok.values()) else 'no pass'}: " + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in ok.items()), flush=True)

    # for understanding only
    held = P != 0
    n_orders = np.abs(np.diff(np.concatenate([np.zeros((len(P), 1)), P, np.zeros((len(P), 1))], 1), axis=1)).sum() / len(P)
    print(f"IN USE: long {np.mean(P > 0):.0%} of the time, short {np.mean(P < 0):.0%}, out {1 - held.mean():.0%} | {n_orders:.1f} orders a day | days with a position {held.any(1).mean():.0%} | best day {net.max():+.1%}, worst {net.min():+.1%}", flush=True)
    for label, side in (("long only", 1), ("short only", -1)):
        q = np.where(P == side, P, 0)
        print(f"  {label}: {R.line(run(q))}", flush=True)
    lev = join(b["lev0"], b["lev1"])
    print(f"SIZED to 2% risk, at most 4 x (average {lev[lev > 0].mean():.1f} x): {R.line(net * lev)} | by year " + " ".join(f"{y}: {total((net * lev)[years == y]):+.1%}" for y in np.unique(years)), flush=True)
    print(f"SIZED to 1% risk, at most 2 x: {R.line(net * np.minimum(lev / 2, 2))}", flush=True)
    day = np.nan_to_num(np.concatenate([early.M.on[early.M.row[j0]] + early.M.daymove[early.M.row[j0]], (M.on + M.daymove)[M.row[M.names.index(MINE)]][b["live"]]]))
    print(f"NEXT TO THE MARKET: correlation with {MINE} from close to close {np.corrcoef(net, day)[0, 1]:+.2f} | on its 10% worst days {net[day <= np.quantile(day, .1)].mean()*1e4:+.0f} bps, 10% best {net[day >= np.quantile(day, .9)].mean()*1e4:+.0f} bps, the rest "
          f"{net[(day > np.quantile(day, .1)) & (day < np.quantile(day, .9))].mean()*1e4:+.1f} bps | holding {MINE}: {R.line(np.expm1(day))}", flush=True)
    for label, kw in ([(f"average of {n} days", dict(last=n)) for n in (5, 10, 14, 20)] + [(f"band x {w}", dict(width=w)) for w in (.5, .75, 1.25, 1.5)]
                      + [("without the day's average price", dict(vwap=False)), ("looked at every hour", dict(times=range(1, R.K, 2))), ("from 10:30", dict(times=range(2, R.K))), ("no new look after 14:00", dict(times=range(1, 10)))]):
        parts = []
        for H, j in ((early, j0), (G, j1)):
            g, c = R.fund_result(H, j, R.noise_area(H, j, **kw)[0])
            parts.append((g - c)[b["live"]] if H is G else g - c)
        print(f"  neighbour, {label}: 2016-17 {total(parts[0]):+.1%} S {float(R.sharpe(parts[0])):+.2f} | 2018-26 {total(parts[1]):+.1%} S {float(R.sharpe(parts[1])):+.2f}", flush=True)
    print(f"done | {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
