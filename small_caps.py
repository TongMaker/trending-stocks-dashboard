"""Small-company screener for the "Small companies" tab -> run/small_caps.json (once a day; reused while fresh).

1. Universe: every active, tradable US stock on Alpaca listed on NYSE / Nasdaq / AMEX, minus ETFs, funds, warrants,
   units, rights and preferreds (by name and symbol pattern).
2. Newer companies: first traded within the last NEW_YEARS years; price >= MIN_PRICE; $10M+ a day (MIN_DV); moving 1%+ a day (MIN_RANGE).
   All prices and volumes are those of the full market (SIP; the free plan has them once they are 15 minutes old), and the rules and KPIs are those
   of the training and the test (research_daily.panel / score_of; tests/test_small_caps.py compares the two rankings), so the bot trades the list
   that was tested. Until Dec 24 2026 the list came from IEX prices and an estimated volume floor: 5 to 7 of its top 10 were in the test's.
3. KPIs per candidate, each turned into a 0–100 percentile among all candidates (higher = more potential):
     mom3 / mom6  3- and 6-month return (6-month: since the first trade if younger)
     rs           3-month return minus SPY's
     trend        above the 50-day average, above the 200-day (when it exists), 50-day rising
     high         close / 52-week high (near the high = strong)
     liq          average 20-day dollar volume, geometric (easier, cheaper to trade)
     range        14-day ATR as % of price (room to move)
     surge        10-day / 60-day average volume (new interest)
     new          months since the first trade (newer = higher)
     small        market cap from Finnhub (smaller = higher; top names only, others neutral)
   Score = weighted average of the percentiles (DEFAULT_WEIGHTS; the page lets you change them).
4. Honesty check: the same screen run on data up to ~3 months ago, then the top 20's actual return since, against
   all candidates of that day (delisted stocks are missing from Alpaca's list — a survivorship bias for everyone).
"""
from __future__ import annotations

import bisect
import json
import math
import os
import re
import statistics as st
import sys
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
from common import ET, published, read_json, trained, ts, write_json, write_run

NEW_YEARS, MAX_AGE, OLD_DAYS = 3, 1096, 1155         # days since the first of the month with the first price / since the first listing (Finnhub)
MIN_PRICE, MIN_DV = 2.0, 10e6
EXCHANGES = {"NYSE", "NASDAQ", "AMEX"}
EXCLUDE = re.compile(r"\b(ETF|ETN|Fund|Trust|Warrant|Warrants|Unit|Units|Rights?|Preferred|Depositary Shares|"
                     r"Notes?|Bond|Acquisitions?|Index|iShares|SPDR|ProShares|Direxion|Invesco|Vanguard)\b", re.I)
KPIS = [("mom3", "3-month momentum"), ("mom6", "6-month momentum"), ("rs", "Strength vs SPY"),
        ("trend", "Trend"), ("high", "Near 52-week high"), ("liq", "Liquidity"), ("range", "Daily range"),
        ("surge", "Volume surge"), ("new", "Newness"), ("small", "Small size"),
        ("rev", "1-month pullback"), ("momx", "6-month momentum, skip last month"), ("lowvol", "Calm price"),
        ("seasoned", "Listed longer")]
# Fixed weights (the fallback of the monthly training) from research_smallswing.py (Dec 23 2026, corrected data): each KPI's in-sample information
# coefficient (rank correlation with the next month's return, 2023-11 -> 2025-06), scaled so the largest = 3. The first
# fit (research_smallcaps.py) was contaminated: the free feed starts in 2018-2020, so in mid-2023 old companies counted
# as "newer". Its weights, held monthly (top 10), made -3.8% out-of-sample on clean data.
FIXED_WEIGHTS = {"lowvol": 3.0, "high": 2.55, "new": 2.44, "liq": 2.42, "mom6": 2.19, "momx": 1.91, "trend": 0.92,
                   "mom3": 0, "rs": 0, "range": 0, "surge": 0, "small": 0, "rev": 0, "seasoned": 0}
UNSHOWN = ("small", "rev", "lowvol", "seasoned", "new", "exchange")          # raw values that only repeat another field of a row (its percentiles keep them all)
DEFAULT_WEIGHTS = {**{k: 0 for k in FIXED_WEIGHTS}, **trained("small", FIXED_WEIGHTS, FIXED_WEIGHTS)}      # retrain.py renews them every month
TOP_ROWS, PROFILE_N, LOOKBACK = 150, 40, 63
MIN_RANGE = 0.01     # 14-day average daily range; below it a "calm" stock is usually a buyout target pinned at the deal price
VERSION = 7          # bump when the KPIs change, to recompute today's cached screen


LISTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "listed.json")


def older() -> dict:
    """{symbol: first listing} of companies older than their prices at Alpaca (they changed exchange, ticker or share class). Prices alone take them for
    new; the live ranking, the training and the test all leave them out once they were listed more than three years ago."""
    return {s: date.fromisoformat(d) for s, d in (read_json(LISTED).get("older") or {}).items()}


def listed_long_ago(ipo, today):
    """True when the first listing (Finnhub) shows an old company whose bars merely start late."""
    try:
        return (today - (ipo if isinstance(ipo, date) else date.fromisoformat(ipo))).days > OLD_DAYS
    except (TypeError, ValueError):
        return False


def update_listed(firsts, budget=600):
    """Ask Finnhub, once per symbol of {symbol: month of the first price}, when the company was first listed."""
    import fundamentals as F
    file, t0 = read_json(LISTED), time.time()
    asked, out = set((file.get("asked") or "").split()), dict(file.get("older") or {})
    todo = [s for s in sorted(firsts) if s not in asked] if os.environ.get("FINNHUB_API_KEY") else []
    for s in todo:
        if time.time() - t0 > budget:
            break
        try:
            ipo = (F._get("/stock/profile2", symbol=s) or {}).get("ipo")
            asked.add(s)
            if ipo and date.fromisoformat(ipo) < firsts[s] - timedelta(days=60):
                out[s] = ipo
        except Exception as e:                           # asked again next time
            print(f"listing date of {s}: {str(e)[:80]}")
        time.sleep(1.05)
    if todo:
        write_json(LISTED, {"as_of": datetime.now(timezone.utc).date().isoformat(), "older": dict(sorted(out.items())), "asked": " ".join(sorted(asked))})
    print(f"listing dates: {len(todo)} symbols to ask, {len(asked)} known, {len(out)} companies older than their prices | {time.time() - t0:.0f}s", flush=True)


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


SEEN_FROM = date(2016, 2, 15)        # Alpaca's history begins in 2016: a stock that is there from the start is older


def chunked_bars(symbols, timeframe, start, chunk=200, **kw):
    """Bars of thousands of stocks. Complete or an error: the bot would sell a stock that is missing here for having left the list."""
    out = {}
    for i in range(0, len(symbols), chunk):
        out.update(A.bars(symbols[i:i + chunk], timeframe, start, adjustment="split", long=True, **kw))
    return out


