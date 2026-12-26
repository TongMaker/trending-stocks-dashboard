"""live.py: one loop on a fake clock: bots, page and crypto keep their rhythm in every phase; hands over at its budget."""
import os
import tempfile
from datetime import datetime, timedelta, timezone

import helpers  # noqa: F401  (puts the repo on sys.path)
import live as L


PULLS = []                                                # when the loop fetched the newest data/ folder


def _fake(start, open_at, close_at, step=5):
    t = {"now": start}
    calls, dispatched = [], []

    def clock():
        n = t["now"]
        nxt_open = open_at if n < open_at else open_at + timedelta(days=1)
        return {"is_open": open_at <= n < close_at, "next_open": nxt_open.isoformat(), "next_close": close_at.isoformat()}

    def run(script, *args, timeout=None):
        calls.append((t["now"], script))
        t["now"] += timedelta(seconds=step)       # each step takes a little time
        return True

    def sleep(sec):
        t["now"] += timedelta(seconds=sec)

    def background(name, fn):                     # beside the loop: takes none of its time
        now = t["now"]
        fn()
        t["now"] = now

    L.now_utc, L.clock, L.run, L.sleep, L.background = (lambda: t["now"]), clock, run, sleep, background
    L.dispatch_next, L.fresh_data = lambda: dispatched.append(t["now"]), lambda: PULLS.append(t["now"])
    PULLS.clear()
    L._jobs.clear()
    os.environ.pop("LIVE_LOOP", None)
    return calls, dispatched


def _day():
    d = datetime(2026, 12, 21, tzinfo=timezone.utc)
    return d + timedelta(hours=14, minutes=30), d + timedelta(hours=21)     # 09:30–16:00 EST


def _gap(times):
    return max((b - a).total_seconds() for a, b in zip(times, times[1:]))


def test_session_rhythm_from_pre_open_to_the_closing_snapshot():
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at - timedelta(minutes=60), open_at, close_at)
    L.main(["--budget", "600"])
    at = lambda s, a, b: [t for t, x in calls if x == s and a <= t < b]
    assert [s for _, s in calls[:4]] == ["crypto_trader.py", "picks.py", "small_caps.py", "backtest.py"]
    pre = at("swing_trader.py", open_at - timedelta(minutes=60), open_at)
    assert 11 <= len(pre) <= 14                                           # every 5 minutes: orders for the open
    bots = at("options_trader.py", open_at, close_at)
    assert len(bots) > 350 and _gap(bots) <= 90
    assert 180 <= len(at("fetch_data.py", open_at, close_at)) <= 200      # page every 2 minutes
    after = at("options_trader.py", close_at, close_at + timedelta(hours=9))
    assert len(after) == 1 and after[0] <= close_at + timedelta(seconds=90)      # one closing round, then the stock bots rest
    crypto = [t for t, x in calls if x == "crypto_trader.py"]
    assert _gap(crypto) <= 90                                             # crypto: every minute in every phase
    assert len(dispatched) == 1 and dispatched[0] >= open_at + timedelta(minutes=535)


def test_hands_over_to_a_new_run_at_its_budget():
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at + timedelta(minutes=5), open_at, close_at)
    L.main(["--budget", "120"])
    assert len(dispatched) == 1 and max(t for t, _ in calls) <= open_at + timedelta(minutes=127)


def test_loop_off_runs_one_round():
    open_at, close_at = _day()
    calls, dispatched = _fake(close_at + timedelta(hours=1, minutes=37), open_at, close_at)
    os.environ["LIVE_LOOP"] = "off"
    try:
        L.main([])
    finally:
        os.environ.pop("LIVE_LOOP")
    assert [s for _, s in calls] == ["crypto_trader.py", "picks.py", "small_caps.py", "backtest.py", "trader.py", "small_swing.py", "trader.py",
                                     "swing_trader.py", "options_trader.py", "account.py", "fetch_data.py"] and not dispatched


def test_overnight_only_crypto_trades_and_the_page_stays_fresh():
    open_at, close_at = _day()
    tomorrow = open_at + timedelta(days=1)
    calls, dispatched = _fake(close_at + timedelta(hours=1), tomorrow, tomorrow + timedelta(hours=6, minutes=30))
    L.main(["--budget", "330"])
    names = [s for _, s in calls]
    assert names.count("swing_trader.py") == 1 and names.count("small_swing.py") == 1 and len(dispatched) == 1   # stock bots rest
    crypto = [t for t, s in calls if s == "crypto_trader.py"]
    assert len(crypto) > 300 and _gap(crypto) <= 90
    assert 30 <= names.count("fetch_data.py") <= 36                                                          # page every ~10 minutes


def test_run_started_before_dawn_prepares_the_lists_again_before_the_open():
    open_at, close_at = _day()
    calls, dispatched = _fake(open_at - timedelta(hours=4), open_at, close_at)
    L.main(["--budget", "330"])
    picks = [t for t, s in calls if s == "picks.py"]
    assert len(picks) == 2 and abs((open_at - picks[1]).total_seconds() / 60 - L.PRE_OPEN_MIN) <= 2
    bots = [t for t, s in calls if s == "swing_trader.py"]
    assert bots[0] < open_at - timedelta(hours=3) and bots[1] >= open_at - timedelta(minutes=L.PRE_OPEN_MIN)
    assert len([t for t in bots if open_at <= t]) > 80 and len(dispatched) == 1


