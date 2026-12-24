"""Offline fixtures: synthetic bars and an in-memory Alpaca paper broker. No network, no keys."""
from __future__ import annotations

import os

os.environ.setdefault("INTRADAY_LIVE", "on")            # the tests drive the 5-minute bots; live they are paused
import itertools
import math
import random
import sys
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import strategy as S  # noqa: E402


def utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def intraday_rows(sym, days, tf=5, seed=0, drift=0.0, start=date(2026, 1, 5), vol=0.0012):
    """Regular-session bars (ET) for `days` calendar days, Alpaca bar-dict format."""
    rnd, rows, p = random.Random(seed), [], 100.0
    for k in range(days):
        d = start + timedelta(days=k)
        if d.weekday() >= 5:
            continue
        t = datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET)
        while t.hour < 16:
            o = p
            p *= math.exp(rnd.gauss(drift, vol * math.sqrt(tf)))
            h, l = max(o, p) * (1 + abs(rnd.gauss(0, .0006))), min(o, p) * (1 - abs(rnd.gauss(0, .0006)))
            rows.append({"t": utc(t), "o": o, "h": h, "l": l, "c": p, "v": rnd.randint(1000, 9000)})
            t += timedelta(minutes=tf)
        p *= math.exp(rnd.gauss(0, 0.01))
    return rows


def sessions(a: date, b: date, holidays=frozenset({date(2026, 12, 25), date(2027, 1, 1)})):
    out, d = [], a
    while d <= b:
        if d.weekday() < 5 and d not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


def daily_rows(sym, dates, seed=0, drift=0.0003, vol=0.015):
    rnd, p, out = random.Random(seed), 100.0, []
    for d in dates:
        o = p * math.exp(rnd.gauss(0, vol / 3))
        p = o * math.exp(rnd.gauss(drift, vol))
        h, l = max(o, p) * (1 + abs(rnd.gauss(0, vol / 3))), min(o, p) * (1 - abs(rnd.gauss(0, vol / 3)))
        out.append({"t": f"{d.isoformat()}T05:00:00Z", "o": o, "h": h, "l": l, "c": p, "v": 1e6})
    return out


