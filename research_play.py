"""research.yml modes math_play_fetch / math_play: opening breakouts in the "stocks in play" of the WHOLE market, the best-known published claim for day trading
(Zarattini, Barbon, Aziz 2024: 2016-2023, 20 stocks a day, Sharpe ratio 2.8 after commissions, but without the gap between bid and ask).
Until now this project had tried it only on small lists (rows 14, 20 and 43 of PROGRESS.md) and never at real quotes.

Data: every full session Feb 2018 - Dec 2026. Candidates known the evening before: price >= $5, $25M+ traded a day, daily range 1.5%+ (companies that no longer exist
included). Their volume in the first five minutes is compared with the same five minutes of the 14 sessions before; the 25 highest are kept with 1-minute bars at the
prices of that day (not adjusted for later splits). For 500 random breakouts the exact trade that set off the order, the quotes right after it and the rest of that
minute show what an order really paid and how often it was stopped within its first minute.

Declared before the first run (Dec 31 2026).
Published rule: the 20 stocks with the highest ratio (at least 1); first five minutes up -> buy when the price passes their high, down -> sell short below their low;
stop at 10% of the average daily range (14 days) from the entry; everything else sold at the close.
Grid around it: 5 / 10 / 20 stocks x stop 10% / 25% / 50% / 100% of the range x both sides / long only x entry until 10:00 / any time = 48 setups.
Money: an equal part per stock, less if the stop would cost more than 1% of that part; 100% of the money at most (the published version with up to 4 x is shown too).
Costs: entries and stops pay what the 500 real breakouts paid one second after the trade that set them off (by thirds of the daily range), sales at the close half the gap.
On a pretend market without any effect both directions lose exactly these costs (checked before the first run).
Two results: the published rule on the time after its publication (Mar 2024 - Dec 2026), and the monthly search of research_math.py (the 5 best setups of the last
1 / 3 / 6 / 12 / 24 months trade the next month; window chosen on Mar 2020 - Dec 2022, checked on 2023-26). They pass with the same five conditions; t >= 2.6, because
they make ten routes in total. Random yardstick: the same trades with a coin toss for the direction."""
from __future__ import annotations

import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import numpy as np

import alpaca_api as A
from intraday_data import ET, Z, pace, sessions, utc

FILE, TOP, MIN = "us_play.npz", 25, 390
PRICE, MONEY, MOVES, DAYS, LEAST, SAMPLE = 5.0, 25e6, .015, 14, 5, 500
STOPS, COUNTS, UNTIL = (.10, .25, .50, 1.0), (5, 10, 20), (30, MIN)
ODD = set("BCGHIMNPQRTUVWZ479")                    # trade conditions that do not count for a bar's high and low (odd lots, average prices, late reports ...)


def candidates(d):
    """{day index: (columns, average daily range as a share of the price)} from data up to the session before."""
    import research_daily as RD
    H, L, C, V = (d["X"][i].astype(np.float64) for i in range(1, 5))
    stock = np.array([s not in RD.EXTRA for s in d["syms"]])
    P = RD.lag(C)
    with np.errstate(divide="ignore", invalid="ignore"):
        money = RD.roll(np.log(np.where(C * V > 0, C * V, np.nan)), 20, 15)
        rng = RD.roll((np.fmax(H, P) - np.fmin(L, P)) / C, DAYS, 10)
        ok = np.isfinite(C) & (C >= PRICE) & stock & (money >= np.log(MONEY)) & (rng >= MOVES)
    return {i + 1: (np.flatnonzero(ok[i]), rng[i]) for i in range(len(C)) if ok[i].any()}


def first_five(m):
    """(direction, price of the order) of the opening range in 1-minute bars m[5, 390]; None = not traded or no direction."""
    seen = np.flatnonzero(np.isfinite(m[3, :5]))
    if len(seen) < 3:
        return None
    side = int(np.sign(m[3, seen[-1]] - m[0, seen[0]]))
    return (side, float(np.nanmax(m[1, :5]) if side > 0 else np.nanmin(m[2, :5]))) if side else None


def breakout(m, side, px):
    """Minute in which the price first passes px after 9:35 (None = never)."""
    with np.errstate(invalid="ignore"):
        k = np.flatnonzero(m[1, 5:] > px if side > 0 else m[2, 5:] < px)
    return int(k[0]) + 5 if len(k) else None


