"""The permanent record: every order belongs to a bot, costs are measured against the quote, days are caught up, nothing is lost or doubled."""
import contextlib
import io
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

import helpers  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import journal as J

NOW = datetime(2026, 12, 24, 22, 0, tzinfo=timezone.utc)


def order(i, tag, sym="AAA", **kw):
    return {"id": f"o{i}", "client_order_id": tag, "symbol": sym, "side": "buy", "type": "market", "time_in_force": "day", "qty": "10", "status": "filled",
            "submitted_at": f"2026-12-23T15:0{i}:00.123456789Z", "filled_at": f"2026-12-23T15:0{i}:01Z", "filled_qty": "10", "filled_avg_price": "20.1", **kw}


def page(updated, net=5.0):
    pos = {"sym": "AAA", "side": "long", "managed": True, "qty": 10.0, "entry": 20.1, "price": 20.6, "upl": 5.0, "stop": 17.09, "t0": "2026-12-23T15:01:01Z"}
    other = {**pos, "sym": "ZZZ", "managed": False}
    trade = {"sym": "BBB", "side": "long", "method": "swing", "qty": 5.0, "t0": "2026-12-22T15:40:00Z", "t1": "2026-12-23T15:40:00Z", "entry": 10.0, "exit": 11.0, "pnl": net, "r": 0.67, "reason": "left top 30"}
    return {"updated": updated, "code": "abc1234", "small_caps": {"as_of": "2026-12-24T09:00:00Z", "as_of_day": "2026-12-24", "default_weights": {"high": 2.5, "new": 0}, "universe": {"candidates": 2},
                                                                  "rows": [{"sym": "AAA", "price": 20.6, "pct": {"high": 91, "new": 12}}]},
            "small_swing": {"status": "market closed", "positions": [pos, other], "trades": [trade], "stats": {"trades": 1, "wins": 1, "net_pnl": net}},
            "swing_bot": {"holdings": [{"sym": "SPY", "qty": 68.0, "entry": 737.0, "price": 740.0, "upl": 204.0, "t0": "2026-12-24T14:34:15Z"}], "stats": {"trades": 0, "wins": 0, "net_pnl": 0.0}},
            "options_bot": {"stats": {"trades": 0, "wins": 0, "net_pnl": 0.0}, "books": [{"key": "csp", "position": {"legs": [{"symbol": "SPY270122P00726000", "side": "sell"}], "qty": 1.0, "open": -10.52, "value": -4.82,
                                                                                                                  "upl": 570.0, "t0": "2026-12-22T18:19:08Z"}}]},
            "bot": {"account": {"equity": 100800.0}, "stats": {"trades": 18, "wins": 6, "net_pnl": -4.68}, "positions": [other], "trades": []}}


@contextlib.contextmanager
def broker(orders, fills=(), cash=(), pages=None, quotes=True):
    """A pretend Alpaca and page history, and an empty record folder."""
    asked = []

    def trade(method, path, body=None, **p):
        asked.append((path, p))
        if path.endswith("activities"):
            rows = [r for r in (fills if p.get("activity_types") else cash) if (r.get("transaction_time") or r["date"]) >= p["after"][:10]]
            start = next((i + 1 for i, r in enumerate(rows) if r["id"] == p.get("page_token")), 0)
            return rows[start:start + 100]
        if path.endswith("calendar"):
            return [{"date": "2026-12-22", "close": "16:00"}, {"date": "2026-12-23", "close": "16:00"}, {"date": "2026-12-24", "close": "13:00"}]
        if path.endswith("history"):
            return {"timestamp": [1766500200, 1766501100], "equity": [100000.0, None]}

    def call(method, url, *a, **k):
        asked.append((url, {}))
        sym = "BTC/USD" if "BTC" in url else "AAA"
        return {"quotes": {sym: [{"bp": 19.9, "ap": 20.1}] if quotes else []}}
    pages = pages or {}
    names = [(A, "trade"), (A, "call"), (A, "all_orders"), (A, "bars"), (A, "crypto_bars"), (J, "commits"), (J, "page_at"), (J, "now_utc"), (J, "ROOT")]
    real = [getattr(o, n) for o, n in names]
    A.trade, A.call, A.all_orders = trade, call, lambda after, nested=False, pages=20: list(orders)
    minute = lambda t, h, l: {"t": t, "o": 19.5, "h": h, "l": l}                 # 14:00Z is before the bell, 21:30Z after the close
    A.bars = A.crypto_bars = lambda syms, *a, **k: {s: [minute("2026-12-23T14:00:00Z", 99, 1), minute("2026-12-23T15:05:00Z", 11.5, 9.6), minute("2026-12-23T21:30:00Z", 88, 2)] for s in syms}
    J.commits, J.page_at, J.now_utc = lambda: iter(sorted(((k, t) for k, (t, _) in pages.items()), key=lambda x: x[1], reverse=True)), lambda sha: pages[sha][1], lambda: NOW
    with tempfile.TemporaryDirectory() as d:
        J.ROOT = d
        try:
            yield asked
        finally:
            for (o, n), v in zip(names, real):
                setattr(o, n, v)


