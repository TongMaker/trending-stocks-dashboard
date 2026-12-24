"""Short-term trading methods shared by the live paper trader, the backtester and the research script.

All methods are long-only, trade regular-session 5-minute bars, decide on COMPLETED bars only and act on the
next bar. Every method is a class with a config dict (`cfg`), so variants can be tested without new code.

Entries
  market  filled at the next bar's open, paying slippage + half-spread.
  limit   a limit order at the signal bar's close (minus an optional ATR offset); filled only if the next bar
          trades strictly below the limit (conservative: a touch is not a fill), no spread/slippage paid.

Exits    stop (market, pays slippage + half-spread) and target (limit, no slippage) checked against each bar's
         high/low — stop first if a bar touches both; time stop and end-of-day exit at the next open / close.
Costs    every fill: see `Costs` (slippage, half-spread, SEC fee, FINRA TAF, commission).

Optional filters (any method)
  daily_trend    yesterday's close above its 20-day average (no look-ahead).
  rel_strength   stock's return today above SPY's return today, at the signal bar.
  skip_lunch     no entries 11:30–13:30 ET.
  min_target_bps target distance must be at least this many bps of price (so the move pays for the costs).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SESSION_OPEN, SESSION_CLOSE = dtime(9, 30), dtime(16, 0)
LUNCH = (dtime(11, 30), dtime(13, 30))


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

    def buy_px(self, ref: float, limit: bool = False) -> float:
        return ref if limit else ref * (1 + self.impact)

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


def resample(rows: list[dict], tf_min: int) -> list[dict]:
    """Alpaca 5-minute bar dicts -> `tf_min`-minute bar dicts (same format), aligned to the clock (9:30, 9:45, ...)."""
    out, cur, key = [], None, None
    for r in rows:
        dt = datetime.fromisoformat(r["t"].replace("Z", "+00:00"))
        k = dt.replace(minute=dt.minute - dt.minute % tf_min, second=0, microsecond=0)
        if k != key:
            if cur:
                out.append(cur)
            key, cur = k, {"t": k.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": r["o"], "h": r["h"], "l": r["l"], "c": r["c"],
                           "v": r.get("v") or 0}
        else:
            cur["h"], cur["l"], cur["c"] = max(cur["h"], r["h"]), min(cur["l"], r["l"]), r["c"]
            cur["v"] += r.get("v") or 0
    if cur:
        out.append(cur)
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


OR_ENDS = {15: dtime(9, 45), 30: dtime(10, 0), 60: dtime(10, 30)}
NOISE_LOOKBACKS = (10, 14, 20)   # days of history for the noise area (NoiseMomentum)


def add_indicators(bars: list[dict]) -> list[dict]:
    """Everything every method needs, computed once per symbol. Uses only data up to each bar."""
    c, v = [b["c"] for b in bars], [b["v"] for b in bars]
    e5, e9, e21, e50 = ema(c, 5), ema(c, 9), ema(c, 21), ema(c, 50)
    r2, r5, r14, a14, vs, mid = rsi(c, 2), rsi(c, 5), rsi(c, 14), atr(bars, 14), sma(v, 20), sma(c, 20)
    day, pv, vv, prev_close, last_close = None, 0.0, 0.0, None, None
    day_closes, dsma = [], None
    orng, c10, c15 = {}, None, None
    first, first_vols, d_hlc, d_trs, datr = None, [], None, [], None
    tod_moves, d_open = {}, None              # noise area: |close / day open - 1| by time of day, prior days only
    for i, b in enumerate(bars):
        if b["day"] != day:
            if last_close is not None:
                day_closes.append(last_close)
                dsma = sum(day_closes[-20:]) / 20 if len(day_closes) >= 20 else None
            day, pv, vv, prev_close, orng, c10, c15 = b["day"], 0.0, 0.0, last_close, {}, None, None
            if d_hlc:                                  # close out yesterday: daily true range, opening volume
                h_, l_, c_, pc_ = d_hlc
                d_trs.append(max(h_ - l_, abs(h_ - pc_), abs(l_ - pc_)) if pc_ else h_ - l_)
                datr = sum(d_trs[-14:]) / len(d_trs[-14:]) if len(d_trs) >= 5 else None
                if first:
                    first_vols.append(first["v"])
            d_hlc, first = [b["h"], b["l"], b["c"], prev_close], None
            d_open = b["o"]
        tod = b["end"].time()
        hist = tod_moves.setdefault(tod, [])
        nz = {n: sum(hist[-n:]) / n for n in NOISE_LOOKBACKS if len(hist) >= n}
        hist.append(abs(b["c"] / d_open - 1))
        if len(hist) > max(NOISE_LOOKBACKS):
            del hist[0]
        tp = (b["h"] + b["l"] + b["c"]) / 3
        pv, vv = pv + tp * b["v"], vv + b["v"]
        d_hlc[0], d_hlc[1], d_hlc[2] = max(d_hlc[0], b["h"]), min(d_hlc[1], b["l"]), b["c"]
        is_first = first is None and b["dt"].time() == SESSION_OPEN
        if is_first:
            first = {"o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"]}
        t_end = b["end"].time()
        if t_end <= dtime(10, 0):
            c10 = b["c"]                         # last close by 10:00 (first 30 minutes)
        if t_end <= dtime(15, 0):
            c15 = b["c"]
        for m, end in OR_ENDS.items():           # opening ranges: bars that finish by 9:45 / 10:00 / 10:30
            if t_end <= end:
                h, l = orng.get(m, (b["h"], b["l"]))
                orng[m] = (max(h, b["h"]), min(l, b["l"]))
        sd = math.sqrt(sum((x - mid[i]) ** 2 for x in c[i - 19:i + 1]) / 20) if i >= 19 else None
        b.update(n=i, ema5=e5[i], ema9=e9[i], ema21=e21[i], ema50=e50[i], rsi2=r2[i], rsi5=r5[i], rsi=r14[i],
                 atr=a14[i], vsma=vs[i], vwap=pv / vv if vv else tp, prev_close=prev_close,
                 prev_c=c[i - 1] if i else None, mom3=c[i] - c[i - 3] if i >= 3 else None,
                 day_ret=b["c"] / prev_close - 1 if prev_close else None,
                 dtrend=(prev_close > dsma) if (prev_close and dsma) else None,
                 f30=(c10 / prev_close - 1) if (c10 and prev_close and t_end > dtime(10, 0)) else None,
                 c1500=c15 if t_end > dtime(15, 0) else None,
                 first=is_first, f5=first, datr=datr, d_open=d_open, nz=nz,
                 f5_rvol=(first["v"] / (sum(first_vols[-14:]) / len(first_vols[-14:])))
                 if first and len(first_vols) >= 5 and sum(first_vols[-14:]) else None,
                 orh={m: orng[m][0] for m, end in OR_ENDS.items() if m in orng and t_end > end},
                 orl={m: orng[m][1] for m, end in OR_ENDS.items() if m in orng and t_end > end},
                 bbl=mid[i] - 2 * sd if sd is not None else None, bbu=mid[i] + 2 * sd if sd is not None else None)
        last_close = b["c"]
    return add_extra(bars)


def add_extra(bars: list[dict]) -> list[dict]:
    """Indicators for the 2026 benchmark methods (all from data up to each bar): MACD, EMA20, EMA9-21 spread,
    Bollinger bandwidth rank, prior-N-bar extremes, prior-day high/low, day high/low so far, volume-weighted
    VWAP deviation, Supertrend (ATR14 x 3) and the return from the open at 10:30."""
    c = [b["c"] for b in bars]
    e12, e26, e20 = ema(c, 12), ema(c, 26), ema(c, 20)
    macd = [a - b_ for a, b_ in zip(e12, e26)]
    sig = ema(macd, 9)
    bw_hist: list[float] = []
    day, pdh, pdl, dh, dl, sw, swx, swx2 = None, None, None, None, None, 0.0, 0.0, 0.0
    st_up = st_dn = None
    st_dir, f60 = 1, None
    for i, b in enumerate(bars):
        if b["day"] != day:
            if day is not None:
                pdh, pdl = dh, dl
            day, dh, dl, sw, swx, swx2, f60 = b["day"], b["h"], b["l"], 0.0, 0.0, 0.0, None
        tp = (b["h"] + b["l"] + b["c"]) / 3
        sw, swx, swx2 = sw + b["v"], swx + tp * b["v"], swx2 + tp * tp * b["v"]
        var = swx2 / sw - (swx / sw) ** 2 if sw else 0.0
        prev = bars[i - 1] if i else None
        mid = (b["bbl"] + b["bbu"]) / 2 if b["bbl"] is not None else None
        bw = (b["bbu"] - b["bbl"]) / mid if mid else None
        rank = sum(1 for x in bw_hist[-120:] if x < bw) / len(bw_hist[-120:]) if bw is not None and len(bw_hist) >= 60 else None
        a = b["atr"]
        if a is not None:                          # Supertrend with ATR14 x 3
            hl2 = (b["h"] + b["l"]) / 2
            up, dn = hl2 + 3 * a, hl2 - 3 * a
            pc = prev["c"] if prev else b["c"]
            st_up = up if st_up is None or up < st_up or pc > st_up else st_up
            st_dn = dn if st_dn is None or dn > st_dn or pc < st_dn else st_dn
            st_prev = st_dir
            st_dir = 1 if b["c"] > st_up else -1 if b["c"] < st_dn else st_dir
        else:
            st_prev = st_dir
        if b["end"].time() == dtime(10, 30) and b.get("d_open"):
            f60 = b["c"] / b["d_open"] - 1
        b.update(ema12=e12[i], ema26=e26[i], ema20=e20[i], macd_h=macd[i] - sig[i],
                 macd_h_prev=(macd[i - 1] - sig[i - 1]) if i else None,
                 ema_x=b["ema9"] - b["ema21"], ema_x_prev=(prev["ema9"] - prev["ema21"]) if prev else None,
                 bb_mid=mid, bw=bw, bw_rank=rank,
                 hh20=max(x["h"] for x in bars[i - 20:i]) if i >= 20 else None,
                 ll20=min(x["l"] for x in bars[i - 20:i]) if i >= 20 else None,
                 hh10=max(x["h"] for x in bars[i - 10:i]) if i >= 10 else None,
                 ll10=min(x["l"] for x in bars[i - 10:i]) if i >= 10 else None,
                 pdh=pdh, pdl=pdl, day_hi=dh, day_lo=dl, vwap_sd=math.sqrt(max(var, 0.0)),
                 st_dir=st_dir, st_dir_prev=st_prev, f60=f60 if b["end"].time() > dtime(10, 30) else None)
        dh, dl = max(dh, b["h"]), min(dl, b["l"])
        if bw is not None:
            bw_hist.append(bw)
    return bars


add_v3_indicators = add_indicators  # backwards-compatible name


def spy_bar_at(spy: list[dict] | None, end: datetime) -> dict | None:
    """Last completed SPY bar of the same day with end <= `end`."""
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
    return s if s["day"] == end.date() else None


def spy_ok_at(spy, end):
    s = spy_bar_at(spy, end)
    return None if s is None else s["c"] > s["vwap"]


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
    max_gross: float = 1.0          # total position value / equity (shorts and >1x need margin)
    costs: Costs = field(default_factory=Costs)


V3Params = Params  # backwards-compatible name

COMMON = {"entry": "market", "limit_offset_atr": 0.0, "daily_trend": False, "rel_strength": False,
          "skip_lunch": False, "min_target_bps": 0.0, "max_atr": 0.015}


class Method:
    key = name = short = ""
    flatten = True
    DEFAULTS: dict = {}

    def __init__(self, spy=None, p: Params | None = None, **cfg):
        unknown = set(cfg) - set(COMMON) - set(self.DEFAULTS)
        if unknown:
            raise ValueError(f"{self.key}: unknown settings {sorted(unknown)}")
        self.cfg = {**COMMON, **self.DEFAULTS, **cfg}
        self.spy, self.p = spy, p or self.default_params()
        if "time_stop_min" in self.cfg:
            self.p.time_stop_min = self.cfg["time_stop_min"]
        if "rr" in self.cfg:
            self.p.rr = self.cfg["rr"]
        if "max_entries_per_day" in self.cfg:
            self.p.max_entries_per_day = self.cfg["max_entries_per_day"]

    def default_params(self):
        return Params()

    # --- to implement in subclasses
    def setup(self, b, sb) -> tuple[bool, str]:
        raise NotImplementedError

    def levels(self, entry, b) -> tuple[float, float]:
        raise NotImplementedError

    # --- shared
    def window_end(self):
        return self.p.entry_end

    def check(self, b, sb=None) -> tuple[bool, str]:
        """Full entry decision for a completed bar `b`; `sb` is the SPY bar at the same time (or None)."""
        p, c = self.p, self.cfg
        self._side = "long"                    # setup() may switch it to "short"
        if b["n"] < p.warmup_bars or b["atr"] is None or b["vsma"] is None or b["rsi"] is None:
            return False, "warming up"
        t = b["end"].time()
        if not (p.entry_start <= t <= self.window_end()):
            return False, f"outside {p.entry_start:%H:%M}–{self.window_end():%H:%M} entry window"
        if c["skip_lunch"] and LUNCH[0] < t <= LUNCH[1]:
            return False, "lunch hours"
        atrp = b["atr"] / b["c"]
        if not (0.0008 <= atrp <= c["max_atr"]):
            return False, f"ATR {atrp*100:.2f}% out of range"
        ok, why = self.setup(b, sb)            # may set self._side = "short"
        if not ok:
            return False, why
        long_ = self._side == "long"
        if c["daily_trend"] and b["dtrend"] is (not long_):
            return False, "daily trend down (prev close < 20-day avg)" if long_ else "daily trend up (no short)"
        if c["rel_strength"] and sb is not None and b["day_ret"] is not None and sb.get("day_ret") is not None \
                and ((b["day_ret"] <= sb["day_ret"]) if long_ else (b["day_ret"] >= sb["day_ret"])):
            return False, "weaker than SPY today" if long_ else "stronger than SPY today (no short)"
        if c["min_target_bps"]:
            stop, target = self.levels_side(b["c"], b, self._side)
            if abs(target - b["c"]) / b["c"] * 1e4 < c["min_target_bps"]:
                return False, f"target < {c['min_target_bps']:.0f} bps"
        return True, "signal"

    allowed: dict | None = None   # optional {date: set(symbols)} — e.g. today's top picks

    def entry(self, b, sym=None):
        return self.decide(b, sym) is not None

    def decide(self, b, sym=None):
        """'long' / 'short' when the completed bar `b` is an entry signal, else None."""
        if self.allowed is not None and sym not in self.allowed.get(b["day"], ()):
            return None
        sb = spy_bar_at(self.spy, b["end"])
        self._side = "long"
        ok, _ = self.check(b, sb)
        return self._side if ok else None

    def order(self, b, side):
        """How to enter on the next bars: ("market", None) | ("limit", px) | ("stop", trigger)."""
        lim = self.limit_price(b)
        if lim is None:
            return ("market", None)
        return ("limit", lim if side == "long" else b["c"] + self.cfg["limit_offset_atr"] * b["atr"])

    def levels_side(self, entry, b, side):
        if side == "long":
            return self.levels(entry, b)
        raise NotImplementedError(f"{self.key} has no short levels")

    def limit_price(self, b):
        """Limit for the next bar, or None for a market entry."""
        if self.cfg["entry"] != "limit":
            return None
        return b["c"] - self.cfg["limit_offset_atr"] * b["atr"]

    def size(self, equity, cash, entry, stop):
        """Shares: risk_pct of equity at risk, capped per position and by `cash` (available notional)."""
        p, d = self.p, abs(entry - stop)
        if d <= 0:
            return 0
        return max(0, int(math.floor(min(equity * p.risk_pct / d, equity * p.max_notional_pct / entry,
                                         max(0.0, cash) / entry))))

    def exit_signal(self, b, pos):
        if self.p.time_stop_min and b["end"] - pos["t0"] >= timedelta(minutes=self.p.time_stop_min):
            return "time"
        if self.flatten and b["end"].time() >= self.p.flatten_at:
            return "eod"
        return None

    def describe(self):
        return {k: v for k, v in self.cfg.items()}


class V3(Method):
    key, name, short = "v3", "v3 · VWAP trend pullback", "VWAP pullback"
    DEFAULTS = {"rr": 2.0, "time_stop_min": 60, "rsi_lo": 45, "rsi_hi": 70, "vol_mult": 1.0}

    def setup(self, b, sb):
        c = self.cfg
        if sb is not None and sb["c"] <= sb["vwap"]:
            return False, "market filter: SPY below VWAP"
        if b["c"] <= b["vwap"]:
            return False, "below VWAP"
        if b["ema9"] <= b["ema21"]:
            return False, "no uptrend (EMA9 ≤ EMA21)"
        if b["l"] > max(b["ema21"], b["vwap"]) + 0.25 * b["atr"]:
            return False, "no pullback to EMA21/VWAP"
        if not (b["c"] > b["ema9"] and b["c"] > b["o"]):
            return False, "no bullish resumption bar"
        if not (c["rsi_lo"] <= b["rsi"] <= c["rsi_hi"]):
            return False, f"RSI {b['rsi']:.0f} outside {c['rsi_lo']}–{c['rsi_hi']}"
        if b["v"] < c["vol_mult"] * b["vsma"]:
            return False, "volume below average"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        d = min(max(entry - b["l"] + 0.1 * a, 0.75 * a), 1.5 * a)
        return entry - d, entry + self.p.rr * d


class ORB(Method):
    key, name, short = "orb", "ORB · opening-range breakout", "Opening range"
    DEFAULTS = {"rr": 2.0, "time_stop_min": 120, "max_entries_per_day": 1, "or_min": 30, "end": "12:00",
                "vol_mult": 1.2, "stop": "mid", "shorts": False}

    def window_end(self):
        h, m = map(int, self.cfg["end"].split(":"))
        return dtime(h, m)

    def setup(self, b, sb):
        c, m = self.cfg, self.cfg["or_min"]
        if b["end"].time() <= OR_ENDS[m] or m not in b["orh"]:
            return False, "no opening range yet"
        hi, lo = b["orh"][m], b["orl"][m]
        rng = (hi - lo) / b["c"]
        if not (0.003 <= rng <= 0.03):
            return False, f"opening range {rng*100:.1f}% out of 0.3–3%"
        if b["v"] < c["vol_mult"] * b["vsma"]:
            return False, f"breakout volume < {c['vol_mult']}× avg"
        if b["c"] > hi and (b["prev_c"] or 0) <= hi:
            if sb is not None and sb["c"] <= sb["vwap"]:
                return False, "market filter: SPY below VWAP"
            if b["c"] <= b["vwap"]:
                return False, "below VWAP"
            return True, "signal"
        if c["shorts"] and b["c"] < lo and (b["prev_c"] or 1e18) >= lo:
            if sb is not None and sb["c"] >= sb["vwap"]:
                return False, "market filter: SPY above VWAP (no short)"
            if b["c"] >= b["vwap"]:
                return False, "above VWAP (no short)"
            self._side = "short"
            return True, "signal"
        return False, "no fresh breakout of the opening range"

    def levels(self, entry, b):
        return self.levels_side(entry, b, "long")

    def levels_side(self, entry, b, side):
        a, m = b["atr"], self.cfg["or_min"]
        hi, lo = b["orh"][m], b["orl"][m]
        mid = (hi + lo) / 2
        ref = mid if self.cfg["stop"] == "mid" else (lo if side == "long" else hi)
        d = min(max(abs(entry - ref), 0.5 * a), 1.5 * a if self.cfg["stop"] == "mid" else 3 * a)
        return (entry - d, entry + self.p.rr * d) if side == "long" else (entry + d, entry - self.p.rr * d)


class MeanReversion(Method):
    key, name, short = "mr", "MR · RSI(2) pullback in uptrend", "RSI(2) reversion"
    DEFAULTS = {"time_stop_min": 45, "rsi2_max": 10, "stop_atr": 1.5, "target_atr": 1.5, "exit_ema5": True,
                "above_prev_close": True}

    def setup(self, b, sb):
        c = self.cfg
        if b["rsi2"] is None or b["ema50"] is None:
            return False, "warming up"
        if b["c"] <= b["ema50"]:
            return False, "below EMA50 (no uptrend)"
        if c["above_prev_close"] and b["prev_close"] and b["c"] <= b["prev_close"]:
            return False, "below prior close"
        if b["rsi2"] >= c["rsi2_max"]:
            return False, f"RSI(2) {b['rsi2']:.0f} not < {c['rsi2_max']}"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        return entry - self.cfg["stop_atr"] * a, entry + self.cfg["target_atr"] * a

    def exit_signal(self, b, pos):
        why = super().exit_signal(b, pos)
        if why:
            return why
        if self.cfg["exit_ema5"] and b["end"] > pos["t0"] + timedelta(minutes=5) and b["c"] > b["ema5"]:
            return "signal"
        return None


class LegacyV2(Method):
    key, name, short = "v2", "v2 · legacy BB/RSI scalper", "Legacy v2"
    flatten = False

    def default_params(self):
        return Params(max_entries_per_day=10**6, cooldown_min=0, daily_loss_halt=-1.0, time_stop_min=0,
                      warmup_bars=21)

    def check(self, b, sb=None):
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


class LateMomentum(Method):
    """Intraday momentum (Gao, Han, Li & Zhou, 2018): the market's first-30-minute return predicts its
    last-30-minute return. Buy at 15:30 when SPY (and the stock) are up over the first 30 minutes; sell at the
    close. One trade per symbol per day, ~30 minutes long."""
    key, name, short = "ldm", "LDM · late-day momentum", "Late-day momentum"
    DEFAULTS = {"spy_thr": 0.0, "need_stock": True, "need_late": False, "max_entries_per_day": 1, "stop_atr": 3.0}

    def default_params(self):
        return Params(entry_start=dtime(15, 30), entry_end=dtime(15, 30), flatten_at=dtime(16, 0),
                      time_stop_min=0, max_entries_per_day=1, max_notional_pct=0.25)

    def setup(self, b, sb):
        c = self.cfg
        if sb is None or sb.get("f30") is None:
            return False, "no SPY first-30-minute return"
        if sb["f30"] <= c["spy_thr"]:
            return False, f"SPY first 30 min {sb['f30']*100:+.2f}% ≤ {c['spy_thr']*100:.2f}%"
        if c["need_stock"] and (b["f30"] is None or b["f30"] <= 0):
            return False, "stock not up in first 30 min"
        if c["need_late"] and (b["c1500"] is None or b["c"] <= b["c1500"]):
            return False, "no 15:00–15:30 follow-through"
        return True, "signal"

    def levels(self, entry, b):
        a = b["atr"]
        return entry - self.cfg["stop_atr"] * a, entry + 10 * a     # wide target: the plan is to exit at the close


class StocksInPlayORB(Method):
    """5-minute opening-range breakout on "stocks in play" (Zarattini, Barbon & Aziz, 2024): each day trade only the
    stocks whose first 5-minute volume is unusually high versus their last 14 days; go in the direction of that
    first candle with a stop-entry at its high (long) or low (short); stop at a fraction of the 14-day daily ATR;
    hold to the close. Use `in_play(series)` as `allowed` to pick the day's top-N by relative opening volume."""
    key, name, short = "sip", "SIP · 5-min ORB on stocks in play", "Stocks in play"
    DEFAULTS = {"top": 10, "rvol_min": 1.0, "stop_datr": 0.10, "rr": 0.0, "shorts": True, "spy_align": False,
                "max_entries_per_day": 1}

    def default_params(self):
        return Params(entry_start=dtime(9, 35), entry_end=dtime(9, 35), flatten_at=dtime(16, 0), time_stop_min=0,
                      max_entries_per_day=1, max_positions=10, max_notional_pct=0.25, risk_pct=0.01, max_gross=1.0)

    def check(self, b, sb=None):
        c = self.cfg
        if not b.get("first"):
            return False, "not the opening 5-minute bar"
        if b.get("datr") is None or b.get("f5_rvol") is None:
            return False, "warming up"
        if b["f5_rvol"] < c["rvol_min"]:
            return False, f"opening volume {b['f5_rvol']:.1f}× < {c['rvol_min']}×"
        d = (b["c"] > b["o"]) - (b["c"] < b["o"])
        if d == 0:
            return False, "flat opening candle"
        if d < 0 and not c["shorts"]:
            return False, "bearish opening candle (long-only)"
        if c["spy_align"] and sb is not None and sb.get("f5"):
            if ((sb["f5"]["c"] > sb["f5"]["o"]) - (sb["f5"]["c"] < sb["f5"]["o"])) != d:
                return False, "against SPY's opening candle"
        self._side = "long" if d > 0 else "short"
        return True, "signal"

    def order(self, b, side):
        return ("stop", b["h"] if side == "long" else b["l"])

    def levels(self, entry, b):
        return self.levels_side(entry, b, "long")

    def levels_side(self, entry, b, side):
        d = self.cfg["stop_datr"] * b["datr"]
        far = self.cfg["rr"] * d if self.cfg["rr"] else 100 * d      # rr = 0: no target, exit at the close
        return (entry - d, entry + far) if side == "long" else (entry + d, entry - far)


