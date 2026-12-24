"""Crypto bot: trades what the research tested, around the clock, with a resting stop and no double orders."""
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import crypto_signals as C
import crypto_trader as X
import research_crypto as R

NOW = datetime(2026, 12, 26, 3, 0, 20, tzinfo=timezone.utc)      # a Saturday night
PAIRS = ["BTC/USD", "ETH/USD", "SOL/USD"]


class Desk:
    """Tiny crypto broker: limit buys and market orders fill at the last price, stops rest; buy fee taken in coins."""

    def __init__(self):
        self.now, self.orders, self.pos, self.n, self.last, self.rest = NOW, [], {}, 0, {}, False
        self.bars = {}

    def call(self, method, url, body=None, retries=3):
        path = url.split("?")[0]
        if path.endswith("/v2/assets"):
            return [{"symbol": s, "tradable": True, "min_order_size": "0.0001", "min_trade_increment": "0.0001", "price_increment": "0.01"}
                    for s in PAIRS + ["USDT/USD", "ETH/BTC"]]
        if path.endswith("/crypto/us/bars"):
            return {"bars": {s: [r for r in v if X.T.ts(r["t"]) <= self.now] for s, v in self.bars.items()}}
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
            o = {**body, "id": str(self.n), "status": "new", "submitted_at": self.now.isoformat(), "filled_qty": "0"}
            self.orders.append(o)
            if body["side"] == "sell":
                assert float(body["qty"]) <= self.pos[body["symbol"]] + 1e-12, "cannot sell more than is held"
            if body["type"] != "stop_limit" and not self.rest:
                o.update(status="filled", filled_qty=body["qty"], filled_avg_price=str(self.last[body["symbol"]]), filled_at=self.now.isoformat())
                q = float(body["qty"])
                self.pos[body["symbol"]] = self.pos.get(body["symbol"], 0) + (q * (1 - C.TAKER) if body["side"] == "buy" else -q)
                if self.pos[body["symbol"]] < 1e-3:
                    self.pos.pop(body["symbol"])
            return o
        if path.endswith("/v2/orders"):
            return [o for o in self.orders if o["status"] in X.LIVE] if "status=open" in url else list(reversed(self.orders))
        raise AssertionError(url)


