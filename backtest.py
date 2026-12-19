"""Backtest every method over the last year with the full cost model -> backtest.json.

Universe: a fixed basket of liquid large caps (not today's most-active list, which would bias the test toward
stocks that already moved). Bars: 5-minute IEX bars, regular session. Benchmark: SPY buy-and-hold with the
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

BASKET = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX"]
DAYS = int(os.environ.get("BACKTEST_DAYS", "365"))
CAPITAL = 100_000.0
SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")
VERSION = 7  # bump when the backtest output format or rules change, to force a recompute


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


def run(live_key="orb"):
    t0 = time.time()
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = A.bars(BASKET + ["SPY"], "5Min", start)
    print(f"fetched {sum(len(v) for v in raw.values()):,} bars in {time.time()-t0:.0f}s")
    series = {s: S.add_indicators(S.to_bars(r, 5)) for s, r in raw.items()}
    spy = series.pop("SPY", None)
    from datetime import date
    split = {k: tuple(date.fromisoformat(x) for x in v) for k, v in S.SPLIT.items()}
    out = []
    for key in ("v3", "orb", "mr", "ldm", "v2"):
        improved = key in S.IMPROVED and S.IMPROVED[key]
        strat = S.make(key, spy) if improved else S.METHODS[key](spy)
        res = S.simulate(series, strat, CAPITAL)
        extra = {}
        if improved:
            base = S.METHODS[key](spy)
            extra = {"variant": S.IMPROVED_LABEL.get(key, ""), "cfg": S.IMPROVED[key],
                     "base": S.metrics(S.simulate(series, base, CAPITAL)),
                     "split": {k: {"base": slim(S.metrics(S.simulate(series, S.METHODS[key](spy), CAPITAL, days=d))),
                                   "improved": slim(S.metrics(S.simulate(series, S.make(key, spy), CAPITAL, days=d)))}
                               for k, d in split.items()}}
        out.append(pack(key, strat.name + (" (improved)" if improved else ""), res, live=key == live_key, **extra))
        m = out[-1]["metrics"]
        print(f"{out[-1]['name']}: {m['trades']} trades, net {m['total_return']*100:+.2f}% (gross {m['gross_return']*100:+.2f}%, "
              f"costs ${m['cost_total']:,.0f}), PF {m['profit_factor']}, maxDD {m['max_drawdown']*100:.2f}%"
              + (f" | original rules net {extra['base']['total_return']*100:+.2f}%" if extra else ""))
    if spy:
        for i, b in enumerate(spy):
            b["last_of_day"] = i == len(spy) - 1 or spy[i + 1]["day"] != b["day"]
        out.append(pack("spy", "SPY buy & hold (benchmark)", S.buy_and_hold(spy, S.Costs(), CAPITAL),
                        split={k: {"base": slim(S.metrics(S.buy_and_hold(spy, S.Costs(), CAPITAL, days=d)))}
                               for k, d in split.items()}))
    days = sorted({b["day"] for bars in series.values() for b in bars})
    print(f"backtest done in {time.time()-t0:.0f}s")
    return {"version": VERSION, "as_of": now.isoformat(timespec="seconds"), "min_trades": 30,
            "as_of_day": now.astimezone(S.ET).date().isoformat(), "universe": BASKET, "capital": CAPITAL,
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
    W.add_ranks(series)
    P.annotate_ranks(series, "swing")
    full = (full[0], max(b["d"] for b in series["SPY"]))   # extend through the latest close
    out = []
    for key in ("trend", "pullback", "regime", "rotation", "tom", "picks"):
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
    live = (os.environ.get("BOT_STRATEGY") or "orb").strip().lower()
    bt = cached() if "--if-stale" in sys.argv else None
    if bt:
        print("reusing today's backtest from", bt["as_of"])
        for s in bt["strategies"]:
            s["live"] = s["key"] == live
    else:
        bt = run(live if live in S.LIVE_METHODS else "orb")
        try:
            bt["picks"] = run_picks()
        except Exception as e:
            print("picks backtest failed:", e)
        try:
            bt["swing"] = run_swing((os.environ.get("SWING_STRATEGY") or "tom,picks").strip().lower())
        except Exception as e:
            print("swing backtest failed:", e)
    with open("backtest.json", "w") as fh:
        json.dump(bt, fh, separators=(",", ":"))
