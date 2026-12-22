"""Earnings-gap research: trade only the session that reacts to an earnings report (python research.py --earnings).

Events. Finnhub's free API gives each stock's last four quarterly EPS results (actual vs estimate) but only a month of
past announcement dates, so the reaction session is reconstructed from prices: for each reported quarter, the
session with the highest relative volume (vs its prior 20 days) 7–80 days after the quarter end. Every quarter yields
exactly one session (no threshold), so small reactions are kept as well as big ones. The surprise is public before
that session opens (reports come before the open or after the previous close), so using its sign is not look-ahead.
Without a Finnhub key the same volume rule runs on fixed calendar windows and only the gap direction is used.
EARN_IDENT: "volume" (default; hindsight: full-day volume), "gap" (largest opening gap; no hindsight but often not
the report day) or "news" (the first earnings headline's release time from Alpaca/Benzinga news — the real date,
no price or volume hindsight; the volume guess only narrows where to look, ±6 days).

Variants (declared before the run), costs 3 bps per side (slippage + half spread) on every fill:
  intraday, 5-minute bars of the event session, flat at the close
    gap_go      |gap| >= G, first 5-min candle agrees -> enter 9:35 in the gap direction, stop beyond that candle
    gap_go_sur  gap_go, only when the gap agrees with the EPS surprise
    o2c         enter 9:35 in the gap direction, no stop, exit at the close
    orb30       first break of the 9:30–10:00 range in the gap direction before 12:00, stop at the range middle
    fade        |gap| >= G and the first candle reverses -> trade against the gap, stop beyond the day's extreme
  multi-day (daily bars), the post-earnings drift
    drift_N     enter at the event session's close in the surprise (or gap) direction, exit at the close N sessions later
"""
from __future__ import annotations

import math
import os
import re
from datetime import date, datetime, time as dtime, timedelta, timezone

import strategy as S

LARGE_CAPS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "AVGO", "TSLA", "LLY", "JPM", "V", "UNH", "XOM", "MA", "COST",
    "HD", "PG", "JNJ", "WMT", "NFLX", "ABBV", "BAC", "CRM", "ORCL", "CVX", "KO", "MRK", "AMD", "PEP", "ADBE", "TMO",
    "LIN", "ACN", "MCD", "CSCO", "ABT", "WFC", "DHR", "QCOM", "GE", "INTU", "TXN", "IBM", "DIS", "AMGN", "CAT", "VZ",
    "PFE", "NOW", "PM", "CMCSA", "UNP", "ISRG", "SPGI", "NEE", "GS", "HON", "AMAT", "RTX", "LOW", "T", "BKNG", "UBER",
    "AXP", "BLK", "SYK", "MS", "PLD", "ELV", "SCHW", "BA", "DE", "C", "MDT", "LMT", "GILD", "ADP", "SBUX", "MU", "CB",
    "TMUS", "LRCX", "BMY", "MO", "SO", "ADI", "PANW", "KLAC", "DUK", "CI", "ICE", "ZTS", "SHW", "CME", "CL", "PYPL",
    "MDLZ", "USB", "TGT", "GM", "F", "INTC", "PLTR", "COP", "NKE"]
GAPS = (0.02, 0.04)
DRIFT_DAYS = (1, 3, 5, 10)
COST = 3e-4          # per side
POS = 0.10           # capital per trade in the portfolio curve (max 10 at once)


# ---------------------------------------------------------------- events
def finnhub_surprises(symbols):
    """{sym: [(period date, surprise sign)]} from Finnhub /stock/earnings (free: last 4 quarters)."""
    import fundamentals as F
    if not os.environ.get("FINNHUB_API_KEY"):
        return {}
    out = {}
    for s in symbols:
        try:
            rows = F._get("/stock/earnings", symbol=s) or []
        except Exception as e:
            print(f"finnhub {s}: {e}")
            continue
        out[s] = [(date.fromisoformat(r["period"]),
                   (1 if r["actual"] > r["estimate"] else -1 if r["actual"] < r["estimate"] else 0)
                   if r.get("actual") is not None and r.get("estimate") is not None else 0,
                   r.get("surprisePercent")) for r in rows if r.get("period")]
    return out


IDENT = os.environ.get("EARN_IDENT", "volume")   # how a quarter's reaction session is located (research)


def reaction_session(bars, lo, hi, ident=None):
    """The quarter's reaction session with lo < date <= hi: by "volume" (highest volume / prior-20-session average,
    known only after the close) or by "gap" (largest |open / previous close - 1|, known at the open — the check
    that the volume rule's hindsight does not drive the results)."""
    ident = ident or IDENT
    best, best_rv, best_key = None, 0.0, -1.0
    for i, b in enumerate(bars):
        if not (lo < b["d"] <= hi) or i < 20:
            continue
        avg = sum(x["v"] for x in bars[i - 20:i]) / 20
        rv = b["v"] / avg if avg else 0.0
        key = rv if ident == "volume" else abs(b["o"] / bars[i - 1]["c"] - 1)
        if key > best_key:
            best, best_rv, best_key = (i, b), rv, key
    return best, best_rv