def run():
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert J.main() == 0
    return out.getvalue()


def files():
    return {os.path.relpath(os.path.join(d, f), J.ROOT): open(os.path.join(d, f)).read() for d, _, fs in os.walk(J.ROOT) for f in fs}


def test_every_order_belongs_to_a_bot():
    for tag, bot in (("mp3-bbmr-1", "trending_5min"), ("mp3x-stop-1", "trending_5min"), ("sc-v3-1", "small_5min"), ("scx-1", "small_5min"), ("ss-AAA-1", "small"), ("ssx-stop-AAA-1", "small"),
                     ("sw-core-SPY", "daily"), ("op-bps-1", "options"), ("crx-rule-1", "crypto"), ("9f0c-uuid", "other"), (None, "other"), ("sscale-1", "other")):
        assert J.bot_of(tag) == bot, tag


def test_records_orders_with_their_legs_and_measures_the_cost():
    parent = order(1, "sc-v3-AAA", legs=[order(2, "random-uuid", side="sell", type="stop", stop_price="19", status="canceled", filled_qty="0", filled_avg_price=None, filled_at=None)])
    dead = order(3, "ss-AAA-9", status="rejected", filled_qty="0", filled_avg_price=None, filled_at=None)
    fills = [{"id": "f1", "transaction_time": "2026-12-23T15:01:01.5Z", "symbol": "AAA", "side": "buy", "qty": "10", "price": "20.1", "order_id": "o1"},
             {"id": "f2", "transaction_time": "2026-12-23T16:01:01Z", "symbol": "AAA", "side": "sell_short", "qty": "10", "price": "19.96", "order_id": "zz"},
             {"id": "f3", "transaction_time": "2026-12-24T21:50:00Z", "symbol": "AAA", "side": "buy", "qty": "1", "price": "20.0", "order_id": "o3"},
             {"id": "f4", "transaction_time": "2026-12-22T18:19:08Z", "symbol": "SPY270122P00726000", "side": "sell_short", "qty": "1", "price": "10.52", "order_id": "o9"}]
    with broker([dead, parent], fills, [{"id": "c1", "date": "2026-12-23", "activity_type": "FEE", "net_amount": "-0.02", "description": "REG fee for proceed of $2156.45 on 2026-12-23 by PA1A2345B6CD"}]):
        run()
        o = {r["id"]: r for r in J.load("orders")}
        assert [o[k]["bot"] for k in ("o1", "o2", "o3")] == ["small_5min", "small_5min", "small"] and o["o2"]["parent"] == "o1" and o["o3"]["status"] == "rejected"
        assert o["o1"]["submitted"] == "2026-12-23T15:01:00.123Z"
        r = {x["id"]: x for x in J.load("fills")}
        assert r["f1"]["cost_bps"] == "50" and r["f1"]["open"] == "19.5" and r["f1"]["bot"] == "small_5min"      # paid 20.10 with the middle at 20.00
        assert r["f2"]["cost_bps"] == "20" and r["f2"]["side"] == "sell" and r["f2"]["bot"] == "other"
        assert r["f3"]["bid"] == "" and r["f4"]["bid"] == ""                          # too fresh for the free plan; no quotes for options
        assert J.load("cash")[0]["amount"] == "-0.02" and J.load("cash")[0]["note"] == "REG fee for proceed of $2156.45 on 2026-12-23"      # no account number
        assert J.load("equity") == [{"time": "2025-12-23T14:30:00Z", "equity": "100000"}]
        first = files()
        run()
        assert files() == first                                                       # running twice changes nothing
        J.now_utc = lambda: NOW + timedelta(hours=1)
        run()
        assert {x["id"]: x for x in J.load("fills")}["f3"]["cost_bps"] == "0"             # the quote is filled in later
        assert len(J.load("fills")) == 4 and len(J.load("orders")) == 3


