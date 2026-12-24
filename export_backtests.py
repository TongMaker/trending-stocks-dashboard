"""Test histories for the Strategies tab, in the layout of the trending-stocks backtest: retrain.py rebuilds data/bt_small.json and
data/bt_crypto.json with these helpers every month."""
from __future__ import annotations

import math
import statistics as stt
from datetime import datetime, timezone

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


def packed(strategies, days, split):
    return {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "capital": CAPITAL, "strategies": strategies,
            "split": {k: [d.isoformat() for d in v] for k, v in split.items()},
            "window": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "sessions": len(days)}}


def crypto_histories(syms, bars, days, F, live, other, cost, trained):
    """live / other: the scores in use and the ones not in use (`trained` says which is which)."""
    import numpy as np

    import crypto_trader as B
    import research_crypto as R
    lo, cut = days.index(R.T_LO), days.index(R.T_HI)
    split = {"is": (days[lo], days[cut - 1]), "oos": (days[cut], days[-1])}
    btc, free, v = F["btc"], np.zeros(len(syms)), B.RULE
    names = {True: ("trained", "New highs, KPI weights trained every month", "Trained"), False: ("fixed", "New highs, fixed weights of Dec 2026", "Fixed")}
    rotate = {"kind": "rank", "score": "liquid", "N": 5, "keep": 5, "every": 7, "gate": "coin>20d+BTC>50d", "stop": 0.0, "hold": 0}
    out = []
    for (key, name, short), r, S in ((names[trained], v, live), (names[not trained], v, other), (("nofilter", "Live rule without the Bitcoin filter", "No filter"), {**v, "gate": "none"}, live),
                                     (("volume", "New highs, most traded first", "By volume"), {**v, "score": "liquid"}, live), (("rotate", "5 most traded coins, changed weekly", "Rotation"), rotate, live),
                                     (("btctrend", "Bitcoin while above its 100-day average", "Bitcoin trend"), None, live)):
        sim = lambda c: (R.run(r, bars, F, S, c, lo, renew=r.get("renew", False)) if r else
                         R.simulate(bars, c, lambda t, held: ({btc}, [btc]) if F["ma"][100][btc, t - 1] else (set(), []), 1, 0.0, 0, lo))
        eq, tr = sim(cost)
        paid = [(i, pnl / ret if ret else 0.0, pnl) for _, i, ret, pnl, _, _ in tr]
        fees = sum(p * cost[i] + (p + g) / (1 - cost[i]) * cost[i] for i, p, g in paid) * CAPITAL
        out.append(pack(key, name, short, days[lo:], (eq[lo:] / eq[lo - 1:-1] - 1).tolist(), [(days[t], g * CAPITAL) for t, _, _, g, _, _ in tr], float(fees),
                        float(sim(free)[0][-1] - 1), split, 365, key == names[trained][0]))
    c = bars[3][btc]
    r = np.nan_to_num(c[lo:] / c[lo - 1:-1] - 1).tolist()
    out.append(pack("btc", "Holding Bitcoin", "Bitcoin", days[lo:], r, [], 0.0, math.prod(1 + x for x in r) - 1, split, 365))
    return out, days[lo:], split
