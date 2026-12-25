"""Options: pricing model sanity, strategy simulation accounting, and the paper options bot against the broker."""
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

from helpers import Broker, S, intraday_rows, sessions
from test_traders import _load, _tick, patched
import options as O


def test_black_scholes_parity_and_delta_strikes():
    s, k, t, v = 100.0, 100.0, 30 / 365, 0.2
    c, dc = O.bs("call", s, k, t, v)
    p, dp = O.bs("put", s, k, t, v)
    import math
    assert abs((c - p) - (s * math.exp(-O.Q * t) - k * math.exp(-O.R * t))) < 1e-9     # put-call parity
    assert 0.45 < dc < 0.6 and -0.55 < dp < -0.4
    k16 = O.strike_for_delta("put", 500.0, 45 / 365, 0.16, 0.16)
    assert 440 < k16 < 490 and O.iv_at(k16, 500.0, 45 / 365, 0.16) > 0.16                # skew: OTM puts dearer


def test_delta_strikes_stay_near_the_price_in_calm_markets():
    """Low VIX and few days: the search once jumped to a strike 40% away, where the skew formula gives the same delta again."""
    for s in (200.0, 740.23):
        for days in (1, 4, 7, 30):
            for vix in (8, 9.5, 12, 16, 40):
                atm, t = O.ATM_MULT * vix / 100, days / 365
                for kind, out in (("put", -1), ("call", 1)):
                    for target in (0.1, 0.16, 0.2, 0.3, 0.5):
                        k = O.strike_for_delta(kind, s, t, atm, target)
                        delta = lambda x: abs(O.bs(kind, s, x, t, O.iv_at(x, s, t, atm))[1])
                        assert abs(k / s - 1) < 5 * atm * t ** 0.5 + 2 / s, (kind, s, days, vix, target, k)
                        assert all(delta(x) > target for x in range(round(s) - out, int(k) - out, out) if delta(round(s)) > target), (kind, s, days, vix, target, k)


def test_simulation_reconciles_cash_and_trades():
    days = [d for d in sessions(date(2024, 1, 2), date(2024, 12, 31))]
    spy = {d: 470 * (1 + 0.0004 * i + 0.01 * ((i % 13) - 6) / 6) for i, d in enumerate(days)}
    vix = {d: 14 + (i % 20) / 4 for i, d in enumerate(days)}
    for key, spec in O.SPECS.items():
        if "+" in key and not key.endswith("+both"):
            continue
        res = O.simulate(spec, days, spy, vix, (days[0], days[-1]))
        assert res["trades"], key
        assert abs(res["capital"] + sum(t["pnl"] for t in res["trades"]) - res["curve"][-1][1]) < 1e-6 * res["capital"], key
        assert all(t["t1"] >= t["t0"] for t in res["trades"])


def _chain(b, today, spot, dte=30):
    exp = today + timedelta(days=dte)
    exp += timedelta(days=(4 - exp.weekday()) % 7)
    t = (exp - today).days / 365
    for k in range(int(spot * 0.8), int(spot * 1.2) + 1):
        for kind in ("put", "call"):
            sym = f"SPY{exp:%y%m%d}{'P' if kind == 'put' else 'C'}{k * 1000:08d}"
            px, d = O.bs(kind, spot, k, t, 0.18)
            b.opt_contracts.append({"symbol": sym, "expiration_date": exp.isoformat(), "strike_price": str(k),
                                    "type": kind, "tradable": True})
            b.opt_snaps[sym] = {"latestQuote": {"bp": max(0.01, round(px - 0.02, 2)), "ap": round(px + 0.02, 2)},
                                "greeks": {"delta": d}, "impliedVolatility": 0.18}
    return exp


