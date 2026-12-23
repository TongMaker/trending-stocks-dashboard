"""research.yml mode smallcaps: which small-company KPIs actually pick winners? Walk-forward over monthly snapshots.

At the first session of each month from 2023-06 the small-company screen (small_caps.screen) is rebuilt exactly as it
would have looked that day (listed < 3 years before that day, price >= $2, IEX liquidity), then:
  * every KPI's information coefficient: the rank correlation between its percentile and the next month's return;
  * pre-declared score variants: buy the top 20, equal weight, hold one month, rebalance; 0.30% per side on the names
    that change (small-company spreads), against all candidates equal-weighted (no costs) and SPY.
Choose on 2023-06 → 2025-06 (in-sample) by the top 20's Sharpe of its monthly excess over all candidates; report
2025-07 → today (out-of-sample). Survivorship: Alpaca lists only stocks still trading, so delisted losers are missing
for every group alike (absolute returns are too high; the comparison between groups is what matters).
"""
from __future__ import annotations

import json
import math
import statistics as stt
import time
from datetime import date, datetime, timedelta, timezone

import small_caps as SC

IS_END, OOS_START, FIRST = date(2025, 6, 30), date(2025, 7, 1), date(2023, 6, 1)
TOP, COST = 20, 0.003
BASE = {k: w for k, w in SC.DEFAULT_WEIGHTS.items() if k != "small"}       # market cap is not known historically
VARIANTS = {
    "current default": BASE,
    "momentum only": {"mom6": 1, "rs": 1},
    "skip-month momentum": {"momx": 2, "trend": 1},
    "momentum + calm": {"momx": 2, "trend": 1, "lowvol": 2, "liq": 1},
    "pullback in uptrend": {"rev": 2, "trend": 2, "momx": 1},
    "calm + seasoned": {"lowvol": 2, "seasoned": 1, "liq": 1, "trend": 1},
    "quality trend": {"trend": 2, "high": 2, "lowvol": 1, "liq": 1},
    "liquid leaders": {"liq": 2, "rs": 1, "trend": 1, "lowvol": 1},
}
KEYS = [k for k, _ in SC.KPIS if k != "small"]


