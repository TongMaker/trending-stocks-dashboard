"""Live traders against the in-memory broker: entries, no duplicates, exits, isolation, once-a-day swing."""
import importlib
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

import time
from contextlib import contextmanager

import alpaca_api as A
from helpers import Broker, S, daily_rows, intraday_rows, sessions


@contextmanager
def patched(broker, clock=False):
    """Route Alpaca calls to the in-memory broker; freeze sleep/time; always restore."""
    saved = (A.call, time.sleep, time.time)
    A.call, time.sleep = broker.call, (lambda *_: None)
    if clock:
        time.time = lambda: broker.now.timestamp()
    try:
        yield
    finally:
        A.call, time.sleep, time.time = saved


def _load(mod, **env):
    for k, v in env.items():
        os.environ[k] = v
    m = importlib.import_module(mod)
    return importlib.reload(m)


def _tick(T, broker, out):
    T.ACTIONS.clear()
    T.now_utc = lambda: broker.now
    T.main()
    with open(out) as fh:
        return json.load(fh)


def test_intraday_trader_full_day():
    os.chdir(tempfile.mkdtemp())
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.00015 * (i - 1)) for i, s in enumerate(["AAA", "BBB", "CCC", "DDD"])}
    raw["PNY"] = [dict(r, o=r["o"] / 40, h=r["h"] / 40, l=r["l"] / 40, c=r["c"] / 40) for r in intraday_rows("PNY", 40, seed=7)]
    raw["SPY"] = intraday_rows("SPY", 40, seed=99, drift=0.0001)
    T = _load("trader", BOT_STRATEGY="v3")
    T.TF["v3"], T.MS["v3"] = 5, S.make("v3")            # this test drives the 5-minute version
    T.M, T.P = T.MS["v3"], T.MS["v3"].p
    spy = S.add_indicators(S.to_bars(raw["SPY"], 5))
    cands = sorted((b["end"], s) for s in ["AAA", "BBB", "CCC", "DDD"]
                   for b in S.add_indicators(S.to_bars(raw[s], 5))[-78 * 8:]
                   if T.M.check(b, S.spy_bar_at(spy, b["end"]))[0])
    assert cands, "fixture should contain a v3 signal"
    end, sym = cands[len(cands) // 2]
    b = Broker(raw5=raw)
    b.pos["ZZZ"] = {"qty": 10, "avg": 50.0}                       # not opened by the bot
    b.now = end.astimezone(timezone.utc) + timedelta(minutes=2)
    with patched(b):
        _intraday_day(T, b, sym)


def _intraday_day(T, b, sym):
    out = _tick(T, b, "bot.json")
    assert "PNY" not in {r["sym"] for r in out["scanner"]}, "penny stocks are filtered"
    assert any(a["kind"] == "entry" and a["sym"] == sym for a in out["actions"])
    assert not any(a["kind"] == "entry" and a["sym"] == sym for a in _tick(T, b, "bot.json")["actions"]), "duplicate"
    b.now += timedelta(minutes=T.P.time_stop_min + 5)
    out = _tick(T, b, "bot.json")
    assert any(a["kind"] == "exit" and "time" in a["msg"] for a in out["actions"]), out["actions"]
    b.now = b.now.astimezone(S.ET).replace(hour=15, minute=52).astimezone(timezone.utc)
    out = _tick(T, b, "bot.json")
    assert not [p for p in out["positions"] if p["managed"]], "flat by 15:50"
    assert "ZZZ" in [p["sym"] for p in out["positions"]], "never touches positions it did not open"
    assert out["status"] in ("active", "halted") and out["stats"]["trades"] >= 1


def test_intraday_unfilled_limit_is_cancelled():
    os.chdir(tempfile.mkdtemp())
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.00015 * (i - 1)) for i, s in enumerate(["AAA", "BBB", "CCC", "DDD"])}
    raw["SPY"] = intraday_rows("SPY", 40, seed=99, drift=0.0001)
    T = _load("trader", BOT_STRATEGY="v3")
    T.TF["v3"] = 5
    T.M = T.MS["v3"] = S.make("v3", entry="limit")
    T.P = T.M.p
    spy = S.add_indicators(S.to_bars(raw["SPY"], 5))
    end, _ = sorted((b["end"], s) for s in raw if s != "SPY"
                    for b in S.add_indicators(S.to_bars(raw[s], 5))[-78 * 8:]
                    if T.M.check(b, S.spy_bar_at(spy, b["end"]))[0])[0]
    b = Broker(raw5=raw)
    b.rest_limits = True
    b.now = end.astimezone(timezone.utc) + timedelta(minutes=2)
    with patched(b):
        _tick(T, b, "bot.json")
        assert any(o["status"] == "new" and o["type"] == "limit" for o in b.orders)
        b.now += timedelta(minutes=12)
        out = _tick(T, b, "bot.json")
    assert any(a["kind"] == "cancel" for a in out["actions"])


