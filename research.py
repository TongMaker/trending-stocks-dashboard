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
    "ldm": {
        "base": {},
        "spy>0.25%": {"spy_thr": 0.0025},
        "follow-through": {"need_late": True},
        "spy>0.25%+follow-through": {"spy_thr": 0.0025, "need_late": True},
        "spy-only signal": {"need_stock": False},
        "wide stop": {"stop_atr": 6.0},
        "rel-strength": {"rel_strength": True},
        "trend": {"daily_trend": True},
        "spy>0.25%+rel-strength": {"spy_thr": 0.0025, "rel_strength": True},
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
    all_rows = []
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
        all_rows.extend(rows)
    pool = [r for r in all_rows if r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
    win = max(pool, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
    summary["best"] = win
    print(f"BEST intraday: {win['method']} '{win['variant']}' | IS net {win['is']['total_return']*100:+.2f}% "
          f"Sharpe {win['is']['sharpe']:.2f} | OOS net {win['oos']['total_return']*100:+.2f}% Sharpe {win['oos']['sharpe']}")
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
    "rotation": {
        "63d top3 weekly": {},
        "63d top2": {"top": 2},
        "63d top4": {"top": 4},
        "126d top3": {"lookback": 126},
        "126d top2": {"lookback": 126, "top": 2},
        "monthly": {"freq": "month"},
        "no absolute filter": {"abs_mom": False},
        "no buffer": {"buffer": 0},
    },
    "tom": {
        "SPY": {},
        "QQQ": {"syms": ["QQQ"]},
        "SPY+QQQ": {"syms": ["SPY", "QQQ"]},
        "SPY exit day 5": {"exit_day": 5},
        "SPY enter 1 day earlier": {"enter": -3},
    },
}
SWING_MIN_TRADES = {"trend": 15, "pullback": 15, "regime": 1, "rotation": 10, "tom": 5}


def main_swing():
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    start = (datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=330)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = A.bars(W.UNIVERSE, "1Day", start, adjustment="all")
    series = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    W.add_ranks(series)
    print(f"daily bars {sum(len(v) for v in series.values()):,} for {len(series)} symbols | IS {IS[0]}→{IS[1]} | OOS {OOS[0]}→{OOS[1]} | fetch {time.time()-t0:.0f}s")
    summary = {"window": {"is": [str(IS[0]), str(IS[1])], "oos": [str(OOS[0]), str(OOS[1])]}, "methods": {}}
    all_rows = []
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
        all_rows.extend((r, SWING_MIN_TRADES[key]) for r in rows)
    pool = [r for r, mn in all_rows if r["is"]["trades"] >= mn and r["is"]["sharpe"] is not None]
    win = max(pool, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
    summary["best"] = win
    print(f"BEST swing: {win['method']} '{win['variant']}' | IS net {win['is']['total_return']*100:+.2f}% "
          f"Sharpe {win['is']['sharpe']:.2f} | OOS net {win['oos']['total_return']*100:+.2f}% Sharpe {win['oos']['sharpe']}")
    for label, span in (("is", IS), ("oos", OOS)):
        summary[f"spy_{label}"] = slim(S.metrics(W.buy_and_hold(series, "SPY", 100_000.0, days=span)))
        print(f"SPY buy&hold {label}: {summary[f'spy_{label}']['total_return']*100:+.2f}%")
    print("SUMMARY " + json.dumps(summary, default=str))
    print(f"done in {time.time()-t0:.0f}s")


def main_picks():
    """Do the top-picks lists beat the universe, and do the bots trade better when limited to them?"""
    import picks as P
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    spans = (("is", IS), ("oos", OOS))
    start = (datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
    syms = sorted(set(P.UNIVERSE) | set(W.UNIVERSE))
    raw = A.bars(syms, "1Day", start, adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    W.add_ranks(daily)
    prep = P.prepare(daily, P.UNIVERSE)
    print(f"daily bars {sum(len(v) for v in daily.values()):,} for {len(daily)} symbols | fetch {time.time()-t0:.0f}s")

    def emit(method, variant, run):
        r = {"method": method, "variant": variant, "cfg": {}}
        for label, span in spans:
            res = run(span)
            r[label] = slim(S.metrics(res))
            if "hits" in res:
                h = res["hits"]
                r[label]["beat_median"] = h["beat"] / h["n"] if h["n"] else None
                r[label]["pick_up"] = h["pos"] / h["n"] if h["n"] else None
                r[label]["universe_up"] = h["uni_pos"] / h["uni_n"] if h["uni_n"] else None
        print("RESULT " + json.dumps(r, default=str))
        hit = lambda x: "" if x.get("beat_median") is None else f" | beat median {x['beat_median']*100:.0f}% · up {x['pick_up']*100:.0f}% (universe up {x['universe_up']*100:.0f}%)"
        print(f"== {method} {variant}: IS {r['is']['total_return']*100:+.2f}%{hit(r['is'])} | OOS {r['oos']['total_return']*100:+.2f}%{hit(r['oos'])}")
        return r

    # 1) the lists themselves
    for period in P.PERIODS:
        for top in (5, 10):
            emit(f"picks-{period}", f"top{top}", lambda span, p=period, t=top: P.evaluate(daily, prep, p, span, top=t))
    emit("benchmark", "universe equal-weight", lambda span: P.equal_weight(daily, prep, span))
    emit("benchmark", "SPY", lambda span: W.buy_and_hold(daily, "SPY", 100_000.0, days=span))
    # 2) daily bots limited to the swing picks
    all_days = sorted({b["d"] for b in daily["SPY"]})
    for name, period, top in (("swing picks top10", "swing", 10), ("day picks top10", "day", 10)):
        allowed = P.allowed_by_day(prep, all_days, period, top)
        for key in ("pullback", "trend"):
            def run(span, k=key, a=allowed):
                m = W.make(k)
                m.picks = a
                return W.simulate(daily, m, 100_000.0, days=span)
            emit(key, name, run)
    for key in ("pullback", "trend"):
        emit(key, "default universe", lambda span, k=key: W.simulate(daily, W.make(k), 100_000.0, days=span))
        def run_all(span, k=key):
            m = W.make(k)
            m.picks = {d: set(P.UNIVERSE) for d in all_days}
            return W.simulate(daily, m, 100_000.0, days=span)
        emit(key, "all 40 stocks", run_all)
    # 3) intraday bots: fixed basket vs all 40 vs the day's top-10 picks
    raw5 = A.bars(P.UNIVERSE + ["SPY"], "5Min", (datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc)
                                                 - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    series = {}
    for s in list(raw5):
        series[s] = S.add_indicators(S.to_bars(raw5.pop(s), 5))
    spy = series.pop("SPY")
    print(f"5-min bars {sum(len(v) for v in series.values()):,} | elapsed {time.time()-t0:.0f}s")
    day_allowed = P.allowed_by_day(prep, all_days, "day", 10)
    basket = set(BASKET)
    for key in ("orb", "v3"):
        for variant, allowed in (("basket10", {d: basket for d in all_days}), ("all 40", None),
                                 ("day picks top10", day_allowed)):
            def run(span, k=key, a=allowed):
                m = S.make(k, spy)
                m.allowed = a
                return S.simulate(series, m, 100_000.0, days=span)
            emit(key, variant, run)
    print(f"done in {time.time()-t0:.0f}s")


SIP_VARIANTS = {   # (method cfg, in_play top, in_play min relative volume)
    "base: top10 · long+short · stop 10% dATR · to close": ({}, 10, 0.0),
    "long-only": ({"shorts": False}, 10, 0.0),
    "top 5": ({}, 5, 0.0),
    "top 20": ({}, 20, 0.0),
    "rel. volume ≥ 1.5×": ({}, 10, 1.5),
    "stop 5% dATR": ({"stop_datr": 0.05}, 10, 0.0),
    "stop 20% dATR": ({"stop_datr": 0.20}, 10, 0.0),
    "2R target": ({"rr": 2.0}, 10, 0.0),
    "with SPY's opening candle": ({"spy_align": True}, 10, 0.0),
}


def main_sip():
    """New intraday candidates on the 40-stock universe: stocks-in-play 5-min ORB and ORB with shorts."""
    import picks as P
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    raw5 = A.bars(P.UNIVERSE + ["SPY"], "5Min", (datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc)
                                                 - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    series = {}
    for s_ in list(raw5):
        series[s_] = S.add_indicators(S.to_bars(raw5.pop(s_), 5))
    spy = series.pop("SPY")
    print(f"5-min bars {sum(len(v) for v in series.values()):,} | {len(series)} symbols | {time.time()-t0:.0f}s")
    rows = []

    def emit(method, variant, make):
        r = {"method": method, "variant": variant, "cfg": {}}
        for label, span in (("is", IS), ("oos", OOS)):
            res = S.simulate(series, make(), 100_000.0, days=span)
            r[label] = slim(S.metrics(res))
            sides = {}
            for t in res["trades"]:
                sides[t.get("side", "long")] = sides.get(t.get("side", "long"), 0) + 1
            r[label]["sides"] = sides
        rows.append(r)
        print("RESULT " + json.dumps(r, default=str))
        print(f"== {method} {variant}: IS {r['is']['total_return']*100:+.2f}% (Sharpe {r['is']['sharpe']}, {r['is']['trades']} tr) "
              f"| OOS {r['oos']['total_return']*100:+.2f}% (Sharpe {r['oos']['sharpe']}, {r['oos']['trades']} tr)")

    for name, (cfg, top, rmin) in SIP_VARIANTS.items():
        allowed = S.in_play(series, top=top, rvol_min=rmin)

        def mk(cfg=cfg, allowed=allowed):
            m = S.StocksInPlayORB(spy, **cfg)
            m.allowed = allowed
            return m
        emit("sip", name, mk)
    basket = set(BASKET)
    days_all = {b["day"] for b in spy}
    emit("orb", "live: improved, basket10", lambda: _with(S.make("orb", spy), {d: basket for d in days_all}))
    emit("orb", "improved + shorts, basket10", lambda: _with(S.make("orb", spy, shorts=True), {d: basket for d in days_all}))
    emit("orb", "improved + shorts, all 40", lambda: S.make("orb", spy, shorts=True))
    emit("orb", "original + shorts, all 40", lambda: S.make("orb", spy, improved=False, shorts=True))
    pool = [r for r in rows if r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
    win = max(pool, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
    print(f"BEST intraday (new candidates + live): {win['method']} '{win['variant']}' | IS {win['is']['total_return']*100:+.2f}% "
          f"Sharpe {win['is']['sharpe']} | OOS {win['oos']['total_return']*100:+.2f}% Sharpe {win['oos']['sharpe']}")
    print(f"done in {time.time()-t0:.0f}s")


NM_VARIANTS = {   # noise-area momentum (strategy.NoiseMomentum), declared before the run
    "SPY": {},
    "SPY long-only": {"shorts": False},
    "SPY hourly checks": {"every": 60},
    "SPY band x1.25": {"band": 1.25},
    "SPY 10-day noise": {"lookback": 10},
    "SPY 20-day noise": {"lookback": 20},
    "SPY no VWAP trail": {"vwap_trail": False},
    "QQQ": {"syms": ["QQQ"]},
    "QQQ long-only": {"syms": ["QQQ"], "shorts": False},
    "SPY+QQQ": {"syms": ["SPY", "QQQ"]},
}


def main_nm():
    """Noise-area intraday momentum on SPY/QQQ vs the live ORB (same split, same cost model)."""
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    start = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=45)
    raw = A.bars(BASKET + ["SPY", "QQQ"], "5Min", start.strftime("%Y-%m-%dT%H:%M:%SZ"))
    series = {s: S.add_indicators(S.to_bars(r, 5)) for s, r in raw.items()}
    spy = series["SPY"]
    etf = {s: series[s] for s in ("SPY", "QQQ")}
    basket = {s: series[s] for s in BASKET if s in series}
    print(f"5-min bars {sum(len(v) for v in series.values()):,} | IS {IS[0]}→{IS[1]} | OOS {OOS[0]}→{OOS[1]} | {time.time()-t0:.0f}s")
    rows = []

    def emit(method, variant, cfg, ser, make):
        r = {"method": method, "variant": variant, "cfg": cfg}
        for label, span in (("is", IS), ("oos", OOS)):
            res = S.simulate(ser, make(), 100_000.0, days=span)
            r[label] = slim(S.metrics(res))
            r[label]["sides"] = {sd: sum(1 for t in res["trades"] if t["side"] == sd) for sd in ("long", "short")}
        rows.append(r)
        print("RESULT " + json.dumps(r, default=str))
        print(f"== {method} {variant}: IS {r['is']['total_return']*100:+.2f}% gross {r['is']['gross_return']*100:+.2f}% "
              f"Sharpe {r['is']['sharpe'] or 0:.2f} ({r['is']['trades']} tr) | OOS {r['oos']['total_return']*100:+.2f}% "
              f"gross {r['oos']['gross_return']*100:+.2f}% Sharpe {r['oos']['sharpe'] or 0:.2f} ({r['oos']['trades']} tr)")

    emit("orb", "live (basket 10, improved)", S.IMPROVED["orb"], basket, lambda: S.make("orb", spy))
    for name, cfg in NM_VARIANTS.items():
        emit("nm", name, cfg, etf, lambda cfg=cfg: S.NoiseMomentum(spy, **cfg))
    pool = [r for r in rows if r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
    win = max(pool, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
    print(f"BEST intraday: {win['method']} '{win['variant']}' | IS net {win['is']['total_return']*100:+.2f}% "
          f"Sharpe {win['is']['sharpe']} | OOS net {win['oos']['total_return']*100:+.2f}% Sharpe {win['oos']['sharpe']}")
    if win["method"] == "nm":          # information only (not used for the choice): ETF fills at tighter costs
        for label, span in (("is", IS), ("oos", OOS)):
            m = S.NoiseMomentum(spy, **win["cfg"])
            m.p.costs = S.Costs(slippage_bps=1.0, half_spread_bps=0.5)
            print(f"  cost check {label} (1 bp slippage + 0.5 bp half-spread): "
                  f"{S.metrics(S.simulate(etf, m, 100_000.0, days=span))['total_return']*100:+.2f}%")
    for label, span in (("is", IS), ("oos", OOS)):
        print(f"SPY buy&hold {label}: {S.metrics(S.buy_and_hold(spy, S.Costs(), 100_000.0, days=span))['total_return']*100:+.2f}%")
    print(f"done in {time.time()-t0:.0f}s")


BENCH = ("orb", "sip", "v3", "mr", "ldm", "nm", "vwt", "gapgo", "gapfade", "bbmr", "squeeze", "macd", "ema", "donch",
         "vwapz", "drive", "rs", "pdh", "kelt", "st")   # 20 intraday algorithms (strategy.METHODS), default settings
ETF_MARKET = ["SPY", "QQQ", "IWM"]


def _bench_method(key, spy, syms):
    m = S.make(key, spy)
    if key == "nm":                      # noise-area momentum on stocks: same 5 x 20% slots as the others
        m = S.NoiseMomentum(spy, syms=list(syms))
        m.p.max_positions, m.p.max_notional_pct = 5, 0.20
    return m


def main_bench():
    """20 intraday algorithms on the trending stocks (the day's top-10 Day-trade picks, known at the previous close)
    and on index ETFs; same split, same costs. Top 5 by in-sample Sharpe (>= 30 trades) are the live candidates."""
    import picks as P
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    d0 = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc)
    raw = A.bars(sorted(set(P.UNIVERSE) | {"SPY"}), "1Day", (d0 - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    prep = P.prepare(daily, P.UNIVERSE)
    all_days = sorted(b["d"] for b in daily["SPY"])
    trending = P.allowed_by_day(prep, all_days, "day", 10)
    ever = sorted({s for d, v in trending.items() if IS[0] <= d <= OOS[1] for s in v})
    raw5 = A.bars(ever + ETF_MARKET, "5Min", (d0 - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    series = {}
    for s in list(raw5):
        series[s] = S.add_indicators(S.to_bars(raw5.pop(s), 5))
    spy = series["SPY"]
    stocks = {s: series[s] for s in ever if s in series}
    etfs = {s: series[s] for s in ETF_MARKET if s in series}
    print(f"trending universe: {len(ever)} stocks ever in the day's top 10 | 5-min bars "
          f"{sum(len(v) for v in series.values()):,} | {time.time()-t0:.0f}s", flush=True)
    rows = []
    for market, ser, allowed in (("trending", stocks, trending), ("etf", etfs, None)):
        for key in BENCH:
            r = {"method": key, "market": market, "name": S.METHODS[key].name}
            for label, span in (("is", IS), ("oos", OOS)):
                m = _bench_method(key, spy, ser)
                if allowed is not None:
                    m.allowed = allowed
                res = S.simulate(ser, m, 100_000.0, days=span)
                r[label] = slim(S.metrics(res))
                r[label]["shorts"] = sum(1 for t in res["trades"] if t["side"] == "short")
            rows.append(r)
            print("RESULT " + json.dumps(r, default=str), flush=True)
            print(f"== {market:8s} {key:8s} IS {r['is']['total_return']*100:+7.2f}% (gross {r['is']['gross_return']*100:+7.2f}%, "
                  f"Sharpe {r['is']['sharpe'] or 0:5.2f}, {r['is']['trades']:4d} tr) | OOS {r['oos']['total_return']*100:+7.2f}% "
                  f"(gross {r['oos']['gross_return']*100:+7.2f}%, Sharpe {r['oos']['sharpe'] or 0:5.2f}, {r['oos']['trades']:4d} tr)",
                  flush=True)
    for market in ("trending", "etf"):
        pool = [r for r in rows if r["market"] == market and r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
        pool.sort(key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]), reverse=True)
        print(f"TOP5 {market}: " + " | ".join(f"{r['method']} IS {r['is']['total_return']*100:+.2f}% S{r['is']['sharpe']:.2f} "
                                              f"OOS {r['oos']['total_return']*100:+.2f}%" for r in pool[:5]))
        good = [r for r in pool if r["is"]["total_return"] > 0]
        print(f"POSITIVE IS {market}: {len(good)} of {sum(1 for r in rows if r['market'] == market)}; "
              f"positive both: {sum(1 for r in good if r['oos']['total_return'] > 0)}")
    for label, span in (("is", IS), ("oos", OOS)):
        print(f"SPY buy&hold {label}: {S.metrics(S.buy_and_hold(spy, S.Costs(), 100_000.0, days=span))['total_return']*100:+.2f}%")
    print(f"done in {time.time()-t0:.0f}s")


IMPROVE_VARIANTS = {   # (bar minutes, settings) — declared before the run; same for every method
    "base": (5, {}),
    "15-min bars": (15, {}),
    "limit entry": (5, {"entry": "limit"}),
    "trend+RS filters": (5, {"daily_trend": True, "rel_strength": True}),
    "15m+limit+filters": (15, {"entry": "limit", "daily_trend": True, "rel_strength": True}),
}
ML_THRESHOLDS = (0.45, 0.5, 0.55, 0.6, 0.65, 0.7)
IS_A_END, IS_B_START = "2026-05-29", "2026-06-01"     # meta-label: train on IS-A, pick the threshold on IS-B


def main_improve():
    """Re-test the 20 methods, then the levers against costs: 15-min bars, passive limit entries, trend/RS filters,
    and a meta-label ML filter. Honest selection: rule variants by in-sample Sharpe; the ML filter by its
    validation months (IS-B, model trained on IS-A only). Out-of-sample (Aug 21 – Dec 18) is reported, never used."""
    import metalabel as ML
    import picks as P
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    ISA, ISB = (IS[0], date.fromisoformat(IS_A_END)), (date.fromisoformat(IS_B_START), IS[1])
    d0 = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc)
    raw = A.bars(sorted(set(P.UNIVERSE) | {"SPY"}), "1Day", (d0 - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    prep = P.prepare(daily, P.UNIVERSE)
    trending = P.allowed_by_day(prep, sorted(b["d"] for b in daily["SPY"]), "day", 10)
    ever = sorted({s for d, v in trending.items() if IS[0] <= d <= OOS[1] for s in v})
    raw5 = A.bars(ever + ["SPY"], "5Min", (d0 - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    by_tf = {5: {}, 15: {}}
    for s in list(raw5):
        rows = raw5.pop(s)
        by_tf[15][s] = S.add_indicators(S.to_bars(S.resample(rows, 15), 15))
        by_tf[5][s] = S.add_indicators(S.to_bars(rows, 5))
    spy = {tf: by_tf[tf]["SPY"] for tf in by_tf}
    stocks = {tf: {s: v for s, v in by_tf[tf].items() if s != "SPY"} for tf in by_tf}
    print(f"{len(ever)} trending stocks | 5-min bars {sum(len(v) for v in by_tf[5].values()):,} | {time.time()-t0:.0f}s",
          flush=True)

    def mk(key, tf, cfg):
        m = _bench_method(key, spy[tf], stocks[tf]) if not cfg else S.make(key, spy[tf], **cfg)
        if key == "nm":
            m = S.NoiseMomentum(spy[tf], syms=list(stocks[tf]), **{k: v for k, v in cfg.items()})
            m.p.max_positions, m.p.max_notional_pct = 5, 0.20
        m.allowed = trending
        return m

    def run(m, tf, span, costs=None):
        if costs:
            (m.inner if hasattr(m, "inner") else m).p.costs = costs
        return S.simulate(stocks[tf], m, 100_000.0, days=span)

    rows, base_res = [], {}
    for key in BENCH:
        for name, (tf, cfg) in IMPROVE_VARIANTS.items():
            r = {"method": key, "variant": name, "tf": tf, "cfg": cfg}
            for label, span in (("is", IS), ("isb", ISB), ("oos", OOS)):
                res = run(mk(key, tf, cfg), tf, span)
                r[label] = slim(S.metrics(res))
                if name == "base" and label == "is":
                    base_res[key] = res
            rows.append(r)
            print("RESULT " + json.dumps(r, default=str), flush=True)
            print(f"== {key:8s} {name:18s} IS {r['is']['total_return']*100:+7.2f}% (gross {r['is']['gross_return']*100:+6.2f}%, "
                  f"S {r['is']['sharpe'] or 0:5.2f}, {r['is']['trades']:4d} tr) | OOS {r['oos']['total_return']*100:+7.2f}% "
                  f"(gross {r['oos']['gross_return']*100:+6.2f}%, S {r['oos']['sharpe'] or 0:5.2f}, {r['oos']['trades']:4d} tr)",
                  flush=True)
    # ---- meta-label filter on the base settings (5-min), pooled over the 20 methods
    mi = {k: i for i, k in enumerate(BENCH)}
    XA, yA, XI, yI = [], [], [], []
    for key, res in base_res.items():
        X, y, t = ML.trade_rows(res, stocks[5], spy[5], mi[key])
        for x, l, d in zip(X, y, t):
            XI.append(x), yI.append(l)
            if d <= ISA[1]:
                XA.append(x), yA.append(l)
    print(f"meta-label: {len(XA)} IS-A trades ({sum(yA)/max(1,len(yA)):.0%} winners), {len(XI)} IS trades", flush=True)
    model_a = ML.fit(XA, yA)
    valid = {}
    for thr in ML_THRESHOLDS:
        tot = 0.0
        for key in BENCH:
            res = run(ML.Vetoed(mk(key, 5, {}), model_a, thr, mi[key]), 5, ISB)
            valid[(key, thr)] = slim(S.metrics(res))
            tot += valid[(key, thr)]["total_return"]
        print(f"   threshold {thr:.2f}: IS-B sum of returns over 20 methods {tot*100:+.2f}%", flush=True)
    base_isb = sum(r["isb"]["total_return"] for r in rows if r["variant"] == "base")
    thr = max(ML_THRESHOLDS, key=lambda t: sum(valid[(k, t)]["total_return"] for k in BENCH))
    print(f"   base (no filter) IS-B sum {base_isb*100:+.2f}% | chosen threshold {thr}", flush=True)
    model = ML.fit(XI, yI)
    oos_X, oos_y, oos_p = [], [], []
    for key in BENCH:
        r = {"method": key, "variant": f"ML filter p>={thr}", "tf": 5, "cfg": {"ml_thr": thr}, "isb": valid[(key, thr)]}
        res = run(ML.Vetoed(mk(key, 5, {}), model, thr, mi[key]), 5, OOS)
        r["oos"] = slim(S.metrics(res))
        r["is"] = dict(r["isb"])                         # the honest in-sample figure for the ML filter = validation
        rows.append(r)
        bo = run(mk(key, 5, {}), 5, OOS)
        X, y, _ = ML.trade_rows(bo, stocks[5], spy[5], mi[key])
        if X:
            import numpy as np
            oos_X += X
            oos_y += y
            oos_p += list(model.predict_proba(np.array(X, dtype=float))[:, 1])
        print("RESULT " + json.dumps(r, default=str), flush=True)
        print(f"== {key:8s} {'ML filter':18s} valid {r['isb']['total_return']*100:+7.2f}% (S {r['isb']['sharpe'] or 0:5.2f}, "
              f"{r['isb']['trades']:4d} tr) | OOS {r['oos']['total_return']*100:+7.2f}% (S {r['oos']['sharpe'] or 0:5.2f}, "
              f"{r['oos']['trades']:4d} tr)", flush=True)
    print(f"meta-label AUC on all out-of-sample base trades: {ML.auc(oos_y, oos_p)}", flush=True)
    # ---- per method: best variant by in-sample Sharpe (validation for ML), then the overall top 5
    best = []
    for key in BENCH:
        ok = [r for r in rows if r["method"] == key and r["is"]["trades"] >= MIN_TRADES and r["is"]["sharpe"] is not None]
        if ok:
            b = max(ok, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
            base = next(r for r in rows if r["method"] == key and r["variant"] == "base")
            best.append(b)
            print(f"CHOSEN {key:8s} '{b['variant']}' | IS {b['is']['total_return']*100:+.2f}% S{b['is']['sharpe']:.2f} "
                  f"(base {base['is']['total_return']*100:+.2f}%) | OOS {b['oos']['total_return']*100:+.2f}% "
                  f"(base {base['oos']['total_return']*100:+.2f}%)", flush=True)
    best.sort(key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]), reverse=True)
    print("TOP5: " + " | ".join(f"{r['method']} '{r['variant']}' IS {r['is']['total_return']*100:+.2f}% OOS "
                                f"{r['oos']['total_return']*100:+.2f}%" for r in best[:5]), flush=True)
    print(f"positive in-sample: {sum(1 for r in best if r['is']['total_return'] > 0)} of {len(best)} methods; "
          f"positive in both: {sum(1 for r in best if r['is']['total_return'] > 0 and r['oos']['total_return'] > 0)}")
    cheap = S.Costs(slippage_bps=1.0, half_spread_bps=0.5)   # information only: half the assumed fill costs
    for r in best[:5]:
        if r["variant"].startswith("ML"):
            continue
        tf, cfg = IMPROVE_VARIANTS[r["variant"]]
        a = S.metrics(run(mk(r["method"], tf, cfg), tf, IS, cheap))["total_return"]
        o = S.metrics(run(mk(r["method"], tf, cfg), tf, OOS, cheap))["total_return"]
        print(f"   cost check {r['method']} '{r['variant']}' at 1.5 bps/side: IS {a*100:+.2f}% OOS {o*100:+.2f}%")
    print(f"done in {time.time()-t0:.0f}s")


def main_earnings():
    """Earnings-gap and post-earnings-drift variants on ~100 large caps (earnings.py); same split, 3 bps per side."""
    import earnings as E
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    start = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=200)
    raw = A.bars(E.LARGE_CAPS + ["SPY"], "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    daily = {s: W.daily_bars(r) for s, r in raw.items()}
    for bars in daily.values():
        for i, b in enumerate(bars):
            b["i"] = i
    sessions = sorted(b["d"] for b in daily["SPY"])
    stocks = {s: v for s, v in daily.items() if s != "SPY"}
    sur = E.finnhub_surprises(list(stocks))
    print(f"daily bars for {len(stocks)} stocks | Finnhub surprises for {sum(1 for v in sur.values() if v)} stocks, "
          f"periods {sorted({str(p) for v in sur.values() for p, _, _ in v})[:8]} | {time.time()-t0:.0f}s", flush=True)
    if E.IDENT == "edgar":
        if not os.environ.get("SEC_USER_AGENT"):
            print("EDGAR needs the repository variable SEC_USER_AGENT (\"Name contact@email\", SEC fair-access policy); "
                  "skipping", flush=True)
            return
        E.EDGAR = E.edgar_releases(list(stocks))
        allr = [t for v in E.EDGAR.values() for t in v if t.date() >= IS[0] - timedelta(days=10)]
        pre = sum(1 for t in allr if t.time() < S.dtime(9, 30))
        post = sum(1 for t in allr if t.time() >= S.dtime(16, 0))
        print(f"EDGAR 8-K Item 2.02 releases: {sum(1 for v in E.EDGAR.values() if v)} companies, {len(allr)} since IS start "
              f"| before 9:30 ET {pre}, after 16:00 {post}, during the session {len(allr) - pre - post}", flush=True)
    events = E.find_events(stocks, sur, IS[0], OOS[1])
    print(f"reaction sessions located by: {E.IDENT}", flush=True)
    for m in (E.MISSES or [])[:40]:
        print(f"MISS {m[0]} {m[1]} items={m[2]} | " + " || ".join(m[3]), flush=True)
    print(f"events: {len(events)} (IS {sum(1 for e in events if e['d'] <= IS[1])}, OOS {sum(1 for e in events if e['d'] >= OOS[0])}) | "
          f"with surprise sign {sum(1 for e in events if e['sur'])} | median rvol "
          f"{sorted(e['rvol'] for e in events)[len(events)//2] if events else 0:.1f} | gap >= 2%: "
          f"{sum(1 for e in events if abs(e['gap']) >= 0.02)}", flush=True)
    by_day = {}
    for e in events:
        by_day.setdefault(e["d"], []).append(e)
    results = {}                                   # (variant, gap_min) -> [(exit date, net, gross, event date)]
    for d, evs in sorted(by_day.items()):
        a = datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET).astimezone(timezone.utc)
        rows = A.bars(sorted({e["sym"] for e in evs}), "5Min", a.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      end=(a + timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        for e in evs:
            bars5 = [b for b in S.to_bars(rows.get(e["sym"], []), 5) if b["day"] == d]
            for g in E.GAPS:
                for v, (gross, net) in E.intraday_trades(e, bars5, g).items():
                    results.setdefault((v, g), []).append((d, net, gross, d))
            bars = stocks[e["sym"]]
            for v, (gross, net) in E.drift_trades(e, bars).items():
                n = int(v.split("_")[1])
                results.setdefault((v, 0.0), []).append((bars[e["i"] + n]["d"], net, gross, d))
    print(f"5-min event sessions fetched | {time.time()-t0:.0f}s", flush=True)
    rows = []
    for (v, g), tr in sorted(results.items()):
        r = {"variant": v, "gap_min": g}
        for label, span in (("is", IS), ("oos", OOS)):
            sel = [(x, net) for x, net, gross, d in tr if span[0] <= d <= span[1]]
            r[label] = E.summarize(sel, [s for s in sessions if span[0] <= s <= span[1]])
            r[label]["gross_bps"] = (sum(gross for x, net, gross, d in tr if span[0] <= d <= span[1]) / max(1, len(sel))) * 1e4
        rows.append(r)
        print("RESULT " + json.dumps(r, default=str), flush=True)
        f = lambda m: (f"{m.get('trades', 0):4d} tr, {m.get('mean_bps', 0):+6.1f} bps/trade (gross {m.get('gross_bps', 0):+6.1f}), "
                       f"t {m.get('t') or 0:+5.2f}, win {m.get('win_rate') or 0:.0%}, port {m.get('total_return', 0)*100:+6.2f}%, "
                       f"S {m.get('sharpe') or 0:5.2f}")
        print(f"== {v:11s} gap>={g:.0%}  IS {f(r['is'])} | OOS {f(r['oos'])}", flush=True)
    ok = [r for r in rows if r["is"].get("trades", 0) >= MIN_TRADES and r["is"].get("sharpe") is not None]
    ok.sort(key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]), reverse=True)
    for r in ok[:5]:
        print(f"RANK {r['variant']} gap>={r['gap_min']:.0%}: IS {r['is']['total_return']*100:+.2f}% S{r['is']['sharpe']:.2f} "
              f"({r['is']['mean_bps']:+.1f} bps) | OOS {r['oos'].get('total_return', 0)*100:+.2f}% "
              f"S{r['oos'].get('sharpe') or 0:.2f} ({r['oos'].get('mean_bps', 0):+.1f} bps, {r['oos'].get('trades', 0)} tr)")
    print(f"done in {time.time()-t0:.0f}s")


def _with(m, allowed):
    m.allowed = allowed
    return m


def main_blend():
    """Best daily model: which way of spreading the daily capital across the daily methods holds up?"""
    import blend as B
    import picks as P
    import swing as W
    from datetime import date
    t0 = time.time()
    IS = tuple(date.fromisoformat(x) for x in S.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in S.SPLIT["oos"])
    start = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc) - timedelta(days=560)
    raw = A.bars(sorted(set(W.UNIVERSE) | set(P.UNIVERSE)), "1Day", start.strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    series = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    W.add_ranks(series)
    P.annotate_ranks(series, "swing")
    sessions = sorted(b["d"] for b in series["SPY"])
    # methods start trading one 6-month lookback (+ a margin) before the in-sample start
    warm = [d for d in sessions if d < IS[0]][-(B.LOOKBACK_MAX + 10)]
    end = min(OOS[1], sessions[-1])
    results = {k: W.simulate(series, W.make(k), 100_000.0, days=(warm, end)) for k in B.POOL}
    print(f"daily bars for {len(series)} symbols from {sessions[0]} | methods from {warm} | IS {IS[0]}→{IS[1]} | "
          f"OOS {OOS[0]}→{OOS[1]} | {time.time()-t0:.0f}s")
    for k, r in results.items():
        for label, span in (("is", IS), ("oos", OOS)):
            m = S.metrics(B.window(B.blend(results, {"kind": "fixed", "w": {k: 1.0}}, sessions, warm, end), *span))
            print(f"  method {k:9s} {label}: {m['total_return']*100:+6.2f}%  Sharpe {m['sharpe'] or 0:5.2f}")
    rows = []
    for name, rule in B.RULES.items():
        full = B.blend(results, rule, sessions, warm, end)
        r = {"method": "blend", "variant": name, "cfg": rule}
        for label, span in (("is", IS), ("oos", OOS)):
            r[label] = slim(S.metrics(B.window(full, *span)))
        r["months"] = [{"m": t["t0"][:7], "w": {k: round(v, 2) for k, v in t["weights"].items()},
                        "r": round(t["pnl"] / t["e0"], 4)} for t in full["trades"] if t["t0"] >= IS[0].isoformat()]
        rows.append(r)
        print("RESULT " + json.dumps(r, default=str))
    ok = [r for r in rows if r["is"]["sharpe"] is not None]
    win = max(ok, key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]))
    for r in rows:
        print(f"{'*' if r is win else ' '} {r['variant']:34s} IS {r['is']['total_return']*100:+6.2f}% "
              f"Sharpe {r['is']['sharpe'] or 0:5.2f} DD {r['is']['max_drawdown']*100:6.2f}% | OOS "
              f"{r['oos']['total_return']*100:+6.2f}% Sharpe {r['oos']['sharpe'] or 0:5.2f} DD {r['oos']['max_drawdown']*100:6.2f}%")
    print(f"BEST blend: '{win['variant']}' | IS net {win['is']['total_return']*100:+.2f}% Sharpe {win['is']['sharpe']:.2f}"
          f" | OOS net {win['oos']['total_return']*100:+.2f}% Sharpe {win['oos']['sharpe']}")
    for label, span in (("is", IS), ("oos", OOS)):
        print(f"SPY buy&hold {label}: {S.metrics(W.buy_and_hold(series, 'SPY', 100_000.0, days=span))['total_return']*100:+.2f}%")
    print("SUMMARY " + json.dumps({"best": win, "rows": rows}, default=str))
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    import sys
    (main_picks() if "--picks" in sys.argv else main_swing() if "--swing" in sys.argv
     else main_sip() if "--sip" in sys.argv else main_blend() if "--blend" in sys.argv
     else main_nm() if "--nm" in sys.argv else main_bench() if "--bench" in sys.argv
     else main_improve() if "--improve" in sys.argv else main_earnings() if "--earnings" in sys.argv else main())
