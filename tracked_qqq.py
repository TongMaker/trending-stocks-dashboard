"""The rule that came closest in the intraday studies, followed without trading: the noise area on the Nasdaq fund QQQ (research_noise.py, PROGRESS row 68).
journal.yml runs this every evening: the finished sessions go through the study's own functions -> data/live/<year-month>/qqq.jsonl, one line per session,
written once -> data/live/qqq.json for the Trading tab. No order is ever sent. A missed evening is caught up from the same prices.

Rule: every half hour from 10:00 to 15:30 New York time, long while the price is above both the usual distance from the open (average of the last 14 sessions at
that time of day, counted from the higher of open and last close) and the day's average price (VWAP), short below both the other way round, else out; closed at
15:55, nothing overnight. Always 100% of the money. Shortened sessions: no trade, as in the study. Prices: 5-minute bars of the full market, filled at the first
trade after the decision. Cost of an order as in the study's last year, .7 bps; what it would have cost at the real quotes 5 seconds later stands next to it.

Declared on Dec 31 2026, before the close it counts from:
 judged  after Dec 31 2029. It may be proposed to the user as a paper bot if it gained after costs with t >= 1.65 (5% by chance) and its orders would have cost at
         most 1.5 bps on average at real quotes. As good as in the test (Sharpe ratio 1.12) it passes with a chance of about 60%, without an edge with 5%.
 dropped before that as soon as it stands 18% below its highest point, twice the worst fall in the 11 years of the test.
 Nothing about the rule changes on the way, and it only ever trades with the user's yes.
  python tracked_qqq.py            record the finished sessions and update the page data
  python tracked_qqq.py --check    the last 120 sessions of the study through this path, next to the study's own result (research.yml mode math_noise_live): saves nothing"""
from __future__ import annotations

import json
import os
import sys
import warnings
from datetime import date, timedelta

import numpy as np

import alpaca_api as A
import journal as J
import research_math as R
import research_noise as N
from common import ET, now_utc, write_json
from intraday_data import BARS, FILE as STUDY, sessions, slots, utc

NAME, FILE, OUT = "QQQ", "qqq.jsonl", "qqq.json"
START, FIRST, UNTIL, DROP = date(2026, 12, 31), date(2027, 1, 4), date(2029, 12, 31), 0.18      # counted from START's close on; FIRST = the session after it
HALF_GAP = 0.2                                                              # bps; with R.SLIP["fund"] the .7 bps of the docstring
BEFORE = timedelta(days=50)                                                 # sessions needed before a day: 20 for the usual moves
AT = np.append(R.KS, R.EXIT)                                                # 5-minute bars at whose start the rule may trade; the last one is the exit


def clock(k):
    """New York time at the start of 5-minute bar k."""
    return f"{(570 + 5 * k) // 60:02d}:{(570 + 5 * k) % 60:02d}"


def prices(first, now):
    """Finished sessions since `first`, full market -> [(day, number of its 5-minute bars)], bars[day, 1, open/high/low/close/volume, 78]."""
    t = now.astimezone(ET)
    cal = [(d, n) for d, n in sessions(t.date().isoformat(), first.isoformat()) if d < t.date() or t.hour * 60 + t.minute >= 570 + 5 * n + 20]
    rows = A.bars([NAME], "5Min", utc(cal[0][0], 570), end=utc(cal[-1][0], 570 + 5 * (cal[-1][1] - 1)), feed="sip").get(NAME) or []
    by = {}
    for r in rows:
        by.setdefault(r["t"][:10], []).append(r)
    return cal, np.stack([slots(d, by.get(d.isoformat(), []), n) for d, n in cal])[:, None]


def calculate(cal, bars):
    """The study on these sessions -> its stocks-and-days object, positions [day, time], gain and cost per day (shares of the money)."""
    G = N.as_group([d.toordinal() for d, _ in cal], [n for _, n in cal], [NAME], bars, lambda fund, month: HALF_GAP)
    p = R.noise_area(G, 0)[0]
    return (G, p, *R.fund_result(G, 0, p))


