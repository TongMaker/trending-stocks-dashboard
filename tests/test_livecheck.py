"""Live against the test: a bot that trades exactly like the backtest shows no gap, real costs show up as one, splits and fees are handled."""
import contextlib
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import journal as J
import livecheck as L

NAMES = [f"S{i:02d}" for i in range(40)]


def weekdays(a, n):
    out = []
    while len(out) < n:
        if a.weekday() < 5:
            out.append(a)
        a += timedelta(days=1)
    return out


def market(seed=3, after=15):
    """{symbol: {day: (o, h, l, c)}}: SPY for the 200-day average, 40 stocks around START and `after` sessions later."""
    rng = np.random.default_rng(seed)
    before = [d for d in weekdays(date(2026, 1, 5), 254) if d <= L.START][-230:]
    days = before + [d for d in weekdays(L.START + timedelta(days=1), after)]
    out = {}
    for s in ["SPY", *NAMES]:
        c = 700 if s == "SPY" else 40.0
        out[s] = {}
        for d in days:
            o = c * (1 + rng.normal(0, 0.003 if s == "SPY" else 0.005))
            c = o * (1 + rng.normal(0.001, 0.004 if s == "SPY" else 0.01))
            if s == "SPY" or d >= L.START - timedelta(days=7):
                out[s][d] = (o, max(o, c) * 1.002, min(o, c) * 0.998, c)
    return out, [d for d in days if d >= L.START], rng


@contextlib.contextmanager
def record(fills, lists, held, equity=100000.0):
    """A folder with a small journal in it."""
    with tempfile.TemporaryDirectory() as root:
        old, J.ROOT = J.ROOT, root
        try:
            J.save("fills", [{"id": f"f{i}", "bot": b, "time": f"{d}T15:40:00Z", "symbol": s, "side": "buy" if q > 0 else "sell", "qty": abs(q), "price": p, "cost_bps": c} for i, (b, d, s, q, p, c) in enumerate(fills)])
            J.save("holdings", [{"day": L.START.isoformat(), "bot": b, "symbol": s, "qty": q, "entry": p} for b, s, q, p in held])
            J.save("days", [{"day": L.START.isoformat(), "bot": "account", "equity": equity}])
            with open(os.path.join(root, "2026-12", "decisions.jsonl"), "w") as fh:
                for d, names in lists.items():
                    fh.write(json.dumps({"day": d.isoformat(), "small": {"built": f"{d}T09:00:00Z", "for": d.isoformat(), "ranking": [[s, 1.0] for s in names]}}) + "\n")
            yield root
        finally:
            J.ROOT = old


@contextlib.contextmanager
def prices(M, now, raw=None):
    def bars(syms, tf, start, end=None, feed="iex", adjustment="split", **kw):
        use = raw if raw and adjustment == "raw" else M
        return {s: [dict(zip("ohlc", v), t=f"{d}T05:00:00Z", v=1e6) for d, v in sorted(use[s].items()) if d.isoformat() >= start[:10]] for s in syms if s in use}

    def trade(method, path, body=None, **p):
        return [{"date": d.isoformat(), "close": "16:00"} for d in weekdays(date.fromisoformat(p["start"]), 5000) if d.isoformat() <= p["end"]]
    old = A.bars, A.trade
    A.bars, A.trade = bars, trade
    try:
        yield
    finally:
        A.bars, A.trade = old


