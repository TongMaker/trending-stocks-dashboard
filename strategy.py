"""Short-term trading methodology shared by the live paper trader and the backtester.

v3 "VWAP trend pullback" (current) — long only, 5-minute bars, regular session:
  Regime   SPY above its session VWAP.
  Trend    close > session VWAP and EMA9 > EMA21.
  Setup    the bar pulled back to support (low within 0.25·ATR of max(EMA21, VWAP)).
  Trigger  the bar closed green and back above EMA9, RSI(14) in 45–70, volume ≥ its 20-bar average,
           ATR between 0.08% and 1.5% of price. Entries only 10:00–15:00 ET.
  Exits    stop below the pullback low (clamped to 0.75–1.5 ATR) and target at 2R, both held at the
           broker as a bracket; 60-minute time stop; flat by 15:50 ET.
  Risk     0.5% of equity at risk per trade, ≤20% of equity per position, ≤4 positions,
           ≤2 entries per symbol per day, 30-min cooldown after a stop, no new entries after −2% on the day.

v2 legacy scalper — the rules from AI_trading_bot_2, kept for comparison (1-minute bars):
  BUY  close ≤ lower BB·1.005 and RSI(5) < 25 and volume > SMA20 and close − close[−3] > 0
  SELL close ≥ upper BB·0.995 and RSI(5) > 75 and volume > SMA20, or −0.3% stop / +0.2% target
  Size 20% of cash, no time stop, no end-of-day flatten.

Both run through the same event-driven engine: decisions on completed bars only, fills at the next bar's
open with slippage, stops/targets checked against the bar's high/low (stop assumed first if both hit).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SESSION_OPEN, SESSION_CLOSE = dtime(9, 30), dtime(16, 0)


# ---------------------------------------------------------------- bars & indicators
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
    out, ag, al = [None] * len(closes), None, None
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        g, l = max(d, 0.0), max(-d, 0.0)
        if i < n:
            ag = (ag or 0) + g / n
            al = (al or 0) + l / n
            continue
        if i == n:
            ag, al = (ag or 0) + g / n, (al or 0) + l / n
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


def add_v3_indicators(bars: list[dict]) -> list[dict]:
    c = [b["c"] for b in bars]
    e9, e21, r14, a14, vs = ema(c, 9), ema(c, 21), rsi(c, 14), atr(bars, 14), sma([b["v"] for b in bars], 20)
    day, pv, vv, prev_close, last_close = None, 0.0, 0.0, None, None
    for i, b in enumerate(bars):
        if b["day"] != day:
            day, pv, vv, prev_close = b["day"], 0.0, 0.0, last_close
        tp = (b["h"] + b["l"] + b["c"]) / 3
        pv, vv = pv + tp * b["v"], vv + b["v"]
        b.update(ema9=e9[i], ema21=e21[i], rsi=r14[i], atr=a14[i], vsma=vs[i],
                 vwap=pv / vv if vv else tp, prev_close=prev_close, n=i)
        last_close = b["c"]
    return bars


def add_legacy_indicators(bars: list[dict]) -> list[dict]:
    c = [b["c"] for b in bars]
    mid, r5, vs = sma(c, 20), rsi(c, 5), sma([b["v"] for b in bars], 20)
    for i, b in enumerate(bars):
        sd = None
        if i >= 19:
            w = c[i - 19:i + 1]
            sd = math.sqrt(sum((x - mid[i]) ** 2 for x in w) / 20)
        b.update(bbl=mid[i] - 2 * sd if sd is not None else None, bbu=mid[i] + 2 * sd if sd is not None else None,
                 rsi5=r5[i], vsma=vs[i], mom3=c[i] - c[i - 3] if i >= 3 else None, n=i)
    return bars


# ---------------------------------------------------------------- v3 rules
@dataclass
class V3Params:
    risk_pct: float = 0.005
    max_notional_pct: float = 0.20
    max_positions: int = 4
    entry_start: dtime = dtime(10, 0)
    entry_end: dtime = dtime(15, 0)
    flatten_at: dtime = dtime(15, 50)
    time_stop_min: int = 60
    rr: float = 2.0
    stop_min_atr: float = 0.75
    stop_max_atr: float = 1.5
    pullback_atr: float = 0.25
    rsi_lo: float = 45
    rsi_hi: float = 70
    vol_mult: float = 1.0
    atr_pct_min: float = 0.0008
    atr_pct_max: float = 0.015
    max_entries_per_day: int = 2
    cooldown_min: int = 30
    daily_loss_halt: float = -0.02
    slippage_bps: float = 3.0
    warmup_bars: int = 30


def v3_check(b: dict, spy_ok: bool | None, p: V3Params) -> tuple[bool, str]:
    """Evaluate a completed bar. Returns (signal, reason-or-'signal')."""
    if b["n"] < p.warmup_bars or b["atr"] is None or b["rsi"] is None or b["vsma"] is None:
        return False, "warming up"
    t = b["end"].time()
    if not (p.entry_start <= t <= p.entry_end):
        return False, "outside 10:00–15:00 entry window"
    if spy_ok is False:
        return False, "market filter: SPY below VWAP"
    if b["c"] <= b["vwap"]:
        return False, "below VWAP"
    if b["ema9"] <= b["ema21"]:
        return False, "no uptrend (EMA9 ≤ EMA21)"
    atrp = b["atr"] / b["c"]
    if not (p.atr_pct_min <= atrp <= p.atr_pct_max):
        return False, f"ATR {atrp*100:.2f}% out of range"
    if b["l"] > max(b["ema21"], b["vwap"]) + p.pullback_atr * b["atr"]:
        return False, "no pullback to EMA21/VWAP"
    if not (b["c"] > b["ema9"] and b["c"] > b["o"]):
        return False, "no bullish resumption bar"
    if not (p.rsi_lo <= b["rsi"] <= p.rsi_hi):
        return False, f"RSI {b['rsi']:.0f} outside {p.rsi_lo:.0f}–{p.rsi_hi:.0f}"
    if b["v"] < p.vol_mult * b["vsma"]:
        return False, "volume below average"
    return True, "signal"


def v3_levels(entry: float, b: dict, p: V3Params) -> tuple[float, float]:
    a = b["atr"]
    d = min(max(entry - b["l"] + 0.1 * a, p.stop_min_atr * a), p.stop_max_atr * a)
    return entry - d, entry + p.rr * d


def v3_size(equity: float, cash: float, entry: float, stop: float, p: V3Params) -> int:
    if entry <= stop:
        return 0
    qty = min(equity * p.risk_pct / (entry - stop), equity * p.max_notional_pct / entry, cash / entry)
    return max(0, int(math.floor(qty)))


def spy_ok_at(spy: list[dict] | None, end: datetime) -> bool | None:
    """SPY regime at a bar end time: last completed SPY bar with end <= `end`."""
    if not spy:
        return None
    lo, hi = 0, len(spy) - 1
    if spy[0]["end"] > end:
        return None
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if spy[mid]["end"] <= end:
            lo = mid
        else:
            hi = mid - 1
    s = spy[lo]
    if s["day"] != end.date():
        return None
    return s["c"] > s["vwap"]


class V3:
    name, key, tf = "v3 · VWAP trend pullback", "v3", 5

    def __init__(self, spy=None, p: V3Params | None = None):
        self.spy, self.p = spy, p or V3Params()

    def entry(self, b):
        ok, _ = v3_check(b, spy_ok_at(self.spy, b["end"]), self.p)
        return ok

    def levels(self, entry, b):
        return v3_levels(entry, b, self.p)

    def size(self, equity, cash, entry, stop):
        return v3_size(equity, cash, entry, stop, self.p)

    def exit_signal(self, b, pos):
        if b["end"] - pos["t0"] >= timedelta(minutes=self.p.time_stop_min):
            return "time"
        if b["end"].time() >= self.p.flatten_at:
            return "eod"
        return None


class LegacyV2:
    name, key, tf = "v2 · legacy BB/RSI scalper", "v2", 1
    stop_pct, target_pct, trade_pct = 0.003, 0.002, 0.20

    def __init__(self):
        self.p = V3Params(max_positions=4, max_entries_per_day=10**6, cooldown_min=0, daily_loss_halt=-1.0,
                          warmup_bars=21)

    def entry(self, b):
        return (b["n"] >= 21 and None not in (b["bbl"], b["rsi5"], b["vsma"], b["mom3"])
                and b["c"] <= b["bbl"] * 1.005 and b["rsi5"] < 25 and b["v"] > b["vsma"] and b["mom3"] > 0)

    def levels(self, entry, b):
        return entry * (1 - self.stop_pct), entry * (1 + self.target_pct)

    def size(self, equity, cash, entry, stop):
        return max(0, int(cash * self.trade_pct // entry))

    def exit_signal(self, b, pos):
        if None in (b["bbu"], b["rsi5"], b["vsma"]):
            return None
        return "signal" if b["c"] >= b["bbu"] * 0.995 and b["rsi5"] > 75 and b["v"] > b["vsma"] else None


# ---------------------------------------------------------------- engine
def simulate(series: dict[str, list[dict]], strat, capital: float = 100_000.0, flatten_eod: bool | None = None) -> dict:
    """Portfolio-level, event-driven simulation over all symbols' bars."""
    p = strat.p
    slip = p.slippage_bps / 1e4
    flatten = isinstance(strat, V3) if flatten_eod is None else flatten_eod
    at = {}
    for s, bars in series.items():
        for i, b in enumerate(bars):
            b["last_of_day"] = i == len(bars) - 1 or bars[i + 1]["day"] != b["day"]
            at.setdefault(b["dt"], []).append((s, b))
    cash, pos, pend_in, pend_out = capital, {}, {}, {}
    last, trades, curve = {}, [], []
    day, day_eq, halted, entries, cool = None, capital, False, {}, {}

    def equity():
        return cash + sum(q["qty"] * last.get(s, q["entry"]) for s, q in pos.items())

    def close(s, px, t, reason):
        nonlocal cash
        q = pos.pop(s)
        cash += q["qty"] * px
        r = (px - q["entry"]) / (q["entry"] - q["stop"]) if q["entry"] > q["stop"] else None
        trades.append({"sym": s, "t0": q["t0"].isoformat(), "t1": t.isoformat(), "entry": q["entry"], "exit": px,
                       "qty": q["qty"], "pnl": (px - q["entry"]) * q["qty"], "r": r, "reason": reason})
        if reason == "stop":
            cool[s] = t + timedelta(minutes=p.cooldown_min)

    for dt in sorted(at):
        if dt.date() != day:
            if day is not None:
                curve.append((day.isoformat(), equity()))
            day, day_eq, halted, entries = dt.date(), equity(), False, {}
        for s, b in at[dt]:
            if s in pend_out and s in pos:
                close(s, b["o"] * (1 - slip), b["dt"], pend_out.pop(s))
            pend_out.pop(s, None)
            if s in pend_in:
                sig = pend_in.pop(s)
                if s not in pos and len(pos) < p.max_positions:
                    px = b["o"] * (1 + slip)
                    stop, target = strat.levels(px, sig)
                    qty = strat.size(equity(), cash, px, stop)
                    if qty > 0 and qty * px <= cash and stop < px < target:
                        cash -= qty * px
                        pos[s] = {"qty": qty, "entry": px, "stop": stop, "target": target, "t0": b["dt"]}
                        entries[s] = entries.get(s, 0) + 1
            if s in pos:
                q = pos[s]
                if b["l"] <= q["stop"]:
                    close(s, min(b["o"], q["stop"]) * (1 - slip), b["end"], "stop")
                elif b["h"] >= q["target"]:
                    close(s, max(b["o"], q["target"]), b["end"], "target")
            last[s] = b["c"]
        eq = equity()
        if not halted and eq <= day_eq * (1 + p.daily_loss_halt):
            halted = True
        for s, b in at[dt]:
            if s in pos:
                why = strat.exit_signal(b, pos[s])
                if flatten and b["last_of_day"]:
                    close(s, b["c"] * (1 - slip), b["end"], "eod")
                elif why:
                    pend_out[s] = why
            elif (not halted and not b["last_of_day"] and entries.get(s, 0) < p.max_entries_per_day
                  and cool.get(s, b["end"]) <= b["end"] and strat.entry(b)):
                pend_in[s] = b
    for s in list(pos):
        close(s, last[s], datetime.now(ET), "end of test")
    if day is not None:
        curve.append((day.isoformat(), equity()))
    return {"trades": trades, "curve": curve, "capital": capital}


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
    sd = (sum((r - sum(rets) / len(rets)) ** 2 for r in rets) / (len(rets) - 1)) ** .5 if len(rets) > 1 else 0
    rs = [t["r"] for t in tr if t["r"] is not None]
    reasons = {}
    for t in tr:
        reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
    return {"trades": len(tr), "win_rate": len(wins) / len(tr) if tr else None,
            "profit_factor": gw / gl if gl else None,
            "total_return": eqs[-1] / cap - 1, "net_pnl": eqs[-1] - cap, "max_drawdown": mdd,
            "sharpe": (sum(rets) / len(rets)) / sd * math.sqrt(252) if sd else None,
            "avg_trade": (eqs[-1] - cap) / len(tr) if tr else None,
            "avg_r": sum(rs) / len(rs) if rs else None,
            "avg_win": gw / len(wins) if wins else None,
            "avg_loss": -gl / (len(tr) - len(wins)) if len(tr) > len(wins) else None,
            "exits": reasons}
