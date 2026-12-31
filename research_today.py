"""research.yml mode math_today: the rules both paused 5-minute bots have today, on the data and at the costs of research_math.py. A yardstick for the new
models, nothing is chosen from it (declared Dec 31 2026, before any result on this data was seen).

Trending bot: its five methods with their live settings, each day on the 10 best "day" picks (picks.py) of the 100 most traded companies of that month.
Small bot: its two methods on the ten newer companies with the busiest first five minutes against their own last 14 days, of the 100 most traded newer companies.
The engine is the bots' own (strategy.simulate), run without costs; then every order that crosses the gap pays half the measured gap of that stock and month at that
time of day plus 1 bp, as in research_math.py. Orders that wait for their price (limit entries, targets) pay nothing, as in the bots' backtest."""
from __future__ import annotations

import multiprocessing as mp
import time
import warnings
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np

import picks as P
import strategy as S
from intraday_data import BARS, FILE, GROUPS
from research_math import EXIT, KS, SLIP, SPLIT, START, gap_model, line

FREE = dict(slippage_bps=0.0, half_spread_bps=0.0, sec_fee_per_million=0.0, taf_per_share=0.0)
SETS = {"trend": [*S.LIVE_VARIANTS, "gapgo"], "small": [*S.SMALL_VARIANTS]}
D: dict = {}                                                                          # shared with the worker processes (fork)


def daily(z):
    """{name: [daily bar]} from the 5-minute bars, and the volume of every opening bar."""
    days = [date.fromordinal(int(x)) for x in z["days"]]
    o, h, low, c, v = (z["bars"][:, i] for i in range(5))
    seen = np.isfinite(c)
    first, last, every = seen.argmax(1), BARS - 1 - seen[:, ::-1].argmax(1), np.arange(len(c))
    top, bottom = np.nanmax(np.where(seen, h, -np.inf), 1), np.nanmin(np.where(seen, low, np.inf), 1)
    vol, out = np.nansum(np.where(seen, v, 0), 1), defaultdict(list)
    for r in np.lexsort((z["row_day"], z["row_name"])):
        if seen[r].any():
            out[str(z["names"][z["row_name"][r]])].append({"d": days[z["row_day"][r]], "o": float(o[r, first[r]]), "h": float(top[r]), "l": float(bottom[r]),
                                                           "c": float(c[every[r], last[r]]), "v": float(vol[r])})
    return out


def lists(z):
    """{group: {day: the bot's ten names}}"""
    days, names = [date.fromordinal(int(x)) for x in z["days"]], [str(s) for s in z["names"]]
    bars, months = daily(z), {tuple(int(v) for v in m): i for i, m in enumerate(z["months"])}
    spy = {b["d"]: b["c"] for b in bars["SPY"]}
    member = {g: [{names[j] for j in row if j >= 0} for row in z["list_" + g]] for g in ("trend", "small")}
    prep = {s: {b["d"]: (b, f) for b, f in zip(bars[s], P.features(bars[s], spy))} for s in set().union(*member["trend"]) if bars.get(s)}
    out = {"trend": {}, "small": {}}
    for before, d in zip(days, days[1:]):
        i = months.get((d.year, d.month))
        if i is not None and d.year >= START.year:
            out["trend"][d] = {r["sym"] for r in P.rank({s: prep[s] for s in member["trend"][i] if s in prep}, before, "day")[:10]}
    opening, past = defaultdict(dict), defaultdict(list)
    v0 = np.nan_to_num(z["bars"][:, 4, 0])
    for r in np.argsort(z["row_day"], kind="stable"):
        s = names[z["row_name"][r]]
        old = past[s][-14:]
        if len(old) >= 5 and sum(old) > 0:
            opening[days[z["row_day"][r]]][s] = float(v0[r]) * len(old) / sum(old)
        past[s].append(float(v0[r]))
    for d in days:
        i = months.get((d.year, d.month))
        if i is not None and d.year >= START.year:
            out["small"][d] = set(sorted((s for s in opening[d] if s in member["small"][i]), key=lambda s: -opening[d][s])[:10])
    return out


def rows_of(s, first, last):
    """5-minute bars of one name in the engine's format."""
    z, out = D["z"], []
    r = D["rows"][D["col"][s]]
    for i in r[(r[:, 0] >= first.toordinal()) & (r[:, 0] <= last.toordinal()), 1]:
        d = D["days"][z["row_day"][i]]
        t0, x = datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET), z["bars"][i]
        out += [{"dt": t0 + timedelta(minutes=5 * k), "end": t0 + timedelta(minutes=5 * k + 5), "day": d, **{n: float(x[j, k]) for j, n in enumerate("ohlcv")}}
                for k in np.flatnonzero(np.isfinite(x[3])).tolist()]
    return out


def wider(bars, minutes):
    out = []
    for b in bars:
        t = b["dt"] - timedelta(minutes=b["dt"].minute % minutes)
        if out and out[-1]["dt"] == t:
            a = out[-1]
            a["h"], a["l"], a["c"], a["v"] = max(a["h"], b["h"]), min(a["l"], b["l"]), b["c"], a["v"] + b["v"]
        else:
            out.append({**b, "dt": t, "end": t + timedelta(minutes=minutes)})
    return out


