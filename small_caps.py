"""Small-company screener for the "Small companies" tab -> small_caps.json (once a day; reused while fresh).

1. Universe: every active, tradable US stock on Alpaca listed on NYSE / Nasdaq / AMEX, minus ETFs, funds, warrants,
   units, rights and preferreds (by name and symbol pattern).
2. Newer companies: first monthly bar on Alpaca within the last NEW_YEARS years (Alpaca's history starts in 2016,
   so a first bar at that floor means "older"); price >= MIN_PRICE; median 20-day IEX dollar volume >= MIN_DV
   (IEX carries a few % of all trading, so this is roughly $10M+ a day on the whole market).
3. KPIs per candidate, each turned into a 0–100 percentile among all candidates (higher = more potential):
     mom3 / mom6  3- and 6-month return (6-month: since the first trade if younger)
     rs           3-month return minus SPY's
     trend        above the 50-day average, above the 200-day (when it exists), 50-day rising
     high         close / 52-week high (near the high = strong)
     liq          median 20-day dollar volume (easier, cheaper to trade)
     range        14-day ATR as % of price (room to move)
     surge        10-day / 60-day average volume (new interest)
     new          months since the first trade (newer = higher)
     small        market cap from Finnhub (smaller = higher; top names only, others neutral)
   Score = weighted average of the percentiles (DEFAULT_WEIGHTS; the page lets you change them).
4. Honesty check: the same screen run on data up to ~3 months ago, then the top 20's actual return since, against
   all candidates of that day (delisted stocks are missing from Alpaca's list — a survivorship bias for everyone).
"""
from __future__ import annotations

import json
import os
import re
import statistics as st
import sys
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A

NEW_YEARS = 3
MIN_PRICE = 2.0
MIN_DV = 200_000.0
EXCHANGES = {"NYSE", "NASDAQ", "AMEX"}
EXCLUDE = re.compile(r"\b(ETF|ETN|Fund|Trust|Warrant|Warrants|Unit|Units|Rights?|Preferred|Depositary Shares|"
                     r"Notes?|Bond|Acquisition Corp|Index|iShares|SPDR|ProShares|Direxion|Invesco|Vanguard)\b", re.I)
KPIS = [("mom3", "3-month momentum"), ("mom6", "6-month momentum"), ("rs", "Strength vs SPY"),
        ("trend", "Trend"), ("high", "Near 52-week high"), ("liq", "Liquidity"), ("range", "Daily range"),
        ("surge", "Volume surge"), ("new", "Newness"), ("small", "Small size"),
        ("rev", "1-month pullback"), ("momx", "6-month momentum, skip last month"), ("lowvol", "Calm price"),
        ("seasoned", "Listed longer")]
# Default weights from research_smallcaps.py (Dec 23 2026): each KPI's in-sample information coefficient (rank
# correlation with the next month's return, 2023-06 → 2025-06, 25 monthly snapshots), scaled so the largest = 3;
# KPIs with no positive IC get 0. Top 20 monthly, 0.3%/side costs: in-sample +66.3% (all candidates +35.1%, SPY
# +46.4%, max DD −11.6%); out-of-sample 2025-07 → 2026-12 +37.2% (all candidates +10.8%, SPY +18.0%, DD −10.8%),
# beating the candidates in 61% of months. The previous default (momentum/range-heavy) lagged in-sample (−0.61%/mo).
DEFAULT_WEIGHTS = {"lowvol": 3.0, "liq": 2.29, "high": 1.94, "new": 1.53, "mom6": 1.19, "momx": 0.95, "trend": 0.52,
                   "mom3": 0, "rs": 0, "range": 0, "surge": 0, "small": 0, "rev": 0, "seasoned": 0}
RESEARCH = {"date": "2026-12-23", "snapshots": 43, "is": "2023-06 → 2025-06", "oos": "2025-07 → 2026-12",
            "top20_is": 0.663, "all_is": 0.351, "spy_is": 0.464, "top20_oos": 0.372, "all_oos": 0.108, "spy_oos": 0.180,
            "beat_all_months_oos": 0.61, "dd_is": -0.116, "dd_oos": -0.108, "old_default_is": 0.109, "old_default_oos": 0.116}
TOP_ROWS, PROFILE_N, LOOKBACK = 150, 40, 63
VERSION = 2          # bump when KPIs or weights change, to recompute today's cached screen
SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")


def universe():
    rows = A.trade("GET", "/v2/assets", status="active", asset_class="us_equity") or []
    out = []
    for a in rows:
        sym, name = a.get("symbol", ""), a.get("name") or ""
        if not (a.get("tradable") and a.get("exchange") in EXCHANGES):
            continue
        if not re.fullmatch(r"[A-Z]{1,5}", sym) or (len(sym) == 5 and sym[-1] in "WURQ"):
            continue
        if EXCLUDE.search(name):
            continue
        out.append({"sym": sym, "name": name, "exchange": a["exchange"]})
    return out


