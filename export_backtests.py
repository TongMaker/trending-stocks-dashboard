"""research.yml modes export_small / export_crypto: full histories of the small-company and crypto tests for the
Strategies tab (same layout as the trending-stocks backtest). Prints one `EXPORT` line per chunk of gzip+base64 JSON;
`python3 export_backtests.py --save <log file>` turns such a log into data/bt_<name>.json (committed, loaded by fetch_data.py)."""
from __future__ import annotations

import base64
import gzip
import json
import math
import statistics as stt
import sys
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
from backtest import monthly

CAPITAL = 100_000.0


def pack(key, name, short, days, rets, deals, costs, gross, split, per_year, live=False):
    """One method in renderBT's format. days: dates; rets: daily returns; deals: [(date, net $)]; costs in $."""
    eq, e = [], CAPITAL
    for r in rets:
        e *= 1 + r
        eq.append(e)

    def part(a, b):
        r = [x for d, x in zip(days, rets) if a <= d <= b]
        v = pk = 1.0
        dd = 0.0
        for x in r:
            v *= 1 + x
            pk = max(pk, v)
            dd = min(dd, v / pk - 1)
        sd = stt.pstdev(r) if r else 0
        n = [p for d, p in deals if a <= d <= b]
        return {"total_return": round(v - 1, 5), "max_drawdown": round(dd, 5), "trades": len(n),
                "sharpe": round(stt.mean(r) / sd * math.sqrt(per_year), 3) if sd else None}
    win, loss = sum(p for _, p in deals if p > 0), -sum(p for _, p in deals if p <= 0)
    m = {**part(days[0], days[-1]), "gross_return": round(gross, 5), "cost_total": round(costs, 2),
         "win_rate": sum(p > 0 for _, p in deals) / len(deals) if deals else None, "profit_factor": win / loss if loss else None,
         "avg_trade": sum(p for _, p in deals) / len(deals) if deals else None}
    keep = [i for i in range(len(days)) if i % 5 == 0 or i == len(days) - 1 or days[i] == split["oos"][0]]      # about weekly
    return {"key": key, "name": name, "short": short, "live": live, "metrics": m, "split": {k: {"base": part(*v)} for k, v in split.items()},
            "curve": {"d": [days[i].isoformat() for i in keep], "e": [round(eq[i], 1) for i in keep]},
            "monthly": [{"m": x["m"], "r": round(x["r"], 5)} for x in monthly([(d.isoformat(), v) for d, v in zip(days, eq)], CAPITAL)]}


def emit(name, strategies, days, split):
    for s in strategies:
        a, b = s["split"]["is"]["base"], s["split"]["oos"]["base"]
        print(f"BT {s['name']:42s} IS {a['total_return']*100:+7.1f}% DD {a['max_drawdown']*100:6.1f}% | OOS {b['total_return']*100:+7.1f}% "
              f"DD {b['max_drawdown']*100:6.1f}% | {s['metrics']['trades']} trades, costs ${s['metrics']['cost_total']:,.0f}, before costs {s['metrics']['gross_return']*100:+.1f}%")
    out = {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "capital": CAPITAL, "strategies": strategies,
           "split": {k: [d.isoformat() for d in v] for k, v in split.items()},
           "window": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "sessions": len(days)}}
    z = base64.b64encode(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 9)).decode()
    for i in range(0, len(z), 4000):
        print(f"EXPORT {name} {i // 4000:04d} {z[i:i + 4000]}", flush=True)


def small():
    import research_smallswing as R
    import small_caps as SC
    import small_swing as B
    real = A.bars

    def patient(*args, **kw):                                  # a skipped chunk would silently change the test
        for wait in (20, 40, 60, None):
            try:
                return real(*args, **kw)
            except A.AlpacaError as e:
                if e.status != 429 or wait is None:
                    sys.exit(f"bars unavailable: {e}")
                time.sleep(wait)
    A.bars = patient
    daily, firsts, spy, _ = R.load()
    sess = [b["d"] for b in spy]
    px = {s: ([b["d"] for b in v], v, {b["d"]: b for b in v}) for s, v in daily.items()}
    pct = R.build(daily, firsts, spy)
    w = {k: x for k, x in SC.DEFAULT_WEIGHTS.items() if x}
    ranks = {d: sorted((s for s in p if p[s]["_range"] >= SC.MIN_RANGE), key=lambda s: -sum(p[s][k] * x for k, x in w.items())) for d, p in pct.items()}
    days = [d for d in sess if d >= R.FIRST][1:]
    split = {"is": (days[0], R.IS_END), "oos": (next(d for d in days if d > R.IS_END), days[-1])}
    live = {"buffer": B.KEEP, "stop": B.STOP, "trend": True, "weak": B.WEAK}
    log = []
    R.simulate(ranks, px, spy, sess, log=log, **live)
    gain = {}
    for s, d, g in log:
        if d >= split["oos"][0]:
            gain[s] = gain.get(s, 0) + g
    best = max(gain, key=gain.get)
    print("best later stock", best)
    out = []

    def add(key, name, short, rk=ranks, n=R.N, cost=R.COST, is_live=False, **kw):
        acct = {"costs": 0.0, "deals": []}
        r, _, _ = R.simulate(rk, px, spy, sess, n=n, cost=cost, acct=acct, **kw)
        g, _, _ = R.simulate(rk, px, spy, sess, n=n, cost=0, **kw)
        out.append(pack(key, name, short, days, [r[d] for d in days], [(d, p * CAPITAL) for d, p in acct["deals"]], acct["costs"] * CAPITAL,
                        math.prod(1 + g[d] for d in days) - 1, split, 252, is_live))
    add("hold", "Live rule", "Keep 30", is_live=True, **live)
    add("nobest", f"Live rule without {best}", f"No {best}", rk={d: [s for s in r if s != best] for d, r in ranks.items()}, **live)
    add("cash", "Cash in weak markets", "Cash", **{**live, "weak": 0.0})
    add("nostop", "No stop", "No stop", **{**live, "stop": None})
    add("tight", "Keep only the top 10", "Top 10", **{**live, "buffer": 10})
    add("monthly", "Re-rank once a month", "Monthly", every=21, stop=B.STOP, trend=True, weak=B.WEAK)
    add("all", "All newer companies", "All", rk={d: sorted(p) for d, p in pct.items()}, n=max(len(p) for p in pct.values()), cost=0, every=21)
    ret = {b["d"]: b["c"] / a["c"] - 1 for a, b in zip(spy, spy[1:])}
    r = [ret[d] for d in days]
    out.append(pack("spy", "SPY buy & hold", "SPY", days, r, [], 0.0, math.prod(1 + x for x in r) - 1, split, 252))
    emit("small", out, days, split)


