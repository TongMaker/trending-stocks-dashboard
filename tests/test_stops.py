"""Stop research: moving stops never use the bar they are checked on, and never loosen."""
from datetime import date, timedelta

import research_smallswing as R
import research_stops as X


def test_trailing_line_follows_closes_up_and_fills_gaps_at_the_open():
    days = [R.FIRST + timedelta(days=i) for i in range(8)]
    mk = lambda d, o, h, l, c: {"d": d, "o": o, "h": h, "l": l, "c": c, "v": 1}
    # bought at 100 on day 1, closes 110, 130, then dips to 118 intraday (stop 130*.9 = 117 holds), then gaps to 105
    path = [(100, 100, 100, 100), (100, 111, 99, 110), (110, 200, 108, 130), (129, 130, 118, 125), (105, 106, 100, 101),
            (100, 100, 100, 100), (100, 100, 100, 100), (100, 100, 100, 100)]
    bars = [mk(d, *p) for d, p in zip(days, path)]
    px = {"AA": (days, bars, {b["d"]: b for b in bars})}
    spy = [mk(d, 1, 1, 1, 1) for d in days]
    log = []
    line = X.small_policies(X.atr_table(px))["trail 10%"]
    R.simulate({d: ["AA"] for d in days}, px, spy, days, buffer=30, line=line, log=log, cost=0.0)
    assert log[0][:2] == ("AA", days[4])                       # the 200 high of day 2 did not move the stop: closes only
    q = 0.1 / 100
    assert abs(log[0][2] - q * (105 - 100)) < 1e-9             # filled at the gap open, not at 117


def test_intraday_stop_moves_only_in_the_trade_direction():
    class M:
        def levels_side(self, e, b, side): return (e - 2, e + 50) if side == "long" else (e + 2, e - 50)
        def exit_signal(self, b, pos): return None
        def size(self, eq, cash, e, stop): return round(100 / abs(e - stop))
    m = X.with_stop(M(), width=2.0, trail=1.0)
    stop, target = m.levels_side(100, {}, "short")
    assert (stop, target) == (104, 50) and m.size(0, 0, 100, stop) == 50      # wider stop, same size as the method's
    pos = {"side": "short", "entry": 100, "stop": stop}
    m.exit_signal({"h": 101, "l": 97}, pos)
    assert pos["stop"] == 101
    m.exit_signal({"h": 103, "l": 99}, pos)
    assert pos["stop"] == 101
    be = X.with_stop(M(), be=1.0)
    pos = {"side": "long", "entry": 100, "stop": 98}
    be.exit_signal({"h": 101.9, "l": 99}, pos)
    assert pos["stop"] == 98
    be.exit_signal({"h": 102, "l": 99}, pos)
    assert pos["stop"] == 100