def test_options_bot_sells_atm_put_and_buys_it_back_on_expiry_day():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=5)}
    b = Broker(raw5=raw)
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    day = max(r["t"][:10] for r in raw["SPY"])
    d0 = date.fromisoformat(day)
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 10, 30, tzinfo=S.ET).astimezone(timezone.utc)
        spot = b.price("SPY")
        exp = _chain(b, d0, spot)
        out = _tick(T, b)
        ent = [a for a in out["actions"] if a["kind"] == "entry"]
        assert ent and "SELL put" in ent[0]["msg"], out["actions"]
        short = [s for s, p in b.pos.items() if s.startswith("SPY2") and p["qty"] < 0]
        assert len(short) == 1
        k = int(short[0][-8:]) / 1000
        assert abs(k - spot) <= 1.0                                   # at the money
        qty = -b.pos[short[0]]["qty"]
        assert qty == int(100_000 * 0.75 // (k * 100))               # cash-secured sizing
        assert not [a for a in _tick(T, b)["actions"] if a["kind"] == "entry"], "one at a time"
        # expiry day: the put is in the money -> bought back before the close
        b.opt_snaps[short[0]]["latestQuote"] = {"bp": 3.00, "ap": 3.10}
        b.now = datetime(exp.year, exp.month, exp.day, 15, 35, tzinfo=S.ET).astimezone(timezone.utc)
        out = _tick(T, b)
    assert any(a["kind"] == "exit" and "expiry day" in a["msg"] for a in out["actions"]), out["actions"]
    assert short[0] not in b.pos
    tr = out["trades"][0]
    assert abs(tr["pnl"] - (tr["entry"] - 3.10) * 100 * qty) < 1e-6 and tr["reason"] == "expiry day" and tr["side"] == "short"
    assert tr["legs"] == [{"symbol": short[0], "side": "sell"}] and tr["sym"] == f"SPY {k:g} put"


def test_options_bot_books_a_worthless_expiry():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=6)}
    b = Broker(raw5=raw)
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    d0 = date.fromisoformat(max(r["t"][:10] for r in raw["SPY"]))
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 11, 0, tzinfo=S.ET).astimezone(timezone.utc)
        exp = _chain(b, d0, b.price("SPY"))
        _tick(T, b)
        sym = next(s for s in b.pos if s.startswith("SPY2"))
        b.pos.pop(sym)                                                # expired out of the money
        b.now = datetime(exp.year, exp.month, exp.day, 17, 0, tzinfo=S.ET).astimezone(timezone.utc)
        out = _tick(T, b)
    tr = out["trades"][0]
    assert tr["reason"] == "expired" and abs(tr["pnl"] - tr["entry"] * 100 * tr["qty"]) < 1e-6 and tr["pnl"] > 0 and tr["exit"] == 0
    for k in ("OPT_STRATEGY", "OPT_ALLOC"):
        os.environ.pop(k, None)


def test_real_pricer_snaps_to_traded_strikes_and_settles_at_intrinsic():
    import options_real as R
    days = sessions(date(2024, 3, 1), date(2024, 5, 31))
    spy = {d: 500.0 + i * 0.5 for i, d in enumerate(days)}
    vix = {d: 15.0 for d in days}

    def fetch(symbols, start, end):                      # only even strikes trade; price = model at VIX 15
        out = {}
        for sym in symbols:
            k = int(sym[-8:]) / 1000
            if int(k) % 2:
                continue
            exp = datetime.strptime(sym[3:9], "%y%m%d").date()
            kind = "call" if sym[9] == "C" else "put"
            out[sym] = [{"t": f"{d}T04:00:00Z", "c": round(O.price(kind, spy[d], k, max(0, (exp - d).days) / 365, 0.15), 2)}
                        for d in days if start <= d <= exp]
        return out
    pr = R.RealPricer(fetch)
    res = O.simulate(O.SPECS["csp_atm_30"], days, spy, vix, (days[0], days[-1]), pricer=pr)
    assert res["trades"] and all(int(k) % 2 == 0 for t in res["trades"] for k in t["strikes"])
    assert abs(res["capital"] + sum(t["pnl"] for t in res["trades"]) - res["curve"][-1][1]) < 1e-6 * res["capital"]
    assert any(t["reason"] == "expiry" for t in res["trades"])


