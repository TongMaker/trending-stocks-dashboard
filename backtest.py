"""Backtest every method over the last year with the full cost model -> backtest.json.

Intraday universe: the trending stocks the live bot trades — each day's top-10 Day-trade picks (picks.py), known
at the previous close, so there is no look-ahead (today's most-active list would bias the test toward stocks that
already moved). Bars: 5-minute IEX bars, regular session. Benchmark: SPY buy-and-hold with the
same costs. Each method starts with the same capital and runs independently.

  python backtest.py            # always recompute
  python backtest.py --if-stale # reuse today's result from the Space's data.json when present
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import alpaca_api as A
import strategy as S
from common import write_json

BASKET = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX"]
DAYS = int(os.environ.get("BACKTEST_DAYS") or min(730, max(365, (datetime.now(timezone.utc) - datetime(2025, 12, 24, tzinfo=timezone.utc)).days)))      # from the first tuned day on
CAPITAL = 100_000.0
SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")
VERSION = 15  # bump when the backtest output format or rules change, to force a recompute


def monthly(curve, capital):
    out, prev, cur_m, last = [], capital, None, None
    for d, e in curve:
        m = d[:7]
        if cur_m and m != cur_m:
            out.append({"m": cur_m, "r": last / prev - 1})
            prev = last
        cur_m, last = m, e
    if cur_m:
        out.append({"m": cur_m, "r": last / prev - 1})
    return out


def slim(m):
    keep = ("trades", "total_return", "gross_return", "cost_total", "sharpe", "profit_factor", "max_drawdown", "win_rate")
    return {k: (round(m[k], 5) if isinstance(m[k], float) else m[k]) for k in keep}


def pack(key, name, res, live=False, **extra):
    m = S.metrics(res)
    return {"key": key, "name": name, "live": live, "metrics": m, **extra,
            "curve": {"d": [d for d, _ in res["curve"]], "e": [round(e, 2) for _, e in res["curve"]]},
            "monthly": monthly(res["curve"], res["capital"]),
            "recent": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()}
                       for t in res["trades"][-12:]]}


def run(live_keys=("orb",)):
    """The live intraday methods on the trending stocks (day picks, top 10, previous close), full costs."""
    import picks as P
    import swing as W
    t0 = time.time()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=DAYS)
    rawd = A.bars(sorted(set(P.UNIVERSE) | {"SPY"}), "1Day", (start - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in rawd.items()}
    prep = P.prepare(daily, P.UNIVERSE)
    trending = P.allowed_by_day(prep, sorted(b["d"] for b in daily["SPY"]), "day", 10)
    ever = sorted({s for d, v in trending.items() if d >= start.date() for s in v})
    raw = A.bars(ever + ["SPY"], "5Min", start.strftime("%Y-%m-%dT%H:%M:%SZ"))
    print(f"fetched {sum(len(v) for v in raw.values()):,} bars for {len(ever)} trending stocks in {time.time()-t0:.0f}s")
    tfs = {5} | {S.LIVE_VARIANTS.get(k, {}).get("tf", 5) for k in live_keys}
    by_tf = {tf: {} for tf in tfs}
    for s_ in list(raw):
        rows = raw.pop(s_)
        for tf in tfs:
            by_tf[tf][s_] = S.add_indicators(S.to_bars(rows if tf == 5 else S.resample(rows, tf), tf))
    spies = {tf: by_tf[tf].pop("SPY", None) for tf in tfs}
    series, spy = by_tf[5], spies[5]
    from datetime import date
    split = {k: tuple(date.fromisoformat(x) for x in v) for k, v in S.SPLIT.items()}

    def mk(key, improved=True):
        v = S.LIVE_VARIANTS.get(key, {})
        m = S.make(key, spies[v.get("tf", 5)], improved=improved, **(v.get("cfg", {}) if improved else {}))
        m.allowed = trending
        return m
    out = []
    for key in live_keys:
        improved = bool(S.IMPROVED.get(key) or S.LIVE_VARIANTS.get(key))
        series = by_tf[S.LIVE_VARIANTS.get(key, {}).get("tf", 5)]
        res = S.simulate(series, mk(key), CAPITAL)
        extra = {"split": {k: {"improved" if improved else "base": slim(S.metrics(S.simulate(series, mk(key), CAPITAL, days=d)))}
                           for k, d in split.items()}}
        if improved:
            v = S.LIVE_VARIANTS.get(key, {})
            extra.update(variant=" + ".join(x for x in (S.IMPROVED_LABEL.get(key, ""), f"{v['tf']}-min bars" if v.get("tf", 5) != 5 else "",
                                                       "limit entry" if v.get("cfg", {}).get("entry") == "limit" else "",
                                                       "trend & RS filters" if v.get("cfg", {}).get("daily_trend") else "") if x),
                         cfg={**S.IMPROVED.get(key, {}), **v.get("cfg", {}), "tf": v.get("tf", 5)},
                         base=S.metrics(S.simulate(series, mk(key, False), CAPITAL)))
            for k, d in split.items():
                extra["split"][k]["base"] = slim(S.metrics(S.simulate(series, mk(key, False), CAPITAL, days=d)))
        out.append(pack(key, S.METHODS[key].name + (" (improved)" if improved else ""), res, live=True, **extra))
        m = out[-1]["metrics"]
        print(f"{out[-1]['name']}: {m['trades']} trades, net {m['total_return']*100:+.2f}% (gross {m['gross_return']*100:+.2f}%, "
              f"costs ${m['cost_total']:,.0f}), PF {m['profit_factor']}, maxDD {m['max_drawdown']*100:.2f}%")
    if spy:
        for i, b in enumerate(spy):
            b["last_of_day"] = i == len(spy) - 1 or spy[i + 1]["day"] != b["day"]
        out.append(pack("spy", "SPY buy & hold (benchmark)", S.buy_and_hold(spy, S.Costs(), CAPITAL),
                        split={k: {"base": slim(S.metrics(S.buy_and_hold(spy, S.Costs(), CAPITAL, days=d)))}
                               for k, d in split.items()}))
    series = by_tf[5]
    days = sorted({b["day"] for bars in series.values() for b in bars})
    print(f"backtest done in {time.time()-t0:.0f}s")
    return {"version": VERSION, "as_of": now.isoformat(timespec="seconds"), "min_trades": 30,
            "as_of_day": now.astimezone(S.ET).date().isoformat(), "universe": ever, "universe_rule": "trending: day picks top 10 (previous close)", "capital": CAPITAL,
            "timeframe": "5Min", "feed": "IEX", "costs": S.Costs().describe(), "split": S.SPLIT,
            "window": {"start": days[0].isoformat() if days else None, "end": days[-1].isoformat() if days else None,
                       "sessions": len(days)}, "strategies": out}


def run_swing(live_key=None):
    """Daily swing methods over the same year, original vs improved, with the same in/out-of-sample split."""
    import swing as W
    from datetime import date
    t0 = time.time()
    split = {k: tuple(date.fromisoformat(x) for x in v) for k, v in S.SPLIT.items()}
    full = (split["is"][0], split["oos"][1])
    start = (datetime(full[0].year, full[0].month, full[0].day, tzinfo=timezone.utc) - timedelta(days=330))
    import picks as P
    raw = A.bars(sorted(set(W.UNIVERSE) | set(P.UNIVERSE)), "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    series = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    W.mark_plain(series["SPY"], A.bars(["SPY"], "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"))["SPY"])
    W.add_ranks(series)
    P.annotate_ranks(series, "swing")
    full = (full[0], max(b["d"] for b in series["SPY"]))   # extend through the latest close
    out = []
    for key in ("trend", "pullback", "regime", "rotation", "tom", "core", "picks"):
        imp = W.make(key)
        res = W.simulate(series, imp, CAPITAL, days=full)
        extra = {"variant": W.SWING_LABEL.get(key, ""), "cfg": W.SWING_IMPROVED.get(key, {}),
                 "has_base": bool(W.SWING_IMPROVED.get(key)),
                 "base": S.metrics(W.simulate(series, W.SWING[key](), CAPITAL, days=full)),
                 "split": {k: {"base": slim(S.metrics(W.simulate(series, W.SWING[key](), CAPITAL, days=d))),
                               "improved": slim(S.metrics(W.simulate(series, W.make(key), CAPITAL, days=d)))}
                           for k, d in split.items()}}
        out.append(pack(key, imp.name + (" (improved)" if W.SWING_IMPROVED.get(key) else ""), res,
                        live=key in str(live_key).split(","), **extra))
        m = out[-1]["metrics"]
        print(f"{out[-1]['name']}: {m['trades']} trades, net {m['total_return']*100:+.2f}% (gross {m['gross_return']*100:+.2f}%, "
              f"costs ${m['cost_total']:,.0f}), maxDD {m['max_drawdown']*100:.2f}% | original {extra['base']['total_return']*100:+.2f}%")
    out.append(pack("spy", "SPY buy & hold (benchmark)", W.buy_and_hold(series, "SPY", CAPITAL, days=full),
                    split={k: {"base": slim(S.metrics(W.buy_and_hold(series, "SPY", CAPITAL, days=d)))}
                           for k, d in split.items()}))
    print(f"swing backtest done in {time.time()-t0:.0f}s")
    return {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "min_trades": 15,
            "universe": W.UNIVERSE, "capital": CAPITAL, "timeframe": "1Day", "feed": "IEX",
            "costs": {**S.Costs().describe(), "borrow_rate": 0.005}, "split": S.SPLIT,
            "window": {"start": full[0].isoformat(), "end": full[1].isoformat(),
                       "sessions": sum(1 for b in series["SPY"] if full[0] <= b["d"] <= full[1])},
            "strategies": out}


def run_picks():
    """Track record of each picks list: top 5 held equal-weight (rebalanced per period, all costs) vs the whole
    universe and SPY, over the full year and the in/out-of-sample halves, with hit rates."""
    import picks as P
    import swing as W
    from datetime import date
    split = {k: tuple(date.fromisoformat(x) for x in v) for k, v in S.SPLIT.items()}
    start = datetime(split["is"][0].year, split["is"][0].month, split["is"][0].day, tzinfo=timezone.utc) - timedelta(days=400)
    raw = A.bars(P.UNIVERSE + ["SPY"], "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    prep = P.prepare(daily, P.UNIVERSE)
    full = (split["is"][0], max(b["d"] for b in daily["SPY"]))
    spans = {"full": full, **split}
    uni = {k: slim(S.metrics(P.equal_weight(daily, prep, d))) for k, d in spans.items()}
    spy = {k: slim(S.metrics(W.buy_and_hold(daily, "SPY", CAPITAL, days=d))) for k, d in spans.items()}
    out = {}
    for period in P.PERIODS:
        rec = {}
        for k, d in spans.items():
            res = P.evaluate(daily, prep, period, d, top=5)
            rec[k] = {**slim(S.metrics(res)), "hits": res["hits"]}
            if k == "full":
                rec["curve"] = {"d": [x for x, _ in res["curve"]], "e": [round(e, 2) for _, e in res["curve"]]}
        rec["universe"], rec["spy"] = uni["full"], spy["full"]
        rec["universe_split"], rec["spy_split"] = {k: uni[k] for k in split}, {k: spy[k] for k in split}
        out[period] = rec
        h = rec["full"]["hits"]
        print(f"picks {period}: top5 {rec['full']['total_return']*100:+.2f}% vs universe {uni['full']['total_return']*100:+.2f}% "
              f"vs SPY {spy['full']['total_return']*100:+.2f}% | beat median {h['beat']/max(1,h['n'])*100:.0f}%")
    return out


def _weekly(curve):
    """Thin a daily curve to one point a week (plus the last) for the page."""
    out, last_wk = [], None
    for d, e in curve:
        wk = date_wk(d)
        if wk != last_wk:
            out.append((d, e))
            last_wk = wk
    if curve and out[-1][0] != curve[-1][0]:
        out.append(curve[-1])
    return {"d": [d for d, _ in out], "e": [round(e, 2) for _, e in out]}


def date_wk(d):
    from datetime import date
    return date.fromisoformat(d).isocalendar()[:2]


def run_options(live_keys=("bps_20d_7+trend",), real_top=8):
    """SPY option strategies for the Options tab: every strategy on the model (uncalibrated and recalibrated to
    today's real quotes) for the robust ranking, real-price replays (Alpaca option bars, Feb 2024 → yesterday) for
    the top strategies and the live books, and the shapes needed to draw each one."""
    import options as O
    import options_real as OR
    import research_options as RO
    t0 = time.time()
    days, spy, vix = RO.load_data()
    O.ATM_MULT, O.SKEW_A = 0.95, 0.35
    rows_u, spy_rows, _ = RO.run_all(days, spy, vix)
    calib = None
    try:
        c = RO.model_check(days, spy, vix)
        if c:
            otm = [(d["kind"], d["k"], d["t"], d["mid"]) for d in c["diffs"] if d["otm"]]
            am, sa, err = O.calibrate(otm, c["s"], c["vix"])
            calib = {"n": len(otm), "atm_mult": am, "skew_a": sa, "err": err, "half_spread": c["half_spread_median"]}
    except Exception as e:
        print("options calibration failed (using defaults):", e)
    rows, _, _ = RO.run_all(days, spy, vix)
    rank = {r["method"]: (i + 1, r["robust_is"]) for i, r in enumerate(RO.robust_rank(rows_u, rows))}
    for r in rows:
        r["robust_rank"], r["robust_is"] = rank.get(r["method"], (None, None))
    span = (RO.REAL_START, days[-1])
    real_keys = [k for k, (n, _) in sorted(rank.items(), key=lambda kv: kv[1][0])[:real_top]] + list(live_keys) + ["csp_atm_30+trend"]
    real, curves = {}, {}
    for key in dict.fromkeys(real_keys):
        try:
            pr = OR.RealPricer()
            res = O.simulate(O.SPECS[key], days, spy, vix, span, pricer=pr)
            m = S.metrics(res)
            real[key] = {**slim(m), "skipped_opens": pr.missing_opens}
            curves[key] = _weekly(res["curve"])
            prev = {d: e for d, e in zip([d for d, _ in res["curve"]][1:], [e for _, e in res["curve"]][:-1])}
            real[key]["cycles"] = [{"t0": t["t0"], "t1": t["t1"], "pnl": round(t["pnl"], 2), "reason": t["reason"],
                                    "ret": round(t["pnl"] / (prev.get(t["t0"]) or res["capital"]), 5)} for t in res["trades"]]
        except Exception as e:
            print(f"real replay {key} failed: {e}")
    for r in rows:
        r["real"] = real.get(r["method"])
    h = O.spy_hold(days, spy, span)
    curves["spy"] = _weekly(h["curve"])
    spy_real = slim(S.metrics(h))
    examples = {}
    for key, spec in O.SPECS.items():
        t = spec.dte / 365
        legs = O.open_legs(spec, 100.0, t, 0.18)
        examples[key] = {"legs": legs, "net": round(O.value(legs, 100.0, t, 0.18), 3), "shares": bool(spec.shares),
                         "dte": spec.dte, "manage": spec.manage, "sizing": spec.sizing, "risk_pct": spec.risk_pct,
                         "filter": spec.extra.get("filter"), "base": key.split("+")[0]}
    print(f"options backtest: {len(rows)} strategies, real replays {len(real)}, calibration {calib} | {time.time()-t0:.0f}s")
    return {"live": list(live_keys), "rows": rows, "spy": spy_rows, "spy_real": spy_real, "curves": curves,
            "calibration": calib, "examples": examples, "real_span": [str(span[0]), str(span[1])],
            "split": O.SPLIT, "window": [str(days[0]), str(days[-1])]}


def cached():
    try:
        from huggingface_hub import hf_hub_download
        path = hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN"))
        bt = json.load(open(path)).get("backtest")
        if bt and bt.get("version") == VERSION and bt.get("as_of_day") == datetime.now(S.ET).date().isoformat():
            return bt
    except Exception as e:
        print("no cached backtest:", e)
    return None


if __name__ == "__main__":
    import trader as T
    live = T.KEYS
    bt = cached() if "--if-stale" in sys.argv else None
    if bt:
        print("reusing today's backtest from", bt["as_of"])
        for s in bt["strategies"]:
            s["live"] = s["key"] in live
    else:
        bt = run(live)
        try:
            bt["picks"] = run_picks()
        except Exception as e:
            print("picks backtest failed:", e)
        try:
            bt["swing"] = run_swing((os.environ.get("SWING_STRATEGY") or "core").strip().lower())
        except Exception as e:
            print("swing backtest failed:", e)
        try:
            import options_trader as OT
            bt["options"] = run_options(tuple(OT.KEYS))
        except Exception as e:
            print("options backtest failed:", e)
    write_json("backtest.json", bt)
