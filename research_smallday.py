"""research.yml modes smallday_probe / smallday: intraday trading of small, newly listed companies.

--probe: which data the plan gives (consolidated SIP bars and quotes older than 15 minutes?), how many companies a
shorter minimum history adds, and the real quoted spreads of the names an intraday list would hold."""
from __future__ import annotations

import json
import statistics as stt
import sys
import time
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
import small_caps as SC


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
    monthly = SC.chunked_bars(sorted(names), "1Month", "2016-01-01T00:00:00Z")
    d_ = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00")).date()
    firsts = {s: d_(r[0]["t"]) for s, r in monthly.items() if r}
    today = date(2026, 12, 23)
    pool = [s for s, f in firsts.items() if f >= today - timedelta(days=1096)]
    raw = SC.chunked_bars(pool, "1Day", "2026-10-01T00:00:00Z")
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


if __name__ == "__main__":
    t0 = time.time()
    probe() if "--probe" in sys.argv else None
    print(f"done in {time.time()-t0:.0f}s")