def fetch():
    import research_daily as RD
    t0, ask = time.time(), A.patient
    A.patient = lambda url: ask(url, pace())                                                          # A.bars(long=True) uses it too
    d = RD.load()
    syms = [str(s) for s in d["syms"]]
    C = candidates(d)
    row = {int(x): i for i, x in enumerate(d["days"])}
    yesterday = datetime.now(ET).date() - timedelta(days=1)
    cal = [x for x, n in sessions(yesterday.isoformat()) if n == 78 and x.toordinal() in row and row[x.toordinal()] in C]
    print(f"{len(cal)} full sessions {cal[0]} - {cal[-1]} | candidates a day {np.mean([len(C[row[x.toordinal()]][0]) for x in cal]):.0f} | {time.time()-t0:.0f}s", flush=True)

    def opening(x):
        names, got = [syms[j] for j in C[row[x.toordinal()]][0]], {}
        for i in range(0, len(names), 900):
            got.update(A.bars(names[i:i + 900], "5Min", utc(x, 570), end=utc(x, 570), feed="sip", long=True))
        return {s: r[0]["v"] for s, r in got.items() if r}
    past, picks, ratio = {}, [], []
    with ThreadPoolExecutor(8) as ex:
        for i, vol in enumerate(ex.map(opening, cal)):
            usual = {s: past[s][-DAYS:] for s in vol if len(past.get(s, ())) >= LEAST}
            r = {s: vol[s] / (sum(u) / len(u)) for s, u in usual.items() if sum(u) > 0 and vol[s] >= 5000}
            top = sorted(r, key=lambda s: -r[s])[:TOP]
            picks.append(top)
            ratio.append([r[s] for s in top])
            for s, v in vol.items():
                past.setdefault(s, []).append(v)
            if i % 200 == 0:
                print(f"  openings: {i} of {len(cal)} | {time.time()-t0:.0f}s", flush=True)

    def minutes(i):
        out = np.full((TOP, 5, MIN), np.nan, np.float32)
        if picks[i]:
            t = utc(cal[i], 570)
            base = int(t[11:13]) * 60 + int(t[14:16])
            got = A.bars(sorted(picks[i]), "1Min", t, end=utc(cal[i], 959), feed="sip", adjustment="raw", long=True)
            for j, s in enumerate(picks[i]):
                for b in got.get(s, []):
                    k = int(b["t"][11:13]) * 60 + int(b["t"][14:16]) - base
                    if 0 <= k < MIN:
                        out[j, :, k] = b["o"], b["h"], b["l"], b["c"], b["v"]
        return out
    bars = np.empty((len(cal), TOP, 5, MIN), np.float32)
    with ThreadPoolExecutor(8) as ex:
        for i, x in enumerate(ex.map(minutes, range(len(cal)))):
            bars[i] = x
            if i % 400 == 0:
                print(f"  minutes: {i} of {len(cal)} | {time.time()-t0:.0f}s", flush=True)
    col = {s: j for j, s in enumerate(syms)}
    rng = np.full((len(cal), TOP), np.nan, np.float32)
    for i, x in enumerate(cal):
        for j, s in enumerate(picks[i]):
            rng[i, j] = C[row[x.toordinal()]][1][col[s]]
    # what an order really pays: the trade that sets it off, the quotes right after it, and how far the price came back within that minute
    events = []
    for i in range(len(cal)):
        for j, s in enumerate(picks[i][:20]):
            f = first_five(bars[i, j])
            k = breakout(bars[i, j], *f) if f and ratio[i][j] >= 1 and bars[i, j, 0, :5][np.isfinite(bars[i, j, 0, :5])][0] >= PRICE else None
            if k:
                events.append((i, j, s, *f, k))
    events = random.Random(8).sample(events, min(SAMPLE, len(events)))
    sec = lambda t: int(t[11:13]) * 3600 + int(t[14:16]) * 60 + float(t[17:].rstrip("Z"))

    def paid(e):
        i, j, s, side, px, k = e
        got, token = [], None
        while True:
            g = A.patient(A.DATA + "/v2/stocks/trades" + A._q({"symbols": s, "start": utc(cal[i], 570 + k), "end": utc(cal[i], 571 + k), "feed": "sip", "limit": 10000, "page_token": token}))
            got += [(v["t"], v["p"]) for v in (g.get("trades") or {}).get(s) or [] if not ODD & set(v.get("c") or [])]
            token = g.get("next_page_token")
            if not token:
                break
        n = next((n for n, (_, p) in enumerate(got) if side * (p - px) > 1e-6), None)
        if n is None:
            return None
        t = got[n][0]
        back = max([side * (px - p) for _, p in got[n:]] + [0]) / px                                    # the furthest the price came back in that minute, share of the price
        end = (datetime.strptime(t[:19], "%Y-%m-%dT%H:%M:%S") + timedelta(seconds=7)).strftime(Z)
        g = A.patient(A.DATA + "/v2/stocks/quotes" + A._q({"symbols": s, "start": t, "end": end, "feed": "sip", "limit": 10000}))
        q = [v for v in (g.get("quotes") or {}).get(s) or [] if v["ap"] >= v["bp"] > 0]
        if not q:
            return None
        at = lambda wait: next((v for v in reversed(q) if sec(v["t"]) - sec(t) <= wait), q[0])
        cost = lambda v: 1e4 * side * ((v["ap"] if side > 0 else v["bp"]) / px - 1)
        return i, j, k, side, cost(at(0)), cost(at(1)), cost(at(5)), 1e4 * (at(1)["ap"] - at(1)["bp"]) / (at(1)["ap"] + at(1)["bp"]), back
    with ThreadPoolExecutor(8) as ex:
        f = np.array([x for x in ex.map(paid, events) if x], np.float32)
    print(f"real breakouts {len(f)} of {len(events)} | paid beyond the order's price, bps (mean, median): at once {f[:, 4].mean():.1f}, {np.median(f[:, 4]):.1f} | after 1 second {f[:, 5].mean():.1f}, "
          f"{np.median(f[:, 5]):.1f} | after 5 seconds {f[:, 6].mean():.1f}, {np.median(f[:, 6]):.1f} | half gap {f[:, 7].mean():.1f}, {np.median(f[:, 7]):.1f} | {time.time()-t0:.0f}s", flush=True)
    who = sorted({s for p in picks for s in p})
    at = {s: j for j, s in enumerate(who)}
    np.savez(FILE, days=np.array([x.toordinal() for x in cal]), names=np.array(who), bars=bars, range=rng, fills=f,
             picks=np.array([[at[s] for s in p] + [-1] * (TOP - len(p)) for p in picks], np.int32), ratio=np.array([r + [np.nan] * (TOP - len(r)) for r in ratio], np.float32))
    print(f"saved {FILE} | {time.time()-t0:.0f}s", flush=True)


