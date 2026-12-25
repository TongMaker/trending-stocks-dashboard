"""Daily swing methods (hold for days, long and short) — so each trade aims at a move much larger than its costs.

Decisions are made on each day's CLOSE and executed at the NEXT day's open (market order: slippage + half-spread).
Protective stops are checked against each day's low/high and fill at the stop or the (worse) opening gap.
Shorts pay the same fill costs, SEC/FINRA fees when the short is opened (a sale), and a borrow fee on the
position value every day held.

Methods
  trend     Donchian breakout: close above the prior N-day high (and above its 50-day average) -> long;
            optional mirror short below the N-day low. Exit on the opposite M-day extreme or the ATR stop.
  pullback  RSI(2) dip in an uptrend: close above the 200-day average and RSI(2) < X -> long; exit when the
            close recovers above the 5-day average or after K days. Optional mirror short.
  regime    Market regime: hold SPY (or QQQ) while it closes above its 200-day average, otherwise cash.
Optional `regime` filter for trend/pullback: longs only while SPY > 200-day average, shorts only while below.
"""
from __future__ import annotations

from datetime import datetime

from strategy import Costs, ET, rsi, sma

STOCKS = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX"]
ETFS = ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLI", "XLU", "XLB"]
DEFENSIVE = ["TLT", "GLD"]               # long Treasuries and gold: places for rotation to hide in a sell-off
UNIVERSE = STOCKS + ETFS + DEFENSIVE
ROTATION = ETFS + DEFENSIVE


def daily_bars(rows):
    out = []
    for r in rows:
        d = datetime.fromisoformat(r["t"].replace("Z", "+00:00")).astimezone(ET).date()
        out.append({"d": d, "o": float(r["o"]), "h": float(r["h"]), "l": float(r["l"]), "c": float(r["c"]),
                    "v": float(r.get("v") or 0)})
    return out


def mark_plain(bars, rows):
    """Is each day's close above the 200-day average, on plain prices (`rows`: bars without dividends added back)? The rule every live bot uses."""
    plain = daily_bars(rows)
    c, avg = [b["c"] for b in plain], sma([b["c"] for b in plain], 200)
    above = {b["d"]: c[i] > avg[i] for i, b in enumerate(plain) if avg[i] is not None}
    for b in bars:
        b["above200"] = above.get(b["d"])
    return bars


def add_daily_indicators(bars):
    c = [b["c"] for b in bars]
    s5, s50, s100, s200, r2 = sma(c, 5), sma(c, 50), sma(c, 100), sma(c, 200), rsi(c, 2)
    a, atr = None, []
    for i, b in enumerate(bars):
        tr = b["h"] - b["l"] if i == 0 else max(b["h"] - b["l"], abs(b["h"] - c[i - 1]), abs(b["l"] - c[i - 1]))
        a = tr if a is None else (a * 13 + tr) / 14
        atr.append(a if i >= 13 else None)
    n = len(bars)
    for i, b in enumerate(bars):
        b.update(i=i, sma5=s5[i], sma50=s50[i], sma100=s100[i], sma200=s200[i], rsi2=r2[i], atr=atr[i])
        for lb in (63, 126):
            b[f"mom{lb}"] = c[i] / c[i - lb] - 1 if i >= lb else None
        prev = bars[i - 1]["d"] if i else None
        b["wk_first"] = prev is None or b["d"].isocalendar()[:2] != prev.isocalendar()[:2]
        b["mo_first"] = prev is None or (b["d"].year, b["d"].month) != (prev.year, prev.month)
        for w in (10, 20, 55):  # prior w-day extremes (excluding today)
            b[f"hh{w}"] = max(x["h"] for x in bars[i - w:i]) if i >= w else None
            b[f"ll{w}"] = min(x["l"] for x in bars[i - w:i]) if i >= w else None
    # trading day of month, from the start (1, 2, ...) and from the end (-1 = last). The exchange calendar is
    # known in advance (live: Alpaca /v2/calendar), so using it is not look-ahead.
    k = 0
    for i, b in enumerate(bars):
        k = 1 if b["mo_first"] else k + 1
        b["tdm"] = k
    k = 0
    for i in range(n - 1, -1, -1):
        b = bars[i]
        last = i == n - 1 or (bars[i + 1]["d"].year, bars[i + 1]["d"].month) != (b["d"].year, b["d"].month)
        k = -1 if last else k - 1
        b["tdm_end"] = k
    if bars:  # the data's final month may be unfinished: its days-to-month-end are unknown from bars alone
        ym = (bars[-1]["d"].year, bars[-1]["d"].month)
        for b in reversed(bars):
            if (b["d"].year, b["d"].month) != ym:
                break
            b["tdm_end"] = None
    return bars


