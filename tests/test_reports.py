"""The shared frame of the bots' reports, the account report and the gain curves of the Trading tab."""
import contextlib
import io
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

import helpers  # noqa: F401  (puts the repo on sys.path)
import account
import alpaca_api as A
import common
import curves

NOW = datetime(2026, 12, 24, 17, 0, tzinfo=timezone.utc)
pos, trip = common.position, common.trip


@contextlib.contextmanager
def patch(**new):
    """patch(common__now_utc=..., A__trade=...) for the time of a test, in an empty folder."""
    where, here = {"common": common, "A": A, "account": account, "curves": curves, "journal": curves.journal}, os.getcwd()
    names = [(where[k.split("__")[0]], k.split("__")[1], v) for k, v in new.items()]
    old = [getattr(m, n) for m, n, _ in names]
    os.chdir(tempfile.mkdtemp())
    for m, n, v in names:
        setattr(m, n, v)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        os.chdir(here)
        for (m, n, _), v in zip(names, old):
            setattr(m, n, v)


def order(tag, side, qty, price, t, sym="AAA", **kw):
    return {"id": tag, "client_order_id": tag, "symbol": sym, "side": side, "qty": str(qty), "filled_qty": str(qty), "filled_avg_price": str(price), "filled_at": t, "submitted_at": t, "status": "filled", **kw}


def test_every_report_has_the_same_shape_and_a_failed_round_keeps_the_last_good_one():
    act, orders = common.Actions("x "), [order("ss-AAA-1", "buy", 5, 10, "2026-12-23T15:00:00Z"), order("ssx-stop-AAA-2", "sell", 5, 8.5, None, status="new", filled_qty="0")]

    def good(out, now):
        act("entry", "bought")
        out["trend"] = {"on": True}
        return [pos("AAA", "swing", "long", 5, 10.0, "t0", 11.0, 5.0)], [trip("BBB", "swing", "long", 2, 10.0, 12.0, "a", "b", "left_top_30"), trip("CCC", "orb", "short", 1, 10.0, 12.0, "a", "b", "stop")], orders, "active"

    def bad(out, now):
        raise A.AlpacaError(503, "busy")
    with patch(common__now_utc=lambda: NOW):
        out = common.run_bot("small", 0.1, good, act)
        assert out == json.load(open("run/small.json")) and out["status"] == "active" and out["enabled"] and out["trend"] == {"on": True}
        assert [t["pnl"] for t in out["trades"]] == [4.0, -2.0] and out["trades"][0]["reason"] == "left top 30"
        assert out["stats"]["trades"] == 2 and out["stats"]["net_pnl"] == 2.0 and {k: v["trades"] for k, v in out["by_method"].items()} == {"swing": 1, "orb": 1}
        assert [(p["tag"], p["qty"]) for p in out["pending"]] == [("ssx-stop-AAA-2", 5.0)] and [a["kind"] for a in out["actions"]] == ["entry"]
        failed = common.run_bot("small", 0.1, bad, act)
        assert failed["status"] == "error" and "busy" in failed["error"] and failed["positions"] == out["positions"] and failed["trades"] == out["trades"] and not failed["actions"]
        again = common.run_bot("small", 0.1, good, act)
        assert "error" not in again and again["status"] == "active"
        assert common.run_bot("small", 0.1, good, act, live=False)["status"] == common.run_bot("small", 0, good, act)["status"] == "paused"
        os.environ["BOT_ENABLED"] = "false"
        try:
            assert common.run_bot("small", 0.1, good, act)["enabled"] is False
        finally:
            os.environ.pop("BOT_ENABLED")
        assert not [f for f in os.listdir("run") if f.endswith(".tmp")]


def test_long_book_averages_purchases_and_splits_partial_sales():
    m = lambda o: o["client_order_id"].split("-")[1] if o["client_order_id"].startswith("sw-") else o["client_order_id"].split("-")[2]
    t = lambda h: f"2026-12-23T{h}:00:00Z"
    orders = [order("sw-core-SPY-1", "buy", 10, 100, t(15), "SPY"), order("sw-core-SPY-2", "buy", 10, 110, t(16), "SPY"), order("sw-tom-SPY-3", "buy", 1, 200, t(16), "SPY"),
              order("swx-signal-core-SPY-4", "sell", 5, 120, t(17), "SPY"), order("swx-signal-core-SPY-5", "sell", 99, 100, t(18), "SPY"), order("swx-signal-core-SPY-6", "sell", 5, 100, t(19), "SPY")]
    held, trips = common.long_book(orders[:4], "sw-", m, 0.10)
    assert held[("core", "SPY")] == {"qty": 15, "entry": 105.0, "t0": t(15)} and [(x["pnl"], round(x["r"], 3)) for x in trips] == [(75.0, round((120 / 105 - 1) / .1, 3))]
    held, trips = common.long_book(orders, "sw-", m)
    assert list(held) == [("tom", "SPY")] and [(x["qty"], x["pnl"], x["r"]) for x in trips] == [(15, -75.0, None), (5, 75.0, None)]          # never more than was held


