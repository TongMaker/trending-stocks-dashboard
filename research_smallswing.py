"""research.yml mode smallswing: multi-day holding of the DAILY re-ranked small-company top 10, on corrected data.

Corrects two flaws of research_smallcaps.py's first run (Dec 23 2026):
  * Alpaca's free IEX history starts in mid-2020, not 2016, so before ~autumn 2023 old companies looked "newer than
    3 years". Snapshots now start at FIRST = 2023-11 and first bars near the feed's own start are never "new".
  * delisted companies are included (assets with status=inactive) wherever Alpaca still has their bars.
Stage 1 refits the KPI weights (information coefficients, in-sample months only).
Stage 2 simulates a daily portfolio: rank at the close, trade at the NEXT open, COST per side; pre-declared grid of
holding rule x stop x SPY 200-day filter. Choose on FIRST -> IS_END by Sharpe, report IS_END -> today.
"""
from __future__ import annotations

import bisect
import json
import math
import statistics as stt
import time
from datetime import date, datetime, timedelta

import alpaca_api as A
import small_caps as SC

FIRST, IS_END = date(2023, 11, 1), date(2025, 6, 30)
N, COST, REENTRY = 10, 0.003, 5
KEYS = [k for k, _ in SC.KPIS if k != "small"]
RULES = {"leave top 10": {"buffer": 10}, "leave top 20": {"buffer": 20}, "leave top 40": {"buffer": 40},
         "every 5 days": {"every": 5}, "every 10 days": {"every": 10}, "every 21 days": {"every": 21}}
STOPS = [None, 0.08, 0.15]


def spearman(a, b):
    n = len(a)
    if n < 10:
        return None
    ra = {i: r for r, i in enumerate(sorted(range(n), key=lambda i: a[i]))}
    rb = {i: r for r, i in enumerate(sorted(range(n), key=lambda i: b[i]))}
    d2 = sum((ra[i] - rb[i]) ** 2 for i in range(n))
    return 1 - 6 * d2 / (n * (n * n - 1))