# ================================================================ methods
class Swing:
    key = name = ""
    DEFAULTS: dict = {}
    COMMON = {"shorts": False, "regime": False, "risk_pct": 0.01, "max_notional_pct": 0.20, "max_positions": 8,
              "stop_atr": 2.5}

    def __init__(self, **cfg):
        unknown = set(cfg) - set(self.COMMON) - set(self.DEFAULTS)
        if unknown:
            raise ValueError(f"{self.key}: unknown settings {sorted(unknown)}")
        self.cfg = {**self.COMMON, **self.DEFAULTS, **cfg}

    picks: dict | None = None   # optional {date: set(symbols)} — restrict entries to the day's top picks

    def universe(self):
        return UNIVERSE if self.picks is None else sorted(set().union(*self.picks.values()) | set(UNIVERSE))

    def allowed(self, side, spy):
        if side == "short" and not self.cfg["shorts"]:
            return False
        if self.cfg["regime"] and spy is not None and spy["sma200"] is not None:
            return (spy["c"] > spy["sma200"]) == (side == "long")
        return True

    def signal(self, b, spy):  # -> ("long"|"short", score) or None
        raise NotImplementedError

    def exit(self, b, pos):    # -> reason or None
        raise NotImplementedError


class Trend(Swing):
    key, name = "trend", "Trend · Donchian breakout"
    DEFAULTS = {"n_entry": 20, "n_exit": 10, "ma": 50}

    def signal(self, b, spy):
        c = self.cfg
        hh, ll, ma = b[f"hh{c['n_entry']}"], b[f"ll{c['n_entry']}"], b[f"sma{c['ma']}"]
        if None in (hh, ll, ma, b["atr"]):
            return None
        if b["c"] > hh and b["c"] > ma and self.allowed("long", spy):
            return "long", (b["c"] - ma) / b["atr"]
        if b["c"] < ll and b["c"] < ma and self.allowed("short", spy):
            return "short", (ma - b["c"]) / b["atr"]
        return None

    def exit(self, b, pos):
        n = self.cfg["n_exit"]
        if pos["side"] == "long" and b[f"ll{n}"] is not None and b["c"] < b[f"ll{n}"]:
            return "trend exit"
        if pos["side"] == "short" and b[f"hh{n}"] is not None and b["c"] > b[f"hh{n}"]:
            return "trend exit"
        return None


class Pullback(Swing):
    key, name = "pullback", "Pullback · RSI(2) dip in uptrend"
    DEFAULTS = {"rsi_in": 10, "max_days": 10, "stop_atr": 3.0}

    def signal(self, b, spy):
        x = self.cfg["rsi_in"]
        if None in (b["sma200"], b["rsi2"], b["atr"]):
            return None
        if b["c"] > b["sma200"] and b["rsi2"] < x and self.allowed("long", spy):
            return "long", x - b["rsi2"]
        if b["c"] < b["sma200"] and b["rsi2"] > 100 - x and self.allowed("short", spy):
            return "short", b["rsi2"] - (100 - x)
        return None

    def exit(self, b, pos):
        if pos["side"] == "long" and b["c"] > b["sma5"]:
            return "recovered"
        if pos["side"] == "short" and b["c"] < b["sma5"]:
            return "recovered"
        if b["i"] - pos["i0"] >= self.cfg["max_days"]:
            return "time"
        return None


