"""research.yml modes stops_small / stops_intraday: better stops for the stock bots.

Declared before the run:
  * every stop level uses only data known before the bar it is checked on; gaps fill at the open;
  * ONE policy for all five intraday methods, and one for the small-company book, chosen on the in-sample months;
  * adopt only if the choice also beats the live stop out-of-sample (veto, never used to pick another policy);
  * small companies: every policy is averaged over five holding bands and repeated without the best names.
"""
from __future__ import annotations

import bisect
import json
import math
import statistics as stt
import sys
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
import research_smallswing as R
import small_caps as SC
import strategy as S

BANDS = (20, 25, 30, 35, 40)


# ---------------------------------------------------------------- small companies, multi-day
def atr_table(px, n=14):
    """{sym: (dates, ATR as a fraction of the close)} on completed sessions."""
    out = {}
    for s, (days, bars, _) in px.items():
        trs, vals = [], []
        for i, b in enumerate(bars):
            pc = bars[i - 1]["c"] if i else b["o"]
            trs.append(max(b["h"], pc) - min(b["l"], pc))
            w = trs[-n:]
            vals.append(sum(w) / len(w) / b["c"])
        out[s] = (days, vals)
    return out


def small_policies(atr):
    def a(s, d):
        i = bisect.bisect_right(atr[s][0], d) - 1
        return atr[s][1][max(i, 0)]
    clip = lambda x, lo=0.06, hi=0.30: min(hi, max(lo, x))
    P = {"none": lambda s, p, d: 0.0}
    for k in (0.08, 0.10, 0.12, 0.15, 0.20, 0.25):
        P[f"fixed {k:.0%}"] = lambda s, p, d, k=k: p["px"] * (1 - k)
    for k in (2, 3, 4, 5):
        P[f"ATR x{k} from entry"] = lambda s, p, d, k=k: p["px"] * (1 - clip(k * a(s, p["d0"])))
    for k in (0.10, 0.15, 0.20, 0.25):
        P[f"trail {k:.0%}"] = lambda s, p, d, k=k: p["peak"] * (1 - k)
    for k in (3, 4, 5):
        P[f"trail ATR x{k}"] = lambda s, p, d, k=k: p["peak"] * (1 - clip(k * a(s, d)))
    for g in (0.10, 0.20):
        P[f"15%, break-even after +{g:.0%}"] = lambda s, p, d, g=g: p["px"] * (1.0 if p["peak"] >= p["px"] * (1 + g) else 0.85)
    for k in (0.15, 0.20):
        P[f"15%, trail {k:.0%} after +20%"] = lambda s, p, d, k=k: max(p["px"] * 0.85, p["peak"] * (1 - k) if p["peak"] >= p["px"] * 1.2 else 0)
    return P


LIVE_SMALL = "fixed 15%"