def test_intraday_runs_several_methods_long_and_short():
    """Two methods side by side: a short entry is a sell bracket, its exit a buy-to-cover, P&L signed correctly,
    and every trade is booked to the method that opened it."""
    os.chdir(tempfile.mkdtemp())
    names = ["AAA", "BBB", "CCC", "DDD"]
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.00015 * (i - 1)) for i, s in enumerate(names)}
    raw["SPY"] = intraday_rows("SPY", 40, seed=99, drift=0.0001)
    T = _load("trader", BOT_STRATEGY="vwt,ema")
    assert T.KEYS == ["vwt", "ema"]
    spy = S.add_indicators(S.to_bars(raw["SPY"], 5))
    vwt = T.MS["vwt"]
    vwt.spy = spy
    cands = sorted((b["end"], s) for s in names for b in S.add_indicators(S.to_bars(raw[s], 5))[-78 * 6:]
                   if b["end"].time() < S.dtime(14, 0) and vwt.decide(b, s) == "short")
    assert cands, "fixture should contain a VWAP-trend short"
    end, sym = cands[0]
    b = Broker(raw5=raw)
    b.now = end.astimezone(timezone.utc) + timedelta(minutes=1)
    with patched(b):
        out = _tick(T, b, "bot.json")
        ent = [a for a in out["actions"] if a["kind"] == "entry" and a["sym"] == sym]
        assert ent and ent[0]["side"] == "short" and ent[0]["method"] == "vwt", out["actions"]
        assert b.pos[sym]["qty"] < 0
        parent = next(o for o in b.orders if o["symbol"] == sym and o.get("legs"))
        assert parent["side"] == "sell" and all(l["side"] == "buy" for l in parent["legs"])
        stop = float(next(l["stop_price"] for l in parent["legs"] if l["type"] == "stop"))
        assert stop > float(parent["filled_avg_price"])
        b.now = b.now.astimezone(S.ET).replace(hour=15, minute=56).astimezone(timezone.utc)
        out = _tick(T, b, "bot.json")
    assert sym not in b.pos, "covered by the close"
    assert any(a["kind"] == "exit" and "COVER" in a["msg"] for a in out["actions"])
    tr = [t for t in out["trades"] if t["sym"] == sym][0]
    assert tr["side"] == "short" and tr["method"] == "vwt"
    assert abs(tr["pnl"] - (tr["entry"] - tr["exit"]) * tr["qty"]) < 1e-6
    by = {m["key"]: m for m in out["methods"]}
    assert by["vwt"]["stats"]["trades"] >= 1 and abs(by["vwt"]["alloc"] - 0.05) < 1e-9


def test_intraday_15_minute_method_acts_on_completed_15_minute_bars():
    os.chdir(tempfile.mkdtemp())
    names = ["AAA", "BBB", "CCC", "DDD"]
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.0002 * (i - 1), vol=0.002) for i, s in enumerate(names)}
    raw["SPY"] = intraday_rows("SPY", 40, seed=99)
    T = _load("trader", BOT_STRATEGY="bbmr")
    assert T.TF["bbmr"] == 15
    spy15 = S.add_indicators(S.to_bars(S.resample(raw["SPY"], 15), 15))
    m = T.MS["bbmr"]
    m.spy = spy15
    cands = sorted((b["end"], s) for s in names
                   for b in S.add_indicators(S.to_bars(S.resample(raw[s], 15), 15))[-26 * 6:]
                   if b["end"].time() < S.dtime(15, 0) and m.decide(b, s))
    assert cands, "fixture should contain a 15-minute Bollinger signal"
    end, sym = cands[-1]
    b = Broker(raw5=raw)
    with patched(b):
        b.now = (end - timedelta(minutes=5)).astimezone(timezone.utc) + timedelta(minutes=1)   # bar not complete
        out = _tick(T, b, "bot.json")
        assert not any(a["kind"] == "entry" and a["sym"] == sym for a in out["actions"])
        b.now = end.astimezone(timezone.utc) + timedelta(minutes=1)
        out = _tick(T, b, "bot.json")
    assert any(a["kind"] == "entry" and a["sym"] == sym and a["method"] == "bbmr" for a in out["actions"]), out["actions"]


def test_swing_trader_turn_of_month_with_holidays():
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 6, 2), date(2027, 3, 31))
    raw = {s: daily_rows(s, [d for d in cal if d <= date(2027, 2, 26)], seed=i) for i, s in enumerate(["SPY", "QQQ"])}
    T = _load("swing_trader", SWING_STRATEGY="tom")
    b = Broker(raw1d=raw, cal=cal)
    b.pos["AAPL"] = {"qty": 5, "avg": 200.0}
    with patched(b, clock=True):
        log = _swing_months(T, b, cal)
    _check_tom(log, cal, b)


def _swing_months(T, b, cal):
    log = []
    for d in [x for x in cal if date(2026, 11, 20) <= x <= date(2027, 2, 10)]:
        b.now = datetime(d.year, d.month, d.day, 9, 5, tzinfo=S.ET).astimezone(timezone.utc)
        out = _tick(T, b, "swing_bot.json")
        b.fill_open(d)
        log += [(d, a["msg"].split(": ", 1)[-1]) for a in out["actions"] if a["kind"] in ("entry", "exit")]
        b.now = datetime(d.year, d.month, d.day, 11, 0, tzinfo=S.ET).astimezone(timezone.utc)
        again = _tick(T, b, "swing_bot.json")
        assert not [a for a in again["actions"] if a["kind"] in ("entry", "exit")], ("acted twice", d)
    return log


