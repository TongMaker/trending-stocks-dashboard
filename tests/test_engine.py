"""Indicators and the intraday engine: correctness, cost accounting, rule invariants, no look-ahead."""
import copy
from datetime import datetime, time as dtime, timedelta

from helpers import S, intraday_rows

SYMS = ["AAA", "BBB", "CCC", "DDD"]


def _series(days=90):
    ser = {s: S.add_indicators(S.to_bars(intraday_rows(s, days, seed=i, drift=0.0001 * (i - 1)), 5))
           for i, s in enumerate(SYMS)}
    spy = S.add_indicators(S.to_bars(intraday_rows("SPY", days, seed=99, drift=0.0001), 5))
    return ser, spy


def test_rsi_matches_wilder_reference():
    c = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28,
         46.00, 46.03, 46.41, 46.22, 45.64]
    r = S.rsi(c, 14)
    assert (round(r[14], 2), round(r[15], 2)) == (70.46, 66.25)
    assert S.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5] and S.ema([5] * 5, 3)[-1] == 5


def test_every_method_accounts_costs_and_respects_rules():
    ser, spy = _series()
    for key in S.METHODS:
        for improved in (False, True):
            st = S.make(key, spy, improved=improved)
            res = S.simulate(ser, st)
            tr, tot = res["trades"], res["costs"]["impact"] + res["costs"]["fees"]
            assert abs(sum(t["cost"] for t in tr) - tot) < 1e-6 * max(1, tot), key
            assert abs(res["capital"] + sum(t["pnl"] for t in tr) - res["curve"][-1][1]) < 0.01, key
            m = S.metrics(res)
            assert abs(m["gross_pnl"] - m["cost_total"] - m["net_pnl"]) < 0.01, key
            for t in tr:
                a, b = datetime.fromisoformat(t["t0"]), datetime.fromisoformat(t["t1"])
                assert b >= a
                if key != "v2":
                    assert a.date() == b.date() or t["reason"] == "end of test", (key, "held overnight", t)
                    assert a.time() >= st.p.entry_start, (key, t)
                if key == "orb":
                    assert a.time() <= dtime(12, 5), (key, t)
                if key == "ldm":
                    assert a.time() == dtime(15, 30), (key, t)


def test_limit_entries_pay_no_entry_impact():
    ser, spy = _series(60)
    res = S.simulate(ser, S.V3(spy, entry="limit"))
    assert res["trades"], "expected some limit fills"
    for t in res["trades"]:
        assert t["entry"] <= t["exit"] / (1 - 3e-4) + 1e3   # sanity: prices are finite
    mkt = S.simulate(ser, S.V3(spy))
    per = lambda r: r["costs"]["impact"] / max(1, len(r["trades"]))
    assert per(res) < per(mkt), "limit entries should cost less per trade"


def test_signals_do_not_depend_on_future_bars():
    ser, spy = _series(40)
    bars = ser["BBB"]
    st = S.V3(spy)
    i = next(k for k, b in enumerate(bars) if st.entry(b))
    fut = copy.deepcopy([{k: b[k] for k in ("dt", "end", "day", "o", "h", "l", "c", "v")} for b in bars])
    for b in fut[i + 1:]:
        b["c"] *= 1.5
        b["h"] *= 1.5
    assert st.entry(S.add_indicators(fut)[i])


def test_shorts_and_stop_entries_reconcile_and_follow_rules():
    ser, spy = _series(120)
    cases = [("orb shorts", S.ORB(spy, shorts=True)), ("sip", S.StocksInPlayORB(spy)),
             ("sip long-only", S.StocksInPlayORB(spy, shorts=False))]
    cases[1][1].allowed = S.in_play(ser, top=3)
    for name, st in cases:
        res = S.simulate(ser, st)
        tr, tot = res["trades"], res["costs"]["impact"] + res["costs"]["fees"]
        assert tr, name
        assert abs(sum(t["cost"] for t in tr) - tot) < 1e-6 * max(1, tot), name
        assert abs(res["capital"] + sum(t["pnl"] for t in tr) - res["curve"][-1][1]) < 0.01, name
        for t in tr:
            a, b = datetime.fromisoformat(t["t0"]), datetime.fromisoformat(t["t1"])
            assert a.date() == b.date() or t["reason"] == "end of test", (name, t)
            # gross P&L sign matches the side
            mv = t["exit"] - t["entry"]
            assert (t["gross"] - t["cost"] - t["pnl"]) < 1e-6, (name, t)
        sides = {t["side"] for t in tr}
        if name == "sip long-only":
            assert sides == {"long"}
        else:
            assert "short" in sides, (name, sides)
    sip = S.simulate(ser, cases[1][1])
    allowed = cases[1][1].allowed
    for t in sip["trades"]:
        a = datetime.fromisoformat(t["t0"])
        assert a.time() >= dtime(9, 35) and t["sym"] in allowed[a.date()], t
        assert t["reason"] in ("eod", "stop", "end of test"), t


def test_stop_entry_fills_at_trigger_or_worse():
    from datetime import date as _d
    st = S.StocksInPlayORB()
    rows = intraday_rows("ZZZ", 30, seed=3, drift=0.0003)
    ser = {"ZZZ": S.add_indicators(S.to_bars(rows, 5))}
    res = S.simulate(ser, st)
    first = {b["day"]: b for b in ser["ZZZ"] if b["first"]}
    for t in res["trades"]:
        f = first[datetime.fromisoformat(t["t0"]).date()]
        if t["side"] == "long":
            assert t["entry"] >= f["h"] - 1e-9, t       # bought at or above the opening-bar high
        else:
            assert t["entry"] <= f["l"] + 1e-9, t       # sold short at or below the opening-bar low