class NoiseMomentum(Method):
    """Intraday momentum beyond the "noise area" (Zarattini, Aziz & Barbon, 2024, "Beat the Market"). For each time
    of day, the noise area is the day's reference price (max/min of today's open and yesterday's close) ± the
    average absolute move from the open at that time over the last N days. Only at fixed checkpoints (every 30
    minutes from 10:00): price above the upper bound -> long, below the lower bound -> short. Exit at a checkpoint
    when price falls back inside — below max(upper bound, VWAP) for a long, above min(lower bound, VWAP) for a short
    — and always at the close. Few, longer trades in the most liquid ETFs, so costs stay small next to the move."""
    key, name, short = "nm", "NM · noise-area momentum (SPY)", "Noise-area momentum"
    DEFAULTS = {"syms": ["SPY"], "lookback": 14, "band": 1.0, "every": 30, "shorts": True,
                "max_entries_per_day": 6, "vwap_trail": True}

    def default_params(self):
        n = len(self.cfg["syms"])
        return Params(entry_start=dtime(10, 0), entry_end=dtime(15, 30), flatten_at=dtime(16, 0), time_stop_min=0,
                      max_entries_per_day=self.cfg["max_entries_per_day"], max_positions=n,
                      max_notional_pct=round(0.99 / n, 4), risk_pct=1.0, cooldown_min=0, warmup_bars=0,
                      daily_loss_halt=-1.0, max_gross=1.0)

    def bounds(self, b):
        nz, pc = (b.get("nz") or {}).get(self.cfg["lookback"]), b.get("prev_close")
        if nz is None or pc is None or b.get("d_open") is None:
            return None
        w = self.cfg["band"] * nz
        return max(b["d_open"], pc) * (1 + w), min(b["d_open"], pc) * (1 - w)

    def checkpoint(self, b):
        t = b["end"].time()
        return (t.hour * 60 + t.minute - 570) % self.cfg["every"] == 0

    def decide(self, b, sym=None):
        if sym is not None and sym not in self.cfg["syms"]:
            return None
        return super().decide(b, sym)

    def check(self, b, sb=None):
        t = b["end"].time()
        if not (self.p.entry_start <= t <= self.p.entry_end) or not self.checkpoint(b):
            return False, "not a checkpoint"
        bd = self.bounds(b)
        if bd is None:
            return False, "warming up (noise area needs history)"
        up, lo = bd
        if b["c"] > up:
            self._side = "long"
            return True, "signal"
        if self.cfg["shorts"] and b["c"] < lo:
            self._side = "short"
            return True, "signal"
        return False, "inside the noise area"

    def levels(self, entry, b):
        return self.levels_side(entry, b, "long")

    def levels_side(self, entry, b, side):      # disaster stop only; the real exit is the checkpoint rule
        return (entry * 0.95, entry * 1.5) if side == "long" else (entry * 1.05, entry * 0.5)

    def size(self, equity, cash, entry, stop):
        p = self.p
        return max(0, int(math.floor(min(equity * p.max_notional_pct, max(0.0, cash)) / entry)))

    def exit_signal(self, b, pos):
        if not self.checkpoint(b):
            return None
        bd = self.bounds(b)
        if bd is None:
            return None
        up, lo = bd
        trail = self.cfg["vwap_trail"]
        if pos["side"] == "long" and b["c"] < (max(up, b["vwap"]) if trail else up):
            return "back in noise"
        if pos["side"] == "short" and b["c"] > (min(lo, b["vwap"]) if trail else lo):
            return "back in noise"
        return None