def _check_tom(log, cal, b):
    month = lambda d: [x for x in cal if (x.year, x.month) == (d.year, d.month)]
    assert len(log) == 6, log
    for d, msg in log:
        days = month(d)
        assert (msg.startswith("BUY") and d == days[-1]) or (msg.startswith("SELL") and d == days[3]), (d, msg)
    assert date(2027, 1, 7) in [d for d, m in log if m.startswith("SELL")], "Jan 1 holiday shifts day 4 to Jan 7"
    assert "AAPL" in b.pos


def test_daily_bot_buys_the_year_end_and_never_more_than_it_may_hold_overnight():
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 6, 2), date(2027, 3, 31))
    falling = [{**r, "o": 900.0 - i, "h": 901.0 - i, "l": 899.0 - i, "c": 900.0 - i} for i, r in enumerate(daily_rows("SPY", cal))]
    T = _load("swing_trader")                                               # SPY far below its 200-day average
    full = 100_000 * T.ALLOC * T.MS["core"].cfg["max_notional_pct"]
    for room, want in ((None, full), (40_000, 40_000 * .97), (100, 0)):
        b = Broker(raw1d={"SPY": [r for r in falling if r["t"][:10] <= "2026-12-23"]}, cal=cal)
        b.now, real = datetime(2026, 12, 24, 8, 5, tzinfo=S.ET).astimezone(timezone.utc), b.call
        b.call = lambda m, u, *a, **k: {**real(m, u, *a, **k), "regt_buying_power": room} if u.endswith("/v2/account") and room else real(m, u, *a, **k)
        with patched(b, clock=True):
            out = _tick(T, b, "swing_bot.json")
        got = sum(int(o["qty"]) for o in b.orders)
        assert got == int(want // b.raw1d["SPY"][-1]["c"]) and all((o["time_in_force"], o["status"]) == ("day", "new") for o in b.orders), (room, got, out["actions"])
        assert out["schedule"] == {"buy_open": "2026-12-24", "sell_open": "2027-01-07"}


def test_daily_bot_sends_a_market_order_when_the_order_for_the_open_was_not_filled():
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 6, 2), date(2027, 3, 31))
    falling = [{**r, "o": 900.0 - i, "h": 901.0 - i, "l": 899.0 - i, "c": 900.0 - i} for i, r in enumerate(daily_rows("SPY", cal))]
    T = _load("swing_trader")

    def day(before_the_bell, ticks):
        """Ticks at the given ET times after an order at 08:05 that `before_the_bell` then changes -> its fate, how many were sent later."""
        b = Broker(raw1d={"SPY": [r for r in falling if r["t"][:10] <= "2026-12-24"]}, cal=cal)
        with patched(b, clock=True):
            for i, (h, m) in enumerate([(8, 5), *ticks]):
                b.now = datetime(2026, 12, 24, h, m, tzinfo=S.ET).astimezone(timezone.utc)
                out = _tick(T, b, "swing_bot.json")
                assert out["status"] == "trading day", out.get("error")
                if i == 0:
                    assert [(o["time_in_force"], o["status"]) for o in b.orders] == [("day", "new")]      # waits for the bell
                    before_the_bell(b)
        return b.orders[0]["status"], len(b.orders) - 1
    end = lambda status: lambda b: b.orders[0].update(status=status)
    rounds = [(9, 20), (9, 32), (9, 33), (9, 36), (9, 37), (9, 38), (15, 0)]
    assert day(lambda b: b.fill_open(date(2026, 12, 24)), rounds) == ("filled", 0)
    for status in ("expired", "rejected"):
        assert day(end(status), rounds[1:]) == (status, 1), status             # one market order right after the bell
    assert day(end("canceled"), rounds) == ("canceled", 0)                      # cancelled by hand: respected
    assert day(lambda b: None, rounds) == ("new", 0)                            # slow fill: still a live market order, no second one
    assert day(end("expired"), [(16, 5)]) == ("expired", 0)                     # nothing is sent once the market has closed


def test_swing_trader_runs_two_methods_with_separate_books():
    import picks as PK
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 3, 3), date(2027, 3, 31))
    hist = [d for d in cal if d <= date(2027, 1, 29)]
    raw = {s: daily_rows(s, hist, seed=i, drift=0.0008 * ((i % 9) - 4) / 4) for i, s in enumerate(PK.UNIVERSE + ["SPY", "QQQ"])}
    T = _load("swing_trader", SWING_STRATEGY="tom,picks", SWING_ALLOC="0.3")
    b = Broker(raw1d=raw, cal=cal)
    with patched(b, clock=True):
        for d in [x for x in cal if date(2026, 12, 21) <= x <= date(2027, 1, 8)]:       # one full turn of the month
            b.now = datetime(d.year, d.month, d.day, 9, 5, tzinfo=S.ET).astimezone(timezone.utc)
            out = _tick(T, b, "swing_bot.json")
            b.fill_open(d)
    by = {}
    for h in out["holdings"]:
        by.setdefault(h["method"], []).append(h)
    assert 5 <= len(by.get("picks", [])) <= 10, out["holdings"]
    assert {h["sym"] for h in by["picks"]} <= set(PK.UNIVERSE)
    syms = [h["sym"] for h in out["holdings"]]
    assert len(syms) == len(set(syms)), "two methods must never hold the same symbol"
    eq = 100_000
    assert all(h["qty"] * h["entry"] <= eq * 0.3 / 10 * 1.2 for h in by["picks"]), "picks sized on 30% / 10 slots"
    assert {m["key"] for m in out["methods"]} == {"tom", "picks"}
    assert any(t["method"] == "tom" for t in out["trades"]), "TOM completed a round trip in this window"