def year(job):
    """One bot, one year: {method: ({day: (gain before costs, costs)} as shares of its capital, number of trades)}."""
    g, y = job
    lo, hi = date(y, 1, 1), date(y, 12, 31)
    variants, sizes = (S.LIVE_VARIANTS, (5, 15)) if g == "trend" else (S.SMALL_VARIANTS, (5,))
    allowed = {d: v for d, v in D["lists"][g].items() if lo <= d <= hi}
    use, series, spy = defaultdict(set), {tf: {} for tf in sizes}, {}
    for d, v in allowed.items():
        for s in v:
            use[s].add(d)
    for s in ["SPY", *sorted(use)]:                                                    # name by name: with all indicators a year of bars would not fit into memory
        r = rows_of(s, lo - timedelta(days=45), hi)
        for tf in sizes:
            x = S.add_indicators([dict(b) for b in r] if tf == 5 else wider(r, tf)) if len(r) > 60 else []
            if s == "SPY":
                spy[tf] = x
            x = [b for b in x if b["day"] in use.get(s, ())]
            if x:
                series[tf][s] = x
    out = {}
    for key in SETS[g]:
        v = variants.get(key, {})
        tf = v.get("tf", 5)
        m = S.make(key, spy[tf], **v.get("cfg", {})) if g == "trend" else S.METHODS[key](spy[tf], **v["cfg"])
        if v.get("max_entries"):
            m.p.max_entries_per_day = v["max_entries"]
        m.allowed, m.p.costs = allowed, S.Costs(**FREE)
        res = S.simulate(series[tf], m, 100_000.0, days=(lo, hi))
        eq = [100_000.0] + [x for _, x in res["curve"]]
        cost, (half, tod) = defaultdict(float), D["gap"][g]
        for t in res["trades"]:
            a, b = datetime.fromisoformat(t["t0"]), datetime.fromisoformat(t["t1"])
            level = half[D["month"][a.year, a.month], D["col"][t["sym"]]]
            for when, px, waits in ((a, t["entry"], m.cfg["entry"] == "limit"), (b, t["exit"], t["reason"] == "target")):
                if not waits:
                    at = min((when.hour * 60 + when.minute - 570) / 5, EXIT)
                    cost[a.date().isoformat()] += t["qty"] * px * (level * np.interp(at, np.append(KS, EXIT), tod) + SLIP[g]) / 1e4
        out[key] = {d: (b / a - 1, cost.get(d, 0.0) / a) for (d, _), a, b in zip(res["curve"], eq, eq[1:])}, len(res["trades"])
    return out


def load(z):
    gaps = {g: gap_model(z, GROUPS.index(g), len(z["months"])) for g in SETS}
    order = np.lexsort((z["row_day"], z["row_name"]))
    cut = np.searchsorted(z["row_name"][order], np.arange(len(z["names"]) + 1))
    rows = [np.stack([z["days"][z["row_day"][order[a:b]]], order[a:b]], 1) for a, b in zip(cut, cut[1:])]
    D.update(z=z, gap=gaps, rows=rows, col={str(s): i for i, s in enumerate(z["names"])}, days=[date.fromordinal(int(x)) for x in z["days"]],
             month={tuple(int(v) for v in m): i for i, m in enumerate(z["months"])}, lists=lists(z))


def main():
    t0 = time.time()
    warnings.filterwarnings("ignore", "Mean of empty slice|All-NaN slice")
    z = np.load(FILE)
    load({k: z[k] for k in z.files})
    years = sorted({d.year for d in D["lists"]["trend"]})
    print(f"lists of {len(D['lists']['trend'])} days | {time.time()-t0:.0f}s", flush=True)
    jobs = [(g, y) for g in SETS for y in years]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        res = dict(zip(jobs, ex.map(year, jobs, chunksize=1)))
    for g, title in (("trend", "trending bot"), ("small", "small-company bot")):
        days = sorted(d for y in years for d in set.intersection(*(set(res[g, y][k][0]) for k in SETS[g])) if date.fromisoformat(d) >= START)
        late = np.array([date.fromisoformat(d) >= SPLIT for d in days])

        def show(name, x, trades):
            net = x[:, 0] - x[:, 1]
            print(f"TODAY {title}: {name} {trades:,} trades | after costs 2020-22 {line(net[~late])} | 2023-26 {line(net[late])} | before costs 2020-22 {line(x[~late, 0])} | 2023-26 {line(x[late, 0])} | "
                  f"cost {x[:, 1].mean()*1e4:.1f} bps a day | by year " + " ".join(f"{y}: {np.prod(1 + net[[d[:4] == str(y) for d in days]]) - 1:+.1%}" for y in years), flush=True)
        one = {k: np.array([res[g, int(d[:4])][k][0][d] for d in days]) for k in sorted(SETS[g])}
        n = {k: sum(res[g, y][k][1] for y in years) for k in one}
        for k, x in one.items():
            show(k, x, n[k])
        show("ALL ITS METHODS TOGETHER", np.mean(list(one.values()), 0), sum(n.values()))
    print(f"done | {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