# ================================================================ 2026 benchmark methods (research.py --bench)
class Rule(Method):
    """Shared base for the benchmark methods: long and short, market entry at the next open, stop = `stop_atr` x ATR,
    target = `rr` x stop (0 = none), a method-specific signal exit, flat by `flatten_at`."""
    DEFAULTS = {"stop_atr": 1.5, "rr": 0.0, "shorts": True, "max_entries_per_day": 3}
    START, END, FLATTEN = dtime(9, 45), dtime(15, 30), dtime(15, 50)

    def default_params(self):
        return Params(entry_start=self.START, entry_end=self.END, flatten_at=self.FLATTEN, time_stop_min=0,
                      max_entries_per_day=self.cfg["max_entries_per_day"], cooldown_min=15, max_positions=5,
                      max_notional_pct=0.20, risk_pct=0.005, warmup_bars=60)

    def go(self, side):
        if side == "short" and not self.cfg["shorts"]:
            return False, "short signal (long-only)"
        self._side = side
        return True, "signal"

    def levels(self, entry, b):
        return self.levels_side(entry, b, "long")

    def levels_side(self, entry, b, side):
        d = self.cfg["stop_atr"] * b["atr"]
        t = self.cfg["rr"] * d if self.cfg["rr"] else 50 * d
        return (entry - d, entry + t) if side == "long" else (entry + d, entry - t)

    def exit_rule(self, b, side) -> bool:
        return False

    def exit_signal(self, b, pos):
        why = super().exit_signal(b, pos)
        if why:
            return why
        return "signal" if b["end"] > pos["t0"] + timedelta(minutes=5) and self.exit_rule(b, pos.get("side", "long")) else None


