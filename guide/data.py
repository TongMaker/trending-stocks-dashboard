"""Everything the explanation page shows -> guide/data.json, taken from the app's own records.
  python guide/data.py <folder>
folder: page.json (DATA of the published dashboard), small_hist.json and crypto_hist.json (guide/export.py), examples.json (guide/examples.py),
spy.json, coins.json, m5.json (Yahoo price charts). The page itself is made by guide/build.py."""
import csv
import json
import os
import sys
from datetime import date, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import examples as E
import strategy as S

KPIS = ["lowvol", "high", "new", "liq", "mom6", "trend", "momx"]
sig = lambda v, n=5: float(f"{v:.{n}g}")


def series(chart):
    """A daily Yahoo chart: dates, open, high, low, close and the factor that adds dividends back."""
    q, adj = chart["indicators"]["quote"][0], (chart["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    rows = [(datetime.fromtimestamp(t, timezone.utc).date(), *x) for t, *x in zip(chart["timestamp"], q["open"], q["high"], q["low"], q["close"], adj or q["close"]) if None not in x]
    return list(zip(*rows))


def spy(chart):
    d, o, _, _, c, a = series(chart)
    o2 = [x * y / z for x, y, z in zip(o, a, c)]
    cents = [round(x * 100) for x in c]
    return {"d0": d[0].isoformat(), "gap": "".join(str((b - a_).days) for a_, b in zip(d, d[1:])), "c": [cents[0]] + [b - a_ for a_, b in zip(cents, cents[1:])],
            "r": [round((o2[i + 1] / o2[i] - 1) * 1e5) for i in range(len(d) - 1)],
            "left": 4}                                                                     # sessions of December 2026 after the last day: 28, 29, 30, 31


def coins(charts, start=date(2024, 1, 1)):
    out = {}
    for s in ("BTC", "ETH", "SOL", "DOGE"):
        ch = charts.get(s) or charts.get(s + "-USD")
        d, _, h, lo, c, _ = series(ch)
        k = next(i for i, x in enumerate(d) if x >= start) - 100                       # 100 days more, for Bitcoin's average
        assert all((b - a).days == 1 for a, b in zip(d[k:], d[k + 1:-1])), s
        out[s] = {"d0": d[k].isoformat(), "h": [sig(x) for x in h[k:]], "l": [sig(x) for x in lo[k:]], "c": [sig(x) for x in c[k:]]}
    return out


def ranking(sc):
    """The candidates of the last list with the raw KPIs and their percentiles."""
    rows, last = sc["rows"], date.fromisoformat(sc["rows"][0]["w_end"])
    raw = {"lowvol": lambda r: round(r["range"] * 100, 2), "high": lambda r: round((r["high"] - 1) * 100, 1), "new": lambda r: round((last - date.fromisoformat(r["first"])).days / 30.44, 1),
           "liq": lambda r: round(r["liq"] / 1e6, 1), "mom6": lambda r: round(r["mom6"] * 100, 1), "trend": lambda r: round(r["trend"] * 3, 1), "momx": lambda r: round(r["momx"] * 100, 1)}
    w = sc["default_weights"]
    for r in rows:
        assert abs(sum(w[k] * r["pct"][k] for k in KPIS) / sum(w[k] for k in KPIS) - r["score"]) < 0.02, r["sym"]
    return {"day": last.isoformat(), "keys": KPIS, "trained": [w[k] for k in KPIS], "fixed": [3.0, 2.55, 2.44, 2.42, 2.19, 0.92, 1.91], "universe": sc["universe"],
            "rows": [[r["sym"], r["name"], r["price"], r["score"], [raw[k](r) for k in KPIS], [r["pct"][k] for k in KPIS], r["w"][-26:]] for r in rows]}


def real_trade(charts):
    """The trending bot's own Broadcom trade of Dec 22 2026 on that day's 15-minute bars, and the two days before it for the indicator lab."""
    bars = S.add_indicators(S.to_bars(S.resample(E.rows(charts["AVGO"]), 15), 15))
    day = [b for b in bars if b["day"] == date(2026, 12, 22)]
    r = lambda v, d=2: None if v is None else round(v, d)
    signal = day[2]                                                                       # 10:00-10:15, bought at 10:16
    assert signal["c"] < signal["bbl"] and signal["rsi"] < 30 and signal["dtrend"] is not False and day[15]["c"] >= day[15]["bb_mid"]
    lab = [b for b in S.to_bars(E.rows(charts["AVGO"]), 5) if date(2026, 12, 18) <= b["day"] <= date(2026, 12, 22)]
    return {"day": "2026-12-22", "start": 570, "bars": [[r(b[k]) for k in "ohlc"] for b in day], "up": [r(b["bbu"]) for b in day], "mid": [r(b["bb_mid"]) for b in day], "lo": [r(b["bbl"]) for b in day],
            "rsi": [r(b["rsi"], 1) for b in day], "atr": r(signal["atr"], 3), "in": 3, "out": 16, "entry": 380.78, "exit": 386.60, "qty": 1, "pnl": 5.82,
            "lab": [[r(b["o"]), r(b["h"]), r(b["l"]), r(b["c"]), int(b["v"])] for b in lab]}


def curves(T, keys):
    by = {s["key"]: s for s in T["strategies"]}
    d = by[keys[0]]["curve"]["d"]
    assert all(by[k]["curve"]["d"] == d for k in keys)
    return {"d": d, "e": {k: [round(x) for x in by[k]["curve"]["e"]] for k in keys}}


def main(folder):
    load = lambda n: json.load(open(os.path.join(folder, n)))
    page, m5 = load("page.json"), load("m5.json")
    opt, trend, small = page["tests"]["options"], page["tests"]["trending_5min"], page["bots"]["small"]["positions"]
    spread = next(r for r in opt["rows"] if r["method"] == "bps_20d_7+trend")["real"]
    C, coin = opt["curves"], page["bots"]["crypto"]
    with open(os.path.join(os.path.dirname(HERE), "data", "live", "2026-12", "trades.csv")) as fh:
        live = [[t["bot"], t["symbol"], t["side"], t["method"], float(t["qty"]), t["opened"][:16], t["closed"][:16], float(t["entry"]), float(t["exit"]), float(t["gain"]), t["reason"]] for t in csv.DictReader(fh)]
    out = {"asof": page["account"]["closes"]["day"], "spy": spy(load("spy.json")), "coins": coins(load("coins.json")), "rank": ranking(page["small_caps"]),
           "held": [[p["sym"], p["qty"], p["entry"], p["price"], p["stop"]] for p in small],
           "crank": {"weights": coin["weights"], "rows": [[r["sym"].split("/")[0], r["score"], r["to_high"], r["parts"]] for r in coin["ranking"]]},
           "small": load("small_hist.json"), "crypto": load("crypto_hist.json"), "five": curves(trend, ["bbmr", "gapgo", "st", "v3", "ema", "spy"]),
           "costs": {s["key"]: [s["metrics"][k] for k in ("trades", "gross_return", "cost_total", "total_return", "win_rate")] for s in trend["strategies"]},
           "options": {"d": C["spy"]["d"], "e": {k: [round(x) for x in C[k]["e"]] for k in ("bps_20d_7+trend", "spy")}, "weeks": [[c["t0"], round(c["ret"] * 1e4)] for c in spread["cycles"]],
                      "model": {"k": opt["calibration"]["atm_mult"], "a": opt["calibration"]["skew_a"], "b": 0.05, "n": opt["calibration"]["n"]}},
           "avgo": real_trade(m5), "ex": load("examples.json"), "live": live}
    with open(os.path.join(HERE, "data.json"), "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    for k, v in out.items():
        print(f"{k:8} {len(json.dumps(v, separators=(',', ':'))):8,}")
    return out


if __name__ == "__main__":
    main(sys.argv[1])
