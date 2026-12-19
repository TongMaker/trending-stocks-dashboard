"""Top picks: no look-ahead, ranking, cost accounting, and the per-day symbol filters in both engines."""
import copy
from datetime import date, datetime

import picks as P
import swing as W
from helpers import S, daily_rows, intraday_rows, sessions

CAL = sessions(date(2025, 1, 2), date(2026, 12, 18))
SYMS = P.UNIVERSE[:15]


def _series():
    ser = {s: W.add_daily_indicators(W.daily_bars(daily_rows(s, CAL, seed=i, drift=0.0006 * ((i % 7) - 3) / 3)))
           for i, s in enumerate(SYMS + ["SPY"])}
    return ser


def test_rank_uses_only_past_data():
    ser = _series()
    d = CAL[-60]
    base = P.rank(P.prepare(ser, SYMS), d, "swing")
    fut = copy.deepcopy(ser)
    for s in SYMS:
        for b in fut[s]:
            if b["d"] > d:
                b["c"] *= 3 if s == "AAPL" else 0.3
    after = P.rank(P.prepare(fut, SYMS), d, "swing")
    assert [r["sym"] for r in base] == [r["sym"] for r in after]
    assert all(a["score"] >= b["score"] for a, b in zip(base, base[1:]))
    assert {r["sym"] for r in base} <= set(SYMS) and base[0]["rank"] == 1


def test_every_period_ranks_and_evaluates_with_reconciled_costs():
    ser = _series()
    prep = P.prepare(ser, SYMS)
    span = (CAL[-252], CAL[-1])
    for period in P.PERIODS:
        assert len(P.rank(prep, CAL[-2], period)) >= 10, period
        res = P.evaluate(ser, prep, period, span, top=5)
        tr, tot = res["trades"], res["costs"]["impact"] + res["costs"]["fees"]
        assert tr and abs(sum(t["cost"] for t in tr) - tot) < 1e-6 * max(1, tot), period
        assert abs(res["capital"] + sum(t["pnl"] for t in tr) - res["curve"][-1][1]) < 0.01, period
        h = res["hits"]
        assert 0 < h["n"] and 0 <= h["beat"] <= h["n"], period
    ew = P.equal_weight(ser, prep, span)
    assert abs(ew["capital"] + sum(t["pnl"] for t in ew["trades"]) - ew["curve"][-1][1]) < 0.01


def test_allowed_sets_come_from_the_previous_session():
    ser = _series()
    prep = P.prepare(ser, SYMS)
    days = CAL[-30:]
    allowed = P.allowed_by_day(prep, days, "day", top=5)
    for prev, d in zip(days, days[1:]):
        assert allowed[d] == {r["sym"] for r in P.rank(prep, prev, "day")[:5]}


def test_engines_respect_allowed_symbols():
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.00015) for i, s in enumerate(["AAA", "BBB", "CCC"])}
    ser = {s: S.add_indicators(S.to_bars(r, 5)) for s, r in raw.items()}
    spy = S.add_indicators(S.to_bars(intraday_rows("SPY", 40, seed=99, drift=0.0001), 5))
    st = S.V3(spy)
    st.allowed = {b["day"]: {"BBB"} for b in ser["AAA"]}
    res = S.simulate(ser, st)
    assert res["trades"] and {t["sym"] for t in res["trades"]} == {"BBB"}
    dser = _series()
    W.add_ranks(dser)
    pb = W.Pullback()
    pb.picks = {d: {"AAPL", "MSFT"} for d in CAL}
    r2 = W.simulate(dser, pb, days=(CAL[-252], CAL[-1]))
    assert {t["sym"] for t in r2["trades"]} <= {"AAPL", "MSFT"}
