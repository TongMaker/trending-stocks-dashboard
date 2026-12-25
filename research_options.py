"""research.py --options: SPY option strategies, model-priced (options.py), on their own long split (2016–2023 choose,
2024–2026 test), plus a check of the pricing model against today's real SPY option quotes (Alpaca, indicative feed)."""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta

import alpaca_api as A
import options as O
import strategy as S


def slim(m):
    keep = ("trades", "total_return", "gross_return", "cost_total", "sharpe", "profit_factor", "max_drawdown", "win_rate")
    return {k: (round(m[k], 5) if isinstance(m.get(k), float) else m.get(k)) for k in keep}


def load_data():
    raw = A.bars(["SPY"], "1Day", "2015-10-01T00:00:00Z", adjustment="split")["SPY"]
    spy = {datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(S.ET).date(): float(r["c"]) for r in raw}
    return O.load(date(2015, 10, 1), date.today(), spy)


def run_all(days, spy, vix):
    IS = tuple(date.fromisoformat(x) for x in O.SPLIT["is"])
    OOS = tuple(date.fromisoformat(x) for x in O.SPLIT["oos"])
    rows = []
    for key, spec in O.SPECS.items():
        r = {"method": key, "name": spec.name}
        for label, span in (("is", IS), ("oos", OOS)):
            r[label] = slim(S.metrics(O.simulate(spec, days, spy, vix, span)))
        rows.append(r)
    spy_rows = {label: slim(S.metrics(O.spy_hold(days, spy, span))) for label, span in (("is", IS), ("oos", OOS))}
    ok = [r for r in rows if r["is"]["trades"] >= 20 and r["is"]["sharpe"] is not None]
    ok.sort(key=lambda r: (r["is"]["sharpe"], r["is"]["total_return"]), reverse=True)
    return rows, spy_rows, ok


