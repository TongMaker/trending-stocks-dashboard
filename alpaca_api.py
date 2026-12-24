"""Minimal Alpaca REST client (stdlib only).

Trading calls are hard-wired to the PAPER endpoint: this project can never place live (real-money) orders.
Keys come from ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DATA = "https://data.alpaca.markets"
PAPER = "https://paper-api.alpaca.markets"


class AlpacaError(RuntimeError):
    def __init__(self, status: int, msg: str):
        super().__init__(f"HTTP {status}: {msg}")
        self.status = status


def _headers() -> dict:
    return {"APCA-API-KEY-ID": os.environ.get("ALPACA_API_KEY_ID", ""),
            "APCA-API-SECRET-KEY": os.environ.get("ALPACA_API_SECRET_KEY", ""),
            "Accept": "application/json", "Content-Type": "application/json"}


def _q(params: dict) -> str:
    params = {k: v for k, v in params.items() if v is not None}
    return "?" + urllib.parse.urlencode(params) if params else ""


def call(method: str, url: str, body=None, retries: int = 3):
    data = json.dumps(body).encode() if body is not None else None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=_headers())
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and i < retries - 1:
                time.sleep(2 * (i + 1))
                continue
            raise AlpacaError(e.code, msg) from None
        except (urllib.error.URLError, TimeoutError):
            if i < retries - 1:
                time.sleep(2 * (i + 1))
                continue
            raise


def trade(method: str, path: str, body=None, **params):
    """Trading API call — always the paper endpoint."""
    return call(method, PAPER + path + _q(params), body)


def full_market() -> dict:
    """bars(..., **full_market()): prices and volumes of all exchanges together (SIP), as in every study, instead of the IEX exchange alone.
    The free plan has them once they are 15 minutes old: right for finished days, too late for the running price."""
    return {"feed": "sip", "end": (datetime.now(timezone.utc) - timedelta(minutes=17)).strftime("%Y-%m-%dT%H:%M:%SZ")}


_turn, _next = threading.Lock(), [0.0]


def patient(url: str, gap: float = 0.42, tries: int = 8):
    """One request of a long download: at most ~140 a minute over all threads (the live bots share Alpaca's limit), repeated for minutes when refused.
    In the end it fails instead of leaving something out: data with a hole looks like data."""
    for k in range(tries):
        with _turn:
            wait = _next[0] - time.time()
            _next[0] = max(time.time(), _next[0]) + gap
        if wait > 0:
            time.sleep(wait)
        try:
            return call("GET", url, retries=5)
        except Exception as e:
            if k == tries - 1 or getattr(e, "status", 429) in (400, 401, 403, 404, 422):
                raise
            print(f"asked again: {str(e)[:120]}", flush=True)
            time.sleep(10 + 10 * k)


def _pages(path: str, symbols, get, **params) -> dict:
    """All pages of a bars request -> {symbol: [bar, ...] oldest first}."""
    out, token = {}, None
    while True:
        j = get(DATA + path + _q({"symbols": ",".join(symbols), **params, "limit": 10000, "sort": "asc", "page_token": token}))
        for sym, rows in (j.get("bars") or {}).items():
            out.setdefault(sym, []).extend(rows)
        token = j.get("next_page_token")
        if not token:
            return out


def bars(symbols, timeframe: str, start: str, end: str | None = None, feed: str = "iex", adjustment: str = "split", long: bool = False) -> dict:
    """Historical bars of many stocks. long: part of a long download, see patient()."""
    get = patient if long else lambda url: call("GET", url)
    return _pages("/v2/stocks/bars", symbols, get, timeframe=timeframe, start=start, end=end, adjustment=adjustment, feed=feed)


def price_gap(sym: str, now) -> float | None:
    """Median gap between the best bid and ask of all exchanges 16 minutes ago, as a share of the price (the free plan has no
    newer quotes of the full market). None = no quotes."""
    z = lambda minutes: (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    j = call("GET", DATA + "/v2/stocks/quotes" + _q({"symbols": sym, "start": z(16.5), "end": z(16), "limit": 1000, "feed": "sip"}))
    g = sorted(q["ap"] / q["bp"] - 1 for q in (j.get("quotes") or {}).get(sym) or [] if q["ap"] >= q["bp"] > 0)
    return g[len(g) // 2] if g else None


def crypto_bars(symbols, timeframe: str, start: str, end: str | None = None, long: bool = False) -> dict:
    """Historical bars of many coins (pairs like "BTC/USD")."""
    get = patient if long else lambda url: call("GET", url, retries=6)
    return _pages("/v1beta3/crypto/us/bars", symbols, get, timeframe=timeframe, start=start, end=end)


def crypto_quotes(symbols) -> dict:
    """{pair: latest quote (ap, bp, as, bs, t)} from Alpaca's own book."""
    return call("GET", DATA + "/v1beta3/crypto/us/latest/quotes" + _q({"symbols": ",".join(symbols)})).get("quotes") or {}


def all_orders(after: str, nested: bool = False, pages: int = 20) -> list[dict]:
    """Every account order since `after`, newest first. All bots share one account and Alpaca returns 500 at a time."""
    got, until = {}, None
    for _ in range(pages):
        page = trade("GET", "/v2/orders", status="all", limit=500, after=after, direction="desc",
                     **({"nested": "true"} if nested else {}), **({"until": until} if until else {})) or []
        fresh = [o for o in page if o["id"] not in got]
        got.update({o["id"]: o for o in fresh})
        if len(page) < 500 or not fresh:
            break
        until = page[-1]["submitted_at"]
    return list(got.values())


def open_orders() -> list[dict]:
    return trade("GET", "/v2/orders", status="open", nested="true", limit=500) or []


def cancel(order_id: str) -> None:
    """Cancel an order; one that has just filled or ended is fine."""
    try:
        trade("DELETE", f"/v2/orders/{order_id}")
    except AlpacaError as e:
        if e.status not in (404, 422):
            raise


def cancel_for(sym: str) -> bool:
    """Cancel every working order of a symbol and wait (up to 10 s) until its shares are released."""
    for o in open_orders():
        if o["symbol"] == sym:
            cancel(o["id"])
    for _ in range(10):
        if not any(o["symbol"] == sym for o in open_orders()):
            return True
        time.sleep(1)
    return False


def option_contracts(underlying: str, **params) -> list[dict]:
    """Option contracts (trading API, paper) for an underlying, following pagination."""
    out, token = [], None
    for _ in range(20):
        j = trade("GET", "/v2/options/contracts", underlying_symbols=underlying, limit=1000, page_token=token, **params)
        out += j.get("option_contracts") or []
        token = j.get("next_page_token")
        if not token:
            break
    return out


def option_snapshots(underlying: str, feed: str = "indicative", **params) -> dict:
    """{OCC symbol: snapshot (latestQuote, latestTrade, greeks, impliedVolatility)} for an underlying's chain."""
    out, token = {}, None
    for _ in range(20):
        j = call("GET", DATA + f"/v1beta1/options/snapshots/{underlying}" + _q({"feed": feed, "limit": 1000,
                                                                              "page_token": token, **params}))
        out.update(j.get("snapshots") or {})
        token = j.get("next_page_token")
        if not token:
            break
    return out


def news(symbols, start: str, end: str, limit: int = 50, max_pages: int = 20) -> list[dict]:
    """Alpaca/Benzinga news items (headline, created_at, symbols) for `symbols` between start and end, oldest first."""
    out, token = [], None
    for _ in range(max_pages):
        j = call("GET", DATA + "/v1beta1/news" + _q({"symbols": ",".join(symbols), "start": start, "end": end,
                                                     "limit": limit, "sort": "asc", "page_token": token}))
        out += j.get("news") or []
        token = j.get("next_page_token")
        if not token:
            break
    return out


def latest_trade(symbol: str, feed: str = "iex") -> float:
    j = call("GET", f"{DATA}/v2/stocks/{symbol}/trades/latest" + _q({"feed": feed}))
    return float(j["trade"]["p"])


def most_active(n: int = 50) -> list[str]:
    j = call("GET", f"{DATA}/v1beta1/screener/stocks/most-actives" + _q({"by": "volume", "top": n}))
    return [m["symbol"] for m in j["most_actives"] if re.fullmatch(r"[A-Z]{1,5}", m["symbol"])]