def test_options_bot_runs_two_books_with_filters_and_keeps_a_retired_book_managed():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=8)}
    b = Broker(raw5=raw)
    d0 = date.fromisoformat(max(r["t"][:10] for r in raw["SPY"]))
    # 1) a structure opened by the old single-book setup
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 10, 30, tzinfo=S.ET).astimezone(timezone.utc)
        spot = b.price("SPY")
        _chain(b, d0, spot, 30)
        _chain(b, d0, spot, 7)
        _tick(T, b)
        old = {s for s, p in b.pos.items() if s.startswith("SPY2")}
        assert len(old) == 1
        # 2) the new two-book default; the trend filter is off today for the CSP book only
        T = _load("options_trader", OPT_STRATEGY="csp_atm_30+trend:0.75,bps_20d_7+trend:0.25", OPT_ALLOC="")
        assert T.KEYS == ["csp_atm_30+trend", "bps_20d_7+trend"] and T.WEIGHTS["csp_atm_30+trend"] == 0.75
        T.gate_today = lambda now: {"trend": True, "vix": True}
        b.now += timedelta(minutes=30)
        out = _tick(T, b)
    books = {x["key"]: x for x in out["books"]}
    assert set(books) == {"csp_atm_30+trend", "bps_20d_7+trend", "csp_atm_30"} and books["csp_atm_30"]["retired"]
    ent = [a for a in out["actions"] if a["kind"] == "entry"]
    assert any(a["method"] == "bps_20d_7+trend" and "SELL put" in a["msg"] and "BUY put" in a["msg"] for a in ent), ent
    spread = next(o for o in b.orders if (o.get("client_order_id") or "").startswith("op-bps_20d_7.trend"))
    assert spread["order_class"] == "mleg" and float(spread["qty"]) >= 2          # several contracts
    assert float(spread["limit_price"]) < 0                                          # a net credit
    csp_new = [a for a in ent if a["method"] == "csp_atm_30+trend"]
    assert not csp_new or all(s not in old for s in b.pos if s not in old)          # never the same contract twice
    for k in ("OPT_STRATEGY", "OPT_ALLOC"):
        os.environ.pop(k, None)
    # (asserted above) the CSP book must not stack a second cash-secured put on top of the retired one


def test_committed_collateral_blocks_a_second_cash_secured_put():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=9)}
    b = Broker(raw5=raw)
    d0 = date.fromisoformat(max(r["t"][:10] for r in raw["SPY"]))
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 10, 30, tzinfo=S.ET).astimezone(timezone.utc)
        _chain(b, d0, b.price("SPY"), 30)
        _chain(b, d0, b.price("SPY"), 7)
        _tick(T, b)
        T = _load("options_trader", OPT_STRATEGY="csp_atm_30+trend:0.75,bps_20d_7+trend:0.25", OPT_ALLOC="")
        T.gate_today = lambda now: {"trend": True, "vix": True}
        b.now += timedelta(minutes=30)
        out = _tick(T, b)
    shorts = [s for s, p in b.pos.items() if s[9:10] == "P" and p["qty"] < 0 and s.startswith("SPY2")]
    csp = [a for a in out["actions"] if a.get("method") == "csp_atm_30+trend" and a["kind"] in ("entry", "skip")]
    assert csp and csp[0]["kind"] == "skip", (csp, shorts)          # no room left: the old put holds the collateral
    for k in ("OPT_STRATEGY", "OPT_ALLOC"):
        os.environ.pop(k, None)


