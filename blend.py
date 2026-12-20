"""Best daily model: spread the daily capital across the daily methods (swing.py) by how they have done lately.

Each method trades its own sleeve exactly as in swing.simulate. On the first session of every month the sleeves are
re-weighted by a RULE, using only returns up to the previous close (no look-ahead):

  fixed     fixed weights, e.g. {"tom": .5, "picks": .5} (the setup before this module)
  top       the N methods with the best trailing Sharpe over `lookback` sessions, equal weight; a method whose
            trailing return is not positive gets no weight (its slot stays in cash)
  core+top  a fixed core (e.g. TOM) plus the best other method(s) for the rest

Switching is charged one extra market fill (slippage + half spread) on the capital that changes sleeves, because a
sleeve that is picked up mid-trade has to buy its open positions. Sleeves drift within the month.
"""
from __future__ import annotations

import math
from datetime import date

from strategy import Costs

POOL = ("tom", "picks", "rotation", "trend", "pullback", "regime")

# Pre-declared rules (research.py --blend). Chosen by in-sample Sharpe after costs, then checked out-of-sample.
RULES: dict[str, dict] = {
    "tom 50 + picks 50 (previous live)": {"kind": "fixed", "w": {"tom": 0.5, "picks": 0.5}},
    "picks only": {"kind": "fixed", "w": {"picks": 1.0}},
    "tom only": {"kind": "fixed", "w": {"tom": 1.0}},
    "equal weight, all six": {"kind": "fixed", "w": {k: 1 / len(POOL) for k in POOL}},
    "best 1 by 3-month Sharpe": {"kind": "top", "n": 1, "lookback": 63},
    "best 2 by 3-month Sharpe": {"kind": "top", "n": 2, "lookback": 63},
    "best 2 by 6-month Sharpe": {"kind": "top", "n": 2, "lookback": 126},
    "best 3 by 3-month Sharpe": {"kind": "top", "n": 3, "lookback": 63},
    "tom 50 + best other 3-month": {"kind": "core+top", "core": {"tom": 0.5}, "n": 1, "lookback": 63},
    "tom 34 + best 2 others 3-month": {"kind": "core+top", "core": {"tom": 0.34}, "n": 2, "lookback": 63},
}
LOOKBACK_MAX = max(r.get("lookback", 0) for r in RULES.values())


def returns(curve, capital):
    """{date: daily return} from an engine curve [(iso date, equity), ...]."""
    out, prev = {}, capital
    for d, e in curve:
        out[date.fromisoformat(d)] = e / prev - 1 if prev else 0.0
        prev = e
    return out


def sharpe(rs):
    if len(rs) < 2:
        return None
    m = sum(rs) / len(rs)
    sd = (sum((r - m) ** 2 for r in rs) / (len(rs) - 1)) ** .5
    return m / sd * math.sqrt(252) if sd else None


def weights(rule: dict, rets: dict[str, dict], asof: date | None, sessions: list[date]) -> dict[str, float]:
    """Sleeve weights decided at the close of `asof` from each method's returns over the trailing lookback."""
    if rule["kind"] == "fixed":
        return dict(rule["w"])
    core = dict(rule.get("core", {}))
    lb = rule["lookback"]
    past = [d for d in sessions if asof and d <= asof][-lb:]
    if len(past) < lb:
        return core                                      # not enough history yet: core only, rest in cash
    scored = []
    for k, r in rets.items():
        if k in core:
            continue
        xs = [r.get(d, 0.0) for d in past]
        tot = math.prod(1 + x for x in xs) - 1
        s = sharpe(xs)
        if s is not None and tot > 0:
            scored.append((s, tot, k))
    free = 1.0 - sum(core.values())
    best = [k for _, _, k in sorted(scored, reverse=True)[:rule["n"]]]
    return {**core, **{k: free / rule["n"] for k in best}}


def month_starts(sessions):
    return [d for i, d in enumerate(sessions) if i == 0 or (d.year, d.month) != (sessions[i - 1].year, sessions[i - 1].month)]


def blend(results: dict[str, dict], rule: dict, sessions: list[date], start: date, end: date,
          capital=100_000.0, costs: Costs | None = None) -> dict:
    """Engine-style result (curve, one pseudo-trade per month, costs) for `rule` over [start, end].
    `results` are full-cost swing.simulate results per method that start well before `start` (for the lookback).
    A month's `gross` is its result before switching costs (the methods' own trading costs are already inside)."""
    cm = costs or Costs()
    rets = {k: returns(r["curve"], r["capital"]) for k, r in results.items()}
    days = [d for d in sessions if start <= d <= end]
    starts = set(month_starts(days))
    sleeves, curve, trades, month = {"cash": capital}, [], [], None
    tot = {"impact": 0.0, "fees": 0.0}

    def close_month(t1):
        e1 = sum(sleeves.values())
        trades.append({**month, "t1": t1.isoformat(), "pnl": e1 - month["e0"], "gross": e1 - month["e0"] + month["cost"]})

    for d in days:
        if d in starts:
            if month:
                close_month(d)
            eq = sum(sleeves.values())
            prev = [x for x in sessions if x < d]
            new = {k: v for k, v in weights(rule, rets, prev[-1] if prev else None, sessions).items() if v > 0}
            old = {k: v / eq for k, v in sleeves.items() if k != "cash"}
            turnover = sum(abs(new.get(k, 0) - old.get(k, 0)) for k in set(new) | set(old))
            cost = eq * turnover * cm.impact
            tot["impact"] += cost
            eq -= cost
            sleeves = {k: eq * v for k, v in new.items()}
            sleeves["cash"] = eq - sum(sleeves.values())
            month = {"sym": " + ".join(f"{k} {v:.0%}" for k, v in new.items()) or "cash", "side": "long",
                     "t0": d.isoformat(), "e0": eq + cost, "cost": cost, "r": None, "reason": "monthly re-weight",
                     "weights": new}
        for k in sleeves:
            if k != "cash":
                sleeves[k] *= 1 + rets[k].get(d, 0.0)
        curve.append((d.isoformat(), sum(sleeves.values())))
    if month:
        close_month(days[-1])
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot}


def window(res: dict, start: date, end: date) -> dict:
    """The part of a blended result inside [start, end], re-based to its own starting equity."""
    pts = [(d, e) for d, e in res["curve"] if start.isoformat() <= d <= end.isoformat()]
    before = [e for d, e in res["curve"] if d < start.isoformat()]
    cap0 = before[-1] if before else res["capital"]
    k = res["capital"] / cap0
    tr = [t for t in res["trades"] if start.isoformat() <= t["t0"] <= end.isoformat()]
    tr = [{**t, "pnl": t["pnl"] * k, "gross": t["gross"] * k, "cost": t["cost"] * k} for t in tr]
    return {"trades": tr, "curve": [(d, e * k) for d, e in pts], "capital": res["capital"],
            "costs": {"impact": sum(t["cost"] for t in tr), "fees": 0.0}}
