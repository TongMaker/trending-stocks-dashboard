"""research.yml modes daily_fetch / legs / smalllong / events: studies on full-market (SIP) DAILY bars of every US stock since 2018,
delisted names included where Alpaca still has them. `fetch` downloads once and is cached; the studies only read the cache."""
from __future__ import annotations

import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import numpy as np

import alpaca_api as A
import small_caps as SC

CACHE, START, END = "us_daily.npz", "2018-01-02", "2026-12-24"        # END is exclusive: completed sessions only
EXTRA = ["SPY", "QQQ", "IWM", "BITI", "BITO", "ETHD", "SBIT"]
_gate, _next = threading.Lock(), [0.0]


def paced(symbols, tf, start, gap=0.42):
    """All bars of `symbols`, at most ~140 requests a minute over all threads: the live bots share the limit."""
    out, token = {}, None
    while True:
        with _gate:
            wait = _next[0] - time.time()
            _next[0] = max(time.time(), _next[0]) + gap
        if wait > 0:
            time.sleep(wait)
        for k in range(8):
            try:
                j = A.call("GET", A.DATA + "/v2/stocks/bars" + A._q({
                    "symbols": ",".join(symbols), "timeframe": tf, "start": start + "T00:00:00Z", "end": END + "T00:00:00Z", "limit": 10000,
                    "adjustment": "split", "feed": "sip", "sort": "asc", "page_token": token}), retries=5)
                break
            except Exception as e:
                print(f"retry {tf} {symbols[0]}…: {str(e)[:120]}", flush=True)
                time.sleep(10 + 10 * k)
        for s, rows in (j.get("bars") or {}).items():
            out.setdefault(s, []).extend((r["t"][:10], r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows)
        token = j.get("next_page_token")
        if not token:
            return out


def assets(status):
    out = {}
    for a in A.trade("GET", "/v2/assets", status=status, asset_class="us_equity") or []:
        s, name = a.get("symbol", ""), a.get("name") or ""
        if a.get("exchange") not in SC.EXCHANGES or (status == "active" and not a.get("tradable")):
            continue
        if not re.fullmatch(r"[A-Z]{1,5}", s) or (len(s) == 5 and s[-1] in "WURQ") or SC.EXCLUDE.search(name) or "acquisition" in name.lower():
            continue
        out[s] = (name, bool(a.get("easy_to_borrow")) and bool(a.get("shortable")))
    return out


def fetch():
    t0 = time.time()
    act = assets("active")
    dead = {s: v for s, v in assets("inactive").items() if s not in act}
    syms = sorted(act) + sorted(dead)
    print(f"active {len(act)}, inactive {len(dead)}", flush=True)
    num = lambda s: date.fromisoformat(s).toordinal()
    first = {}
    parts = [syms[i:i + 400] for i in range(0, len(syms), 400)]
    with ThreadPoolExecutor(4) as ex:
        for got in ex.map(lambda p: paced(p, "1Month", "2016-01-01"), parts):
            first.update({s: num(r[0][0]) for s, r in got.items() if r})
    syms = [s for s in syms if s in first]
    print(f"with prices {len(syms)}, of which delisted {sum(s in dead for s in syms)} | {time.time()-t0:.0f}s", flush=True)
    names = EXTRA + syms
    spy = paced(["SPY"], "1Day", START)["SPY"]
    days = np.array([num(r[0]) for r in spy])
    row = {d: i for i, d in enumerate(days)}
    X = np.full((5, len(days), len(names)), np.nan, np.float32)
    col = {s: j for j, s in enumerate(names)}
    parts = [names[i:i + 60] for i in range(0, len(names), 60)]
    done = 0
    with ThreadPoolExecutor(4) as ex:
        for got in ex.map(lambda p: paced(p, "1Day", START), parts):
            for s, rows in got.items():
                for t, *v in rows:
                    i = row.get(num(t))
                    if i is not None:
                        X[:, i, col[s]] = v
            done += 1
            if done % 10 == 0:
                print(f"{done}/{len(parts)} groups | {time.time()-t0:.0f}s", flush=True)
    np.savez(CACHE, days=days, syms=np.array(names), first=np.array([first.get(s, 0) for s in names]), dead=np.array([s in dead for s in names]),
             etb=np.array([act.get(s, ("", False))[1] for s in names]), name=np.array([(act.get(s) or dead.get(s) or ("",))[0][:60] for s in names]), X=X)
    print(f"saved {X.shape} | last session {date.fromordinal(int(days[-1]))} | {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    {"daily_fetch": fetch}[sys.argv[1]]()