def small():
    t0 = time.time()
    daily, firsts, spy, dead = R.load()
    sess = [b["d"] for b in spy]
    px = {s: ([b["d"] for b in v], v, {b["d"]: b for b in v}) for s, v in daily.items()}
    pct = R.build(daily, firsts, spy)
    w = {k: x for k, x in SC.DEFAULT_WEIGHTS.items() if x}
    rk = {d: sorted((s for s in p if p[s]["_range"] >= SC.MIN_RANGE), key=lambda s: -sum(p[s][k] * x for k, x in w.items()))
          for d, p in pct.items()}
    OOS0, end = R.IS_END + timedelta(days=1), sess[-1]
    pol = small_policies(atr_table(px))
    run = lambda ranks, name, keep, **kw: R.simulate(ranks, px, spy, sess, buffer=keep, trend=True, weak=0.5, line=pol[name], **kw)
    chk, _, _ = R.simulate(rk, px, spy, sess, buffer=30, trend=True, weak=0.5, stop=0.15)
    assert chk == run(rk, LIVE_SMALL, 30)[0], "line() must reproduce the live fixed stop"
    # best names of the live rule per period, removed in the robustness run
    best = {}
    for lab, a, b in (("is", R.FIRST, R.IS_END), ("oos", OOS0, end)):
        gain = {}
        for keep in BANDS:
            log = []
            run(rk, LIVE_SMALL, keep, log=log)
            for s, d, g in log:
                if a <= d <= b:
                    gain[s] = gain.get(s, 0.0) + g
        best[lab] = sorted(gain, key=lambda s: -gain[s])[:3]
    gone = set(best["is"]) | set(best["oos"])
    rk2 = {d: [s for s in r if s not in gone] for d, r in rk.items()}
    print(f"removed in the robustness run: {sorted(gone)} | setup {time.time()-t0:.0f}s", flush=True)
    rows, streams = {}, {}
    for name in pol:
        row = {}
        for tag, ranks in (("all", rk), ("ex", rk2)):
            q = [run(ranks, name, keep) for keep in BANDS]
            for lab, a, b in (("is", R.FIRST, R.IS_END), ("oos", OOS0, end)):
                m = [R.metr(r, a, b) for r, _, _ in q]
                row[f"{tag}_{lab}"] = {k: round(stt.mean(x[k] for x in m), 3) for k in ("total", "sharpe", "dd")}
            if tag == "all":
                tr = [t for _, x, _ in q for t in x]
                row.update(trades=round(len(tr) / len(BANDS)), worst=round(min(tr), 3), p5=round(sorted(tr)[len(tr) // 20], 3))
                streams[name] = {d: stt.mean(r[d] for r, _, _ in q) for d in q[0][0]}
        rows[name] = row
        f = lambda m: f"{m['total']*100:+6.1f}% S{m['sharpe']:5.2f} DD{m['dd']*100:6.1f}%"
        print(f"STOP {name:28s} IS {f(row['all_is'])} | OOS {f(row['all_oos'])} || ex-best IS {f(row['ex_is'])} | OOS {f(row['ex_oos'])} | "
              f"{row['trades']} tr, worst {row['worst']:+.0%}, 5% tail {row['p5']:+.0%}", flush=True)
    score = lambda n: rows[n]["all_is"]["sharpe"] + rows[n]["ex_is"]["sharpe"]
    pick = max(rows, key=score)
    for n in sorted(rows, key=score, reverse=True)[:5]:
        print(f"RANK in-sample {n}: {score(n)/2:.2f} (live {score(LIVE_SMALL)/2:.2f})")
    for lab, a, b in (("IS", R.FIRST, R.IS_END), ("OOS", OOS0, end)):
        d = [streams[pick][x] - streams[LIVE_SMALL][x] for x in streams[pick] if a <= x <= b]
        t = stt.mean(d) / (stt.stdev(d) / math.sqrt(len(d))) if len(d) > 2 and stt.stdev(d) else 0.0
        print(f"PICK {pick} minus live, {lab}: {sum(d)*100:+.1f} points, t = {t:.2f}")
    print("CHOSEN " + json.dumps({"pick": pick, **rows[pick]}))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- intraday, five live methods
INTRA = {   # width = initial stop as a multiple of today's; be = to entry after n R; trail = n R behind the best price
    "live": {}, "width x0.5": {"width": 0.5}, "width x0.75": {"width": 0.75}, "width x1.5": {"width": 1.5},
    "width x2": {"width": 2.0}, "width x3": {"width": 3.0}, "width x5": {"width": 5.0},
    "break-even after 1R": {"be": 1.0}, "break-even after 2R": {"be": 2.0},
    "trail 1R": {"trail": 1.0}, "trail 1.5R": {"trail": 1.5}, "trail 2R": {"trail": 2.0},
    "trail 1R after 1R": {"trail": 1.0, "after": 1.0}, "width x2, trail 1R": {"width": 2.0, "trail": 1.0},
    "width x2, break-even after 1R": {"width": 2.0, "be": 1.0},
}


def with_stop(m, width=1.0, be=None, trail=None, after=0.0):
    """The same method with another stop. R = the (new) distance at entry. The stop moves on a bar's close and counts
    from the next bar on; the target stays where the method puts it, and so does its position size."""
    lv, ex, sz = m.levels_side, m.exit_signal, m.size

    def levels_side(entry, b, side):
        stop, target = lv(entry, b, side)
        return entry - (entry - stop) * width, target

    def size(equity, cash, entry, stop):
        return sz(equity, cash, entry, entry - (entry - stop) / width)

    def exit_signal(b, pos):
        sg = 1 if pos["side"] == "long" else -1
        r = pos.setdefault("_r", abs(pos["entry"] - pos["stop"]))
        top = b["h"] if sg > 0 else b["l"]
        pos["_best"] = pk = max(pos.get("_best", pos["entry"]) * sg, top * sg) * sg
        run = (pk - pos["entry"]) * sg
        new = []
        if be and run >= be * r:
            new.append(pos["entry"])
        if trail and run >= after * r:
            new.append(pk - sg * trail * r)
        for x in new:
            if (x - pos["stop"]) * sg > 0:
                pos["stop"] = x
        return ex(b, pos)
    m.levels_side, m.exit_signal, m.size = levels_side, exit_signal, size
    return m


def intraday():
    import picks as P
    import swing as W
    import trader as T
    t0 = time.time()
    IS, OOS = (tuple(date.fromisoformat(x) for x in S.SPLIT[k]) for k in ("is", "oos"))
    d0 = datetime(IS[0].year, IS[0].month, IS[0].day, tzinfo=timezone.utc)
    raw = A.bars(sorted(set(P.UNIVERSE) | {"SPY"}), "1Day", (d0 - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    daily = {s: W.add_daily_indicators(W.daily_bars(r)) for s, r in raw.items()}
    trending = P.allowed_by_day(P.prepare(daily, P.UNIVERSE), sorted(b["d"] for b in daily["SPY"]), "day", 10)
    ever = sorted({s for d, v in trending.items() if IS[0] <= d <= OOS[1] for s in v})
    raw5 = A.bars(ever + ["SPY"], "5Min", (d0 - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    by = {5: {}, 15: {}}
    for s in list(raw5):
        rows = raw5.pop(s)
        by[15][s] = S.add_indicators(S.to_bars(S.resample(rows, 15), 15))
        by[5][s] = S.add_indicators(S.to_bars(rows, 5))
    spy = {tf: v.pop("SPY") for tf, v in by.items()}
    print(f"{len(ever)} stocks | {time.time()-t0:.0f}s", flush=True)
    res = {}
    for name, kw in INTRA.items():
        for key in T.DEFAULT.split(","):
            v = S.LIVE_VARIANTS.get(key, {"tf": 5, "cfg": {}})
            for lab, span in (("is", IS), ("oos", OOS)):
                m = with_stop(S.make(key, spy[v["tf"]], **v["cfg"]), **kw)
                m.allowed = trending
                r = S.simulate(by[v["tf"]], m, 100_000.0, days=span)
                res[(name, key, lab)] = (S.metrics(r), [e for _, e in r["curve"]])
        row = {}
        for lab in ("is", "oos"):                      # the five sleeves together, as they trade live
            cs = [res[(name, k, lab)][1] for k in T.DEFAULT.split(",")]
            eq = [100_000.0] + [stt.mean(x) for x in zip(*cs)]
            rr = [b / a - 1 for a, b in zip(eq, eq[1:])]
            pk, dd = eq[0], 0.0
            for e in eq:
                pk = max(pk, e)
                dd = min(dd, e / pk - 1)
            row[lab] = {"total": eq[-1] / eq[0] - 1, "sharpe": stt.mean(rr) / stt.pstdev(rr) * math.sqrt(252), "dd": dd, "rets": rr}
        res[name] = row
        each = " ".join(f"{k} {res[(name, k, 'is')][0]['total_return']*100:+.1f}/{res[(name, k, 'oos')][0]['total_return']*100:+.1f}" for k in T.DEFAULT.split(","))
        n = sum(res[(name, k, "oos")][0]["trades"] for k in T.DEFAULT.split(","))
        f = lambda m: f"{m['total']*100:+6.2f}% S{m['sharpe']:5.2f} DD{m['dd']*100:6.2f}%"
        print(f"STOP {name:30s} IS {f(row['is'])} | OOS {f(row['oos'])} | {each} | {n} OOS trades", flush=True)
    pick = max(INTRA, key=lambda n: res[n]["is"]["sharpe"])
    for lab in ("is", "oos"):
        d = [a - b for a, b in zip(res[pick][lab]["rets"], res["live"][lab]["rets"])]
        t = stt.mean(d) / (stt.stdev(d) / math.sqrt(len(d))) if stt.stdev(d) else 0.0
        print(f"PICK {pick} minus live, {lab}: {sum(d)*100:+.2f} points, t = {t:.2f}")
    print(f"CHOSEN {pick} | done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    intraday() if "--intraday" in sys.argv else small()