class Regime(Swing):
    key, name = "regime", "Regime · SPY above its moving average"
    DEFAULTS = {"sym": "SPY", "ma": 200, "band": 0.0, "max_notional_pct": 0.99, "max_positions": 1, "stop_atr": 0.0}

    def universe(self):
        return [self.cfg["sym"]]

    def signal(self, b, spy):
        ma = b[f"sma{self.cfg['ma']}"]
        if ma is not None and b["c"] > ma * (1 + self.cfg["band"]):
            return "long", 1.0
        return None

    def exit(self, b, pos):
        ma = b[f"sma{self.cfg['ma']}"]
        return "below average" if ma is not None and b["c"] < ma * (1 - self.cfg["band"]) else None


def add_ranks(series: dict[str, list[dict]], symbols=ROTATION):
    """Cross-sectional momentum rank (1 = strongest) per date among `symbols`, for each lookback."""
    for lb in (63, 126):
        by_day = {}
        for s in symbols:
            for b in series.get(s, []):
                if b.get(f"mom{lb}") is not None:
                    by_day.setdefault(b["d"], []).append((b[f"mom{lb}"], s, b))
        for rows in by_day.values():
            for r, (_, s, b) in enumerate(sorted(rows, key=lambda x: -x[0]), 1):
                b[f"rank{lb}"] = r
    return series


class Rotation(Swing):
    """Momentum rotation (relative + absolute momentum, after Antonacci's dual momentum): each week hold the top-K
    ETFs by trailing return among index, sector, Treasury and gold ETFs — only those whose own trailing return is
    positive; otherwise that slot stays in cash. Few trades, so costs stay small."""
    key, name = "rotation", "Rotation · ETF momentum"
    DEFAULTS = {"lookback": 63, "top": 3, "freq": "week", "abs_mom": True, "buffer": 1, "stop_atr": 0.0,
                "max_positions": 3, "max_notional_pct": 0.33}

    def __init__(self, **cfg):
        super().__init__(**cfg)
        self.cfg["max_positions"] = self.cfg["top"]
        self.cfg["max_notional_pct"] = round(0.99 / self.cfg["top"], 4)

    def universe(self):
        return ROTATION

    def rebalance(self, b):
        return b["wk_first"] if self.cfg["freq"] == "week" else b["mo_first"]

    def signal(self, b, spy):
        lb, c = self.cfg["lookback"], self.cfg
        r, m = b.get(f"rank{lb}"), b.get(f"mom{lb}")
        if not self.rebalance(b) or r is None or m is None:
            return None
        if r <= c["top"] and (m > 0 or not c["abs_mom"]):
            return "long", m
        return None

    def exit(self, b, pos):
        lb, c = self.cfg["lookback"], self.cfg
        if not self.rebalance(b):
            return None
        r, m = b.get(f"rank{lb}"), b.get(f"mom{lb}")
        if r is None or r > c["top"] + c["buffer"] or (c["abs_mom"] and (m is None or m <= 0)):
            return "rotated out"
        return None


class TurnOfMonth(Swing):
    """Turn-of-the-month effect: index returns have historically clustered around the last trading day of a month
    and the first few of the next. Buy at the open of the last trading day, sell at the open of day 4."""
    key, name = "tom", "TOM · turn of the month"
    DEFAULTS = {"syms": ["SPY"], "enter": -2, "exit_day": 3, "stop_atr": 0.0, "max_positions": 1,
                "max_notional_pct": 0.99}

    def __init__(self, **cfg):
        super().__init__(**cfg)
        n = len(self.cfg["syms"])
        self.cfg["max_positions"], self.cfg["max_notional_pct"] = n, round(0.99 / n, 4)

    def universe(self):
        return self.cfg["syms"]

    def signal(self, b, spy):
        if b.get("tdm_end") == self.cfg["enter"]:   # decided at this close -> bought at the next open
            return "long", 1.0
        return None

    def exit(self, b, pos):
        return "month turn over" if b["tdm"] == self.cfg["exit_day"] and b["d"] > pos["t0"] else None