def test_swing_defaults_are_the_best_daily_model():
    T = _load("swing_trader", SWING_STRATEGY="", SWING_ALLOC="", INTRADAY_ALLOC="")
    assert T.KEYS == ["core"] and abs(T.ALLOC - 0.70) < 1e-9         # what the other bots and 5% cash leave
    T = _load("swing_trader", SWING_STRATEGY="tom,picks", SWING_ALLOC="", INTRADAY_ALLOC="0.2")
    assert abs(T.ALLOC - 0.30) < 1e-9                                 # split evenly per daily method
    for k in ("SWING_STRATEGY", "SWING_ALLOC", "INTRADAY_ALLOC"):
        os.environ.pop(k, None)


def test_day_breakdown_adds_up_to_the_account_change():
    T = _load("trader", BOT_STRATEGY="orb")
    now = datetime(2026, 12, 22, 19, 20, tzinfo=timezone.utc)
    T.now_utc = lambda: now
    trips = [{"t1": "2026-12-22T17:00:14Z", "pnl": 5.75}, {"t1": "2026-12-21T17:00:00Z", "pnl": 99.0}]
    positions = [{"symbol": "AMZN", "unrealized_intraday_pl": "-0.87"}, {"symbol": "GOOGL", "unrealized_pl": "-0.16"},
                 {"symbol": "SPY270122P00726000", "unrealized_intraday_pl": "41.0"}, {"symbol": "SPY", "unrealized_intraday_pl": "3"}]
    bd = T.day_breakdown(50.0, trips, positions, {"AMZN": {}, "GOOGL": {}})
    assert bd["intraday_realized"] == 5.75 and bd["intraday_open"] == -1.03 and bd["options_open"] == 41.0
    assert bd["other_open"] == 3.0 and abs(sum(bd.values()) - 50.0) < 1e-6
    here = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    try:                                                   # trades the other bots closed today count for them, not as "rest"
        T.write_json("swing_bot.json", {"trades": [{"t1": "2026-12-22T14:30:00Z", "pnl": 12.0}, {"t1": "2026-12-20T14:30:00Z", "pnl": 7.0}]})
        T.write_json("options_bot.json", {"trades": [{"t1": "2026-12-22T15:00:00Z", "pnl": -4.0}]})
        bd = T.day_breakdown(50.0, trips, positions, {"AMZN": {}, "GOOGL": {}})
        assert bd["daily_realized"] == 12.0 and bd["options_realized"] == -4.0 and abs(sum(bd.values()) - 50.0) < 1e-6
        assert not os.path.exists("swing_bot.json.tmp")
    finally:
        os.chdir(here)
    assert T.owner("SPY270122P00726000", {}) == "options" and T.owner("SPY", {}) == "other"
    # no small-bot report yet (first minute after a restart): the entry order's tag decides
    tagged = [{"symbol": "ZZA", "filled_qty": "0", "client_order_id": "sw-core-1"},
              {"symbol": "ZZA", "filled_qty": "5", "client_order_id": "ss-ZZA-1"},
              {"symbol": "SPY", "filled_qty": "9", "client_order_id": "sw-core-2"}]
    assert T.owner("ZZA", {}, tagged) == "small" and T.owner("SPY", {}, tagged) == "other"


def test_small_company_bot_trades_the_screen_top_ten_with_its_own_tags():
    os.chdir(tempfile.mkdtemp())
    names = ["AAA", "BBB", "CCC", "DDD"]
    raw = {s: intraday_rows(s, 40, seed=i, drift=0.0002 * (i - 1), vol=0.002) for i, s in enumerate(names)}
    raw["SPY"] = intraday_rows("SPY", 40, seed=99)
    with open("small_caps.json", "w") as fh:
        json.dump({"rows": [{"sym": s} for s in ["CCC", "AAA"]]}, fh)
    T = _load("trader", BOT_TAG="sc", BOT_OUT="small_intraday.json", BOT_UNIVERSE="smallcaps", MIN_PRICE="2",
              BOT_STRATEGY="vwt", INTRADAY_ALLOC="0.10")
    b = Broker(raw5=raw)
    spy = S.add_indicators(S.to_bars(raw["SPY"], 5))
    m = T.MS["vwt"]
    m.spy = spy
    end, sym = next((bb["end"], s) for s in ["CCC", "AAA"] for bb in S.add_indicators(S.to_bars(raw[s], 5))[-78 * 5:]
                    if bb["end"].time() < S.dtime(14, 0) and m.decide(bb, s))
    b.now = end.astimezone(timezone.utc) + timedelta(minutes=1)
    with patched(b):
        out = _tick(T, b, "small_intraday.json")
    assert out["universe"] == ["CCC", "AAA"] and "Small companies" in out["universe_source"]
    assert any(a["kind"] == "entry" and a["sym"] == sym for a in out["actions"]), out["actions"]
    assert all(o["client_order_id"].startswith("sc-") for o in b.orders if o.get("client_order_id"))
    for k in ("BOT_TAG", "BOT_OUT", "BOT_UNIVERSE", "MIN_PRICE", "BOT_STRATEGY", "INTRADAY_ALLOC"):
        os.environ.pop(k, None)
    _load("trader")


