"""Build the dashboard from Alpaca market data and publish it to the Hugging Face Space.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY (an Alpaca account's keys; paper keys work), HF_TOKEN.
List  = Alpaca screener "most actives" by volume (penny stocks skipped).
Data  = ~1 year of daily bars (finished days: full market; today's running price: IEX) + last 5 sessions of 15-minute bars (IEX).
"""
import io
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone

import alpaca_api as A
import curves
import fundamentals
from account import latest_prices
from common import BOTS, ET, SPACE, TRAINED, closings, published, read_json, read_run, ts, write_run
from render import render_html

FEED = os.environ.get("ALPACA_FEED", "iex")  # "iex" is free; "sip" needs a paid plan
MIN_PRICE = 5.0
TOP = 10
GUIDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guide", "how-it-works.html")


def daily_bars(symbols):
    """A year of daily bars: official prices and volumes of the full market, which the free plan has 15 minutes late, so while
    today is not over its price comes from the IEX exchange."""
    now = datetime.now(timezone.utc)
    today = now.astimezone(ET).date()
    out = A.bars(symbols, "1Day", (now - timedelta(days=400)).strftime("%Y-%m-%d"), **A.full_market())
    if now < closings(today, today)[today] + timedelta(minutes=20):
        for s, (b, *_) in A.bars(symbols, "1Day", today.isoformat(), feed=FEED).items():
            rows = out.setdefault(s, [])
            if rows and rows[-1]["t"][:10] == b["t"][:10]:
                late = rows.pop()
                b = {**late, "h": max(late["h"], b["h"]), "l": min(late["l"], b["l"]), "c": b["c"]}
            rows.append(b)
    return out


def intraday_bars(symbols, sessions=5):
    """15-minute regular-session bars for the last `sessions` trading days -> {sym: {t, c, v}}."""
    start = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {}
    for sym, rows in A.bars(symbols, "15Min", start, feed=FEED).items():
        pts = []
        for r in rows:
            dt = ts(r["t"]).astimezone(ET)
            m = dt.hour * 60 + dt.minute
            if dt.weekday() < 5 and 570 <= m < 960:  # 09:30-16:00 ET
                pts.append((dt.date().isoformat(), int(dt.timestamp()), r["c"], r["v"]))
        keep = set(sorted({p[0] for p in pts})[-sessions:])
        pts = [p for p in pts if p[0] in keep]
        out[sym] = {"t": [p[1] for p in pts], "c": [round(p[2], 4) for p in pts], "v": [int(p[3]) for p in pts]}
    return out


NAMES_CACHE, FUND_CACHE = "names", "fundamentals"           # files in run/: live.py publishes every 2 minutes


def names(symbols):
    """Company names from the Alpaca trading API (paper endpoint works with any account's keys); best effort."""
    cache = read_run(NAMES_CACHE)
    new = [s for s in symbols if s not in cache]
    for s in new:
        try:
            cache[s] = A.trade("GET", f"/v2/assets/{s}").get("name", s)
        except Exception:                                # asked again next time
            pass
    if new:
        write_run(NAMES_CACHE, cache)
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
    cache = read_run(FUND_CACHE) or published().get("fundamentals") or {}
    got = fundamentals.get(symbols, cache, today=datetime.now(ET).date().isoformat(), budget_s=120)
    write_run(FUND_CACHE, {**cache, **got})
    return got


OPEN_NOTE = "A score of 1 means twice its usual first 5 minutes, 2 means four times. The 5-minute bot trades this list."


def small_market():
    """Small companies in the same shape as the trending page (stocks, lists, picks); None until the screen has run."""
    try:
        j = read_run("small_caps")
        if not j:
            return None
        M = j["market"]
        o = read_run("small_opening")              # from 09:36 ET: the list the 5-minute bot trades today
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


def trend_market():
    """The most active stocks and the picks lists: {stocks, lists, picks}."""
    syms = A.most_active()
    print("most active:", syms)
    daily = daily_bars(syms)
    active = [s["sym"] for s in build(syms, daily, {}, {})]                  # intraday bars and names only for those that make the cut
    lists, extra, picks = {"active": active}, [], read_run("picks")
    for period, v in (picks.get("periods") or {}).items():
        lists[period] = [r["sym"] for r in v["top"][:10]]
        extra += [s for s in lists[period] if s not in active and s not in extra]
    if "SPY" not in active and "SPY" not in extra:                           # benchmark of the equal-weight chart
        extra.append("SPY")
    if extra:
        daily.update(daily_bars(extra))
    stocks = build(active + extra, daily, intraday_bars(active + extra), names(active + extra), limit=None)
    return {"stocks": stocks, "lists": lists, "picks": {k: picks[k] for k in ("session", "periods", "feature_label", "universe")} if picks else None}


def collect():
    """Everything the page shows, in one object; CLAUDE.md lists its parts."""
    here, name = os.path.dirname(os.path.abspath(__file__)), lambda *x: os.path.join(here, "data", *x)
    trend, small, acc = trend_market(), small_market(), read_run("account")
    bots = latest_prices({b: r for b in BOTS if (r := read_run(b))}, acc)
    syms = dict.fromkeys(s["sym"] for m in (trend, small) if m for s in m["stocks"])
    trained = read_json(TRAINED)
    p = {"code": (os.environ.get("GITHUB_SHA") or "")[:7], "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "feed": FEED.upper(),
         "source": f"Alpaca · most active by volume · price ≥ ${MIN_PRICE:g} · live prices from {FEED.upper()}",
         "account": acc, "bots": bots, "curves": curves.all_curves(bots),
         "market": {k: m for k, m in (("trend", trend), ("small", small)) if m}, "small_caps": read_run("small_caps"),
         "fundamentals": fundamentals_of(list(syms)), "fundamentals_enabled": bool(os.environ.get("FINNHUB_API_KEY")),
         "tests": {**read_run("backtest"), **{k: t for k in ("small", "crypto") if (t := read_json(name(f"bt_{k}.json")))}},      # daily (backtest.py) and monthly (retrain.py) results
         "training": {k: trained[k] for k in ("month", "small", "crypto") if trained.get(k)},                                    # when the rankings were last trained, on what, and how the check went
         "compare": read_json(name("live", "compare.json")),                                                                    # live against the test (livecheck.py, daily)
         "qqq_rule": read_json(name("live", "qqq.json"))}                                                                       # a rule that is only followed (tracked_qqq.py, daily)
    f = p["fundamentals"]
    print(f"fundamentals: key {'set' if p['fundamentals_enabled'] else 'MISSING'} | {len(f)} symbols | with P/E {sum(1 for v in f.values() if v.get('pe') is not None)} | "
          f"ETFs {sum(1 for v in f.values() if v.get('etf'))}")
    return {k: v for k, v in p.items() if v or k == "code"}


def main():
    payload = collect()
    if len(payload["market"]["trend"]["stocks"]) < 5:
        sys.exit("too little data; keeping the previous page")
    from huggingface_hub import CommitOperationAdd, HfApi
    html = render_html(payload)
    HfApi().create_commit(repo_id=SPACE, repo_type="space", commit_message="Update market data " + payload["updated"],
        operations=[CommitOperationAdd("index.html", io.BytesIO(html.encode())),
                    CommitOperationAdd("data.json", io.BytesIO(json.dumps(payload, separators=(",", ":")).encode())),
                    CommitOperationAdd("how-it-works.html", GUIDE)])                    # opened by the Guide button; the Hub skips a file that has not changed
    print("uploaded", len(payload["market"]["trend"]["stocks"]), "stocks at", payload["updated"])


if __name__ == "__main__":
    main()
