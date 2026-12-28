"""research.yml modes daily_fetch / legs / smalllong / events: studies on full-market (SIP) DAILY bars of every US stock since 2018,
delisted names included where Alpaca still has them. `fetch` downloads once and is cached; the studies only read the cache."""
from __future__ import annotations

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np

import alpaca_api as A
import small_caps as SC

CACHE, START = "us_daily.npz", "2018-01-02"
ET_NOW = datetime.now(ZoneInfo("America/New_York"))
END = (ET_NOW.date() + timedelta(days=ET_NOW.hour >= 17)).isoformat()        # exclusive: completed sessions only
EXTRA = ["SPY", "QQQ", "IWM", "BITI", "BITO", "ETHD", "SBIT"]


def paced(symbols, tf, start):
    """{symbol: [(day, open, high, low, close, volume), ...]} of the full market."""
    got = A.bars(symbols, tf, start + "T00:00:00Z", END + "T00:00:00Z", feed="sip", long=True)
    return {s: [(r["t"][:10], r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows] for s, rows in got.items()}


def needs_update():
    """No saved bars, or a session has been completed since."""
    try:
        with np.load(CACHE) as z:
            last = date.fromordinal(int(z["days"][-1])).isoformat()
    except OSError:
        return True
    return paced(["SPY"], "1Day", last)["SPY"][-1][0] > last


def assets(status):
    out = {}
    for a in A.trade("GET", "/v2/assets", status=status, asset_class="us_equity") or []:
        s, name = a.get("symbol", ""), a.get("name") or ""
        if a.get("exchange") not in SC.EXCHANGES or (status == "active" and not a.get("tradable")):
            continue
        if not re.fullmatch(r"[A-Z]{1,5}", s) or (len(s) == 5 and s[-1] in "WURQ") or SC.EXCLUDE.search(name):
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


# ---------------------------------------------------------------- study "legs" (all of this declared before the run)
# Fast trading of small companies made money before costs and lost it to the bid-ask gap (PROGRESS row 43). The opening and closing
# auctions have no gap, so: does either half of the day pay enough to trade it once a day?
#   night  buy at the close, sell at the next open     day  buy at the open, sell at the close     short  the reverse of day
# Groups (known at each close): "new" = listed under 3 years, price >= $5, >= 21 sessions, $10M+ a day, moving >= 1% a day;
# "active" = the 150 most traded stocks. Every session the 10 highest and the 10 lowest by each of 19 signals.
# Signals use data up to the close BEFORE the entry ("night" waits a full day; "night*" enters at the same close, for comparison only).
# Costs per round trip: new 15 bps (5 at the close, 10 at the open), active 6 bps. Choose on 2019-2023, 2024-2026 can only veto:
# net positive there too, with costs x1.5, without the five best names and in at least two of its three years.
IS0, IS1 = date(2019, 1, 2).toordinal(), date(2023, 12, 31).toordinal()
COST = {"new": 15e-4, "active": 6e-4}
K = 10


def load():
    z = np.load(CACHE)
    d = {k: z[k] for k in ("days", "syms", "first", "dead", "etb", "name")}
    d["X"] = z["X"]
    return d


def roll(x, n, least=None):
    """Mean of the last n rows, NaN-aware (needs `least` values)."""
    ok = np.isfinite(x)
    c = np.cumsum(np.where(ok, x, 0.0), axis=0, dtype=np.float64)
    k = np.cumsum(ok, axis=0, dtype=np.int32)
    c[n:], k[n:] = c[n:] - c[:-n], k[n:] - k[:-n]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(k >= (least or max(1, int(n * 0.7))), c / k, np.nan)


def pct_rank(x):
    """Percentile (0-100) of every value within its row, as small_caps.percentiles: equal values share the middle one, NaN stays NaN."""
    out = np.full(x.shape, np.nan)
    for i in range(len(x)):
        m = np.isfinite(x[i])
        v = np.sort(x[i, m])
        out[i, m] = 50 * (np.searchsorted(v, x[i, m], "left") + np.searchsorted(v, x[i, m], "right")) / max(len(v), 1)
    return out


def rank_corr(a, b, least=20):
    """Rank correlation of two values per stock over the stocks that have both (NaN = too few)."""
    m = np.isfinite(a) & np.isfinite(b)
    return np.corrcoef(pct_rank(a[None, m]), pct_rank(b[None, m]))[0, 1] if m.sum() >= least and np.ptp(a[m]) > 0 else np.nan


def lag(x, n=1):
    y = np.full_like(x, np.nan)
    y[n:] = x[:-n]
    return y


def back(C, n):
    """Return over n sessions; since the first price for younger companies."""
    f = np.where(np.isfinite(C).any(0), np.isfinite(C).argmax(0), 0)
    base = lag(C, n)
    first = C[f, np.arange(C.shape[1])]
    seen = np.arange(len(C))[:, None] >= f
    return C / np.where(np.isfinite(base), base, np.where(seen, first, np.nan)) - 1


def rollmax(C, n):
    out = np.full_like(C, -np.inf)
    X = np.where(np.isfinite(C), C, -np.inf)
    for k in range(n):                                   # n shifts of a running maximum: doubling would do, this is fast enough
        if k == 0:
            out = X.copy()
        else:
            out[k:] = np.maximum(out[k:], X[:-k])
    return out


def panel(d, old=None):
    """Prices, group masks and signals for the columns that ever qualify. old: {symbol: first listing} of companies older than their prices."""
    days, first = d["days"], d["first"]
    O, H, L, C, V = (d["X"][i].astype(np.float64) for i in range(5))
    bench = {s: (O[:, j].copy(), C[:, j].copy()) for j, s in enumerate(d["syms"]) if s in EXTRA}
    stock = np.array([s not in EXTRA for s in d["syms"]])
    with np.errstate(divide="ignore", invalid="ignore"):
        dv = roll(np.log(np.where(C * V > 0, C * V, np.nan)), 20, 15)
    n = np.cumsum(np.isfinite(C), axis=0)
    age = days[:, None] - first[None, :]
    base = np.isfinite(C) & (C >= 5) & stock & np.isfinite(dv)
    new = base & (first > date(2016, 2, 15).toordinal()) & (age <= 1096) & (n >= 21) & (dv >= np.log(10e6))
    hold = np.isfinite(C) & (C >= SC.MIN_PRICE) & stock & (first > date(2016, 2, 15).toordinal()) & (age <= 1096) & (n >= 30) & (dv >= np.log(10e6))
    order = np.argsort(-np.where(base, dv, -np.inf), axis=1)[:, :150]
    active = np.zeros_like(base)
    np.put_along_axis(active, order, True, axis=1)
    active &= base
    young = np.isfinite(C) & (C >= 5) & stock & (first >= date(2018, 1, 10).toordinal()) & (age <= 1096) & (C * V >= 5e6)
    old = SC.older() if old is None else old
    grown = days[:, None] - np.array([old[s].toordinal() if s in old else 10**7 for s in d["syms"].tolist()])[None, :] > SC.OLD_DAYS
    for x in (new, hold, young):
        x &= ~grown
    keep = np.flatnonzero((new | active | hold | young).any(0))
    O, H, L, C, V, dv, age, new, active, hold, young, n = (a[:, keep] for a in (O, H, L, C, V, dv, age, new, active, hold, young, n))
    P = lag(C)
    with np.errstate(divide="ignore", invalid="ignore"):
        on, day, cc = O / P - 1, C / O - 1, C / P - 1
        tr = (np.fmax(H, P) - np.fmin(L, P)) / C
    for x in (on, day, cc):                              # a "return" beyond +-60% is a data error or an untradable event
        x[np.abs(x) > 0.6] = np.nan
    atr = roll(tr, 14, 10)
    new &= atr >= 0.01
    hold &= atr >= SC.MIN_RANGE
    r20, r126 = back(C, 20), back(C, 126)
    sig = {"on20": roll(on, 20), "day20": roll(day, 20), "on60": roll(on, 60, 21), "day60": roll(day, 60, 21), "on1": on, "day1": day, "r1": cc,
           "r5": back(C, 5), "r20": r20, "r60": back(C, 60), "r126": r126, "momx": (1 + r126) / (1 + r20) - 1, "high": C / rollmax(C, 252),
           "atr": atr, "surge": V / roll(lag(V), 20, 10), "money": dv, "age": age.astype(float)}
    sig["tug20"], sig["tug60"] = sig["on20"] - sig["day20"], sig["on60"] - sig["day60"]
    return {"days": days, "syms": d["syms"][keep], "dead": d["dead"][keep], "etb": d["etb"][keep], "name": d["name"][keep], "first": first[keep],
            "O": O, "H": H, "L": L, "C": C, "V": V, "n": n, "on": on, "day": day, "cc": cc, "group": {"new": new, "active": active}, "sig": sig,
            "bench": bench, "dv": dv, "atr": atr, "age": age, "hold": hold, "young": young}


def ask_listing_dates(d, budget=600):
    """data/listed.json for every company that prices alone ever put into the ranking."""
    P = panel(d, {})
    SC.update_listed({str(s): date.fromordinal(int(f)) for s, f, x in zip(P["syms"], P["first"], P["hold"].any(0)) if x}, budget)


def picks(score, ok, k=K):
    """Per session the columns of the k highest scores among `ok` (-1 = none)."""
    x = np.where(ok & np.isfinite(score), score, -np.inf)
    top = np.argsort(-x, axis=1, kind="stable")[:, :k]
    top[~np.isfinite(np.take_along_axis(x, top, axis=1))] = -1
    return top


def leg_returns(P, top, leg):
    """(sessions, k) returns of the picks made with data up to row t: the day they are earned = t + shift."""
    x, shift = {"night": (P["on"], 2), "night*": (P["on"], 1), "day": (P["day"], 1), "short": (-P["day"], 1)}[leg]
    fut = np.full_like(x, np.nan)
    fut[:-shift] = x[shift:]
    r = np.take_along_axis(fut, np.maximum(top, 0), axis=1)
    r[top < 0] = np.nan
    return r


def stats(r, cost, days, a, b):
    m = (days >= a) & (days <= b)
    q = r[m]
    have = np.isfinite(q).sum(1)
    day = np.where(have >= 3, np.nansum(q - cost, axis=1) / K, 0.0)         # always tenths: unfilled slots stay in cash
    gross = np.nanmean(q)
    sd = day.std()
    eq = np.cumprod(1 + day)
    dd = (eq / np.maximum.accumulate(eq) - 1).min() if len(eq) else 0
    return {"gross": gross * 1e4, "net": (gross - cost) * 1e4, "sharpe": day.mean() / sd * 252 ** 0.5 if sd else 0.0, "total": eq[-1] - 1 if len(eq) else 0,
            "dd": dd, "n": int(np.isfinite(q).sum()), "win": float(np.nanmean(q > 0)) if have.any() else 0}


def line(x):
    return f"gross {x['gross']:+5.1f} net {x['net']:+6.1f} bps S {x['sharpe']:+5.2f} {x['total']*100:+7.1f}% DD {x['dd']*100:4.0f}% win {x['win']:.0%}"


def legs():
    t0 = time.time()
    P = panel(load())
    days, last = P["days"], int(P["days"][-1])
    print(f"{len(days)} sessions, {P['C'].shape[1]} stocks ever eligible, {P['dead'].sum()} of them delisted | {time.time()-t0:.0f}s", flush=True)
    for g, m in P["group"].items():
        print(f"group {g}: " + ", ".join(f"{y}: {m[(days >= date(y,1,1).toordinal()) & (days <= date(y,12,31).toordinal())].sum(1).mean():.0f}" for y in range(2018, 2027)) + " a day")
        for leg in ("night", "day"):
            x, sh = (P["on"], 1) if leg == "night" else (P["day"], 1)
            f = np.full_like(x, np.nan); f[:-sh] = x[sh:]; f[~m] = np.nan
            print(f"  all of {g:6s} {leg:5s} mean bps by year: " + " ".join(f"{y} {np.nanmean(f[(days >= date(y,1,1).toordinal()) & (days <= date(y,12,31).toordinal())])*1e4:+5.1f}" for y in range(2018, 2027)))
    rows = []
    for g, ok in P["group"].items():
        for s, x in P["sig"].items():
            for sign in (1, -1):
                top = picks(sign * x, ok)
                for leg in ("night", "night*", "day", "short"):
                    r = leg_returns(P, top, leg)
                    a, b = stats(r, COST[g], days, IS0, IS1), stats(r, COST[g], days, IS1 + 1, last)
                    rows.append({"g": g, "sig": ("high " if sign > 0 else "low ") + s, "leg": leg, "is": a, "oos": b, "r": r, "top": top})
    print(f"{len(rows)} rules | {time.time()-t0:.0f}s")
    for g in COST:
        for leg in ("night", "night*", "day", "short"):
            q = [x for x in rows if x["g"] == g and x["leg"] == leg]
            pos = [x for x in q if x["is"]["net"] > 0]
            print(f"SUMMARY {g:6s} {leg:6s}: {len(pos)}/{len(q)} net positive in 2019-23, of these {sum(x['oos']['net'] > 0 for x in pos)} also in 2024-26 | "
                  f"{sum(x['is']['gross'] > 0 for x in q)}/{len(q)} before costs")
            for x in sorted(q, key=lambda x: -x["is"]["sharpe"])[:6]:
                print(f"  {x['sig']:11s} IS {line(x['is'])} | OOS {line(x['oos'])}")
    strict = sorted((x for x in rows if x["leg"] != "night*"), key=lambda x: -x["is"]["sharpe"])
    print("\nCHECKS of the 12 best in-sample")
    for x in strict[:12]:
        c, r, top = COST[x["g"]], x["r"], x["top"]
        o = days > IS1
        by = {}
        for v, j in zip((r[o] - c).ravel(), top[o].ravel()):
            if np.isfinite(v):
                by[j] = by.get(j, 0) + v
        best = sorted(by, key=lambda j: -by[j])[:5]
        r2 = np.where(np.isin(top, best), np.nan, r)
        ys = [stats(r, c, days, date(y, 1, 1).toordinal(), date(y, 12, 31).toordinal())["net"] for y in range(2019, 2027)]
        hard, wo = stats(r, 1.5 * c, days, IS1 + 1, last), stats(r2, c, days, IS1 + 1, last)
        good = x["oos"]["net"] > 0 and hard["net"] > 0 and wo["net"] > 0 and sum(v > 0 for v in ys[5:]) >= 2
        print(f"{'PASS' if good else 'fail'} {x['g']} {x['sig']} {x['leg']}: IS {line(x['is'])} | OOS {line(x['oos'])} | costs x1.5 {hard['net']:+.1f} | "
              f"without {'/'.join(P['syms'][j] for j in best)} {wo['net']:+.1f} | by year " + " ".join(f"{v:+.0f}" for v in ys))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- study "small" (declared before the run)
# The live multi-day rule (small_swing.py: top 10 by the KPI score, keep while in the top 30, 15% stop, half size while SPY is under its
# 200-day average, next-open fills, 0.3% per side) on 2019-2026. Its weights were fitted on Nov 2023 - Jun 2025, so 2019 - Oct 2023 is
# unseen for it. Then ONE change at a time. A change is adopted only if it lifts the worse of the two Sharpe ratios of 2019-21 and
# 2022-23 by more than 0.05 AND 2024-26 is no worse, both with all names and without that period's three best names.
SM_COST = 0.003


def score_of(P, weights):
    """Weighted mean of the KPI percentiles among the day's candidates (small_caps.py's score)."""
    C, ok, sg = P["C"], P["hold"], P["sig"]
    s50, s200 = roll(C, 50, 50), roll(C, 200, 200)
    with np.errstate(invalid="ignore"):
        trend = (C > s50).astype(float) + np.where(np.isfinite(s200), (C > s200).astype(float), 0.5) + (s50 > lag(s50, 10))
    raw = {"lowvol": -P["atr"], "high": sg["high"], "new": -P["age"].astype(float), "liq": P["dv"], "mom6": sg["r126"], "momx": sg["momx"],
           "trend": np.where(np.isfinite(s50), trend, 0.0), "rev": -sg["r20"], "night": sg["on60"], "nightday": sg["tug60"]}
    out = np.zeros_like(C)
    for k, w in weights.items():
        x = pct_rank(np.where(ok & np.isfinite(raw[k]), raw[k], np.nan))
        out += w * np.where(np.isfinite(x), x, 50.0)
    return np.where(ok, out / sum(weights.values()), -np.inf)


def book(P, rank, n=10, keep=30, stop=0.15, weak=0.5, cost=SM_COST, sizing="equal", ban=None, drop=None, gate="SPY", log=None, start=IS0, at="open", acct=None, pos0=None):
    """Daily returns of the book: decided on row i-1, traded at the open (or `at` the close) of row i. `rank` = columns best first per row.
    pos0: holdings to start with {column: (units, buying price, last price)}, as shares of a book worth 1 (livecheck.py)."""
    days, O, L, C = P["days"], P["O"], P["L"], P["C"]
    b = P["bench"][gate][1]
    up = b > roll(b[:, None], 200, 200)[:, 0]
    last_row = np.where(np.isfinite(C).any(0), len(C) - 1 - np.isfinite(C[::-1]).argmax(0), -1)
    pos = dict(pos0 or {})
    cash, eq0, blocked, out = 1.0 - sum(q * last for q, _, last in pos.values()), 1.0, {}, np.zeros(len(days))
    drop, F = set(drop or ()), O if at == "open" else C

    def sold(i, j, q, px, x):
        if log is not None:
            log.append((i, j, q * (x - px)))
        if acct is not None:
            acct["costs"] += q * x * cost
            acct["deals"].append((i, q * x * (1 - cost) - q * px * (1 + cost)))

    def session(i):                                      # stops during the day, then marks at the close
        nonlocal cash
        for j in list(pos):
            if not np.isfinite(C[i, j]):
                continue
            q, px, _ = pos[j]
            if stop and L[i, j] <= px * (1 - stop):
                x = min(px * (1 - stop), O[i, j])
                pos.pop(j)
                cash += q * x * (1 - cost)
                blocked[j] = i + 5
                sold(i, j, q, px, x)
            else:
                pos[j] = (q, px, C[i, j])
    for i in range(int(np.searchsorted(days, start)), len(days)):
        if at == "close":
            session(i)
        order = [j for j in rank[i - 1] if j >= 0 and j not in drop]
        where = {j: r for r, j in enumerate(order)}
        for j in list(pos):
            if not np.isfinite(F[i, j]):
                if last_row[j] < i:                                  # gone: last close, 30% less if it had collapsed
                    q, px, last = pos.pop(j)
                    lc = C[last_row[j], j]
                    v = lc * (0.7 if lc < 0.5 * px or lc < 1 else 1.0)
                    cash += q * v * (1 - cost)
                    sold(i, j, q, px, v)
                continue
            if (weak <= 0 and not up[i - 1]) or where.get(j, 10**6) >= keep or (ban is not None and ban[i - 1, j]):
                q, px, _ = pos.pop(j)
                cash += q * F[i, j] * (1 - cost)
                sold(i, j, q, px, F[i, j])
        size = 1.0 if up[i - 1] else weak
        if size > 0:
            val = cash + sum(q * last for q, _, last in pos.values())
            for j in order[:n]:
                if len(pos) >= n:
                    break
                if j in pos or not np.isfinite(F[i, j]) or blocked.get(j, -99) > i or (ban is not None and ban[i - 1, j]):
                    continue
                k = 1.0 if sizing == "equal" else float(np.clip(0.035 / P["atr"][i - 1, j], 0.4, 1.6))
                amt = min(cash / (1 + cost), val / n * size * k)
                if amt <= 0.001 * val:
                    break
                pos[j] = (amt / F[i, j], F[i, j], F[i, j])
                cash -= amt * (1 + cost)
                if acct is not None:
                    acct["costs"] += amt * cost
        if at == "open":
            session(i)
        eq = cash + sum(q * last for q, _, last in pos.values())
        out[i], eq0 = eq / eq0 - 1, eq
    if log is not None:
        log += [(len(days) - 1, j, q * (last - px)) for j, (q, px, last) in pos.items()]
    if acct is not None:
        acct["open"] = pos
    return out


def span(r, days, a, b):
    x = r[(days >= date(*a).toordinal()) & (days <= date(*b).toordinal())]
    e = np.cumprod(1 + x)
    return {"total": e[-1] - 1, "sharpe": x.mean() / x.std() * 252 ** 0.5 if x.std() else 0.0, "dd": (e / np.maximum.accumulate(e) - 1).min()}


A1, A2, B1 = ((2019, 1, 2), (2021, 12, 31)), ((2022, 1, 1), (2023, 12, 31)), ((2024, 1, 1), (2026, 12, 31))
fmt = lambda x: f"{x['total']*100:+7.1f}% S {x['sharpe']:+5.2f} DD {x['dd']*100:4.0f}%"


def small():
    t0 = time.time()
    P = panel(load())
    days, syms = P["days"], P["syms"]
    ys = range(2019, 2027)
    yr = lambda r: " ".join(f"{y} {span(r, days, (y, 1, 1), (y, 12, 31))['total']*100:+.0f}" for y in ys)
    print(f"{P['C'].shape[1]} stocks | candidates a day: " + ", ".join(f"{y} {P['hold'][(days >= date(y,1,1).toordinal()) & (days <= date(y,12,31).toordinal())].sum(1).mean():.0f}" for y in ys) + f" | {time.time()-t0:.0f}s", flush=True)
    for s in ("SPY", "IWM"):
        c = P["bench"][s][1]
        r = np.r_[0.0, c[1:] / c[:-1] - 1]
        print(f"BENCH {s}: 2019-21 {fmt(span(r, days, *A1))} | 2022-23 {fmt(span(r, days, *A2))} | 2024-26 {fmt(span(r, days, *B1))} | {yr(r)}")
    fwd = np.full_like(P["cc"], np.nan); fwd[:-1] = P["cc"][1:]
    r = np.r_[0.0, np.nanmean(np.where(P["hold"], fwd, np.nan), axis=1)[:-1]]
    r[~np.isfinite(r)] = 0
    print(f"BENCH all candidates, equal weight, no costs: 2019-21 {fmt(span(r, days, *A1))} | 2022-23 {fmt(span(r, days, *A2))} | 2024-26 {fmt(span(r, days, *B1))} | {yr(r)}")
    live = {k: w for k, w in SC.FIXED_WEIGHTS.items() if w}
    # information coefficients of every KPI with the next 21 sessions, by period
    ks = ("lowvol", "high", "new", "liq", "mom6", "momx", "trend", "rev", "night", "nightday")
    f21 = np.full_like(P["C"], np.nan); f21[:-21] = P["C"][21:] / P["C"][:-21] - 1
    ic = {k: [] for k in ks}
    one = {k: score_of(P, {k: 1.0}) for k in ks}
    at = range(int(np.searchsorted(days, IS0)), len(days) - 21, 21)
    for i in at:
        m = P["hold"][i] & np.isfinite(f21[i])
        if m.sum() < 20:
            continue
        y = f21[i, m].argsort().argsort()
        for k in ks:
            ic[k].append((days[i], np.corrcoef(one[k][i, m].argsort().argsort(), y)[0, 1]))
    fit = {}
    for k, v in ic.items():
        g = [np.array([c for d, c in v if date(*a).toordinal() <= d <= date(*b).toordinal()]) for a, b in (A1, A2, B1)]
        w = np.r_[g[0], g[1]]
        fit[k] = w.mean()
        print(f"IC {k:9s} 2019-21 {g[0].mean():+.3f} | 2022-23 {g[1].mean():+.3f} | 2024-26 {g[2].mean():+.3f} | t(2019-23) {w.mean()/w.std(ddof=1)*len(w)**0.5:+.1f}")
    refit = {k: w for k, w in fit.items() if w > 0.01}
    order = lambda w: picks(score_of(P, w), P["hold"], 60)
    base = order(live)
    lock = (P["age"] >= 150) & (P["age"] <= 190)
    big = P["C"] >= 5
    BASE = {}
    tests = [("LIVE RULE", base, {}), ("top 15, keep 45", base, dict(n=15, keep=45)), ("top 20, keep 50", base, dict(n=20, keep=50)),
             ("keep 20", base, dict(keep=20)), ("keep 50", base, dict(keep=50)), ("no stop", base, dict(stop=0)), ("stop 10%", base, dict(stop=0.10)), ("stop 25%", base, dict(stop=0.25)),
             ("cash below the 200-day", base, dict(weak=0.0)), ("full size always", base, dict(weak=1.0)), ("filter on IWM", base, dict(gate="IWM")),
             ("filter on IWM, cash", base, dict(gate="IWM", weak=0.0)), ("size by calmness", base, dict(sizing="vol")),
             ("out before the lock-up ends (day 150-190)", base, dict(ban=lock)), ("price >= $5", base, dict(ban=~big)),
             ("listed >= 60 days", base, dict(ban=P["age"] < 60)), ("listed >= 180 days", base, dict(ban=P["age"] < 180)),
             ("refit weights 2019-23", order(refit), {}), ("calm + near high only", order({"lowvol": 1, "high": 1}), {}),
             ("calm + near high + money", order({"lowvol": 1, "high": 1, "liq": 1}), {}), ("without newness", order({k: w for k, w in live.items() if k != "new"}), {}),
             ("+ strong nights", order({**live, "night": 2.0}), {})]
    print("refit weights: " + ", ".join(f"{k} {v:.3f}" for k, v in refit.items()))
    for nm, rk, kw in tests:
        log = []
        r = book(P, rk, log=log, **kw)
        a, b, c = span(r, days, *A1), span(r, days, *A2), span(r, days, *B1)
        gain = {}
        for i, j, g in log:
            if days[i] >= date(2024, 1, 1).toordinal():
                gain[j] = gain.get(j, 0.0) + g
        best = sorted(gain, key=lambda j: -gain[j])[:3]
        w = span(book(P, rk, drop=best, **kw), days, *B1)
        crit = min(a["sharpe"], b["sharpe"])
        BASE = BASE or {"crit": crit, "c": c["total"], "w": w["total"]}
        ok = crit > BASE["crit"] + 0.05 and c["total"] >= BASE["c"] and w["total"] >= BASE["w"]
        print(f"{'ADOPT' if ok else '     '} {nm:42s} crit {crit:+.2f} | 2019-21 {fmt(a)} | 2022-23 {fmt(b)} | 2024-26 {fmt(c)} | without {'/'.join(syms[j] for j in best)} {fmt(w)} | {len(log)} tr | {yr(r)}", flush=True)
    lucky = []
    for seed in range(20):                               # any ten newer companies, held the same way
        r = book(P, picks(np.broadcast_to(np.random.default_rng(seed).random(P["C"].shape[1]), P["C"].shape), P["hold"], 60))
        lucky.append([span(r, days, *x)["total"] * 100 for x in (A1, A2, B1)])
    q = np.sort(np.array(lucky), axis=0)
    print("RANDOM picks (20 tries), median [worst, best]: " + " | ".join(f"{n} {q[10, k]:+.0f}% [{q[0, k]:+.0f}, {q[-1, k]:+.0f}]" for k, n in enumerate(("2019-21", "2022-23", "2024-26"))))
    print(f"{time.time()-t0:.0f}s", flush=True)
    # life of a new listing: average return per session against IWM, by days since the first trade
    iwm = P["bench"]["IWM"]
    parts = {"night": P["on"] - np.r_[np.nan, iwm[0][1:] / iwm[1][:-1] - 1][:, None], "day": P["day"] - (iwm[1] / iwm[0] - 1)[:, None]}
    can = lag(P["young"].astype(float)) == 1
    for a, b in ((1, 6), (7, 19), (20, 27), (28, 60), (61, 120), (121, 149), (150, 178), (179, 190), (191, 270), (271, 365), (366, 730), (731, 1096)):
        out = []
        for lo, hi in ((2018, 2023), (2024, 2026)):
            m = can & (P["age"] >= a) & (P["age"] <= b) & ((days >= date(lo, 1, 1).toordinal()) & (days <= date(hi, 12, 31).toordinal()))[:, None]
            q = []
            for k in ("night", "day"):
                x = np.clip(np.where(m, parts[k], np.nan), -0.3, 0.3)
                d = np.nanmean(x, axis=1)
                d = d[np.isfinite(d)]
                q.append(f"{k} {np.nanmean(x)*1e4:+6.1f} bps (t {d.mean()/d.std()*len(d)**0.5:+.1f})")
            out.append(f"{lo}-{hi} {q[0]}, {q[1]}, n {int(m.sum())}")
        print(f"AGE {a:4d}-{b:<4d} days: " + " | ".join(out))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- study "check" (declared before the run)
# The auction rules that passed, under live conditions. Shorts: one-day jumps above 60% are put back in (dropping them flatters a short
# seller), only names Alpaca lends today, with and without a far stop. Nights: against simply holding the whole group.
# Adopt a short rule if, lendable names only with a 25% stop, it is net positive in 2019-23 and 2024-26, at 1.5x costs, without its five
# best names and in >= 2 of the 3 later years; of those the best 2019-23 Sharpe. Adopt a night rule if it also beats its group's average
# night in both periods; again the best 2019-23 Sharpe.
def check():
    P = panel(load())
    days, last, O, H, C = P["days"], int(P["days"][-1]), P["O"], P["H"], P["C"]
    with np.errstate(divide="ignore", invalid="ignore"):
        rawday, up = C / O - 1, H / O - 1
    fwd = lambda x: np.vstack([x[1:], np.full((1, x.shape[1]), np.nan)])
    etb = P["etb"].astype(bool)[None, :]
    print(f"jumps above 60% in a session among new companies: {int((np.abs(rawday) > 0.6)[P['group']['new']].sum())} | lendable today: "
          f"{(P['group']['new'] & etb).sum() / P['group']['new'].sum():.0%} of new-company days")
    spy = P["bench"]["SPY"]
    legs_spy = {"night": np.r_[np.nan, spy[0][1:] / spy[1][:-1] - 1], "short": spy[1] / spy[0] - 1}

    def show(nm, r, c, top, lab):
        a, b = stats(r, c, days, IS0, IS1), stats(r, c, days, IS1 + 1, last)
        o, by = days > IS1, {}
        for v, j in zip((r[o] - c).ravel(), top[o].ravel()):
            if np.isfinite(v):
                by[j] = by.get(j, 0) + v
        r2 = np.where(np.isin(top, sorted(by, key=lambda j: -by[j])[:5]), np.nan, r)
        ys = [stats(r, c, days, date(y, 1, 1).toordinal(), date(y, 12, 31).toordinal())["net"] for y in range(2019, 2027)]
        hard, wo = stats(r, 1.5 * c, days, IS1 + 1, last)["net"], stats(r2, c, days, IS1 + 1, last)["net"]
        good = a["net"] > 0 and b["net"] > 0 and hard > 0 and wo > 0 and sum(v > 0 for v in ys[5:]) >= 2
        d = np.where(np.isfinite(r).sum(1) >= 3, np.nansum(r - c, axis=1) / K, 0.0)
        print(f"  {'PASS' if good else 'fail'} {lab:26s} IS {line(a)} | OOS {line(b)} | x1.5 {hard:+.1f} | w/o 5 best {wo:+.1f} | worst day {d[days >= IS0].min()*100:+.1f}% | by year "
              + " ".join(f"{v:+.0f}" for v in ys), flush=True)
        return d

    book_ = {}
    for g, s, sign in (("new", "tug20", 1), ("new", "atr", 1), ("new", "tug60", 1), ("new", "on60", 1)):
        nm = f"new high {s} short"
        print(nm)
        for lab, ok, src, stop in (("as tested", P["group"][g], P["day"], 0), ("jumps back in", P["group"][g], rawday, 0), ("lendable only", P["group"][g] & etb, rawday, 0),
                                   ("lendable, 15% stop", P["group"][g] & etb, rawday, .15), ("lendable, 25% stop", P["group"][g] & etb, rawday, .25)):
            top = picks(sign * P["sig"][s], ok)
            x = np.where(up >= stop, stop + 0.005, src) if stop else src
            r = np.take_along_axis(-fwd(x), np.maximum(top, 0), axis=1)
            r[top < 0] = np.nan
            book_[nm, lab] = show(nm, r, COST[g], top, lab)
    for g, s, sign in (("active", "day20", -1), ("active", "r5", -1), ("new", "tug20", 1)):
        nm = f"{g} {'high' if sign > 0 else 'low'} {s} night"
        print(nm)
        top = picks(sign * P["sig"][s], P["group"][g])
        r = leg_returns(P, top, "night")
        book_[nm, "all"] = show(nm, r, COST[g], top, "all")
        f = np.full_like(P["on"], np.nan); f[:-2] = P["on"][2:]; f[~P["group"][g]] = np.nan
        grp = np.nanmean(f, axis=1, keepdims=True)
        ex = r - grp
        for a, b, w in ((IS0, IS1, "2019-23"), (IS1 + 1, last, "2024-26")):
            m = (days >= a) & (days <= b)
            q = np.nanmean(ex[m], axis=1)
            q = q[np.isfinite(q)]
            print(f"    over the group's average night {w}: {q.mean()*1e4:+.1f} bps (t {q.mean()/q.std()*len(q)**.5:+.1f}); group {np.nanmean(grp[m])*1e4:+.1f}, SPY {np.nanmean(legs_spy['night'][m])*1e4:+.1f}")
    k = list(book_)
    M = np.corrcoef(np.array([book_[x][days >= IS0] for x in k]))
    print("correlations: " + " | ".join(f"{a[0]} [{a[1]}] ~ {b[0]} [{b[1]}] {M[i, j]:+.2f}" for i, a in enumerate(k) for j, b in enumerate(k) if i < j and a[1] in ("lendable, 25% stop", "all") and b[1] in ("lendable, 25% stop", "all")))
    # which names would it take now?
    for g, s, sign, ok in (("new", "tug20", 1, etb), ("new", "atr", 1, etb), ("active", "day20", -1, True), ("active", "r5", -1, True)):
        t = picks(sign * P["sig"][s], P["group"][g] & ok)[-1]
        print(f"next {g} {s}: " + ", ".join(f"{P['syms'][j]} ${C[-1, j]:.0f}" for j in t if j >= 0))


# ---------------------------------------------------------------- study "quotes": what the night rules would pay on the paper account
# Paper fills "opg"/"cls" orders at the quote, not at the auction price. So: buy at the ask just before the close, sell at the bid right
# after the open (and 30, 60, 300 seconds later), against the official prices the study used. Go live only if gross minus this is positive.
def quotes():
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    P = panel(load())
    ny, days = ZoneInfo("America/New_York"), P["days"]
    pace = [time.time()]

    def q(sym, a, b, n, sort):
        pace[0] = max(pace[0] + 0.5, time.time())                       # two requests a second: the live bots share the limit
        time.sleep(max(0, pace[0] - time.time()))
        f = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            j = A.call("GET", A.DATA + "/v2/stocks/quotes" + A._q(dict(symbols=sym, start=f(a), end=f(b), limit=n, feed="sip", sort=sort)), retries=6)
        except Exception as e:
            print("quotes", sym, str(e)[:90])
            return []
        return [(x["bp"], x["ap"]) for x in (j.get("quotes") or {}).get(sym) or [] if x["ap"] > x["bp"] > 0 and x["ap"] / x["bp"] < 1.2]

    def one(job):
        nm, i, j = job
        sym, d0, d1 = P["syms"][j], date.fromordinal(int(days[i])), date.fromordinal(int(days[i + 1]))
        c = datetime(d0.year, d0.month, d0.day, 16, 0, tzinfo=ny)
        o = datetime(d1.year, d1.month, d1.day, 9, 30, tzinfo=ny)
        end = q(sym, c - timedelta(seconds=60), c, 10, "desc")
        out = {"nm": nm, "i": i, "gross": P["on"][i + 1, j], "sym": sym}
        if end:
            out["buy"] = np.median([a for _, a in end]) / P["C"][i, j] - 1
            out["cs"] = np.median([a / b - 1 for b, a in end]) / 2
        for k, sec in (("0s", 0), ("30s", 30), ("60s", 60), ("300s", 300)):
            x = q(sym, o + timedelta(seconds=sec), o + timedelta(seconds=sec + 20), 10, "asc")
            if x:
                out[k] = 1 - np.median([b for b, _ in x]) / P["O"][i + 1, j]
                out["s" + k] = np.median([a / b - 1 for b, a in x]) / 2
        return out

    jobs, T = [], len(days)
    for nm, g, s, sign, n in (("new high tug20", "new", "tug20", 1, 14), ("active low day20", "active", "day20", -1, 6)):
        top = picks(sign * P["sig"][s], P["group"][g])
        rows = [i for i in range(T - 2 - n, T - 1) if date.fromordinal(int(days[i])) != date(2026, 11, 27)]     # half day
        jobs += [(nm, i, j) for i in rows for j in top[i - 1] if j >= 0]                 # ranked with yesterday's data, as the study does
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, jobs))
    for nm in ("new high tug20", "active low day20"):
        r = [x for x in res if x["nm"] == nm]
        m = lambda k: (np.nanmean([x[k] for x in r if k in x]) * 1e4, np.nanmedian([x[k] for x in r if k in x]) * 1e4)
        print(f"QUOTES {nm}: {len(r)} picks | gross night {m('gross')[0]:+.1f} bps | buy at the ask vs official close: mean {m('buy')[0]:+.1f}, median {m('buy')[1]:+.1f} (half-spread {m('cs')[1]:.1f})")
        for k in ("0s", "30s", "60s", "300s"):
            print(f"  sell at the bid {k:>4s} after the open vs official open: mean {m(k)[0]:+.1f}, median {m(k)[1]:+.1f} (half-spread mean {m('s' + k)[0]:.1f}, median {m('s' + k)[1]:.1f})")
        by = {}
        for x in r:
            by.setdefault(x["sym"], []).append(x.get("buy", np.nan) + x.get("0s", np.nan))
        print("  cost by name: " + ", ".join(f"{k} {np.nanmean(v)*1e4:+.0f} ({len(v)})" for k, v in sorted(by.items(), key=lambda kv: -np.nanmean(kv[1]))))