def sma(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def kpis(bars, first: date, spy_ret3, today: date):
    """Raw KPI values from full-market daily bars [{d, o, h, l, c, v}] up to the evaluation day (None with too little history)."""
    c = [b["c"] for b in bars]
    money = [math.log(b["c"] * b["v"]) for b in bars[-20:] if b["c"] * b["v"] > 0]
    if len(c) < 30 or len(money) < 15:
        return None
    ret = lambda n: c[-1] / c[-n - 1] - 1 if len(c) > n else c[-1] / c[0] - 1
    s50, s200 = sma(c, 50), sma(c, 200)
    s50_prev = sum(c[-60:-10]) / 50 if len(c) >= 60 else None
    trs = [(max(b["h"], a["c"]) - min(b["l"], a["c"])) / b["c"] for a, b in zip(bars[-15:], bars[-14:])]
    v10, v60 = [b["v"] for b in bars[-10:]], [b["v"] for b in bars[-60:]]
    trend = 0.0
    if s50:
        trend += 1 if c[-1] > s50 else 0
        trend += (1 if c[-1] > s200 else 0) if s200 else 0.5
        trend += (1 if s50_prev and s50 > s50_prev else 0)
    rng, month = sum(trs) / len(trs), ret(20)
    age_m = (today - first).days / 30.4
    return {"price": c[-1], "mom3": ret(63), "mom6": ret(126), "rs": ret(63) - spy_ret3, "trend": trend / 3,
            "high": c[-1] / max(c[-252:]), "liq": math.exp(sum(money) / len(money)), "range": rng,
            "surge": (sum(v10) / len(v10)) / (sum(v60) / len(v60)) if sum(v60) else None,
            "new": -age_m, "ret1m": month,
            "rev": -month,                                                     # last month's losers score high
            "momx": (1 + ret(126)) / (1 + month) - 1,                          # 6-month momentum without the last month
            "lowvol": -rng,                                                    # calmer stocks score high
            "seasoned": age_m}


# ---- the intraday list ("Day trade"): needs only a few days of trading, so companies count from their first week
DAY_MIN_BARS, DAY_MIN_PRICE, DAY_MIN_DV, DAY_N = 3, 5.0, 20e6, 10


def day_kpis(bars, first, upto):
    """Trading KPIs from completed daily bars [{d, o, h, l, c, v}] (full-market volume); None when not tradable enough."""
    if len(bars) < DAY_MIN_BARS or bars[-1]["c"] < DAY_MIN_PRICE:
        return None
    last = bars[-21:]
    dv = sorted(b["c"] * b["v"] for b in last[-20:])
    if dv[len(dv) // 2] < DAY_MIN_DV:
        return None
    trs = [(max(b["h"], a["c"]) - min(b["l"], a["c"])) / b["c"] for a, b in zip(last[-11:], last[-10:])]
    prior = [b["v"] for b in last[:-1]]
    c = [b["c"] for b in last]
    return {"dv": dv[len(dv) // 2], "dv1": c[-1] * last[-1]["v"], "range": sum(trs) / len(trs),
            "surge": last[-1]["v"] / (sum(prior) / len(prior)) if sum(prior) else 1.0, "ret1": c[-1] / c[-2] - 1,
            "move1": abs(c[-1] / c[-2] - 1), "ret5": c[-1] / c[max(0, len(c) - 6)] - 1, "age": (upto - first).days, "price": c[-1]}


def ranks(rows, key):
    """{symbol: percentile 0-100}, ties averaged."""
    vals = sorted(r[key] for r in rows)
    return {r["sym"]: 50 * (bisect.bisect_left(vals, r[key]) + bisect.bisect_right(vals, r[key])) / len(vals) for r in rows}


def day_list(rows, rule, n=DAY_N):
    """Today's `n` symbols by one ranking rule; `rows` = day_kpis of every eligible company."""
    if not rows:
        return []
    big = [r for r in rows if r["dv1"] >= 50e6] or rows
    if rule == "blend":                                 # money traded + room to move + new interest + yesterday's move
        p = [ranks(rows, k) for k in ("dv1", "range", "surge", "move1")]
        key, pool = (lambda r: sum(x[r["sym"]] for x in p)), rows
    else:
        key, pool = {"active": (lambda r: r["dv1"], rows), "movers": (lambda r: r["range"], big), "surge": (lambda r: r["surge"], big),
                     "strong": (lambda r: r["ret5"], big), "newest": (lambda r: -r["age"], rows)}[rule]
    return [r["sym"] for r in sorted(pool, key=key, reverse=True)[:n]]


OPEN_MIN_SHARES, OPEN_DAYS = 1000, 14                    # "opening" list: IEX shares in the first 5 minutes; days of history


def opening_bars(symbols, day):
    """{symbol: IEX volume 09:30-09:35 ET on `day`}."""
    a = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET).astimezone(timezone.utc)
    z = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {s: r[0]["v"] for s, r in A.bars(sorted(symbols), "5Min", z(a), end=z(a + timedelta(minutes=4))).items() if r}


def opening_list(vols, usual):
    """[[symbol, times its usual first-5-minute volume], ...], highest first (research_smallday.py, list "opening")."""
    rv = {s: v / usual[s] for s, v in vols.items() if usual.get(s) and v >= OPEN_MIN_SHARES}
    return [[s, round(x, 2)] for s, x in sorted(rv.items(), key=lambda kv: -kv[1])]


DAY_RULE = "blend"
DAY_PARTS = {"dv1": "dollar volume", "range": "daily range", "surge": "volume surge", "move1": "yesterday's move"}
Z = lambda pct: round((pct - 50) / 28.9, 2)              # percentile -> about standard deviations, as on the trending page


def market_lists(day_rows, hold_rows, session):
    """The Market tab's four small-company lists, in the shape of picks.json."""
    p = {k: ranks(day_rows, k) for k in DAY_PARTS}
    top = lambda syms, parts, w: [{"sym": s, "rank": i + 1, "parts": parts(s),
                                   "score": round(sum(v * w[k] for k, v in parts(s).items()) / sum(w.values()), 2)} for i, s in enumerate(syms)]
    hw = {k: v for k, v in DEFAULT_WEIGHTS.items() if v and k != "small"}
    hold = {r["sym"]: r for r in hold_rows[:10]}
    dw = {k: 1 for k in DAY_PARTS}
    lists = {"active": day_list(day_rows, "active"), "day": day_list(day_rows, DAY_RULE), "hold": list(hold), "newest": day_list(day_rows, "newest")}
    return {"session": session, "lists": lists, "feature_label": {**DAY_PARTS, **dict(KPIS)}, "eligible": len(day_rows),
            "periods": {"day": {"label": "Day trade", "of": len(day_rows), "weights": dw, "top": top(lists["day"], lambda s: {k: Z(p[k][s]) for k in DAY_PARTS}, dw)},
                        "hold": {"label": "Hold for days", "of": len(hold_rows), "weights": hw, "top": top(lists["hold"], lambda s: {k: Z(hold[s]["pct"].get(k, 50)) for k in hw}, hw)}}}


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
        r.setdefault("pct", {})[key] = 100 * (lo + 0.5 * eq) / len(vals)


def score(r, weights):
    tw = sum(weights.values()) or 1
    return sum(r["pct"].get(k, 50.0) * w for k, w in weights.items()) / tw


def screen(daily, firsts, names, spy, upto: date, old=None):
    """Candidates after the session `upto` and their KPIs, using data up to it only. old: listing dates of companies older than their prices."""
    sc = [b["c"] for b in spy if b["d"] <= upto]
    spy3 = sc[-1] / sc[-64] - 1 if len(sc) > 64 else 0.0
    rows = []
    for s, bars in daily.items():
        f, b = firsts.get(s), [x for x in bars if x["d"] <= upto]
        if not f or f <= SEEN_FROM or (upto - f).days > MAX_AGE or not b or b[-1]["d"] != upto or listed_long_ago((old or {}).get(s), upto):
            continue
        k = kpis(b, f, spy3, upto)
        if k and k["price"] >= MIN_PRICE and k["liq"] >= MIN_DV and k["range"] >= MIN_RANGE:
            rows.append({"sym": s, **names.get(s, {}), "first": f.isoformat(), **k})
    for key, _ in KPIS:
        if key != "small":
            percentiles(rows, key)
    return rows


def profiles(syms, cache):
    """Finnhub profile2 (market cap, IPO date, industry) for a few names; reuses today's cache."""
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
                      "ipo": p.get("ipo"), "industry": p.get("finnhubIndustry"),
                      "fname": p.get("name"), "as_of_day": today}
        except Exception as e:
            print(f"profile {s}: {e}")
        time.sleep(1.05)
    return out


def run(upto: date | None = None):
    """The scan after the last finished session, or as it was after the session `upto`."""
    t0 = time.time()
    today, known = datetime.now(timezone.utc).date(), older()
    uni = universe()
    names = {u["sym"]: {"name": u["name"], "exchange": u["exchange"]} for u in uni}
    monthly = chunked_bars(sorted(names), "1Month", "2016-01-01T00:00:00Z", **A.full_market())
    firsts = {s: ts(r[0]["t"]).astimezone(ET).date() for s, r in monthly.items() if r}
    newer = [s for s, d in firsts.items() if d > SEEN_FROM and (today - d).days <= MAX_AGE + LOOKBACK * 2]          # the look-back check needs some that are older by now
    print(f"universe {len(uni)} stocks | monthly history {len(monthly)} | newer than {NEW_YEARS}y: {len(newer)} | "
          f"{time.time()-t0:.0f}s", flush=True)
    raw = chunked_bars(newer + ["SPY"], "1Day", (today - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"), **A.full_market())
    et = datetime.now(ET)
    done = upto + timedelta(days=1) if upto else et.date() + timedelta(days=(et.hour, et.minute) >= (16, 20))      # today's bar is unfinished before: completed days only
    daily = {s: b for s, rows in raw.items() if (b := [{"d": d, **{k: r[k] for k in "ohlcv"}} for r in rows if (d := ts(r["t"]).astimezone(ET).date()) < done])}
    spy = daily.pop("SPY")
    session, day_rows = spy[-1]["d"], []
    for s, b in daily.items():
        young = (session - firsts[s]).days <= MAX_AGE and b[-1]["d"] == session
        k = day_kpis(b[-21:], b[0]["d"] if len(b) < 21 else firsts[s], session) if young else None
        if k:
            day_rows.append({"sym": s, **k})
    rows = screen(daily, firsts, names, spy, session, known)
    prev = published().get("small_caps") or {}
    rows.sort(key=lambda r: score(r, {k: w for k, w in DEFAULT_WEIGHTS.items() if k != "small"}), reverse=True)
    prof = profiles([r["sym"] for r in rows[:PROFILE_N]], prev.get("profiles"))
    late = {r["sym"] for r in rows if listed_long_ago((prof.get(r["sym"]) or {}).get("ipo"), session)}       # not in data/listed.json yet (retrain.py asks monthly)
    if late:
        print(f"dropped, first listed over {NEW_YEARS} years ago: {' '.join(sorted(late))}", flush=True)
        rows = [r for r in rows if r["sym"] not in late]
        for key, _ in KPIS:
            if key != "small":
                percentiles(rows, key)
    for r in rows:
        p = prof.get(r["sym"])
        r["small"] = -p["market_cap"] if p and p.get("market_cap") else None
        if p:
            r.update({k: p.get(k) for k in ("market_cap", "industry")})
    percentiles(rows, "small")
    for r in rows:
        r["score"] = score(r, DEFAULT_WEIGHTS)
    rows.sort(key=lambda r: r["score"], reverse=True)
    day_rows = [r for r in day_rows if r["sym"] not in late and not listed_long_ago(known.get(r["sym"]), session)]
    market = market_lists(day_rows, rows, session.isoformat())
    print(f"intraday list: {len(day_rows)} companies trade enough, youngest {min((r['age'] for r in day_rows), default=0)} days | "
          f"{' '.join(market['lists']['day'])}", flush=True)
    hist = {}
    for d in [b["d"] for b in spy][-OPEN_DAYS:]:
        try:
            for s, v in (opening_bars([r["sym"] for r in day_rows], d) if day_rows else {}).items():
                hist.setdefault(s, []).append(v)
        except Exception as e:
            print(f"opening volume {d}: {e}", flush=True)
    market["usual_open"] = {s: round(sum(v) / len(v)) for s, v in hist.items() if len(v) >= DAY_MIN_BARS and sum(v)}
    print(f"usual opening volume known for {len(market['usual_open'])} companies", flush=True)
    # ---- honesty check: screen as of ~3 months ago, then the realised return since
    val = None
    if len(spy) > LOOKBACK + 1:
        t_then = spy[-LOOKBACK - 1]["d"]
        then = screen(daily, firsts, names, spy, t_then, known)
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
                   "top": [{"sym": r["sym"], "score": round(r["score"], 1), "fwd": round(r["fwd"], 4)} for r in top]}
    out_rows = []
    for r in rows[:TOP_ROWS]:
        bars = daily[r["sym"]]
        wk = [bars[i]["c"] for i in range(len(bars) - 1, -1, -5)][::-1][-53:]
        out_rows.append({k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items() if k not in UNSHOWN}
                        | {"pct": {k: round(v, 2) for k, v in r["pct"].items()}, "score": round(r["score"], 2), "w": [round(x, 3) for x in wk], "w_end": bars[-1]["d"].isoformat()})
    res = {"version": VERSION, "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "as_of_day": today.isoformat(),
           "universe": {"assets": len(uni), "with_history": len(monthly), "newer": len(newer), "candidates": len(rows),
                        "rest": {r["sym"]: r["first"] for r in rows[TOP_ROWS:]}},                    # candidates beyond `rows`: the record needs them all (tracked.py)
           "rules": {"new_years": NEW_YEARS, "min_price": MIN_PRICE, "min_dollar_volume": MIN_DV, "min_range": MIN_RANGE},
           "kpis": [{"key": k, "label": l} for k, l in KPIS], "default_weights": DEFAULT_WEIGHTS,
           "rows": out_rows, "market": market, "validation": val, "profiles": prof}
    print(f"small caps: {len(rows)} candidates, top {out_rows[0]['sym'] if out_rows else '-'} | validation "
          f"{json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in (val or {}).items() if k != 'top'})} | "
          f"{time.time()-t0:.0f}s", flush=True)
    return res


if __name__ == "__main__":
    p = published().get("small_caps") or {} if "--if-stale" in sys.argv else {}
    fresh = p.get("as_of_day") == datetime.now(timezone.utc).date().isoformat() and p.get("rows") and p.get("version") == VERSION and p.get("default_weights") == DEFAULT_WEIGHTS
    if fresh:
        print("reusing today's small caps from", p["as_of"])
    write_run("small_caps", p if fresh else run())
