"""Company fundamentals for the dashboard from Finnhub's free API (Alpaca has none).

Needs FINNHUB_API_KEY (free at finnhub.io). Without it, `get` returns {} and the dashboard says how to enable it.
Cached per day: values already fetched today (from the Space's previous data.json) are reused, so each symbol costs
~3 calls a day (free tier: 60 calls/minute).
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://finnhub.io/api/v1"
KPIS = {  # our key: candidate Finnhub metric names (first present wins)
    "pe": ["peTTM", "peExclExtraTTM", "peBasicExclExtraTTM", "peNormalizedAnnual"],
    "fwd_pe": ["forwardPE"],
    "ps": ["psTTM", "psAnnual"],
    "pb": ["pbQuarterly", "pbAnnual"],
    "eps": ["epsTTM", "epsInclExtraItemsTTM", "epsBasicExclExtraItemsTTM"],
    "eps_growth": ["epsGrowthTTMYoy", "epsGrowthQuarterlyYoy"],
    "rev_growth": ["revenueGrowthTTMYoy", "revenueGrowthQuarterlyYoy"],
    "gross_margin": ["grossMarginTTM", "grossMarginAnnual"],
    "net_margin": ["netProfitMarginTTM", "netMarginTTM", "netProfitMarginAnnual"],
    "roe": ["roeTTM", "roeRfy"],
    "de": ["totalDebt/totalEquityQuarterly", "totalDebt/totalEquityAnnual"],
    "div_yield": ["currentDividendYieldTTM", "dividendYieldIndicatedAnnual"],
    "beta": ["beta"],
}


def _get(path, **params):
    req = urllib.request.Request(f"{BASE}{path}?{urllib.parse.urlencode(params)}",
                                 headers={"X-Finnhub-Token": os.environ.get("FINNHUB_API_KEY", "")})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < 2:
                time.sleep(20)
                continue
            raise


def one(sym: str, today: str) -> dict:
    prof = _get("/stock/profile2", symbol=sym) or {}
    time.sleep(1.05)
    met = (_get("/stock/metric", symbol=sym, metric="all") or {}).get("metric") or {}
    time.sleep(1.05)
    rec = _get("/stock/recommendation", symbol=sym) or []
    time.sleep(1.05)
    out = {"name": prof.get("name"), "industry": prof.get("finnhubIndustry"), "country": prof.get("country"),
           "market_cap": prof.get("marketCapitalization") * 1e6 if prof.get("marketCapitalization") else None,
           "logo": prof.get("logo"), "etf": not prof}
    for k, names in KPIS.items():
        out[k] = next((met[n] for n in names if isinstance(met.get(n), (int, float))), None)
    if rec:
        r = rec[0]
        out["analysts"] = {"period": r.get("period"), "strong_buy": r.get("strongBuy", 0), "buy": r.get("buy", 0),
                           "hold": r.get("hold", 0), "sell": r.get("sell", 0), "strong_sell": r.get("strongSell", 0)}
    out["as_of_day"] = today
    return out


def get(symbols, cache: dict | None = None, today: str | None = None, budget_s: float = 240) -> dict:
    """{symbol: kpis}. Reuses today's cached entries; stops fetching new ones after `budget_s` seconds."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    cache = cache or {}
    if not os.environ.get("FINNHUB_API_KEY"):
        return {s: v for s, v in cache.items() if s in symbols}
    out, t0 = {}, time.time()
    for s in symbols:
        c = cache.get(s)
        if c and c.get("as_of_day") == today:
            out[s] = c
            continue
        if time.time() - t0 > budget_s:
            if c:
                out[s] = c          # yesterday's numbers beat none
            continue
        try:
            out[s] = one(s, today)
        except Exception as e:
            print("fundamentals failed for", s, str(e)[:120])
            if c:
                out[s] = c
    return out
