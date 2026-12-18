"""Short-term trading methods shared by the live paper trader and the backtester.

All methods are long-only, trade regular-session 5-minute bars, decide on COMPLETED bars only and are filled at
the next bar's open. Stops/targets are checked against each bar's high/low (stop assumed first when a bar
touches both). Every fill pays the full cost model below.

Methods
  v3   VWAP trend pullback — SPY & stock above VWAP, EMA9 > EMA21, pullback to EMA21/VWAP, bullish resumption
       bar, RSI(14) 45–70, volume ≥ avg. Stop under the pullback (0.75–1.5 ATR), target 2R, 60-min time stop.
  orb  Opening-range breakout — first 30 minutes define the range; first close above the range high
       10:00–12:00 with volume ≥ 1.2× avg, above VWAP, SPY above VWAP. Stop at range midpoint (0.5–1.5 ATR),
       target 2R, 120-min time stop.
  mr   RSI(2) mean reversion in an uptrend — close above EMA50 and the prior close, RSI(2) < 10. Stop 1.5 ATR,
       target 1.5 ATR, exit early when the close recovers above EMA5, 45-min time stop.
  v2   Legacy AI_trading_bot_2 rules (lower Bollinger band + RSI(5) < 25 + volume + 3-bar momentum; −0.3% stop,
       +0.2% target, 20% of cash per trade, no time stop, no end-of-day exit) — evaluated on 5-minute bars.

Shared risk: 0.5% of equity at risk per trade (v2: 20% of cash), ≤20% of equity per position, ≤4 positions,
≤2 entries per symbol per day, 30-min cooldown after a stop, no new entries after −2% on the day,
flat by 15:50 ET (except v2).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SESSION_OPEN, SESSION_CLOSE = dtime(9, 30), dtime(16, 0)


# ================================================================ costs
@dataclass
class Costs:
    """Per-fill trading costs. Alpaca charges no commission on US stocks; regulators charge sellers."""
    slippage_bps: float = 2.0          # market/stop orders: adverse move vs. the reference price
    half_spread_bps: float = 1.0       # crossing half the bid-ask spread on market/stop orders
    commission_per_share: float = 0.0  # Alpaca: $0
    sec_fee_per_million: float = 27.80  # SEC Section 31 fee on sell notional (rate changes yearly)
    taf_per_share: float = 0.000166    # FINRA Trading Activity Fee on shares sold
    taf_max: float = 8.30              # TAF cap per trade

    @property
    def impact(self) -> float:
        return (self.slippage_bps + self.half_spread_bps) / 1e4

    def buy_px(self, ref: float) -> float:
        return ref * (1 + self.impact)

    def sell_px(self, ref: float, limit: bool = False) -> float:
        return ref if limit else ref * (1 - self.impact)

    def fees(self, qty: float, px: float, sell: bool) -> float:
        f = qty * self.commission_per_share
        if sell:
            f += qty * px * self.sec_fee_per_million / 1e6 + min(qty * self.taf_per_share, self.taf_max)
        return f

    def describe(self) -> dict:
        return {"slippage_bps": self.slippage_bps, "half_spread_bps": self.half_spread_bps,
                "commission_per_share": self.commission_per_share, "sec_fee_per_million": self.sec_fee_per_million,
                "taf_per_share": self.taf_per_share, "taf_max": self.taf_max}


# ================================================================ bars & indicators
def to_bars(rows: list[dict], tf_min: int) -> list[dict]:
    """Alpaca bar dicts -> regular-session bars (ET), oldest first."""
    out = []
    for r in rows:
        dt = datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(ET)
        if dt.weekday() < 5 and SESSION_OPEN <= dt.time() < SESSION_CLOSE:
            out.append({"dt": dt, "end": dt + timedelta(minutes=tf_min), "day": dt.date(),
                        "o": float(r["o"]), "h": float(r["h"]), "l": float(r["l"]), "c": float(r["c"]),
                        "v": float(r.get("v") or 0)})
    return out


def ema(vals, n):
    k, e, out = 2 / (n + 1), None, []
    for v in vals:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def sma(vals, n):
    out, s = [], 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n:
            s -= vals[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def rsi(closes, n):
    out, ag, al = [None] * len(closes), 0.0, 0.0
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        g, l = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            ag, al = ag + g / n, al + l / n
            if i < n:
                continue
        else:
            ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(bars, n):
    out, a = [], None
    for i, b in enumerate(bars):
        tr = b["h"] - b["l"] if i == 0 else max(b["h"] - b["l"], abs(b["h"] - bars[i - 1]["c"]), abs(b["l"] - bars[i - 1]["c"]))
        a = tr if a is None else (a * (n - 1) + tr) / n
        out.append(a if i >= n - 1 else None)
    return out


OR_END = dtime(10, 0)


def add_indicators(bars: list[dict]) -> list[dict]:
    """Everything every method needs, computed once per symbol."""
    c, v = [b["c"] for b in bars], [b["v"] for b in bars]
    e5, e9, e21, e50 = ema(c, 5), ema(c, 9), ema(c, 21), ema(c, 50)
    r2, r5, r14, a14, vs, mid = rsi(c, 2), rsi(c, 5), rsi(c, 14), atr(bars, 14), sma(v, 20), sma(c, 20)
    day, pv, vv, prev_close, last_close, orh, orl = None, 0.0, 0.0, None, None, None, None
    for i, b in enumerate(bars):
        if b["day"] != day:
            day, pv, vv, prev_close, orh, orl = b["day"], 0.0, 0.0, last_close, None, None
        tp = (b["h"] + b["l"] + b["c"]) / 3
        pv, vv = pv + tp * b["v"], vv + b["v"]
        if b["end"].time() <= OR_END:          # opening range = bars that finish by 10:00
            orh = b["h"] if orh is None else max(orh, b["h"])
            orl = b["l"] if orl is None else min(orl, b["l"])
        sd = math.sqrt(sum((x - mid[i]) ** 2 for x in c[i - 19:i + 1]) / 20) if i >= 19 else None
        b.update(n=i, ema5=e5[i], ema9=e9[i], ema21=e21[i], ema50=e50[i], rsi2=r2[i], rsi5=r5[i], rsi=r14[i],
                 atr=a14[i], vsma=vs[i], vwap=pv / vv if vv else tp, prev_close=prev_close,
                 prev_c=c[i - 1] if i else None, mom3=c[i] - c[i - 3] if i >= 3 else None,
                 or_high=orh if b["end"].time() > OR_END else None, or_low=orl if b["end"].time() > OR_END else None,
                 bbl=mid[i] - 2 * sd if sd is not None else None, bbu=mid[i] + 2 * sd if sd is not None else None)
        last_close = b["c"]
    return bars


add_v3_indicators = add_indicators  # backwards-compatible name


def spy_ok_at(spy: list[dict] | None, end: datetime) -> bool | None:
    """SPY regime at a bar end time: last completed SPY bar of that day, close above its VWAP."""
    if not spy or spy[0]["end"] > end:
        return None
    lo, hi = 0, len(spy) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if spy[mid]["end"] <= end:
            lo = mid
        else:
            hi = mid - 1
    s = spy[lo]
    return None if s["day"] != end.date() else s["c"] > s["vwap"]


# ================================================================ methods
@dataclass
class Params:
    risk_pct: float = 0.005
    max_notional_pct: float = 0.20
    max_positions: int = 4
    entry_start: dtime = dtime(10, 0)
    entry_end: dtime = dtime(15, 0)
    flatten_at: dtime = dtime(15, 50)
    time_stop_min: int = 60
    rr: float = 2.0
    max_entries_per_day: int = 2
    cooldown_min: int = 30
    daily_loss_halt: float = -0.02
    warmup_bars: int = 60
    costs: Costs = field(default_factory=Costs)


V3Params = Params  # backwards-compatible name


class Method:
    key = name = ""
    short = ""
    flatten = True

    def __init__(self, spy=None, p: Params | None = None):
        self.spy, self.p = spy, p or self.default_params()

    def default_params(self):
        return Params()

    # --- to implement
    def check(self, b, spy_ok) -> tuple[bool, str]:
        raise NotImplementedError

    def levels(self, entry, b) -> tuple[float, float]:
        raise NotImplementedError

    # --- shared
    def common(self, b, spy_ok, start=None, end=None):
        p = self.p
        if b["n"] < p.warmup_bars or b["atr"] is None or b["vsma"] is None or b["rsi"] is None:
            return "warming up"
        t = b["end"].time()
        if not ((start or p.entry_start) <= t <= (end or p.entry_end)):
            return f"outside {(start or p.entry_start):%H:%M}–{(end or p.entry_end):%H:%M} entry window"
        atrp = b["atr"] / b["c"]
        if not (0.0008 <= atrp <= 0.015):
            return f"ATR {atrp*100:.2f}% out of range"
        return None

    def entry(self, b):
        return self.check(b, spy_ok_at(self.spy, b["end"]))[0]

    def size(self, equity, cash, entry, stop):
        p = self.p
        if entry <= stop:
            return 0
        return max(0, int(math.floor(min(equity * p.risk_pct / (entry - stop), equity * p.max_notional_pct / entry,
                                         cash / entry))))

    def exit_signal(self, b, pos):
        if self.p.time_stop_min and b["end"] - pos["t0"] >= timedelta(minutes=self.p.time_stop_min):
            return "time"
        if self.flatten and b["end"].time() >= self.p.flatten_at:
            return "eod"
        return None


class V3(Method):
    key, name, short = "v3", "v3 · VWAP trend pullback", "VWAP pullback"

    def check(self, b, spy_ok):
        why = self.common(b, spy_ok)
        if why:
            return False, why
        if spy_ok is False:
            return False, "market filter: SPY below VWAP"
        if b["c"] <= b["vwap"]:
            return False, "below VWAP"
        if b["ema9"] <= b["ema21"]:
            return False, "no uptrend (EMA9 ≤ EMA21)"
        if b["l"] > max(b["ema21"], b["vwap"]) + 0.25 * b["atr"]:
            return False, "no pullback to EMA21/VWAP"
        if not (b["c"] > b["ema9"] and b["c"] > b["o"]):
            return False, "no bullish resumption bar"
        if not (45 <= b["rsi"] <= 70):
            return False, f"RSI {b['rsi']:.0f} outside 45–70"
        if b["v"] < b["vsma"]:
            return False, "volume below average"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        d = min(max(entry - b["l"] + 0.1 * a, 0.75 * a), 1.5 * a)
        return entry - d, entry + self.p.rr * d


class ORB(Method):
    key, name, short = "orb", "ORB · 30-min opening-range breakout", "Opening range"

    def default_params(self):
        return Params(time_stop_min=120, max_entries_per_day=1)

    def check(self, b, spy_ok):
        why = self.common(b, spy_ok, end=dtime(12, 0))
        if why:
            return False, why
        if b["or_high"] is None:
            return False, "no opening range"
        rng = (b["or_high"] - b["or_low"]) / b["c"]
        if not (0.003 <= rng <= 0.03):
            return False, f"opening range {rng*100:.1f}% out of 0.3–3%"
        if spy_ok is False:
            return False, "market filter: SPY below VWAP"
        if not (b["c"] > b["or_high"] and (b["prev_c"] or 0) <= b["or_high"]):
            return False, "no fresh breakout of range high"
        if b["c"] <= b["vwap"]:
            return False, "below VWAP"
        if b["v"] < 1.2 * b["vsma"]:
            return False, "breakout volume < 1.2× avg"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        d = entry - (b["or_high"] + b["or_low"]) / 2
        d = min(max(d, 0.5 * a), 1.5 * a)
        return entry - d, entry + self.p.rr * d


class MeanReversion(Method):
    key, name, short = "mr", "MR · RSI(2) pullback in uptrend", "RSI(2) reversion"

    def default_params(self):
        return Params(time_stop_min=45)

    def check(self, b, spy_ok):
        why = self.common(b, spy_ok)
        if why:
            return False, why
        if b["rsi2"] is None or b["ema50"] is None:
            return False, "warming up"
        if b["c"] <= b["ema50"]:
            return False, "below EMA50 (no uptrend)"
        if b["prev_close"] and b["c"] <= b["prev_close"]:
            return False, "below prior close"
        if b["rsi2"] >= 10:
            return False, f"RSI(2) {b['rsi2']:.0f} not < 10"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        return entry - 1.5 * a, entry + 1.5 * a

    def exit_signal(self, b, pos):
        why = super().exit_signal(b, pos)
        if why:
            return why
        return "signal" if b["end"] > pos["t0"] + timedelta(minutes=5) and b["c"] > b["ema5"] else None


class LegacyV2(Method):
    key, name, short = "v2", "v2 · legacy BB/RSI scalper", "Legacy v2"
    flatten = False

    def default_params(self):
        return Params(max_entries_per_day=10**6, cooldown_min=0, daily_loss_halt=-1.0, time_stop_min=0,
                      warmup_bars=21)

    def check(self, b, spy_ok):
        if b["n"] < 21 or None in (b["bbl"], b["rsi5"], b["vsma"], b["mom3"]):
            return False, "warming up"
        ok = b["c"] <= b["bbl"] * 1.005 and b["rsi5"] < 25 and b["v"] > b["vsma"] and b["mom3"] > 0
        return ok, "signal" if ok else "no lower-band/RSI(5) setup"

    def levels(self, entry, b):
        return entry * 0.997, entry * 1.002

    def size(self, equity, cash, entry, stop):
        return max(0, int(cash * 0.20 // entry))

    def exit_signal(self, b, pos):
        if None in (b["bbu"], b["rsi5"], b["vsma"]):
            return None
        return "signal" if b["c"] >= b["bbu"] * 0.995 and b["rsi5"] > 75 and b["v"] > b["vsma"] else None


METHODS = {m.key: m for m in (V3, ORB, MeanReversion, LegacyV2)}
LIVE_METHODS = ("v3", "orb", "mr")


# backwards-compatible helpers used by older callers
def v3_check(b, spy_ok, p=None):
    return V3(None, p).check(b, spy_ok)


def v3_levels(entry, b, p=None):
    return V3(None, p).levels(entry, b)


def v3_size(equity, cash, entry, stop, p=None):
    return V3(None, p).size(equity, cash, entry, stop)


# ================================================================ engine
def simulate(series: dict[str, list[dict]], strat: Method, capital: float = 100_000.0) -> dict:
    """Portfolio-level, event-driven simulation over all symbols' bars, with full costs."""
    p, cm = strat.p, strat.p.costs
    at = {}
    for s, bars in series.items():
        for i, b in enumerate(bars):
            b["last_of_day"] = i == len(bars) - 1 or bars[i + 1]["day"] != b["day"]
            at.setdefault(b["dt"], []).append((s, b))
    cash, pos, pend_in, pend_out = capital, {}, {}, {}
    last, trades, curve, gross_curve = {}, [], [], []
    day, day_eq, halted, entries, cool = None, capital, False, {}, {}
    tot = {"impact": 0.0, "fees": 0.0}

    def equity():
        return cash + sum(q["qty"] * last.get(s, q["ref_in"]) for s, q in pos.items())

    def buy(s, ref, b, sig):
        nonlocal cash
        px = cm.buy_px(ref)
        stop, target = strat.levels(px, sig)
        qty = strat.size(equity(), cash, px, stop)
        if qty <= 0 or qty * px + cm.fees(qty, px, False) > cash or not (stop < px < target):
            return
        fee = cm.fees(qty, px, False)
        cash -= qty * px + fee
        tot["impact"] += qty * (px - ref)
        tot["fees"] += fee
        pos[s] = {"qty": qty, "entry": px, "ref_in": ref, "stop": stop, "target": target, "t0": b["dt"], "fee_in": fee}
        entries[s] = entries.get(s, 0) + 1

    def sell(s, ref, t, reason, limit=False):
        nonlocal cash
        q = pos.pop(s)
        px = cm.sell_px(ref, limit)
        fee = cm.fees(q["qty"], px, True)
        cash += q["qty"] * px - fee
        tot["impact"] += q["qty"] * (ref - px)
        tot["fees"] += fee
        gross = (ref - q["ref_in"]) * q["qty"]
        net = (px - q["entry"]) * q["qty"] - fee - q["fee_in"]
        risk = (q["entry"] - q["stop"]) * q["qty"]
        trades.append({"sym": s, "t0": q["t0"].isoformat(), "t1": t.isoformat(), "entry": q["entry"], "exit": px,
                       "qty": q["qty"], "gross": gross, "pnl": net, "cost": gross - net,
                       "r": net / risk if risk > 0 else None, "reason": reason})
        if reason == "stop":
            cool[s] = t + timedelta(minutes=p.cooldown_min)

    for dt in sorted(at):
        if dt.date() != day:
            if day is not None:
                curve.append((day.isoformat(), equity()))
            day, day_eq, halted, entries = dt.date(), equity(), False, {}
        for s, b in at[dt]:
            if s in pend_out and s in pos:
                sell(s, b["o"], b["dt"], pend_out[s])
            pend_out.pop(s, None)
            if s in pend_in:
                sig = pend_in.pop(s)
                if s not in pos and len(pos) < p.max_positions:
                    buy(s, b["o"], b, sig)
            if s in pos:
                q = pos[s]
                if b["l"] <= q["stop"]:
                    sell(s, min(b["o"], q["stop"]), b["end"], "stop")
                elif b["h"] >= q["target"]:
                    sell(s, max(b["o"], q["target"]), b["end"], "target", limit=True)
            last[s] = b["c"]
        if not halted and equity() <= day_eq * (1 + p.daily_loss_halt):
            halted = True
        for s, b in at[dt]:
            if s in pos:
                why = strat.exit_signal(b, pos[s])
                if strat.flatten and b["last_of_day"]:
                    sell(s, b["c"], b["end"], "eod")
                elif why:
                    pend_out[s] = why
            elif (not halted and not b["last_of_day"] and entries.get(s, 0) < p.max_entries_per_day
                  and cool.get(s, b["end"]) <= b["end"] and strat.entry(b)):
                pend_in[s] = b
    for s in list(pos):
        sell(s, last[s], datetime.now(ET), "end of test")
    if day is not None:
        curve.append((day.isoformat(), equity()))
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot}


