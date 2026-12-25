"""SPY option strategies: model-priced backtest (research.py --options) and the strategy specs the options bot trades.

Pricing model (no free source has years of historical option quotes):
  * Black-Scholes on SPY with r = 4%, dividend yield 1.3%.
  * At-the-money implied vol = 0.95 x VIX (VIX is 30-day S&P implied variance, a little above ATM vol).
  * Skew: IV(K) = ATM x (1 - 0.35 m + 0.05 m^2), m = ln(K / F) / (ATM sqrt(T)) — about 1.26x ATM at a 25-delta put,
    1.5x at 10-delta, ~0.8x at a 25-delta call (typical S&P skew).
  * Costs per leg per fill: half the bid-ask spread = max($0.01, 1.5% of the option price), + $0.02 regulatory fees
    per contract; shares (covered strategies) 3 bps. Fills at the day's close; expiry at intrinsic value.
  * No interest on idle cash (the paper account earns none) — the Cboe PUT index includes T-bill interest.
Positions are marked to model every day (equity curve, profit targets, stops).

Strategies (declared before the run; strike by target delta, expiry = the Friday nearest the target days):
  csp / cc        cash-secured put / covered call (fully collateralised: Cboe PUT / BXM style)
  bps / bcs       bull put / bear call credit spread (width = % of SPY)
  ic / strangle   iron condor / short strangle (short both sides)
  straddle        long ATM straddle (buying volatility, the contrast)
  pput            protective put (SPY + long OTM put)
Management: hold to expiry, or tastylive-style close at 50% of max profit / 21 days left / loss of 2x the credit.
"""
from __future__ import annotations

import json
import math
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

R, Q = 0.04, 0.013
ATM_MULT, SKEW_A, SKEW_B = 0.95, 0.35, 0.05     # ATM vol = ATM_MULT x VIX; skew 1 - A m + B m^2 (calibrate())
SPLIT = {"is": ("2016-01-04", "2023-12-29"), "oos": ("2024-01-02", date.today().isoformat())}


# ---------------------------------------------------------------- pricing
def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def iv_at(k, s, t, atm):
    f = s * math.exp((R - Q) * t)
    m = math.log(k / f) / (atm * math.sqrt(max(t, 1e-6)))
    return max(0.03, atm * (1 - SKEW_A * m + SKEW_B * m * m))


def bs(kind, s, k, t, vol):
    """Black-Scholes price and delta of one option (per share)."""
    if t <= 1e-6:
        intrinsic = max(0.0, s - k) if kind == "call" else max(0.0, k - s)
        return intrinsic, (1.0 if s > k else 0.0) if kind == "call" else (-1.0 if s < k else 0.0)
    sq = vol * math.sqrt(t)
    d1 = (math.log(s / k) + (R - Q + 0.5 * vol * vol) * t) / sq
    d2 = d1 - sq
    if kind == "call":
        return (s * math.exp(-Q * t) * _ncdf(d1) - k * math.exp(-R * t) * _ncdf(d2)), math.exp(-Q * t) * _ncdf(d1)
    return (k * math.exp(-R * t) * _ncdf(-d2) - s * math.exp(-Q * t) * _ncdf(-d1)), -math.exp(-Q * t) * _ncdf(-d1)


def price(kind, s, k, t, atm):
    return bs(kind, s, k, t, iv_at(k, s, t, atm))[0]


def strike_for_delta(kind, s, t, atm, target):
    """$1-grid strike whose |delta| is closest to `target` (0.5 = at the money). Looks at most 1 / sqrt(SKEW_B) = 4.5 typical moves
    out of the money: beyond that the skew formula makes |delta| rise again, and a search would end at a nonsense strike."""
    dl = lambda k: abs(bs(kind, s, k, t, iv_at(k, s, t, atm))[1])
    far = s * math.exp((R - Q) * t + (-1 if kind == "put" else 1) * atm * math.sqrt(t / SKEW_B))
    lo, hi = int(s * 0.6), int(s * 1.4)            # |delta| rises with the strike for puts, falls for calls
    lo, hi = (max(lo, math.ceil(far)), hi) if kind == "put" else (lo, min(hi, math.floor(far)))
    while hi - lo > 1:
        mid_ = (lo + hi) // 2
        if (dl(mid_) < target) == (kind == "put"):
            lo = mid_
        else:
            hi = mid_
    return float(min((lo, hi), key=lambda k: abs(dl(k) - target)))


