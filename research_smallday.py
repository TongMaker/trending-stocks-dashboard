"""research.yml modes smallday_probe / smallday: intraday trading of small, newly listed companies.

--probe: which data the plan gives (consolidated SIP bars and quotes older than 15 minutes?), how many companies a
shorter minimum history adds, and the real quoted spreads of the names an intraday list would hold."""
from __future__ import annotations

import bisect
import json
import multiprocessing as mp
import random
import statistics as stt
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
import small_caps as SC
import strategy as S


def get(path, **p):
    return A.call("GET", A.DATA + path + A._q(p), retries=6)


def probe():
    for feed in ("iex", "sip"):
        for sym, a, b in (("AAPL", "2024-01-03T14:30:00Z", "2024-01-03T21:00:00Z"), ("CHYM", "2026-12-22T14:30:00Z", "2026-12-22T21:00:00Z")):
            try:
                j = get("/v2/stocks/bars", symbols=sym, timeframe="5Min", start=a, end=b, limit=1000, feed=feed)
                r = (j.get("bars") or {}).get(sym) or []
                print(f"PROBE bars {feed} {sym}: {len(r)} bars, volume {sum(x['v'] for x in r):,}")
            except Exception as e:
                print(f"PROBE bars {feed} {sym}: {e}")
    uni = SC.universe()
    names = {u["sym"]: u for u in uni}
    monthly = SC.chunked_bars(sorted(names), "1Month", "2016-01-01T00:00:00Z", **A.full_market())
    d_ = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).date()
    firsts = {s: d_(r[0]["t"]) for s, r in monthly.items() if r}
    today = date(2026, 12, 23)
    pool = [s for s, f in firsts.items() if f >= today - timedelta(days=1096)]
    raw = SC.chunked_bars(pool, "1Day", "2026-10-01T00:00:00Z", **A.full_market())
    rows = []
    for s, b in raw.items():
        dv = sorted(x["c"] * x["v"] for x in b[-20:])
        if len(b) < 3 or b[-1]["c"] < SC.MIN_PRICE:
            continue
        rng = stt.mean((x["h"] - x["l"]) / x["c"] for x in b[-14:])
        rows.append({"s": s, "n": len(b), "dv": dv[len(dv) // 2], "rng": rng, "px": b[-1]["c"], "first": firsts[s]})
    for lo in (3, 5, 10, 20, 30):
        q = [r for r in rows if r["n"] >= lo and r["dv"] >= SC.MIN_DV]
        print(f"PROBE history >= {lo} days: {len(q)} candidates; listed under 60 days: {sum(r['n'] < 40 for r in q)}")
    act = sorted((r for r in rows if r["dv"] >= SC.MIN_DV), key=lambda r: -r["rng"])
    for nm, group in (("widest range", act[:25]), ("largest volume", sorted(act, key=lambda r: -r["dv"])[:25]), ("calmest", [r for r in act if r["rng"] > 0.01][-25:])):
        res = []
        for r in group:
            sp = []
            for hh, mm in ((15, 0), (16, 30), (18, 30), (20, 30)):
                try:
                    a = f"2026-12-22T{hh}:{mm:02d}:00Z"
                    j = get("/v2/stocks/quotes", symbols=r["s"], start=a, end=f"2026-12-22T{hh}:{mm + 4:02d}:00Z", limit=200, feed="sip")
                    sp += [1e4 * (q["ap"] - q["bp"]) / (q["ap"] + q["bp"]) for q in (j.get("quotes") or {}).get(r["s"]) or [] if q["ap"] > q["bp"] > 0]
                except Exception as e:
                    print("PROBE quotes:", str(e)[:120])
                    break
            if sp:
                res.append((r["s"], stt.median(sp), r["rng"], r["dv"]))
        if res:
            print(f"PROBE half-spread bps, {nm}: median {stt.median(x[1] for x in res):.1f}; daily range median {stt.median(x[2] for x in res):.1%} | "
                  + " ".join(f"{s} {h:.0f}" for s, h, *_ in res), flush=True)


# ---------------------------------------------------------------- the study (all of this declared before the run)
# 1. Every session, rank the newer companies (first trade within 3 years, at least 3 completed sessions, price >= $5, median
#    full-market dollar volume >= $20M) from data up to the previous close, 8 ways; each list = 10 names. "opening" uses
#    today's first 5 minutes (IEX volume vs. the stock's own usual first 5 minutes), known at 09:35.
# 2. All 20 intraday methods on IEX 5-minute bars (what the live bot sees), default and tuned settings, on every list.
#    Costs per side: 2 bps slippage + the MEAN half-spread measured on full-market quotes of that list's own names.
# 3. Chosen on START -> IS_END only: the 3 best method + list pairs by Sharpe (>= 100 trades, one per method), then the GRID
#    below for those three, again in-sample only. 2026 is reported and can only veto.
START, IS_END, OOS_END = date(2024, 1, 2), date(2025, 12, 31), date(2026, 12, 22)
RULES = ["hold", "active", "movers", "surge", "strong", "newest", "blend", "opening"]
METHODS = ["orb", "sip", "v3", "mr", "ldm", "nm", "vwt", "gapgo", "gapfade", "bbmr", "squeeze", "macd", "ema", "donch",
           "vwapz", "drive", "rs", "pdh", "kelt", "st"]
GRID = [{"max_atr": 0.03}, {"stop_atr": 1.0}, {"stop_atr": 2.0}, {"stop_atr": 3.0}, {"rr": 1.5}, {"rr": 3.0}, {"rr": 10.0, "time_stop_min": 390},
        {"rr": 10.0, "time_stop_min": 390, "max_atr": 0.03}, {"entry": "limit"}, {"entry": "limit", "max_atr": 0.03}, {"daily_trend": True},
        {"rel_strength": True}, {"daily_trend": True, "rel_strength": True}, {"max_entries_per_day": 1}, {"skip_lunch": True},
        {"time_stop_min": 120}, {"time_stop_min": 240}]
MIN_TRADES = 100
YEARS = [(date(2024, 1, 2), date(2024, 12, 31)), (date(2025, 1, 1), IS_END), (date(2026, 1, 1), OOS_END)]
HALF = {}                     # list rule -> mean half-spread, bps
D = {}                        # shared with the worker processes (fork)


def patient(symbols, tf, a, b, feed="iex"):
    for k in range(8):
        try:
            return A.bars(symbols, tf, a, end=b, feed=feed)
        except Exception as e:
            err = e
            time.sleep(10 + 10 * k)
    raise err


def many(symbols, tf, a, b, feed, chunk=200):
    out = {}
    with ThreadPoolExecutor(2) as ex:
        for got in ex.map(lambda i: patient(symbols[i:i + chunk], tf, a, b, feed), range(0, len(symbols), chunk)):
            out.update(got)
    return out


def load(t0, more=None):
    """Prices, lists and spreads -> D, HALF. more(sess, top, daily): adds further lists with their daily bars (research_memory.py)."""
    d_ = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(S.ET).date()
    end = "2026-12-23T00:00:00Z"
    uni = [u["sym"] for u in SC.universe()]
    firsts = {s: d_(r[0]["t"]) for s, r in many(uni, "1Month", "2016-01-01T00:00:00Z", end, "sip").items() if r}
    pool = [s for s, f in firsts.items() if f >= START - timedelta(days=1130) and f > date(2016, 1, 31)]
    raw = many(pool + ["SPY"], "1Day", "2023-01-01T00:00:00Z", end, "sip")
    daily = {s: [{"d": d_(r["t"]), "o": r["o"], "h": r["h"], "l": r["l"], "c": r["c"], "v": r["v"]} for r in rows] for s, rows in raw.items()}
    spy = daily.pop("SPY")
    dates = {s: [b["d"] for b in v] for s, v in daily.items()}
    first = {s: v[0] if v[0] > date(2023, 1, 10) else firsts[s] for s, v in dates.items() if v}
    sess = [b["d"] for b in spy if START <= b["d"] <= OOS_END]
    print(f"universe {len(uni)} | newer pool {len(pool)} | sessions {len(sess)} | {time.time()-t0:.0f}s", flush=True)
    top, elig = {r: {} for r in RULES}, {}
    prev_of = {b["d"]: a["d"] for a, b in zip(spy, spy[1:])}
    W = {k: v for k, v in SC.FIXED_WEIGHTS.items() if k != "small"}
    sd = [b["d"] for b in spy]
    for d in sess:
        up, rows, hold = prev_of[d], [], []
        i = bisect.bisect_right(sd, up)
        spy3 = spy[i - 1]["c"] / spy[i - 64]["c"] - 1
        for s, bars in daily.items():
            if s not in first or first[s] < up - timedelta(days=1096):
                continue
            j = bisect.bisect_right(dates[s], up)
            if not j or dates[s][j - 1] != up:
                continue
            k = SC.day_kpis(bars[max(0, j - 21):j], first[s], up)
            if k:
                rows.append({"sym": s, **k})
                h = SC.kpis(bars[max(0, j - 260):j], first[s], spy3, up)
                if h and (h["range"] or 0) >= SC.MIN_RANGE:
                    hold.append({"sym": s, **h})
        elig[d] = [r["sym"] for r in rows]
        for key in W:
            SC.percentiles(hold, key)
        top["hold"][d] = [r["sym"] for r in sorted(hold, key=lambda r: -SC.score(r, W))[:10]]
        for rule in RULES[1:-1]:
            top[rule][d] = SC.day_list(rows, rule)
    n = [len(v) for v in elig.values()]
    young = sum(1 for d in sess for s in top["blend"][d] if (d - first[s]).days < 45)
    print(f"eligible companies a day: {min(n)}-{max(n)} | under 45 days old in the blend list: {young} of {10*len(sess)} | {time.time()-t0:.0f}s", flush=True)
    vols = {}

    def opening(d):
        a = datetime(d.year, d.month, d.day, 9, 30, tzinfo=S.ET).astimezone(timezone.utc)
        z = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
        g = patient(elig[d], "5Min", z(a), z(a + timedelta(minutes=4))) if elig[d] else {}
        return d, {s: r[0]["v"] for s, r in g.items() if r}
    with ThreadPoolExecutor(3) as ex:
        vols = dict(ex.map(opening, sess))
    hist = {}
    for d in sess:
        rv = {s: v / (sum(hist[s][-14:]) / len(hist[s][-14:])) for s, v in vols[d].items() if len(hist.get(s, [])) >= 3 and v >= 1000}
        top["opening"][d] = sorted(rv, key=rv.get, reverse=True)[:10]
        for s, v in vols[d].items():
            hist.setdefault(s, []).append(v)
    print(f"opening volumes done | {time.time()-t0:.0f}s", flush=True)
    if more:
        more(sess, top, daily)
    months = sorted({(d.year, d.month) for d in sess})
    want = {m: {s for r in top for d in sess if (d.year, d.month) == m for s in top[r][d]} for m in months}
    rows5 = {}

    def month(m):
        y, k = m
        nxt = (y + (k == 12), k % 12 + 1)
        syms = sorted(want.get(m, set()) | want.get(nxt, set())) + ["SPY"]
        out = {}
        for i in range(0, len(syms), 40):
            for s, r in patient(syms[i:i + 40], "5Min", f"{y}-{k:02d}-01T00:00:00Z", f"{nxt[0]}-{nxt[1]:02d}-01T00:00:00Z" if m != (2026, 12) else end).items():
                out[s] = [(x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]) for x in r if "13:30" <= x["t"][11:16] < "21:00"]
        return out
    with ThreadPoolExecutor(2) as ex:
        for got in ex.map(month, [(2023, 12)] + months):
            for s, r in got.items():
                rows5.setdefault(s, []).extend(r)
    print(f"5-minute bars {sum(map(len, rows5.values())):,} for {len(rows5)} symbols | {time.time()-t0:.0f}s", flush=True)
    rnd = random.Random(7)
    for rule in top:
        got, ask = [], [(d, rnd.choice(top[rule][d])) for d in rnd.sample([d for d in sess if top[rule][d]], 40)]

        def spread(x):
            d, s = x
            a = datetime(d.year, d.month, d.day, rnd.choice((10, 11, 13, 15)), rnd.randrange(55), tzinfo=S.ET).astimezone(timezone.utc)
            for _ in range(4):
                try:
                    j = get("/v2/stocks/quotes", symbols=s, start=a.strftime("%Y-%m-%dT%H:%M:%SZ"), end=(a + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ"), limit=300, feed="sip")
                    q = [1e4 * (q["ap"] - q["bp"]) / (q["ap"] + q["bp"]) for q in (j.get("quotes") or {}).get(s) or [] if q["ap"] > q["bp"] > 0]
                    return stt.median(q) if q else None
                except Exception:
                    time.sleep(10)
        with ThreadPoolExecutor(2) as ex:
            got = [min(x, 100) for x in ex.map(spread, ask) if x]
        HALF[rule] = round(stt.mean(got), 1)
        print(f"SPREAD {rule}: half-spread mean {HALF[rule]} bps, median {stt.median(got):.1f} ({len(got)} samples)", flush=True)
    used = set().union(*want.values())
    D.update(rows5=rows5, top=top, sess=sess, daily={s: v for s, v in daily.items() if s in used})


def task(a):
    """One list, one year: every config -> (daily returns, trade figures)."""
    rule, (lo, hi), cfgs = a
    allowed = {d: set(v) for d, v in D["top"][rule].items() if lo <= d <= hi}
    days = {}
    for d, v in allowed.items():
        for s in v:
            days.setdefault(s, []).append(d)
    first = (lo - timedelta(days=35)).isoformat()
    series = {}
    for s, ds in days.items():
        rows = [dict(zip("tohlcv", r)) for r in D["rows5"].get(s, []) if first <= r[0][:10] <= hi.isoformat()]
        bars = S.to_bars(rows, 5)
        if len(bars) > 60:
            keep = set(ds)
            series[s] = [b for b in S.add_indicators(bars) if b["day"] in keep]
    spy = S.add_indicators(S.to_bars([dict(zip("tohlcv", r)) for r in D["rows5"]["SPY"] if first <= r[0][:10] <= hi.isoformat()], 5))
    out = []
    for key, tuned, extra in cfgs:
        cfg = {**S.IMPROVED.get(key, {}), **S.LIVE_VARIANTS.get(key, {}).get("cfg", {})} if tuned == "improved" else {}
        known = S.METHODS[key](None).cfg
        m = S.METHODS[key](spy, **{**cfg, **{k: v for k, v in extra.items() if k in known}})
        for k, v in extra.items():                       # limits every method has, whether or not it lists them
            if k not in known:
                setattr(m.p, k, v)
        m.allowed = allowed
        m.p.costs = S.Costs(slippage_bps=2.0, half_spread_bps=HALF[rule])
        if key == "nm":
            m.cfg["syms"] = sorted(series)
            m.p.max_positions, m.p.max_notional_pct = 5, 0.20
        r = S.simulate(series, m, 100_000.0, days=(lo, hi))
        eq = [100_000.0] + [x[1] for x in r["curve"]]
        T, paid = r["trades"], {}
        for t in T:
            paid[t["t1"][:10]] = paid.get(t["t1"][:10], 0.0) + t["cost"]
        out.append(([(d, b / a - 1) for (d, _), a, b in zip(r["curve"], eq, eq[1:])], len(T), sum(t["pnl"] > 0 for t in T),
                    sum(t["gross"] for t in T) / 1e5, sum(t["cost"] for t in T) / 1e5,
                    {d: paid[d] / a for (d, _), a in zip(r["curve"], eq) if d in paid}))
    return out


def joined(parts):
    r = [x for p in parts for _, x in p[0]]
    eq, hi, dd = 1.0, 1.0, 0.0
    for x in r:
        eq *= 1 + x
        hi = max(hi, eq)
        dd = min(dd, eq / hi - 1)
    sd = stt.pstdev(r) if len(r) > 1 else 0
    n = sum(p[1] for p in parts)
    return {"ret": round(eq - 1, 4), "sharpe": round(stt.mean(r) / sd * 252 ** 0.5, 2) if sd else None, "dd": round(dd, 4), "trades": n,
            "win": round(sum(p[2] for p in parts) / n, 3) if n else None, "gross": round(sum(p[3] for p in parts), 4), "cost": round(sum(p[4] for p in parts), 4)}


def supports(key, extra):
    probe = S.METHODS[key](None)
    return all(k in probe.cfg or k in ("time_stop_min", "rr", "max_entries_per_day") for k in extra)


def show(tag, rule, cfg, a, b):
    f = lambda m: f"{m['ret']*100:+7.2f}% (gross {m['gross']*100:+6.1f}%, S {m['sharpe'] or 0:5.2f}, DD {m['dd']*100:.1f}%, {m['trades']} tr)"
    print(f"{tag} {rule:8s} {cfg[0]:8s} {cfg[1]:8s} {json.dumps(cfg[2]):40s} IS {f(a)} | OOS {f(b)}", flush=True)


def study():
    t0 = time.time()
    load(t0)
    cfgs = [(k, t, {}) for k in METHODS for t in ("default", "improved") if t == "default" or S.IMPROVED.get(k) or S.LIVE_VARIANTS.get(k, {}).get("cfg")]
    jobs = [(r, y, cfgs) for r in RULES for y in YEARS]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        res = ex.map(task, jobs, chunksize=1)
    rows = []
    for i, rule in enumerate(RULES):
        a = res[3 * i:3 * i + 3]
        for k, c in enumerate(cfgs):
            rows.append((rule, c, joined([a[0][k], a[1][k]]), joined([a[2][k]])))
    rows.sort(key=lambda r: -(r[2]["sharpe"] if r[2]["sharpe"] is not None and r[2]["trades"] >= MIN_TRADES else -99))
    print("DATA " + json.dumps({"half": HALF, "n": len(rows)}))
    for r in rows:
        show("ALL", *r)
    ok = [r for r in rows if r[2]["trades"] >= MIN_TRADES]
    print(f"COUNT {len(ok)} pairs | net positive IS {sum(r[2]['ret'] > 0 for r in ok)}, OOS {sum(r[3]['ret'] > 0 for r in ok)}, both "
          f"{sum(r[2]['ret'] > 0 and r[3]['ret'] > 0 for r in ok)} | gross positive in both {sum(r[2]['gross'] > 0 and r[3]['gross'] > 0 for r in ok)}")
    for rule in RULES:
        q = [r for r in ok if r[0] == rule]
        if q:
            print(f"LIST {rule:8s} median IS {stt.median(r[2]['ret'] for r in q)*100:+.1f}% OOS {stt.median(r[3]['ret'] for r in q)*100:+.1f}% | gross IS "
                  f"{stt.median(r[2]['gross'] for r in q)*100:+.1f}% OOS {stt.median(r[3]['gross'] for r in q)*100:+.1f}%")
    best = []
    for r in ok:
        if r[1][0] not in [b[1][0] for b in best]:
            best.append(r)
    best = best[:3]
    jobs, gs = [], []
    for rule, c, _, _ in best:
        g = [(c[0], c[1], e) for e in [{}] + GRID if supports(c[0], e)]
        gs.append(g)
        jobs += [(rule, y, g) for y in YEARS]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        res = ex.map(task, jobs, chunksize=1)
    chosen = []
    for i, (rule, c, _, _) in enumerate(best):
        a = res[3 * i:3 * i + 3]
        q = [(rule, x, joined([a[0][k], a[1][k]]), joined([a[2][k]]), a[2][k][0]) for k, x in enumerate(gs[i])]
        for r in q:
            show("GRID", *r[:4])
        pick = max((r for r in q if r[2]["trades"] >= MIN_TRADES), key=lambda r: r[2]["sharpe"] or -99)
        show("CHOSEN", *pick[:4])
        chosen.append(pick)
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    probe() if "--probe" in sys.argv else study()
