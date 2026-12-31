"""research.yml mode math_fetch: 5-minute bars of the full market since 2018 for three groups, with the gap between bid and ask measured on real quotes.
Downloaded once (almost 3 hours: Alpaca counts the minutes behind every 5-minute bar, not during market hours), kept in the Actions cache, read by research_math.py.

The lists of a month are made at the last close of the month before, from data up to that day, companies that no longer exist included (us_daily.npz):
  trend  the 100 most traded US companies (price >= $5)
  small  the 100 most traded newer companies (first price less than 3 years old, $10M+ a day), as the small-company bots look for them
  fund   40 index, sector, bond, commodity and leveraged funds that were already heavily traded in early 2018 (fixed list)
Every stock also has the month before it joined a list, so that averages over past days exist on its first day."""
from __future__ import annotations

import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

import alpaca_api as A

FILE, START, N, BARS = "us_5min.npz", "2018-01-02", 100, 78
GROUPS = ("fund", "trend", "small")
FUNDS = ("SPY QQQ IWM DIA MDY EFA EEM FXI EWZ EWJ XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE SMH XBI KRE XOP GDX XRT ITB IYR TLT IEF HYG LQD GLD SLV USO UNG "
         "UVXY TQQQ SOXL ARKK").split()
MOMENTS = ((9, 36), (10, 5), (11, 0), (13, 0), (15, 0), (15, 50))        # ET, plus up to 4 minutes: when the gap between bid and ask is measured
SECONDS = {"fund": 2, "trend": 3, "small": 20}                            # length of that look: enough for a quote of nearly every name
ET = ZoneInfo("America/New_York")
Z = "%Y-%m-%dT%H:%M:%SZ"