def account_calls(positions, equity=100050.0, before=100000.0, asked=None):
    def trade(method, path, body=None, **p):
        if path.endswith("/clock"):
            return {"is_open": True, "next_open": "2026-12-28T14:30:00Z", "next_close": "2026-12-24T18:00:00Z"}
        if path.endswith("/account"):
            return {"equity": str(equity), "last_equity": str(before), "cash": "5000"}
        if path.endswith("/positions"):
            return positions
        return {"timestamp": [1, 2, 3], "equity": [100000, None, 100050]}
    return trade


def held(symbol, today, **kw):
    return {"symbol": symbol, "qty": "1", "side": "long", "avg_entry_price": "10", "current_price": "11", "unrealized_pl": "99", "unrealized_intraday_pl": str(today), "market_value": "11", **kw}


def test_the_day_adds_up_to_the_change_of_the_account_bot_by_bot():
    """A stock sold today that was bought on an earlier day counts from yesterday's close, not from what it cost."""
    day, old = "2026-12-24T15:00:00Z", "2026-12-22T15:00:00Z"
    reports = {"small": {"positions": [pos("NEW", "swing", "long", 1, 10.0, day)], "trades": [trip("SOLD", "swing", "long", 10, 10.0, 15.0, old, day, "stop"), trip("LAST", "swing", "long", 10, 10.0, 15.0, old, "2026-12-23T15:00:00Z", "stop")]},
               "trending_5min": {"positions": [], "trades": [trip("FAST", "orb", "short", 2, 10.0, 9.0, day, day, "eod")]},
               "options": {"positions": [pos("SPY 726 put", "csp", "short", 1, 10.0, old, legs=[{"symbol": "SPY270122P00726000", "side": "sell"}])], "trades": []},
               "crypto": {"positions": [pos("ETH/USD", "crypto", "long", 1, 10.0, day)], "trades": []}}
    asked = []

    def bars(syms, tf, start, end=None, feed="iex", **kw):
        asked.append((list(syms), feed))
        assert end <= "2026-12-24T16:40:00Z", "the free plan refuses the last 15 minutes"
        return {s: [{"t": "2026-12-23T05:00:00Z", "c": 14.5}, {"t": "2026-12-24T05:00:00Z", "c": 99.0}] for s in syms}
    mine = [held("NEW", 3), held("SPY270122P00726000", 20), held("ETHUSD", -4), held("HAND", 1.5)]
    with patch(account__now_utc=lambda: NOW, A__trade=account_calls(mine), A__bars=bars):
        for k, r in reports.items():
            common.write_run(k, r)
        account.main()
        out = common.read_run("account")
        assert out["today"] == {"trending_5min": 2.0, "small_5min": 0.0, "small": 8.0, "daily": 0.0, "options": 20.0, "crypto": -4.0, "other": 1.5, "rest": 22.5}, out["today"]
        assert abs(sum(out["today"].values()) - out["day_pl"]) < 1e-9 and out["day_pl"] == 50.0 and out["clock"]["is_open"]
        assert {p["sym"]: p["bot"] for p in out["positions"]} == {"NEW": "small", "SPY270122P00726000": "options", "ETHUSD": "crypto", "HAND": "other"}
        assert out["history"]["1D"] == {"t": [1, 3], "e": [100000, 100050]} and asked == [(["SOLD"], "sip")]
        account.main()
        assert len(asked) == 1, "yesterday's closes are read once"
        A.trade = lambda *a, **k: 1 / 0
        account.main()
        bad = common.read_run("account")
        assert bad["error"] and bad["equity"] == out["equity"] and bad["as_of"] == out["as_of"], "the last good numbers stay"