def buy_and_hold(bars: list[dict], costs: Costs, capital: float = 100_000.0) -> dict:
    """Benchmark: buy at the first open, hold, sell at the last close — same cost model."""
    if not bars:
        return {"trades": [], "curve": [], "capital": capital, "costs": {"impact": 0.0, "fees": 0.0}}
    px = costs.buy_px(bars[0]["o"])
    qty = int(capital // px)
    cash = capital - qty * px
    curve, closes = [], {}
    for b in bars:
        closes[b["day"]] = b["c"]
    for d, c in closes.items():
        curve.append((d.isoformat(), cash + qty * c))
    out_px = costs.sell_px(bars[-1]["c"])
    fee = costs.fees(qty, out_px, True)
    final = cash + qty * out_px - fee
    curve[-1] = (curve[-1][0], final)
    gross = (bars[-1]["c"] - bars[0]["o"]) * qty
    net = final - capital
    tr = [{"sym": "SPY", "t0": bars[0]["dt"].isoformat(), "t1": bars[-1]["end"].isoformat(), "entry": px,
           "exit": out_px, "qty": qty, "gross": gross, "pnl": net, "cost": gross - net, "r": None, "reason": "hold"}]
    return {"trades": tr, "curve": curve, "capital": capital,
            "costs": {"impact": qty * (px - bars[0]["o"]) + qty * (bars[-1]["c"] - out_px), "fees": fee}}


def metrics(res: dict) -> dict:
    tr, cap, curve = res["trades"], res["capital"], res["curve"]
    wins = [t for t in tr if t["pnl"] > 0]
    gw, gl = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in tr if t["pnl"] <= 0)
    eqs = [cap] + [e for _, e in curve]
    peak, mdd = eqs[0], 0.0
    for e in eqs:
        peak = max(peak, e)
        mdd = min(mdd, e / peak - 1)
    rets = [eqs[i] / eqs[i - 1] - 1 for i in range(1, len(eqs))]
    mean = sum(rets) / len(rets) if rets else 0
    sd = (sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)) ** .5 if len(rets) > 1 else 0
    rs = [t["r"] for t in tr if t["r"] is not None]
    gross = sum(t["gross"] for t in tr)
    costs = res.get("costs") or {"impact": 0.0, "fees": 0.0}
    reasons = {}
    for t in tr:
        reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
    years = max(len(rets), 1) / 252
    final = eqs[-1] / cap
    return {"trades": len(tr), "win_rate": len(wins) / len(tr) if tr else None,
            "profit_factor": gw / gl if gl else None,
            "total_return": final - 1, "gross_return": gross / cap, "net_pnl": eqs[-1] - cap, "gross_pnl": gross,
            "cost_total": costs["impact"] + costs["fees"], "cost_impact": costs["impact"], "cost_fees": costs["fees"],
            "cagr": final ** (1 / years) - 1 if final > 0 and len(rets) >= 20 else None,
            "max_drawdown": mdd, "sharpe": mean / sd * math.sqrt(252) if sd else None,
            "avg_trade": (eqs[-1] - cap) / len(tr) if tr else None,
            "avg_r": sum(rs) / len(rs) if rs else None,
            "avg_win": gw / len(wins) if wins else None,
            "avg_loss": -gl / (len(tr) - len(wins)) if len(tr) > len(wins) else None,
            "exposure_days": len(rets), "exits": reasons}