def record(cal, G, p, gain, cost):
    """{day: its line in the record}; orders [time, -2..2, price]."""
    M, rows = G.M, G.M.row[0]
    out = {d: {"day": d.isoformat(), "gain": round(float(gain[i]), 7), "cost": round(float(cost[i]), 7), "hold": round(float(np.expm1(M.on[rows[i]] + M.daymove[rows[i]])), 7), "orders": []}
           for i, (d, _) in enumerate(cal) if rows[i] >= 0}
    for i, q, side in N.orders(p):
        out[cal[i][0]]["orders"].append([clock(int(AT[q])), int(side), round(float(M.px[rows[i], AT[q]]), 4)])
    for i, (d, n) in enumerate(cal):
        if n < BARS and d in out:
            out[d]["short_day"] = True
    return out


def quotes(line):
    """Adds to every order what it would have cost against its price at the real quotes 5 seconds later (bps, below 0: a better price)."""
    for o in line["orders"]:
        x = N.best(NAME, date.fromisoformat(line["day"]), int(o[0][:2]) * 60 + int(o[0][3:]), 5)
        o.append(round(float(np.sign(o[1]) * ((x[1] if o[1] > 0 else x[0]) / o[2] - 1) * 1e4), 3) if x else None)
    return line


def trades(line):
    """The session's trades, each from one change of position to the next, gain after costs."""
    out, side, since = [], 0, None
    for o in line["orders"]:
        if side:
            out.append({"day": line["day"], "side": side, "from": since[0], "to": o[0], "entry": since[1], "exit": o[2], "gain": round(side * (o[2] / since[1] - 1) - 2 * (HALF_GAP + R.SLIP["fund"]) / 1e4, 6)})
        side += o[1]
        since = (o[0], o[2])
    return out


def drawing(cal, G, p):
    """The last full session every five minutes in dollars: price, usual range, the day's average price, and when the rule was long or short."""
    f = len(G.d) - 1
    i, op = int(G.d[f]), float(G.M.open[G.rows[f]])
    last = op * float(np.exp(-G.M.on[G.rows[f]]))
    money = lambda first, x: [round(first, 2), *(round(op * float(np.exp(v)), 2) for v in x[f])]
    x, top, low, average = R.noise_lines(G, 0, np.arange(1, BARS + 1))
    held, flat = [], np.append(p[i], 0)
    for q in range(R.K):
        if flat[q] and (q == 0 or flat[q] != flat[q - 1]):
            to = next(k for k in range(q, R.K + 1) if flat[k] != flat[q])
            held.append([clock(int(AT[q])), clock(int(AT[to])), int(flat[q])])
    return {"day": cal[i][0].isoformat(), "t": [clock(k) for k in range(BARS + 1)], "price": money(op, x), "top": money(max(op, last), top), "low": money(min(op, last), low), "average": money(op, average), "held": held}


def recorded():
    """The record, oldest session first."""
    return sorted((json.loads(line) for p in J.months(FILE) for line in open(p) if line.strip()), key=lambda r: r["day"])


def page(rows, last):
    """What the Trading tab shows."""
    net, hold = np.array([r["gain"] - r["cost"] for r in rows]), np.array([r["hold"] for r in rows])
    worth, T = np.cumprod([1.0, *(1 + net)]), [t for r in rows for t in trades(r)]
    paid = [(abs(o[1]), o[3]) for r in rows for o in r["orders"] if o[3] is not None]
    line = lambda w: [round(float(x) - 1, 6) for x in w]
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "start": START.isoformat(), "first": FIRST.isoformat(), "until": UNTIL.isoformat(), "drop": -DROP, "days": len(rows), "d": [START.isoformat(), *(r["day"] for r in rows)],
           "line": line(worth), "hold": line(np.cumprod([1.0, *(1 + hold)])), "worst": round(float((worth / np.maximum.accumulate(worth)).min() - 1), 5), "trades": len(T), "won": sum(t["gain"] > 0 for t in T),
           "recent": T[-12:][::-1], "cost": {"assumed": HALF_GAP + R.SLIP["fund"], "n": len(paid)}, "last": last}
    if paid:
        out["cost"]["measured"] = round(sum(a * c for a, c in paid) / sum(a for a, _ in paid), 2)
    if len(rows) >= 20:
        out["t"] = round(float(R.tstat(net)), 2)
    return out


