"""Indicators and the intraday engine: correctness, cost accounting, rule invariants, no look-ahead."""
import copy
from datetime import datetime, time as dtime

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
            assert abs(t["gross"] - t["cost"] - t["pnl"]) < 1e-6, (name, t)
            assert (mv if t["side"] == "long" else -mv) * t["gross"] > -1e-6, (name, t)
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


def test_noise_momentum_trades_breakouts_only_at_checkpoints():
    """NM: enters only at :00/:30 checkpoints when price leaves the noise area, flat by the close, and the noise
    area uses only earlier days (changing the last day's prices does not change its bounds)."""
    rows = intraday_rows("SPY", 60, seed=7, vol=0.0008)
    days = sorted({r["t"][:10] for r in rows})
    last = days[-1]
    # make the final day a strong steady rally from 10:00 ET (15:00 UTC in winter, 14:00 in summer)
    today = [r for r in rows if r["t"][:10] == last]
    p0 = today[0]["o"]
    for k, r in enumerate(today):                                   # +0.04% every 5 minutes, all day
        r["o"], r["c"] = p0 * (1 + 0.0004 * k), p0 * (1 + 0.0004 * (k + 1))
        r["h"], r["l"] = r["c"] * 1.0002, r["o"] * 0.9998
    ser = {"SPY": S.add_indicators(S.to_bars(rows, 5))}
    nm = S.make("nm", ser["SPY"])
    res = S.simulate(ser, nm)
    assert all(t["side"] in ("long", "short") for t in res["trades"])
    for t in res["trades"]:
        t0 = datetime.fromisoformat(t["t0"])
        assert (t0.hour * 60 + t0.minute - 570) % 30 == 0 and t0.time() >= dtime(10, 0)   # fills right after a checkpoint
        assert t["t1"][:10] == t["t0"][:10]                       # never held overnight
    final = [t for t in res["trades"] if t["t0"][:10] == last]
    assert final and final[0]["side"] == "long"
    # no look-ahead: the noise area of the last day comes from earlier days only
    b = [x for x in ser["SPY"] if x["day"].isoformat() == last][20]
    rows2 = copy.deepcopy(rows)
    for r in rows2:
        if r["t"][:10] == last:
            r["c"] *= 1.05
    b2 = [x for x in S.add_indicators(S.to_bars(rows2, 5)) if x["day"].isoformat() == last][20]
    assert b["nz"] == b2["nz"]
    # symbols outside `syms` are never traded
    ser["QQQ"] = ser.pop("SPY")
    assert not S.simulate(ser, S.make("nm", None))["trades"]


def test_resample_to_15_minutes_keeps_ohlcv():
    rows = intraday_rows("AAA", 3, seed=3)
    r15 = S.resample(rows, 15)
    assert len(r15) * 3 == len(rows)
    first3 = rows[:3]
    assert r15[0]["o"] == first3[0]["o"] and r15[0]["c"] == first3[2]["c"]
    assert r15[0]["h"] == max(r["h"] for r in first3) and r15[0]["v"] == sum(r["v"] for r in first3)
    bars = S.to_bars(r15, 15)
    assert bars[0]["dt"].time() == dtime(9, 30) and bars[0]["end"].time() == dtime(9, 45)


def test_meta_label_veto_only_removes_signals():
    try:
        import metalabel as ML
    except Exception:
        return
    try:
        import sklearn  # noqa: F401
    except ImportError:
        return
    ser, spy = _series(60)
    base = S.simulate(ser, S.make("vwt", spy))
    X, y, _ = ML.trade_rows(base, ser, spy, 0)
    assert len(X) == len(base["trades"]) and all(len(x) == len(ML.FEATURES) + 1 for x in X)
    model = ML.fit(X, y)
    v = ML.Vetoed(S.make("vwt", spy), model, 0.99, 0)
    res = S.simulate(ser, v)
    assert len(res["trades"]) <= len(base["trades"]) and v.vetoed > 0
    assert ML.auc([1, 0, 1, 0], [0.9, 0.1, 0.8, 0.3]) == 1.0
