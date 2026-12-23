"""Small-company multi-day simulator: next-open fills, stops, costs, delisting."""
from datetime import date, timedelta

import research_smallswing as R


def _mk(closes, d0=date(2024, 1, 1), low=None):
    bars = [{"d": d0 + timedelta(days=i), "o": c, "h": c, "l": (low or {}).get(i, c), "c": c, "v": 1} for i, c in enumerate(closes)]
    return [b["d"] for b in bars], bars, {b["d"]: b for b in bars}


def _tot(r):
    e = 1.0
    for x in r.values():
        e *= 1 + x
    return e - 1


def test_fills_next_open_with_costs_stop_and_delisting():
    spy = _mk([100] * 6)[1]
    sess = [b["d"] for b in spy]
    ranks = {d: ["A"] for d in sess}
    up = {"A": _mk([10, 10, 11, 12, 12, 12])}
    r, tr, _ = R.simulate(ranks, up, spy, sess, n=1, buffer=1, cost=0)
    assert abs(_tot(r) - 0.2) < 1e-9 and tr == []                  # bought at day 1's open (10), not day 0's close
    r, tr, _ = R.simulate(ranks, up, spy, sess, n=1, buffer=1, cost=0.01)
    assert _tot(r) < 0.2
    drop = {"A": _mk([10, 10, 10, 10, 10, 10], low={2: 8})}
    r, tr, _ = R.simulate(ranks, drop, spy, sess, n=1, buffer=1, stop=0.1, cost=0)
    assert len(tr) == 1 and abs(tr[0] + 0.1) < 1e-9                # stopped at -10%, no re-entry while blocked
    gone = {"A": _mk([10, 10, 4])}
    r, tr, _ = R.simulate(ranks, gone, spy, sess, n=1, buffer=1, cost=0)
    assert len(tr) == 1 and abs(tr[0] - (2.8 / 10 - 1)) < 1e-9     # collapsed and stopped trading: extra -30%


def test_gain_curve_adds_open_and_closed_trades_and_ends_at_the_live_value():
    from datetime import datetime, timezone
    import small_swing as SW
    bar = lambda hm, c: {"t": f"2026-12-23T{hm}:00Z", "o": c, "h": c, "l": c, "c": c, "v": 1}
    bars = {"AA": [bar("17:15", 90), bar("17:20", 11), bar("17:25", 12)], "BB": [bar("17:20", 19), bar("17:25", 25), bar("22:00", 99)]}
    old, SW.A.bars = SW.A.bars, lambda syms, tf, start, **k: {s: bars[s] for s in syms}
    try:
        books = [{"positions": [{"sym": "AA", "managed": True, "side": "long", "qty": 10, "entry": 10.0, "upl": 21.0, "t0": "2026-12-23T17:20:30Z"},
                                {"sym": "ZZ", "managed": False, "side": "long", "qty": 1, "entry": 1.0, "upl": 500.0, "t0": None}], "trades": []},
                 {"positions": [], "trades": [{"sym": "BB", "side": "short", "qty": 5, "entry": 20.0, "pnl": 4.0,
                                               "t0": "2026-12-23T17:20:30Z", "t1": "2026-12-23T17:26:00Z"}]}]
        c = SW.gain_curve(books, datetime(2026, 12, 23, 22, 30, tzinfo=timezone.utc))
        assert [y for _, y in c] == [0.0, 15.0, 24.0, 25.0], c      # 10+5 open, 20+4 closed, live 21+4; no after-hours bar
        assert SW.gain_curve([{}, {}], datetime.now(timezone.utc)) == []
    finally:
        SW.A.bars = old
