"""live.py: loops through the session on a fake clock, publishes every DATA_EVERY, hands over at its budget."""
import os
from datetime import datetime, timedelta, timezone

from helpers import S  # noqa: F401  (puts the repo on sys.path)
import live as L


def _fake(start, open_at, close_at):
    t = {"now": start}
    calls, dispatched = [], []

    def clock():
        n = t["now"]
        is_open = open_at <= n < close_at
        nxt_open = open_at if n < open_at else open_at + timedelta(days=1)
        return {"is_open": is_open, "next_open": nxt_open.isoformat(), "next_close": close_at.isoformat()}

    def run(script, *args, timeout=None, env=None):
        calls.append((t["now"], script))
        t["now"] += timedelta(seconds=10)       # each step takes a little time
        return True

    def sleep(sec):
        t["now"] += timedelta(seconds=sec)

    L.now_utc, L.clock, L.run, L.sleep = (lambda: t["now"]), clock, run, sleep
    L.dispatch_next = lambda: dispatched.append(t["now"])
    return calls, dispatched


def _day():
    d = datetime(2026, 12, 21, tzinfo=timezone.utc)
    return d + timedelta(hours=14, minutes=30), d + timedelta(hours=21)     # 09:30–16:00 EST


def test_loops_through_the_session_and_takes_a_closing_snapshot():
    os.environ.pop("LIVE_LOOP", None)
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at - timedelta(minutes=60), open_at, close_at)
    L.main(["--budget", "600"])
    bots = [t for t, s in calls if s == "trader.py"]
    data = [t for t, s in calls if s == "fetch_data.py"]
    assert [s for _, s in calls[:4]] == ["crypto_trader.py", "picks.py", "backtest.py", "small_caps.py"]
    in_session = [t for t in bots if open_at <= t < close_at]
    assert len(in_session) > 300                                    # ~ every 60-70 s for 6.5 h
    gaps = [(b - a).total_seconds() for a, b in zip(in_session, in_session[1:])]
    assert max(gaps) <= 90
    pubs = [t for t in data if open_at <= t < close_at]
    assert 150 <= len(pubs) <= 200                                  # ~ every 2 minutes
    assert max(t for t, _ in calls) >= close_at                     # closing snapshot after the bell
    assert len(dispatched) == 1 and dispatched[0] >= close_at      # then hands over to the overnight chain


def test_hands_over_to_a_new_run_at_its_budget():
    os.environ.pop("LIVE_LOOP", None)
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at + timedelta(minutes=5), open_at, close_at)
    L.main(["--budget", "120"])
    assert len(dispatched) == 1
    assert max(t for t, _ in calls) <= open_at + timedelta(minutes=127)


def test_outside_the_session_runs_one_cycle():
    os.environ["LIVE_CHAIN"] = "off"
    open_at, close_at = _day()
    calls, dispatched = _fake(close_at + timedelta(hours=1, minutes=37), open_at, close_at)
    L.main([])
    assert [s for _, s in calls] == ["crypto_trader.py", "picks.py", "backtest.py", "small_caps.py", "crypto_trader.py", "trader.py", "small_swing.py", "trader.py",
                                     "swing_trader.py", "options_trader.py", "fetch_data.py"]
    os.environ["LIVE_LOOP"] = "off"
    calls, _ = _fake(open_at + timedelta(minutes=5), open_at, close_at)
    L.main([])
    assert len([s for _, s in calls if s == "trader.py"]) == 2         # main + small-company 5-minute bot
    os.environ.pop("LIVE_LOOP", None)
    os.environ.pop("LIVE_CHAIN", None)


def test_evening_run_chains_overnight_without_cron():
    """After the close: one snapshot, sleep to the budget, hand over to the next run; no trading cycles."""
    for k in ("LIVE_LOOP", "LIVE_CHAIN"):
        os.environ.pop(k, None)
    open_at, close_at = _day()
    tomorrow = open_at + timedelta(days=1)
    calls, dispatched = _fake(close_at + timedelta(hours=1), tomorrow, tomorrow + timedelta(hours=6, minutes=30))
    L.main(["--budget", "330"])
    names = [s for _, s in calls]
    assert names.count("swing_trader.py") == 1 and names.count("small_swing.py") == 1 and len(dispatched) == 1   # stock bots rest
    crypto = [t for t, s in calls if s == "crypto_trader.py"]
    assert len(crypto) > 200 and max((b - a).total_seconds() for a, b in zip(crypto, crypto[1:])) <= 120        # crypto does not
    assert 25 <= names.count("fetch_data.py") <= 36                                                          # page every ~10 minutes
    assert dispatched[0] >= close_at + timedelta(hours=1, minutes=320)


def test_run_started_before_dawn_waits_then_trades_the_session():
    for k in ("LIVE_LOOP", "LIVE_CHAIN"):
        os.environ.pop(k, None)
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at - timedelta(hours=4), open_at, close_at)
    L.main(["--budget", "330"])
    bots = [t for t, s in calls if s == "swing_trader.py"]
    assert bots[0] < open_at - timedelta(hours=3)                        # the snapshot right away
    assert bots[1] >= open_at - timedelta(minutes=L.PRE_OPEN_MIN)         # then nothing until pre-open
    assert len([t for t in bots if open_at <= t]) > 70                  # then the session, every ~minute
    assert len(dispatched) == 1                                          # budget ends mid-session: hand over
