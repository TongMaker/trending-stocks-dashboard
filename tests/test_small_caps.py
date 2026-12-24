"""Small-company screener: universe filters, newer-listing cut, percentile KPIs, score, look-back check."""
import os
from datetime import date, timedelta

from helpers import daily_rows, sessions  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import small_caps as SC


def _fake(monkey):
    today = date.today()
    cal = sessions(date(2016, 1, 4), today)
    names = {"NEWA": "Newco A Inc", "NEWB": "Newco B Corp", "NEWC": "Newco C", "OLDX": "Old Industries",
             "PENY": "Penny Co", "THIN": "Thinly Traded Inc", "QQQE": "Some ETF", "NEWDW": "Newco D Warrant"}
    listed = {"NEWA": today - timedelta(days=500), "NEWB": today - timedelta(days=300), "NEWC": today - timedelta(days=700),
              "OLDX": date(2016, 1, 4), "PENY": today - timedelta(days=400), "THIN": today - timedelta(days=400),
              "QQQE": today - timedelta(days=400), "NEWDW": today - timedelta(days=400)}
    for i in range(30):                                   # enough candidates for the look-back check
        names[f"Z{chr(65 + i // 26)}{chr(65 + i % 26)}"] = f"Firm {i}"
    syms = list(names)
    for i, s in enumerate(syms):
        listed.setdefault(s, today - timedelta(days=200 + 20 * i))
    assets = [{"symbol": s, "name": n, "exchange": "NASDAQ", "tradable": True} for s, n in names.items()]

    def trade(method, path, body=None, **kw):
        assert path == "/v2/assets"
        return assets

    def bars(symbols, timeframe, start, end=None, feed="iex", adjustment="split", long=False):
        out = {}
        for i, s in enumerate(symbols):
            days = [d for d in cal if d >= (listed.get(s, date(2016, 1, 4)) if s != "SPY" else date(2016, 1, 4))]
            if timeframe == "1Month":
                days = [d for d in days if d.day <= 7][::1]
                days = sorted({d.replace(day=1) for d in days})
            rows = daily_rows(s, days, seed=i, drift=0.0008 * ((i % 7) - 3) / 3)
            px = 0.01 if s == "PENY" else 1.0
            vol = 10 if s == "THIN" else 2_000_000 if feed == "sip" else 50_000
            out[s] = [{**r, "o": r["o"] * px, "h": r["h"] * px, "l": r["l"] * px, "c": r["c"] * px, "v": vol} for r in rows]
        return out
    monkey.append((A, "trade", A.trade)); monkey.append((A, "bars", A.bars))
    monkey.append((SC, "published", SC.published)); monkey.append((SC, "profiles", SC.profiles))
    A.trade, A.bars = trade, bars
    SC.published = lambda: {}
    SC.profiles = lambda syms, cache: {syms[0]: {"market_cap": 5e8, "ipo": "2024-01-01", "industry": "Tech", "as_of_day": "x"}}


def test_screen_filters_scores_and_checks_itself():
    saved = []
    try:
        _fake(saved)
        res = SC.run()
    finally:
        for mod, name, fn in saved:
            setattr(mod, name, fn)
    syms = {r["sym"] for r in res["rows"]}
    assert "QQQE" not in syms and "NEWDW" not in syms            # ETF and warrant removed by name / symbol
    assert "OLDX" not in syms                                    # listed before the 3-year window
    assert "PENY" not in syms and "THIN" not in syms             # under $2, too little dollar volume
    assert {"NEWA", "NEWB", "NEWC"} <= syms
    r = res["rows"][0]
    assert all(0 <= r["pct"][k] <= 100 for k in r["pct"]) and set(SC.DEFAULT_WEIGHTS) <= set(r["pct"]) | {"small"}
    assert res["rows"] == sorted(res["rows"], key=lambda x: -x["score"])
    assert len(r["w"]) >= 20 and res["validation"] and 0 <= res["validation"]["top20_beat_median"] <= 1
    assert res["universe"]["assets"] == 36 and res["universe"]["candidates"] == len(res["rows"])


def test_old_companies_with_late_bars_are_recognised_by_ipo_date():
    from datetime import date
    import small_caps as SC
    d = date(2026, 12, 23)
    assert SC.listed_long_ago("1982-02-16", d) and not SC.listed_long_ago("2024-02-07", d)
    assert not SC.listed_long_ago(None, d) and not SC.listed_long_ago("", d)


def _days(n, vol=2_000_000, px=20.0, end=date(2026, 12, 22)):
    return [{"d": end - timedelta(days=n - 1 - i), "h": px * 1.03, "l": px * 0.98, "c": px * (1 + 0.01 * (i % 2)), "v": vol} for i in range(n)]


