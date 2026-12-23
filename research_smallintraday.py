"""research.yml mode smallintraday: which intraday methods (5-minute bars only) work on the DAILY re-ranked top 10 of
the small-company screen?

1. For every session from START, rebuild the screen as of the previous close (small_caps.screen with the research
   weights) and take its top 10 — the list the small-company bot trades that day.
2. Fetch 5-minute bars only for those symbol-days (plus a few days before each run of days, for indicator warm-up).
3. Simulate all 20 intraday methods on 5-minute bars, restricted each day to that day's top 10, full cost model
   (3 bps per side), in two settings: the default settings and the "improved" settings (strategy.IMPROVED + the
   live variant settings, but always on 5-minute bars).
4. Choose on START → IS_END by Sharpe (>= 30 trades), report IS_END → today. Small companies have wider spreads than
   the 3 bps assumed, so a "costs x2" column shows how fragile each result is.
"""
from __future__ import annotations

import bisect
import json
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
import small_caps as SC
import strategy as S

START, IS_END = date(2026, 3, 2), date(2026, 9, 30)
WARM_DAYS = 6
W = {k: v for k, v in SC.DEFAULT_WEIGHTS.items() if k != "small"}
METHODS = ["orb", "sip", "v3", "mr", "ldm", "nm", "vwt", "gapgo", "gapfade", "bbmr", "squeeze", "macd", "ema", "donch",
           "vwapz", "drive", "rs", "pdh", "kelt", "st"]
MIN_TRADES = 30
# Stage 2 (optimisation), declared before the run: for the 3 best methods by in-sample Sharpe, each variant below
# that the method supports (settings it actually has) on 5-minute bars; best variant chosen in-sample only.
OPT_GRID = [{"stop_atr": 1.0}, {"stop_atr": 2.0}, {"stop_atr": 3.0}, {"rr": 1.5}, {"rr": 2.5}, {"rr": 3.0},
            {"entry": "limit"}, {"daily_trend": True}, {"rel_strength": True}, {"daily_trend": True, "rel_strength": True},
            {"max_entries_per_day": 1}, {"skip_lunch": True}, {"time_stop_min": 60}, {"time_stop_min": 120}]


def slim(m):
    keep = ("trades", "total_return", "gross_return", "cost_total", "sharpe", "profit_factor", "max_drawdown", "win_rate")
    return {k: (round(m[k], 5) if isinstance(m.get(k), float) else m.get(k)) for k in keep}


def fast_screen(daily, dates, firsts, names, spy, upto):
    """small_caps.screen with bisect slicing (same rules and KPIs)."""
    sd = [b["d"] for b in spy]
    i = bisect.bisect_right(sd, upto)
    sc = [b["c"] for b in spy[:i]]
    spy3 = sc[-1] / sc[-64] - 1 if len(sc) > 64 else 0.0
    cutoff = upto - timedelta(days=int(365.25 * SC.NEW_YEARS))
    rows = []
    for s, bars in daily.items():
        f = firsts.get(s)
        if not f or f < cutoff or f <= date(2016, 1, 31):
            continue
        j = bisect.bisect_right(dates[s], upto)
        b = bars[max(0, j - 260):j]
        k = SC.kpis(b, f, spy3, upto) if b else None
        if not k or k["price"] < SC.MIN_PRICE or k["liq"] < SC.MIN_DV:
            continue
        rows.append({"sym": s, **k})
    for key, _ in SC.KPIS:
        if key != "small":
            SC.percentiles(rows, key)
    rows.sort(key=lambda r: SC.score(r, W), reverse=True)
    return [r["sym"] for r in rows[:10]]


def make(key, spy, improved, extra=None):
    cfg = {**S.IMPROVED.get(key, {}), **S.LIVE_VARIANTS.get(key, {}).get("cfg", {})} if improved else {}
    return S.METHODS[key](spy, **{**cfg, **(extra or {})})


def supports(key, extra):
    """True when every setting of the variant exists for this method (shared filters always do)."""
    probe = S.METHODS[key](None)
    return all(k in probe.cfg or k in ("time_stop_min", "rr", "max_entries_per_day") for k in extra)