def model_check(days, spy, vix):
    """Model price / market mid for SPY options 25–50 days out within ±8% of spot, and the real half-spreads."""
    today = date.today()
    s, atm = spy[days[-1]], O.ATM_MULT * vix[days[-1]] / 100
    snaps = A.option_snapshots("SPY", expiration_date_gte=(today + timedelta(days=25)).isoformat(),
                               expiration_date_lte=(today + timedelta(days=50)).isoformat())
    diffs = []
    for sym, sn in snaps.items():
        m = re.match(r"SPY(\d{6})([CP])(\d{8})", sym)
        q = sn.get("latestQuote") or {}
        if not m or not q.get("ap") or not q.get("bp"):
            continue
        exp = datetime.strptime(m.group(1), "%y%m%d").date()
        k, kind = int(m.group(3)) / 1000, "call" if m.group(2) == "C" else "put"
        if abs(k / s - 1) > 0.08:
            continue
        mid = (q["ap"] + q["bp"]) / 2
        if mid > 0.2:
            mod = O.price(kind, s, k, (exp - today).days / 365, atm)
            diffs.append({"ratio": mod / mid, "kind": kind, "k": k, "exp": exp.isoformat(), "mid": mid, "model": mod,
                          "half_spread": (q["ap"] - q["bp"]) / 2 / mid, "t": (exp - today).days / 365,
                          "otm": (kind == "put" and k < s) or (kind == "call" and k > s)})
    if not diffs:
        return None
    rs = sorted(d["ratio"] for d in diffs)
    hs = sorted(d["half_spread"] for d in diffs)
    return {"diffs": diffs, "s": s, "vix": vix[days[-1]],
            "n": len(diffs), "ratio_median": rs[len(rs) // 2], "ratio_p10": rs[len(rs) // 10],
            "ratio_p90": rs[9 * len(rs) // 10], "half_spread_median": hs[len(hs) // 2],
            "sample": sorted(diffs, key=lambda d: (d["exp"], d["kind"], d["k"]))[::max(1, len(diffs) // 8)][:8]}


def report(rows, spy_rows, ok, title):
    print(f"---- {title} (ATM = {O.ATM_MULT:.2f} x VIX, skew A = {O.SKEW_A:.2f})", flush=True)
    for r in rows:
        print("RESULT " + json.dumps({**r, "model": title}, default=str))
        i, o = r["is"], r["oos"]
        print(f"== {r['method']:17s} IS {i['total_return']*100:+7.1f}% S {i['sharpe'] or 0:5.2f} DD {i['max_drawdown']*100:6.1f}% "
              f"n {i['trades']:3d} win {(i['win_rate'] or 0)*100:3.0f}% | OOS {o['total_return']*100:+7.1f}% "
              f"S {o['sharpe'] or 0:5.2f} DD {o['max_drawdown']*100:6.1f}% n {o['trades']:3d}", flush=True)
    for label, m in spy_rows.items():
        print(f"SPY buy&hold {label}: {m['total_return']*100:+.1f}% Sharpe {m['sharpe']:.2f} DD {m['max_drawdown']*100:.1f}%")
    for r in ok[:5]:
        print(f"RANK {r['method']}: IS {r['is']['total_return']*100:+.1f}% S{r['is']['sharpe']:.2f} | OOS "
              f"{r['oos']['total_return']*100:+.1f}% S{r['oos']['sharpe'] or 0:.2f}")


def check_line(c, title):
    print(f"MODEL CHECK {title}: {c['n']} real SPY quotes (25–50 days, ±8%): model/market median {c['ratio_median']:.2f} "
          f"(10–90%: {c['ratio_p10']:.2f}–{c['ratio_p90']:.2f}) | real half-spread median "
          f"{c['half_spread_median']*100:.1f}% of mid (model: max($0.01, 1.5%))", flush=True)


def main():
    t0 = time.time()
    days, spy, vix = load_data()
    print(f"SPY + VIX daily: {len(days)} sessions {days[0]} → {days[-1]} | {time.time()-t0:.0f}s", flush=True)
    report(*run_all(days, spy, vix), "uncalibrated model")
    try:
        c = model_check(days, spy, vix)
    except Exception as e:
        print(f"MODEL CHECK failed: {e}")
        c = None
    if not c:
        print("no market quotes: calibrated run skipped")
        return
    check_line(c, "before calibration")
    otm = [(d["kind"], d["k"], d["t"], d["mid"]) for d in c["diffs"] if d["otm"]]
    am, sa, err = O.calibrate(otm, c["s"], c["vix"])
    print(f"CALIBRATED on {len(otm)} out-of-the-money quotes: ATM = {am:.2f} x VIX, skew A = {sa:.2f}, "
          f"median |log error| {err:.3f}", flush=True)
    check_line(model_check(days, spy, vix), "after calibration")
    report(*run_all(days, spy, vix), "calibrated model")
    print(f"done in {time.time()-t0:.0f}s")


REAL_START = date(2024, 2, 1)     # first month with Alpaca option bars
TOP_REAL = 10


def robust_rank(rows_uncal, rows_cal, min_trades=20):
    """Each strategy's worse in-sample Sharpe across the two model settings; highest first."""
    cal = {r["method"]: r for r in rows_cal}
    out = []
    for r in rows_uncal:
        c = cal[r["method"]]
        if min(r["is"]["trades"], c["is"]["trades"]) < min_trades or None in (r["is"]["sharpe"], c["is"]["sharpe"]):
            continue
        out.append({"method": r["method"], "name": r["name"], "robust_is": min(r["is"]["sharpe"], c["is"]["sharpe"]),
                    "is_uncal": r["is"], "is_cal": c["is"], "oos_model": c["oos"]})
    return sorted(out, key=lambda x: x["robust_is"], reverse=True)


def main_v2():
    """Research v2: 44 strategies (13 + trend/VIX-filtered sellers); choose on 2018–2023 by the worse in-sample
    Sharpe of the uncalibrated and the quote-calibrated model; replay the top 10 on REAL option prices 2024 → today."""
    import options_real as R
    t0 = time.time()
    days, spy, vix = load_data()
    print(f"SPY + VIX daily: {len(days)} sessions {days[0]} → {days[-1]} | strategies {len(O.SPECS)}", flush=True)
    O.ATM_MULT, O.SKEW_A = 0.95, 0.35
    rows_u, spy_rows, _ = run_all(days, spy, vix)
    c = model_check(days, spy, vix)
    otm = [(d["kind"], d["k"], d["t"], d["mid"]) for d in c["diffs"] if d["otm"]]
    am, sa, err = O.calibrate(otm, c["s"], c["vix"])
    print(f"CALIBRATED on {len(otm)} OTM quotes: ATM = {am:.2f} x VIX, skew {sa:.2f}, error {err:.3f}", flush=True)
    rows_c, _, _ = run_all(days, spy, vix)
    ranked = robust_rank(rows_u, rows_c)
    span = (REAL_START, days[-1])
    sm = S.metrics(O.spy_hold(days, spy, span))
    print(f"SPY buy&hold {span[0]} → {span[1]}: {sm['total_return']*100:+.1f}% Sharpe {sm['sharpe']:.2f} DD {sm['max_drawdown']*100:.1f}%")
    for i, r in enumerate(ranked):
        line = (f"{i+1:2d}. {r['method']:24s} robust IS Sharpe {r['robust_is']:5.2f} (uncal {r['is_uncal']['sharpe']:.2f}, "
                f"cal {r['is_cal']['sharpe']:.2f}) | model 2024–26 {r['oos_model']['total_return']*100:+6.1f}% "
                f"S {r['oos_model']['sharpe'] or 0:5.2f}")
        if i < TOP_REAL:
            pr = R.RealPricer()
            res = O.simulate(O.SPECS[r["method"]], days, spy, vix, span, pricer=pr)
            m = S.metrics(res)
            r["real"] = slim(m)
            r["real"]["missing_opens"], r["real"]["fallback_marks"] = pr.missing_opens, pr.fallback_marks
            line += (f" | REAL {span[0]}→: {m['total_return']*100:+6.1f}% S {m['sharpe'] or 0:5.2f} DD "
                     f"{m['max_drawdown']*100:6.1f}% n {m['trades']:3d} win {(m['win_rate'] or 0)*100:3.0f}% "
                     f"(skipped opens {pr.missing_opens}, model marks {pr.fallback_marks})")
        print(line, flush=True)
        print("RESULT " + json.dumps(r, default=str))
    print(f"done in {time.time()-t0:.0f}s")


def main_strikes(keys=("bps_20d_7+trend", "csp_atm_30+trend")):
    """Real prices, one rule, several ways to choose the strike: the formula with fixed and with measured skew, and the market's own delta (live bot)."""
    from statistics import mean, quantiles
    import options_real as R
    days, spy, vix = load_data()
    span, pr = (REAL_START, days[-1]), R.RealPricer()
    pr.fetch = lambda names, start, end: pr._fetch(names, end - timedelta(days=50), end)          # the runs share the downloads but may open on different days
    for key in keys:
        for name, am, sa, market in (("formula 0.95/0.35", .95, .35, False), ("formula 0.85/0.20", .85, .20, False), ("formula 0.78/0.10", .78, .10, False), ("market delta", .95, .35, True)):
            O.ATM_MULT, O.SKEW_A, pr.market, pr.missing_opens, pr.fallback_marks = am, sa, market, 0, 0
            res = O.simulate(O.SPECS[key], days, spy, vix, span, pricer=pr)
            m, eq = S.metrics(res), dict(res["curve"])
            ks = [d for d, _ in res["curve"]]
            prev, rows = {b: eq[a] for a, b in zip(ks, ks[1:])}, []
            for x in res["trades"]:
                d, exp = date.fromisoformat(x["t0"]), O.expiry_for(date.fromisoformat(x["t0"]), O.SPECS[key].dte, days)
                s, t, k = spy[d], (exp - d).days / 365, x["strikes"]
                rows.append((x["t0"], k, round(-x["entry"], 3), round(x["pnl"] / (prev.get(x["t0"]) or res["capital"]), 5), R.implied_delta("put", pr.px(R.occ(exp, "put", k[0]), d), s, k[0], t), 1 - k[0] / s))
            dl, w = [r[4] for r in rows if r[4]], [r[3] for r in rows if r[3] > 0]
            pay = [r[2] / (r[1][0] - r[1][1]) for r in rows if len(r[1]) > 1]
            print(f"STRIKES {key} | {name}: {m['total_return']*100:+.1f}% Sharpe {m['sharpe']:.2f} DD {m['max_drawdown']*100:.1f}% | {len(rows)} trades, won {mean(r[3] > 0 for r in rows):.0%}, gain per winner {mean(w):.2%} | "
                  f"market delta {mean(dl):.3f} (10-90%: {quantiles(dl, n=10)[0]:.3f}-{quantiles(dl, n=10)[-1]:.3f}), {mean(r[5] for r in rows):.2%} below the price, payment/width {mean(pay) if pay else 0:.3f} | "
                  f"no contract {pr.missing_opens}, formula marks {pr.fallback_marks}", flush=True)
            wk, last = [], None
            for d, e in res["curve"]:
                k = date.fromisoformat(d).isocalendar()[:2]
                if k != last:
                    wk.append([d, round(e)])
                    last = k
                else:
                    wk[-1] = [wk[-1][0], round(e)]
            print("CURVE " + json.dumps({"key": key, "name": name, "weeks": wk, "trades": [[r[0], r[1], r[2], r[3], r[4] and round(r[4], 3)] for r in rows]}), flush=True)


if __name__ == "__main__":
    import sys
    main_strikes() if "--strikes" in sys.argv else main_v2() if "--v2" in sys.argv else main()
