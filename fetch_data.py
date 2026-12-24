"""Build the dashboard from Alpaca market data and publish it to the Hugging Face Space.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY (an Alpaca account's keys; paper keys work), HF_TOKEN.
List  = Alpaca screener "most actives" by volume (penny stocks skipped).
Data  = ~1 year of daily bars + last 5 sessions of 15-minute bars (free IEX feed).
"""
import io
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alpaca_api as A
import fundamentals
import journal
import small_swing
from common import TRAINED, read_json, ts, write_json
from render import render_html

SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")
FEED = os.environ.get("ALPACA_FEED", "iex")  # "iex" is free; "sip" needs a paid plan
MIN_PRICE = float(os.environ.get("MIN_PRICE", "5"))
ET = ZoneInfo("America/New_York")
TOP = 10


def daily_bars(symbols):
    start = (datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%d")
    return A.bars(symbols, "1Day", start, feed=FEED)


def intraday_bars(symbols, sessions=5):
    """15-minute regular-session bars for the last `sessions` trading days -> {sym: {t, c, v}}."""
    start = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {}
    for sym, rows in A.bars(symbols, "15Min", start, feed=FEED).items():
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


NAMES_CACHE, FUND_CACHE = ".names_cache.json", ".fundamentals_cache.json"   # live.py publishes every 2 minutes


def names(symbols):
    """Company names from the Alpaca trading API (paper endpoint works with any account's keys); best effort."""
    cache = read_json(NAMES_CACHE)
    new = [s for s in symbols if s not in cache]
    for s in new:
        try:
            cache[s] = A.trade("GET", f"/v2/assets/{s}").get("name", s)
        except Exception:                                # asked again next time
            pass
    if new:
        write_json(NAMES_CACHE, cache)
    return {s: cache.get(s, s) for s in symbols}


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
                      "o": [round(r["o"], 4) for r in rows], "h": [round(r["h"], 4) for r in rows], "l": [round(r["l"], 4) for r in rows],
                      "v": [int(r["v"]) for r in rows]},
            "intra": intra.get(s) or {"t": [], "c": [], "v": []},
        })
        if limit and len(stocks) == limit:
            break
    return stocks


