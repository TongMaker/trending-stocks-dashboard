"""Build the dashboard from Alpaca market data and publish it to the Hugging Face Space.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY (an Alpaca account's keys; paper keys work), HF_TOKEN.
List  = Alpaca screener "most actives" by volume (penny stocks skipped).
Data  = ~1 year of daily bars + last 5 sessions of 15-minute bars (free IEX feed).
"""
import io, json, math, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from render import render_html

SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")
FEED = os.environ.get("ALPACA_FEED", "iex")  # "iex" is free; "sip" needs a paid plan
HEADERS = {"APCA-API-KEY-ID": os.environ.get("ALPACA_API_KEY_ID", ""),
           "APCA-API-SECRET-KEY": os.environ.get("ALPACA_API_SECRET_KEY", ""), "Accept": "application/json"}
DATA = "https://data.alpaca.markets"
MIN_PRICE = float(os.environ.get("MIN_PRICE", "5"))
ET = ZoneInfo("America/New_York")
TOP = 10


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


def bars(symbols, timeframe, start):
    """Multi-symbol bars request (follows pagination) -> {symbol: [bars oldest->newest]}."""
    out, token = {}, None
    while True:
        q = {"symbols": ",".join(symbols), "timeframe": timeframe, "start": start, "limit": 10000,
             "adjustment": "split", "feed": FEED, "sort": "asc"}
        if token:
            q["page_token"] = token
        j = http_json(f"{DATA}/v2/stocks/bars?" + urllib.parse.urlencode(q))
        for sym, rows in (j.get("bars") or {}).items():
            out.setdefault(sym, []).extend(rows)
        token = j.get("next_page_token")
        if not token:
            return out