EARN_RE = re.compile(r"\bQ[1-4]\b.{0,60}\b(EPS|Earnings|Results|Sales|Revenue)\b|"
                     r"\b(EPS|Earnings)\b.{0,40}\b(Beat|Beats|Miss|Misses|Estimate|Est\.?)\b|"
                     r"\b(Reports|Posts|Announces)\b.{0,40}\b(Quarter|Q[1-4])\b", re.I)


SEC_UA = os.environ.get("SEC_USER_AGENT") or "MarketPulse research (github.com/TongMaker/trending-stocks-dashboard)"


def _sec(url):
    import json
    import time
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "identity"})
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                time.sleep(0.15)                       # SEC fair access: well under 10 requests per second
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(1 + i)
    raise err


def edgar_releases(symbols):
    """{sym: [acceptance datetime (ET)]} of 8-K filings with Item 2.02 (Results of Operations) from SEC EDGAR."""
    tick = {v["ticker"]: v["cik_str"] for v in _sec("https://www.sec.gov/files/company_tickers.json").values()}
    out = {}
    for s in symbols:
        cik = tick.get(s.replace(".", "-"))
        if not cik:
            continue
        try:
            f = _sec(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")["filings"]["recent"]
        except Exception as e:
            print(f"edgar {s}: {e}")
            continue
        rel = []
        for form, acc, items in zip(f["form"], f["acceptanceDateTime"], f.get("items") or [""] * len(f["form"])):
            if form in ("8-K", "8-K/A") and "2.02" in (items or ""):
                # EDGAR's acceptanceDateTime is Eastern time despite the trailing Z
                rel.append(datetime.fromisoformat(acc.replace("Z", "")[:19]).replace(tzinfo=S.ET))
        out[s] = sorted(set(rel))
    return out


EDGAR: dict | None = None                       # filled by find_events when IDENT == "edgar"


def edgar_session(rel_times, bars, lo, hi):
    """(index, bar, release time) of the first release with lo < date <= hi: before 9:30 ET -> that session,
    after 16:00 -> the next session; filed during the session -> None (the release itself may have been earlier,
    so the open is not a clean pre-announcement price)."""
    for t in rel_times:
        if not (lo < t.date() <= hi):
            continue
        if dtime(9, 30) <= t.time() < dtime(16, 0) and t.weekday() < 5:
            return None
        day = t.date() if t.time() < dtime(9, 30) else t.date() + timedelta(days=1)
        for i, b in enumerate(bars):
            if b["d"] >= day:
                return i, b, t
        return None
    return None


MISSES: list | None = []          # research diagnostics: windows where no earnings headline matched


def news_session(sym, around, bars):
    """The reaction session from the first earnings headline (Alpaca/Benzinga news) within ±6 days of `around`:
    released before 9:30 ET -> that day's session; after 16:00 (or on a holiday/weekend) -> the next session; during
    the session -> skipped (no clean pre-open signal). Returns (index, bar, headline) or None."""
    import alpaca_api as A
    a = datetime(around.year, around.month, around.day, tzinfo=timezone.utc) - timedelta(days=6)
    items = A.news([sym], a.strftime("%Y-%m-%dT%H:%M:%SZ"), (a + timedelta(days=12)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    hits = [n for n in items if sym in (n.get("symbols") or []) and EARN_RE.search(n.get("headline") or "")]
    if not hits and MISSES is not None and len(MISSES) < 40:
        MISSES.append((sym, str(around), len(items), [n.get("headline", "")[:110] for n in items
                                                      if re.search(r"earn|eps|quarter|q[1-4]|result|guidance",
                                                                   n.get("headline", ""), re.I)][:4]))
    for n in hits:
        t = datetime.fromisoformat(n["created_at"].replace("Z", "+00:00")).astimezone(S.ET)
        if dtime(9, 30) <= t.time() < dtime(16, 0) and t.weekday() < 5:
            continue                                   # released during the session: not a gap setup; keep looking
        day = t.date() if t.time() < dtime(9, 30) else t.date() + timedelta(days=1)
        for i, b in enumerate(bars):
            if b["d"] >= day:
                return i, b, n["headline"]
        return None
    return None


def find_events(daily, surprises, start, end):
    """[{sym, d, i, gap, sur, sur_pct, rvol}] — one reaction session per reported quarter."""
    ev = []
    for s, bars in daily.items():
        periods = surprises.get(s)
        if periods is None:          # no Finnhub: quarter ends as periods, gap direction only
            periods = [(date(y, m, 1) - timedelta(days=1), 0, None) for y in (start.year - 1, start.year, end.year)
                       for m in (1, 4, 7, 10)]
        for p, sign, pct in periods:
            if IDENT == "edgar":
                found = edgar_session((EDGAR or {}).get(s, []), bars, p + timedelta(days=7), p + timedelta(days=80))
                if not found:
                    continue
                i, b, _ = found
                if not (start <= b["d"] <= end) or i < 20:
                    continue
                avg = sum(x["v"] for x in bars[i - 20:i]) / 20
                ev.append({"sym": s, "d": b["d"], "i": i, "gap": b["o"] / bars[i - 1]["c"] - 1, "sur": sign,
                           "sur_pct": pct, "rvol": b["v"] / avg if avg else 0.0})
                continue
            hit, rv = reaction_session(bars, p + timedelta(days=7), p + timedelta(days=80),
                                       "volume" if IDENT == "news" else IDENT)
            if not hit:
                continue
            i, b = hit
            if IDENT == "news":               # replace the volume guess by the headline's release time
                try:
                    found = news_session(s, b["d"], bars)
                except Exception as e:
                    print(f"news {s} {b['d']}: {e}")
                    found = None
                if not found:
                    continue
                i, b, _ = found
                avg = sum(x["v"] for x in bars[max(0, i - 20):i]) / max(1, min(20, i))
                rv = b["v"] / avg if avg else 0.0
            if not (start <= b["d"] <= end) or i == 0:
                continue
            ev.append({"sym": s, "d": b["d"], "i": i, "gap": b["o"] / bars[i - 1]["c"] - 1, "sur": sign,
                       "sur_pct": pct, "rvol": rv})
    uniq = {(e["sym"], e["d"]): e for e in ev}
    return sorted(uniq.values(), key=lambda e: (e["d"], e["sym"]))


# ---------------------------------------------------------------- trade rules on one event session
def _ret(side, entry, exit_):
    g = (exit_ / entry - 1) * (1 if side > 0 else -1)
    return g, g - 2 * COST


def intraday_trades(e, bars5, gap_min):
    """{variant: (gross, net)} for one event, from its session's 5-minute bars (ET, regular hours)."""
    out = {}
    if len(bars5) < 10:
        return out
    gap, first = e["gap"], bars5[0]
    d = 1 if gap > 0 else -1
    close = bars5[-1]["c"]
    nxt = bars5[1]["o"]                                 # 9:35 open = first chance to act on the first candle
    agree = (first["c"] > first["o"]) if d > 0 else (first["c"] < first["o"])

    def run_stop(side, entry, stop, from_i):
        for b in bars5[from_i:]:
            if (side > 0 and b["l"] <= stop) or (side < 0 and b["h"] >= stop):
                px = min(b["o"], stop) if side > 0 else max(b["o"], stop)
                return _ret(side, entry, px)
        return _ret(side, entry, close)

    if abs(gap) >= gap_min:
        out["o2c"] = _ret(d, nxt, close)
        if agree:
            stop = first["l"] if d > 0 else first["h"]
            out["gap_go"] = run_stop(d, nxt, stop, 1)
            if e["sur"] == d:
                out["gap_go_sur"] = out["gap_go"]
        else:
            stop = first["h"] if d > 0 else first["l"]  # fade a gap up = short; stop above the first candle
            out["fade"] = run_stop(-d, nxt, stop, 1)
        hi = max(b["h"] for b in bars5[:6])
        lo = min(b["l"] for b in bars5[:6])
        for k, b in enumerate(bars5[6:], 6):
            t = b["end"].time() if "end" in b else None
            if t and t > dtime(12, 0):
                break
            if (d > 0 and b["c"] > hi) or (d < 0 and b["c"] < lo):
                if k + 1 < len(bars5):
                    out["orb30"] = run_stop(d, bars5[k + 1]["o"], (hi + lo) / 2, k + 1)
                break
    return out


def drift_trades(e, bars):
    """{f'drift_{n}': (gross, net)}: enter at the event close in the surprise (else gap) direction, hold n sessions."""
    i, d = e["i"], e["sur"] or (1 if e["gap"] > 0 else -1)
    out = {}
    for n in DRIFT_DAYS:
        if i + n < len(bars):
            out[f"drift_{n}"] = _ret(d, bars[i]["c"], bars[i + n]["c"])
    return out


# ---------------------------------------------------------------- portfolio metrics
def summarize(trades, sessions):
    """trades: [(exit date, net return)]. Portfolio: POS of capital per trade, P&L booked on the exit date."""
    if not trades:
        return {"trades": 0}
    nets = [r for _, r in trades]
    n = len(nets)
    mean = sum(nets) / n
    sd = (sum((r - mean) ** 2 for r in nets) / (n - 1)) ** .5 if n > 1 else 0.0
    by_day = {}
    for d, r in trades:
        by_day[d] = by_day.get(d, 0.0) + POS * r
    eq, peak, mdd, daily = 1.0, 1.0, 0.0, []
    for d in sessions:
        r = by_day.get(d, 0.0)
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
        daily.append(r)
    m = sum(daily) / len(daily)
    dsd = (sum((x - m) ** 2 for x in daily) / (len(daily) - 1)) ** .5 if len(daily) > 1 else 0.0
    return {"trades": n, "mean_bps": mean * 1e4, "t": mean / sd * math.sqrt(n) if sd else None,
            "win_rate": sum(1 for r in nets if r > 0) / n, "total_return": eq - 1, "max_drawdown": mdd,
            "sharpe": m / dsd * math.sqrt(252) if dsd else None}
