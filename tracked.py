"""A second ranking for the multi-day small-company bot, followed without trading: the live list without the worst third by company quality
(`filter` in research_quality.py, PROGRESS row 65: ahead of the live ranking in the backtest, but noticed only after seeing the results).
journal.yml runs this every evening after journal.py: each recorded list gets the quality of all its companies as it was public on the evening before
-> data/live/<year-month>/quality.jsonl. livecheck.py then runs the backtest engine with both rankings from the same close, holdings and costs.
No order is ever sent. A missed evening is caught up exactly, because every number counts from the day it was filed.

Declared on Dec 28 2026, before the first session: it is judged after June 30 2027. It becomes the live ranking only if it is ahead after costs by more
than one standard error of the daily differences, and only with the user's yes.
  python tracked.py            rate the lists that have no rating yet
  python tracked.py --check    this path against the study's own numbers, and today's list (research.yml mode small_quality_live): saves nothing"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import numpy as np

import journal as J
import livecheck as L
import research_quality as Q
from common import now_utc

FILE, UNTIL = "quality.jsonl", date(2027, 6, 30)
WINDOW = timedelta(days=130)                                               # the reaction to a report counts for 63 sessions


def ratings(want, closes, companies):
    """{day: {"day", "known": the session before, "quality": {symbol: 0-100 or None}, "out": the worst third}}. want {day: {symbol: first day}},
    closes {symbol: {day: price}} with SPY, companies as research_quality.lookup returns them."""
    cal, syms = sorted(closes["SPY"]), sorted({s for v in want.values() for s in v})
    first = {s: f for v in want.values() for s, f in v.items()}
    P = {"days": np.array([d.toordinal() for d in cal]), "syms": np.array(syms), "first": np.array([first[s].toordinal() for s in syms]),
         "C": np.array([[closes.get(s, {}).get(d, np.nan) for s in syms] for d in cal], float), "bench": {"SPY": (None, np.array([closes["SPY"][d] for d in cal]))}}
    parts, out = Q.raw_parts(P, companies), {}
    for d, names in want.items():
        i = max(k for k, x in enumerate(cal) if x < d)
        ok = np.array([[s in names for s in syms]])
        q = Q.quality({k: x[[i]] for k, x in parts.items()}, ok)
        good = Q.strong(q, ok)[0]
        out[d] = {"day": d.isoformat(), "known": cal[i].isoformat(), "quality": {s: round(float(x), 1) if np.isfinite(x) else None for s, x in zip(syms, q[0]) if s in names},
                  "out": [s for s, g in zip(syms, good) if s in names and not g]}
    return out


def collect(want, now):
    """Prices and SEC filings for `ratings`."""
    import small_caps as SC
    first = {s: f for v in want.values() for s, f in v.items()}
    bars = L.daily(["SPY", *sorted(first)], min(want) - WINDOW, now)
    names = {u["sym"]: u["name"] for u in SC.universe()}
    book, upto = Q.directory([names.get(s, "") for s in first]), max(want).toordinal()
    with ThreadPoolExecutor(6) as ex:
        got = dict(zip(first, ex.map(lambda s: Q.lookup(s, names.get(s, ""), first[s].toordinal(), False, book, upto), first)))
    return {s: {d: r[3] for d, r in v.items()} for s, v in bars.items()}, {s: v for s, v in got.items() if v}


def lists():
    """{day: {symbol: first day}} of every recorded list with all its candidates."""
    return {date.fromisoformat(d["small"]["for"]): {s: date.fromisoformat(f) for s, f in d["small"]["all"].items()} for d in J.decisions() if d["small"].get("for") and d["small"].get("all")}


def rated():
    """{day: rating} from the record."""
    return {date.fromisoformat(r["day"]): r for p in J.months(FILE) for line in open(p) if line.strip() for r in [json.loads(line)]}


def main():
    now, have = now_utc(), rated()
    want = {d: v for d, v in lists().items() if d > L.START and d not in have and d.weekday() < 5}
    if not want:
        print("[tracked] nothing to rate")
        return
    for d, r in ratings(want, *collect(want, now)).items():
        path = os.path.join(J.ROOT, f"{d:%Y-%m}", FILE)
        old = {json.loads(x)["day"]: x for x in open(path).read().splitlines()} if os.path.exists(path) else {}
        old[r["day"]] = json.dumps(r, separators=(",", ":"))
        J.write(path, "\n".join(old[k] for k in sorted(old)) + "\n")
        print(f"[tracked] {d}: {len(r['quality'])} companies, {sum(v is None for v in r['quality'].values())} without enough numbers, {len(r['out'])} left out, known on {r['known']}")


def check():
    import gzip

    import research_daily as R
    from common import published
    now, P = now_utc(), R.panel(R.load())
    D = json.load(gzip.open(Q.FILE, "rt"))
    i, syms = len(P["days"]) - 1, P["syms"].tolist()
    q = Q.quality({k: x[[i]] for k, x in Q.raw_parts(P, D).items()}, P["hold"][[i]])
    good, js = Q.strong(q, P["hold"][[i]])[0], np.flatnonzero(P["hold"][i])
    last = date.fromordinal(int(P["days"][i]))
    want = {last + timedelta(days=1): {syms[j]: date.fromordinal(int(P["first"][j])) for j in js}}
    r = ratings(want, *collect(want, now))[last + timedelta(days=1)]
    a, b = {syms[j]: q[0, j] for j in js}, {s: np.nan if x is None else x for s, x in r["quality"].items()}
    gap = {s: abs(a[s] - b[s]) if np.isfinite(a[s]) and np.isfinite(b[s]) else 0.0 if np.isnan(a[s]) and np.isnan(b[s]) else 99.0 for s in a}
    print(f"CHECK {r['known']} | {len(a)} companies | same rating (within .1) {sum(g <= 0.1 for g in gap.values())} | biggest gaps " + " ".join(f"{s} {a[s]:.1f}/{b[s]:.1f}" for s in sorted(gap, key=lambda s: -gap[s])[:6])
          + f" | left out {len(r['out'])}, differently from the study: {sorted(set(r['out']) ^ {syms[j] for j in js if not good[j]})}")
    sc = published()["small_caps"]
    today = date.fromisoformat(sc["as_of_day"])
    want = {today: {x["sym"]: date.fromisoformat(x["first"]) for x in sc["rows"]}}
    r = ratings(want, *collect(want, now))[today]
    print(f"TODAY list for {today}, known on {r['known']}: {len(r['quality'])} of {sc['universe']['candidates']} companies, {len(r['out'])} left out | in the top 30: "
          + " ".join(f"{n}.{x['sym']}:{r['quality'][x['sym']]}" for n, x in enumerate(sc["rows"][:30], 1) if x["sym"] in r["out"]))


if __name__ == "__main__":
    check() if "--check" in sys.argv else main()