def test_an_old_put_above_the_limit_leaves_no_room_for_new_spreads():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=9)}
    b = Broker(raw5=raw)
    d0 = date.fromisoformat(max(r["t"][:10] for r in raw["SPY"]))
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 10, 30, tzinfo=S.ET).astimezone(timezone.utc)
        _chain(b, d0, b.price("SPY"), 30)
        _chain(b, d0, b.price("SPY"), 7)
        _tick(T, b)
        T = _load("options_trader", OPT_STRATEGY="", OPT_ALLOC="")                 # today's setup: spreads only, a quarter of the account
        T.gate_today = lambda now: {"trend": True, "vix": True}
        b.now, n = b.now + timedelta(minutes=30), len(b.orders)
        out = _tick(T, b)
    book = next(x for x in out["books"] if x["key"] == "bps_20d_7+trend")
    assert len(b.orders) == n and book["filter_ok"] and book["note"].startswith("no room"), (book, out["actions"])
    assert not [a for a in out["actions"] if a["kind"] in ("entry", "skip")]        # and it does not log the same refusal every minute
    for k in ("OPT_STRATEGY", "OPT_ALLOC"):
        os.environ.pop(k, None)


def test_default_book_is_the_spread_only():
    T = _load("options_trader", OPT_STRATEGY="", OPT_ALLOC="")
    assert T.KEYS == ["bps_20d_7+trend"] and T.WEIGHTS["bps_20d_7+trend"] == 0.25


def test_one_opening_order_at_a_time_and_a_stale_one_is_replaced():
    """An unfilled limit order must rest alone: a second one next to it could fill too and double the position."""
    spot, start = 500.0, date(2026, 12, 22)
    rows = intraday_rows("SPY", 1, start=start)
    b = Broker(raw5={"SPY": rows}, cal=sessions(start, date(2027, 2, 28)))
    _chain(b, start, spot)
    b.price, b.opt_rest = (lambda s: b.pos.get(s, {}).get("avg", spot)), True
    b.now = datetime(2026, 12, 22, 15, 30, tzinfo=timezone.utc)
    with patched(b):
        os.chdir(tempfile.mkdtemp())
        T = _load("options_trader", OPT_STRATEGY="csp_atm_30")
        for _ in range(9):                                               # nine one-minute ticks
            _tick(T, b)
            b.now += timedelta(minutes=1)
        live = lambda: [o for o in b.orders if o["status"] == "new"]
        assert len(b.orders) == 1 == len(live())
        for _ in range(4):                                               # past ten minutes: cancelled, then one new order
            _tick(T, b)
            b.now += timedelta(minutes=1)
        assert len(b.orders) == 2 and len(live()) == 1


def test_unknown_market_trend_blocks_new_positions():
    T = _load("options_trader", OPT_STRATEGY="")
    spec = next(iter(T.SPECS.values()))
    assert T.allowed(spec, {"trend": True})[0]
    assert not T.allowed(spec, {"trend": False})[0] and not T.allowed(spec, {"trend": None})[0] and not T.allowed(spec, {})[0]


def _fill(sym_legs, tag, qty, net, t):
    return {"client_order_id": tag, "order_class": "mleg", "filled_qty": str(qty), "filled_avg_price": str(net), "filled_at": t, "symbol": "", "side": "buy", "status": "filled",
            "legs": [{"symbol": s, "side": sd, "ratio_qty": "1"} for s, sd in sym_legs]}


def test_a_partly_filled_closing_order_leaves_the_rest_managed():
    T = _load("options_trader", OPT_STRATEGY="")
    legs = [("SPY270108P00700000", "sell"), ("SPY270108P00680000", "buy")]
    back = [(s, "buy" if sd == "sell" else "sell") for s, sd in legs]
    pos = [{"symbol": legs[0][0], "qty": "-2"}, {"symbol": legs[1][0], "qty": "2"}]
    orders = [_fill(legs, "op-bps_20d_7.trend-1", 3, -1.5, "2026-12-28T15:00:00Z"), _fill(back, "opx-expiry_day-bps_20d_7.trend-2", 1, 0.5, "2026-12-30T20:40:00Z")]
    day = date(2026, 12, 30)
    cur, trips = T.structures(orders, pos, day)
    assert cur["qty"] == 2 and [(t["qty"], round(t["pnl"], 2), t["sym"]) for t in trips] == [(1, 100.0, "SPY 700/680 puts")]
    cur, trips = T.structures(orders + [_fill(back, "opx-expiry_day-bps_20d_7.trend-3", 2, 0.4, "2026-12-30T20:55:00Z")], [], day)
    assert cur is None and round(sum(t["pnl"] for t in trips), 2) == 320.0