def test_small_profile_uses_5_minute_bars_and_the_tested_settings():
    T = _load("trader", BOT_PROFILE="small", BOT_TAG="sc")
    assert T.KEYS == list(S.SMALL_VARIANTS) and all(T.TF[k] == 5 for k in T.KEYS)
    assert T.MS["v3"].cfg["entry"] == "limit" and T.MS["orb"].cfg["daily_trend"] is True
    assert T.MS["orb"].cfg["rel_strength"] is True and T.MS["orb"].p.max_entries_per_day == 1
    for k in ("BOT_PROFILE", "BOT_TAG"):
        os.environ.pop(k, None)
    T = _load("trader")
    assert "bbmr" in T.KEYS and T.TF["bbmr"] == 15


def test_core_holds_spy_above_the_200_day_and_through_the_month_turn():
    import swing as W
    m = W.make("core")
    b = {"d": date(2026, 11, 13), "c": 101.0, "sma200": 100.0, "tdm": 10, "tdm_end": -9}
    assert m.signal(b, None) and m.exit(b, {}) is None
    low = {**b, "c": 99.0}
    assert m.signal(low, None) is None and m.exit(low, {}) == "below 200-day"
    for turn in ({"tdm_end": -2}, {"tdm_end": -1}, {"tdm": 1, "tdm_end": -20}, {"tdm": 2, "tdm_end": -19}):
        assert m.signal({**low, **turn}, None), turn                       # bought / kept for the turn
    assert m.exit({**low, "tdm": 3, "tdm_end": -18}, {})                   # sold at the open of session 4
    dec = lambda day, end: {**low, "d": date(2026, 12, day), "tdm": 17, "tdm_end": end}
    assert m.signal(dec(22, -7), None) is None                             # the year's last five sessions: bought at the
    assert all(m.signal(dec(23, e), None) for e in (-6, -5, -4, -3, -2))   # open of the fifth-last, kept in weak markets
    assert m.signal({**low, "d": date(2026, 11, 20), "tdm_end": -6}, None) is None
    T, cal = _load("swing_trader"), sessions(date(2026, 11, 2), date(2027, 2, 26))
    assert T.next_turn(cal, date(2026, 11, 12)) == {"buy_open": "2026-11-30", "sell_open": "2026-12-04"}
    assert T.next_turn(cal, date(2026, 12, 9)) == T.next_turn(cal, date(2026, 12, 29)) == {"buy_open": "2026-12-24", "sell_open": "2027-01-07"}