# ---------------------------------------------------------------- study "timing" (declared before the run)
# At what time of day should the multi-day small-company bot trade? Same live rule and decisions (data to yesterday's close), filled at the
# open or at the close of the next session, each with the measured half-spread of that time as its cost. Trade near the close if its net
# Sharpe is higher in 2019-23 and in 2024-26; otherwise stay in the morning, at the first time whose spread is close to the day's normal.
# The same table for the names the 5-minute bot trades shows what its entries really cost.
def timing():
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    t0 = time.time()
    P = panel(load())
    ny, days, syms = ZoneInfo("America/New_York"), P["days"], P["syms"]
    live = picks(score_of(P, {k: w for k, w in SC.FIXED_WEIGHTS.items() if w}), P["hold"], 60)
    IS = ((2019, 1, 2), (2023, 12, 31))
    for at in ("open", "close"):
        for cost in (0.0, 0.0005, 0.001, 0.002, 0.003, 0.005, 0.008):
            log = []
            r = book(P, live, at=at, cost=cost, log=log)
            print(f"FILL at the {at:5s} cost {cost*1e4:3.0f} bps a side: 2019-23 {fmt(span(r, days, *IS))} | 2024-26 {fmt(span(r, days, *B1))} | {len(log)} trades", flush=True)
    pct = lambda x: np.where(P["group"]["new"] & np.isfinite(x), x, -np.inf).argsort(1).argsort(1)
    blend = pct(P["C"] * P["V"]) + pct(P["atr"]) + pct(P["sig"]["surge"]) + pct(np.abs(P["cc"]))
    lists = {"multi-day bot, top 10": live[:, :10], "5-minute bot, day list": picks(blend.astype(float), P["group"]["new"], 10)}
    clock = [(9, 30, 5), (9, 31, 0), (9, 35, 0), (9, 45, 0), (10, 0, 0), (10, 35, 0), (12, 0, 0), (14, 0, 0), (15, 30, 0), (15, 50, 0), (15, 58, 0)]
    pace = [time.time()]

    def one(job):
        nm, i, k = job
        names = [syms[j] for j in lists[nm][i - 1] if j >= 0]
        d = date.fromordinal(int(days[i]))
        a = datetime(d.year, d.month, d.day, *clock[k], tzinfo=ny).astimezone(timezone.utc)
        pace[0] = max(pace[0] + 0.4, time.time())
        time.sleep(max(0, pace[0] - time.time()))
        z = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            j = A.call("GET", A.DATA + "/v2/stocks/quotes" + A._q(dict(symbols=",".join(names), start=z(a), end=z(a + timedelta(seconds=4)), limit=10000, feed="sip")), retries=6)
        except Exception as e:
            print("quotes", str(e)[:90])
            return nm, k, {}
        got = {s: [x["ap"] / x["bp"] - 1 for x in v if x["ap"] >= x["bp"] > 0] for s, v in (j.get("quotes") or {}).items()}
        return nm, k, {s: float(np.median(v)) / 2 for s, v in got.items() if v}
    T = len(days)
    rows = [i for i in range(T - 13, T) if date.fromordinal(int(days[i])) != date(2026, 11, 27)]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, [(nm, i, k) for nm in lists for i in rows for k in range(len(clock))]))
    for nm in lists:
        print(f"SPREAD {nm} ({len(rows)} sessions), half the gap between bid and ask in bps:")
        for k, c in enumerate(clock):
            v = np.array([x for n, q, g in res if n == nm and q == k for x in g.values()]) * 1e4
            if len(v):
                print(f"  {c[0]:02d}:{c[1]:02d}:{c[2]:02d} ET  mean {v.mean():6.1f} | median {np.median(v):6.1f} | 80% below {np.percentile(v, 80):6.1f} | n {len(v)}")
        by = {}
        for n, q, g in res:
            if n == nm and clock[q][0] in (10, 12, 14):
                for s, x in g.items():
                    by.setdefault(s, []).append(x)
        print("  by name, 10:00-14:00: " + ", ".join(f"{s} {np.median(v)*1e4:.0f}" for s, v in sorted(by.items(), key=lambda kv: -np.median(kv[1]))))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- study "rolling" (user request, declared before the run)
