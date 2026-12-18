"""Walk-forward research: which variants of each method hold up after costs?

1. Fetch ~1 year of 5-minute bars for the fixed basket + SPY.
2. Split the sessions: first 2/3 = in-sample (IS), last 1/3 = out-of-sample (OOS).
3. For each method, run a small, pre-declared set of variants on IS only; pick the best by IS Sharpe
   (net of costs, at least 30 trades).
4. Report every variant on IS and OOS, so the choice can be checked on data it never saw.

Prints one `RESULT <json>` line per variant and a `SUMMARY <json>` line; writes research.json.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

import alpaca_api as A
import strategy as S

BASKET = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX"]
DAYS = int(os.environ.get("RESEARCH_DAYS", "365"))
MIN_TRADES = 30

F = {"daily_trend": True, "rel_strength": True}          # trend + relative-strength filters
L = {"entry": "limit"}                                    # passive limit entry at the signal close
VARIANTS = {
    "v3": {
        "base": {},
        "limit": L,
        "filters": F,
        "limit+filters": {**L, **F},
        "limit+filters+lunch": {**L, **F, "skip_lunch": True},
        "limit+filters+3R": {**L, **F, "rr": 3.0, "time_stop_min": 120},
        "limit+filters+3R+lunch": {**L, **F, "rr": 3.0, "time_stop_min": 120, "skip_lunch": True},
        "limit+filters+vol1.5": {**L, **F, "vol_mult": 1.5},
        "limit+filters+min40bps": {**L, **F, "min_target_bps": 40},
        "limit+filters+3R+min40bps": {**L, **F, "rr": 3.0, "time_stop_min": 120, "min_target_bps": 40},
    },
    "orb": {
        "base": {},
        "or15": {"or_min": 15},
        "or60": {"or_min": 60, "end": "13:00"},
        "filters": F,
        "3R": {"rr": 3.0, "time_stop_min": 240},
        "stop-at-low": {"stop": "low", "rr": 1.5},
        "filters+3R": {**F, "rr": 3.0, "time_stop_min": 240},
        "filters+hold-to-close": {**F, "rr": 4.0, "time_stop_min": 0},
        "filters+vol2": {**F, "vol_mult": 2.0},
        "filters+3R+min40bps": {**F, "rr": 3.0, "time_stop_min": 240, "min_target_bps": 40},
        "limit-retest+filters": {**F, "entry": "limit", "limit_offset_atr": 0.25},
    },
    "mr": {
        "base": {},
        "limit": L,
        "rsi5": {"rsi2_max": 5},
        "limit+rsi5": {**L, "rsi2_max": 5},
        "limit+trend": {**L, "daily_trend": True},
        "limit+trend+rsi5": {**L, "daily_trend": True, "rsi2_max": 5},
        "limit+wide": {**L, "stop_atr": 2.0, "target_atr": 2.0, "time_stop_min": 90},
        "limit+target-only": {**L, "exit_ema5": False, "target_atr": 1.0, "stop_atr": 1.5, "time_stop_min": 90},
        "limit+trend+rsi5+min30bps": {**L, "daily_trend": True, "rsi2_max": 5, "min_target_bps": 30},
        "limit+lunch+trend": {**L, "daily_trend": True, "skip_lunch": True},
    },
}


def slim(m):
    keep = ("trades", "total_return", "gross_return", "cost_total", "sharpe", "profit_factor", "max_drawdown",
            "win_rate", "avg_trade", "limit_missed")
    return {k: (round(m[k], 5) if isinstance(m.get(k), float) else m.get(k)) for k in keep}


def main():
    t0 = time.time()
    now = datetime.now(timezone.utc)
    raw = A.bars(BASKET + ["SPY"], "5Min", (now - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    series = {s: S.add_indicators(S.to_bars(r, 5)) for s, r in raw.items()}
    spy = series.pop("SPY")
    days = sorted({b["day"] for bars in series.values() for b in bars})
    cut = days[len(days) * 2 // 3]
    IS, OOS = (days[3], days[days.index(cut) - 1]), (cut, days[-1])   # skip 3 warm-up days
    print(f"bars {sum(len(v) for v in series.values()):,} | sessions {len(days)} | IS {IS[0]}→{IS[1]} | OOS {OOS[0]}→{OOS[1]} | fetch {time.time()-t0:.0f}s")
    summary = {"window": {"is": [str(IS[0]), str(IS[1])], "oos": [str(OOS[0]), str(OOS[1])], "sessions": len(days)},
               "methods": {}}
    for key, variants in VARIANTS.items():
        rows = []
        for name, cfg in variants.items():
            r = {"method": key, "variant": name, "cfg": cfg}
            for label, span in (("is", IS), ("oos", OOS)):
                res = S.simulate(series, S.METHODS[key](spy, **cfg), 100_000.0, days=span)
                r[label] = slim(S.metrics(res))
            rows.append(r)
            print("RESULT " + json.dumps(r, default=str))
        ok = [r for r in rows if r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
        best = max(ok, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"])) if ok else rows[0]
        base = rows[0]
        summary["methods"][key] = {"chosen": best["variant"], "cfg": best["cfg"],
                                   "base_is": base["is"], "base_oos": base["oos"],
                                   "chosen_is": best["is"], "chosen_oos": best["oos"]}
        print(f"== {key}: chosen '{best['variant']}' | IS net {best['is']['total_return']*100:+.2f}% "
              f"(base {base['is']['total_return']*100:+.2f}%) | OOS net {best['oos']['total_return']*100:+.2f}% "
              f"(base {base['oos']['total_return']*100:+.2f}%)")
    for label, span in (("is", IS), ("oos", OOS)):
        summary[f"spy_{label}"] = slim(S.metrics(S.buy_and_hold(spy, S.Costs(), 100_000.0, days=span)))
    print("SUMMARY " + json.dumps(summary, default=str))
    json.dump(summary, open("research.json", "w"), default=str)
    print(f"done in {time.time()-t0:.0f}s")


SWING_VARIANTS = {
    "trend": {
        "base": {},
        "shorts": {"shorts": True},
        "regime": {"regime": True},
        "shorts+regime": {"shorts": True, "regime": True},
        "slow 55/20": {"n_entry": 55, "n_exit": 20},
        "slow+shorts+regime": {"n_entry": 55, "n_exit": 20, "shorts": True, "regime": True},
        "ma100": {"ma": 100},
        "wide stop": {"stop_atr": 3.5},
    },
    "pullback": {
        "base": {},
        "shorts": {"shorts": True},
        "regime": {"regime": True},
        "shorts+regime": {"shorts": True, "regime": True},
        "rsi<5": {"rsi_in": 5},
        "rsi<5+shorts+regime": {"rsi_in": 5, "shorts": True, "regime": True},
        "no stop": {"stop_atr": 0.0},
        "max 5 days": {"max_days": 5},
    },
    "regime": {
        "SPY 200d": {},
        "QQQ 200d": {"sym": "QQQ"},
        "SPY 100d": {"ma": 100},
        "SPY 200d ±2% band": {"band": 0.02},
    },
}
SWING_MIN_TRADES = {"trend": 15, "pullback": 15, "regime": 1}


def main_swing():
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    start = (datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=330)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = A.bars(W.UNIVERSE, "1Day", start, adjustment="all")
    series = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    print(f"daily bars {sum(len(v) for v in series.values()):,} for {len(series)} symbols | IS {IS[0]}→{IS[1]} | OOS {OOS[0]}→{OOS[1]} | fetch {time.time()-t0:.0f}s")
    summary = {"window": {"is": [str(IS[0]), str(IS[1])], "oos": [str(OOS[0]), str(OOS[1])]}, "methods": {}}
    for key, variants in SWING_VARIANTS.items():
        rows = []
        for name, cfg in variants.items():
            r = {"method": key, "variant": name, "cfg": cfg}
            for label, span in (("is", IS), ("oos", OOS)):
                r[label] = slim(S.metrics(W.simulate(series, W.SWING[key](**cfg), 100_000.0, days=span)))
            rows.append(r)
            print("RESULT " + json.dumps(r, default=str))
        ok = [r for r in rows if r["is"]["trades"] >= SWING_MIN_TRADES[key] and r["is"]["sharpe"] is not None]
        best = max(ok, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"])) if ok else rows[0]
        summary["methods"][key] = {"chosen": best["variant"], "cfg": best["cfg"], "base_is": rows[0]["is"],
                                   "base_oos": rows[0]["oos"], "chosen_is": best["is"], "chosen_oos": best["oos"]}
        print(f"== {key}: chosen '{best['variant']}' | IS net {best['is']['total_return']*100:+.2f}% "
              f"(base {rows[0]['is']['total_return']*100:+.2f}%) | OOS net {best['oos']['total_return']*100:+.2f}% "
              f"(base {rows[0]['oos']['total_return']*100:+.2f}%)")
    for label, span in (("is", IS), ("oos", OOS)):
        summary[f"spy_{label}"] = slim(S.metrics(W.buy_and_hold(series, "SPY", 100_000.0, days=span)))
        print(f"SPY buy&hold {label}: {summary[f'spy_{label}']['total_return']*100:+.2f}%")
    print("SUMMARY " + json.dumps(summary, default=str))
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    import sys
    main_swing() if "--swing" in sys.argv else main()