def test_small_swing_bot_buys_top_ten_keeps_its_band_and_stops():
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 6, 2), date(2026, 12, 11))
    names = [a + b for a in "ABCD" for b in "ABCDEFGHIJ"]
    flat = lambda px, ds: [{"t": f"{d}T05:00:00Z", "o": px, "h": px, "l": px, "c": px, "v": 1e6} for d in ds]
    raw = {s: flat(50.0, cal) for s in names}
    raw["SPY"] = [{**r, "c": 500 + i, "o": 500 + i} for i, r in enumerate(flat(500, cal))]
    T = _load("small_swing", SMALL_ALLOC="0.10", SMALL_WEAK="0")
    assert T.KEEP == 30 and T.WEAK == 0.0
    b = Broker(raw1d=raw, cal=cal)
    b.pos["AC"] = {"qty": 5, "avg": 50.0}                                  # held by someone else
    def tick(d, rows, hh=11, mm=0):
        with open("small_caps.json", "w") as fh:
            json.dump({"as_of_day": d.isoformat(), "rows": [{"sym": s} for s in rows]}, fh)
        b.now = datetime(d.year, d.month, d.day, hh, mm, tzinfo=S.ET).astimezone(timezone.utc)
        T.T.now_utc = lambda: b.now
        T.main()
        for o in b.orders:
            if o["status"] == "new" and (o["type"] != "stop" or b.price(o["symbol"]) <= float(o["stop_price"])):
                b.fill(o, b.price(o["symbol"]))
        out = json.load(open("small_swing.json"))
        assert out["status"] != "error" and "trades" in out, out.get("error")
        return out
    with patched(b):
        out = tick(cal[-4], names)
        assert out["status"] == "active" and out["trend"]["on"], out
        assert set(b.pos) == set(names[:10]) and b.pos["AC"]["qty"] == 5   # 9 bought, the foreign one untouched
        assert all(p["qty"] == 20 for s, p in b.pos.items() if s != "AC")  # $1,000 slots at $50
        acts = tick(cal[-4], names, 11, 1)["actions"]                      # one resting stop per name, 15% below entry
        assert len(acts) == 9 and all(a["kind"] == "protect" for a in acts), acts
        st = [o for o in b.orders if o["type"] == "stop"]
        assert {o["stop_price"] for o in st} == {"42.50"} and {o["time_in_force"] for o in st} == {"gtc"} and "AC" not in {o["symbol"] for o in st}
        assert not tick(cal[-4], names, 11, 2)["actions"]                  # nothing twice
        # next day: AA falls to rank 15 (kept), AB leaves the top 30 (sold); replacements only for free slots
        rows = [s for s in names if s not in ("AA", "AB")]
        rows.insert(14, "AA")
        rows.append("AB")
        assert not tick(cal[-3], rows, 9, 40)["actions"] and "AB" in b.pos  # the first hour is too expensive to trade in
        tick(cal[-3], rows)
        assert "AA" in b.pos and "AB" not in b.pos
        for r in raw["AD"]:
            if r["t"][:10] == cal[-2].isoformat():
                r.update(o=42.0, c=42.0)                                   # -16%
        out = tick(cal[-2], rows, 14, 0)
        assert "AD" not in b.pos                                           # sold by the resting stop itself
        n = len(b.pos)
        out = tick(cal[-2], rows, 14, 1)
        assert out["trades"][0]["sym"] == "AD" and out["trades"][0]["reason"] == "stop"
        assert len(b.pos) == n, "a slot freed by a stop refills the next session"
        tick(cal[-1], ["AD"] + [s for s in rows if s != "AD"])
        assert "AD" not in b.pos                                           # not rebought within a week of a stop
        for r in raw["SPY"][-3:]:
            r["c"] = 100.0
        os.remove("spy_trend.json")                                        # read once a day
        out = tick(cal[-1], rows, 11, 10)
        assert set(b.pos) == {"AC"} and len([a for a in out["actions"] if a["kind"] == "exit"]) >= 8
        # default: below the average it still trades, at half size, and does not dump what it holds
        T.WEAK, T.BLOCK_DAYS = 0.5, 0
        b.orders.clear()
        out = tick(cal[-1], rows, 11, 11)
        assert out["status"] == "active" and len(b.pos) >= 9 and all(p["qty"] == 10 or p["avg"] != 50 for s, p in b.pos.items() if s != "AC"), b.pos
        out = tick(cal[-1], rows, 11, 12)
        assert not [a for a in out["actions"] if a["kind"] == "exit"]
    os.environ.pop("SMALL_ALLOC", None)
    os.environ.pop("SMALL_WEAK", None)


def test_small_swing_bot_frees_the_place_of_a_stock_that_left_the_account():
    """A bought-out or renamed company disappears from the account without a sale: its place must not stay blocked."""
    os.chdir(tempfile.mkdtemp())
    cal = sessions(date(2025, 6, 2), date(2026, 12, 11))
    names = [a + b for a in "ABCD" for b in "ABCDEFGHIJ"]
    raw = {s: [{"t": f"{d}T05:00:00Z", "o": 50.0, "h": 50.0, "l": 50.0, "c": 50.0, "v": 1e6} for d in cal] for s in names}
    raw["SPY"] = [{**r, "c": 500 + i} for i, r in enumerate(raw["AA"])]
    T = _load("small_swing", SMALL_ALLOC="0.10")
    b = Broker(raw1d=raw, cal=cal)

    def tick(d, hh, mm=0, without=()):
        with open("small_caps.json", "w") as fh:
            json.dump({"as_of_day": d.isoformat(), "rows": [{"sym": s} for s in names if s not in without]}, fh)
        b.now = datetime(d.year, d.month, d.day, hh, mm, tzinfo=S.ET).astimezone(timezone.utc)
        T.T.now_utc = lambda: b.now
        T.main()
        for o in b.orders:
            if o["status"] == "new" and o["type"] == "market":
                b.fill(o, b.price(o["symbol"]))
        return json.load(open("small_swing.json"))
    with patched(b):
        tick(cal[-3], 11)
        tick(cal[-3], 11, 1)                                               # ten stocks with their stops
        assert set(b.pos) == set(names[:10])
        del b.pos["AC"]                                                    # the company is gone, and Alpaca cancels its stop
        for o in b.orders:
            if o["symbol"] == "AC" and o["type"] == "stop":
                o["status"] = "canceled"
        out = tick(cal[-2], 11, 5, ["AC"])
        assert list(out["gone"]) == ["AC"] and "AC" not in {p["sym"] for p in out["positions"]}
        assert len(b.pos) == 10 and names[10] in b.pos                     # the next one in the ranking takes its place
        b.pos = {"XX": {"qty": 1, "avg": 50.0}}               # an answer that misses everything is not believed
        n = len(b.orders)
        for o in b.orders:
            o["status"] = "canceled" if o["status"] == "new" else o["status"]
        out = tick(cal[-1], 11, 0, ["AC"])
        assert not out.get("gone") and not [o for o in b.orders[n:] if o["side"] == "buy"]
    os.environ.pop("SMALL_ALLOC", None)


