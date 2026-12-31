"""tracked_qqq.py, the QQQ rule that is only followed: the study's own result, finished sessions only, every session once, and a drawing that explains the orders."""
import contextlib
import io
import json
import os
import tempfile
from datetime import date, datetime

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import journal as J
    import research_math as R
    import test_math as TM
    import tracked_qqq as T
    from common import ET
    from intraday_data import utc

    Z = TM.market(days=70)
    CAL = [(date.fromordinal(int(d)), int(n)) for d, n in zip(Z["days"], Z["bars_of"])]
    BARS = Z["bars"][Z["row_name"] == 1][:, None]                                               # the second fund of the made-up market


@contextlib.contextmanager
def market(now, start, bars=BARS, quote=(1.0, 1.0)):
    """Alpaca's calendar, bars and quotes from the made-up market. -> (folder of the record, questions asked for bars)."""
    def rows(names, frame, a, end=None, feed="iex"):
        assert (names, frame, feed) == (["QQQ"], "5Min", "sip")
        asked.append((a, end))
        r = [{"t": utc(d, 570 + 5 * k), **dict(zip("ohlcv", map(float, x[0, :, k])))} for (d, _), x in zip(CAL, bars) for k in range(78) if np.isfinite(x[0, 3, k])]
        early = [{"t": utc(d, 480), **dict.fromkeys("ohlcv", 9e9)} for d, _ in CAL]                # before the bell: not part of the session
        return {"QQQ": [x for x in early + r if a <= x["t"] <= end]}
    asked, old = [], (T.sessions, T.A.bars, T.N.best, T.now_utc, J.ROOT, T.START)
    with tempfile.TemporaryDirectory() as root:
        try:
            T.sessions, T.A.bars, T.N.best = lambda until, a: [(d, n) for d, n in CAL if a <= d.isoformat() <= until], rows, lambda *a: quote and quote
            T.now_utc, J.ROOT, T.START = lambda: now, root, start
            yield root, asked
        finally:
            T.sessions, T.A.bars, T.N.best, T.now_utc, J.ROOT, T.START = old


def run():
    with contextlib.redirect_stdout(io.StringIO()) as out:
        T.main()
    return out.getvalue()


at = lambda d, h, m: datetime(d.year, d.month, d.day, h, m, tzinfo=ET)


def test_the_same_result_as_the_study():
    if np is None:
        return
    G = R.Group(R.Market(Z), Z, "fund")
    p = R.noise_area(G, 1)[0]
    g, _ = R.fund_result(G, 1, p)
    mine = T.calculate(CAL, BARS)
    assert (mine[1][25:] == p[25:]).all() and np.allclose(mine[2][25:], g[25:]) and (p[25:] != 0).any()
    turn = np.abs(np.diff(np.concatenate([np.zeros((70, 1)), mine[1], np.zeros((70, 1))], 1), axis=1)).sum(1)
    assert np.allclose(mine[3], turn * .7e-4)                                                  # .7 bps for every change of the position
    rec = T.record(CAL, *mine)
    for i in range(25, 70):
        r = rec[CAL[i][0]]
        assert sum(o[1] for o in r["orders"]) == 0 and sum(abs(o[1]) for o in r["orders"]) == turn[i]      # nothing is left at the end of the day
        assert abs(sum(t["gain"] for t in T.trades(r)) - (r["gain"] - r["cost"])) < 4e-4 and len(T.trades(r)) >= bool(turn[i])
    assert abs(rec[CAL[40][0]]["hold"] - (BARS[40, 0, 3, -1] / BARS[39, 0, 3, -1] - 1)) < 1e-6
    short = rec[CAL[12][0]]
    assert short["short_day"] and not short["orders"] and short["gain"] == 0


def test_only_finished_sessions_and_never_the_running_price():
    if np is None:
        return
    full, short = CAL[40][0], CAL[12][0]
    for now, last, end in ((at(full, 16, 19), CAL[39][0], 955), (at(full, 16, 20), full, 955), (at(short, 13, 19), CAL[11][0], 955), (at(short, 13, 20), short, 570 + 5 * 41)):
        with market(now, CAL[0][0]) as (_, asked):
            cal, bars = T.prices(CAL[1][0], now)
            assert cal[-1][0] == last and asked == [(utc(cal[0][0], 570), utc(last, end))]          # the free plan refuses the last 15 minutes
            assert np.array_equal(bars, BARS[1:1 + len(cal)], equal_nan=True)


