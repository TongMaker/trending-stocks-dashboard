"""Crypto bot: ranks and trades exactly what the study tested, with a resting stop and no double orders."""
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import common
import crypto_signals as C
import crypto_trader as X
import research_crypto as R

NOW = datetime(2026, 12, 26, 3, 0, 20, tzinfo=timezone.utc)      # a Saturday night
PAIRS = ["AAA/USD", "BBB/USD", "BTC/USD", "CCC/USD", "DDD/USD", "ETH/USD"]
RULE = {"kind": "rank", "score": "mom30", "N": 2, "keep": 3, "every": 1, "gate": "none", "stop": 0.15, "hold": 0}
BREAK = {"kind": "breakout", "n": 20, "hold": 7, "renew": True, "stop": 0.25}


class Desk:
    """Tiny crypto broker: buys and market sells fill at the last price, stops rest; the buy fee is taken in coins."""

    def __init__(self):
        self.now, self.orders, self.pos, self.n, self.last, self.rest, self.gap = NOW, [], {}, 0, {}, False, 0.001
        self.hours, self.t0 = {}, int(NOW.replace(hour=0, minute=0, second=0).timestamp()) - 140 * 86400

    def path(self, s, daily):
        """Hourly closes for 170 days that drift by `daily` a day (a little noise keeps the KPIs apart)."""
        rng = np.random.default_rng(PAIRS.index(s))
        c = 100 * np.exp(np.cumsum(daily / 24 + rng.normal(0, 0.002, 170 * 24)))
        self.hours[s] = c
        self.last[s] = float(c[(int(self.now.timestamp()) - self.t0) // 3600])

    def call(self, method, url, body=None, retries=3):
        path, args = url.split("?")[0], parse_qs(url.split("?")[-1])
        if path.endswith("/v2/assets"):
            return [{"symbol": s, "tradable": True, "min_order_size": "0.0001", "min_trade_increment": "0.0001", "price_increment": "0.01"}
                    for s in PAIRS + ["USDT/USD", "ETH/BTC"]]
        if path.endswith("/crypto/us/bars"):
            lo, hi = int(X.ts(args["start"][0]).timestamp()), int(self.now.timestamp())
            return {"bars": {s: [{"t": X.iso(self.t0 + 3600 * k), "o": c[k], "h": c[k] * 1.001, "l": c[k] * 0.999, "c": c[k], "v": 5.0}
                                 for k in range(max(0, (lo - self.t0) // 3600), (hi - self.t0) // 3600 + 1)]
                             for s, c in self.hours.items() if s in args["symbols"][0].split(",")}}
        if path.endswith("/latest/quotes"):
            return {"quotes": {s: {"ap": p * (1 + self.gap / 2), "bp": p * (1 - self.gap / 2)} for s, p in self.last.items()}}
        if path.endswith("/v2/account"):
            return {"equity": "100000", "cash": "90000", "non_marginable_buying_power": "90000"}
        if path.endswith("/v2/positions"):
            return [{"symbol": s.replace("/", ""), "qty": str(q), "qty_available": str(q), "current_price": str(self.last[s]), "asset_class": "crypto",
                     "market_value": str(q * self.last[s]), "unrealized_pl": "1.5"} for s, q in self.pos.items()]
        if method == "DELETE":
            next(o for o in self.orders if o["id"] == path.rsplit("/", 1)[1])["status"] = "canceled"
            return None
        if method == "POST":
            self.n += 1
            assert body["client_order_id"] not in {o["client_order_id"] for o in self.orders}, "Alpaca refuses a used order id"
            o = {**body, "id": str(self.n), "status": "new", "submitted_at": self.now.isoformat(), "filled_qty": "0"}
            self.orders.append(o)
            if body["side"] == "sell":
                assert float(body["qty"]) <= self.pos[body["symbol"]] + 1e-12, "cannot sell more than is held"
            if body["type"] != "stop_limit" and not self.rest:
                self.fill(o)
            return o
        if path.endswith("/v2/orders"):
            return [o for o in self.orders if o["status"] in X.LIVE] if "status=open" in url else list(reversed(self.orders))
        raise AssertionError(url)

    def fill(self, o):
        s, q = o["symbol"], float(o["qty"])
        o.update(status="filled", filled_qty=o["qty"], filled_avg_price=str(self.last[s]), filled_at=self.now.isoformat())
        self.pos[s] = self.pos.get(s, 0) + (q * (1 - C.TAKER) if o["side"] == "buy" else -q)
        if self.pos[s] < 1e-3:
            self.pos.pop(s)


@contextmanager
def desk(**rule):
    keep = A.call, common.now_utc, X.RULE, os.getcwd()
    os.chdir(tempfile.mkdtemp())
    d = Desk()
    for s, x in zip(PAIRS, (0.012, 0.009, 0.002, 0.001, -0.002, -0.004)):
        d.path(s, x)
    A.call, common.now_utc, X.RULE = d.call, lambda: d.now, {**RULE, **rule}
    try:
        yield d
    finally:
        A.call, common.now_utc, X.RULE = keep[:3]
        os.chdir(keep[3])


def tick(d):
    X.main()
    r = json.load(open("run/crypto.json"))
    assert r["status"] == "active", r.get("error")
    return r, [a["kind"] for a in r["actions"]]


def test_buys_the_top_coins_once_and_protects_them():
    with desk() as d:
        r, kinds = tick(d)
        assert kinds == ["entry", "entry"] and set(d.pos) == {"AAA/USD", "BBB/USD"}
        assert all(abs(q * d.last[s] - 100000 * X.ALLOC / 2) < 10 for s, q in d.pos.items())              # equal slots
        assert [x["sym"] for x in r["ranking"]][:2] == ["AAA/USD", "BBB/USD"] and len(r["ranking"]) == 6
        d.now += timedelta(seconds=60)
        r, kinds = tick(d)
        assert kinds == ["protect", "protect"]
        stops = [o for o in d.orders if o["type"] == "stop_limit"]
        assert all(abs(float(o["stop_price"]) / p["entry"] - 0.85) < 1e-3 for o, p in zip(sorted(stops, key=lambda o: o["symbol"]), sorted(r["positions"], key=lambda p: p["sym"])))
        d.now += timedelta(hours=5)
        r, kinds = tick(d)
        assert not kinds and [o["side"] for o in r["pending"]] == ["sell", "sell"] and r["universe"] == ["AAA/USD", "BBB/USD"], (r["pending"], r["universe"])


def test_sells_when_the_rank_is_lost_and_buys_the_next_coin():
    with desk() as d:
        tick(d)
        d.now += timedelta(minutes=1)
        tick(d)
        d.hours["BBB/USD"][(int(NOW.timestamp()) - d.t0) // 3600 + 1:] *= 0.6                            # collapses today
        d.now += timedelta(hours=10)
        d.last = {s: float(c[(int(d.now.timestamp()) - d.t0) // 3600]) for s, c in d.hours.items()}
        d.last["BBB/USD"] = 1000.0                                                                       # price fine, only the rank decides here
        assert not tick(d)[1]                                                                            # nothing changes inside the day
        d.now += timedelta(hours=14)
        r, kinds = tick(d)
        assert kinds == ["exit", "entry"] and "BBB/USD" not in d.pos and "AAA/USD" in d.pos and len(d.pos) == 2
        assert r["trades"][0]["sym"] == "BBB/USD" and r["trades"][0]["reason"] == "rank"


def test_a_stopped_coin_is_not_bought_back_the_same_day():
    with desk() as d:
        tick(d)
        d.now += timedelta(minutes=1)
        tick(d)
        o = next(o for o in d.orders if o["type"] == "stop_limit" and o["symbol"] == "AAA/USD")
        d.last["AAA/USD"] *= 0.84
        d.fill(o)
        d.now += timedelta(minutes=1)
        r, kinds = tick(d)
        assert not kinds and set(d.pos) == {"BBB/USD"} and r["trades"][0]["reason"] == "stop"             # slot stays empty until tomorrow
        t = r["trades"][0]
        assert abs(t["pnl"] / (t["entry"] * t["qty"]) - (0.84 * (1 - C.TAKER) ** 2 - 1)) < 1e-3           # both fees counted


def test_a_gap_through_the_stop_is_sold_at_the_market():
    with desk() as d:
        tick(d)
        d.now += timedelta(minutes=1)
        tick(d)
        d.last["AAA/USD"] *= 0.7                                                                         # past the stop-limit's own limit
        r, kinds = tick(d)
        assert kinds == ["exit"] and "AAA/USD" not in d.pos and r["trades"][0]["reason"] == "stop market"


def test_unfilled_buy_is_repeated_and_wide_prices_are_avoided():
    with desk() as d:
        d.rest = True
        tick(d)
        assert [o["status"] for o in d.orders] == ["new", "new"]
        d.now += timedelta(minutes=5)
        assert not tick(d)[1]                                                                            # still working: no second order
        d.now += timedelta(minutes=6)
        tick(d)
        d.rest = False
        d.now += timedelta(minutes=1)
        tick(d)
        assert set(d.pos) == {"AAA/USD", "BBB/USD"} and sum(o["status"] == "canceled" for o in d.orders) == 2
    with desk() as d:
        d.gap = 0.03
        r, kinds = tick(d)
        assert not kinds and not d.pos and "too wide" in r["ranking"][0]["note"]


def test_the_market_filter_sells_everything_and_blocks_buys():
    with desk(gate="BTC>50d") as d:
        tick(d)
        assert len(d.pos) == 2
        k = (int(NOW.timestamp()) - d.t0) // 3600
        d.hours["BTC/USD"][k + 1:] *= 0.5
        d.now += timedelta(days=1)
        d.last = {s: float(c[(int(d.now.timestamp()) - d.t0) // 3600]) for s, c in d.hours.items()}
        r, kinds = tick(d)
        assert kinds == ["exit", "exit"] and not d.pos and {t["reason"] for t in r["trades"]} == {"trend"}
        assert not r["filter"]["on"] and r["filter"]["btc"] < r["filter"]["average"]


def _to(d, day, hour=0, **moves):
    """Advance to `hour` of day `day` after NOW's day; moves = price factors from the first new hour on."""
    k = (int(d.now.timestamp()) - d.t0) // 3600 + 1
    for s, x in moves.items():
        d.hours[s + "/USD"][k:] *= x
    d.now = NOW.replace(hour=hour, minute=1, second=0) + timedelta(days=day)
    d.last = {s: float(c[(int(d.now.timestamp()) - d.t0) // 3600]) for s, c in d.hours.items()}


def test_breakout_buys_new_highs_and_leaves_after_seven_days_or_at_a_new_low():
    with desk(**{**BREAK, "stop": 0.5}) as d:
        for s in PAIRS:
            d.path(s, -0.004)                                                                            # all drift down: no new highs
        r, kinds = tick(d)
        assert not kinds and "new 20-day high" in r["ranking"][0]["note"] and r["ranking"][0]["to_high"] < 0
        _to(d, 1, AAA=1.3, CCC=1.3, DDD=1.3)                                                             # three breakouts, two slots
        r, kinds = tick(d)
        best = [x["sym"] for x in r["ranking"] if x["sym"][:3] in ("AAA", "CCC", "DDD")]
        assert kinds == ["entry", "entry"] and set(d.pos) == set(best[:2]) and "every slot" in next(x for x in r["ranking"] if x["sym"] == best[2])["note"]
        _to(d, 2)
        assert tick(d)[1] == ["protect", "protect"]
        _to(d, 4, **{best[0][:3]: 0.7})                                                                  # broke its 10-day low two days ago
        r, kinds = tick(d)
        assert kinds == ["exit"] and r["trades"][0]["reason"] == "low" and set(d.pos) == {best[1]}
        _to(d, 7, hour=23)
        assert not tick(d)[1]
        _to(d, 8)
        r, kinds = tick(d)
        assert kinds == ["exit"] and not d.pos and r["trades"][0]["reason"] == "time"


def test_the_live_rule_is_the_one_the_study_chose_and_rests_no_stop():
    live = {k: v for k, v in X.RULE.items() if k != "renew"}
    assert live == R.BASE and not X.RULE["renew"] and set(X.WEIGHTS) <= set(C.KPIS)
    with desk(**{**X.RULE, "gate": "none"}) as d:
        for s in PAIRS:
            d.path(s, -0.004)
        _to(d, 1, AAA=1.3)
        assert tick(d)[1] == ["entry"]
        _to(d, 2)
        r, kinds = tick(d)
        assert not kinds and r["positions"][0]["stop"] is None and not any(o["type"] == "stop_limit" for o in d.orders)


def test_a_new_breakout_on_the_last_day_extends_the_holding():
    for renew in (True, False):
        with desk(**{**BREAK, "renew": renew}) as d:
            for s in PAIRS:
                d.path(s, -0.004)
            _to(d, 1, AAA=1.3)
            tick(d)
            _to(d, 7)
            tick(d)
            _to(d, 8, AAA=1.2)                                                                           # jumps on its last day
            r, kinds = tick(d)
            assert kinds == ([] if renew else ["exit"]), (renew, kinds)
            if renew:
                _to(d, 14)
                assert not tick(d)[1]
                _to(d, 15)
                assert tick(d)[1] == ["exit"]
            else:                                                                                        # the study sells and buys it again
                d.now += timedelta(minutes=1)
                assert tick(d)[1] == ["entry"] and set(d.pos) == {"AAA/USD"}


def test_an_interrupted_first_download_continues_where_it_stopped():
    old = X.A.crypto_bars
    with desk() as d:
        asked = []

        def bars(g, tf, start, end=None, **kw):
            asked.append((tuple(g), start))
            if len(asked) == 2:
                raise A.AlpacaError(429, "too many requests")
            return old(g, tf, start, end)
        X.A.crypto_bars = bars
        try:
            pairs = PAIRS + ["EEE/USD", "FFF/USD"]                                                       # two groups; the second is refused
            try:
                X.load_hours(pairs, d.now)
                raise AssertionError("the refusal must be reported")
            except A.AlpacaError:
                pass
            H, t0 = X.load_hours(pairs, d.now)
            assert asked[2][0] == tuple(PAIRS) and X.ts(asked[2][1]) > d.now - timedelta(hours=4)        # known coins: last hours only
            assert asked[3][0] == ("EEE/USD", "FFF/USD") and np.isfinite(H[:6, :X.DAYS * 24, 3]).all()
        finally:
            X.A.crypto_bars = old


def test_live_ranking_equals_the_study_on_the_same_day():
    """The bot sees 130 days, the study years: scores, filter and choice must be the same."""
    rng = np.random.default_rng(5)
    n, syms = 400 * 24, ["BTC/USD"] + [f"C{i}/USD" for i in range(9)]
    m, rows = rng.normal(0, 0.005, n), []
    for i in range(len(syms)):
        c = 50 * np.exp(np.cumsum(m * (1 + i / 9) + rng.normal(0, 0.004 * (i > 0), n)))
        o = np.r_[c[0], c[:-1]]
        rows.append(np.stack([o, np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, c, rng.random(n) * 9], 1))
    H = np.stack(rows)
    full = C.build(C.days_of(H, 0), syms)
    t = 380
    t0 = int(datetime(X.EPOCH.year, X.EPOCH.month, X.EPOCH.day, tzinfo=timezone.utc).timestamp())         # day 0 = the study's first day
    live = np.full((len(syms), (X.DAYS + 1) * 24, 5), np.nan)
    live[:, :X.DAYS * 24] = H[:, (t - X.DAYS) * 24:t * 24]
    old = X.RULE, X.WEIGHTS
    try:
        X.WEIGHTS = {"mom7": 0.5, "calm": -0.2, "resid": 1.0, "liquid": 0.3}
        for v in ({"score": "fitted", "every": 1}, {"score": "mom90", "every": 5}, {"score": "prior", "every": 7}, {"kind": "breakout", "n": 10, "score": "liquid"}):
            for g in full["G"]:
                X.RULE = {**RULE, "gate": g, **v}
                keep, buy, F, S, _ = X.plan(live, t0 + (t - X.DAYS) * 86400, syms, ["C1/USD", "C5/USD"])
                k2, b2 = C.rule(X.RULE, full, C.scores(full, X.WEIGHTS), 0)(t, {2, 6})
                assert keep == {syms[i] for i in k2} and buy == [syms[i] for i in b2], (v, g)
                assert np.allclose(S[X.RULE["score"]][:, -1], C.scores(full, X.WEIGHTS)[X.RULE["score"]][:, t - 1], equal_nan=True)
    finally:
        X.RULE, X.WEIGHTS = old


def test_study_fills_at_the_open_charges_both_sides_and_stops():
    o = np.array([[10.0, 11, 12, 13], [20, 20, 20, 20]])
    h, l, c = o * 1.05, o * np.array([[1, 1, 1, 1], [1, 0.8, 1, 1]]), o.copy()
    bars, cost = (o, h, l, c, o), np.array([0.01, 0.01])
    eq, tr = R.simulate(bars, cost, lambda t, held: (({0}, [0]) if t < 3 else (set(), [])), 1, 0, 0, 1)
    assert len(tr) == 1 and tr[0][4] == 2 and abs(eq[-1] - 13 / 11 * 0.99 ** 2) < 1e-12                    # bought at 11, sold at 13
    eq, tr = R.simulate(bars, cost, lambda t, held: ({1}, [1] if t == 1 else []), 1, 0.1, 0, 1)
    assert tr[0][5] == "stop" and abs(eq[-1] - 0.9 * 0.99 ** 2) < 1e-12                                    # stop 10% below, same day


def test_a_coin_is_never_left_out_of_the_history():
    """Alpaca refused one coin's download on Dec 24 2026: it dropped out of the test, and the saved file kept the hole for good."""
    t0 = datetime.fromisoformat(R.START).replace(tzinfo=timezone.utc)
    asked, refuse = [], set()

    def bars(syms, tf, start, end, long=False):
        assert long, "a long download goes at a steady pace"
        a, z = (int((datetime.fromisoformat(t.replace("Z", "+00:00")) - t0).total_seconds()) // 3600 for t in (start, end))
        asked.append((syms[0], a))
        if syms[0] in refuse:
            raise A.AlpacaError(429, "too many requests")
        k = 100 + ["AAA/USD", "BBB/USD", "MKR/USD"].index(syms[0]) if syms[0] in ("AAA/USD", "BBB/USD", "MKR/USD") else None
        z = min(z, 24 * 400) if syms[0] == "MKR/USD" else z                                              # left Alpaca after 400 days
        return {syms[0]: [{"t": (t0 + timedelta(hours=i)).isoformat(), "o": k, "h": k, "l": k, "c": k, "v": 1} for i in range(a, z)]} if k else {}
    old, home = (A.trade, A.crypto_quotes, A.crypto_bars, R.time.sleep), os.getcwd()
    try:
        A.trade = lambda *a, **k: [{"symbol": s, "tradable": True} for s in ("AAA/USD", "BBB/USD")]
        A.crypto_quotes, A.crypto_bars, R.time.sleep = lambda syms: {s: {"ap": 1.001, "bp": 0.999} for s in syms}, bars, lambda s: None
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            refuse.add("BBB/USD")
            try:
                R.load()
                raise AssertionError("a coin was left out")
            except A.AlpacaError:
                assert not os.path.exists(R.CACHE)
            refuse.clear()
            syms, X1, _, _ = R.load()
            assert syms == ["AAA/USD", "BBB/USD", "MKR/USD"] and np.isfinite(X1[:2, :, 3]).all()
            with np.load(R.CACHE) as z:                                                                   # a file from before: one coin empty, one cut short
                X0, names = z["X"].copy(), z["syms"]
            X0[1], X0[0, -24 * 90:] = np.nan, np.nan
            np.savez_compressed(R.CACHE, X=X0, syms=names)
            asked.clear()
            _, X2, _, _ = R.load()
            first, n = dict(asked), X1.shape[1]
            assert np.array_equal(X1, X2, equal_nan=True) and first["BBB/USD"] == 0 and first["AAA/USD"] == n - 24 * 90 - 1 - 48 and first["MKR/USD"] == 24 * 400 - 1 - 48
    finally:
        os.chdir(home)
        A.trade, A.crypto_quotes, A.crypto_bars, R.time.sleep = old