# Re-train the small-company ranking every month on a moving window of fixed length: Dec 2024 - Dec 2025 predicts Jan 2026, Jan 2025 - Jan 2026
# predicts Feb 2026, and so on (13 calendar months). Everything else is the live rule (`book`). Target: the rank of the next 21 sessions'
# return among the day's candidates; a training row counts only if those 21 sessions were over on the training day (no look-ahead).
# MAIN = 13 months, monthly, the recipe behind the live weights (mean rank correlation per KPI, negatives dropped). The other rows show whether
# the answer depends on the model (ridge, boosted trees), the window (6, 25, all) or the pace (quarterly, half-way to the live weights).
# Adopt the main version only if it beats the live weights by the rule of study "small": worse Sharpe of 2019-21 / 2022-23 up by > 0.05, and
# 2024-26 no worse with all names and without that period's three best. The live weights were fitted on Nov 2023 - Jun 2025, so they know part
# of 2024-25: "equal weights" is the comparison without any training.
R_KEYS = ("lowvol", "high", "new", "liq", "mom6", "momx", "trend", "rev")


def rolling():
    from sklearn.ensemble import HistGradientBoostingRegressor
    t0 = time.time()
    P = panel(load())
    days, syms, ok, C = P["days"], P["syms"], P["hold"], P["C"]
    H = 21
    X = np.stack([np.where(ok, score_of(P, {k: 1.0}), np.nan) for k in R_KEYS], axis=2) / 100 - 0.5            # sessions x stocks x KPIs
    fwd = np.full_like(C, np.nan)
    fwd[:-H] = C[H:] / C[:-H] - 1
    y = pct_rank(np.where(ok & np.isfinite(fwd), fwd, np.nan)) / 100 - 0.5
    good = np.isfinite(y).sum(1) >= 20
    corr = lambda s, i: rank_corr(s, y[i])               # of a score with what followed
    ics = np.array([[corr(X[i, :, k], i) if good[i] else np.nan for k in range(len(R_KEYS))] for i in range(len(days))])
    dts = [date.fromordinal(int(d)) for d in days]
    ends = [i for i in range(len(days) - 1) if dts[i].month != dts[i + 1].month]                                 # last session of each month
    live = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in R_KEYS])
    unit = lambda w: w / np.abs(w).sum()

    def train(e, months, how):
        d = dts[e]
        m0 = d.year * 12 + d.month - 1 - (months - 1)                                                             # first month of the window
        a = int(np.searchsorted(days, date(m0 // 12, m0 % 12 + 1, 1).toordinal())) if months else 0
        rows = [i for i in range(a, e - H + 1) if good[i]]
        if len(rows) < 60:
            return None
        if how == "ic":
            w = np.maximum(np.nanmean(ics[rows], axis=0), 0)
            return unit(w) if w.sum() > 0 else None
        m = np.isfinite(y[rows])
        A_, b = X[rows][m], y[rows][m]
        if how == "ridge":
            return np.linalg.solve(A_.T @ A_ + 0.02 * len(b) * np.eye(A_.shape[1]), A_.T @ b)
        return HistGradientBoostingRegressor(max_iter=60, learning_rate=0.05, max_depth=3, min_samples_leaf=200, random_state=0).fit(A_, b)

    def scores(months, how, pace=1, mix=0.0, phase=None):
        S, hist = X @ unit(np.ones(len(R_KEYS))), {}
        fits, last = [e for k, e in enumerate(ends) if (k % pace == pace - 1 if phase is None else k == 11 or k > 11 and k % pace == phase)], len(days)
        for e, nxt in zip(fits, fits[1:] + [last]):      # used from the evening of the training day until the next training
            w = train(e, months, how)
            if w is None:
                continue
            if how == "trees":
                m = ok[e:nxt]
                S[e:nxt][m] = w.predict(X[e:nxt][m])
            else:
                w = w if not mix else mix * unit(live) + (1 - mix) * unit(w)
                S[e:nxt], hist[dts[e]] = X[e:nxt] @ w, w
        return S, hist
    variants = [("LIVE weights (fixed)", None, {}), ("MAIN 13 months, monthly", (13, "ic"), {}), ("equal weights (no training)", "eq", {}),
                ("13 months, ridge", (13, "ridge"), {}), ("13 months, boosted trees", (13, "trees"), {}), ("6 months", (6, "ic"), {}), ("25 months", (25, "ic"), {}),
                ("all data so far", (0, "ic"), {}), ("13 months, quarterly", (13, "ic"), {"pace": 3}), ("13 months, half-way to live", (13, "ic"), {"mix": 0.5})]
    # follow-up question: two years. Trained on 25 months and kept for 12 or 24 months; the start month must not matter, so several are shown
    variants += [(f"25 months, kept {n}, start {k}", (25, "ic"), {"pace": n, "phase": k}) for n, ks in ((12, (2, 5, 8, 11)), (24, (2, 8, 14, 20))) for k in ks]
    yr = lambda r: " ".join(f"{q} {span(r, days, (q, 1, 1), (q, 12, 31))['total']*100:+.0f}" for q in range(2019, 2027))
    print(f"{C.shape[1]} stocks, {len(ends)} month ends, first training {dts[next(e for e in ends if train(e, 13, 'ic') is not None)]} | {time.time()-t0:.0f}s", flush=True)
    spy = P["bench"]["SPY"][1]
    q = np.r_[0.0, spy[1:] / spy[:-1] - 1]
    print(f"BENCH SPY: 2019-21 {fmt(span(q, days, *A1))} | 2022-23 {fmt(span(q, days, *A2))} | 2024-26 {fmt(span(q, days, *B1))} | {yr(q)}")
    BASE, base_ic, keep = {}, None, {}
    test = [i for i in range(int(np.searchsorted(days, date(2019, 2, 28).toordinal())), len(days) - H, H) if good[i]]
    for nm, spec, kw in variants:
        hist = {}
        if spec is None or spec == "eq":
            S = X @ unit(live if spec is None else np.ones(len(R_KEYS)))
        else:
            S, hist = scores(*spec, **kw)
        ic = np.array([corr(S[i], i) for i in test])
        base_ic = ic if base_ic is None else base_ic
        diff = ic - base_ic
        rk, log = picks(S, ok, 60), []
        r = book(P, rk, log=log)
        a, b, c = span(r, days, *A1), span(r, days, *A2), span(r, days, *B1)
        late = span(r, days, (2025, 7, 1), (2026, 12, 31))
        gain = {}
        for i, j, g in log:
            if days[i] >= date(2024, 1, 1).toordinal():
                gain[j] = gain.get(j, 0.0) + g
        best = sorted(gain, key=lambda j: -gain[j])[:3]
        w = span(book(P, rk, drop=best), days, *B1)
        crit = min(a["sharpe"], b["sharpe"])
        BASE = BASE or {"crit": crit, "c": c["total"], "w": w["total"]}
        win = crit > BASE["crit"] + 0.05 and c["total"] >= BASE["c"] and w["total"] >= BASE["w"]
        t = f"{diff.mean():+.3f} (t {diff.mean()/diff.std(ddof=1)*len(diff)**0.5:+.1f})" if diff.any() else "-"
        print(f"{'BEATS LIVE' if win else '          '} {nm:28s} crit {crit:+.2f} | 2019-21 {fmt(a)} | 2022-23 {fmt(b)} | 2024-26 {fmt(c)} | without {'/'.join(syms[j] for j in best)} {fmt(w)} | "
              f"Jul 2025 on {fmt(late)} | IC {np.nanmean(ic):+.3f}, vs live {t} | {len(log)} tr | {yr(r)} | {time.time()-t0:.0f}s", flush=True)
        keep[nm] = r
        if nm.startswith("MAIN"):
            ch = [np.abs(v - u).sum() / 2 for u, v in zip(list(hist.values()), list(hist.values())[1:])]
            print(f"  weights moved per month: {np.mean(ch):.0%} on average, at most {np.max(ch):.0%}")
            for d, v in hist.items():
                if d >= date(2025, 11, 1) or d.month == 12:
                    print(f"  trained {d}: " + " ".join(f"{k} {x:.0%}" for k, x in zip(R_KEYS, v)))
    print("  live weights:       " + " ".join(f"{k} {x:.0%}" for k, x in zip(R_KEYS, unit(live))))
    for m in range(1, 13):
        lo, hi = (2026, m, 1), date.fromordinal(date(2026 + m // 12, m % 12 + 1, 1).toordinal() - 1)
        print(f"MONTH 2026-{m:02d}: " + " | ".join(f"{n} {span(x, days, lo, (hi.year, hi.month, hi.day))['total']*100:+.1f}%" for n, x in
              (("SPY", q), ("live", keep["LIVE weights (fixed)"]), ("monthly", keep["MAIN 13 months, monthly"]), ("equal", keep["equal weights (no training)"]))))
    print(f"done in {time.time()-t0:.0f}s")


# ---------------------------------------------------------------- study "compare": the saved download against a fresh one
# The same rule made +259% on one full download and +220% on another of the same day. Which prices differ, and which copy is right?
def compare(old=None, new=None):
    import retrain as T
    if new is None:
        old = load()
        fetch()
        new = load()
    ia, ib = ({s: j for j, s in enumerate(d["syms"].tolist())} for d in (old, new))
    both = sorted(set(ia) & set(ib))
    day = {d: i for i, d in enumerate(new["days"].tolist())}
    ra = [i for i, d in enumerate(old["days"].tolist()) if d in day]
    rb = [day[d] for d in old["days"].tolist() if d in day]
    print(f"COMPARE saved {len(ia)} stocks to {date.fromordinal(int(old['days'][-1]))} | fresh {len(ib)} to {date.fromordinal(int(new['days'][-1]))} | only saved {len(set(ia)-set(ib))}: {sorted(set(ia)-set(ib))[:25]} | "
          f"only fresh {len(set(ib)-set(ia))}: {sorted(set(ib)-set(ia))[:25]}", flush=True)
    ja, jb = [ia[s] for s in both], [ib[s] for s in both]
    for k, name in ((3, "close"), (0, "open"), (2, "low"), (4, "volume")):
        a, b = old["X"][k][np.ix_(ra, ja)], new["X"][k][np.ix_(rb, jb)]
        fa, fb = np.isfinite(a), np.isfinite(b)
        with np.errstate(divide="ignore", invalid="ignore"):
            off = fa & fb & (np.abs(b / a - 1) > 0.002)
        n = off.sum(0)
        worst = np.argsort(-n)[:12]
        print(f"COMPARE {name}: days with a price only saved {int((fa & ~fb).sum()):,}, only fresh {int((~fa & fb).sum()):,}, in both {int((fa & fb).sum()):,}; differ by over 0.2%: {int(off.sum()):,} in {int((n > 0).sum())} stocks | most: "
              + ", ".join(f"{both[j]} {n[j]}d x{np.median((b[:, j] / a[:, j])[off[:, j]]):.3f}" for j in worst if n[j]), flush=True)
        if name == "close":
            miss = (fa != fb).sum(0)
            print("COMPARE most missing days: " + ", ".join(f"{both[j]} saved {fa[:, j].sum()} fresh {fb[:, j].sum()}" for j in np.argsort(-miss)[:12] if miss[j]), flush=True)
    f = [s for s in both if old["first"][ia[s]] != new["first"][ib[s]]]
    g = [s for s in both if old["dead"][ia[s]] != new["dead"][ib[s]]]
    print(f"COMPARE first trading month differs: {len(f)} {[(s, int(old['first'][ia[s]]) - int(new['first'][ib[s]])) for s in f[:12]]} | listed/delisted differs: {len(g)} {g[:20]}", flush=True)
    logs = {}
    for name, d in (("saved", old), ("fresh", new)):
        M = T.Small(panel(d))
        P, dts = M.P, M.dts
        for x in T.live_lists(M):
            print(f"COMPARE {name} live list {x['day']}: {x['in10']} of {x['of']} in the test's top 10, {x['in30']} in its top 30; not: {x['not']} | test {x['test']}", flush=True)
        fix = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in M.keys])
        for rule, memory in (("fixed", None), ("all history", 9999), ("36 months", 36)):
            if memory:
                T.MEMORY["small"] = memory
            rank, log = M.rank(M.X @ (fix / fix.sum())) if memory is None else M.rank(M.walk()), []
            r = book(P, rank, n=10, keep=30, stop=0.15, weak=0.5, log=log)
            part = lambda a, b: float(np.prod([1 + x for x, q in zip(r, dts) if a <= q.year <= b]) - 1) * 100
            gain = {}
            for i, j, x in log:
                s = str(P["syms"][j])
                gain[s] = gain.get(s, 0.0) + x
            logs[name, rule] = gain
            print(f"COMPARE {name} {rule:12s} 2019-21 {part(2019, 2021):+7.1f}% 2022-23 {part(2022, 2023):+6.1f}% 2024-26 {part(2024, 2026):+7.1f}% all {part(2019, 2026):+7.1f}% | names {len(gain)}", flush=True)
    for rule in ("fixed", "all history", "36 months"):
        x, y = logs["saved", rule], logs["fresh", rule]
        d = sorted(set(x) | set(y), key=lambda s: -abs(x.get(s, 0) - y.get(s, 0)))[:14]
        print(f"COMPARE {rule}, stocks whose gain differs most (saved / fresh, as shares of the start money): " + ", ".join(f"{s} {x.get(s, 0):+.2f}/{y.get(s, 0):+.2f}" for s in d), flush=True)


# ---------------------------------------------------------------- "daily_live": does the live screen, run now on real data, give the test's list?
def live_list():
    P = panel(load())
    res = SC.run(date.fromordinal(int(P["days"][-1])))
    day, w = res["market"]["session"], {k: v for k, v in SC.DEFAULT_WEIGHTS.items() if v}
    i = [date.fromordinal(int(d)).isoformat() for d in P["days"]].index(day)
    s, live = score_of(P, w)[i], [r["sym"] for r in res["rows"]]
    test = [str(P["syms"][j]) for j in np.argsort(-s, kind="stable") if np.isfinite(s[j])]
    at = {x: j for j, x in enumerate(P["syms"].tolist())}
    print(f"LIVE LIST of {day}: {res['universe']['candidates']} candidates live, {len(test)} in the test | same in top 10: {len(set(live[:10]) & set(test[:10]))}, top 30: {len(set(live[:30]) & set(test[:30]))} | "
          f"only live {sorted(set(live) - set(test))[:20]} | only test {sorted(set(test[:len(live)]) - set(live))[:20]}", flush=True)
    for n, r in enumerate(res["rows"][:30]):
        x = r["sym"]
        j, v = at.get(x), lambda a: float(a[i, at[x]])
        print(f"{n + 1:3d} {x:5s} live {r['score']:6.2f} test " + (f"{s[j]:6.2f} place {test.index(x) + 1 if x in test else 0:3d} | price {r['price']:.2f}/{v(P['C']):.2f} | $M a day {r['liq'] / 1e6:.1f}/{np.exp(v(P['dv'])) / 1e6:.1f} | "
              f"range {r['range']:.4f}/{v(P['atr']):.4f} | high {r['high']:.4f}/{v(P['sig']['high']):.4f} | mom6 {r['mom6']:+.3f}/{v(P['sig']['r126']):+.3f} | since {r['first']}/{date.fromordinal(int(P['first'][j]))}" if j is not None else "missing"), flush=True)


# ---------------------------------------------------------------- "daily_listed": how much did companies that only look new flatter the test?
def listed():
    import base64
    import gzip
    import retrain as T
    d = load()
    ask_listing_dates(d, 3300)
    old = SC.older()
    text = base64.b64encode(gzip.compress(open(SC.LISTED, "rb").read(), 9)).decode()
    for i in range(0, len(text), 4000):
        print("FILE listed " + text[i:i + 4000])
    for name, o in (("as before", {}), ("without them", old)):
        M = T.Small(panel(d, o))
        fix, w = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in M.keys]), M.train(len(M.days) - 1)
        print(f"RESULT {name}: {M.ok[-1].sum()} candidates on the last day, {M.ok[M.days >= IS0].sum(1).mean():.0f} on average | weights now " +
              " ".join(f"{k} {x * 3 / w.max():.2f}" for k, x in zip(M.keys, w) if x > 0), flush=True)
        for rule, rank in (("fixed weights", M.rank(M.X @ (fix / fix.sum()))), ("36 months", M.rank(M.walk()))):
            log = []
            r = book(M.P, rank, log=log)
            parts = [span(r, M.days, a, b) for a, b in (((2019, 1, 1), (2021, 12, 31)), ((2022, 1, 1), (2023, 12, 31)), ((2024, 1, 1), (2026, 12, 31)), ((2019, 1, 1), (2026, 12, 31)))]
            gain = {}
            for i, j, g in log:
                gain.setdefault(str(M.P["syms"][j]), [0.0, 0])
                gain[str(M.P["syms"][j])][0] += g
                gain[str(M.P["syms"][j])][1] += 1
            false = {s: v for s, v in gain.items() if s in old}
            print(f"RESULT {name} | {rule:13s} | 2019-21 {fmt(parts[0])} | 2022-23 {fmt(parts[1])} | 2024-26 {fmt(parts[2])} | all {fmt(parts[3])} | {len(gain)} names, of them older {len(false)} with "
                  f"{sum(v[0] for v in false.values()):+.2f} of the gain {sum(v[0] for v in gain.values()):+.2f}: " + ", ".join(f"{s} {v[0]:+.2f}" for s, v in sorted(false.items(), key=lambda kv: -abs(kv[1][0]))[:15]), flush=True)


# ---------------------------------------------------------------- "daily_weights": trained or fixed weights on the corrected list
def weights():
    """Declared before its first run (Dec 24 2026, 16:20 ET). Without the companies that only looked new, the ranking trained on 36 months fell behind the
    fixed weights in the ten-stock test, although it orders all names slightly better. Skill or luck of a few stocks? Both rankings run books of 10, 20, 30
    and 50 stocks (kept while in the top 3 x N, other rules as live), compared month by month on the months the fixed weights were never tuned on (all but
    Nov 2023 - Jun 2025). Rule: one side is BETTER if it is ahead in at least 90% of 4,000 resamples (blocks of 6 months) with 10 stocks and with two of the
    other three sizes. Anything else is no measurable difference, and the user's choice (always the trained weights) stands."""
    import retrain as T
    M = T.Small()
    fix = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in M.keys])
    S = {"trained": M.walk(), "fixed": M.X @ (fix / fix.sum())}
    month = np.array([d.year * 12 + d.month - 1 for d in M.dts])
    lo, tuned = M.days >= IS0, (month >= 2023 * 12 + 10) & (month <= 2025 * 12 + 5)
    ms = [m for m in np.unique(month[lo]) if not tuned[month == m].any()]
    monthly = lambda r: np.array([np.log1p(r[month == m]).sum() for m in ms])
    rng, ahead = np.random.default_rng(0), {}
    at = ((rng.integers(0, len(ms), (4000, -(-len(ms) // 6)))[:, :, None] + np.arange(6)) % len(ms)).reshape(4000, -1)[:, :len(ms)]
    show = lambda r: f"{(np.exp(monthly(r).sum()) - 1) * 100:+7.1f}% S {r[lo & ~tuned].mean() / r[lo & ~tuned].std() * 252 ** .5:+.2f}"
    for n in (10, 20, 30, 50):
        r = {k: book(M.P, picks(x, M.ok, 3 * n), n=n, keep=3 * n) for k, x in S.items()}
        d = monthly(r["trained"]) - monthly(r["fixed"])
        ahead[n] = float((d[at].mean(1) > 0).mean())
        print(f"RESULT {n:2d} stocks | {len(ms)} unseen months: trained {show(r['trained'])} | fixed {show(r['fixed'])} | trained ahead by {d.mean() * 100:+.2f}% a month, in {ahead[n]:.0%} of the resamples | "
              f"all of 2019-26: trained {fmt(span(r['trained'], M.days, (2019, 1, 1), (2026, 12, 31)))}, fixed {fmt(span(r['fixed'], M.days, (2019, 1, 1), (2026, 12, 31)))}", flush=True)
    fwd = np.where(M.ok[:-1], M.P["cc"][1:], np.nan)
    every = np.r_[0.0, np.nan_to_num(np.nanmean(np.where(np.isfinite(fwd).any(1)[:, None], fwd, 0.0), axis=1))]
    s = M.P["bench"]["SPY"][1]
    print(f"RESULT yardsticks, unseen months: all newer companies {show(every)} | SPY {show(np.r_[0.0, s[1:] / s[:-1] - 1])}")
    side = lambda ok: ok(ahead[10]) and sum(ok(ahead[n]) for n in (20, 30, 50)) >= 2
    print("DECISION " + ("fixed weights are better" if side(lambda x: x <= 0.1) else "trained weights are better" if side(lambda x: x >= 0.9) else "no measurable difference"), flush=True)


if __name__ == "__main__":
    {"daily_fetch": fetch, "daily_legs": legs, "daily_small": small, "daily_check": check, "daily_quotes": quotes, "daily_timing": timing, "daily_rolling": rolling,
     "daily_compare": compare, "daily_live": live_list, "daily_listed": listed, "daily_weights": weights}[sys.argv[1]]()