def main():
    t0 = time.time()
    today = datetime.now(timezone.utc).date()
    uni = SC.universe()
    names = {u["sym"]: u for u in uni}
    monthly = SC.chunked_bars(sorted(names), "1Month", "2016-01-01T00:00:00Z")
    firsts = {s: datetime.fromisoformat(r[0]["t"].replace("Z", "+00:00")).date() for s, r in monthly.items() if r}
    pool = [s for s, f in firsts.items() if f >= START - timedelta(days=int(365.25 * SC.NEW_YEARS) + 31) and f > date(2016, 1, 31)]
    raw = SC.chunked_bars(pool + ["SPY"], "1Day", (START - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    daily = {s: [{"d": datetime.fromisoformat(r["t"].replace("Z", "+00:00")).date(), "o": r["o"], "h": r["h"], "l": r["l"],
                  "c": r["c"], "v": r.get("v") or 0} for r in rows] for s, rows in raw.items()}
    spy_d = daily.pop("SPY")
    dates = {s: [b["d"] for b in v] for s, v in daily.items()}
    sess = [b["d"] for b in spy_d if b["d"] >= START]
    print(f"universe {len(uni)} | pool {len(pool)} | sessions {len(sess)} | {time.time()-t0:.0f}s", flush=True)
    top = {}
    for i, d in enumerate(sess):
        prev = [x["d"] for x in spy_d if x["d"] < d][-1]
        top[d] = fast_screen(daily, dates, firsts, names, spy_d, prev)
    syms = sorted({s for v in top.values() for s in v})
    print(f"daily top-10 lists built: {len(syms)} distinct symbols over {len(sess)} days | {time.time()-t0:.0f}s", flush=True)
    # 5-minute bars for each symbol's runs of top-10 days (plus warm-up)
    series = {}
    all_days = sorted(top)
    for s in syms:
        days_in = [d for d in all_days if s in top[d]]
        runs, cur = [], [days_in[0]]
        for d in days_in[1:]:
            if all_days.index(d) == all_days.index(cur[-1]) + 1:
                cur.append(d)
            else:
                runs.append(cur)
                cur = [d]
        runs.append(cur)
        rows = []
        for r in runs:
            a = r[0] - timedelta(days=WARM_DAYS + 3)
            try:
                got = A.bars([s], "5Min", f"{a.isoformat()}T00:00:00Z", end=f"{(r[-1] + timedelta(days=1)).isoformat()}T00:00:00Z")
                rows += got.get(s, [])
            except Exception as e:
                print(f"5-min {s}: {e}")
        seen, uniq = set(), []
        for x in sorted(rows, key=lambda x: x["t"]):
            if x["t"] not in seen:
                seen.add(x["t"])
                uniq.append(x)
        bars = S.to_bars(uniq, 5)
        if len(bars) > 80:
            series[s] = S.add_indicators(bars)
    spy5 = S.add_indicators(S.to_bars(A.bars(["SPY"], "5Min", f"{(START - timedelta(days=10)).isoformat()}T00:00:00Z")["SPY"], 5))
    print(f"5-min bars {sum(len(v) for v in series.values()):,} for {len(series)} symbols | {time.time()-t0:.0f}s", flush=True)
    allowed = {d: set(v) for d, v in top.items()}
    IS, OOS = (START, IS_END), (IS_END + timedelta(days=1), sess[-1])
    rows = []
    for key in METHODS:
        for improved in (False, True):
            if improved and not (S.IMPROVED.get(key) or S.LIVE_VARIANTS.get(key)):
                continue
            r = {"method": key, "settings": "improved" if improved else "default"}
            for label, span in (("is", IS), ("oos", OOS)):
                m = make(key, spy5, improved)
                m.allowed = allowed
                if key == "nm":
                    m.cfg["syms"] = syms
                    m.p.max_positions, m.p.max_notional_pct = 5, 0.20
                r[label] = slim(S.metrics(S.simulate(series, m, 100_000.0, days=span)))
                m2 = make(key, spy5, improved)
                m2.allowed = allowed
                m2.p.costs = S.Costs(slippage_bps=4.0, half_spread_bps=2.0)
                if key == "nm":
                    m2.cfg["syms"] = syms
                    m2.p.max_positions, m2.p.max_notional_pct = 5, 0.20
                r[label + "_x2"] = S.metrics(S.simulate(series, m2, 100_000.0, days=span))["total_return"]
            rows.append(r)
            print("RESULT " + json.dumps(r, default=str), flush=True)
            print(f"== {key:8s} {r['settings']:8s} IS {r['is']['total_return']*100:+7.2f}% (gross {r['is']['gross_return']*100:+6.2f}%, "
                  f"S {r['is']['sharpe'] or 0:5.2f}, {r['is']['trades']:4d} tr, x2 costs {r['is_x2']*100:+6.2f}%) | OOS "
                  f"{r['oos']['total_return']*100:+7.2f}% (S {r['oos']['sharpe'] or 0:5.2f}, {r['oos']['trades']:4d} tr, "
                  f"x2 {r['oos_x2']*100:+6.2f}%)", flush=True)
    ok = [r for r in rows if r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
    ok.sort(key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]), reverse=True)
    for r in ok[:8]:
        print(f"RANK {r['method']} {r['settings']}: IS {r['is']['total_return']*100:+.2f}% S{r['is']['sharpe']:.2f} | OOS "
              f"{r['oos']['total_return']*100:+.2f}% S{r['oos']['sharpe'] or 0:.2f} | x2 costs IS {r['is_x2']*100:+.2f}% OOS {r['oos_x2']*100:+.2f}%")
    # ---- stage 2: optimise the 3 best methods
    def run(key, improved, extra, span, costs=None):
        m = make(key, spy5, improved, extra)
        m.allowed = allowed
        if key == "nm":
            m.cfg["syms"] = syms
            m.p.max_positions, m.p.max_notional_pct = 5, 0.20
        if costs:
            m.p.costs = costs
        return S.metrics(S.simulate(series, m, 100_000.0, days=span))
    chosen, firsts_m = [], []
    for r in ok:                                     # best setting per method, then the 3 best methods
        if r["method"] not in [x["method"] for x in firsts_m]:
            firsts_m.append(r)
    for base in firsts_m[:3]:
        key, improved = base["method"], base["settings"] == "improved"
        cands = [({}, base["is"])]
        for extra in OPT_GRID:
            if not supports(key, extra):
                continue
            try:
                mi = run(key, improved, extra, IS)
            except Exception as e:
                print(f"   {key} {extra}: {e}")
                continue
            cands.append((extra, slim(mi)))
            print(f"OPT {key:8s} {base['settings']:8s} {json.dumps(extra):48s} IS {mi['total_return']*100:+7.2f}% S {mi['sharpe'] or 0:5.2f} "
                  f"{mi['trades']:4d} tr", flush=True)
        good = [c for c in cands if c[1]["trades"] >= MIN_TRADES and c[1]["sharpe"] is not None]
        best_extra, best_is = max(good, key=lambda c: (c[1]["sharpe"], c[1]["total_return"]))
        mo = run(key, improved, best_extra, OOS)
        mx = run(key, improved, best_extra, OOS, S.Costs(slippage_bps=4.0, half_spread_bps=2.0))
        chosen.append({"method": key, "settings": base["settings"], "extra": best_extra, "is": best_is, "oos": slim(mo),
                       "oos_x2": mx["total_return"]})
        print(f"OPTIMISED {key} {base['settings']} + {json.dumps(best_extra)}: IS {best_is['total_return']*100:+.2f}% "
              f"S{best_is['sharpe']:.2f} ({best_is['trades']} tr) | OOS {mo['total_return']*100:+.2f}% S{mo['sharpe'] or 0:.2f} "
              f"({mo['trades']} tr) | OOS x2 costs {mx['total_return']*100:+.2f}%", flush=True)
    print("CHOSEN " + json.dumps(chosen, default=str))
    print(f"positive IS: {sum(1 for r in ok if r['is']['total_return'] > 0)} | positive both: "
          f"{sum(1 for r in ok if r['is']['total_return'] > 0 and r['oos']['total_return'] > 0)} | done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