def test_every_stock_bot_uses_the_same_spy_average():
    os.chdir(tempfile.mkdtemp())
    import common
    import swing as W
    cal = sessions(date(2025, 6, 2), date(2026, 12, 11))
    raw = {"SPY": [{"t": f"{d}T05:00:00Z", "o": 500.0, "h": 500.0, "l": 500.0, "c": 500.0 + (i == len(cal) - 2), "v": 1e6} for i, d in enumerate(cal)]}
    b = Broker(raw1d=raw, cal=cal)
    now = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)
    with patched(b):
        t = common.spy_trend(now)
        assert t["on"] is True and t["spy"] == 501.0 and t["ma200"] == round(500 + 1 / 200, 2)         # the running day does not count
        raw["SPY"][-1]["c"] = 400.0
        assert common.spy_trend(now) == t and common.spy_trend(now + timedelta(days=3))["on"] is False   # once a day
        O = _load("options_trader", OPT_STRATEGY="")
        O.O.cboe_vix = lambda: {}
        O.now_utc = lambda: now + timedelta(days=3)
        assert O.gate_today()["trend"] is False
    core, bar = W.make("core"), {"tdm": 9, "tdm_end": -9, "d": date(2026, 9, 14), "c": 100.0, "sma200": 101.0}
    assert not core._want(bar) and core._want({**bar, "above200": True}) and not core._want({**bar, "c": 102.0, "above200": False})
    rows = [{"t": f"{d}T05:00:00Z", "o": 1, "h": 1, "l": 1, "c": 1 + (i % 2), "v": 1} for i, d in enumerate(cal[:202])]
    marked = W.mark_plain([{"d": d} for d in cal[:203]], rows)
    assert [x["above200"] for x in marked[197:]] == [None, None, True, False, True, None]


def test_small_intraday_bot_skips_names_the_multi_day_bot_holds():
    os.chdir(tempfile.mkdtemp())
    json.dump({"rows": [{"sym": f"S{i}"} for i in range(14)]}, open("small_caps.json", "w"))
    json.dump({"positions": [{"sym": "S0", "managed": True}, {"sym": "S3", "managed": True}], "trades": []}, open("small_swing.json", "w"))
    T = _load("trader", BOT_TAG="sc", BOT_UNIVERSE="smallcaps", BOT_PROFILE="small")
    assert T.universe()[0] == ["S1", "S2"] + [f"S{i}" for i in range(4, 12)]
    assert T.owner("S3", {}) == "small" and T.owner("SPY", {}) == "other"
    for k in ("BOT_TAG", "BOT_UNIVERSE", "BOT_PROFILE"):
        os.environ.pop(k, None)
    _load("trader")


def test_small_intraday_bot_switches_to_todays_busiest_openings():
    os.chdir(tempfile.mkdtemp())
    usual = {f"N{i}": 2000 for i in range(14)}
    json.dump({"rows": [{"sym": "HOLD"}], "market": {"lists": {"day": ["D1", "D2"]}, "usual_open": usual}}, open("small_caps.json", "w"))
    json.dump({"positions": [{"sym": "N13", "managed": True}], "trades": []}, open("small_swing.json", "w"))
    T = _load("trader", BOT_TAG="sc", BOT_UNIVERSE="smallcaps", BOT_PROFILE="small")
    assert T.MS["v3"].p.max_entries_per_day == 1
    calls, clock = [], {"t": datetime(2026, 12, 24, 9, 33, tzinfo=S.ET)}
    old = T.A.bars, T.now_utc
    T.A.bars = lambda syms, tf, start, end=None, **kw: calls.append((start, end)) or {f"N{i}": [{"v": 1000 * (i + 1) if i else 10}] for i in range(14)}
    T.now_utc = lambda: clock["t"].astimezone(timezone.utc)
    try:
        assert T.universe()[0] == ["D1", "D2"] and not calls                    # opening bar not finished yet
        clock["t"] = datetime(2026, 12, 24, 9, 36, tzinfo=S.ET)
        first = T.universe()[0]
        assert first == [f"N{i}" for i in range(12, 2, -1)]                     # busiest first, without the name already held
        clock["t"] = datetime(2026, 12, 24, 12, 0, tzinfo=S.ET)
        assert T.universe()[0] == first and calls == [("2026-12-24T14:30:00Z", "2026-12-24T14:34:00Z")]     # fixed for the day
        clock["t"] = datetime(2026, 12, 28, 9, 0, tzinfo=S.ET)
        assert T.universe()[0] == ["D1", "D2"]                                  # a new day starts over
    finally:
        T.A.bars, T.now_utc = old
        for k in ("BOT_TAG", "BOT_UNIVERSE", "BOT_PROFILE"):
            os.environ.pop(k, None)
        _load("trader")


def test_live_history_is_long_enough_for_the_daily_trend_filter():
    T = _load("trader")
    raw, old, now = {"AAA": intraday_rows("AAA", 60, seed=1), "SPY": intraday_rows("SPY", 60, seed=2)}, T.A.bars, None
    now = S.to_bars(raw["AAA"], 5)[-1]["end"].astimezone(timezone.utc)
    T.A.bars = lambda syms, tf, start, **kw: {s: [r for r in raw[s] if r["t"] >= start] for s in syms}
    try:
        assert T.load_series(["AAA"], now)[5]["AAA"][-1]["dtrend"] is not None
    finally:
        T.A.bars = old