def test_a_missing_clock_answer_keeps_the_session_going_and_a_slow_page_is_not_started_twice():
    open_at, close_at = _day()
    calls, _ = _fake(open_at + timedelta(minutes=5), open_at, close_at)
    real, n = L.clock, []

    def flaky():
        n.append(1)
        return None if len(n) % 3 == 0 else real()
    L.clock = flaky
    keep, L.busy = L.busy, lambda name: name == "page" and len(n) % 2 == 0
    try:
        L.main(["--budget", "60"])
    finally:
        L.busy = keep
    assert _gap([t for t, s in calls if s == "options_trader.py"]) <= 90
    assert 10 <= sum(s == "fetch_data.py" for _, s in calls) <= 31


def test_never_hands_over_around_a_bell():
    open_at, close_at = _day()
    m = lambda n: timedelta(minutes=n)
    for bell in (open_at, close_at):
        for spare, early in ((-10, True), (4, True), (15, False)):       # minutes from the bell to the deadline
            calls, dispatched = _fake(bell - m(200), open_at, close_at)
            L.main(["--budget", str(200 + spare)])
            left = (bell - dispatched[0]).total_seconds() / 60
            assert (17 <= left <= 20) if early else abs(left + spare) <= 2, (bell, spare, left)


def test_bots_run_again_when_the_days_list_comes_in():
    os.chdir(tempfile.mkdtemp())
    os.mkdir("run")
    open_at, close_at = _day()
    calls, _ = _fake(open_at - timedelta(hours=5), open_at, close_at)
    plain = L.run

    def run(script, *args, **kw):
        if script == "small_caps.py":                                     # written while the first round is running
            with open("run/small_caps.json", "w") as f:
                f.write("{}")
        return plain(script, *args, **kw)
    L.run = run
    L.main(["--budget", "30"])
    rounds = [t for t, x in calls if x == "small_swing.py"]
    assert len(rounds) == 1                                               # the list was there before the first round
    os.remove("run/small_caps.json")
    calls, _ = _fake(open_at - timedelta(hours=5), open_at, close_at)
    plain2, seen = L.run, []

    def late(script, *args, **kw):
        if script == "small_swing.py" and not seen:                       # the list arrives after the bots looked for it
            seen.append(1)
            with open("run/small_caps.json", "w") as f:
                f.write("{}")
        return plain2(script, *args, **kw)
    L.run = late
    L.main(["--budget", "30"])
    rounds = [t for t, x in calls if x == "small_swing.py"]
    assert len(rounds) == 2 and (rounds[1] - rounds[0]).total_seconds() <= 90, rounds


def test_the_evening_record_reaches_the_page_without_a_restart():
    open_at, close_at = _day()
    calls, _ = _fake(close_at - timedelta(minutes=30), open_at, close_at)
    L.main(["--budget", "180"])
    pages = [t for t, s in calls if s == "fetch_data.py"]
    night = [t for t in PULLS if t >= close_at]
    assert len([t for t in PULLS if t < close_at]) == 1, "while the market is open only the start fetches it"
    assert len(night) >= 10 and _gap(night) <= L.NIGHT_DATA + 60 and all(any(p == t for p in pages) for t in night)


def test_a_list_that_arrives_between_two_looks_is_not_missed():
    os.chdir(tempfile.mkdtemp())
    open_at, close_at = _day()
    calls, _ = _fake(open_at - timedelta(hours=5), open_at, close_at)
    looks, real = [], L.arrived

    def look():
        looks.append(1)
        return (len(looks) > 1, False)                                    # comes in right after the first look
    L.arrived = look
    try:
        L.main(["--budget", "12"])
    finally:
        L.arrived = real
    assert len([x for _, x in calls if x == "small_swing.py"]) == 2 and len(looks) <= 13, (len(looks), calls)


def test_a_failed_scan_of_small_companies_is_repeated():
    open_at, close_at = _day()
    calls, _ = _fake(open_at - timedelta(minutes=30), open_at, close_at)
    run, tries = L.run, []

    def flaky(script, *args, timeout=None):
        ok = run(script, *args, timeout=timeout)
        if script == "small_caps.py":
            tries.append(len(tries))
            return len(tries) > 2                 # refused twice, then complete
        return ok
    L.run = flaky
    L.main(["--budget", "10"])
    assert [s for _, s in calls if s in ("small_caps.py", "backtest.py")] == ["small_caps.py", "backtest.py", "small_caps.py", "small_caps.py"]


def test_headlines_are_read_only_while_the_five_minute_bots_may_trade():
    open_at, close_at = _day()
    for switch, want in (("", False), ("off", False), ("on", True)):
        os.environ["INTRADAY_LIVE"] = switch
        try:
            calls, _ = _fake(open_at - timedelta(minutes=120), open_at, close_at)
            L.main(["--budget", "600"])
        finally:
            os.environ.pop("INTRADAY_LIVE")
        news = [t for t, x in calls if x == "news.py"]
        assert bool(news) == want
        if want:
            assert open_at - timedelta(minutes=92) <= news[0] <= open_at - timedelta(minutes=85) and news[-1] <= close_at and _gap(news) <= 90