class VWAPTrend(Rule):
    """Zarattini & Aziz (2023), "VWAP: the Holy Grail for day trading systems": long above VWAP, short below,
    exit when price crosses back."""
    key, name, short = "vwt", "VWT · VWAP trend", "VWAP trend"
    DEFAULTS = {**Rule.DEFAULTS, "stop_atr": 2.0, "max_entries_per_day": 4}

    def setup(self, b, sb):
        if b["prev_c"] is None:
            return False, "warming up"
        if b["c"] > b["vwap"] and b["prev_c"] <= b["vwap"]:
            return self.go("long")
        if b["c"] < b["vwap"] and b["prev_c"] >= b["vwap"]:
            return self.go("short")
        return False, "no VWAP cross"

    def exit_rule(self, b, side):
        return b["c"] < b["vwap"] if side == "long" else b["c"] > b["vwap"]


class GapAndGo(Rule):
    """Gap continuation: a >= 2% gap whose first 5-minute candle closes in the gap's direction on high opening volume;
    stop beyond that candle, hold to the close."""
    key, name, short = "gapgo", "GAP-GO · gap and go", "Gap and go"
    DEFAULTS = {**Rule.DEFAULTS, "gap": 0.02, "rvol": 1.5, "max_entries_per_day": 1}
    START, END = dtime(9, 35), dtime(9, 35)

    def setup(self, b, sb):
        f5, pc = b.get("f5"), b["prev_close"]
        if not b.get("first") or not pc or b.get("f5_rvol") is None:
            return False, "not the opening bar"
        gap = b["o"] / pc - 1
        if abs(gap) < self.cfg["gap"] or b["f5_rvol"] < self.cfg["rvol"]:
            return False, "no qualifying gap"
        if gap > 0 and b["c"] > b["o"]:
            return self.go("long")
        if gap < 0 and b["c"] < b["o"]:
            return self.go("short")
        return False, "first candle against the gap"

    def levels_side(self, entry, b, side):
        d = max(entry - b["l"], 0.5 * b["atr"]) if side == "long" else max(b["h"] - entry, 0.5 * b["atr"])
        return (entry - d, entry + 50 * d) if side == "long" else (entry + d, entry - 50 * d)


