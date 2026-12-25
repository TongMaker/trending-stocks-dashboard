"""Earnings research: one reaction session per quarter, trade rules, costs, portfolio summary."""
from datetime import date, datetime, timedelta

from helpers import S, sessions  # noqa: F401  (puts the repo on sys.path)
import earnings as E

CAL = sessions(date(2025, 9, 1), date(2026, 3, 31))


def _daily(spike_day, spike_v=5e6):
    bars = []
    for i, d in enumerate(CAL):
        v = spike_v if d == spike_day else 1e6 + 1e4 * (i % 7)
        o = 101.0 if d == spike_day else 100.0
        bars.append({"d": d, "o": o, "h": o + 1, "l": o - 1, "c": 100.0, "v": v, "i": i})
    return bars


def test_one_reaction_session_per_quarter_from_relative_volume():
    spike = date(2026, 1, 28)
    daily = {"AAA": _daily(spike)}
    ev = E.find_events(daily, {"AAA": [(date(2025, 12, 31), 1, 4.2)]}, date(2026, 1, 1), date(2026, 3, 31))
    assert len(ev) == 1 and ev[0]["d"] == spike and ev[0]["sur"] == 1
    assert abs(ev[0]["gap"] - 0.01) < 1e-9 and ev[0]["rvol"] > 4


def _bars5(d, path):
    t = datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET)
    out = []
    for k, (o, h, l, c) in enumerate(path):
        out.append({"dt": t + timedelta(minutes=5 * k), "end": t + timedelta(minutes=5 * (k + 1)), "day": d,
                    "o": o, "h": h, "l": l, "c": c, "v": 1})
    return out


def test_gap_and_go_stop_and_close_with_costs():
    d = date(2026, 1, 28)
    up = [(103, 104, 102.5, 103.8)] + [(103.8 + 0.1 * k, 104 + 0.1 * k, 103.6 + 0.1 * k, 103.9 + 0.1 * k) for k in range(77)]
    e = {"gap": 0.03, "sur": 1}
    out = E.intraday_trades(e, _bars5(d, up), 0.02)
    g, n = out["gap_go"]
    assert abs(g - (up[-1][3] / up[1][0] - 1)) < 1e-12 and abs(n - (g - 2 * E.COST)) < 1e-12
    assert out["gap_go_sur"] == out["gap_go"] and "fade" not in out
    down = [(103, 104, 102.5, 103.8), (103.8, 103.9, 101.0, 101.5)] + [(101.5, 101.6, 101.4, 101.5)] * 76
    g, _ = E.intraday_trades(e, _bars5(d, down), 0.02)["gap_go"]
    assert abs(g - (102.5 / 103.8 - 1)) < 1e-12                        # stopped at the first candle's low
    assert "gap_go" not in E.intraday_trades({"gap": 0.01, "sur": 1}, _bars5(d, up), 0.02)


def test_drift_uses_surprise_direction_and_summary():
    bars = [{"d": d, "c": 100.0 + i, "i": i} for i, d in enumerate(CAL[:30])]
    e = {"i": 10, "sur": -1, "gap": 0.02}
    g, n = E.drift_trades(e, bars)["drift_3"]
    assert abs(g - -(113 / 110 - 1)) < 1e-12                           # short on a miss, even though it gapped up
    m = E.summarize([(CAL[1], 0.01), (CAL[2], -0.005)], CAL[:5])
    assert m["trades"] == 2 and abs(m["mean_bps"] - 25) < 1e-9 and m["win_rate"] == 0.5


def test_news_release_time_sets_the_reaction_session():
    import alpaca_api as A
    bars = [{"d": d, "o": 100.0, "h": 101, "l": 99, "c": 100.0, "v": 1e6, "i": i} for i, d in enumerate(CAL)]
    saved = A.news
    try:
        A.news = lambda syms, a, b, **kw: [
            {"headline": "Analyst upgrades AAA ahead of earnings", "created_at": "2026-01-27T13:00:00Z", "symbols": ["AAA"]},
            {"headline": "AAA Q4 2025 Adj. EPS $1.20 Beats $1.10 Estimate", "created_at": "2026-01-27T21:05:00Z",
             "symbols": ["AAA"]}]
        i, b, h = E.news_session("AAA", date(2026, 1, 28), bars)
        assert b["d"] == date(2026, 1, 28) and "Beats" in h        # after the close -> next session
        A.news = lambda syms, a, b, **kw: [
            {"headline": "AAA Reports Q4 Results", "created_at": "2026-01-28T11:30:00Z", "symbols": ["AAA"]}]
        assert E.news_session("AAA", date(2026, 1, 28), bars)[1]["d"] == date(2026, 1, 28)   # 6:30 ET: same day
        A.news = lambda syms, a, b, **kw: [
            {"headline": "AAA Q4 EPS $1.20 Beats", "created_at": "2026-01-28T15:00:00Z", "symbols": ["AAA"]}]
        assert E.news_session("AAA", date(2026, 1, 28), bars) is None                       # 10:00 ET: no gap setup
    finally:
        A.news = saved
    assert not E.EARN_RE.search("Apple unveils new iPhone") and E.EARN_RE.search("NVIDIA Q3 Revenue $57B Beats")


def test_edgar_release_time_sets_the_session():
    bars = [{"d": d, "o": 100.0, "c": 100.0, "v": 1.0, "i": i} for i, d in enumerate(CAL)]
    lo, hi = date(2026, 1, 7), date(2026, 3, 21)
    amc = datetime(2026, 1, 29, 16, 31, tzinfo=S.ET)
    assert E.edgar_session([amc], bars, lo, hi)[1]["d"] == date(2026, 1, 30)
    bmo = datetime(2026, 1, 29, 7, 0, tzinfo=S.ET)
    assert E.edgar_session([bmo], bars, lo, hi)[1]["d"] == date(2026, 1, 29)
    fri = datetime(2026, 1, 30, 17, 0, tzinfo=S.ET)                     # Friday evening -> Monday
    assert E.edgar_session([fri], bars, lo, hi)[1]["d"] == date(2026, 2, 2)
    assert E.edgar_session([datetime(2026, 1, 29, 11, 0, tzinfo=S.ET)], bars, lo, hi) is None
    assert E.edgar_session([datetime(2025, 12, 1, 7, 0, tzinfo=S.ET)], bars, lo, hi) is None


def test_edgar_times_are_utc():
    """7:00 in New York is 12:00Z in winter and 11:00Z in summer; other filings are left out."""
    from unittest import mock
    f = {"form": ["8-K", "8-K", "8-K", "10-Q"], "items": ["2.02,9.01", "2.02", "5.02", "2.02"],
         "acceptanceDateTime": ["2026-01-29T12:00:05.000Z", "2026-07-30T11:00:05.000Z", "2026-03-02T12:00:00.000Z", "2026-03-03T12:00:00.000Z"]}
    with mock.patch.object(E, "_sec", lambda url: {"0": {"ticker": "AAA", "cik_str": 1}} if "tickers" in url else {"filings": {"recent": f}}):
        got = E.edgar_releases(["AAA"])["AAA"]
    assert [(t.date(), t.hour) for t in got] == [(date(2026, 1, 29), 7), (date(2026, 7, 30), 7)]
