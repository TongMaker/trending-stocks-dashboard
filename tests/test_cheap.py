"""The cheaper-trading study: its book equals the engine when nothing is changed, and waiting orders are never too kind."""
from datetime import date, timedelta

import research_cheap as C
from helpers import S, intraday_rows


def _data(n=5, days=70):
    ser = {f"S{i}": S.add_indicators(S.to_bars(intraday_rows(f"S{i}", days, seed=i, drift=0.0002 * (i - 2), vol=0.002), 5)) for i in range(n)}
    spy = S.add_indicators(S.to_bars(intraday_rows("SPY", days, seed=99, drift=0.0001), 5))
    return ser, spy, (spy[0]["day"], spy[-1]["day"])


def _run(ser, spy, span, key, tuned, way, half=5.0, log=None):
    allowed = {b["day"]: set(ser) for b in spy}
    m = C.method(key, tuned, spy, allowed, ser)
    months = [(s, k) for s in ser for k in range(1, 13)]
    return C.book(C.clock(ser, span), C.signals(ser, m), m, way, {x: (2 + half) / 1e4 for x in months}, {x: half / 1e4 for x in months}, lambda *a: True, log)


def test_unchanged_orders_give_exactly_the_engine():
    ser, spy, span = _data()
    seen = 0
    for key, tuned in C.CFGS:
        curve, paid, n, _ = _run(ser, spy, span, key, tuned, ("market", None, "method"))
        m = C.method(key, tuned, spy, {b["day"]: set(ser) for b in spy}, ser)
        m.p.costs = S.Costs(slippage_bps=2.0, half_spread_bps=5.0)
        r = S.simulate(ser, m, 100_000.0, days=span)
        eq = [100_000.0] + [x[1] for x in r["curve"]]
        assert [d.isoformat() for d, _ in curve] == [d for d, _ in r["curve"]]
        for (d, x), a, b in zip(curve, eq, eq[1:]):
            assert abs(x - (b / a - 1)) < 1e-10, (key, tuned, d)
        assert n == len(r["trades"]), (key, tuned)
        start = {d: a for (d, _), a in zip(r["curve"], eq)}
        assert abs(sum(paid.values()) - sum(t["cost"] / start[t["t1"][:10]] for t in r["trades"])) < 1e-9, key
        seen += n
    assert seen > 500


def test_waiting_orders_fill_only_when_traded_through():
    ser, spy, span = _data()
    bars = {(s, b["dt"]): b for s, v in ser.items() for b in v}
    for way in (("bid", None, "method"), ("bid-out", None, "once"), ("bid-chase", None, "hold")):
        log = []
        _run(ser, spy, span, "ema", "default", way, log=log)
        near = [o for o in log if o["filled"]]
        assert len(near) > 20
        for o in near:
            long_ = o["side"] == "long"
            b = bars[o["s"], o["at"]]
            if o["passive"]:
                assert o["at"] == o["t"] and ((b["l"] < o["limit"]) if long_ else (b["h"] > o["limit"]))
                assert (o["px"] <= o["limit"] + 1e-9 and o["px"] >= b["l"] * 0.999) if long_ else (o["px"] >= o["limit"] - 1e-9)
            else:
                assert way[0] == "bid-chase" and o["at"] == o["t"] + timedelta(minutes=5)
                was = bars[o["s"], o["t"]]                                    # the five minutes in which nobody traded through it
                assert (was["l"] >= o["limit"]) if long_ else (was["h"] <= o["limit"])
        if way[0] == "bid":
            assert any(not o["filled"] for o in log), "some orders must be missed"
        if way[2] != "method":
            per = {}
            for o in near:
                per[o["s"], o["t"].date()] = per.get((o["s"], o["t"].date()), 0) + 1
            assert max(per.values()) == 1
        if way[2] == "hold":
            assert {o["why"] for o in near} <= {"stop", "eod"}


def test_the_charged_gap_is_not_the_one_that_chose_the_stock():
    C.G.update(usual=8.0, lent={"AAA"}, gaps={("AAA", 2025, 1): [2.0, 9.0], ("BBB", 2025, 1): [None, 4.0]})
    impact, near, ok = C.terms("hold", ("market", 2.5, "method"), ["AAA", "BBB", "CCC"], 2025)
    d = date(2025, 1, 6)
    assert abs(impact["AAA", 1] - 11 / 1e4) < 1e-12 and abs(near["AAA", 1] - 9 / 1e4) < 1e-12
    assert ok("AAA", d, "long") and ok("AAA", d, "short") and not ok("BBB", d, "long") and not ok("CCC", d, "long")
    _, _, free = C.terms("hold", ("market", None, "method"), ["AAA", "BBB"], 2025)
    assert free("BBB", d, "long") and not free("BBB", d, "short"), "no short sale of a stock that nobody lends"