def _setup():
    os.chdir(tempfile.mkdtemp())
    d, rng = Desk(), np.random.default_rng(3)
    t0 = int(NOW.replace(hour=0, minute=0, second=0).timestamp()) - 36 * 86400
    n = (int(NOW.timestamp()) - t0) // 300 + 600
    for i, s in enumerate(PAIRS):
        c = (100 + 50 * i) * np.exp(np.cumsum(rng.normal(0.00004, 0.0006, n)))
        d.bars[s] = [{"t": datetime.fromtimestamp(t0 + 300 * k, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": float(c[max(k - 1, 0)]),
                      "h": float(max(c[k], c[max(k - 1, 0)])) * 1.0002, "l": float(min(c[k], c[max(k - 1, 0)])) * 0.9998, "c": float(c[k]), "v": 5.0} for k in range(n)]
        d.last[s] = float(c[(int(NOW.timestamp()) - t0) // 300 - 1])
    A.call, X.T.now_utc = d.call, lambda: d.now
    return d


def _tick(d, enter=None, leave=None):
    """One run; `enter` / `leave` force the signal of that coin on the last completed bar."""
    real = C.signals

    def forced(x, tf):
        out, ok = real(x, tf)
        en, ex, sd = out[X.RULE["method"]]
        e = int(np.argmax(np.isnan(x[:, 3]))) - 1
        coin = next(s for s in PAIRS if abs(x[e, 3] - next(r["c"] for r in reversed(d.bars[s]) if X.T.ts(r["t"]) + timedelta(minutes=5) <= d.now)) < 1e-9)
        en, ex = np.zeros_like(en), np.zeros_like(ex)
        en[e], ex[e] = coin == enter, coin == leave
        out[X.RULE["method"]] = (en, ex, np.full(len(en), 0.05))
        return out, np.ones(len(ok), bool)
    C.signals = forced
    try:
        X.main()
    finally:
        C.signals = real
    r = json.load(open("crypto_bot.json"))
    assert r["status"] == "active", r.get("error")
    return r


def test_buys_once_protects_and_sells_on_the_signal():
    keep, clock = A.call, X.T.now_utc
    try:
        d = _setup()
        r = _tick(d)
        assert not r["actions"] and len(r["scanner"]) == 3 and not r["curve"]                      # list ranked, no signal
        r = _tick(d, enter="ETH/USD")
        assert [a["kind"] for a in r["actions"]] == ["entry"] and set(d.pos) == {"ETH/USD"}
        assert abs(d.pos["ETH/USD"] * d.last["ETH/USD"] - 100000 * X.ALLOC / C.SLOTS) < 20           # one slot
        d.now += timedelta(seconds=60)
        r = _tick(d, enter="ETH/USD")                                                              # same bar: no second buy
        assert [a["kind"] for a in r["actions"]] == ["protect"]
        st = [o for o in d.orders if o["type"] == "stop_limit"]
        assert len(st) == 1 and abs(float(st[0]["stop_price"]) / r["positions"][0]["entry"] - 0.95) < 1e-3
        assert not _tick(d)["actions"]
        d.now += timedelta(minutes=X.RULE["tf"])
        r = _tick(d, leave="ETH/USD")
        assert not d.pos and st[0]["status"] == "canceled" and r["trades"][0]["reason"] == "signal"
        t = r["trades"][0]
        cost = t["entry"] * t["qty"]
        assert -0.0055 < t["pnl"] / cost < -0.003, t                                               # flat price: only fees
        assert len(r["curve"]) >= 2 and r["stats"]["trades"] == 1
    finally:
        A.call, X.T.now_utc = keep, clock


def test_unfilled_entry_is_cancelled_and_positions_end_after_a_day():
    keep, clock = A.call, X.T.now_utc
    try:
        d = _setup()
        d.rest = True
        _tick(d, enter="SOL/USD")
        assert d.orders[0]["status"] == "new"
        d.now += timedelta(minutes=X.RULE["tf"])
        _tick(d)
        assert d.orders[0]["status"] == "canceled" and not d.pos
        d.rest = False
        _tick(d, enter="SOL/USD")
        assert set(d.pos) == {"SOL/USD"}
        d.now += timedelta(hours=24)
        r = _tick(d)
        assert not d.pos and r["trades"][0]["reason"] == "time"
    finally:
        A.call, X.T.now_utc = keep, clock


def test_live_signals_match_the_research_on_a_shorter_history():
    rng = np.random.default_rng(5)
    n = 80 * C.DAY
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.0015, n)))
    o = np.r_[c[0], c[:-1]]
    x = np.stack([o, np.maximum(o, c) * 1.0003, np.minimum(o, c) * 0.9997, c, rng.random(n)], 1)
    k = 45 * C.DAY                                                                                 # the bot sees 35 days
    live = x[k:].copy()
    end = len(live) - 100                                                                          # the rest of today is unknown
    live[end:, :4], live[end:, 4] = np.nan, 0.0
    a, b = C.signals(x, 5), C.signals(live, 5)
    m = 32 * C.DAY
    for name in a[0]:
        for i in (0, 1):
            diff = (a[0][name][i][k + m:k + end] != b[0][name][i][m:end]).mean()
            assert diff < 0.001, (name, i, diff)
    assert (a[1][k + m:k + end] == b[1][m:end]).all()


def test_walk_fills_next_open_and_charges_both_sides():
    x = np.array([[10, 10, 10, 10, 1]] * 3 + [[11, 12, 10.9, 12, 1], [12, 12, 12, 12, 1], [13, 13, 13, 13, 1]] + [[13, 13, 13, 13, 1]] * 300, float)
    en, ex = np.zeros(len(x), bool), np.zeros(len(x), bool)
    en[2], ex[4] = True, True
    tr = R.walk(x, en, ex, np.full(len(x), 0.05), 5, 0.0025, 0.0025, False, 0, len(x))
    assert len(tr) == 1 and tr[0][0] == 5 and abs(tr[0][2] - (13 / 11 - 1)) < 1e-12
    assert abs(tr[0][1] - (13 / 11 * 0.9975 ** 2 - 1)) < 1e-12