def load():
    """(daily bars, first dates, SPY bars, delisted symbols)"""
    act = SC.universe()
    names = {u["sym"]: u["name"] for u in act}
    real = A.trade
    try:                                             # same name/symbol/exchange filters on the inactive list
        A.trade = lambda m, p, **kw: [{**a, "tradable": True} for a in real(m, p, **{**kw, "status": "inactive"}) or []]
        dead = [u for u in SC.universe() if u["sym"] not in names]
    finally:
        A.trade = real
    names.update({u["sym"]: u["name"] for u in dead})
    names = {s: n for s, n in names.items() if "acquisition" not in n.lower()}      # blank-check shells
    monthly = SC.chunked_bars(sorted(names) + (["SPY"] if "SPY" not in names else []), "1Month", "2016-01-01T00:00:00Z", **A.full_market())
    d_ = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).date()
    floor = d_(monthly["SPY"][0]["t"])
    firsts = {s: d_(r[0]["t"]) for s, r in monthly.items() if r and d_(r[0]["t"]) > floor + timedelta(days=62)}
    pool = sorted(s for s, f in firsts.items() if s in names and f >= FIRST - timedelta(days=int(365.25 * SC.NEW_YEARS) + 31))
    raw = SC.chunked_bars(pool + ["SPY"], "1Day", (FIRST - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"), **A.full_market())
    daily = {s: [{"d": d_(r["t"]), "o": r["o"], "h": r["h"], "l": r["l"], "c": r["c"], "v": r.get("v") or 0}
                 for r in rows] for s, rows in raw.items()}
    spy = daily.pop("SPY")
    dead_set, seen = {u["sym"] for u in dead}, {}
    for s in sorted(daily, key=lambda s: s in dead_set):          # active first: drop renamed duplicates
        key = tuple((b["d"], b["c"]) for b in daily[s][:15])
        if key in seen:
            daily[s] = []
        seen.setdefault(key, s)
    daily = {s: b for s, b in daily.items() if len(b) >= 30}
    print(f"feed starts {floor} | active {len(act)}, inactive {len(dead)} | newer companies with prices {len(daily)}, "
          f"of which delisted {sum(1 for s in daily if s in dead_set)}", flush=True)
    return daily, firsts, spy, dead_set


def build(daily, firsts, spy):
    """{session: {sym: {kpi percentile}}} for every session from FIRST (data up to that close only)."""
    sc = [b["c"] for b in spy]
    out = {}
    raw = {b["d"]: [] for b in spy if b["d"] >= FIRST}
    spy3 = {b["d"]: (sc[i] / sc[i - 63] - 1 if i >= 63 else 0.0) for i, b in enumerate(spy)}
    span = timedelta(days=int(365.25 * SC.NEW_YEARS))
    for s, bars in daily.items():
        f = firsts[s]
        for i, b in enumerate(bars):
            d = b["d"]
            if d not in raw or i < 29 or d - f > span or b["c"] < SC.MIN_PRICE:
                continue
            k = SC.kpis(bars[max(0, i - 259):i + 1], f, spy3[d], d)
            if k and k["liq"] >= SC.MIN_DV:
                raw[d].append((s, k))
    for d, rows in raw.items():
        pct = {s: {"_range": k["range"] or 0.0} for s, k in rows}
        for key in KEYS:
            vals = sorted(k[key] for _, k in rows if k[key] is not None)
            for s, k in rows:
                v = k[key]
                pct[s][key] = 50.0 if v is None else 50 * (bisect.bisect_left(vals, v) + bisect.bisect_right(vals, v)) / len(vals)
        out[d] = pct
    return out


def fit(pct, px, sess):
    starts = [d for i, d in enumerate(sess) if d >= FIRST and (i == 0 or d.month != sess[i - 1].month)]
    ic = {k: {"is": [], "oos": []} for k in KEYS}
    for a, b in zip(starts, starts[1:]):
        syms = [s for s in pct[a] if px[s][0]]
        fwd = [last_close(px[s], b) / last_close(px[s], a) - 1 for s in syms]
        for k in KEYS:
            v = spearman([pct[a][s][k] for s in syms], fwd)
            if v is not None:
                ic[k]["is" if b <= IS_END else "oos"].append(v)
    mean = {}
    for k in KEYS:
        t = lambda x: stt.mean(x) / (stt.stdev(x) / math.sqrt(len(x))) if len(x) > 2 and stt.stdev(x) else 0
        i, o = ic[k]["is"], ic[k]["oos"]
        mean[k] = stt.mean(i) if i else 0
        print(f"IC {k:9s} IS {mean[k]:+.3f} (t {t(i):+.1f}, {len(i)} mo) | OOS {stt.mean(o) if o else 0:+.3f} (t {t(o):+.1f}, {len(o)} mo)")
    top = max(mean.values())
    return {k: round(3 * v / top, 2) for k, v in mean.items() if v > 0.01}


def last_close(p, d):
    i = bisect.bisect_right(p[0], d) - 1
    return p[1][max(i, 0)]["c"]


def simulate(ranks, px, spy, sess, n=N, buffer=None, every=None, stop=None, trend=False, cost=COST, weak=0.0, log=None, line=None, acct=None):
    """Daily equity of an equal-slot portfolio; decisions at close i-1, fills at open i. -> {date: return}, stats
    line(sym, position, previous session) -> stop price known before the open; it only ever moves up."""
    sc = [b["c"] for b in spy]
    ma_ok = {b["d"]: (i < 199 or sc[i] > sum(sc[i - 199:i + 1]) / 200) for i, b in enumerate(spy)}
    cash, pos, blocked, rets, trades, eq0, invested = 1.0, {}, {}, {}, [], 1.0, []
    days = [d for d in sess if d >= FIRST]
    for i in range(1, len(days)):
        d, prev = days[i], days[i - 1]
        order = ranks[prev]
        where = {s: r for r, s in enumerate(order)}
        ok = ma_ok[prev] or not trend or weak > 0        # weak > 0: below the 200-day, new positions at that size
        rebalance = every is None or (i - 1) % every == 0

        def close_pos(s, price):
            nonlocal cash
            p = pos.pop(s)
            cash += p["q"] * price * (1 - cost)
            trades.append(price * (1 - cost) / (p["px"] * (1 + cost)) - 1)
            if acct is not None:                          # shares of the starting capital: all costs, net result per trade
                acct["costs"] += p["q"] * price * cost
                acct["deals"].append((d, p["q"] * (price * (1 - cost) - p["px"] * (1 + cost))))
            if log is not None:
                log.append((s, d, p["q"] * (price - p["px"])))
        for s in list(pos):
            b = px[s][2].get(d)
            if b is None:
                if px[s][0][-1] < d:                       # stopped trading: last close, -30% if it had collapsed
                    lc = px[s][1][-1]["c"]
                    close_pos(s, lc * (0.7 if lc < 0.5 * pos[s]["px"] or lc < 1 else 1.0))
                continue
            keep = ok and (not rebalance or where.get(s, 10**6) < (buffer or n))
            if not keep:
                close_pos(s, b["o"])
        if ok and (rebalance or every is None):
            val = cash + sum(p["q"] * p["last"] for p in pos.values())
            for s in order[:n]:
                if len(pos) >= n:
                    break
                b = px[s][2].get(d)
                if s in pos or b is None or blocked.get(s, -99) > i:
                    continue
                amt = min(cash / (1 + cost), val / n * (1.0 if ma_ok[prev] or not trend else weak))
                if amt <= 0.001 * val:
                    break
                pos[s] = {"q": amt / b["o"], "px": b["o"], "last": b["o"], "peak": b["o"], "d0": prev}
                cash -= amt * (1 + cost)
                if acct is not None:
                    acct["costs"] += amt * cost
        for s in list(pos):
            b = px[s][2].get(d)
            if b is None:
                continue
            lvl = pos[s]["px"] * (1 - stop) if stop else None
            if line:
                lvl = pos[s]["lvl"] = max(line(s, pos[s], prev), pos[s].get("lvl", 0.0))
            if lvl and b["l"] <= lvl:
                close_pos(s, min(lvl, b["o"]))
                blocked[s] = i + REENTRY
            else:
                pos[s]["last"] = b["c"]
                pos[s]["peak"] = max(pos[s]["peak"], b["c"])
        eq = cash + sum(p["q"] * p["last"] for p in pos.values())
        invested.append(1 - cash / eq)
        rets[d] = eq / eq0 - 1
        eq0 = eq
    return rets, trades, stt.mean(invested)


def metr(rets, a, b):
    r = [x for d, x in rets.items() if a <= d <= b]
    eq = pk = 1.0
    dd = 0.0
    for x in r:
        eq *= 1 + x
        pk = max(pk, eq)
        dd = min(dd, eq / pk - 1)
    sd = stt.pstdev(r)
    return {"total": round(eq - 1, 4), "sharpe": round(stt.mean(r) / sd * math.sqrt(252), 2) if sd else 0.0, "dd": round(dd, 4)}


def refine():
    """Second question (declared before the run): the live rule (leave top 20, stop 15%) with three market filters and
    with / without names whose 14-day range is under 1% a day (buyout targets pinned at the deal price)."""
    daily, firsts, spy, dead = load()
    sess = [b["d"] for b in spy]
    px = {s: ([b["d"] for b in v], v, {b["d"]: b for b in v}) for s, v in daily.items()}
    pct = build(daily, firsts, spy)
    w = {k: x for k, x in SC.FIXED_WEIGHTS.items() if x}
    OOS0, end = IS_END + timedelta(days=1), sess[-1]
    show = lambda m: f"{m['total']*100:+7.1f}% S {m['sharpe']:5.2f} DD {m['dd']*100:6.1f}%"
    for floor in (0.0, 0.01, 0.015):
        rk = {d: sorted((s for s in p if p[s]["_range"] >= floor), key=lambda s: -sum(p[s][k] * x for k, x in w.items()))
              for d, p in pct.items()}
        pinned = stt.mean(sum(1 for s in sorted(p, key=lambda s: -sum(p[s][k] * x for k, x in w.items()))[:10] if p[s]["_range"] < max(floor, 0.01))
                          for p in pct.values())
        for name, kw in (("cash below 200d", {"trend": True}), ("half size below", {"trend": True, "weak": 0.5}), ("no filter", {})):
            for keep in (15, 20, 25, 30):
                r, tr, inv = simulate(rk, px, spy, sess, buffer=keep, stop=0.15, **kw)
                print(f"REFINE min range {floor:.3f} {name:16s} keep {keep} IS {show(metr(r, FIRST, IS_END))} | OOS {show(metr(r, OOS0, end))} | "
                      f"{len(tr)} tr, invested {inv:.0%}, pinned in top 10 {pinned:.1f}", flush=True)


def concentration():
    """How much of the live rule's result comes from its few best names: rerun without them."""
    daily, firsts, spy, dead = load()
    sess = [b["d"] for b in spy]
    px = {s: ([b["d"] for b in v], v, {b["d"]: b for b in v}) for s, v in daily.items()}
    pct = build(daily, firsts, spy)
    w = {k: x for k, x in SC.FIXED_WEIGHTS.items() if x}
    OOS0, end = IS_END + timedelta(days=1), sess[-1]
    rk = {d: sorted((s for s in p if p[s]["_range"] >= 0.01), key=lambda s: -sum(p[s][k] * x for k, x in w.items())) for d, p in pct.items()}
    for keep in (20, 25, 30, 35, 40):
        gone = set()
        for drop in range(0, 6):
            log, ranks = [], {d: [s for s in r if s not in gone] for d, r in rk.items()}
            r, tr, _ = simulate(ranks, px, spy, sess, buffer=keep, stop=0.15, trend=True, weak=0.5, log=log)
            a, b = metr(r, FIRST, IS_END), metr(r, OOS0, end)
            gain = {}
            for s, d, g in log:
                if d >= OOS0:
                    gain[s] = gain.get(s, 0.0) + g
            best = sorted(gain, key=lambda s: -gain[s])[:1]
            print(f"CONC keep {keep} without {len(gone)} best IS {a['total']*100:+.1f}% OOS {b['total']*100:+.1f}% S {b['sharpe']:.2f} "
                  f"DD {b['dd']*100:.1f}% | next best {best} | removed {sorted(gone)}", flush=True)
            gone |= set(best)


def main():
    t0 = time.time()
    daily, firsts, spy, dead = load()
    sess = [b["d"] for b in spy]
    px = {s: ([b["d"] for b in v], v, {b["d"]: b for b in v}) for s, v in daily.items()}
    print(f"bars loaded {time.time()-t0:.0f}s", flush=True)
    pct = build(daily, firsts, spy)
    sizes = [len(v) for v in pct.values()]
    print(f"{len(pct)} daily screens, candidates per day {min(sizes)}-{max(sizes)} | {time.time()-t0:.0f}s", flush=True)
    W = fit(pct, px, sess)
    live = {k: w for k, w in SC.FIXED_WEIGHTS.items() if w}
    print("REFIT weights:", json.dumps(W))
    OOS0, end = IS_END + timedelta(days=1), sess[-1]
    show = lambda m: f"{m['total']*100:+7.1f}% S {m['sharpe']:5.2f} DD {m['dd']*100:6.1f}%"
    rk = {}
    for nm, w in (("refit", W), ("live", live)):
        tw = sum(w.values())
        rk[nm] = {d: sorted(p, key=lambda s: -sum(p[s][k] * x for k, x in w.items()) / tw) for d, p in pct.items()}
    alln = {d: sorted(p) for d, p in pct.items()}
    spyr = {b["d"]: b["c"] / a["c"] - 1 for a, b in zip(spy, spy[1:]) if b["d"] >= FIRST}
    r_all, _, _ = simulate(alln, px, spy, sess, n=max(sizes), every=21, cost=0)
    for nm, r in (("SPY", spyr), ("all candidates (no cost)", r_all)):
        print(f"BENCH {nm:28s} IS {show(metr(r, FIRST, IS_END))} | OOS {show(metr(r, OOS0, end))}")
    rows = []
    for nm in rk:
        for n in (10, 20):
            r, tr, inv = simulate(rk[nm], px, spy, sess, n=n, every=21)
            print(f"REF {nm} top {n} every 21 days     IS {show(metr(r, FIRST, IS_END))} | OOS {show(metr(r, OOS0, end))} | {len(tr)} trades")
        for rule, kw in RULES.items():
            for stop in STOPS:
                for trend in (False, True):
                    r, tr, inv = simulate(rk[nm], px, spy, sess, stop=stop, trend=trend, **kw)
                    x = {"score": nm, "rule": rule, "stop": stop, "trend": trend, "is": metr(r, FIRST, IS_END),
                         "oos": metr(r, OOS0, end), "trades": len(tr), "invested": round(inv, 2),
                         "worst": round(min(tr), 3) if tr else None, "win": round(sum(t > 0 for t in tr) / max(1, len(tr)), 2)}
                    rows.append((x, r))
                    print(f"== {nm:5s} {rule:13s} stop {str(stop):5s} trend {trend!s:5s} IS {show(x['is'])} | OOS {show(x['oos'])} | "
                          f"{x['trades']} tr, win {x['win']:.0%}, worst {x['worst']}, invested {x['invested']:.0%}", flush=True)
    refit = [q for q in rows if q[0]["score"] == "refit"]
    for f, vals in (("rule", RULES), ("stop", STOPS), ("trend", (False, True))):
        for v in vals:
            q = [x for x, _ in refit if x[f] == v]
            print(f"FACTOR {f}={v}: median Sharpe IS {stt.median(x['is']['sharpe'] for x in q):.2f} OOS {stt.median(x['oos']['sharpe'] for x in q):.2f}")
    best, br = max(refit, key=lambda q: q[0]["is"]["sharpe"])
    print("CHOSEN " + json.dumps(best))
    kw = RULES[best["rule"]]
    r2, _, _ = simulate(rk["refit"], px, spy, sess, stop=best["stop"], trend=best["trend"], cost=2 * COST, **kw)
    print(f"CHOSEN x2 costs IS {show(metr(r2, FIRST, IS_END))} | OOS {show(metr(r2, OOS0, end))}")
    for y in sorted({d.year for d in br}):
        a, b = date(y, 1, 1), date(y, 12, 31)
        print(f"YEAR {y}: chosen {show(metr(br, a, b))} | SPY {show(metr(spyr, a, b))}")
    print("STREAM " + json.dumps({d.isoformat(): round(x, 5) for d, x in br.items()}))
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    import sys
    concentration() if "--concentration" in sys.argv else refine() if "--refine" in sys.argv else main()