def half_spread(px):
    return max(0.01, 0.015 * px)


FEE = 0.02   # per contract per fill (regulatory)


# ---------------------------------------------------------------- strategy specs
@dataclass
class Spec:
    key: str
    name: str
    legs: list                    # [(kind, side(+1 long/-1 short), delta target or "atm", wing % of S or 0)]
    dte: int = 30
    manage: bool = False          # 50% profit / 21 days left / 2x credit stop
    shares: int = 0               # +1: hold 100 shares per contract (covered call / protective put)
    sizing: str = "risk"          # "cash" (fully collateralised), "notional", "risk" (max-loss budget)
    risk_pct: float = 0.20        # share of equity at maximum loss per position (sizing="risk")
    extra: dict = field(default_factory=dict)


SPECS = {
    "csp_atm_30": Spec("csp_atm_30", "Cash-secured put, ATM, 30 days, to expiry (PUT index style)",
                       [("put", -1, 0.50, 0)], 30, False, 0, "cash"),
    "csp_30d_45m": Spec("csp_30d_45m", "Cash-secured put, 30-delta, 45 days, managed",
                        [("put", -1, 0.30, 0)], 45, True, 0, "cash"),
    "cc_atm_30": Spec("cc_atm_30", "Covered call, ATM, 30 days, to expiry (BXM style)",
                      [("call", -1, 0.50, 0)], 30, False, 1, "cash"),
    "cc_30d_45m": Spec("cc_30d_45m", "Covered call, 30-delta, 45 days, managed",
                       [("call", -1, 0.30, 0)], 45, True, 1, "cash"),
    "bps_30d_45m": Spec("bps_30d_45m", "Bull put spread, 30-delta short, 3% wide, 45 days, managed",
                        [("put", -1, 0.30, 0), ("put", 1, None, 0.03)], 45, True),
    "bps_20d_30": Spec("bps_20d_30", "Bull put spread, 20-delta short, 3% wide, 30 days, to expiry",
                       [("put", -1, 0.20, 0), ("put", 1, None, 0.03)], 30, False),
    "bps_20d_7": Spec("bps_20d_7", "Weekly bull put spread, 20-delta, 2% wide, 7 days, to expiry",
                      [("put", -1, 0.20, 0), ("put", 1, None, 0.02)], 7, False, risk_pct=0.10),
    "bcs_20d_30": Spec("bcs_20d_30", "Bear call spread, 20-delta short, 3% wide, 30 days, to expiry",
                       [("call", -1, 0.20, 0), ("call", 1, None, 0.03)], 30, False),
    "ic_16d_45m": Spec("ic_16d_45m", "Iron condor, 16-delta shorts, 3% wings, 45 days, managed",
                       [("put", -1, 0.16, 0), ("put", 1, None, 0.03), ("call", -1, 0.16, 0), ("call", 1, None, 0.03)],
                       45, True),
    "ic_10d_30": Spec("ic_10d_30", "Iron condor, 10-delta shorts, 2% wings, 30 days, to expiry",
                      [("put", -1, 0.10, 0), ("put", 1, None, 0.02), ("call", -1, 0.10, 0), ("call", 1, None, 0.02)],
                      30, False),
    "strangle_16d_45m": Spec("strangle_16d_45m", "Short strangle, 16-delta, 45 days, managed (undefined risk)",
                             [("put", -1, 0.16, 0), ("call", -1, 0.16, 0)], 45, True, 0, "notional"),
    "straddle_30": Spec("straddle_30", "Long straddle, ATM, 30 days, out at 21 days left (buying vol)",
                        [("put", 1, 0.50, 0), ("call", 1, 0.50, 0)], 30, False, 0, "risk", 0.10, {"exit_dte": 21}),
    "pput_5_30": Spec("pput_5_30", "Protective put: SPY + 10-delta put, 30 days",
                      [("put", 1, 0.10, 0)], 30, False, 1, "cash"),
}