class GapFade(Rule):
    """Gap fill: a 1–4% gap whose first candle reverses is faded back toward yesterday's close (target)."""
    key, name, short = "gapfade", "GAP-FADE · gap fill", "Gap fade"
    DEFAULTS = {**Rule.DEFAULTS, "gap_min": 0.01, "gap_max": 0.04, "max_entries_per_day": 1}
    START, END = dtime(9, 35), dtime(9, 35)

    def setup(self, b, sb):
        pc = b["prev_close"]
        if not b.get("first") or not pc:
            return False, "not the opening bar"
        gap = b["o"] / pc - 1
        if not (self.cfg["gap_min"] <= abs(gap) <= self.cfg["gap_max"]):
            return False, "gap out of range"
        if gap > 0 and b["c"] < b["o"]:
            return self.go("short")
        if gap < 0 and b["c"] > b["o"]:
            return self.go("long")
        return False, "first candle continues the gap"

    def levels_side(self, entry, b, side):
        pc, d = b["prev_close"], 1.5 * b["atr"]
        return (entry - d, max(pc, entry + 0.5 * d)) if side == "long" else (entry + d, min(pc, entry - 0.5 * d))


class BollingerReversion(Rule):
    """Bollinger mean reversion: close outside the 20-bar 2-sigma band with RSI(14) stretched, in the direction of
    the daily trend; exit at the middle band."""
    key, name, short = "bbmr", "BB-MR · Bollinger reversion", "Bollinger reversion"
    DEFAULTS = {**Rule.DEFAULTS, "rsi_lo": 30, "rsi_hi": 70}

    def setup(self, b, sb):
        if b["bbl"] is None:
            return False, "warming up"
        if b["c"] < b["bbl"] and b["rsi"] < self.cfg["rsi_lo"] and b["dtrend"] is not False:
            return self.go("long")
        if b["c"] > b["bbu"] and b["rsi"] > self.cfg["rsi_hi"] and b["dtrend"] is not True:
            return self.go("short")
        return False, "inside the bands"

    def exit_rule(self, b, side):
        return b["bb_mid"] is not None and (b["c"] >= b["bb_mid"] if side == "long" else b["c"] <= b["bb_mid"])


class Squeeze(Rule):
    """Bollinger squeeze breakout: bandwidth in its lowest 20% of the last 120 bars, then a close outside the band;
    exit back through the middle band."""
    key, name, short = "squeeze", "SQZ · Bollinger squeeze breakout", "Squeeze breakout"
    DEFAULTS = {**Rule.DEFAULTS, "rank": 0.2}

    def setup(self, b, sb):
        if b["bw_rank"] is None or b["bw_rank"] > self.cfg["rank"]:
            return False, "no squeeze"
        if b["c"] > b["bbu"]:
            return self.go("long")
        if b["c"] < b["bbl"]:
            return self.go("short")
        return False, "no breakout"

    def exit_rule(self, b, side):
        return b["bb_mid"] is not None and (b["c"] < b["bb_mid"] if side == "long" else b["c"] > b["bb_mid"])


