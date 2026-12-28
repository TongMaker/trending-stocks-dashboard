"""research.yml modes small_quality_fetch / small_quality: do the companies' own numbers improve the multi-day small-company bot?
Every earlier study of this bot (PROGRESS rows 35-56) ranked by price and volume alone. This one adds what the companies report to the SEC, each number
from the day after it was filed, delisted companies included. Declared before the first run (Dec 28 2026):

  Seven parts, each known from the literature with its direction (percentile among the day's candidates, higher = better):
    roa      net income of the last 12 months / assets          gpa   gross profit / assets          cash  operating cash flow / assets
    growth   sales against the same period a year before         turn  net income of the quarter minus the one a year before, / assets
    noissue  no new shares sold in the last six months (prospectuses 424B1/4/5/7 later than 45 days after the listing)
    ear      gain over SPY around the last quarterly report (the day before to the day after, 8-K item 2.02), valid for 63 sessions
  quality    mean of the parts a company has, at least three; otherwise neutral (50). Equal weights: nothing here was fitted.
  Rankings   live       the eight price KPIs, weights trained every month on 36 months (retrain.py)
             MAIN       quality as a ninth KPI, trained the same way
             parts      the seven parts as seven more KPIs            half    half live score, half quality
             filter     live, without the worst third by quality      cap     live / MAIN with at most 3 of 10 stocks from one industry (SIC, two digits)
  Books      the live rule with 10 stocks (kept while in the top 30) and with 20 (top 60); 0.3% cost a side
  Decision 1 the ranking changes to MAIN if its rank correlation with the next 21 sessions beats live by two standard errors (paired months 2019-26) AND its
             ten-stock book has the higher Sharpe ratio in at least 75% of 40 draws without a random fifth of the stocks. The others can only become
             candidates for new months.
  Decision 2 20 stocks instead of 10, with the ranking of decision 1, if the Sharpe ratio is higher in at least 75% of the draws AND the deepest drop is
             smaller in at least two of 2019-21, 2022-23, 2024-26. (Seen before with price KPIs only, row 56: 20 stocks +146% S .59, 10 stocks +121% S .52.)"""
from __future__ import annotations

import copy
import gzip
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from multiprocessing import get_context

import numpy as np

from common import ET

FILE = "sec_facts.json.gz"
PARTS = ("roa", "gpa", "cash", "growth", "turn", "noissue", "ear")
CONCEPTS = {                                             # first name = first choice; US rules, then the international ones of foreign companies
    "assets": ["Assets"],
    "sales": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
              "RevenuesNetOfInterestExpense", "Revenue", "RevenueFromContractsWithCustomers"],
    "income": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLossAttributableToOwnersOfParent"],
    "gross": ["GrossProfit"],
    "cost": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfSales"],
    "cash": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", "CashFlowsFromUsedInOperatingActivities"]}
REPORTS, SOLD = {"10-K", "10-Q", "20-F", "40-F", "6-K", "10-KT"}, {"424B1", "424B4", "424B5", "424B7"}
LISTING = {"8-A12B", "8-A12G", "424B4", "424B1", "424B3"}
OLD = 500                                                # days after which the last reported numbers no longer count
num = lambda s: date.fromisoformat(s).toordinal()