class Core(TurnOfMonth):
    """TOM plus the idle time: hold SPY while it closed above its 200-day average, always through the turn of the month
    (last session's open -> open of session 4), and always from the open of the year's fifth-last session.
    The average is taken of plain closing prices, like the other bots' (b["above200"], mark_plain); with dividends added back it
    disagrees on 1 day in 40 and did slightly worse in every period below (+7.6% / +10.0% / +12.0% a year against +8.0 / +10.1 / +12.4,
    worst drop -33% against -25%, measured from open to open).
    SPY 1994-2026, 3 bps per switch, CAGR / Sharpe / max drawdown ("no Dec" = without the year-end days):
        1994-2009  TOM +2.8% 0.36 -24% | no Dec +7.2% 0.56 -35% | core +7.6%  0.59 -33% | SPY +7.5%  0.46 -55%
        2010-2019  TOM +0.7% 0.14 -16% | no Dec +9.5% 0.83 -21% | core +10.0% 0.86 -21% | SPY +13.5% 0.93 -19%
        2020-2026  TOM +5.8% 0.72 -10% | no Dec +11.5% 0.85 -18% | core +12.2% 0.88 -18% | SPY +14.1% 0.76 -34%"""
    key, name = "core", "CORE · SPY trend + turn of the month and year"

    def _want(self, b):
        end, above = b.get("tdm_end"), b.get("above200")
        if above is None:
            above = b["sma200"] is not None and b["c"] > b["sma200"]
        turn = end in (-2, -1) or b["tdm"] <= 2                        # the next session is a turn-of-month session
        year_end = end is not None and -6 <= end <= -2 and b["d"].month == 12      # ... or one of the year's last five
        return turn or year_end or above

    def signal(self, b, spy):
        return ("long", 1.0) if self._want(b) else None

    def exit(self, b, pos):
        return None if self._want(b) else "below 200-day"


class PicksMomentum(Swing):
    """Hold the top-N of the swing picks list (picks.py: 1- and 3-month momentum, strength vs SPY, trend, volume),
    equal weight, rebalanced weekly; a holding is sold when it drops below rank N + buffer. Needs
    `picks.annotate_ranks(series, "swing")` first."""
    key, name = "picks", "Picks · swing list momentum"
    DEFAULTS = {"period": "swing", "top": 10, "buffer": 5, "stop_atr": 0.0, "max_positions": 10,
                "max_notional_pct": 0.099}

    def __init__(self, **cfg):
        super().__init__(**cfg)
        self.cfg["max_positions"] = self.cfg["top"]
        self.cfg["max_notional_pct"] = round(0.99 / self.cfg["top"], 4)

    def universe(self):
        from picks import UNIVERSE as PU
        return PU

    def signal(self, b, spy):
        r = b.get(f"prank_{self.cfg['period']}")
        if b["wk_first"] and r is not None and r <= self.cfg["top"]:
            return "long", -r
        return None

    def exit(self, b, pos):
        if not b["wk_first"]:
            return None
        r = b.get(f"prank_{self.cfg['period']}")
        return "dropped from picks" if r is None or r > self.cfg["top"] + self.cfg["buffer"] else None


SWING = {m.key: m for m in (Trend, Pullback, Regime, Rotation, TurnOfMonth, Core, PicksMomentum)}
# Improved settings, chosen by research on the first 2/3 of the test year (see research.py --swing); {} = defaults
# Chosen by research.py --swing on Dec 24 2025 – Aug 20 2026 (in-sample Sharpe after costs), then tested unchanged
# on Aug 21 – Dec 18 2026. Universe: 10 large caps + 13 index/sector ETFs + TLT + GLD.
#                 in-sample   out-of-sample
#   tom  (SPY)      +7.31%       +2.76%     <- best overall in-sample (Sharpe 2.15); the live daily method
#   rotation top4  +15.58%       -6.90%
#   trend regime   +19.92%       -9.52%
#   pullback 5d    +13.09%       -4.22%
#   regime 100d     +7.96%       -3.81%
#   SPY buy & hold +11.31%       -4.55%
#
# Best daily model (research.py --blend, Dec 20 2026): ten pre-declared ways to spread the daily capital across
# these methods — fixed mixes and monthly "best recent performer" selectors (trailing 3/6-month Sharpe), with the
# methods traded exactly as above. Chosen by in-sample Sharpe; TOM alone won and is the only one positive OOS:
#                                   in-sample (Sharpe)   out-of-sample (Sharpe)
#   tom only                  <-     +7.33% (2.15)         +2.76% (1.68)     live daily model (90% of the account)
#   tom 50 + picks 50 (previous)    +10.05% (1.51)         -0.77% (-0.29)
#   picks only                      +12.38% (1.06)         -4.27% (-0.95)
#   equal weight, all six           +11.85% (1.71)         -3.51% (-1.28)
#   best 2 by 3-month Sharpe        +11.40% (1.26)         -0.08% (0.00)
#   best 1 by 3-month Sharpe         +1.45% (0.22)         -3.73% (-0.99)
# Picking the recent winner does not help here (the methods' good and bad stretches do not persist month to month).
SWING_IMPROVED: dict[str, dict] = {"trend": {"regime": True}, "pullback": {"max_days": 5}, "regime": {"ma": 100},
                                   "rotation": {"top": 4}, "tom": {}, "picks": {}}
