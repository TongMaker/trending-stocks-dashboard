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

    def bars(symbols, timeframe, start, end=None, feed="iex", adjustment="split"):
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
    monkey.append((SC, "previous", SC.previous)); monkey.append((SC, "profiles", SC.profiles))
    A.trade, A.bars = trade, bars
    SC.previous = lambda: {}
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
    import json
    import tempfile
    import fetch_data as FD
    saved, old, cwd = [], (FD.daily_bars, FD.intraday_bars, FD.names), os.getcwd()
    try:
        _fake(saved)
        res = SC.run()
        FD.daily_bars = lambda syms: {s: [{"t": f"2026-12-{10 + i}T05:00:00Z", "o": 3, "h": 4, "l": 2, "c": 3 + i / 10, "v": 9} for i in range(4)] for s in syms[1:]}
        FD.intraday_bars, FD.names = (lambda syms: {}), (lambda syms: {})
        os.chdir(tempfile.mkdtemp())
        assert FD.small_market() is None                                                  # the screen has not run yet
        json.dump(res, open("small_caps.json", "w"))
        M = FD.small_market()
    finally:
        os.chdir(cwd)
        FD.daily_bars, FD.intraday_bars, FD.names = old
        for mod, name, fn in saved:
            setattr(mod, name, fn)
    have = {s["sym"] for s in M["stocks"]}
    assert M["stocks"][0]["price"] < 5 and set(M["lists"]) == {"active", "day", "hold", "newest"}   # no $5 floor, short history is fine
    assert all(set(v) <= have for v in M["lists"].values()) and {"session", "periods", "feature_label"} <= set(M["picks"])