def main():
    now, rows = now_utc(), recorded()
    have = {r["day"] for r in rows}
    cal, bars = prices((date.fromisoformat(rows[-1]["day"]) if rows else START) - BEFORE, now)
    seen = np.isfinite(bars[:, 0, 3]).sum(1)
    G, p, gain, cost = calculate(cal, bars)
    for (d, n), k in zip(cal, seen):
        if d <= START or d.isoformat() in have:
            continue
        if k < n and now.date() - d < timedelta(days=5):                     # prices with a hole look like prices: tried again the next evenings, then taken as they are
            print(f"::warning::{NAME} {d}: only {k} of {n} bars, not recorded yet")
            continue
        r = quotes(record(cal, G, p, gain, cost)[d])
        path = os.path.join(J.ROOT, f"{d:%Y-%m}", FILE)
        old = {json.loads(x)["day"]: x for x in open(path).read().splitlines()} if os.path.exists(path) else {}
        old[r["day"]] = json.dumps(r, separators=(",", ":"))
        J.write(path, "\n".join(old[x] for x in sorted(old)) + "\n")
        print(f"[qqq] {d}: rule {1e2*(r['gain']-r['cost']):+.2f}% after costs, {NAME} {1e2*r['hold']:+.2f}% | orders {r['orders']}")
    out = page(recorded(), drawing(cal, G, p))
    write_json(os.path.join(J.ROOT, OUT), out)
    print(f"[qqq] {out['days']} sessions counted | rule {out['line'][-1]*100:+.2f}% after costs, holding {out['hold'][-1]*100:+.2f}% | {out['trades']} trades, {out['won']} won | worst fall {out['worst']*100:.2f}% | drawing of {out['last']['day']}")


def check():
    """The same sessions once from the study's file and once through this path."""
    z = np.load(STUDY)
    M = R.Market({k: z[k] for k in z.files})
    G = R.Group(M, z, "fund")
    j = next(i for i, k in enumerate(G.who[-1]) if k >= 0 and M.names[k] == NAME)
    p = R.noise_area(G, j)[0]
    gain, cost = R.fund_result(G, j, p)
    days = M.date[-120:]
    cal, bars = prices(days[0] - BEFORE, now_utc())
    mine = calculate(cal, bars)
    at, lines = {d: i for i, (d, _) in enumerate(cal)}, record(cal, *mine)
    same = [bool((mine[1][at[d]] == p[M.date.index(d)]).all()) for d in days]
    a = np.array([[gain[M.date.index(d)], cost[M.date.index(d)]] for d in days])
    b = np.array([[lines[d]["gain"], lines[d]["cost"]] for d in days])
    print(f"CHECK {days[0]} - {days[-1]}: same positions on {sum(same)} of {len(days)} days | gain before costs, study {N.total(a[:, 0]):+.3%}, here {N.total(b[:, 0]):+.3%}, biggest difference of a day {np.abs(a - b)[:, 0].max()*1e4:.2f} bps | "
          f"after costs {N.total(a[:, 0] - a[:, 1]):+.3%}, here {N.total(b[:, 0] - b[:, 1]):+.3%} | different {[d.isoformat() for d, s in zip(days, same) if not s]}")
    for d, n in cal[-8:]:
        r = quotes(lines[d])
        print(f"  {d} ({n} bars): rule {1e2*(r['gain']-r['cost']):+.2f}%, {NAME} {1e2*r['hold']:+.2f}% | orders {r['orders']}")
    x = page([{**lines[d], "orders": [[*o[:3], None] for o in lines[d]["orders"]]} for d in days], drawing(cal, *mine[:2]))
    print("PAGE " + json.dumps({k: v for k, v in x.items() if k not in ("d", "line", "hold")}))


if __name__ == "__main__":
    warnings.filterwarnings("ignore", "Mean of empty slice|All-NaN slice")
    check() if "--check" in sys.argv else main()