def spearman(a, b):
    n = len(a)
    if n < 10:
        return None
    ra = {i: r for r, i in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {i: r for r, i in enumerate(sorted(range(n), key=lambda i: b[i]))}
    d2 = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d2 / (n * (n * n - 1))


def close_on(bars, d):
    best = None
    for b in bars:
        if b["d"] <= d:
            best = b["c"]
        else:
            break
    return best


def summarize(rets, excess):
    if not rets:
        return {"months": 0}
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in rets:
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    m, sd = stt.mean(excess), (stt.stdev(excess) if len(excess) > 1 else 0)
    mr, sr = stt.mean(rets), (stt.stdev(rets) if len(rets) > 1 else 0)
    return {"months": len(rets), "total": eq - 1, "max_dd": mdd, "sharpe": mr / sr * math.sqrt(12) if sr else None,
            "excess_mean": m, "excess_sharpe": m / sd * math.sqrt(12) if sd else None,
            "hit": sum(1 for x in excess if x > 0) / len(excess)}


def main():
    t0 = time.time()
    today = datetime.now(timezone.utc).date()
    uni = SC.universe()
    names = {u["sym"]: {"name": u["name"], "exchange": u["exchange"]} for u in uni}
    monthly = SC.chunked_bars(sorted(names), "1Month", "2016-01-01T00:00:00Z")
    firsts = {s: datetime.fromisoformat(r[0]["t"].replace("Z", "+00:00")).date() for s, r in monthly.items() if r}
    pool = [s for s, f in firsts.items() if f >= FIRST - timedelta(days=int(365.25 * SC.NEW_YEARS) + 31) and f > date(2016, 1, 31)]
    print(f"universe {len(uni)} | listed since {FIRST.year - SC.NEW_YEARS}: {len(pool)} | {time.time()-t0:.0f}s", flush=True)
    raw = SC.chunked_bars(pool + ["SPY"], "1Day", (FIRST - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    daily = {s: [{"d": datetime.fromisoformat(r["t"].replace("Z", "+00:00")).date(), "o": r["o"], "h": r["h"], "l": r["l"],
                  "c": r["c"], "v": r.get("v") or 0} for r in rows] for s, rows in raw.items()}
    spy = daily.pop("SPY")
    sess = [b["d"] for b in spy]
    starts = [d for i, d in enumerate(sess) if d >= FIRST and (i == 0 or d.month != sess[i - 1].month)]
    print(f"daily bars {sum(len(v) for v in daily.values()):,} | {len(starts)} monthly snapshots | {time.time()-t0:.0f}s", flush=True)
    snaps = []
    for t, t_next in zip(starts, starts[1:] + [sess[-1]]):
        if t_next <= t:
            continue
        rows = SC.screen(daily, firsts, names, spy, t, t)
        for r in rows:
            c1 = close_on(daily[r["sym"]], t_next)
            r["fwd"] = c1 / r["price"] - 1 if c1 else None
        rows = [r for r in rows if r["fwd"] is not None]
        if len(rows) < 10:
            continue
        s0, s1 = close_on(spy, t), close_on(spy, t_next)
        snaps.append({"t": t, "t_next": t_next, "rows": rows, "spy": s1 / s0 - 1})
    print(f"snapshots built: {len(snaps)}, candidates per month {min(len(s['rows']) for s in snaps)}–"
          f"{max(len(s['rows']) for s in snaps)} | {time.time()-t0:.0f}s", flush=True)
    span = lambda s: "is" if s["t"] <= IS_END else "oos"
    # ---- KPI information coefficients
    ic = {k: {"is": [], "oos": []} for k in KEYS}
    for s in snaps:
        f = [r["fwd"] for r in s["rows"]]
        for k in KEYS:
            v = spearman([r["pct"].get(k, 50) for r in s["rows"]], f)
            if v is not None:
                ic[k][span(s)].append(v)
    print("KPI information coefficient (rank correlation with next month's return; mean, t-stat):")
    is_ic = {}
    for k in KEYS:
        row = []
        for sp in ("is", "oos"):
            xs = ic[k][sp]
            m = stt.mean(xs) if xs else 0
            tt = m / (stt.stdev(xs) / math.sqrt(len(xs))) if len(xs) > 2 and stt.stdev(xs) else 0
            row.append(f"{sp.upper()} {m:+.3f} (t {tt:+.1f}, {len(xs)} mo)")
            if sp == "is":
                is_ic[k] = m
        print(f"IC {k:9s} {dict(SC.KPIS)[k]:34s} | " + " | ".join(row), flush=True)
    fitted = {k: round(v / max(is_ic.values()) * 3, 2) for k, v in is_ic.items() if v > 0.01}
    variants = {**VARIANTS, "IC-weighted (fit on in-sample)": fitted}
    # ---- portfolios
    results = []
    for name, W in variants.items():
        rets = {"is": [], "oos": []}
        exc = {"is": [], "oos": []}
        bench = {"is": [], "oos": []}
        prev = set()
        for s in snaps:
            rows = sorted(s["rows"], key=lambda r: SC.score(r, W), reverse=True)
            top = rows[:TOP]
            if len(top) < 5:
                continue
            held = {r["sym"] for r in top}
            turnover = len(held - prev) / len(held) if prev else 1.0
            prev = held
            r_top = sum(r["fwd"] for r in top) / len(top) - 2 * COST * turnover
            r_all = sum(r["fwd"] for r in s["rows"]) / len(s["rows"])
            sp = span(s)
            rets[sp].append(r_top)
            exc[sp].append(r_top - r_all)
            bench[sp].append(r_all)
        res = {"variant": name, "weights": W, **{sp: summarize(rets[sp], exc[sp]) for sp in ("is", "oos")}}
        results.append(res)
        print("RESULT " + json.dumps(res, default=str), flush=True)
        f = lambda m: (f"total {m['total']*100:+7.1f}%, Sharpe {m['sharpe'] or 0:5.2f}, excess {m['excess_mean']*100:+5.2f}%/mo "
                       f"(S {m['excess_sharpe'] or 0:5.2f}), beat all {m['hit']*100:3.0f}%, DD {m['max_dd']*100:6.1f}%")
        print(f"== {name:32s} IS {f(res['is'])} | OOS {f(res['oos'])}", flush=True)
    for sp in ("is", "oos"):
        allr = [sum(r["fwd"] for r in s["rows"]) / len(s["rows"]) for s in snaps if span(s) == sp]
        spyr = [s["spy"] for s in snaps if span(s) == sp]
        a, b = summarize(allr, [0] * len(allr)), summarize(spyr, [0] * len(spyr))
        print(f"BENCH {sp}: all candidates EW total {a['total']*100:+.1f}% Sharpe {a['sharpe'] or 0:.2f} DD {a['max_dd']*100:.1f}% | "
              f"SPY total {b['total']*100:+.1f}% Sharpe {b['sharpe'] or 0:.2f}")
    best = max(results, key=lambda r: (r["is"].get("excess_sharpe") or -9))
    print(f"CHOSEN (in-sample excess Sharpe): {best['variant']} {best['weights']} | IS excess "
          f"{best['is']['excess_mean']*100:+.2f}%/mo | OOS excess {best['oos']['excess_mean']*100:+.2f}%/mo, "
          f"beat all {best['oos']['hit']*100:.0f}% of months")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
