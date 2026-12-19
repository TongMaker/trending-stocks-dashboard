"""Daily swing engine: cost accounting (incl. shorts and borrow), shorts, calendar-driven methods."""
from datetime import date

import swing as W
from helpers import S, daily_rows, sessions

CAL = sessions(date(2025, 1, 2), date(2026, 12, 18))


def _series():
    ser = {s: W.add_daily_indicators(W.daily_bars(daily_rows(s, CAL, seed=i, drift=0.0004 * ((i % 5) - 2))))
           for i, s in enumerate(W.UNIVERSE)}
    W.add_ranks(ser)
    return ser


def test_all_methods_account_costs():
    ser = _series()
    days = (CAL[-252], CAL[-1])
    for key in W.SWING:
        for cfg in ({}, {"shorts": True}) if key in ("trend", "pullback") else ({},):
            res = W.simulate(ser, W.SWING[key](**cfg), days=days)
            tr, tot = res["trades"], res["costs"]["impact"] + res["costs"]["fees"]
            assert abs(sum(t["cost"] for t in tr) - tot) < 1e-6 * max(1, tot), (key, cfg)
            assert abs(res["capital"] + sum(t["pnl"] for t in tr) - res["curve"][-1][1]) < 0.01, (key, cfg)
            assert all(t["t0"] >= days[0].isoformat() for t in tr)


def test_short_trend_profits_on_a_falling_stock():
    rows, p = [], 100.0
    for d in CAL[:400]:
        o, p = p, p * 0.997
        rows.append({"t": f"{d}T05:00:00Z", "o": o, "h": o * 1.001, "l": p * 0.999, "c": p, "v": 1})
    ser = {"SPY": _series()["SPY"], "XLE": W.add_daily_indicators(W.daily_bars(rows))}

    class OnlyXLE(W.Trend):
        def universe(self):
            return ["XLE"]
    res = W.simulate(ser, OnlyXLE(shorts=True), days=(ser["XLE"][250]["d"], ser["XLE"][-1]["d"]))
    assert res["trades"] and all(t["side"] == "short" for t in res["trades"])
    assert sum(t["pnl"] for t in res["trades"]) > 0


def test_turn_of_month_buys_last_day_and_sells_day_four():
    ser = _series()
    res = W.simulate(ser, W.TurnOfMonth(), days=(CAL[-252], CAL[-1]))
    by = {b["d"].isoformat(): b for b in ser["SPY"]}
    assert len(res["trades"]) >= 10
    for t in res["trades"]:
        assert by[t["t0"]]["tdm_end"] == -1, t
        assert by[t["t1"]]["tdm"] == 4 or t["reason"] == "end of test", t


def test_rotation_holds_at_most_top_k():
    ser = _series()
    res = W.simulate(ser, W.Rotation(top=3), days=(CAL[-252], CAL[-1]))
    ev = sorted([(t["t0"], 1) for t in res["trades"]] + [(t["t1"], -1) for t in res["trades"]], key=lambda x: (x[0], x[1]))
    cur = mx = 0
    for _, d in ev:
        cur += d
        mx = max(mx, cur)
    assert 0 < mx <= 3 and {t["sym"] for t in res["trades"]} <= set(W.ROTATION)


def test_picks_momentum_holds_top_of_the_list():
    import picks as PK
    cal = CAL
    ser = {s: W.add_daily_indicators(W.daily_bars(daily_rows(s, cal, seed=i, drift=0.0008 * ((i % 9) - 4) / 4)))
           for i, s in enumerate(PK.UNIVERSE + ["SPY"])}
    PK.annotate_ranks(ser, "swing")
    res = W.simulate(ser, W.PicksMomentum(), days=(cal[-252], cal[-1]))
    tr = res["trades"]
    assert tr and {t["sym"] for t in tr} <= set(PK.UNIVERSE)
    tot = res["costs"]["impact"] + res["costs"]["fees"]
    assert abs(sum(t["cost"] for t in tr) - tot) < 1e-6 * max(1, tot)
    by = {(b["d"].isoformat(), s): b for s in PK.UNIVERSE for b in ser[s]}
    prev = {d.isoformat(): p.isoformat() for p, d in zip(cal, cal[1:])}
    for t in tr:
        if t["reason"] == "end of test":
            continue
        assert by[(prev[t["t0"]], t["sym"])]["prank_swing"] <= 10, t   # bought after ranking in the top 10