def daily_bars(symbols):
    start = (datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%d")
    return bars(symbols, "1Day", start)


def intraday_bars(symbols, sessions=5):
    """15-minute regular-session bars for the last `sessions` trading days -> {sym: {t, c, v}}."""
    start = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {}
    for sym, rows in bars(symbols, "15Min", start).items():
        pts = []
        for r in rows:
            dt = datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(ET)
            m = dt.hour * 60 + dt.minute
            if dt.weekday() < 5 and 570 <= m < 960:  # 09:30-16:00 ET
                pts.append((dt.date().isoformat(), int(dt.timestamp()), r["c"], r["v"]))
        keep = set(sorted({p[0] for p in pts})[-sessions:])
        pts = [p for p in pts if p[0] in keep]
        out[sym] = {"t": [p[1] for p in pts], "c": [round(p[2], 4) for p in pts], "v": [int(p[3]) for p in pts]}
    return out


NAMES_CACHE = ".names_cache.json"   # live.py refreshes every 2 minutes: look each name up once per run


def names(symbols):
    """Company names from the Alpaca trading API (paper endpoint works with any account's keys); best effort."""
    try:
        with open(NAMES_CACHE) as fh:
            cache = json.load(fh)
    except Exception:
        cache = {}
    out = {}
    for s in symbols:
        if s in cache:
            out[s] = cache[s]
            continue
        try:
            out[s] = cache[s] = http_json(f"https://paper-api.alpaca.markets/v2/assets/{s}", retries=1).get("name", s)
        except Exception:
            out[s] = s
    try:
        with open(NAMES_CACHE, "w") as fh:
            json.dump(cache, fh)
    except OSError:
        pass
    return out


def build(symbols, daily, intra, nm, limit=TOP, min_price=MIN_PRICE):
    stocks = []
    for s in symbols:
        rows = (daily.get(s) or [])[-260:]
        if len(rows) < 3:
            continue
        closes = [r["c"] for r in rows]
        price, prev = closes[-1], closes[-2]
        if price < min_price:  # skip penny stocks: share-volume rankings are dominated by them
            continue
        yr = rows[-252:]
        stocks.append({
            "sym": s, "name": nm.get(s, s), "price": price, "prev": prev, "chg": (price - prev) / prev * 100,
            "lo": min(r["l"] for r in yr), "hi": max(r["h"] for r in yr), "vol": int(rows[-1]["v"]),
            "asof": rows[-1]["t"],
            "daily": {"d": [r["t"][:10] for r in rows], "c": [round(r["c"], 4) for r in rows],
                      "h": [round(r["h"], 4) for r in rows], "l": [round(r["l"], 4) for r in rows],
                      "v": [int(r["v"]) for r in rows]},
            "intra": intra.get(s) or {"t": [], "c": [], "v": []},
        })
        if limit and len(stocks) == limit:
            break
    return stocks


def previous_payload():
    """The Space's current data.json (for daily caches such as fundamentals); {} if unavailable."""
    try:
        from huggingface_hub import hf_hub_download
        with open(hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN"))) as fh:
            return json.load(fh)
    except Exception as e:
        print("no previous data.json:", e)
        return {}


OPEN_NOTE = "A score of 1 means twice its usual first 5 minutes, 2 means four times. The 5-minute bot trades this list."


def small_market():
    """Small companies in the same shape as the trending page (stocks, lists, picks); None until the screen has run."""
    try:
        with open("small_caps.json") as fh:
            j = json.load(fh)
        M = j["market"]
        try:                                             # from 09:36 ET: the list the 5-minute bot trades today
            with open("small_opening.json") as fh:
                o = json.load(fh)
            if o["day"] == datetime.now(ET).date().isoformat():
                top = o["rows"][:10]
                lv = lambda x: round(math.log2(x), 2)
                M["lists"]["day"], M["feature_label"]["open_rv"] = [s for s, _ in top], "opening volume vs. usual"
                M["periods"]["day"] = {"label": "Day trade", "live": o["day"], "of": len(o["rows"]), "weights": {"open_rv": 1}, "note": OPEN_NOTE,
                                       "top": [{"sym": s, "rank": i + 1, "score": lv(x), "parts": {"open_rv": lv(x)}} for i, (s, x) in enumerate(top)]}
        except (OSError, ValueError, KeyError):
            pass
        if "live" not in M["periods"]["day"]:
            M["periods"]["day"]["note"] = "From 09:36 ET this becomes today's opening-volume list, which the 5-minute bot trades."
        syms = list(dict.fromkeys(s for v in M["lists"].values() for s in v))
        stocks = build(syms, daily_bars(syms), intraday_bars(syms), names(syms), limit=None, min_price=0)
        have = {s["sym"] for s in stocks}
        return {"stocks": stocks, "lists": {k: [s for s in v if s in have] for k, v in M["lists"].items()}, "years": j["rules"]["new_years"],
                "picks": {"session": M["session"], "periods": M["periods"], "feature_label": M["feature_label"], "universe": []}} if stocks else None
    except Exception as e:                               # never stops the page update
        print("small-company market skipped:", str(e)[:200])
        return None


def collect():
    syms = most_active()
    print("most active:", syms)
    daily = daily_bars(syms)
    # only fetch intraday + names for the symbols that make the cut
    active = [s["sym"] for s in build(syms, daily, {}, {})]
    lists, extra, picks = {"active": active}, [], None
    if os.path.exists("picks.json"):                      # written by picks.py earlier in the workflow
        with open("picks.json") as fh:
            picks = json.load(fh)
        for period, v in picks["periods"].items():
            lists[period] = [r["sym"] for r in v["top"][:10]]
            extra += [s for s in lists[period] if s not in active and s not in extra]
        if extra:
            daily.update(daily_bars(extra))
    if "SPY" not in active and "SPY" not in extra:     # benchmark for the equal-weight basket chart
        extra.append("SPY")
        daily.update(daily_bars(["SPY"]))
    allsyms = active + extra
    intra = intraday_bars(allsyms)
    nm = names(allsyms)
    stocks = build(allsyms, daily, intra, nm, limit=None)
    for st in stocks:
        st["lists"] = [k for k, v in lists.items() if st["sym"] in v]
    payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "source": f"Alpaca · most active by volume · price ≥ ${MIN_PRICE:g} · {FEED.upper()} feed",
               "feed": FEED.upper(), "stocks": stocks, "lists": lists}
    if picks:
        payload["picks"] = {k: picks[k] for k in ("as_of", "session", "periods", "feature_label", "universe")}
    sm = small_market()
    if sm:
        payload["small_market"] = sm
    import fundamentals
    prev = previous_payload()
    payload["fundamentals"] = fundamentals.get(list(dict.fromkeys(s["sym"] for s in stocks + (sm or {"stocks": []})["stocks"])), prev.get("fundamentals"),
                                               today=datetime.now(ET).date().isoformat(), budget_s=120)
    payload["fundamentals_enabled"] = bool(os.environ.get("FINNHUB_API_KEY"))
    f = payload["fundamentals"]
    print(f"fundamentals: key {'set' if payload['fundamentals_enabled'] else 'MISSING'} | {len(f)} symbols | "
          f"with P/E {sum(1 for v in f.values() if v.get('pe') is not None)} | ETFs {sum(1 for v in f.values() if v.get('etf'))}")
    for key, fname in (("bot", "bot.json"), ("backtest", "backtest.json"), ("swing_bot", "swing_bot.json"),
                       ("options_bot", "options_bot.json"), ("small_caps", "small_caps.json"),
                       ("small_swing", "small_swing.json"), ("small_intraday", "small_intraday.json"),
                       ("crypto_bot", "crypto_bot.json")):  # written by trader.py / backtest.py
        if os.path.exists(fname):
            with open(fname) as fh:
                payload[key] = json.load(fh)
    for key in ("bt_small", "bt_crypto"):                 # one-off test histories (export_backtests.py), committed
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", key + ".json")
        if os.path.exists(path):
            with open(path) as fh:
                payload[key] = json.load(fh)
    payload["curves"] = gain_curves(payload)
    return payload


def gain_curves(p):
    """Gain over time of each stock bot for the Trading tab. Left out when the report no longer holds all of its trades."""
    import small_swing
    now, out = datetime.now(timezone.utc).replace(microsecond=0), {}
    W = p.get("swing_bot") or {}
    long = lambda rows: [{"side": "long", "managed": True, **r} for r in rows or []]
    books = {"small": [p.get("small_swing") or {}, p.get("small_intraday") or {}], "intraday": [p.get("bot") or {}],
             "daily": [{"positions": long(W.get("holdings")), "trades": long(W.get("trades")), "stats": W.get("stats")}]}
    for key, bs in books.items():
        try:
            if any((b.get("stats") or {}).get("trades", 0) > len(b.get("trades") or []) for b in bs):
                continue
            out[key] = small_swing.gain_curve(bs, now)
        except Exception as e:                       # a chart must never stop the page update
            print(f"gain curve {key} failed:", str(e)[:200])
    if (p.get("crypto_bot") or {}).get("curve"):
        out["crypto"] = p["crypto_bot"].pop("curve")
    return out


def main():
    payload = collect()
    if len(payload["stocks"]) < 5:
        sys.exit("too little data; keeping the previous page")
    from huggingface_hub import CommitOperationAdd, HfApi
    html = render_html(payload)
    HfApi().create_commit(repo_id=SPACE, repo_type="space", commit_message="Update market data " + payload["updated"],
        operations=[CommitOperationAdd("index.html", io.BytesIO(html.encode())),
                    CommitOperationAdd("data.json", io.BytesIO(json.dumps(payload, separators=(",", ":")).encode()))])
    print("uploaded", len(payload["stocks"]), "stocks at", payload["updated"])


if __name__ == "__main__":
    main()