# ---------------------------------------------------------------- the study
def trade(m, side, px, k, dist, way=None):
    """One trade in 1-minute bars from minute k, in which the price broke through px (upwards or downwards: way, normally the trade's own side), stop `dist` (share of
    the price) away: (result if stopped within the entry minute, result if not, 0 = that is open / 1 = certainly stopped / 2 = certainly not, was the later exit a stop).
    Results as shares of the entry price, before costs."""
    way = way or side
    o, h, low, c = m[0], m[1], m[2], m[3]
    entry = max(px, o[k]) if way > 0 else min(px, o[k])                                                # opened beyond the order: filled there
    stop = entry * (1 - side * dist)
    worst = low if side > 0 else h
    after = way != side or entry != px                                                                 # prices beyond px, or a whole minute beyond it, come after the entry
    known = 2 if side * (worst[k] - stop) > 0 else 1 if after or side * (c[k] - stop) <= 0 else 0
    with np.errstate(invalid="ignore"):
        hit = np.flatnonzero(side * (worst[k + 1:] - stop) <= 0)
    if len(hit):
        j = k + 1 + int(hit[0])
        out = min(stop, o[j]) if side > 0 else max(stop, o[j])
    else:
        out = c[np.flatnonzero(np.isfinite(c))[-1]]
    return -dist, side * (out / entry - 1), known, bool(len(hit))