# ---------------------------------------------------------------- download
class Sec:
    """At most 8 requests a second over all threads (the SEC allows 10). Complete or an error; None = the SEC has nothing under this address."""
    lock, at = threading.Lock(), 0.0

    @classmethod
    def get(cls, url, text=False):
        for i in range(6):
            with cls.lock:
                cls.at = max(cls.at + 0.125, time.time())
                wait = cls.at - time.time()
            time.sleep(max(0, wait))
            try:
                req = urllib.request.Request(url, headers={"User-Agent": os.environ["SEC_USER_AGENT"], "Accept-Encoding": "gzip"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    raw = r.read()
                raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
                return raw.decode("latin-1") if text else json.loads(raw)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                err = f"HTTP {e.code}"
            except Exception as e:
                err = type(e).__name__
            time.sleep(2 ** i)
        raise RuntimeError(f"SEC: {url.rsplit('/', 1)[-1]}: {err}")


CUT = re.compile(r"\b(CLASS [A-Z]\b|COMMON|ORDINARY|AMERICAN DEPOSITARY|ADS|ADR|SUBORDINATE|VOTING|SHARES|STOCK|SERIES [A-Z]\b|CAPITAL STOCK|REGISTERED|EACH REP).*")
FILL = re.compile(r"\b(INC|INCORPORATED|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|LLC|LP|NV|SA|AG|SE|THE|DE|NEW)\b")


def plain(name):
    """A company name without its legal form and share class, to compare Alpaca's names with the SEC's."""
    s = re.sub(r"\(.*?\)|/[A-Z]{2,3}/?|\\[A-Z]{2,3}\\?", " ", name.upper())
    s = re.sub(r"[^A-Z0-9&]+", " ", re.sub(r"[.,'’`]", "", s))
    s = CUT.sub("", s).replace("HLDGS", "HOLDINGS").replace(" AND ", " & ")
    return " ".join(FILL.sub(" ", s).split())


def filings(cik, since):
    """(sic, name, [[form, filed, accepted, items], ...]) of a company, from ordinal day `since` on."""
    j = Sec.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if not j:
        return None
    parts = [j["filings"]["recent"]] + [Sec.get("https://data.sec.gov/submissions/" + f["name"]) for f in j["filings"].get("files") or [] if num(f["filingTo"]) >= since]
    want = REPORTS | SOLD | LISTING | {"8-K"}
    rows = [[f, d, a, i if f == "8-K" else ""] for p in parts if p for f, d, a, i in zip(p["form"], p["filingDate"], p["acceptanceDateTime"], p["items"])
            if (f in want or f.startswith("CERT")) and num(d) >= since and (f != "8-K" or "2.02" in (i or ""))]
    return j.get("sic") or "", j.get("name") or "", sorted(rows, key=lambda r: r[1])


def evidence(rows, first, ticker):
    """How surely these filings belong to a company whose first price is of day `first`: a listing at that time, reports after it, the same ticker today."""
    near = lambda forms, a, b: any((r[0] in forms or r[0].startswith("CERT") and forms is LISTING) and a <= num(r[1]) - first <= b for r in rows)
    return 3 * near(LISTING, -150, 75) + 2 * near(REPORTS, -30, 450) + 2 * ticker


def facts(cik, a, b):
    """{group: [[start, end, value, filed, place in CONCEPTS, currency], ...]} for periods and filings between the ordinal days a and b."""
    j = Sec.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
    out = {k: [] for k in CONCEPTS}
    for tax in ("us-gaap", "ifrs-full"):
        have = ((j or {}).get("facts") or {}).get(tax) or {}
        for k, names in CONCEPTS.items():
            for n, c in enumerate(names):
                for unit, rows in ((have.get(c) or {}).get("units") or {}).items():
                    if len(unit) == 3:
                        out[k] += [[num(r.get("start") or r["end"]), num(r["end"]), r["val"], num(r["filed"]), n, unit] for r in rows if r["end"] and a - 800 <= num(r["end"]) and num(r["filed"]) <= b]
    return out


def directory(names):
    """Where to look a company up: ({ticker: number}, {plain name: numbers}) of the SEC, for these names."""
    tick = {v["ticker"]: int(v["cik_str"]) for v in Sec.get("https://www.sec.gov/files/company_tickers.json").values()}
    want, byname = {plain(n) for n in names if plain(n)}, {}
    for l in Sec.get("https://www.sec.gov/Archives/edgar/cik-lookup-data.txt", text=True).splitlines():
        p = l.rstrip(":").rsplit(":", 1)
        if len(p) == 2 and p[1].isdigit() and (n := plain(p[0])) in want:
            byname.setdefault(n, set()).add(int(p[1]))
    return tick, byname


def lookup(sym, name, first, dead, book, upto):
    """The SEC's filings and numbers of the company behind a ticker first traded on ordinal day `first`; None if no filer fits."""
    tick, byname = book
    ids = ([tick[sym]] if sym in tick else []) + sorted(byname.get(plain(name), ()), reverse=True)[:8]
    best = (0,)
    for cik in dict.fromkeys(ids):
        got = filings(cik, first - 400)
        if got:
            e = evidence(got[2], first, tick.get(sym) == cik and (not dead or plain(got[1]) == plain(name)))
            best = max(best, (e, cik, got), key=lambda x: x[0])
    if best[0] < 2:
        return None
    e, cik, (sic, _, rows) = best
    return {"cik": cik, "sic": sic, "sure": e, "forms": rows, "facts": facts(cik, first, upto)}


def fetch():
    import research_daily as R
    t0 = time.time()
    P = R.panel(R.load())
    ever = np.flatnonzero(P["hold"].any(0))
    syms, first, dead, names = ([str(P["syms"][j]) for j in ever], [int(P["first"][j]) for j in ever], [bool(P["dead"][j]) for j in ever], [str(P["name"][j]) for j in ever])
    book = tick, byname = directory(names)
    print(f"{len(syms)} companies ever ranked, {sum(dead)} delisted | names known to the SEC {sum(plain(n) in byname for n in names)}, tickers {sum(s in tick for s in syms)} | {time.time()-t0:.0f}s", flush=True)

    def one(k):
        return syms[k], lookup(syms[k], names[k], first[k], dead[k], book, first[k] + 1096 + 40)
    out = {}
    with ThreadPoolExecutor(6) as ex:
        for n, (s, v) in enumerate(ex.map(one, range(len(syms))), 1):
            if v:
                out[s] = v
            if n % 200 == 0:
                print(f"{n}/{len(syms)} | {time.time()-t0:.0f}s", flush=True)
    with gzip.open(FILE, "wt") as f:
        json.dump(out, f, separators=(",", ":"))
    miss = [s for s in syms if s not in out]
    print(f"matched {len(out)} of {len(syms)}: listed {sum(s in out for s, d in zip(syms, dead) if not d)}/{len(dead)-sum(dead)}, delisted {sum(s in out for s, d in zip(syms, dead) if d)}/{sum(dead)} | "
          f"with accounts {sum(bool(v['facts']['assets']) for v in out.values())} | sure {sum(v['sure'] >= 3 for v in out.values())} | missing: {' '.join(miss[:60])} | "
          f"{os.path.getsize(FILE)/1e6:.1f} MB | {time.time()-t0:.0f}s", flush=True)


# ---------------------------------------------------------------- the numbers as they were known on a day
def known(rows, t, unit):
    """{(start, end): value} of the concept with the newest period, as filed up to day t (the latest filing wins)."""
    by = {}
    for a, b, v, filed, n, u in rows:
        if filed <= t and u == unit:
            by.setdefault(n, {}).setdefault((a, b), []).append((filed, v))
    if not by:
        return {}
    n = max(by, key=lambda n: (max(b for _, b in by[n]), -n))
    return {k: max(v)[1] for k, v in by[n].items()}


def ending(p):
    """Periods that end with the newest one, longest first: [(start, end, days, value)]; up to one year."""
    if not p:
        return []
    e = max(b for _, b in p)
    return sorted(((a, b, b - a + 1, v) for (a, b), v in p.items() if e - b <= 6 and 80 <= b - a + 1 <= 376), key=lambda x: -x[2])


def match(p, a, b, slack=10):
    return next((v for (x, y), v in p.items() if abs(x - a) <= slack and abs(y - b) <= slack), None)


def year(p):
    """The last twelve months: a full year as reported; the year before plus this year's part minus last year's same part; or this year's part scaled up."""
    q = ending(p)
    if not q:
        return None
    a, b, d, v = q[0]
    if d >= 340:
        return v
    full = next((w for (x, y), w in p.items() if abs(y - (a - 1)) <= 10 and 340 <= y - x + 1 <= 376), None)
    before = match(p, a - 365, b - 365)
    return v + full - before if full is not None and before is not None else v * 365 / d


def snapshot(F, t):
    """The accounting parts as known on day t, and the day up to which they count."""
    units = [r[5] for r in F["assets"] if r[3] <= t]
    if not units:
        return {}, 0
    unit = max(sorted(set(units)), key=units.count)
    A = known(F["assets"], t, unit)
    end = max(b for _, b in A)
    assets = next(v for (_, b), v in A.items() if b == end)
    if not assets or assets <= 0 or t - end > OLD:
        return {}, 0
    P = {k: known(F[k], t, unit) for k in ("sales", "income", "gross", "cost", "cash")}
    P = {k: p if p and end - max(b for _, b in p) <= 100 else {} for k, p in P.items()}          # an item last reported long before the balance sheet is dropped
    out = {}
    for k, name in (("income", "roa"), ("gross", "gpa"), ("cash", "cash")):
        v = year(P[k])
        if v is not None:
            out[name] = v / assets
    if "gpa" not in out and P["sales"] and P["cost"]:
        s, c = year(P["sales"]), year(P["cost"])
        if s is not None and c is not None:
            out["gpa"] = (s - c) / assets
    for a, b, d, v in ending(P["sales"]):
        before = match(P["sales"], a - 365, b - 365)
        if before and before > 0:
            out["growth"] = min(v / before - 1, 10.0)
            break
    for a, b, d, v in reversed(ending(P["income"])):
        before = match(P["income"], a - 365, b - 365)
        if before is not None:
            out["turn"] = (v - before) * 365 / d / assets
            break
    return out, end + OLD


def raw_parts(P, D):
    """{part: sessions x stocks}, NaN where a company has no such number. Row i holds what was public on the evening of session i."""
    days, C, spy = P["days"], P["C"], P["bench"]["SPY"][1]
    out, rs = {k: np.full(C.shape, np.nan) for k in PARTS}, spy[1:] / spy[:-1]
    for j, s in enumerate(P["syms"].tolist()):
        d = D.get(s)
        if not d:
            continue
        F, first = d["facts"], int(P["first"][j])
        at = sorted({r[3] for rows in F.values() for r in rows})
        for t, nxt in zip(at, at[1:] + [10**7]):
            a, b = np.searchsorted(days, t), np.searchsorted(days, nxt)
            if a < b:
                v, until = snapshot(F, t)
                b = min(b, np.searchsorted(days, until))
                for k, x in v.items():
                    out[k][a:b, j] = x
        out["noissue"][:, j] = 1.0
        for form, filed, acc, items in d["forms"]:
            t = num(filed)
            if form in SOLD and t > first + 45:
                out["noissue"][np.searchsorted(days, t):np.searchsorted(days, t + 183), j] = 0.0
            elif form == "8-K":
                w = datetime.fromisoformat(acc.replace("Z", "+00:00")).astimezone(ET)
                k = int(np.searchsorted(days, w.date().toordinal() + (w.hour >= 16)))
                if 1 <= k < len(days) - 1 and C[k - 1, j] > 0 and C[k + 1, j] > 0:
                    out["ear"][k + 1:k + 64, j] = C[k + 1, j] / C[k - 1, j] - rs[k - 1] * rs[k]
    return out


def quality(parts, ok, least=3):
    """Mean percentile (0-100) of the parts a company has."""
    import research_daily as R
    pct = np.stack([R.pct_rank(np.where(ok, x, np.nan)) for x in parts.values()])
    n = np.isfinite(pct).sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n >= least, np.nansum(pct, 0) / n, np.nan)


def strong(Q, ok):
    """False for the worst third by quality; a company without enough numbers stays."""
    import research_daily as R
    return np.where(np.isfinite(Q), R.pct_rank(np.where(ok, Q, np.nan)) >= 100 / 3, True)


def capped(rank, group, n, most):
    """The same list, but its first n places hold at most `most` stocks of one group; who is passed over follows right behind them."""
    out = rank.copy()
    for i, row in enumerate(rank):
        count, top, rest = {}, [], []
        for j in row[row >= 0]:
            g = group[j]
            if len(top) < n and (not g or count.get(g, 0) < most):
                top.append(j)
                count[g] = count.get(g, 0) + 1
            else:
                rest.append(j)
        out[i, :len(top) + len(rest)] = top + rest
    return out


# ---------------------------------------------------------------- study
G = {}
SIZES = ((10, 30), (20, 60))


def _draw(out):
    import research_daily as R
    from research_allhistory import met
    return {k: met(R.book(G["P"], q, n=k[1], keep=3 * k[1], drop=out)[G["lo"]])["sharpe"] for k, q in G["rk"].items()}


def study():
    import research_daily as R
    import retrain as T
    from research_allhistory import met
    from research_window import by_month, se
    t0 = time.time()
    M = T.Small()
    P, ok, dts, days = M.P, M.ok, M.dts, M.days
    D = json.load(gzip.open(FILE, "rt"))
    parts = raw_parts(P, D)
    Q = quality(parts, ok)
    lo, syms = days >= R.IS0, P["syms"].tolist()
    print(f"{len(D)} companies with SEC data, {ok.shape[1]} columns, {dts[0]} - {dts[-1]} | {time.time()-t0:.0f}s", flush=True)
    yr = np.array([d.year for d in dts])
    cover = lambda x: " ".join(f"{y} {np.isfinite(x)[(yr == y)[:, None] & ok].mean():.0%}" for y in range(2019, 2027))
    for k, x in {**parts, "quality": Q}.items():
        print(f"COVER {k:8s} {cover(x)} | delisted later {np.isfinite(x)[ok & lo[:, None] & P['dead'][None, :]].mean():.0%}, still listed {np.isfinite(x)[ok & lo[:, None] & ~P['dead'][None, :]].mean():.0%}")

    def with_kpis(extra):
        """The monthly training with more KPIs: the same recipe on more columns."""
        N = copy.copy(M)
        N.keys = tuple(M.keys) + tuple(extra)
        new = [np.where(ok, np.where(np.isfinite(p := R.pct_rank(np.where(ok, x, np.nan))), p, 50.0), np.nan) / 100 - 0.5 for x in extra.values()]
        N.X = np.concatenate([M.X, np.stack(new, axis=2)], axis=2)
        N.ics = np.concatenate([M.ics, np.array([[M.corr(z[i], i) for z in new] for i in range(len(days))])], axis=1)
        return N
    one, all7 = with_kpis({"quality": Q}), with_kpis(parts)
    label = np.array([f"{d:%Y-%m}" for d in dts])

    def monthly(daily):
        return by_month(daily, label, "2019-01")
    periods = [(date(2019, 1, 2), date(2021, 12, 31)), (date(2022, 1, 1), date(2023, 12, 31)), (date(2024, 1, 1), dts[-1])]
    for N, ks in ((one, ["quality"]), (all7, PARTS), (M, M.keys)):
        for k in ks:
            v = N.ics[:, N.keys.index(k)]
            m = monthly(v)
            x = np.array(list(m.values()))
            part = [np.nanmean(v[[a <= d <= b for d in dts]]) for a, b in periods]
            print(f"IC {k:8s} {x.mean():+.4f} (t {x.mean()/se(x):+.1f}) | " + " ".join(f"{p:+.3f}" for p in part))
    live = M.walk()
    centre = lambda s: s / np.nanstd(s, axis=1, keepdims=True)
    q0 = np.where(ok, np.where(np.isfinite(Q), Q, 50.0), np.nan)
    S = {"live": live, "MAIN": one.walk(), "parts": all7.walk(), "half": centre(live - np.nanmean(live, axis=1, keepdims=True)) + centre(q0 - np.nanmean(q0, axis=1, keepdims=True)),
         "filter": np.where(strong(Q, ok), live, np.nan)}
    sic = np.array([(D.get(s) or {}).get("sic", "")[:2] for s in syms])
    IC = {k: monthly(np.array([M.corr(s[i], i) for i in range(len(days))])) for k, s in S.items()}
    rk = {}
    for k, s in S.items():
        base = R.picks(s, ok & np.isfinite(s), 180)
        for n, _ in SIZES:
            rk[k, n] = base
            if k in ("live", "MAIN"):
                rk[k + " cap", n] = capped(base, sic, n, 3 * n // 10)
    G.update(P=P, lo=lo, rk=rk)
    print(f"rankings ready | {time.time()-t0:.0f}s", flush=True)
    rng = np.random.default_rng(0)
    outs = [np.flatnonzero(rng.random(ok.shape[1]) < 0.2).tolist() for _ in range(40)]
    with get_context("fork").Pool(4) as pool:
        draws = pool.map(_draw, outs, chunksize=2)
    ms, base, res = sorted(IC["live"]), ("live", 10), {}
    dl = [d for d, z in zip(dts, lo) if z]
    for key, q in rk.items():
        k, n = key
        log = []
        r = R.book(P, q, n=n, keep=3 * n, log=log)[lo]
        pr = [met(r[np.array([a <= d <= b for d in dl])]) for a, b in periods]
        x = np.array([d[key] for d in draws])
        res[key] = {"p": pr, "draws": x, "all": met(r)}
        gain = {}
        for _, j, g in log:
            gain[j] = gain.get(j, 0.0) + g
        best = sorted(gain, key=lambda j: -gain[j])[:3]
        w = met(R.book(P, q, n=n, keep=3 * n, drop=best)[lo])
        s = k.split()[0]
        d = np.array([IC[s][m] - IC["live"][m] for m in ms])
        ic = f"IC {np.mean(list(IC[s].values())):+.4f}" + (f" ({d.mean():+.4f} +- {se(d):.4f})" if s != "live" else "")
        a = res[key]["all"]
        print(f"BOOK {k:9s} {n:2d} | {ic} | " + " | ".join(f"{m['total']*100:+6.0f}% S {m['sharpe']:+.2f} DD {m['dd']*100:.0f}%" for m in pr) + f" | all {a['total']*100:+.0f}% S {a['sharpe']:+.2f} DD {a['dd']*100:.0f}%"
              f" | draws S {np.median(x):+.2f}, above live-10 {np.mean(x > np.array([z[base] for z in draws])):.0%} | without {'/'.join(syms[j] for j in best)} {w['total']*100:+.0f}% | {len(log)} trades", flush=True)
    spy = P["bench"]["SPY"][1]
    r = np.r_[0.0, spy[1:] / spy[:-1] - 1][lo]
    print("BENCH SPY | " + " | ".join(f"{(m := met(r[np.array([a <= d <= b for d in dl])]))['total']*100:+6.0f}% S {m['sharpe']:+.2f} DD {m['dd']*100:.0f}%" for a, b in periods) + f" | all {met(r)['total']*100:+.0f}% S {met(r)['sharpe']:+.2f}")
    d = np.array([IC["MAIN"][m] - IC["live"][m] for m in ms])
    ahead = float(np.mean(res["MAIN", 10]["draws"] > res["live", 10]["draws"]))
    one_ok = d.mean() >= 2 * se(d) and d.mean() > 0 and ahead >= 0.75
    print(f"DECISION 1: ranking correlation {d.mean():+.4f} +- {se(d):.4f}, book ahead in {ahead:.0%} of the draws -> {'MAIN' if one_ok else 'live ranking stays'}")
    k = "MAIN" if one_ok else "live"
    a, b = res[k, 10], res[k, 20]
    ahead, calmer = float(np.mean(b["draws"] > a["draws"])), sum(y["dd"] > x["dd"] for x, y in zip(a["p"], b["p"]))
    print(f"DECISION 2: 20 stocks ahead in {ahead:.0%} of the draws, smaller drop in {calmer} of 3 periods -> {'20 stocks' if ahead >= 0.75 and calmer >= 2 else '10 stocks stay'}")
    w = one.train(len(days) - 1)
    print("weights now: " + " ".join(f"{k} {x*3/w.max():.2f}" for k, x in zip(one.keys, w) if x > 0))
    price = P["C"][-1]
    for k in ("live", "MAIN"):
        t = rk[k, 20][-1][:20]
        full = {n: 1 - np.mean([(10_000 / n % price[j]) / (10_000 / n) if price[j] <= 10_000 / n else 1.0 for j in t[:n]]) for n in (10, 20)}
        print(f"TODAY {k:5s} {' '.join(f'{syms[j]}:{Q[-1, j]:.0f}' for j in t)} | share of the money that whole shares can use: 10 stocks {full[10]:.0%}, 20 stocks {full[20]:.0%}")
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    fetch() if "--fetch" in sys.argv else study()