class MACDCross(Rule):
    """MACD(12,26,9) signal-line cross with the EMA50 and VWAP on the same side; exit on the opposite cross."""
    key, name, short = "macd", "MACD · signal-line cross", "MACD cross"

    def setup(self, b, sb):
        if b["macd_h_prev"] is None or b["ema50"] is None:
            return False, "warming up"
        if b["macd_h"] > 0 >= b["macd_h_prev"] and b["c"] > b["ema50"] and b["c"] > b["vwap"]:
            return self.go("long")
        if b["macd_h"] < 0 <= b["macd_h_prev"] and b["c"] < b["ema50"] and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "no MACD cross"

    def exit_rule(self, b, side):
        return b["macd_h"] < 0 if side == "long" else b["macd_h"] > 0


class EMACross(Rule):
    """EMA 9/21 cross on the VWAP side of the trade; exit on the opposite cross."""
    key, name, short = "ema", "EMA · 9/21 cross", "EMA cross"

    def setup(self, b, sb):
        if b["ema_x_prev"] is None:
            return False, "warming up"
        if b["ema_x"] > 0 >= b["ema_x_prev"] and b["c"] > b["vwap"]:
            return self.go("long")
        if b["ema_x"] < 0 <= b["ema_x_prev"] and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "no EMA cross"

    def exit_rule(self, b, side):
        return b["ema_x"] < 0 if side == "long" else b["ema_x"] > 0


class Donchian(Rule):
    """Intraday Donchian breakout: close beyond the prior 20-bar extreme on the VWAP side; trail on the 10-bar
    opposite extreme."""
    key, name, short = "donch", "DON · Donchian 20-bar breakout", "Donchian breakout"

    def setup(self, b, sb):
        if b["hh20"] is None:
            return False, "warming up"
        if b["c"] > b["hh20"] and b["c"] > b["vwap"]:
            return self.go("long")
        if b["c"] < b["ll20"] and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "inside the channel"

    def exit_rule(self, b, side):
        return b["c"] < b["ll10"] if side == "long" else b["c"] > b["hh10"]


class VWAPReversion(Rule):
    """VWAP deviation fade: price more than 2 volume-weighted standard deviations from VWAP after 10:00 -> trade
    back toward VWAP; exit at VWAP."""
    key, name, short = "vwapz", "VWAP-Z · VWAP band reversion", "VWAP reversion"
    DEFAULTS = {**Rule.DEFAULTS, "z": 2.0}
    START = dtime(10, 0)

    def setup(self, b, sb):
        sd = b["vwap_sd"]
        if not sd:
            return False, "no VWAP bands yet"
        z = (b["c"] - b["vwap"]) / sd
        if z < -self.cfg["z"]:
            return self.go("long")
        if z > self.cfg["z"]:
            return self.go("short")
        return False, f"z {z:+.1f} inside ±{self.cfg['z']}"

    def exit_rule(self, b, side):
        return b["c"] >= b["vwap"] if side == "long" else b["c"] <= b["vwap"]


class OpeningDrive(Rule):
    """First-hour momentum: at 10:30, a move from the open larger than half the daily ATR, with price on the same
    side of VWAP, is joined and held to the close (stop at the day's open)."""
    key, name, short = "drive", "DRIVE · first-hour momentum", "Opening drive"
    DEFAULTS = {**Rule.DEFAULTS, "k": 0.5, "max_entries_per_day": 1}
    START, END = dtime(10, 35), dtime(10, 35)

    def setup(self, b, sb):
        if b["f60"] is None or b["datr"] is None or not b["prev_close"]:
            return False, "no first-hour return yet"
        thr = self.cfg["k"] * b["datr"] / b["prev_close"]
        if b["f60"] > thr and b["c"] > b["vwap"]:
            return self.go("long")
        if b["f60"] < -thr and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "first hour too quiet"

    def levels_side(self, entry, b, side):
        d = max(abs(entry - b["d_open"]), 0.5 * b["atr"])
        return (entry - d, entry + 50 * d) if side == "long" else (entry + d, entry - 50 * d)


class RelativeStrength(Rule):
    """Intraday relative strength: a stock more than 1% ahead of (behind) SPY since yesterday's close, above (below)
    its VWAP while SPY is too, is bought (shorted) and held to the close."""
    key, name, short = "rs", "RS · relative strength vs SPY", "Relative strength"
    DEFAULTS = {**Rule.DEFAULTS, "edge": 0.01, "max_entries_per_day": 1}
    START, END = dtime(10, 0), dtime(14, 0)

    def setup(self, b, sb):
        if sb is None or b["day_ret"] is None or sb.get("day_ret") is None:
            return False, "no SPY reference"
        d = b["day_ret"] - sb["day_ret"]
        if d > self.cfg["edge"] and b["c"] > b["vwap"] and sb["c"] > sb["vwap"]:
            return self.go("long")
        if d < -self.cfg["edge"] and b["c"] < b["vwap"] and sb["c"] < sb["vwap"]:
            return self.go("short")
        return False, "no relative-strength edge"


class PriorDayBreakout(Rule):
    """Break of yesterday's high (low) on above-average volume, on the VWAP side; 1.5 ATR stop, 2R target."""
    key, name, short = "pdh", "PDH · prior-day high/low break", "Prior-day breakout"
    DEFAULTS = {**Rule.DEFAULTS, "rr": 2.0, "vol_mult": 1.2, "max_entries_per_day": 1}

    def setup(self, b, sb):
        if b["pdh"] is None or b["prev_c"] is None:
            return False, "no prior day"
        if b["v"] < self.cfg["vol_mult"] * b["vsma"]:
            return False, "volume below average"
        if b["c"] > b["pdh"] >= b["prev_c"] and b["c"] > b["vwap"]:
            return self.go("long")
        if b["c"] < b["pdl"] <= b["prev_c"] and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "no fresh prior-day break"


class Keltner(Rule):
    """Keltner channel breakout: close beyond EMA20 ± 2 ATR; exit back through the EMA20."""
    key, name, short = "kelt", "KC · Keltner breakout", "Keltner breakout"

    def setup(self, b, sb):
        if b["ema20"] is None:
            return False, "warming up"
        if b["c"] > b["ema20"] + 2 * b["atr"]:
            return self.go("long")
        if b["c"] < b["ema20"] - 2 * b["atr"]:
            return self.go("short")
        return False, "inside the channel"

    def exit_rule(self, b, side):
        return b["c"] < b["ema20"] if side == "long" else b["c"] > b["ema20"]


class Supertrend(Rule):
    """Supertrend (ATR14 x 3) flip: enter on a flip in the VWAP direction, exit on the opposite flip."""
    key, name, short = "st", "ST · Supertrend flip", "Supertrend"
    DEFAULTS = {**Rule.DEFAULTS, "stop_atr": 3.0}

    def setup(self, b, sb):
        if b["st_dir"] == 1 and b["st_dir_prev"] == -1 and b["c"] > b["vwap"]:
            return self.go("long")
        if b["st_dir"] == -1 and b["st_dir_prev"] == 1 and b["c"] < b["vwap"]:
            return self.go("short")
        return False, "no flip"

    def exit_rule(self, b, side):
        return b["st_dir"] == -1 if side == "long" else b["st_dir"] == 1