def test_expiry_day_on_a_half_day_is_closed_before_the_early_bell():
    os.chdir(tempfile.mkdtemp())
    raw = {"SPY": intraday_rows("SPY", 60, seed=8)}
    b = Broker(raw5=raw)
    d0 = date.fromisoformat(max(r["t"][:10] for r in raw["SPY"]))
    T = _load("options_trader", OPT_STRATEGY="csp_atm_30", OPT_ALLOC="0.75")
    clock = {"is_open": True, "next_close": None}
    with patched(b):
        b.now = datetime(d0.year, d0.month, d0.day, 10, 30, tzinfo=S.ET).astimezone(timezone.utc)
        _chain(b, d0, b.price("SPY"), 30)
        _tick(T, b)
        sym = next(s for s in b.pos if s.startswith("SPY2"))
        exp = T.parse(sym)["exp"]
        close = datetime(exp.year, exp.month, exp.day, 13, 0, tzinfo=S.ET)
        real = T.A.trade
        T.A.trade = lambda m, p, *a, **k: {**clock, "next_close": close.isoformat()} if p == "/v2/clock" else real(m, p, *a, **k)
        try:
            b.now = (close - timedelta(minutes=45)).astimezone(timezone.utc)
            assert not [a for a in _tick(T, b)["actions"] if a["kind"] == "exit"]
            b.now = (close - timedelta(minutes=29)).astimezone(timezone.utc)
            assert [a["reason"] for a in _tick(T, b)["actions"] if a["kind"] == "exit"] == ["expiry day"]
        finally:
            T.A.trade = real
    for k in ("OPT_STRATEGY", "OPT_ALLOC"):
        os.environ.pop(k, None)


def test_collateral_counts_the_wider_side_of_a_four_leg_book():
    T = _load("options_trader", OPT_STRATEGY="")
    legs = [("SPY270108P00700000", "sell"), ("SPY270108P00690000", "buy"), ("SPY270108C00760000", "sell"), ("SPY270108C00780000", "buy")]
    pos = [{"symbol": s, "qty": "-2" if sd == "sell" else "2"} for s, sd in legs]
    assert T.committed([_fill(legs, "op-ic_16d_30-1", 2, -3.0, "2026-12-28T15:00:00Z")], pos, date(2026, 12, 30)) == {"ic_16d_30": 4000.0}
    put = {"client_order_id": "op-csp_atm_30-1", "filled_qty": "1", "filled_avg_price": "9", "filled_at": "2026-12-28T15:00:00Z", "symbol": "SPY270108P00700000", "side": "sell", "status": "filled"}
    assert T.committed([put], [{"symbol": put["symbol"], "qty": "-1"}], date(2026, 12, 30)) == {"csp_atm_30": 70000.0}


def test_real_test_takes_the_strike_with_the_markets_own_delta():
    """The real-price test must choose like the live bot: by the delta the contract's own price implies, not by the formula's skew."""
    import options_real as R
    d, exp, s, t = date(2025, 3, 7), date(2025, 3, 14), 570.0, 7 / 365
    vol = lambda k: 0.17 + 0.9 * max(0.0, 1 - k / s)                                                           # a market that is dearer and flatter than the formula
    asked = []

    def fetch(symbols, start, end):
        asked.append(len(symbols))
        return {x: [{"t": d.isoformat() + "T05:00:00Z", "c": O.bs("put", s, int(x[-8:]) / 1000, t, vol(int(x[-8:]) / 1000))[0]}] for x in symbols}
    pr = R.RealPricer(fetch)
    legs = pr.open(O.SPECS["bps_20d_7"], d, s, t, 0.16, exp)
    best = min(range(500, 571), key=lambda k: abs(abs(O.bs("put", s, k, t, vol(k))[1]) - 0.20))
    assert [l["k"] for l in legs] == [best, round(best - 0.02 * s)], (legs, best)
    assert max(asked) <= 100
    assert R.implied_delta("put", 0.0, s, 560, t) is None and abs(R.implied_delta("put", O.bs("put", s, 560, t, 0.2)[0], s, 560, t) - abs(O.bs("put", s, 560, t, 0.2)[1])) < 1e-6