SWING_LABEL: dict[str, str] = {"trend": "longs only while SPY > 200-day average",
                               "pullback": "exit after at most 5 days",
                               "regime": "100-day average instead of 200-day",
                               "rotation": "hold the top 4 instead of 3",
                               "tom": "original rules (SPY, last day → day 4) were best",
                               "picks": "top 10 swing picks, weekly (research: IS +12.7%, OOS +4.1%)"}


def make(key, improved=True, **override):
    return SWING[key](**{**(SWING_IMPROVED.get(key, {}) if improved else {}), **override})


# ================================================================ engine
def simulate(series: dict[str, list[dict]], strat: Swing, capital=100_000.0, days: tuple | None = None,
             costs: Costs | None = None, borrow_rate=0.005) -> dict:
    """Daily portfolio simulation, long and short, full costs. `days=(first, last)` limits trading dates."""
    cm, cfg = costs or Costs(), strat.cfg
    spy_by = {b["d"]: b for b in series.get("SPY", [])}
    univ = [s for s in strat.universe() if s in series]
    by = {s: {b["d"]: b for b in series[s]} for s in univ}
    dates = sorted({d for s in univ for d in by[s] if not days or days[0] <= d <= days[1]})
    cash, pos, pend, trades, curve = capital, {}, {}, [], []
    tot = {"impact": 0.0, "fees": 0.0, "borrow": 0.0}
    last = {}

    def equity():
        return cash + sum((1 if q["side"] == "long" else -1) * q["qty"] * last.get(s, q["ref"]) for s, q in pos.items())

    def close(s, ref, d, reason):
        nonlocal cash
        q = pos.pop(s)
        if q["side"] == "long":
            px = cm.sell_px(ref)
            fee = cm.fees(q["qty"], px, True)
            cash += q["qty"] * px - fee
            gross, net = (ref - q["ref"]) * q["qty"], (px - q["entry"]) * q["qty"] - fee - q["fee_in"]
        else:
            px = cm.buy_px(ref)
            fee = cm.fees(q["qty"], px, False)
            cash -= q["qty"] * px + fee
            gross, net = (q["ref"] - ref) * q["qty"], (q["entry"] - px) * q["qty"] - fee - q["fee_in"] - q["borrow"]
        tot["impact"] += q["qty"] * abs(ref - px)
        tot["fees"] += fee
        risk = q["risk"]
        trades.append({"sym": s, "side": q["side"], "t0": q["t0"].isoformat(), "t1": d.isoformat(),
                       "entry": q["entry"], "exit": px, "qty": q["qty"], "gross": gross, "pnl": net,
                       "cost": gross - net, "r": net / risk if risk else None, "reason": reason})

    for d in dates:
        # 1) orders decided at yesterday's close execute at today's open
        for s, (kind, arg) in sorted(pend.items(), key=lambda kv: kv[1][0] != "exit"):  # exits first
            b = by[s].get(d)
            if b is None:
                continue
            if kind == "exit" and s in pos:
                close(s, b["o"], d, arg)
            elif kind == "enter" and s not in pos and len(pos) < cfg["max_positions"]:
                side, sig = arg
                eq = equity()
                px = cm.buy_px(b["o"]) if side == "long" else cm.sell_px(b["o"])
                dist = cfg["stop_atr"] * sig["atr"] if cfg["stop_atr"] else 0
                qty = eq * cfg["max_notional_pct"] / px
                if dist:
                    qty = min(qty, eq * cfg["risk_pct"] / dist)
                gross_exp = sum(q["qty"] * last.get(t, q["ref"]) for t, q in pos.items())
                qty = int(min(qty, max(0.0, eq - gross_exp) / px))
                if qty > 0:
                    fee = cm.fees(qty, px, side == "short")
                    cash += (-1 if side == "long" else 1) * qty * px - fee
                    tot["impact"] += qty * abs(px - b["o"])
                    tot["fees"] += fee
                    stop = (px - dist if side == "long" else px + dist) if dist else None
                    pos[s] = {"side": side, "qty": qty, "entry": px, "ref": b["o"], "stop": stop, "t0": d,
                              "i0": b["i"], "fee_in": fee, "borrow": 0.0, "risk": qty * dist if dist else None}
        pend = {}
        # 2) protective stops during the day
        for s in list(pos):
            b, q = by[s].get(d), pos[s]
            if b is None or q["stop"] is None:
                continue
            if q["side"] == "long" and b["l"] <= q["stop"]:
                close(s, min(b["o"], q["stop"]), d, "stop")
            elif q["side"] == "short" and b["h"] >= q["stop"]:
                close(s, max(b["o"], q["stop"]), d, "stop")
        # 3) mark to close, borrow fees on shorts
        for s in univ:
            if d in by[s]:
                last[s] = by[s][d]["c"]
        for s, q in pos.items():
            if q["side"] == "short":
                fee = q["qty"] * last[s] * borrow_rate / 252
                cash -= fee
                q["borrow"] += fee
                tot["borrow"] += fee
        # 4) decisions at the close for tomorrow's open
        spy = spy_by.get(d)
        for s, q in pos.items():
            b = by[s].get(d)
            if b is not None:
                why = strat.exit(b, q)
                if why:
                    pend[s] = ("exit", why)
        cands = []
        for s in univ:
            b = by[s].get(d)
            if b is None or s in pos:
                continue
            if strat.picks is not None and s not in strat.picks.get(d, ()):
                continue
            sig = strat.signal(b, spy)
            if sig:
                cands.append((sig[1], s, sig[0], b))
        free = cfg["max_positions"] - len(pos) + sum(1 for k, _ in pend.values() if k == "exit")
        for _, s, side, b in sorted(cands, reverse=True)[:max(0, free)]:
            pend[s] = ("enter", (side, b))
        curve.append((d.isoformat(), equity()))
    if dates:
        for s in list(pos):
            close(s, last[s], dates[-1], "end of test")
        curve[-1] = (curve[-1][0], equity())
    tot["impact"] += tot.pop("borrow")  # report borrow with trading costs
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot}