# ---------------------------------------------------------------- data
def yahoo_daily(symbol, start: date, end: date):
    p1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
    p2 = int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 86400
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol.replace('^', '%5E')}"
           f"?period1={p1}&period2={p2}&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        j = json.load(r)["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    out = {}
    for t, c in zip(j["timestamp"], q["close"]):
        if c is not None:
            out[datetime.fromtimestamp(t, timezone.utc).date()] = float(c)
    return out


def cboe_vix():
    """{date: VIX close} from Cboe's public history file (falls back to Yahoo in load())."""
    import csv
    import io
    req = urllib.request.Request("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        rows = csv.DictReader(io.StringIO(r.read().decode()))
        return {datetime.strptime(x["DATE"], "%m/%d/%Y").date(): float(x["CLOSE"]) for x in rows}


def load(start: date, end: date, spy: dict | None = None):
    """(sorted dates, {date: SPY close}, {date: VIX close}) — SPY from Alpaca if given, else Yahoo."""
    try:
        vix = cboe_vix()
    except Exception as e:
        print("cboe vix failed, using Yahoo:", e)
        vix = yahoo_daily("^VIX", start, end)
    spy = spy or yahoo_daily("SPY", start, end)
    days = sorted(d for d in spy if d in vix and start <= d <= end)
    return days, spy, vix


# ---------------------------------------------------------------- backtest
AHEAD: list[date] = []                                   # the exchange's sessions after the last day with prices (research_options.load_data)


def expiry_for(d: date, dte: int, days: list[date]) -> date:
    """The Friday nearest d + dte calendar days (moved to the prior session if that Friday is a holiday, past or coming)."""
    target = d + timedelta(days=dte)
    fri = target + timedelta(days=(4 - target.weekday()) % 7)
    if (fri - target).days > 3:
        fri -= timedelta(days=7)
    if fri <= d:
        fri += timedelta(days=7)
    known = [x for x in (*days, *AHEAD) if x <= fri]
    return known[-1] if known and known[-1] > d and (fri - known[-1]).days < 4 else fri


def open_legs(spec: Spec, s, t, atm):
    legs = []
    shorts = {}
    for kind, side, delta, wing in spec.legs:
        if delta is not None:
            k = strike_for_delta(kind, s, t, atm, delta)
            if side < 0:
                shorts[kind] = k
        else:                                            # wing: beyond the short strike of the same type
            base = shorts[kind]
            k = round(base - wing * s) if kind == "put" else round(base + wing * s)
        legs.append({"kind": kind, "side": side, "k": float(k)})
    return legs


def value(legs, s, t, atm):
    """Net value per 1 structure (per share, long positive)."""
    return sum(l["side"] * price(l["kind"], s, l["k"], t, atm) for l in legs)


def fill_cost(legs, s, t, atm):
    return sum(half_spread(price(l["kind"], s, l["k"], t, atm)) for l in legs) * 100 + FEE * len(legs)


def max_loss(legs, credit):
    """Per-share maximum loss of a defined-risk structure (credit > 0 for net credit)."""
    puts = sorted((l for l in legs if l["kind"] == "put"), key=lambda l: l["k"])
    calls = sorted((l for l in legs if l["kind"] == "call"), key=lambda l: l["k"])
    width = 0.0
    if len(puts) == 2:
        width = max(width, puts[1]["k"] - puts[0]["k"])
    if len(calls) == 2:
        width = max(width, calls[1]["k"] - calls[0]["k"])
    if all(l["side"] > 0 for l in legs):
        return -credit                                  # long premium: the debit
    return max(width - credit, 0.01)


class ModelPricer:
    """Prices legs with the Black-Scholes/VIX model (the default)."""
    name = "model"

    def open(self, spec, d, s, t, atm, exp):
        return open_legs(spec, s, t, atm)

    def value(self, legs, d, s, t, atm):
        return value(legs, s, t, atm)

    def cost(self, legs, d, s, t, atm):
        return fill_cost(legs, s, t, atm)


def intrinsic(legs, s):
    return sum(l["side"] * (max(0.0, s - l["k"]) if l["kind"] == "call" else max(0.0, l["k"] - s)) for l in legs)


def _filters(days, spy, vix):
    """{date: (SPY > its 200-day average, VIX >= its 252-day median)} using data up to that close only."""
    out, closes, vs = {}, [], []
    for d in days:
        closes.append(spy[d])
        vs.append(vix[d])
        sma = sum(closes[-200:]) / 200 if len(closes) >= 200 else None
        med = sorted(vs[-252:])[len(vs[-252:]) // 2] if len(vs) >= 60 else None
        out[d] = (None if sma is None else spy[d] > sma, None if med is None else vix[d] >= med)
    return out


def simulate(spec: Spec, days, spy, vix, span, capital=100_000.0, pricer=None):
    """Daily simulation of one strategy over `span` (start, end) -> engine-style result (trades, curve, costs).
    `pricer`: ModelPricer (default) or a real-quote pricer (options_real.RealPricer). Expiry settles at intrinsic
    value. spec.extra["filter"]: "trend" (open only while SPY > 200-day average), "vix" (only while VIX >= its
    1-year median) or "both"."""
    pr = pricer or ModelPricer()
    flt = spec.extra.get("filter")
    gate = _filters(days, spy, vix) if flt else {}
    cash, pos, trades, curve = capital, None, [], []
    tot = {"impact": 0.0, "fees": 0.0}
    span_days = [d for d in days if span[0] <= d <= span[1]]

    def close(d, s, t, atm, why):
        nonlocal cash, pos
        n = pos["n"]
        v = intrinsic(pos["legs"], s) if why == "expiry" else pr.value(pos["legs"], d, s, t, atm)
        cost = 0.0 if why == "expiry" else pr.cost(pos["legs"], d, s, t, atm) * n
        if spec.shares:
            cost += pos["shares"] * s * 3e-4
        cash += v * 100 * n - cost + pos["shares"] * s
        tot["impact"] += cost
        gross = (v - pos["v0"]) * 100 * n + ((s - pos["s0"]) * pos["shares"] if spec.shares else 0)
        trades.append({"sym": spec.key, "side": "short" if pos["v0"] < 0 else "long", "t0": pos["d0"].isoformat(),
                       "t1": d.isoformat(), "entry": pos["v0"], "exit": v, "qty": n, "gross": gross,
                       "pnl": gross - pos["cost0"] - cost, "cost": pos["cost0"] + cost, "r": None,
                       "reason": why, "strikes": [l["k"] for l in pos["legs"]]})
        pos = None

    for i, d in enumerate(span_days):
        s, atm = spy[d], ATM_MULT * vix[d] / 100
        if pos:                                          # ---- manage / expire
            t = max(0.0, (pos["exp"] - d).days / 365)
            why = None
            if d >= pos["exp"]:
                why = "expiry"
            else:
                v = pr.value(pos["legs"], d, s, t, atm)
                pnl_ps = v - pos["v0"]
                credit = -pos["v0"]
                if spec.manage and credit > 0:
                    if pnl_ps >= 0.5 * credit:
                        why = "50% profit"
                    elif (pos["exp"] - d).days <= 21:
                        why = "21 days left"
                    elif pnl_ps <= -2 * credit:
                        why = "2x loss"
                elif spec.extra.get("exit_dte") and (pos["exp"] - d).days <= spec.extra["exit_dte"]:
                    why = "time"
            if why:
                close(d, s, t, atm, why)
        ok = True
        if flt and gate.get(d):
            up, rich = gate[d]
            ok = (up is not False if flt in ("trend", "both") else True) and (rich is not False if flt in ("vix", "both") else True)
        if not pos and ok and i < len(span_days) - 1:    # ---- open a new position at the close
            exp = expiry_for(d, spec.dte, days)
            t = (exp - d).days / 365
            legs = pr.open(spec, d, s, t, atm, exp)
            if legs:
                v0 = pr.value(legs, d, s, t, atm)
                eq = cash
                if spec.sizing == "cash":
                    per = (max(l["k"] for l in legs) if not spec.shares else s) * 100
                    n = int(eq // per)
                elif spec.sizing == "notional":
                    n = int(eq // (s * 100))
                else:
                    n = int(eq * spec.risk_pct // (max_loss(legs, -v0) * 100))
                if n > 0:
                    cost = pr.cost(legs, d, s, t, atm) * n
                    shares = 100 * n if spec.shares else 0
                    if shares:
                        cost += shares * s * 3e-4
                    cash -= v0 * 100 * n + cost + shares * s
                    tot["impact"] += cost
                    pos = {"legs": legs, "exp": exp, "n": n, "v0": v0, "d0": d, "s0": s, "cost0": cost, "shares": shares}
        eqv = cash                                       # ---- mark
        if pos:
            t = max(0.0, (pos["exp"] - d).days / 365)
            eqv += pr.value(pos["legs"], d, s, t, atm) * 100 * pos["n"] + pos["shares"] * s
        curve.append((d.isoformat(), eqv))
    if pos and span_days:                                 # close at the end of the test
        d = span_days[-1]
        s, atm = spy[d], ATM_MULT * vix[d] / 100
        close(d, s, max(0.0, (pos["exp"] - d).days / 365), atm, "end of test")
        curve[-1] = (d.isoformat(), cash)
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot}


# ---- research v2: filtered variants of the premium sellers (declared before the run)
FILTERS = {"trend": "only while SPY > 200-day average", "vix": "only while VIX >= its 1-year median",
           "both": "trend + VIX filters"}
_SELLERS = ("csp_atm_30", "csp_30d_45m", "cc_atm_30", "cc_30d_45m", "bps_30d_45m", "bps_20d_30", "bps_20d_7",
            "bcs_20d_30", "ic_16d_45m", "ic_10d_30", "strangle_16d_45m")
for _k in _SELLERS:
    for _f, _label in FILTERS.items():
        if _k.startswith("bcs") and _f != "vix":
            continue
        _b = SPECS[_k]
        SPECS[f"{_k}+{_f}"] = Spec(f"{_k}+{_f}", f"{_b.name}, {_label}", _b.legs, _b.dte, _b.manage, _b.shares, _b.sizing,
                                   _b.risk_pct, {**_b.extra, "filter": _f})


def calibrate(quotes, s, vix_now):
    """Fit ATM_MULT and SKEW_A to real out-of-the-money quotes [(kind, k, t_years, mid)]: grid search minimising the
    median |log(model / market)|. Returns (atm_mult, skew_a, error) and sets the module parameters."""
    global ATM_MULT, SKEW_A
    best = None
    for am in [x / 100 for x in range(60, 101, 2)]:
        for sa in [x / 100 for x in range(0, 61, 5)]:
            ATM_MULT, SKEW_A = am, sa
            errs = sorted(abs(math.log(max(price(kind, s, k, t, am * vix_now / 100), 1e-4) / mid)) for kind, k, t, mid in quotes)
            e = errs[len(errs) // 2]
            if best is None or e < best[2]:
                best = (am, sa, e)
    ATM_MULT, SKEW_A = best[0], best[1]
    return best


def spy_hold(days, spy, span, capital=100_000.0):
    ds = [d for d in days if span[0] <= d <= span[1]]
    n = capital / spy[ds[0]]
    return {"trades": [{"sym": "SPY", "side": "long", "t0": ds[0].isoformat(), "t1": ds[-1].isoformat(), "entry": spy[ds[0]],
                        "exit": spy[ds[-1]], "qty": n, "gross": n * (spy[ds[-1]] - spy[ds[0]]),
                        "pnl": n * (spy[ds[-1]] - spy[ds[0]]), "cost": 0.0, "r": None, "reason": "hold"}],
            "curve": [(d.isoformat(), n * spy[d]) for d in ds], "capital": capital, "costs": {"impact": 0.0, "fees": 0.0}}