BENCH_NEW = (VWAPTrend, GapAndGo, GapFade, BollingerReversion, Squeeze, MACDCross, EMACross, Donchian, VWAPReversion,
             OpeningDrive, RelativeStrength, PriorDayBreakout, Keltner, Supertrend)


def in_play(series: dict, top: int = 10, rvol_min: float = 0.0) -> dict:
    """{day: set(symbols)}: the `top` symbols by relative opening-bar volume that day (known at 9:35)."""
    by_day = {}
    for s, bars in series.items():
        for b in bars:
            if b.get("first") and b.get("f5_rvol") is not None and b["f5_rvol"] >= rvol_min:
                by_day.setdefault(b["day"], []).append((b["f5_rvol"], s))
    return {d: {s for _, s in sorted(rows, reverse=True)[:top]} for d, rows in by_day.items()}


METHODS = {m.key: m for m in (V3, ORB, MeanReversion, LegacyV2, LateMomentum, StocksInPlayORB, NoiseMomentum,
                               *BENCH_NEW)}
LIVE_METHODS = ("v3", "orb", "mr", "ldm")
# Improved settings per method, chosen by research.py on the first 2/3 of the year (Dec 24 2025 – Aug 20 2026)
# by in-sample Sharpe after costs, then checked on the unseen last 1/3 (Aug 21 – Dec 18 2026).
# Out-of-sample net, original -> improved:  v3 -5.18% -> -1.10%   orb -0.71% -> -0.19%   mr -5.61% -> -1.36%
# (SPY buy & hold over the same out-of-sample window: -5.09%.)
IMPROVED: dict[str, dict] = {
    "v3": {"entry": "limit", "daily_trend": True, "rel_strength": True, "rr": 3.0, "time_stop_min": 120,
           "skip_lunch": True},
    "orb": {"daily_trend": True, "rel_strength": True},
    "mr": {"entry": "limit", "daily_trend": True, "rsi2_max": 5, "min_target_bps": 30},
    "ldm": {"daily_trend": True},   # best LDM variant in-sample (+0.60%), still -2.91% out-of-sample: not used live
}
# 20-method benchmark (research.py --bench, Dec 22 2026): the day's top-10 trending stocks (Day-trade picks from the
# previous close), default settings, 3 bps per side. Ranked by in-sample Sharpe, the top 5 run live (trader.DEFAULT):
#                         IS net (gross)       OOS net        note
#   gapgo  gap and go     +2.53% (+3.11%)      -0.71%
#   orb    ORB improved   +0.14% (+0.92%)      -0.52%
#   ldm    late-day mom.  -0.93% (+3.74%)      -4.64%         loses in-sample after costs
#   v3     VWAP pullback  -1.62% (-0.46%)      -1.28%         loses in-sample
#   pdh    prior-day brk  -2.67% (+1.18%)      -2.48%         loses in-sample after costs
# Only 2 of 20 were positive in-sample and none in both periods; on SPY/QQQ/IWM 2 of 20 in-sample, 1 in both (v3,
# ~+0.1%). Fast methods (VWAP trend, MACD, EMA, Donchian, Keltner) are positive before costs but trade 2,000–3,700
# times in 8 months, so the 6 bps round trip turns +3–8% gross into -16% to -39% net.
# Noise-area momentum (research.py --nm, Dec 22 2026; SPY/QQQ, same split and costs): every one of 10 variants lost
# in-sample (SPY -11.5% net / -2.4% gross; QQQ -3.2% / +5.5%), so none is adopted. QQQ was +6.0% out-of-sample,
# but choosing on that would be choosing on the test data. Live ORB stays the rule-based best (IS +1.21%, OOS -0.19%).
IMPROVED_LABEL = {"v3": "limit entry + trend & RS filters + 3R + no lunch",
                  "orb": "trend & relative-strength filters",
                  "mr": "limit entry + trend filter + RSI(2) < 5 + ≥30 bps target",
                  "ldm": "daily-trend filter"}
SPLIT = {"is": ("2025-12-24", "2026-08-20"), "oos": ("2026-08-21", "2026-12-18")}
# Live variant per method from research.py --improve (Dec 22 2026): bar size in minutes and settings on top of
# IMPROVED, each method's best variant by in-sample Sharpe (>= 30 trades). Trending stocks, 3 bps per side:
#                                       IS net (gross)       OOS net      base IS -> OOS
#   bbmr  15-min bars                   +3.92% (+9.03%)      -2.77%       -8.48% -> -5.00%
#   gapgo 5-min (unchanged)             +2.53% (+3.11%)      -0.71%
#   st    15-min + limit + trend/RS     +3.57% (+5.34%)      -2.37%      -11.59% -> -10.20%
#   v3    15-min                        +1.20% (+2.33%)      -2.01%       -1.62% -> -1.28%
#   ema   15-min + limit + trend/RS     +0.54% (+2.46%)      -2.07%      -16.22% -> -17.16%
# The levers cut losses (7 of 20 methods positive in-sample vs 2) but none is positive out-of-sample; the meta-label
# ML filter (AUC 0.58 out-of-sample) mostly removed trades. Not a source of margin on this data.
# Small-company bot (5-minute bars only; the ten newer companies with the busiest first 5 minutes against their own usual).
# research_smallday.py (Dec 24 2026; IS 2024-2025, OOS 2026; 8 daily lists x 20 methods, measured bid-ask spreads + 2 bps):
# NONE of 205 pairs made money in-sample, 0 were positive in both periods. These two lose least, because they trade
# rarely (about 2 trades every 3 sessions together). IS / OOS after costs: v3 -0.06% (grid pick: one entry a day) / -2.12%,
# orb +1.14% / -0.88% (only 90 in-sample trades, below the study's minimum of 100). The three methods used before
# (ldm, orb, drive on the holding list) made about -39%, -7%, -26% / -16%, -1%, -6%. The study's top pick (ema, +5.4% IS)
# lost 16% in 2026 and was vetoed.
SMALL_VARIANTS: dict[str, dict] = {
    "v3": {"tf": 5, "raw": True, "max_entries": 1, "cfg": dict(IMPROVED["v3"])},
    "orb": {"tf": 5, "raw": True, "cfg": dict(IMPROVED["orb"])},
}
LIVE_VARIANTS: dict[str, dict] = {
    "bbmr": {"tf": 15, "cfg": {}},
    "st": {"tf": 15, "cfg": {"entry": "limit", "daily_trend": True, "rel_strength": True}},
    "v3": {"tf": 15, "cfg": {}},
    "ema": {"tf": 15, "cfg": {"entry": "limit", "daily_trend": True, "rel_strength": True}},
}


def make(key, spy=None, improved=True, **override):
    cfg = {**(IMPROVED.get(key, {}) if improved else {}), **override}
    return METHODS[key](spy, **cfg)