def test_every_session_is_recorded_once():
    if np is None:
        return
    start, d1, d2 = CAL[50][0], CAL[55][0], CAL[57][0]
    lines = lambda root: [json.loads(x) for p in J.months(T.FILE) for x in open(p)]
    with market(at(start, 17, 0), start) as (root, asked):
        assert " 0 sessions counted" in run() and not lines(root)                              # the evening it is switched on: only the drawing
        x = json.load(open(os.path.join(root, T.OUT)))
        assert (x["days"], x["d"], x["line"], x["trades"], x["last"]["day"]) == (0, [start.isoformat()], [0.0], 0, start.isoformat())
        T.now_utc = lambda: at(d1, 17, 0)
        run()
        first = {r["day"]: r for r in lines(root)}
        assert list(first) == [d.isoformat() for d, _ in CAL[51:56]]                           # the missed evenings come along
        assert run().count("orders") == 0                                                      # nothing twice
        later = BARS * 1.0
        later[:55] *= 2                                                                        # other prices for the past: the record stays as it was
        hole = later.copy()
        hole[57, 0, :, 30] = np.nan
        with market(at(d2, 17, 0), start, hole):
            J.ROOT = root
            assert "77 of 78 bars, not recorded yet" in run()
            assert [r for r in lines(root) if r["day"] in first] == list(first.values()) and len(lines(root)) == 6
        with market(at(CAL[58][0], 17, 0), start, later):
            J.ROOT = root
            run()
            x = json.load(open(os.path.join(root, T.OUT)))
            assert x["days"] == 8 and x["d"][1:] == [d.isoformat() for d, _ in CAL[51:59]]
            worth = np.cumprod([1 + r["gain"] - r["cost"] for r in lines(root)])
            assert np.allclose(np.array(x["line"][1:]) + 1, worth, atol=1e-6) and x["trades"] == sum(len(T.trades(r)) for r in lines(root))


def test_quotes_and_the_worst_fall():
    if np is None:
        return
    old, T.N.best = T.N.best, lambda name, d, minute, sec: {600: (99.99, 100.01), 660: (100.98, 101.0)}.get(minute)
    try:
        r = T.quotes({"day": "2027-01-04", "gain": .02, "cost": .00028, "hold": .01, "orders": [["10:00", 1, 100.0], ["11:00", -2, 101.0], ["15:55", 1, 100.0]]})
    finally:
        T.N.best = old
    assert [o[3] for o in r["orders"]] == [1.0, 1.98, None]                                     # bought at the ask, sold at the bid; no quote: unknown
    assert [(t["side"], t["from"], t["to"], t["gain"]) for t in T.trades(r)] == [(1, "10:00", "11:00", .00986), (-1, "11:00", "15:55", .009761)]
    x = T.page([r, {**r, "day": "2027-01-05", "gain": -.05, "orders": []}, {**r, "day": "2027-01-06", "gain": .01, "orders": []}], {})
    assert abs(x["worst"] - (-.05 - .00028)) < 1e-6 and x["cost"] == {"assumed": .7, "n": 2, "measured": 1.65} and (x["trades"], x["won"], x["days"]) == (2, 2, 3) and "t" not in x


def test_the_drawing_explains_the_orders():
    if np is None:
        return
    for i in range(30, 70):
        cal, bars = CAL[:i + 1], BARS[:i + 1]
        G, p, *_ = T.calculate(cal, bars)
        x = T.drawing(cal, G, p)
        assert x["day"] == cal[i][0].isoformat() and len(x["t"]) == 79 and (x["t"][0], x["t"][-1]) == ("09:30", "16:00") and {len(x[k]) for k in ("price", "top", "low", "average")} == {79}
        done = BARS[i - 1, 0, 3][np.isfinite(BARS[i - 1, 0, 3])][-1], BARS[i, 0, 0, 0]              # last close, today's open: the lines start there
        assert abs(x["top"][0] - max(done)) < .006 and abs(x["low"][0] - min(done)) < .006
        for q, k in enumerate(R.KS[1:], 1):
            v, top, low, mean = (x[n][k] for n in ("price", "top", "low", "average"))
            side = next((s for a, b, s in x["held"] if a <= T.clock(int(k)) < b), 0)
            assert side == p[i, q]
            if min(abs(v - y) for y in (top, low, mean)) > .02:                                 # rounded to cents
                assert side == (v > max(top, mean)) - (v < min(low, mean)), (i, q)
