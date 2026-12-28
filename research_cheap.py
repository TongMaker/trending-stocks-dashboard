"""research.yml modes cheap_fetch / cheap_run: can cheaper trading make the 5-minute methods for small companies pay?

Background (row 63 of PROGRESS.md): learning on the last 250 sessions the methods earned +39% (2025) and +53% (2026) without costs, but -5% and -2%
after them. Alpaca takes no commission: the cost is the gap between the buying and the selling price, paid on every trade.

Declared before the run (Dec 28 2026). The small-company 5-minute bot is paused, and nothing here switches it on by itself.
Data: as research_smallday.py (8 daily lists of newer companies, 26 method settings = 208 setups, IEX 5-minute bars, Jan 2024 - Dec 22 2026).
Costs: every stock's OWN half-gap, measured on full-market quotes twice a month on days it was on a list. One sample decides whether the stock is cheap
enough, the OTHER is charged (+ 2 bps slippage), so a lucky sample cannot flatter the result. Shorts only in stocks Alpaca lends (today's flag).
36 ways to trade = ORDERS x CAPS x TURNS:
  orders  market | bid: a buy waits at the bid (a short sale at the ask) for 5 minutes and is dropped if nobody trades through it | bid-out: the same, and
          planned exits wait 5 minutes on the good side before they go to market | bid-chase: as bid-out, but an entry that was missed is bought at market
  caps    half-gap of the stock: any | at most 5 bps | at most 2.5 bps
  turns   as the method says | one trade a day per stock | one trade a day, held to the close (only the stop ends it early)
  Stops always go to market. A waiting order counts as filled only when a later price is strictly better than it: the best trades run away unfilled.
Rule, the same for every way: every 5 sessions trade the 3 setups with the best Sharpe ratio over the last 250 sessions, equally weighted.
Choice: the way with the best Sharpe ratio in 2025. It passes if it then (1) makes money after costs in 2026, (2) has t >= 2 over 2025-26, (3) makes money
over 2025-26 in at least 75% of 40 draws without a random fifth of the stocks, and (4) still does at the real quotes of the full market 20 seconds after
the signal (sample of its orders). Reported next to it: today's way, and a rule that may pick among all 36 x 208 at once."""
from __future__ import annotations

import gzip
import multiprocessing as mp
import pickle
import random
import statistics as stt
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import product

import alpaca_api as A
import research_smallday as SD
import strategy as S

FILE = "small_5min.pkl.gz"
ORDERS, CAPS, TURNS = ("market", "bid", "bid-out", "bid-chase"), (None, 5.0, 2.5), ("method", "once", "hold")
OLD = ("old", None, "method")                                          # the earlier study exactly: list average as cost, every short allowed
WAYS = [OLD] + list(product(ORDERS, CAPS, TURNS))
OLD_HALF = {"hold": 6.0, "active": 6.4, "movers": 13.2, "surge": 12.9, "strong": 8.1, "newest": 16.8, "blend": 14.4, "opening": 7.2}      # run 52092472947
SLIP, MEMORY, K, STEP, DRAWS = 2.0, 250, 3, 5, 40
G: dict = {}                                                           # half-gaps and lendable names, shared with the worker processes (fork)
Z = "%Y-%m-%dT%H:%M:%SZ"


# ---------------------------------------------------------------- data
def quotes(s, a, b, **p):
    j = A.patient(A.DATA + "/v2/stocks/quotes" + A._q({"symbols": s, "start": a.astimezone(timezone.utc).strftime(Z), "end": b.astimezone(timezone.utc).strftime(Z), "feed": "sip", **p}))
    return [q for q in (j.get("quotes") or {}).get(s) or [] if q["ap"] > q["bp"] > 0]