# ================================================================ engine
def simulate(series: dict[str, list[dict]], strat: Method, capital: float = 100_000.0,
             days: tuple | None = None) -> dict:
    """Portfolio-level, event-driven simulation over all symbols' bars, long and short, with full costs.
    `days=(first, last)` restricts trading to that date range (indicators still use the full history).
    Entries: market (next open), limit (next bar must trade through) or stop (any later bar that day reaches the
    trigger; fills at the trigger or a worse open). Exits: stop (market) / target (limit) on each bar's range,
    stop assumed first; time / signal exits at the next open; intraday methods flat at the day's last close."""
    p, cm = strat.p, strat.p.costs
    at = {}
    for s, bars in series.items():
        for i, b in enumerate(bars):
            if days and not (days[0] <= b["day"] <= days[1]):
                continue
            b["last_of_day"] = i == len(bars) - 1 or bars[i + 1]["day"] != b["day"]
            at.setdefault(b["dt"], []).append((s, b))
    cash, pos, pend_in, pend_out = capital, {}, {}, {}
    last, trades, curve = {}, [], []
    day, day_eq, halted, entries, cool = None, capital, False, {}, {}
    tot = {"impact": 0.0, "fees": 0.0}
    n_limit_missed = 0
    sign = lambda q: 1 if q["side"] == "long" else -1

    def equity():
        return cash + sum(sign(q) * q["qty"] * last.get(s, q["ref_in"]) for s, q in pos.items())

    def gross():
        return sum(q["qty"] * last.get(s, q["ref_in"]) for s, q in pos.items())

    def open_pos(s, ref, b, sig, side, passive):
        nonlocal cash
        px = cm.buy_px(ref, passive) if side == "long" else cm.sell_px(ref, passive)
        stop, target = strat.levels_side(px, sig, side)
        if not ((stop < px < target) if side == "long" else (target < px < stop)):
            return
        eq = equity()
        room = cash if (side == "long" and p.max_gross <= 1) else eq * p.max_gross - gross()
        qty = strat.size(eq, room, px, stop)
        if qty <= 0:
            return
        fee = cm.fees(qty, px, side == "short")          # a short sale pays the SEC/FINRA sell-side fees
        cash += (-qty * px if side == "long" else qty * px) - fee
        tot["impact"] += qty * abs(px - ref)
        tot["fees"] += fee
        pos[s] = {"side": side, "qty": qty, "entry": px, "ref_in": ref, "stop": stop, "target": target,
                  "t0": b["dt"], "fee_in": fee}
        entries[s] = entries.get(s, 0) + 1

    def close_pos(s, ref, t, reason, passive=False):
        nonlocal cash
        q = pos.pop(s)
        if q["side"] == "long":
            px = cm.sell_px(ref, passive)
            fee = cm.fees(q["qty"], px, True)
            cash += q["qty"] * px - fee
            gross_, net = (ref - q["ref_in"]) * q["qty"], (px - q["entry"]) * q["qty"] - fee - q["fee_in"]
        else:
            px = cm.buy_px(ref, passive)
            fee = cm.fees(q["qty"], px, False)
            cash -= q["qty"] * px + fee
            gross_, net = (q["ref_in"] - ref) * q["qty"], (q["entry"] - px) * q["qty"] - fee - q["fee_in"]
        tot["impact"] += q["qty"] * abs(ref - px)
        tot["fees"] += fee
        risk = abs(q["entry"] - q["stop"]) * q["qty"]
        trades.append({"sym": s, "side": q["side"], "t0": q["t0"].isoformat(), "t1": t.isoformat(),
                       "entry": q["entry"], "exit": px, "qty": q["qty"], "gross": gross_, "pnl": net,
                       "cost": gross_ - net, "r": net / risk if risk > 0 else None, "reason": reason})
        if reason == "stop":
            cool[s] = t + timedelta(minutes=p.cooldown_min)

    for dt in sorted(at):
        if dt.date() != day:
            if day is not None:
                curve.append((day.isoformat(), equity()))
            day, day_eq, halted, entries = dt.date(), equity(), False, {}
        for s, b in at[dt]:
            if s in pend_out and s in pos:
                close_pos(s, b["o"], b["dt"], pend_out[s])
            pend_out.pop(s, None)
            if s in pend_in:
                sig, side, (kind, px) = pend_in[s]
                if sig["day"] != b["day"] or s in pos:
                    pend_in.pop(s)
                elif len(pos) >= p.max_positions:
                    if kind != "stop":
                        pend_in.pop(s)
                elif kind == "market":
                    pend_in.pop(s)
                    open_pos(s, b["o"], b, sig, side, False)
                elif kind == "limit":
                    pend_in.pop(s)
                    if (b["l"] < px) if side == "long" else (b["h"] > px):   # strictly traded through
                        open_pos(s, min(b["o"], px) if side == "long" else max(b["o"], px), b, sig, side, True)
                    else:
                        n_limit_missed += 1
                elif (b["h"] >= px) if side == "long" else (b["l"] <= px):   # stop entry triggered
                    pend_in.pop(s)
                    open_pos(s, max(b["o"], px) if side == "long" else min(b["o"], px), b, sig, side, False)
            if s in pos:
                q = pos[s]
                if q["side"] == "long":
                    if b["l"] <= q["stop"]:
                        close_pos(s, min(b["o"], q["stop"]), b["end"], "stop")
                    elif b["h"] >= q["target"]:
                        close_pos(s, max(b["o"], q["target"]), b["end"], "target", passive=True)
                else:
                    if b["h"] >= q["stop"]:
                        close_pos(s, max(b["o"], q["stop"]), b["end"], "stop")
                    elif b["l"] <= q["target"]:
                        close_pos(s, min(b["o"], q["target"]), b["end"], "target", passive=True)
            last[s] = b["c"]
        if not halted and equity() <= day_eq * (1 + p.daily_loss_halt):
            halted = True
        for s, b in at[dt]:
            if s in pos:
                why = strat.exit_signal(b, pos[s])
                if strat.flatten and b["last_of_day"]:
                    close_pos(s, b["c"], b["end"], "eod")
                elif why:
                    pend_out[s] = why
            elif b["last_of_day"]:
                pend_in.pop(s, None)
            elif (s not in pend_in and not halted and entries.get(s, 0) < p.max_entries_per_day
                  and cool.get(s, b["end"]) <= b["end"]):
                side = strat.decide(b, s)
                if side:
                    pend_in[s] = (b, side, strat.order(b, side))
    for s in list(pos):
        close_pos(s, last[s], datetime.now(ET), "end of test")
    if day is not None:
        curve.append((day.isoformat(), equity()))
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot, "limit_missed": n_limit_missed}


def buy_and_hold(bars: list[dict], costs: Costs, capital: float = 100_000.0, days: tuple | None = None) -> dict:
    """Benchmark: buy at the first open, hold, sell at the last close — same cost model."""
    if days:
        bars = [b for b in bars if days[0] <= b["day"] <= days[1]]
    if not bars:
        return {"trades": [], "curve": [], "capital": capital, "costs": {"impact": 0.0, "fees": 0.0}}
    px = costs.buy_px(bars[0]["o"])
    qty = int(capital // px)
    cash = capital - qty * px
    closes = {}
    for b in bars:
        closes[b["day"]] = b["c"]
    curve = [(d.isoformat(), cash + qty * c) for d, c in closes.items()]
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
            "exposure_days": len(rets), "exits": reasons, "limit_missed": res.get("limit_missed", 0)}