def utc(d, minute, second=0):
    """ISO time (UTC) of a minute of the day in New York."""
    return (datetime(d.year, d.month, d.day, minute // 60, minute % 60, tzinfo=ET).astimezone(timezone.utc) + timedelta(seconds=second)).strftime(Z)


def pace(busy=1.0):
    """Seconds between two requests of a study: 140 a minute while the market is closed, fewer while it is open, because the live bots share the limit of 200."""
    now = datetime.now(ET)
    return busy if now.weekday() < 5 and 565 <= now.hour * 60 + now.minute < 962 else .42


def sessions(until, start=START):
    """[(day, number of 5-minute bars of its regular session)] from Alpaca's calendar."""
    cal = A.trade("GET", "/v2/calendar", start=start, end=until)
    m = lambda s: int(s[:2]) * 60 + int(s[3:5])
    return [(date.fromisoformat(c["date"]), (m(c["close"]) - m(c["open"])) // 5) for c in cal if start <= c["date"] <= until]


def monthly(P):
    """{(year, month): {"trend": [names], "small": [names]}}: decided at the last close before the month begins."""
    days = [date.fromordinal(int(x)) for x in P["days"]]
    out = {}
    for i, d in enumerate(days):
        nxt = days[i + 1] if i + 1 < len(days) else None
        if nxt and nxt.month == d.month:
            continue
        m = (d.year + (d.month == 12), d.month % 12 + 1)
        out[m] = {}
        for g, src in (("trend", "active"), ("small", "new")):
            ok = np.flatnonzero(P["group"][src][i])
            out[m][g] = [str(s) for s in P["syms"][ok[np.argsort(-P["dv"][i, ok], kind="stable")[:N]]]]
    return out


def slots(d, rows, n):
    """One stock's bars of one day -> array[open/high/low/close/volume, 78]; bars outside the first n slots (after-hours on short days) are left out."""
    t0 = utc(d, 570)
    base = int(t0[11:13]) * 60 + int(t0[14:16])
    out = np.full((5, BARS), np.nan, np.float32)
    for r in rows:
        k = (int(r["t"][11:13]) * 60 + int(r["t"][14:16]) - base) // 5
        if 0 <= k < n and r["t"][:10] == t0[:10]:
            out[:, k] = r["o"], r["h"], r["l"], r["c"], r["v"]
    return out


def gaps(names, start, end):
    """{name: median half of the gap between bid and ask over the quotes of that moment, bps of the price}."""
    out, token = {}, None
    while True:
        j = A.patient(A.DATA + "/v2/stocks/quotes" + A._q({"symbols": ",".join(names), "start": start, "end": end, "feed": "sip", "limit": 10000, "page_token": token}))
        for s, q in (j.get("quotes") or {}).items():
            out.setdefault(s, []).extend(1e4 * (x["ap"] - x["bp"]) / (x["ap"] + x["bp"]) for x in q or [] if x["ap"] >= x["bp"] > 0)
        token = j.get("next_page_token")
        if not token:
            return {s: float(np.median(v)) for s, v in out.items() if v}


def fetch():
    import research_daily as RD
    t0 = time.time()
    P = RD.panel(RD.load())
    lists = monthly(P)
    yesterday = datetime.now(ET).date() - timedelta(days=1)
    cal = sessions(yesterday.isoformat())
    months = [m for m in sorted(lists) if m <= (yesterday.year, yesterday.month)]
    lists = {m: {"fund": FUNDS, **lists[m]} for m in months}
    print(f"{len(cal)} sessions {cal[0][0]} - {cal[-1][0]}, {sum(n < BARS for _, n in cal)} short | {len(months)} monthly lists | {time.time()-t0:.0f}s", flush=True)
    names = sorted({s for m in months for v in lists[m].values() for s in v})
    col = {s: i for i, s in enumerate(names)}

    def want(d):
        nxt = (d.year + (d.month == 12), d.month % 12 + 1)
        return sorted({s for m in ((d.year, d.month), nxt) for v in lists.get(m, {}).values() for s in v} | set(FUNDS))

    def one(x):
        d, n = x
        got = A.bars(want(d), "5Min", utc(d, 570), end=utc(d, 570 + 5 * (n - 1)), feed="sip", long=True)
        s = [k for k in sorted(got) if got[k]]
        return [col[k] for k in s], np.stack([slots(d, got[k], n) for k in s])
    row_day, row_name, bars = [], [], []
    with ThreadPoolExecutor(8) as ex:
        for i, (who, x) in enumerate(ex.map(one, cal)):
            row_day += [i] * len(who)
            row_name += who
            bars.append(x)
            if i % 100 == 0:
                print(f"  bars: {i} of {len(cal)} sessions, {len(row_day):,} stock-days | {time.time()-t0:.0f}s", flush=True)
    bars = np.concatenate(bars)
    print(f"bars done: {bars.shape}, {np.isfinite(bars[:, 3]).sum():,} bars | {time.time()-t0:.0f}s", flush=True)
    rnd, ask = random.Random(5), []
    full = [d for d, n in cal if n == BARS]
    for mi, m in enumerate(months):
        days = [d for d in full if (d.year, d.month) == m]
        for k, (h, mm) in enumerate(MOMENTS):
            d, extra = rnd.choice(days), rnd.randrange(240)
            ask += [(gi, mi, k, d, h * 60 + mm, extra) for gi in range(len(GROUPS))]

    def look(x):
        gi, mi, k, d, minute, extra = x
        g = GROUPS[gi]
        got = gaps(lists[months[mi]][g], utc(d, minute, extra), utc(d, minute, extra + SECONDS[g]))
        return [(gi, mi, k, col[s], h) for s, h in got.items()]
    quote = []
    with ThreadPoolExecutor(8) as ex:
        for i, got in enumerate(ex.map(look, ask)):
            quote += got
            if i % 300 == 0:
                print(f"  quotes: {i} of {len(ask)} looks | {time.time()-t0:.0f}s", flush=True)
    q = np.array([x[:4] for x in quote], np.int32)
    np.savez(FILE, days=np.array([d.toordinal() for d, _ in cal]), bars_of=np.array([n for _, n in cal]), names=np.array(names),
             row_day=np.array(row_day, np.int32), row_name=np.array(row_name, np.int32), bars=bars, months=np.array(months),
             **{f"list_{g}": np.array([[col[s] for s in lists[m][g]] + [-1] * (N - len(lists[m][g])) for m in months], np.int32) for g in GROUPS},
             quote_at=q, quote=np.array([x[4] for x in quote], np.float32))
    for gi, g in enumerate(GROUPS):
        x = np.array([v[4] for v in quote if v[0] == gi])
        at = np.array([v[2] for v in quote if v[0] == gi])
        want_ = sum(len(lists[m][g]) for m in months) * len(MOMENTS)
        print(f"half gap {g}: {len(x)} of {want_} | median by time of day " + ", ".join(f"{h}:{mm:02d} {np.median(x[at == k]):.2f}" for k, (h, mm) in enumerate(MOMENTS)) + " bps", flush=True)
    print(f"saved {FILE} | {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    sys.exit(fetch())
