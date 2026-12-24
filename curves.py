"""The gain of every bot over time for the Trading tab, $ since its first trade: rebuilt from price bars while the report still lists all of its trades
and they are recent, from the permanent record (data/live, one point a day) after that. The last point is always live."""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta, timezone

import alpaca_api as A
import journal
from common import BOTS, ET, ts

RECENT = timedelta(days=45)
stamp = lambda t: t.astimezone(timezone.utc).isoformat(timespec="seconds")
total = lambda r: round((r.get("stats") or {}).get("net_pnl", 0) + sum(p.get("upl") or 0 for p in r["positions"]), 2)


def rebuilt(r, now) -> list:
    """[[time, $], ...] of one report, marked to the closing price of every bar. A position without a bar yet counts as 0."""
    legs = [(t["sym"], ts(t["t0"]), ts(t["t1"]), t["entry"], t["qty"], t["side"], t["pnl"]) for t in r["trades"]]
    legs += [(p["sym"], ts(p["t0"]), None, p["entry"], p["qty"], p["side"], None) for p in r["positions"]]
    if not legs:
        return []
    first, coin = min(l[1] for l in legs), "/" in legs[0][0]
    age = now - first
    tf, step = ("5Min", 5) if age < timedelta(days=3) else ("1Hour", 60) if age < RECENT else ("1Day", 390)
    marks, bars = {}, (A.crypto_bars if coin else A.bars)(sorted({l[0] for l in legs}), tf, (first - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    for s, rows in bars.items():
        for x in rows:
            t = ts(x["t"])
            if coin:
                end = t + timedelta(minutes=step)
            else:                                                # regular session only
                et = t.astimezone(ET)
                et = et.replace(hour=9, minute=30) if tf == "1Day" else et
                if not dtime(9, 0) <= et.time() < dtime(16, 0):
                    continue
                end = min(et + timedelta(minutes=step), et.replace(hour=16, minute=0))
            if first < end <= now:
                marks.setdefault(end, {})[s] = x["c"]
    out, last = [], {}
    for t in sorted(marks):
        last.update({s: (t, c) for s, c in marks[t].items()})
        gain = 0.0
        for s, t0, t1, entry, qty, side, pnl in legs:
            if t1 and t1 <= t:
                gain += pnl
            elif t0 < t and s in last and last[s][0] > t0:
                gain += (last[s][1] - entry) * qty * (-1 if side == "short" else 1)
        out.append([stamp(t), round(gain, 2)])
    return [[stamp(first), 0.0], *out[-600:], [stamp(now), total(r)]]


def recorded(bot) -> list:
    """[[time, $], ...]: total gain after every close, from the permanent record."""
    return [[r["page"], float(r["gain"])] for r in sorted(journal.load("days"), key=lambda r: r["day"]) if r["bot"] == bot and r["gain"]]


def curve(r, now) -> list:
    first = min((ts(x["t0"]) for x in r["trades"] + r["positions"]), default=now)
    legs = any(x.get("legs") for x in r["trades"] + r["positions"])              # options have no price bars worth rebuilding from
    if not legs and r["stats"]["trades"] <= len(r["trades"]) and now - first < RECENT:
        return rebuilt(r, now)
    return recorded(r["bot"]) + [[stamp(now), total(r)]]


def all_curves(bots) -> dict:
    now, out = datetime.now(timezone.utc).replace(microsecond=0), {}
    for name in BOTS:
        r = bots.get(name)
        if r and "stats" in r:
            try:
                out[name] = curve(r, now)
            except Exception as e:                               # a chart must never stop the page update
                print(f"gain curve {name} failed:", str(e)[:200])
    return out