def trades(z):
    """Every breakout of the 25 stocks of every day: arrays by event; results[event, stop, (as published, the other direction)] after costs at 1 x and 1.5 x and before."""
    B, R, ratio, f = z["bars"], z["range"], z["ratio"], z["fills"]
    cut = np.quantile(R[np.isfinite(R)], [1 / 3, 2 / 3])
    third = lambda x: np.searchsorted(cut, x)
    ft = third(R[f[:, 0].astype(int), f[:, 1].astype(int)])
    jump = np.array([max(0, 1e4 * s * (B[int(a), int(b), 0, int(k)] / first_five(B[int(a), int(b)])[1] - 1)) for a, b, k, s in f[:, :4]])     # the bars show it: not twice
    slip = np.array([np.clip((f[:, 5] - jump)[ft == t], -50, 200).mean() for t in range(3)]) / 1e4      # paid beyond the order's price, or beyond the first price of the minute
    gap = np.array([np.clip(f[ft == t, 7], 0, 200).mean() for t in range(3)]) / 1e4
    back = f[:, 8] / R[f[:, 0].astype(int), f[:, 1].astype(int)]                                      # came back within the entry minute, in average daily ranges
    p_stop = []
    for x in STOPS:                                                                                   # of the breakouts whose first minute leaves it open: share really stopped in it
        open_ = [trade(B[int(a), int(b)], int(s), first_five(B[int(a), int(b)])[1], int(k), x * R[int(a), int(b)])[2] == 0 for a, b, k, s in f[:, :4]]
        n = np.array(open_)
        p_stop.append(float((back[n] >= x).mean()) if n.sum() >= 10 else 1.0)
    print("costs by thirds of the daily range, bps: beyond the order " + " / ".join(f"{1e4*v:.1f}" for v in slip) + ", half gap " + " / ".join(f"{1e4*v:.1f}" for v in gap)
          + f" | {np.mean(jump > 0):.0%} of the minutes opened beyond the order, on average by {jump[jump > 0].mean() if (jump > 0).any() else 0:.1f}"
          + " | stopped within the first minute where the bar leaves it open: " + ", ".join(f"stop {x:.0%} {p:.0%}" for x, p in zip(STOPS, p_stop)), flush=True)
    ev, res = [], []
    for i in range(len(B)):
        for j in range(TOP):
            f5 = first_five(B[i, j]) if z["picks"][i, j] >= 0 and ratio[i, j] >= 1 else None
            first = B[i, j, 0, :5][np.isfinite(B[i, j, 0, :5])]
            if not f5 or not np.isfinite(R[i, j]) or first[0] < PRICE:
                continue
            k = breakout(B[i, j], *f5)
            ev.append((i, j, z["picks"][i, j], f5[0], k if k else -1))
            r = np.zeros((len(STOPS), 2, 3), np.float32)
            if k:
                t = third(R[i, j])
                for a, x in enumerate(STOPS):
                    for b, side in enumerate((f5[0], -f5[0])):
                        lost, later, known, stopped = trade(B[i, j], side, f5[1], k, x * R[i, j], f5[0])
                        p = (p_stop[a], 1.0, 0.0)[known]
                        gross = p * lost + (1 - p) * later
                        enter = 2 * gap[t] - slip[t] if b else slip[t]                              # the other direction trades at the other side of the same quotes
                        cost = enter + p * slip[t] + (1 - p) * (slip[t] if stopped else gap[t])
                        r[a, b] = gross - cost, gross - 1.5 * cost, gross
            res.append(r)
    return np.array(ev), np.array(res)


def setups():
    return [(n, a, both, until) for n in COUNTS for a in range(len(STOPS)) for both in (True, False) for until in UNTIL]


def daily(ev, res, R, days, which=0, side=None, drop=None, most=1.0):
    """[setup, day] returns; which: 0 after costs, 1 costs x 1.5, 2 before costs; side: per event 0 = as published, 1 = the other direction."""
    pos = np.zeros(len(ev), int)                                                                     # place among the day's tradable stocks (highest ratio first)
    for i in range(1, len(ev)):
        pos[i] = pos[i - 1] + 1 if ev[i, 0] == ev[i - 1, 0] else 0
    side = np.zeros(len(ev), int) if side is None else side
    out = np.zeros((len(setups()), days))
    way = np.where(side == 0, ev[:, 3], -ev[:, 3])
    for s, (n, a, both, until) in enumerate(setups()):
        use = (pos < n) & (ev[:, 4] >= 0) & (ev[:, 4] < until) & (both | (way > 0))
        if drop is not None:
            use &= ~drop
        size = np.minimum(most, .01 / (STOPS[a] * R[ev[:, 0], ev[:, 1]])) / n
        np.add.at(out[s], ev[use, 0], (size * res[np.arange(len(ev)), a, side, which])[use])
    return out