def fetch():
    t0 = time.time()
    SD.load(t0)
    top, rnd, on = SD.D["top"], random.Random(11), {}
    for r in top:
        for d, v in top[r].items():
            for s in v:
                on.setdefault((s, d.year, d.month), set()).add(d)
    ask = []
    for k, days in sorted(on.items()):
        days = sorted(days)
        for i, d in enumerate(rnd.sample(days, 2) if len(days) > 1 else days * 2):
            m = rnd.randrange(600, 750 if d in HALF_DAYS else 930)           # a minute between 10:00 and 15:30 ET
            ask.append((k, i, datetime(d.year, d.month, d.day, m // 60, m % 60, tzinfo=S.ET)))

    def one(x):
        k, i, a = x
        q = [1e4 * (q["ap"] - q["bp"]) / (q["ap"] + q["bp"]) for q in quotes(k[0], a, a + timedelta(minutes=3), limit=300)]
        return k, i, min(stt.median(q), 100.0) if q else None
    print(f"half-gaps to measure: {len(ask)} for {len(on)} stock-months | {time.time()-t0:.0f}s", flush=True)
    gaps = {}
    with ThreadPoolExecutor(3) as ex:
        for n, (k, i, h) in enumerate(ex.map(one, ask), 1):
            gaps.setdefault(k, [None, None])[i] = h
            if n % 1000 == 0:
                print(f"  {n} done | {time.time()-t0:.0f}s", flush=True)
    lent = {a["symbol"] for a in A.trade("GET", "/v2/assets", status="active", asset_class="us_equity") if a.get("shortable") and a.get("easy_to_borrow")}
    names = {k[0] for k in on}
    print(f"no quote in {sum(h is None for v in gaps.values() for h in v)} samples | {len(names & lent)} of {len(names)} stocks can be sold short | {time.time()-t0:.0f}s")
    with gzip.open(FILE, "wb", 1) as f:
        pickle.dump({"D": SD.D, "half": SD.HALF, "gaps": gaps, "lent": names & lent}, f, protocol=5)
    print(f"done in {time.time()-t0:.0f}s", flush=True)


HALF_DAYS = {datetime.strptime(x, "%Y-%m-%d").date() for x in ("2024-07-03", "2024-11-29", "2024-12-24", "2025-07-03", "2025-11-28", "2025-12-24", "2026-11-27")}


# ---------------------------------------------------------------- one book: strategy.simulate with other ways to place the orders
def signals(series, m):
    """Every entry signal of a method: {bar time: [(place, stock, bar, side, order)]}. The signals do not depend on how the orders are placed."""
    out = {}
    for n, (s, bars) in enumerate(series.items()):
        for b in bars:
            side = m.decide(b, s)
            if side:
                out.setdefault(b["dt"], []).append((n, s, b, side, m.order(b, side)))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def clock(series, days):
    """[(day, [(time, {stock: (place, bar)})])] in order; marks each stock's last bar of the day, as strategy.simulate does."""
    at = {}
    for n, (s, bars) in enumerate(series.items()):
        for i, b in enumerate(bars):
            if days[0] <= b["day"] <= days[1]:
                b["last_of_day"] = i == len(bars) - 1 or bars[i + 1]["day"] != b["day"]
                at.setdefault(b["day"], {}).setdefault(b["dt"], {})[s] = (n, b)
    return [(d, sorted(v.items())) for d, v in sorted(at.items())]


def book(days, sig, m, way, impact, near, ok, log=None):
    """[(day, return)], {day: cost share}, trades, sum of the trades' returns. impact[s, month]: cost of a market fill; near[s, month]: distance of the
    waiting order from the last price; ok(s, day, side): may this be traded. log: list that receives every order with its outcome."""
    order, _, turn = way
    wait, patient, chase = order.startswith("bid"), order in ("bid-out", "bid-chase"), order == "bid-chase"
    p, fees = m.p, S.Costs().fees
    most = 1 if turn != "method" else p.max_entries_per_day
    cash, pos, pend, out, last, cool = 100_000.0, {}, {}, {}, {}, {}
    curve, paid, n, won = [], {}, 0, 0.0

    def equity():
        return cash + sum((q["qty"] if q["long"] else -q["qty"]) * last.get(s, q["ref"]) for s, q in pos.items())

    def enter(s, b, sg, side, ref, passive, rec):
        nonlocal cash
        long_, i = side == "long", 0.0 if passive else impact[s, b["day"].month]
        px = ref * (1 + i) if long_ else ref * (1 - i)
        stop, target = m.levels_side(px, sg, side)
        if not ((stop < px < target) if long_ else (target < px < stop)):
            return
        eq = equity()
        room = cash if long_ and p.max_gross <= 1 else eq * p.max_gross - sum(q["qty"] * last.get(x, q["ref"]) for x, q in pos.items())
        qty = m.size(eq, room, px, stop)
        if qty <= 0:
            return
        fee = fees(qty, px, not long_)
        cash += (-qty * px if long_ else qty * px) - fee
        pos[s] = {"side": side, "long": long_, "qty": qty, "px": px, "ref": ref, "stop": stop, "target": target, "t0": b["dt"], "fee": fee, "rec": rec}
        count[s] = count.get(s, 0) + 1
        if rec is not None:
            rec.update(px=px, passive=passive, at=b["dt"], filled=True)

    def leave(s, ref, t, why, passive=False, fair=None):
        nonlocal cash, n, won
        q = pos.pop(s)
        i = 0.0 if passive else impact[s, t.month]
        px = ref * (1 - i) if q["long"] else ref * (1 + i)
        fee = fees(q["qty"], px, q["long"])
        cash += (q["qty"] * px if q["long"] else -q["qty"] * px) - fee
        sign = 1 if q["long"] else -1
        gross, net = sign * (ref - q["ref"]) * q["qty"], sign * (px - q["px"]) * q["qty"] - fee - q["fee"]
        d = t.date()
        paid[d] = paid.get(d, 0.0) + (gross - net) / day_eq
        n += 1
        won += net / (q["qty"] * q["px"])
        if q["rec"] is not None:
            q["rec"].update(why=why, out=px, out_at=t, out_passive=passive, pnl=net / day_eq, ret=net / (q["qty"] * q["px"]))
        if why == "stop":
            cool[s] = t + timedelta(minutes=p.cooldown_min)

    for day, times in days:
        day_eq, halted, count = equity(), False, {}
        for t, bars in times:
            busy = sorted((bars[s][0], s) for s in {*pos, *pend} if s in bars)
            for _, s in busy:
                b = bars[s][1]
                if s in out and s in pos:
                    q, (why, lim) = pos[s], out[s]
                    if lim is None:
                        leave(s, b["o"], b["dt"], why)
                    elif (b["l"] > q["stop"] and b["h"] > lim) if q["long"] else (b["h"] < q["stop"] and b["l"] < lim):      # the waiting exit is traded through
                        i = impact[s, day.month]
                        leave(s, max(lim, b["o"] * (1 - i)) if q["long"] else min(lim, b["o"] * (1 + i)), b["dt"], why, True)
                    else:
                        out[s] = (why, None)                                              # five minutes are over: to market at the next price
                if s not in pos:
                    out.pop(s, None)
                if s in pend:
                    sg, side, (kind, px), rec = pend[s]
                    long_ = side == "long"
                    if sg["day"] != day or s in pos:
                        pend.pop(s)
                    elif len(pos) >= p.max_positions:
                        if kind != "stop":
                            pend.pop(s)
                    elif kind == "market":
                        pend.pop(s)
                        enter(s, b, sg, side, b["o"], False, rec)
                    elif kind in ("limit", "near"):
                        pend.pop(s)
                        if (b["l"] < px) if long_ else (b["h"] > px):
                            i = impact[s, day.month] if kind == "near" else 0.0             # already through it at the open: filled at the other side's price
                            enter(s, b, sg, side, min(b["o"] * (1 + i), px) if long_ else max(b["o"] * (1 - i), px), True, rec)
                        elif chase and kind == "near":
                            pend[s] = (sg, side, ("market", None), rec)
                    elif (b["h"] >= px) if long_ else (b["l"] <= px):
                        pend.pop(s)
                        enter(s, b, sg, side, max(b["o"], px) if long_ else min(b["o"], px), False, rec)
                if s in pos:
                    q = pos[s]
                    if (b["l"] <= q["stop"]) if q["long"] else (b["h"] >= q["stop"]):
                        leave(s, min(b["o"], q["stop"]) if q["long"] else max(b["o"], q["stop"]), b["end"], "stop")
                    elif turn != "hold" and ((b["h"] >= q["target"]) if q["long"] else (b["l"] <= q["target"])):
                        leave(s, max(b["o"], q["target"]) if q["long"] else min(b["o"], q["target"]), b["end"], "target", True)
                last[s] = b["c"]
            if busy and not halted and equity() <= day_eq * (1 + p.daily_loss_halt):
                halted = True
            for s in [s for _, s in sorted((bars[s][0], s) for s in {*pos, *pend} if s in bars)]:
                b = bars[s][1]
                if s in pos:
                    q = pos[s]
                    why = ("eod" if m.flatten and b["end"].time() >= p.flatten_at else None) if turn == "hold" else m.exit_signal(b, q)
                    if m.flatten and b["last_of_day"]:
                        leave(s, b["c"], b["end"], "eod")
                    elif why and s not in out:
                        h = near[s, day.month]
                        out[s] = (why, b["c"] * (1 + h if q["long"] else 1 - h) if patient else None)
                elif b["last_of_day"]:
                    pend.pop(s, None)
            for _, s, b, side, how in sig.get(t, ()):
                if (s in pos or s in pend or b["last_of_day"] or halted or count.get(s, 0) >= most or cool.get(s, b["end"]) > b["end"] or not ok(s, day, side)):
                    continue
                if wait and how[0] != "stop":
                    h = near[s, day.month]
                    how = ("near", b["c"] * (1 - h if side == "long" else 1 + h))
                rec = None
                if log is not None:
                    rec = {"s": s, "side": side, "t": b["end"], "c": b["c"], "kind": how[0], "limit": how[1], "filled": False}
                    log.append(rec)
                pend[s] = (b, side, how, rec)
        curve.append((day, equity() / day_eq - 1))
    return curve, paid, n, won


# ---------------------------------------------------------------- the 208 setups under every way
CFGS = [(k, t) for k in SD.METHODS for t in ("default", "improved") if t == "default" or S.IMPROVED.get(k) or S.LIVE_VARIANTS.get(k, {}).get("cfg")]


def method(key, tuned, spy, allowed, names):
    m = S.METHODS[key](spy, **({**S.IMPROVED.get(key, {}), **S.LIVE_VARIANTS.get(key, {}).get("cfg", {})} if tuned == "improved" else {}))
    m.allowed = allowed
    if key == "nm":
        m.cfg["syms"] = sorted(names)
        m.p.max_positions, m.p.max_notional_pct = 5, 0.20
    return m


def terms(rule, way, names, year):
    """What a trade costs and which trades are allowed in one list and year."""
    months = range(1, 13)
    if way[0] == "old":
        x = (SLIP + OLD_HALF[rule]) / 1e4
        return {(s, k): x for s in names for k in months}, {(s, k): 0.0 for s in names for k in months}, lambda s, d, side: True
    gaps, usual = G["gaps"], G["usual"]
    pair = {(s, k): [h if h is not None else o for h, o in zip(v, v[::-1])] for s in names for k in months for v in [gaps.get((s, year, k), [None, None])]}
    paid = {x: (v[1] if v[1] is not None else usual) for x, v in pair.items()}
    cheap = lambda s, d: way[1] is None or (pair[s, d.month][0] is not None and pair[s, d.month][0] <= way[1])
    return ({x: (SLIP + h) / 1e4 for x, h in paid.items()}, {x: h / 1e4 for x, h in paid.items()},
            lambda s, d, side: (side == "long" or s in G["lent"]) and cheap(s, d))


def task(a):
    """One list and one year -> results[setting][way]. detail: also each trade day's result per stock, and the orders on the days in G["want"]."""
    rule, (lo, hi), ways, detail = a
    allowed = {d: set(v) for d, v in SD.D["top"][rule].items() if lo <= d <= hi}
    listed = {}
    for d, v in allowed.items():
        for s in v:
            listed.setdefault(s, set()).add(d)
    first, end = (lo - timedelta(days=35)).isoformat(), hi.isoformat()
    bars5 = lambda s: S.to_bars([dict(zip("tohlcv", r)) for r in SD.D["rows5"].get(s, []) if first <= r[0][:10] <= end], 5)
    series = {}
    for s, ds in listed.items():
        b = bars5(s)
        if len(b) > 60:
            series[s] = [x for x in S.add_indicators(b) if x["day"] in ds]
    spy, days = S.add_indicators(bars5("SPY")), clock(series, (lo, hi))
    cond = {w: terms(rule, w, series, lo.year) for w in ways}
    out = []
    for k, (key, tuned) in enumerate(CFGS):
        m = method(key, tuned, spy, allowed, series)
        sig, res = signals(series, m), []
        for w in ways:
            log = [] if detail else None
            got = book(days, sig, m, w, *cond[w], log)
            if detail:
                parts, want = {}, G["want"].get(SD.RULES.index(rule) * len(CFGS) + k, ())
                for o in log:
                    if "pnl" in o:
                        x = o["s"], o["t"].date()
                        parts[x] = parts.get(x, 0.0) + o["pnl"]
                got = parts, [o for o in log if o["t"].date() in want]
            res.append(got)
        out.append(res)
    return out


# ---------------------------------------------------------------- real quotes
def real(s, buy, t, passive):
    """(price, bid, ask) of an order sent 20 seconds after `t`. A waiting order rests on the near side for the rest of the 5 minutes; price None = not filled."""
    q = quotes(s, t - timedelta(minutes=5), t + timedelta(seconds=20), limit=5, sort="desc")
    if not q:
        return None
    bid, ask = q[0]["bp"], q[0]["ap"]
    if not passive:
        return (ask if buy else bid), bid, ask
    a = (t + timedelta(minutes=1)).astimezone(timezone.utc)
    j = A.patient(A.DATA + "/v2/stocks/bars" + A._q({"symbols": s, "timeframe": "1Min", "start": a.strftime(Z), "end": (a + timedelta(minutes=3, seconds=59)).strftime(Z), "feed": "sip", "adjustment": "raw", "limit": 10}))
    rows = (j.get("bars") or {}).get(s) or []
    hit = any(x["l"] < bid for x in rows) if buy else any(x["h"] > ask for x in rows)
    return ((bid if buy else ask) if hit else None), bid, ask


def check_quotes(tag, orders, chase, n=300):
    """The model's prices against the full market's quotes, on a random sample of the orders of 2025-26. Splits since then: compared as shares of the price."""
    rnd = random.Random(5)
    use = [o for o in orders if o["kind"] != "stop" and (o["filled"] or o["kind"] == "near") and ("ret" in o or not o["filled"])]
    use = rnd.sample(use, min(n, len(use)))
    se = lambda x: stt.stdev(x) / len(x) ** 0.5 if len(x) > 1 else 0.0
    show = lambda x: f"{stt.mean(x):+.1f} +- {se(x):.1f} (n {len(x)})" if x else "none"

    def one(o):
        buy = o["side"] == "long"
        late = o["filled"] and not o["passive"] and o["kind"] == "near"                       # bought at market after the 5 minutes
        e = real(o["s"], buy, o["at"] if late else o["t"], o["kind"] != "market" and not late)
        if chase and e and e[0] is None:
            e = real(o["s"], buy, o["t"] + timedelta(minutes=5), False)
        x = None
        if o["filled"] and o.get("why") not in (None, "stop", "target"):
            x = real(o["s"], not buy, o["out_at"], o["out_passive"])
            if x and x[0] is None:
                x = real(o["s"], not buy, o["out_at"] + timedelta(minutes=5), False)
        return o, e, x
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(one, use))
    gap = [1e4 * (e[2] - e[1]) / (e[2] + e[1]) for _, e, _ in got if e]
    # raw quotes against split-adjusted bars: only orders whose prices agree within 3% say something about the price
    fair = [(o, e, x) for o, e, x in got if e and abs((e[1] + e[2]) / 2 / o["c"] - 1) < 0.03]
    sign = lambda o: 1 if o["side"] == "long" else -1
    worse_in = [1e4 * sign(o) * (e[0] / o["px"] - 1) for o, e, _ in fair if o["filled"] and e[0]]
    worse_out = [1e4 * -sign(o) * (x[0] / o["out"] - 1) for o, _, x in fair if o["filled"] and x and x[0] and abs(x[0] / o["out"] - 1) < 0.03]
    share = sum(1 for o, _, x in fair if o["filled"] and x) / max(1, sum(o["filled"] for o, _, _ in fair))
    net = [1e4 * o["ret"] for o, e, _ in fair if o["filled"] and e[0]]                          # trades that really would have happened
    print(f"QUOTES {tag}: {len(use)} orders, {len(fair)} comparable | half-gap at the signal, bps: {show(gap)} | worse than the model, bps: entry {show(worse_in)}, exit {show(worse_out)} ({share:.0%} of trades end by plan)", flush=True)
    if not chase and any(o["kind"] == "near" for o in use):
        w = [(o, e) for o, e, _ in fair if o["kind"] == "near"]
        both = [1e4 * o["ret"] for o, e in w if o["filled"] and e[0]]
        lost = [1e4 * o["ret"] for o, e in w if o["filled"] and not e[0]]
        print(f"QUOTES {tag}: waiting orders filled: model {sum(o['filled'] for o, _ in w)/len(w):.0%}, real {sum(e[0] is not None for _, e in w)/len(w):.0%} | result after costs of those filled in both {show(both)}, only in the model {show(lost)}", flush=True)
    cut = (stt.mean(worse_in) if worse_in else 0) + share * (stt.mean(worse_out) if worse_out else 0)
    if net:
        print(f"QUOTES {tag}: result per trade after costs: model {show(net)} bps, at real quotes {stt.mean(net) - cut:+.1f} bps", flush=True)
        return stt.mean(net) - cut, cut
    return None, cut


# ---------------------------------------------------------------- the study
def main():
    import numpy as np

    import research_memory as RM
    t0 = time.time()
    with gzip.open(FILE, "rb") as f:
        x = pickle.load(f)
    SD.D.update(x["D"])
    G.update(gaps=x["gaps"], lent=x["lent"])
    known = [h for v in x["gaps"].values() for h in v if h is not None]
    G["usual"] = stt.mean(known)
    pairs = [v for v in x["gaps"].values() if None not in v]
    for cap in CAPS[1:]:
        sel = [v[1] for v in pairs if v[0] <= cap]
        print(f"GAPS first sample at most {cap}: {len(sel)/len(pairs):.0%} of stock-months, second sample then {stt.mean(sel):.1f} bps on average (median {stt.median(sel):.1f})")
    print(f"GAPS all: mean {G['usual']:.1f}, median {stt.median(known):.1f} bps | the two samples agree {np.corrcoef(np.log(np.array(pairs)).T)[0, 1]:+.2f} | loaded {time.time()-t0:.0f}s", flush=True)
    rules, sess = SD.RULES, SD.D["sess"]
    jobs = [(r, y, WAYS, False) for r in rules for y in SD.YEARS]
    with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
        res = ex.map(task, jobs, chunksize=1)
    print(f"books done | {time.time()-t0:.0f}s", flush=True)
    col, S_ = {d: i for i, d in enumerate(sess)}, len(rules) * len(CFGS)
    net, cost, n, won = np.zeros((len(WAYS), S_, len(sess))), np.zeros((len(WAYS), S_, len(sess))), np.zeros((len(WAYS), S_, 3)), np.zeros((len(WAYS), S_, 3))
    for j, (r, y, *_) in enumerate(jobs):
        for k, per in enumerate(res[j]):
            i = rules.index(r) * len(CFGS) + k
            for w, (curve, paid, cnt, gain) in enumerate(per):
                for d, v in curve:
                    net[w, i, col[d]] = v
                for d, v in paid.items():
                    cost[w, i, col[d]] = v
                n[w, i, SD.YEARS.index(y)], won[w, i, SD.YEARS.index(y)] = cnt, gain
    a = next(i for i, d in enumerate(sess) if d.year == 2025)
    days = sess[a:]
    follow = lambda x: RM.follow(x, a, MEMORY, K, STEP)[0]
    name = lambda w: f"{w[0]:9s} gap {'any' if w[1] is None else w[1]:>3} {w[2]:6s}"
    rows = {}
    for w, way in enumerate(WAYS):
        live = (net[w] != 0).any(1)
        r = follow(net[w][live])
        rows[way] = (RM.summary(r, days), r)
        ok = lambda k: np.prod(1 + net[w][live][:, [d.year == k for d in sess]], axis=1) > 1
        tr = n[w][live][:, 1:].sum()
        print(f"WAY {name(way)} | after costs {rows[way][0]} | without costs {RM.summary(follow(net[w][live] + cost[w][live]), days)} | average setup {RM.summary(net[w][live][:, a:].mean(0), days)} | "
              f"trades a day per setup {tr/len(days)/live.sum():.2f}, result per trade {1e4*won[w][live][:, 1:].sum()/tr:+.1f} bps | setups positive in 2025 {ok(2025).sum()}, 2026 {ok(2026).sum()}, both {(ok(2025) & ok(2026)).sum()} of {live.sum()}", flush=True)
    every = net[1:].reshape(-1, len(sess))
    print(f"ALL WAYS AT ONCE | after costs {RM.summary(follow(every[(every != 0).any(1)]), days)}", flush=True)
    pick = max(WAYS[1:], key=lambda w: rows[w][0]["s25"])
    print(f"PICK {name(pick)} (best in 2025) -> {rows[pick][0]}", flush=True)

    close = {}
    for t, *_, c, _v in SD.D["rows5"]["SPY"]:
        close[datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(S.ET).date()] = c
    spy = np.array([close[d] / close[p] - 1 if d in close and p in close else 0.0 for p, d in zip(sess[a - 1:], days)])
    for way in dict.fromkeys((pick, WAYS[1])):                                # how much of it is just the market going up
        r = rows[way][1]
        X = np.column_stack([np.ones(len(r)), spy])
        b, *_ = np.linalg.lstsq(X, r, rcond=None)
        e = r - X @ b
        err = (e @ e / (len(r) - 2) * np.linalg.inv(X.T @ X)[0, 0]) ** 0.5
        print(f"MARKET {name(way)}: moves {b[1]:+.2f} for 1 of SPY, without that {b[0]*1e4:+.2f} +- {err*1e4:.2f} bps a day | SPY itself {RM.summary(spy, days)}", flush=True)

    # the orders behind the picked way and behind today's way
    result = {}
    for way in dict.fromkeys((pick, WAYS[1])):
        w, by = WAYS.index(way), {}
        live = np.flatnonzero((net[w] != 0).any(1))
        for t in range(a, len(sess), STEP):                                  # which setups the rule traded when
            past = net[w][live][:, max(0, t - MEMORY):t]
            s = np.where((past != 0).sum(1) >= 5, RM.sharpe(past), -np.inf)
            for i in [live[i] for i in np.argsort(-s)[:K] if np.isfinite(s[i])]:
                by.setdefault(int(i), set()).update(sess[t:t + STEP])
        G["want"] = by
        with mp.get_context("fork").Pool(4, maxtasksperchild=1) as ex:
            res = ex.map(task, [(r, y, [way], True) for r in rules for y in SD.YEARS], chunksize=1)
        parts, used = [{} for _ in range(S_)], []
        for j, (r, *_) in enumerate(jobs):
            for k, per in enumerate(res[j]):
                parts[rules.index(r) * len(CFGS) + k].update(per[0][0])
                used += per[0][1]
        print(f"SETUPS {name(way)}: " + ", ".join(f"{rules[i // len(CFGS)]}/{'/'.join(CFGS[i % len(CFGS)])} {len(c)} days" for i, c in sorted(by.items(), key=lambda x: -len(x[1]))[:12]) + f" | {len(used)} orders, {sum(o['filled'] for o in used)} filled")
        done = [o for o in used if o["filled"] and "ret" in o]
        for side in ("long", "short"):
            q = [1e4 * o["ret"] for o in done if o["side"] == side]
            if q:
                print(f"SIDE {name(way)} {side}: {len(q)} trades, {stt.mean(q):+.1f} bps each")
        stocks = sorted({s for v in parts for s, _ in v})
        rnd, good, finals = random.Random(3), 0, []
        for _ in range(DRAWS):
            gone, x = set(rnd.sample(stocks, len(stocks) // 5)), net[w].copy()
            for i, v in enumerate(parts):
                for (s, d), pnl in v.items():
                    if s in gone:
                        x[i, col[d]] -= pnl
            total = float(np.prod(1 + follow(x[live])) - 1)
            finals.append(total)
            good += total > 0
        print(f"DRAWS {name(way)}: 2025-26 positive without a random fifth of the stocks in {good} of {DRAWS} | median {stt.median(finals):+.1%}, worst {min(finals):+.1%}", flush=True)
        result[way] = (good / DRAWS, *check_quotes(name(way), used, way[0] == "bid-chase"))
        print(f"  {time.time()-t0:.0f}s", flush=True)
    x, (share, per_trade, _) = rows[pick][0], result[pick]
    tests = {"money in 2026": x[2026] > 0, "t >= 2": x["t"] >= 2, "without a fifth of the stocks": share >= 0.75, "at real quotes": (per_trade or -1) > 0}
    print(f"VERDICT {name(pick)}: {'PASS' if all(tests.values()) else 'no pass'} | " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in tests.items()))
    print(f"done in {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    fetch() if "--fetch" in sys.argv else main()