def crypto():
    import numpy as np
    import crypto_trader as B
    import research_crypto as R
    data, half, t0, n = R.load()
    D = n // R.DAY
    d0 = datetime.fromtimestamp(t0, timezone.utc).date()
    lo, hi = 45, (date.fromisoformat(R.IS_END) - d0).days + 1
    days = [d0 + timedelta(days=i) for i in range(lo, D)]
    split = {"is": (days[0], date.fromisoformat(R.IS_END)), "oos": (d0 + timedelta(days=hi), days[-1])}
    rule = B.RULE
    lst = R.lists(data, D)[0][rule["list"]]
    per = 24 * 60 // rule["tf"]
    dayix = np.arange(D * per) // per
    sig = {s: ((y := x if rule["tf"] == 5 else R.tenmin(x)), *R.signals(y, rule["tf"])) for s, x in data.items()}
    out = []
    for key, m, name, short in (("range8", rule["method"], "Live rule (80% range breakout)", "Range 80"), ("range5", "range breakout 0.5", "50% range breakout", "Range 50"),
                                ("brk", "breakout 24h", "24-hour breakout", "Breakout"), ("ema", "EMA 6h/24h", "Average cross 6h / 24h", "Averages"),
                                ("dip", "dip 12h 3.0sd", "Buy the dip", "Dip"), ("mom", "24h momentum", "24-hour momentum", "Momentum")):
        tr = []
        for s, (y, sg, ok) in sig.items():
            en, ex, sd = sg[m]
            en = en[:len(dayix)] & lst[s][dayix] & ok[:len(dayix)]
            tr += [(z // per, net, g) for z, net, g in R.walk(y[:len(dayix)], en, ex[:len(dayix)], sd, rule["tf"], R.MAKER, R.TAKER + half[s], True, lo * per, len(dayix))]
        r, g = np.zeros(D), np.zeros(D)
        for z, net, gr in tr:
            r[z] += net / R.SLOTS
            g[z] += gr / R.SLOTS
        before = CAPITAL * np.concatenate([[1.0], np.cumprod(1 + r)[:-1]]) / R.SLOTS                       # $ per slot that day
        out.append(pack(key, name, short, days, r[lo:].tolist(), [(d0 + timedelta(days=int(z)), float(before[z] * net)) for z, net, _ in tr],
                        float(sum(before[z] * (gr - net) for z, net, gr in tr)), float(np.prod(1 + g[lo:]) - 1), split, 365, key == "range8"))
    c = data["BTC/USD"][R.DAY - 1::R.DAY, 3][:D]
    r = (c[lo:] / c[lo - 1:-1] - 1).tolist()
    out.append(pack("btc", "Holding Bitcoin", "Bitcoin", days, r, [], 0.0, math.prod(1 + x for x in r) - 1, split, 365))
    emit("crypto", out, days, split)


def save(path):
    parts = {}
    for line in open(path):
        if " EXPORT " in " " + line:
            _, name, i, z = line[line.index("EXPORT "):].split()
            parts.setdefault(name, {})[i] = z
    for name, p in parts.items():
        raw = gzip.decompress(base64.b64decode("".join(p[i] for i in sorted(p))))
        json.loads(raw)
        with open(f"data/bt_{name}.json", "wb") as fh:
            fh.write(raw)
        print(name, len(raw), "bytes")


if __name__ == "__main__":
    save(sys.argv[2]) if sys.argv[1] == "--save" else {"small": small, "crypto": crypto}[sys.argv[1]]()