def main():
    import research_math as M
    t0 = time.time()
    z = np.load(FILE)
    z = {k: z[k] for k in z.files}
    days = [date.fromordinal(int(x)) for x in z["days"]]
    ev, res = trades(z)
    R, D = z["range"], len(days)
    took = ev[:, 4] >= 0
    print(f"{D} sessions {days[0]} - {days[-1]} | {len(ev):,} opening ranges, {took.sum():,} breakouts ({took.mean():.0%}), {len(np.unique(ev[:, 2])):,} companies | average daily range {np.nanmean(R):.1%} | {time.time()-t0:.0f}s", flush=True)
    for a, x in enumerate(STOPS):
        g = res[took, a, 0]
        print(f"  stop {x:.0%} of the range: per trade before costs {1e4*g[:, 2].mean():+.1f} bps, after {1e4*g[:, 0].mean():+.1f} bps, won {np.mean(g[:, 0] > 0):.0%} | the other direction before costs {1e4*res[took, a, 1, 2].mean():+.1f} bps", flush=True)
    names = setups()
    say = lambda s: f"{s[0]} stocks, stop {STOPS[s[1]]:.0%}, {'both sides' if s[2] else 'long only'}, entry {'any time' if s[3] == MIN else 'until 10:00'}"
    net, dear, free = (daily(ev, res, R, D, w) for w in range(3))
    big = daily(ev, res, R, D, 0, most=4.0)
    T = type("T", (), {"date": days})
    a, b = M.parts(T)
    ym = np.array([d.year * 12 + d.month - 1 for d in days])
    year = lambda x: " ".join(f"{y}: {np.prod(1 + x[[d.year == y for d in days]]) - 1:+.1%}" for y in sorted({d.year for d in days}))
    for i in np.argsort(-M.sharpe(net[:, a | b]))[:8]:
        print(f"  best afterwards (not tradable knowledge): {say(names[i])} | 2020-22 {M.line(net[i, a])} | 2023-26 {M.line(net[i, b])} | before costs {M.line(free[i, a | b])}", flush=True)
    rng = np.random.default_rng(6)
    coins = [rng.integers(0, 2, len(ev)) for _ in range(20)]
    toss = [daily(ev, res, R, D, 0, c) for c in coins]
    who = np.unique(ev[:, 2])
    gone = [np.isin(ev[:, 2], rng.choice(who, len(who) // 5, replace=False)) for _ in range(40)]
    less = [daily(ev, res, R, D, 0, drop=g) for g in gone]
    p = names.index((20, 0, True, MIN))
    print(f"PUBLISHED rule | all years {year(net[p])} | up to 4 x: {year(big[p])}", flush=True)
    print(f"  before costs | {year(free[p])} | Feb 2018 - 2023 {M.line(free[p, [d < date(2024, 1, 1) for d in days]])}", flush=True)
    since = np.array([d >= date(2024, 3, 1) for d in days])
    judge(M, "published rule since its publication", net[p], dear[p], since, [t[p] for t in toss], [x[p] for x in less], a)
    rows = {}
    for w in M.WINDOWS:
        (x, y, f), picks = M.search(net, [net, dear, free], ym, w)
        rows[w] = (x, y, picks)
        print(f"SEARCH breakouts, last {w:2d} months, 5 best | 2020-22 {M.line(x[a])} | 2023-26 {M.line(x[b])} | without costs {M.line(f[b])}", flush=True)
    W = max(M.WINDOWS, key=lambda w: float(M.sharpe(rows[w][0][a])))
    x, y, _ = rows[W]
    judge(M, f"search breakouts, {W} months", x, y, b, [M.search(t, [t], ym, W)[0][0] for t in toss], [M.search(v, [v], ym, W)[0][0] for v in less], a)
    print(f"done | {time.time()-t0:.0f}s", flush=True)


def judge(M, title, base, dear, when, rand, draws, before):
    """The declared rule on the days `when`."""
    total = lambda x: float(np.prod(1 + x) - 1)
    last, mine = np.flatnonzero(when)[-252:], total(base[when])
    r, d = [total(x[when]) for x in rand], [total(x[when]) for x in draws]
    c = {"t >= 2.6": mine > 0 and M.tstat(base[when]) >= 2.6, "costs x 1.5": total(dear[when]) > 0, "better than random": np.mean([mine > x for x in r]) >= .95,
         "without a fifth": np.mean([x > 0 for x in d]) >= .75, "last 12 months": total(base[last]) > 0}
    print(f"RESULT {title} | 2020-22 {M.line(base[before])} | check {M.line(base[when])} | costs x 1.5: {total(dear[when]):+.1%} | last 12 months {total(base[last]):+.1%} | coin toss {min(r):+.1%} to {max(r):+.1%}, "
          f"beaten {np.mean([mine > x for x in r]):.0%} | without a random fifth positive in {np.mean([x > 0 for x in d]):.0%}", flush=True)
    print(f"  {'PASS' if all(c.values()) else 'no pass'}: " + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in c.items()), flush=True)
    return all(c.values())


if __name__ == "__main__":
    fetch() if sys.argv[1:] == ["--fetch"] else main()