def test_after_the_close_positions_show_the_newer_prices_of_the_account():
    held = lambda sym, qty, price, upl: {"sym": sym, "qty": qty, "price": price, "upl": upl}
    legs = [{"symbol": "P715", "side": "sell"}, {"symbol": "P700", "side": "buy"}]
    reports = {"daily": {"as_of": "2026-12-24T18:44:20+00:00", "positions": [pos("SPY", "core", "long", 68, 737.15, "", 739.39, 152.14)]},
               "small": {"as_of": "2026-12-24T18:44:18+00:00", "positions": [pos("AAA", "swing", "long", 5, 10.0, "", 11.0, 5.0), pos("BBB", "swing", "long", 5, 10.0, "", 11.0, 5.0)]},
               "options": {"as_of": "2026-12-24T18:44:21+00:00", "positions": [pos("SPY 715/700 puts", "bps", "short", 2, 1.35, "", 1.2, 30.0, legs=legs)]},
               "crypto": {"as_of": "2026-12-24T19:30:00+00:00", "positions": [pos("BTC/USD", "x", "long", 0.5, 100.0, "", 110.0, 5.0)]}}
    acc = {"as_of": "2026-12-24T19:24:18+00:00", "positions": [held("SPY", 68, 739.99, 192.94), held("AAA", 7, 12.0, 14.0), held("P715", 2, 3.0, 40.0), held("P700", 2, 2.0, -15.0), held("BTCUSD", 0.5, 90.0, -5.0)]}
    out = {p["sym"]: (p["price"], p["upl"]) for r in account.latest_prices(reports, acc).values() for p in r["positions"]}
    assert out["SPY"] == (739.99, 192.94) and out["SPY 715/700 puts"] == (1.0, 25.0)
    assert out["AAA"] == out["BBB"] == (11.0, 5.0), "another size, or not there: the report keeps its price"
    assert out["BTC/USD"] == (110.0, 5.0), "this report is the newer one"


def test_gain_curves_are_rebuilt_from_prices_or_taken_from_the_record():
    now = datetime(2026, 12, 24, 16, 0, 30, tzinfo=timezone.utc)
    t = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=timezone.utc).isoformat()
    asked = []

    def stock_bars(syms, tf, start, **kw):
        asked.append((sorted(syms), tf))
        return {s: [{"t": t(24, 13, 0), "c": 1.0}, {"t": t(24, 14, 30), "c": 11.0}, {"t": t(24, 14, 35), "c": 12.0}, {"t": t(24, 15, 0), "c": 13.0}] for s in syms}      # the first is before the bell
    day = lambda d, bot, gain: {"day": f"2026-12-{d}", "page": f"2026-12-{d}T21:10:00Z", "bot": bot, "gain": gain}
    record = [day(23, "trending_5min", "-1"), day(22, "trending_5min", "4.5"), day(22, "account", ""), day(23, "options", "100")]
    none = {"trades": 0, "net_pnl": 0.0}
    rep = lambda name, positions=(), trades=(), stats=none: {"bot": name, "positions": list(positions), "trades": list(trades), "stats": stats}
    closed = trip("BBB", "swing", "short", 1, 10.0, 11.5, t(24, 14, 31), t(24, 14, 50), "stop")
    bots = {"small": rep("small", [pos("AAA", "swing", "long", 2, 10.0, t(24, 14, 32), 13.5, 7.0)], [closed], {"trades": 1, "net_pnl": -1.5}),
            "trending_5min": rep("trending_5min", trades=[closed], stats={"trades": 90, "net_pnl": -3.0}),
            "options": rep("options", [pos("SPY 726 put", "csp", "short", 1, 10.0, t(22, 18), 5.0, 105.5, legs=[{"symbol": "X", "side": "sell"}])]), "crypto": rep("crypto"), "daily": {"status": "error"}}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    with patch(A__bars=stock_bars, journal__load=lambda name: record, curves__datetime=Clock):
        out = curves.all_curves(bots)
        assert set(out) == {"small", "trending_5min", "options", "crypto"} and asked == [(["AAA", "BBB"], "5Min")]
        assert [y for _, y in out["small"]] == [0.0, 1.0, 2.0, 4.5, 5.5], out["small"]          # 14:35: +2 -1, 14:40: +4 -2, 15:05: +6 and 1.50 lost, live: +7 -1.5
        assert [y for _, y in out["trending_5min"]] == [4.5, -1.0, -3.0]                            # its report holds 1 of 90 trades: one point a day, then live
        assert [y for _, y in out["options"]] == [100.0, 105.5] and out["crypto"] == []
        bots["small"]["positions"][0]["t0"] = (now - timedelta(days=60)).isoformat()                 # older than price bars are worth
        assert [y for _, y in curves.all_curves({"small": bots["small"]})["small"]] == [5.5] and len(asked) == 1