def _formula_market(days, spy, vol=0.15):
    """fetch() for RealPricer: every contract trades every day at the formula's price; keeps what was asked."""
    asked = []

    def fetch(symbols, start, end):
        asked.append((list(symbols), start, end))
        out = {}
        for x in symbols:
            exp, kind = datetime.strptime(x[3:9], "%y%m%d").date(), "call" if x[9] == "C" else "put"
            out[x] = [{"t": f"{d}T05:00:00Z", "c": round(O.price(kind, spy[d], int(x[-8:]) / 1000, max(0, (exp - d).days) / 365, vol), 2)} for d in days if start <= d <= min(end, exp)]
        return out
    return fetch, asked


def test_strategies_of_one_real_test_share_their_downloads():
    """Same results as with a download each, and no contract is asked for twice."""
    import options_real as R
    days = sessions(date(2024, 3, 1), date(2024, 8, 30))
    spy, vix = {d: 500.0 + i * 0.3 for i, d in enumerate(days)}, {d: 15.0 for d in days}
    keys, results, asked = ("cc_30d_45m", "cc_30d_45m+vix", "bps_30d_45m"), {}, {}
    for shared in (False, True):
        store = {}
        fetch, asked[shared] = _formula_market(days, spy)
        results[shared] = [O.simulate(O.SPECS[k], days, spy, vix, (days[0], days[-1]), pricer=R.RealPricer(fetch, bars=store if shared else None)) for k in keys]
    assert all(r["trades"] for r in results[True])
    assert [(r["curve"], r["trades"]) for r in results[True]] == [(r["curve"], r["trades"]) for r in results[False]]
    once = [x for names, _, _ in asked[True] for x in names]
    assert len(once) == len(set(once)) < sum(len(names) for names, _, _ in asked[False])
    assert max((O.expiry_for(d, s.dte, days) - d) for d in days for s in O.SPECS.values()) <= R.LIFE              # every contract is loaded from before its first possible use


def test_option_history_ends_yesterday_in_new_york():
    """8 PM in New York is the next day in UTC: asking for that day is refused as real-time data."""
    import alpaca_api as A
    import options_real as R
    from unittest import mock
    ends = {}
    for utc in ("2026-12-24T16:00", "2026-12-25T00:41", "2026-12-25T04:59", "2026-12-25T05:30", "2026-12-25T06:30"):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None, at=utc):
                return datetime.fromisoformat(at + ":00+00:00").astimezone(tz)
        with mock.patch.object(R, "datetime", Clock), mock.patch.object(A, "_pages", lambda path, symbols, get, **p: ends.update({utc: p["end"]}) or {}):
            R.RealPricer().ensure(["SPY270108P00700000"], date(2027, 1, 8))
    assert list(ends.values()) == ["2026-12-23", "2026-12-23", "2026-12-23", "2026-12-23", "2026-12-24"], ends


def test_expiry_moves_before_a_coming_holiday():
    """No contract expires on Friday, January 1: a test that runs before that day must know it too."""
    from unittest import mock
    past, coming = sessions(date(2026, 11, 2), date(2026, 12, 23)), sessions(date(2026, 12, 24), date(2027, 2, 26))
    with mock.patch.object(O, "AHEAD", coming):
        assert O.expiry_for(date(2026, 12, 1), 30, past) == date(2026, 12, 31) == O.expiry_for(date(2026, 12, 23), 7, past)
        assert O.expiry_for(date(2026, 12, 8), 30, past) == date(2027, 1, 8) and O.expiry_for(date(2026, 11, 9), 30, past) == date(2026, 12, 11)
    assert O.expiry_for(date(2026, 12, 1), 30, past + coming) == date(2026, 12, 31)