def chunked_bars(symbols, timeframe, start, chunk=200):
    out = {}
    for i in range(0, len(symbols), chunk):
        try:
            out.update(A.bars(symbols[i:i + chunk], timeframe, start, adjustment="split"))
        except Exception as e:
            print(f"bars {timeframe} chunk {i}: {e}", flush=True)
    return out


def sma(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def kpis(bars, first: date, spy_ret3, today: date):
    """Raw KPI values from daily bars [{d, o, h, l, c, v}] up to the evaluation day (None when not computable)."""
    c = [b["c"] for b in bars]
    if len(c) < 30:
        return None
    dv = sorted(b["c"] * b["v"] for b in bars[-20:])
    ret = lambda n: c[-1] / c[-n - 1] - 1 if len(c) > n else c[-1] / c[0] - 1
    s50, s200 = sma(c, 50), sma(c, 200)
    s50_prev = sum(c[-60:-10]) / 50 if len(c) >= 60 else None
    trs = [max(bars[i]["h"] - bars[i]["l"], abs(bars[i]["h"] - c[i - 1]), abs(bars[i]["l"] - c[i - 1]))
           for i in range(max(1, len(bars) - 14), len(bars))]
    v10, v60 = [b["v"] for b in bars[-10:]], [b["v"] for b in bars[-60:]]
    trend = 0.0
    if s50:
        trend += 1 if c[-1] > s50 else 0
        trend += (1 if c[-1] > s200 else 0) if s200 else 0.5
        trend += (1 if s50_prev and s50 > s50_prev else 0)
    rng = (sum(trs) / len(trs)) / c[-1] if trs else None
    age_m = (today - first).days / 30.4
    return {"price": c[-1], "mom3": ret(63), "mom6": ret(126), "rs": ret(63) - spy_ret3, "trend": trend / 3,
            "high": c[-1] / max(c[-252:]), "liq": dv[len(dv) // 2], "range": rng,
            "surge": (sum(v10) / len(v10)) / (sum(v60) / len(v60)) if sum(v60) else None,
            "new": -age_m, "ret1m": ret(21),
            "rev": -ret(21),                                                   # last month's losers score high
            "momx": (1 + ret(126)) / (1 + ret(21)) - 1,                        # 6-month momentum without the last month
            "lowvol": -rng if rng is not None else None,                       # calmer stocks score high
            "seasoned": age_m}


def percentiles(rows, key):
    vals = sorted(r[key] for r in rows if r.get(key) is not None)
    if not vals:
        return
    for r in rows:
        v = r.get(key)
        if v is None:
            r.setdefault("pct", {})[key] = 50.0
            continue
        lo = sum(1 for x in vals if x < v)
        eq = sum(1 for x in vals if x == v)
        r.setdefault("pct", {})[key] = round(100 * (lo + 0.5 * eq) / len(vals), 1)


def score(r, weights):
    tw = sum(weights.values()) or 1
    return round(sum(r["pct"].get(k, 50.0) * w for k, w in weights.items()) / tw, 1)


def screen(daily, firsts, names, spy, upto: date, today_for_age: date):
    """Candidates and their KPIs using data up to `upto` only."""
    sc = [b["c"] for b in spy if b["d"] <= upto]
    spy3 = sc[-1] / sc[-64] - 1 if len(sc) > 64 else 0.0
    rows = []
    cutoff = today_for_age - timedelta(days=int(365.25 * NEW_YEARS))
    for s, bars in daily.items():
        f = firsts.get(s)
        if not f or f < cutoff or f <= date(2016, 1, 31):
            continue
        b = [x for x in bars if x["d"] <= upto]
        k = kpis(b, f, spy3, today_for_age) if b else None
        if not k or k["price"] < MIN_PRICE or k["liq"] < MIN_DV:
            continue
        rows.append({"sym": s, **names.get(s, {}), "first": f.isoformat(), **k})
    for key, _ in KPIS:
        if key != "small":
            percentiles(rows, key)
    return rows


def profiles(syms, cache):
    """Finnhub profile2 (market cap, IPO date, industry, logo) for a few names; reuses today's cache."""
    import fundamentals as F
    today = date.today().isoformat()
    out = {s: v for s, v in (cache or {}).items() if v.get("as_of_day") == today}
    if not os.environ.get("FINNHUB_API_KEY"):
        return out
    t0 = time.time()
    for s in syms:
        if s in out or time.time() - t0 > 120:
            continue
        try:
            p = F._get("/stock/profile2", symbol=s) or {}
            out[s] = {"market_cap": p.get("marketCapitalization") * 1e6 if p.get("marketCapitalization") else None,
                      "ipo": p.get("ipo"), "industry": p.get("finnhubIndustry"), "logo": p.get("logo"),
                      "fname": p.get("name"), "as_of_day": today}
        except Exception as e:
            print(f"profile {s}: {e}")
        time.sleep(1.05)
    return out


def previous():
    try:
        from huggingface_hub import hf_hub_download
        p = hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN"))
        return json.load(open(p)).get("small_caps") or {}
    except Exception as e:
        print("no previous small_caps:", e)
        return {}


def run():
    t0 = time.time()
    today = datetime.now(timezone.utc).date()
    uni = universe()
    names = {u["sym"]: {"name": u["name"], "exchange": u["exchange"]} for u in uni}
    syms = sorted(names)
    monthly = chunked_bars(syms, "1Month", "2016-01-01T00:00:00Z")
    firsts = {s: datetime.fromisoformat(r[0]["t"].replace("Z", "+00:00")).date() for s, r in monthly.items() if r}
    cutoff = today - timedelta(days=int(365.25 * NEW_YEARS) + 100)
    newer = [s for s, f in firsts.items() if f >= cutoff and f > date(2016, 1, 31)]
    print(f"universe {len(uni)} stocks | monthly history {len(monthly)} | newer than {NEW_YEARS}y: {len(newer)} | "
          f"{time.time()-t0:.0f}s", flush=True)
    start = (today - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = chunked_bars(newer + ["SPY"], "1Day", start)
    daily = {s: [{"d": datetime.fromisoformat(r["t"].replace("Z", "+00:00")).date(), "o": r["o"], "h": r["h"],
                  "l": r["l"], "c": r["c"], "v": r.get("v") or 0} for r in rows] for s, rows in raw.items()}
    spy = daily.pop("SPY", [])
    rows = screen(daily, firsts, names, spy, today, today)
    prev = previous()
    rows.sort(key=lambda r: score(r, {k: w for k, w in DEFAULT_WEIGHTS.items() if k != "small"}), reverse=True)
    prof = profiles([r["sym"] for r in rows[:PROFILE_N]], prev.get("profiles"))
    for r in rows:
        p = prof.get(r["sym"])
        r["small"] = -p["market_cap"] if p and p.get("market_cap") else None
        if p:
            r.update({k: p.get(k) for k in ("market_cap", "ipo", "industry", "logo")})
    percentiles(rows, "small")
    for r in rows:
        r["score"] = score(r, DEFAULT_WEIGHTS)
    rows.sort(key=lambda r: r["score"], reverse=True)
    # ---- honesty check: screen as of ~3 months ago, then the realised return since
    val = None
    if len(spy) > LOOKBACK + 1:
        t_then = spy[-LOOKBACK - 1]["d"]
        then = screen(daily, firsts, names, spy, t_then, t_then)
        for r in then:
            r["score"] = score(r, {k: w for k, w in DEFAULT_WEIGHTS.items() if k != "small"})
            last = daily[r["sym"]][-1]["c"]
            r["fwd"] = last / r["price"] - 1
        then.sort(key=lambda r: r["score"], reverse=True)
        if len(then) >= 20:
            n = max(5, min(20, len(then) // 4))
            top, allr, bottom = then[:n], then, then[-n:]
            med = st.median(r["fwd"] for r in allr)
            spy_fwd = spy[-1]["c"] / spy[-LOOKBACK - 1]["c"] - 1
            val = {"as_of": t_then.isoformat(), "candidates": len(allr), "n": n, "top20": sum(r["fwd"] for r in top) / n,
                   "bottom20": sum(r["fwd"] for r in bottom) / n, "all": sum(r["fwd"] for r in allr) / len(allr),
                   "median": med, "spy": spy_fwd, "top20_beat_median": sum(1 for r in top if r["fwd"] > med) / n,
                   "top20_up": sum(1 for r in top if r["fwd"] > 0) / n,
                   "top": [{"sym": r["sym"], "score": r["score"], "fwd": round(r["fwd"], 4)} for r in top]}
    out_rows = []
    for r in rows[:TOP_ROWS]:
        bars = daily[r["sym"]]
        wk = [bars[i]["c"] for i in range(len(bars) - 1, -1, -5)][::-1][-53:]
        out_rows.append({k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items() if k != "small"}
                        | {"w": [round(x, 3) for x in wk], "w_end": bars[-1]["d"].isoformat()})
    res = {"version": VERSION, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "as_of_day": today.isoformat(),
           "universe": {"assets": len(uni), "with_history": len(monthly), "newer": len(newer), "candidates": len(rows)},
           "rules": {"new_years": NEW_YEARS, "min_price": MIN_PRICE, "min_iex_dollar_volume": MIN_DV},
           "kpis": [{"key": k, "label": l} for k, l in KPIS], "default_weights": DEFAULT_WEIGHTS,
           "rows": out_rows, "validation": val, "profiles": prof, "research": RESEARCH}
    print(f"small caps: {len(rows)} candidates, top {out_rows[0]['sym'] if out_rows else '-'} | validation "
          f"{json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in (val or {}).items() if k != 'top'})} | "
          f"{time.time()-t0:.0f}s", flush=True)
    return res


if __name__ == "__main__":
    res = None
    if "--if-stale" in sys.argv:
        p = previous()
        if p.get("as_of_day") == datetime.now(timezone.utc).date().isoformat() and p.get("rows") and p.get("version") == VERSION:
            res = p
            print("reusing today's small caps from", p.get("as_of"))
    res = res or run()
    with open("small_caps.json", "w") as fh:
        json.dump(res, fh, separators=(",", ":"), default=str)