def test_a_company_can_be_day_traded_from_its_fourth_day():
    up = date(2026, 12, 22)
    assert SC.day_kpis(_days(2), up, up) is None                                      # two days: too little to judge
    k = SC.day_kpis(_days(3), up - timedelta(days=2), up)
    assert k and k["age"] == 2 and k["range"] > 0.03
    assert SC.day_kpis(_days(30, vol=100_000), up, up) is None                        # $2M a day: too thin
    assert SC.day_kpis(_days(30, px=3.0, vol=50_000_000), up, up) is None             # under $5


def test_day_list_ranks_by_what_makes_a_stock_tradable():
    up = date(2026, 12, 22)
    rows = [{"sym": f"S{i}", **SC.day_kpis(_days(10, vol=3_000_000 + 1_000_000 * i), up - timedelta(days=100 - i), up)} for i in range(12)]
    assert SC.day_list(rows, "active", 3) == ["S11", "S10", "S9"] and SC.day_list(rows, "newest", 2) == ["S11", "S10"]
    for rule in ("blend", "movers", "surge", "strong"):
        assert len(SC.day_list(rows, rule)) == 10
    assert SC.day_list([], "blend") == []
    m = SC.market_lists(rows, [], "2026-12-22")
    assert set(m["lists"]) == {"active", "day", "hold", "newest"} and m["periods"]["day"]["top"][0]["sym"] == m["lists"]["day"][0]


def test_small_market_has_the_shape_of_the_trending_page():
    import tempfile
    import common
    import fetch_data as FD
    saved, old, cwd = [], (FD.daily_bars, FD.intraday_bars, FD.names), os.getcwd()
    try:
        _fake(saved)
        res = SC.run()
        FD.daily_bars = lambda syms: {s: [{"t": f"2026-12-{10 + i}T05:00:00Z", "o": 3, "h": 4, "l": 2, "c": 3 + i / 10, "v": 9} for i in range(4)] for s in syms[1:]}
        FD.intraday_bars, FD.names = (lambda syms: {}), (lambda syms: {})
        os.chdir(tempfile.mkdtemp())
        assert FD.small_market() is None                                                  # the screen has not run yet
        common.write_run("small_caps", res)
        M = FD.small_market()
    finally:
        os.chdir(cwd)
        FD.daily_bars, FD.intraday_bars, FD.names = old
        for mod, name, fn in saved:
            setattr(mod, name, fn)
    have = {s["sym"] for s in M["stocks"]}
    assert M["stocks"][0]["price"] < 5 and set(M["lists"]) == {"active", "day", "hold", "newest"}   # no $5 floor, short history is fine
    assert all(set(v) <= have for v in M["lists"].values()) and {"session", "periods", "feature_label"} <= set(M["picks"])


def test_daily_prices_are_official_and_only_today_runs_on_iex():
    from datetime import datetime, timezone
    import fetch_data as FD
    bar = lambda d, o, h, l, c, v: {"t": f"2026-12-{d}T05:00:00Z", "o": o, "h": h, "l": l, "c": c, "v": v}
    full = {"AAA": [bar(22, 9, 11, 8, 10, 1000), bar(23, 10, 12, 10, 11.5, 900)], "BBB": [bar(22, 5, 5, 5, 5, 70)]}         # BBB has not traded on the full tape today
    iex, clock, asked = {"AAA": [bar(23, 10.1, 12.5, 10.2, 12.4, 30)], "BBB": [bar(23, 5, 6, 5, 6, 2)]}, [], []

    def bars(syms, tf, start, end=None, feed="iex", adjustment="split", long=False):
        asked.append(feed)
        assert feed == "iex" or end <= (clock[0] - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ"), "the free plan refuses the last 15 minutes"
        return {s: list(r) for s, r in (full if feed == "sip" else iex).items()}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]
    old = A.bars, A.trade, A.datetime, FD.datetime
    A.bars, A.trade, A.datetime, FD.datetime = bars, (lambda *a, **k: [{"date": "2026-12-23", "open": "09:30", "close": "13:00"}]), Clock, Clock
    try:
        clock[:] = [datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)]                       # 11:00 ET
        rows = FD.daily_bars(["AAA", "BBB"])
        assert rows["AAA"][0] == full["AAA"][0] and rows["AAA"][1:] == [bar(23, 10, 12.5, 10, 12.4, 900)] and rows["BBB"] == full["BBB"] + iex["BBB"]
        asked.clear()
        clock[:] = [datetime(2026, 12, 23, 18, 21, tzinfo=timezone.utc)]                      # 13:21 ET on a day that closes at 13:00
        assert FD.daily_bars(["AAA", "BBB"]) == full and asked == ["sip"]
    finally:
        A.bars, A.trade, A.datetime, FD.datetime = old