def fundamentals_of(symbols):
    """Fetched once a day per symbol. Kept in a file during a run; a new run starts from the page it published last."""
    cache = read_json(FUND_CACHE)
    if not cache:
        try:
            from huggingface_hub import hf_hub_download
            cache = read_json(hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN"))).get("fundamentals") or {}
        except Exception as e:
            print("no previous data.json:", e)
    got = fundamentals.get(symbols, cache, today=datetime.now(ET).date().isoformat(), budget_s=120)
    write_json(FUND_CACHE, {**cache, **got})
    return got


OPEN_NOTE = "A score of 1 means twice its usual first 5 minutes, 2 means four times. The 5-minute bot trades this list."


def small_market():
    """Small companies in the same shape as the trending page (stocks, lists, picks); None until the screen has run."""
    try:
        j = read_json("small_caps.json")
        if not j:
            return None
        M = j["market"]
        o = read_json("small_opening.json")              # from 09:36 ET: the list the 5-minute bot trades today
        if o.get("day") == datetime.now(ET).date().isoformat():
            top = o["rows"][:10]
            lv = lambda x: round(math.log2(x), 2)
            M["lists"]["day"], M["feature_label"]["open_rv"] = [s for s, _ in top], "opening volume vs. usual"
            M["periods"]["day"] = {"label": "Day trade", "live": o["day"], "of": len(o["rows"]), "weights": {"open_rv": 1}, "note": OPEN_NOTE,
                                   "top": [{"sym": s, "rank": i + 1, "score": lv(x), "parts": {"open_rv": lv(x)}} for i, (s, x) in enumerate(top)]}
        else:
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
    syms = A.most_active()
    print("most active:", syms)
    daily = daily_bars(syms)
    # only fetch intraday + names for the symbols that make the cut
    active = [s["sym"] for s in build(syms, daily, {}, {})]
    lists, extra, picks = {"active": active}, [], read_json("picks.json")
    if picks:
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
    payload = {"code": (os.environ.get("GITHUB_SHA") or "")[:7], "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "source": f"Alpaca · most active by volume · price ≥ ${MIN_PRICE:g} · {FEED.upper()} feed",
               "feed": FEED.upper(), "stocks": stocks, "lists": lists}
    if picks:
        payload["picks"] = {k: picks[k] for k in ("as_of", "session", "periods", "feature_label", "universe")}
    sm = small_market()
    if sm:
        payload["small_market"] = sm
    payload["fundamentals"] = fundamentals_of(list(dict.fromkeys(s["sym"] for s in stocks + (sm or {"stocks": []})["stocks"])))
    payload["fundamentals_enabled"] = bool(os.environ.get("FINNHUB_API_KEY"))
    f = payload["fundamentals"]
    print(f"fundamentals: key {'set' if payload['fundamentals_enabled'] else 'MISSING'} | {len(f)} symbols | "
          f"with P/E {sum(1 for v in f.values() if v.get('pe') is not None)} | ETFs {sum(1 for v in f.values() if v.get('etf'))}")
    here = os.path.dirname(os.path.abspath(__file__))
    files = {k: k + ".json" for k in ("bot", "backtest", "swing_bot", "options_bot", "small_caps", "small_swing", "small_intraday", "crypto_bot")}
    files |= {k: os.path.join(here, "data", k + ".json") for k in ("bt_small", "bt_crypto")}       # test histories (retrain.py, monthly), committed
    files["compare"] = os.path.join(here, "data", "live", "compare.json")                          # live against the test (livecheck.py, daily), committed
    payload |= {k: j for k, j in ((k, read_json(p)) for k, p in files.items()) if j}
    t = read_json(TRAINED)
    if t:                                                # when the rankings were last trained, on what, and how the check went
        payload["training"] = {"month": t["month"], **{k: t[k] for k in ("small", "crypto") if t.get(k)}}
    payload["curves"] = gain_curves(payload)
    return payload


def recorded(*bots):
    """[[time, $], ...]: total gain after every close, from the permanent record (data/live)."""
    by = {}
    for r in journal.load("days"):
        if r["bot"] in bots and r["gain"]:
            by.setdefault(r["day"], []).append((r["page"], float(r["gain"])))
    return [[max(t for t, _ in v), round(sum(g for _, g in v), 2)] for _, v in sorted(by.items())]


def gain_curves(p):
    """Gain over time of every bot for the Trading tab: rebuilt from price bars while the report still holds all of its trades and they are
    recent, from the permanent record (one point a day) after that. The last point is always live."""
    now, out = datetime.now(timezone.utc).replace(microsecond=0), {}
    W, O = p.get("swing_bot") or {}, p.get("options_bot") or {}
    long = lambda rows: [{"side": "long", "managed": True, **r} for r in rows or []]
    books = {"small": (("small", "small_5min"), [p.get("small_swing") or {}, p.get("small_intraday") or {}]), "intraday": (("trending_5min",), [p.get("bot") or {}]),
             "daily": (("daily",), [{"positions": long(W.get("holdings")), "trades": long(W.get("trades")), "stats": W.get("stats")}])}
    for key, (names, bs) in books.items():
        try:
            trades, held = [t for b in bs for t in b.get("trades") or []], [x for b in bs for x in b.get("positions") or [] if x.get("managed") and x.get("t0")]
            whole = all((b.get("stats") or {}).get("trades", 0) <= len(b.get("trades") or []) for b in bs)
            first = min((ts(x["t0"]) for x in trades + held), default=now)
            if whole and now - first < timedelta(days=45):
                out[key] = small_swing.gain_curve(bs, now)
            else:
                closed = sum((b.get("stats") or {}).get("net_pnl") or 0 for b in bs)
                out[key] = recorded(*names) + [[now.isoformat(), round(closed + sum(x.get("upl") or 0 for x in held), 2)]]
        except Exception as e:                       # a chart must never stop the page update
            print(f"gain curve {key} failed:", str(e)[:200])
    try:                                             # options have no price bars worth rebuilding from
        up = sum((b.get("position") or {}).get("upl") or 0 for b in O.get("books") or [])
        out["options"] = recorded("options") + [[now.isoformat(), round(((O.get("stats") or {}).get("net_pnl") or 0) + up, 2)]] if O.get("books") else []
    except Exception as e:
        print("gain curve options failed:", str(e)[:200])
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