def buy_and_hold(series, sym, capital=100_000.0, days=None, costs: Costs | None = None):
    cm = costs or Costs()
    bars = [b for b in series[sym] if not days or days[0] <= b["d"] <= days[1]]
    if not bars:
        return {"trades": [], "curve": [], "capital": capital, "costs": {"impact": 0.0, "fees": 0.0}}
    px = cm.buy_px(bars[0]["o"])
    qty = int(capital // px)
    cash = capital - qty * px
    curve = [(b["d"].isoformat(), cash + qty * b["c"]) for b in bars]
    out = cm.sell_px(bars[-1]["c"])
    fee = cm.fees(qty, out, True)
    curve[-1] = (curve[-1][0], cash + qty * out - fee)
    gross = (bars[-1]["c"] - bars[0]["o"]) * qty
    net = curve[-1][1] - capital
    return {"trades": [{"sym": sym, "side": "long", "t0": bars[0]["d"].isoformat(), "t1": bars[-1]["d"].isoformat(),
                        "entry": px, "exit": out, "qty": qty, "gross": gross, "pnl": net, "cost": gross - net,
                        "r": None, "reason": "hold"}],
            "curve": curve, "capital": capital,
            "costs": {"impact": qty * (px - bars[0]["o"]) + qty * (bars[-1]["c"] - out), "fees": fee}}