def test_a_bot_that_trades_like_the_test_has_no_gap():
    """A live bot that follows the rule at the official opening prices: the same gain as the engine without costs."""
    import small_swing as B
    M, days, rng = market()
    order, lists = list(NAMES), {}
    for d in days:
        rng.shuffle(order)
        lists[d] = list(order)
    cap, spy = 100000.0 * B.ALLOC, sorted(M["SPY"])
    close = {d: M["SPY"][d][3] for d in spy}
    held = [("small", s, 20.0, M[s][days[0]][3]) for s in NAMES[:3]]
    fills = [("small", days[0], s, q, p, 0.0) for _, s, q, p in held]
    pos = {s: q for _, s, q, _ in held}
    cash = cap - sum(q * p for _, _, q, p in held)
    for before, d in zip(days, days[1:]):
        k = spy.index(before) + 1
        size = 1.0 if close[before] > np.mean([close[x] for x in spy[k - 200:k]]) else B.WEAK
        for s in [s for s in pos if lists[d].index(s) >= B.KEEP]:
            cash += pos[s] * M[s][d][0]
            fills.append(("small", d, s, -pos.pop(s), M[s][d][0], 5.0))
        val = cash + sum(q * M[s][before][3] for s, q in pos.items())
        for s in lists[d][:B.TOP]:
            if s not in pos and len(pos) < B.TOP and (amt := min(cash, val / B.TOP * size)) > 0.001 * val:
                pos[s] = amt / M[s][d][0]
                cash -= amt
                fills.append(("small", d, s, pos[s], M[s][d][0], 5.0))
    assert len(fills) > 40
    now = datetime(days[-1].year, days[-1].month, days[-1].day, 21, 45, tzinfo=timezone.utc)
    with record(fills, lists, held), prices(M, now):
        r = L.stocks(now, 100000.0)["small"]
    assert r["days"] == len(days) - 1 and abs(r["live"] - r["free"]) < 1e-4, r                    # same trades, same prices: no gap ...
    assert r["test"] < r["free"] - 0.01 and r["cost"]["measured"] > 4 and r["cost"]["enough"]      # ... and the test's costs are all of the difference
    assert r["line"]["live"][0] == r["line"]["test"][0] == 0 and r["normal"][0] < 0 < r["normal"][1]


def test_daily_rule_switches_at_the_next_open():
    M, days, _ = market()
    now = datetime(days[-1].year, days[-1].month, days[-1].day, 21, 45, tzinfo=timezone.utc)
    spy = M["SPY"]
    fills = [("daily", days[0], "SPY", 60.0, spy[days[0]][0], 0.1)]
    with record(fills, {days[0]: NAMES}, [("daily", "SPY", 60.0, spy[days[0]][0])]), prices(M, now):
        ind = [{"d": d, "o": v[0], "c": v[3], "tdm": 9, "tdm_end": -9, "sma200": 0 if d < days[3] else 1e9 if d < days[7] else 0} for d, v in spy.items()]
        r = L.daily_test(ind, spy, days, 60.0, 70000.0, 0.0)                            # above the average until day 3, below until day 7
        w, grow = 60 * spy[days[0]][3] / 70000, np.prod([1 + x for x in r])
        out = 1 - w + 60 * spy[days[4]][0] / 70000                                       # sold at the open after the first close below ...
        assert abs(np.prod([1 + x for x in r[:4]]) - out) < 1e-9 and r[4] == r[5] == r[6] == 0.0
        assert abs(grow - out * spy[days[-1]][3] / spy[days[8]][0]) < 1e-9                # ... and back in with all the money
        assert L.daily_test(ind, spy, days, 60.0, 70000.0, 0.001)[4 - 1] < r[3]
        b = L.stocks(now, 100000.0)["daily"]
        assert abs(b["live"] - 60 * (spy[days[-1]][3] - spy[days[0]][3]) / 70000) < 1e-5


def test_live_line_handles_splits_fees_and_missing_prices():
    d = weekdays(date(2026, 12, 28), 3)
    split = {"A": {d[0]: (5, 5, 5, 5.0), d[1]: (5, 5, 5, 6.0), d[2]: (5, 5, 5, 7.0)}}
    raw = {"A": {d[0]: (10, 10, 10, 10.0), d[1]: (5, 5, 5, 6.0)}}                       # two for one before day 1
    line = L.live_line([(d[0], "A", 10.0, 9.0)], L.last(split), d, L.scaler(split, raw))
    assert [round(x, 6) for x in line] == [10.0, 30.0, 50.0]                             # 10 at 9 = 20 at 4.5
    assert L.live_line([(d[0], "B", 10.0, 9.0)], L.last({}), d) == [0.0, 0.0, 0.0]        # no price: counts as unchanged
    line = L.live_line([(d[0], "A", 100.0, 5.0), (d[2], "A", -99.75, 7.0)], L.last(split), d, fee=0.0025)
    assert abs(line[0] - (99.75 * 5 - 500)) < 1e-9 and abs(line[2] - (99.75 * 7 * 0.9975 - 500)) < 1e-9