def test_listing_dates_are_asked_once_and_only_older_companies_are_kept():
    import tempfile
    import fundamentals as F
    asked, answers = [], {"OLDC": {"ipo": "1951-01-01"}, "NEWC": {"ipo": "2025-03-10"}, "NONE": {}, "ODDC": {"ipo": "soon"}}

    def get(path, symbol):
        asked.append(symbol)
        if symbol == "FAIL":
            raise OSError("no answer")
        return answers[symbol]
    old, key = (F._get, SC.LISTED, SC.time.sleep), os.environ.get("FINNHUB_API_KEY")
    firsts = {s: date(2025, 3, 1) for s in ("OLDC", "NEWC", "NONE", "ODDC", "FAIL")}
    try:
        with tempfile.TemporaryDirectory() as d:
            F._get, SC.LISTED, SC.time.sleep, os.environ["FINNHUB_API_KEY"] = get, os.path.join(d, "listed.json"), lambda s: None, "x"
            assert SC.older() == {}
            SC.update_listed(firsts)
            assert SC.older() == {"OLDC": date(1951, 1, 1)} and len(asked) == 5
            SC.update_listed({**firsts, "NEWC": date(2025, 3, 1)})
            assert asked[5:] == ["FAIL"], "only what is still unknown"
    finally:
        F._get, SC.LISTED, SC.time.sleep = old
        os.environ.pop("FINNHUB_API_KEY") if key is None else os.environ.update(FINNHUB_API_KEY=key)


def test_the_live_ranking_is_the_one_of_the_training():
    """The same prices in, the same ranking out: small_caps.py (live) and research_daily.py (training and test) are written separately."""
    import numpy as np
    import research_daily as R
    rng, days, n = np.random.default_rng(4), sessions(date(2025, 3, 3), date(2026, 12, 23)), 140
    T, names = len(days), [f"{chr(65 + i // 26)}{chr(65 + i % 26)}X" for i in range(140)]
    X = np.full((5, T, n + len(R.EXTRA)), np.nan)
    first = np.zeros(n + len(R.EXTRA), int)
    for j in range(n + len(R.EXTRA)):
        a = 0 if j >= n or j % 5 == 0 else int(rng.integers(0, T - 5))                       # some are older than the prices, some a week old
        move = rng.normal(0.0005, 0.003 if j % 17 == 3 else rng.uniform(0.006, 0.05), T - a)          # every 17th hardly moves (a buyout target)
        c = (1.5 if j % 23 == 7 else rng.uniform(5, 90)) * np.exp(np.cumsum(move))
        o = c * np.exp(rng.normal(0, 0.002, T - a))
        X[:, a:, j] = o, np.maximum(o, c) * 1.002, np.minimum(o, c) * 0.998, c, np.round(rng.uniform(0.2, 3) * 12e6 / c * rng.uniform(0.6, 1.5, T - a))
        first[j] = date(2016, 1, 1).toordinal() if j % 35 == 0 else date(2023, 12, 1 if j % 2 else 22).toordinal() if a == 0 else days[a].replace(day=1).toordinal()
    X[:, -1, 11] = np.nan                                                                    # no trade on the last day (halted)
    syms = names + R.EXTRA
    d = {"days": np.array([d.toordinal() for d in days]), "syms": np.array(syms), "first": first, "dead": np.zeros(len(syms), bool), "etb": np.ones(len(syms), bool),
         "name": np.array(syms), "X": X.astype(np.float32)}
    plain = R.panel(d, {})
    a, b = (str(plain["syms"][j]) for j in np.flatnonzero(plain["hold"][-1])[:2])
    old = {a: date(2016, 5, 2), b: date(2024, 4, 1)}                                          # first listed long ago / not three years ago yet
    P = R.panel(d, old)
    daily = {s: [{"d": d, **dict(zip("ohlcv", (float(x) for x in X[:, i, j].astype(np.float32))))} for i, d in enumerate(days) if np.isfinite(X[3, i, j])] for j, s in enumerate(names)}
    spy = [{"d": d, "c": float(c)} for d, c in zip(days, X[3, :, syms.index("SPY")])]
    weights = {"lowvol": 3.0, "high": 2.55, "new": 0.75, "liq": 0.24, "mom6": 0.37, "momx": 0.4, "trend": 0.44, "rev": 0.3}
    S, seen = R.score_of(P, weights), 0
    for i in (T - 1, T - 40, T - 150):
        test = [P["syms"][j] for j in np.argsort(-S[i], kind="stable") if np.isfinite(S[i, j])]
        rows = SC.screen(daily, {s: date.fromordinal(int(f)) for s, f in zip(names, first)}, {}, spy, days[i], old)
        score = {r["sym"]: SC.score(r, weights) for r in rows}
        assert set(score) == set(test) and len(test) >= 30, (days[i], set(score) ^ set(test))
        assert max(abs(score[s] - S[i, list(P["syms"]).index(s)]) for s in test) < 1e-6
        assert sorted(score, key=lambda s: -score[s]) == test
        assert a not in test and (b in test or i < T - 1)
        seen += sum(X[3, i, names.index(s)] < 5 for s in test)
    assert 0 < seen and len(rows) < n