class Broker:
    """In-memory paper broker + market data. Patch `alpaca_api.call = broker.call`."""

    def __init__(self, raw5=None, raw1d=None, cal=None, cash=100_000.0, last_equity=None):
        self.raw5, self.raw1d, self.cal = raw5 or {}, raw1d or {}, cal or []
        self.now = datetime.now(timezone.utc)
        self.orders, self.pos, self.cash = [], {}, cash
        self.last_equity = last_equity
        self.ids = itertools.count(1)
        self.rest_limits = False          # True: limit entries rest unfilled
        self.opt_contracts, self.opt_snaps = [], {}   # options: contracts list, {OCC symbol: snapshot}
        self.opt_rest = False             # True: option limit orders rest unfilled
        self.gap = 0.0005                 # bid-ask gap of every stock

    # --- prices
    def last5(self, s):
        rows = [r for r in self.raw5.get(s, []) if _t(r) + timedelta(minutes=5) <= self.now]
        return rows[-1]["c"] if rows else None

    def day_bar(self, s, d):
        return next((r for r in self.raw1d.get(s, []) if r["t"][:10] == d.isoformat()), None)

    def price(self, s):
        p = self.last5(s)
        if p is None:
            b = self.day_bar(s, self.now.astimezone(S.ET).date())
            p = b["c"] if b else self.pos.get(s, {}).get("avg", 50.0)
        return p

    # --- orders
    def _new(self, body, **kw):
        o = {"id": str(next(self.ids)), "symbol": body["symbol"], "side": body["side"], "type": body.get("type"),
             "qty": body["qty"], "time_in_force": body.get("time_in_force"), "status": "new",
             "client_order_id": body.get("client_order_id", ""), "created_at": self.now.isoformat(),
             "submitted_at": self.now.isoformat(), "filled_at": None, "filled_qty": "0", "filled_avg_price": None,
             "legs": None}
        o.update(kw)
        return o

    def fill(self, o, px, when=None):
        o.update(status="filled", filled_qty=o["qty"], filled_avg_price=str(px),
                 filled_at=(when or self.now).isoformat().replace("+00:00", "Z"))
        q, s = float(o["qty"]), o["symbol"]
        p = self.pos.setdefault(s, {"qty": 0.0, "avg": px})
        d = q if o["side"] == "buy" else -q                     # signed: shorts are negative quantities
        if p["qty"] == 0 or (p["qty"] > 0) == (d > 0):          # opening or adding
            p["avg"] = (p["avg"] * abs(p["qty"]) + px * q) / (abs(p["qty"]) + q)
        p["qty"] += d
        self.cash -= px * d
        if abs(p["qty"]) < 1e-9:
            self.pos.pop(s)

    def fill_open(self, d):
        """Fill resting market orders at day `d`'s daily open."""
        for o in self.orders:
            if o["status"] == "new" and o["type"] == "market" and not o.get("legs"):
                b = self.day_bar(o["symbol"], d)
                if b:
                    self.fill(o, b["o"], datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET))

    def open_orders(self):
        live = ("new", "held", "accepted")
        return [o for o in self.orders if o["status"] in live or any(l["status"] in live for l in o.get("legs") or [])]

    # --- REST
    def call(self, method, url, body=None, retries=3):
        path = url.split("?")[0]
        q = dict(x.split("=", 1) for x in url.split("?")[1].split("&")) if "?" in url else {}
        if path.endswith("/v2/clock"):
            t = self.now.astimezone(S.ET)
            return {"is_open": t.weekday() < 5 and S.SESSION_OPEN <= t.time() < S.SESSION_CLOSE,
                    "next_open": utc(self.now + timedelta(days=1))}
        if path.endswith("/v2/calendar"):
            a, b = date.fromisoformat(q["start"]), date.fromisoformat(q["end"])
            return [{"date": d.isoformat(), "open": "09:30", "close": "16:00"} for d in self.cal if a <= d <= b]
        if "most-actives" in path:
            return {"most_actives": [{"symbol": s} for s in self.raw5]}
        if path.endswith("/v2/stocks/bars"):
            syms = q["symbols"].replace("%2C", ",").split(",")
            if q["timeframe"] == "1Day":
                today = self.now.astimezone(S.ET).date().isoformat()
                return {"bars": {s: [r for r in self.raw1d[s] if r["t"][:10] <= today] for s in syms if s in self.raw1d}}
            return {"bars": {s: [r for r in self.raw5[s] if _t(r) <= self.now] for s in syms if s in self.raw5}}
        if path.endswith("/v2/stocks/quotes"):
            return {"quotes": {q["symbols"]: [{"bp": 10.0, "ap": 10.0 * (1 + self.gap)}] * 3}}
        if "/trades/latest" in path:
            return {"trade": {"p": self.price(path.split("/")[-3])}}
        if path.endswith("/v2/account"):
            eq = self.cash + sum(p["qty"] * self.price(s) for s, p in self.pos.items())   # short qty < 0
            return {"equity": str(eq), "last_equity": str(self.last_equity or eq), "cash": str(self.cash),
                    "buying_power": str(self.cash * 2)}
        if path.endswith("/v2/positions"):
            return [{"symbol": s, "qty": str(p["qty"]), "side": "long" if p["qty"] > 0 else "short",
                     "avg_entry_price": str(p["avg"]),
                     "current_price": str(self.price(s)), "unrealized_pl": str((self.price(s) - p["avg"]) * p["qty"]),
                     "unrealized_plpc": str(self.price(s) / p["avg"] - 1)} for s, p in self.pos.items()]
        if "portfolio/history" in path:
            return {"timestamp": [1, 2], "equity": [100000, 100100]}
        if path.endswith("/v2/orders") and method == "GET":
            return self.open_orders() if q.get("status") == "open" else list(reversed(self.orders))
        if path.endswith("/v2/options/contracts"):
            lo, hi = q.get("expiration_date_gte", "0000"), q.get("expiration_date_lte", "9999")
            return {"option_contracts": [c for c in self.opt_contracts if lo <= c["expiration_date"] <= hi]}
        if "/v1beta1/options/snapshots/" in path:
            exp = q.get("expiration_date")
            lo, hi = q.get("expiration_date_gte"), q.get("expiration_date_lte")
            out = {}
            for sym, sn in self.opt_snaps.items():
                e = "20" + sym[3:5] + "-" + sym[5:7] + "-" + sym[7:9]
                if (exp and e != exp) or (lo and e < lo) or (hi and e > hi):
                    continue
                out[sym] = sn
            return {"snapshots": out}
        if path.endswith("/v2/orders") and method == "POST" and (body.get("order_class") == "mleg"
                                                                  or len(body.get("symbol", "")) > 10):
            legs = body.get("legs") or [{"symbol": body["symbol"], "side": body["side"], "ratio_qty": "1"}]
            o = self._new({"symbol": body.get("symbol", ""), "side": body.get("side", ""), "qty": body["qty"],
                           "client_order_id": body.get("client_order_id")}, type="limit",
                          limit_price=body.get("limit_price"), order_class=body.get("order_class", "simple"),
                          legs=[dict(l, status="new") for l in legs] if body.get("order_class") == "mleg" else None)
            self.orders.append(o)
            if not self.opt_rest:
                q_ = float(body["qty"])
                for l in legs:
                    p = self.pos.setdefault(l["symbol"], {"qty": 0.0, "avg": max(0.01, abs(float(body["limit_price"])))})
                    p["qty"] += q_ if l["side"] == "buy" else -q_
                    if abs(p["qty"]) < 1e-9:
                        self.pos.pop(l["symbol"])
                px = float(body["limit_price"])
                o.update(status="filled", filled_qty=body["qty"], filled_avg_price=str(px),
                         filled_at=self.now.isoformat().replace("+00:00", "Z"))
                for l in o.get("legs") or []:
                    l["status"] = "filled"
                self.cash += (-px if body.get("order_class") == "mleg" else (px if body["side"] == "sell" else -px)) * 100 * q_
            return o
        if path.endswith("/v2/orders") and method == "POST":
            if body.get("order_class") == "bracket":
                o = self._new(body, limit_price=body.get("limit_price"))
                opp = "sell" if body["side"] == "buy" else "buy"
                leg = lambda **kw: self._new({"symbol": body["symbol"], "side": opp, "qty": body["qty"]}, status="held", **kw)
                o["legs"] = [leg(type="limit", limit_price=body["take_profit"]["limit_price"]),
                             leg(type="stop", stop_price=body["stop_loss"]["stop_price"])]
                self.orders.append(o)
                if not (body.get("type") == "limit" and self.rest_limits):
                    self.fill(o, self.price(body["symbol"]))
                return o
            if body["side"] == "sell" and self.pos.get(body["symbol"], {}).get("qty", 0) > 0:      # like Alpaca: shares held by an open sell
                rest = sum(float(x["qty"]) for x in self.orders if x["symbol"] == body["symbol"] and x["side"] == "sell" and x["status"] == "new")
                if rest + float(body["qty"]) > self.pos[body["symbol"]]["qty"] + 1e-9:
                    import alpaca_api
                    raise alpaca_api.AlpacaError(403, "insufficient qty available for order")
            o = self._new(body, stop_price=body.get("stop_price"))
            self.orders.append(o)
            if body.get("type") == "stop":
                return o                                         # rests until the price reaches it
            if self.last5(body["symbol"]) is not None and self.now.astimezone(S.ET).time() >= S.SESSION_OPEN:       # before the bell it waits
                self.fill(o, self.price(body["symbol"]))
            return o
        if "/v2/orders/" in path and method == "DELETE":
            oid = path.rsplit("/", 1)[1]
            for o in self.orders:
                for x in [o] + (o.get("legs") or []):
                    if (x["id"] == oid or o["id"] == oid) and x["status"] in ("new", "held"):
                        x["status"] = "canceled"
            return None
        raise AssertionError(f"unmocked {method} {url}")


def _t(r):
    return datetime.fromisoformat(r["t"].replace("Z", "+00:00"))