def test_costs_need_quotes_and_enough_fills():
    fills = [("small", L.START, "A", 10.0, 10.0, 4.0), ("small", L.START, "A", 30.0, 10.0, 8.0), ("small", L.START, "A", 30.0, 10.0, None), ("daily", L.START, "SPY", 1.0, 700.0, 0.5)]
    with record(fills, {L.START: NAMES}, []):
        c = L.costs("small", 30)
        assert c == {"assumed": 30, "n": 2, "enough": False, "measured": 7.0} and L.costs("crypto", 40) == {"assumed": 40, "n": 0, "enough": False}
    assert L.normal([0.01] * 5, 10, 21) is None and L.normal([0.0, 0.02] * 12, 0, 21) is None
    lo, hi = L.normal([0.0, 0.02] * 12, 21, 21)
    assert lo < 0 < hi and abs((lo + hi) / 2 - 0.01) < 1e-4


def test_a_day_is_over_twenty_minutes_after_its_own_close():
    from datetime import datetime, timezone
    bar = lambda d: {"t": f"2026-12-{d}T05:00:00Z", "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0}
    old, L.A.bars, L.A.trade = (L.A.bars, L.A.trade), lambda syms, *a, **k: {s: [bar(23), bar(24)] for s in syms}, lambda *a, **k: [{"date": "2026-12-24", "open": "09:30", "close": "13:00"}]
    try:
        last = lambda h, m: max(L.daily(["SPY"], date(2026, 12, 23), datetime(2026, 12, 24, h, m, tzinfo=timezone.utc))["SPY"]).day
        assert last(18, 19) == 23 and last(18, 20) == 24          # the session ended at 18:00
    finally:
        L.A.bars, L.A.trade = old


def test_the_followed_ranking_differs_only_by_the_companies_left_out():
    M, days, rng = market()
    order, lists = list(NAMES), {}
    for d in days:
        rng.shuffle(order)
        lists[d] = list(order)
    held = [("small", s, 20.0, M[s][days[0]][3]) for s in NAMES[:3]]
    fills = [("small", days[0], s, q, p, 0.0) for _, s, q, p in held]
    now, bad = datetime(days[-1].year, days[-1].month, days[-1].day, 21, 45, tzinfo=timezone.utc), NAMES[::3]

    def run(marks):
        with record(fills, lists, held) as root, prices(M, now):
            for d, out in marks.items():
                J.write(os.path.join(root, f"{d:%Y-%m}", "quality.jsonl"), json.dumps({"day": d.isoformat(), "quality": {s: 10.0 for s in out}, "out": out}) + "\n")
            return L.stocks(now, 100000.0)["small"]
    same, late, all_ = run({}), run({days[5]: bad}), run({days[1]: bad})
    t = same["tracked"]
    assert t["line"] == t["now"] == same["line"]["test"] and t["only"] == t["instead"] == [] and "out" not in t      # nothing rated yet: the live ranking
    t = late["tracked"]
    assert t["now"] == same["line"]["test"] and t["line"][:5] == t["now"][:5] and t["line"] != t["now"]      # rated from day 5 on, kept until the next rating
    t = all_["tracked"]
    assert not set(t["only"]) & set(bad) and len(t["only"]) == len(t["instead"]) > 0
    assert t["rated"] == days[1].isoformat() and [x[0] for x in t["out"]] == [s for s in lists[days[1]][:30] if s in bad] and {x[3] for x in t["out"] if x[0] in NAMES[:3]} <= {True}
    assert all_["test"] == same["test"] and all_["live"] == same["live"]                          # the comparison of the bot itself does not change