def test_one_rejected_order_does_not_stop_the_scan_and_short_targets_stay_positive():
    os.chdir(tempfile.mkdtemp())
    names = ["AAA", "BBB", "CCC"]
    raw = {s: intraday_rows(s, 40, seed=1, vol=0.002) for s in names}       # identical paths: identical signals
    raw["SPY"] = intraday_rows("SPY", 40, seed=99)
    T = _load("trader", BOT_STRATEGY="drive")
    b = Broker(raw5=raw)
    m, sent = T.MS["drive"], []
    m.decide = lambda bar, s: "short"
    m.levels_side = lambda entry, bar, side: (entry * 1.01, -5.0)
    real = b.call
    def call(method, url, body=None, retries=3):
        if method == "POST":
            sent.append(body)
            if body["symbol"] == "AAA":
                raise T.A.AlpacaError(403, "asset is not shortable")
        return real(method, url, body, retries)
    b.call = call
    day = S.to_bars(raw["AAA"], 5)[-1]["end"].date()
    T.universe = lambda: (names, "test")
    at = datetime.combine(day, m.p.entry_start, S.ET)                       # the bar that closes as the window opens
    b.now = (at + timedelta(minutes=1)).astimezone(timezone.utc)
    m.window_end = lambda: S.dtime(15, 0)
    with patched(b):
        out = _tick(T, b, "bot.json")
    assert [x["symbol"] for x in sent][:2] == ["AAA", "BBB"], (sent, out.get("scanner"), out.get("error"))
    assert all(float(x["take_profit"]["limit_price"]) > 0 for x in sent)
    assert any(a["kind"] == "error" and "not shortable" in a["msg"] for a in out["actions"])
    os.environ.pop("BOT_STRATEGY", None)


def test_no_entry_while_buying_and_selling_prices_are_far_apart():
    os.chdir(tempfile.mkdtemp())
    raw = {s: intraday_rows(s, 40, seed=1, vol=0.002) for s in ("AAA", "SPY")}
    T = _load("trader", BOT_STRATEGY="drive")
    b, m = Broker(raw5=raw), T.MS["drive"]
    m.decide = lambda bar, s: "long"
    m.window_end = lambda: S.dtime(15, 0)
    T.universe = lambda: (["AAA"], "test")
    day = S.to_bars(raw["AAA"], 5)[-1]["end"].date()
    b.now = datetime.combine(day, S.dtime(11, 1), S.ET).astimezone(timezone.utc)
    b.gap = 0.004
    with patched(b):
        out = _tick(T, b, "bot.json")
        assert not b.orders and "0.40% apart" in out["scanner"][0]["action"], (out["scanner"], out["actions"])
        b.gap = 0.001
        out = _tick(T, b, "bot.json")
        assert [o["symbol"] for o in b.orders] == ["AAA"], out["scanner"]
    assert T.price_gap("AAA", b.now.astimezone(S.ET).replace(hour=9, minute=40)) is None      # nothing to compare with yet
    os.environ.pop("BOT_STRATEGY", None)


def test_half_day_positions_are_closed_before_the_early_close():
    T = _load("trader", BOT_STRATEGY="orb")
    assert T.last_flatten({"is_open": True, "next_close": "2026-12-24T13:00:00-05:00"}) == S.dtime(12, 55)
    assert T.last_flatten({"is_open": True, "next_close": "2026-12-23T16:00:00-05:00"}) == S.dtime(15, 55)
    t, methods, was = S.dtime, [S.make(k) for k in ("v3", "orb", "bbmr", "gapgo", "ldm")], T.FLATTEN_LAST
    try:
        T.FLATTEN_LAST = t(15, 55)
        assert [T.entry_end(m) for m in methods] == [m.window_end() for m in methods] == [t(15, 0), t(12, 0), t(15, 30), t(9, 35), t(15, 30)]
        T.FLATTEN_LAST = t(12, 55)                                  # no trade that has to be closed minutes later
        assert [T.entry_end(m) for m in methods] == [t(12, 5), t(11, 55), t(12, 35), t(9, 35), t(12, 30)]
    finally:
        T.FLATTEN_LAST = was
    T.FLATTEN_LAST, sold = S.dtime(12, 55), []
    T.exit_position = lambda pos, k, why: sold.append((pos["symbol"], why))
    e = {"AAA": {"method": "orb", "t0": "2026-12-24T15:30:00Z", "side": "long"}}
    at = lambda h, m: datetime(2026, 12, 24, h, m, tzinfo=S.ET).astimezone(timezone.utc)
    T.manage_positions([{"symbol": "AAA"}], e, {5: {}}, at(12, 50))
    assert sold == []
    T.manage_positions([{"symbol": "AAA"}], e, {5: {}}, at(12, 56))
    assert sold == [("AAA", "eod")]
    os.environ.pop("BOT_STRATEGY", None)


def test_five_minute_bots_are_paused_unless_switched_on():
    import subprocess
    import sys
    code = "import trader; print(trader.LIVE_ENTRIES)"
    for value, want in ((None, "False"), ("", "False"), ("off", "False"), ("on", "True")):
        env = {k: v for k, v in os.environ.items() if k != "INTRADAY_LIVE"} | ({} if value is None else {"INTRADAY_LIVE": value})
        r = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), env=env, capture_output=True, text=True)
        assert r.stdout.strip() == want, (value, r.stdout, r.stderr[-300:])