def test_days_come_from_the_page_after_the_close_and_are_caught_up():
    z = lambda s: datetime.fromisoformat(s + "+00:00")
    pages = {"a": (z("2026-12-22T21:10:00"), page("2026-12-22T21:10:00Z", 1.0)), "b": (z("2026-12-23T20:00:00"), page("2026-12-23T20:00:00Z", 2.0)),
             "c": (z("2026-12-23T21:30:00"), page("2026-12-23T21:30:00Z", 3.0)), "d": (z("2026-12-23T23:45:00"), page("2026-12-23T23:45:00Z", 4.0)), "e": (z("2026-12-24T18:20:00"), page("2026-12-24T18:20:00Z", 5.0))}
    with broker([], pages=pages):
        out = run()
        d = {(r["day"], r["bot"]): r for r in J.load("days")}
        assert "no page after the close of 2026-12-21" in out and sorted({k[0] for k in d}) == ["2026-12-22", "2026-12-23", "2026-12-24"]
        assert d["2026-12-23", "small"]["page"] == "2026-12-23T21:30:00Z" and d["2026-12-23", "small"]["gain"] == "8"        # the last one before 18:30 ET: 3 closed + 5 open
        assert d["2026-12-24", "daily"]["gain"] == "204" and d["2026-12-24", "options"]["gain"] == "570" and d["2026-12-24", "account"]["equity"] == "100800"
        assert d["2026-12-24", "trending_5min"]["positions"] == "0"                     # another bot's stock is not counted twice
        h = [r for r in J.load("holdings") if r["day"] == "2026-12-24"]
        assert sorted((r["bot"], r["symbol"]) for r in h) == [("daily", "SPY"), ("options", "-SPY270122P00726000"), ("small", "AAA")]
        t = J.load("trades")
        assert len(t) == 1 and t[0]["reason"] == "left top 30"                            # on three pages, kept once
        x = J.decisions()
        assert [r["day"] for r in x] == ["2026-12-22", "2026-12-23", "2026-12-24"] and x[2]["small"]["ranking"] == [["AAA", 20.6, 91]] and x[2]["small"]["columns"] == ["symbol", "price", "high"]
        first = files()
        run()
        assert files() == first
        assert "NaN" not in json.dumps(x)


def test_closed_trades_keep_their_best_and_worst_moment():
    row = {"bot": "small", "symbol": "BBB", "side": "long", "opened": "2026-12-23T15:01:00Z", "closed": "2026-12-23T15:40:00Z", "entry": 10.0, "exit": 11.0, "gain": 5.0}
    with broker([]):
        J.save("trades", [row, {**row, "symbol": "CCC", "side": "short"}, {**row, "symbol": "DDD", "side": None, "exit": 9.0, "closed": "2026-12-24T21:50:00Z"},
                          {**row, "bot": "options", "symbol": "-SPY270122P00726000"}, {**row, "symbol": "EEE", "entry": 2.0}])
        run()
        t = {r["symbol"]: (r["best_pct"], r["worst_pct"]) for r in J.load("trades")}
        assert t["BBB"] == ("15", "-4") and t["CCC"] == ("4", "-15"), t                 # highest 11.50, lowest 9.60 in the regular session
        assert t["DDD"] == t["-SPY270122P00726000"] == t["EEE"] == ("", ""), t             # too fresh; an option; a split
        J.save("trades", [row])                                                      # the page repeats the trade every evening without them
        assert {r["symbol"]: r["best_pct"] for r in J.load("trades")}["BBB"] == "15"


def test_one_source_in_trouble_does_not_stop_the_others():
    with broker([order(1, "ss-AAA-1")], pages={}):
        J.equity_rows, real = (lambda now: 1 / 0), J.equity_rows
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                out = run()
        finally:
            J.equity_rows = real
        assert "journal incomplete: equity" in out and len(J.load("orders")) == 1


def test_rows_stay_in_the_month_they_belong_to():
    with broker([]):
        J.save("equity", [{"time": "2026-12-31T21:00:00Z", "equity": 1.0}, {"time": "2027-01-04T14:30:00Z", "equity": 2.5}])
        assert sorted(files()) == ["2026-12/equity.csv", "2027-01/equity.csv"] and [r["equity"] for r in J.load("equity")] == ["1", "2.5"]
        J.save("orders", [{"id": "a", "submitted": "2026-12-30T10:00:00Z", "status": "new", "price": "5"}])
        J.save("orders", [{"id": "a", "submitted": "2026-12-30T10:00:00Z", "status": "filled", "price": None}])
        assert [(r["status"], r["price"]) for r in J.load("orders")] == [("filled", "5")]
