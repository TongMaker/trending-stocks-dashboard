"""Build the dashboard from Alpaca market data and publish it to the Hugging Face Space.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY (an Alpaca account's keys; paper keys work), HF_TOKEN.
Trending list = Alpaca screener "most actives" (by volume). Prices = Alpaca daily bars (free IEX feed).
"""
import io, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from render import render_html

SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")
FEED = os.environ.get("ALPACA_FEED", "iex")  # "iex" is free; "sip" needs a paid plan
HEADERS = {"APCA-API-KEY-ID": os.environ.get("ALPACA_API_KEY_ID", ""),
           "APCA-API-SECRET-KEY": os.environ.get("ALPACA_API_SECRET_KEY", ""), "Accept": "application/json"}
DATA = "https://data.alpaca.markets"
MIN_PRICE = float(os.environ.get("MIN_PRICE", "5"))


def http_json(url, retries=3):
    err = None
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=25) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2 * (i + 1))
    raise err


def most_active(n=50):
    j = http_json(f"{DATA}/v1beta1/screener/stocks/most-actives?by=volume&top={n}")
    return [m["symbol"] for m in j["most_actives"] if re.fullmatch(r"[A-Z]{1,5}", m["symbol"])]


def daily_bars(symbols):
    """One multi-symbol request (follows pagination) -> {symbol: [bars oldest->newest]}."""
    start = (datetime.now(timezone.utc) - timedelta(days=370)).strftime("%Y-%m-%d")
    bars, token = {}, None
    while True:
        q = {"symbols": ",".join(symbols), "timeframe": "1Day", "start": start, "limit": 10000,
             "adjustment": "split", "feed": FEED, "sort": "asc"}
        if token:
            q["page_token"] = token
        j = http_json(f"{DATA}/v2/stocks/bars?" + urllib.parse.urlencode(q))
        for sym, rows in (j.get("bars") or {}).items():
            bars.setdefault(sym, []).extend(rows)
        token = j.get("next_page_token")
        if not token:
            return bars


def names(symbols):
    """Company names from the Alpaca trading API (paper endpoint works with any account's keys); best effort."""
    out = {}
    for s in symbols:
        try:
            out[s] = http_json(f"https://paper-api.alpaca.markets/v2/assets/{s}", retries=1).get("name", s)
        except Exception:
            out[s] = s
    return out


def build(symbols, bars, nm):
    stocks = []
    for s in symbols:
        rows = bars.get(s) or []
        if len(rows) < 3:
            continue
        closes = [r["c"] for r in rows]
        price, prev = closes[-1], closes[-2]
        if price < MIN_PRICE:  # skip penny stocks: share-volume rankings are dominated by them
            continue
        stocks.append({"sym": s, "name": nm.get(s, s), "price": price, "chg": (price - prev) / prev * 100,
                       "lo": min(r["l"] for r in rows), "hi": max(r["h"] for r in rows),
                       "closes": closes[-22:], "asof": rows[-1]["t"]})
        if len(stocks) == 10:
            break
    return stocks


def main():
    syms = most_active()
    print("most active:", syms)
    stocks = build(syms, daily_bars(syms), {})
    if len(stocks) < 5:
        sys.exit("too little data; keeping the previous page")
    nm = names([s["sym"] for s in stocks])
    for s in stocks:
        s["name"] = nm.get(s["sym"], s["sym"])
    payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "source": f"Alpaca most active by volume, price ≥ ${MIN_PRICE:g} ({FEED.upper()} feed)", "stocks": stocks}
    from huggingface_hub import CommitOperationAdd, HfApi
    html = render_html(payload)
    HfApi().create_commit(repo_id=SPACE, repo_type="space", commit_message="Update market data " + payload["updated"],
        operations=[CommitOperationAdd("index.html", io.BytesIO(html.encode())),
                    CommitOperationAdd("data.json", io.BytesIO(json.dumps(payload).encode()))])
    print("uploaded", len(stocks), "stocks at", payload["updated"])


if __name__ == "__main__":
    main()
