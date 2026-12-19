"""Top picks: rank a liquid stock universe by trend and momentum for each trading period.

Every score uses daily bars up to the PREVIOUS close only (no look-ahead). For each feature the cross-section is
z-scored (clipped at ±3) and the period's weighted average is the score.

Periods
  day       next session(s): 5-day risk-adjusted return, yesterday's return, volume surge, 5-day strength vs SPY,
            above the 20-day average.
  swing     1–4 weeks: 1- and 3-month risk-adjusted returns, 1-month strength vs SPY, trend (price vs 50/200-day
            averages), volume surge.
  position  1–3 months: 6- and 12-month returns skipping the latest month ("12-1" momentum), trend, low volatility,
            3-month strength vs SPY.

`evaluate` backtests holding the top-N picks (equal weight, rebalanced each period, full costs) against the
equal-weight universe and SPY, and reports how often picks beat the universe — the honest check of whether the
list actually raises the odds.
"""
from __future__ import annotations

import math
from datetime import date

from strategy import Costs

UNIVERSE = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX",
            "JPM", "BAC", "WFC", "GS", "V", "MA", "UNH", "LLY", "JNJ", "MRK",
            "ABBV", "PFE", "XOM", "CVX", "CAT", "GE", "BA", "HD", "COST", "WMT",
            "KO", "PEP", "MCD", "NKE", "DIS", "CRM", "ORCL", "QCOM", "ADBE", "PLTR"]

PERIODS = {
    "day": {"label": "Day trade", "rebalance": 1, "weights": {"r5": 1.0, "r1": 0.5, "relvol": 0.75, "rs5": 0.75, "trend20": 0.5}},
    "swing": {"label": "Swing · 1–4 weeks", "rebalance": 5, "weights": {"r21": 1.0, "r63": 0.75, "rs21": 0.75, "trend": 0.75, "relvol": 0.25}},
    "position": {"label": "Position · 1–3 months", "rebalance": 21, "weights": {"r126x": 1.0, "r252x": 0.5, "trend": 0.75, "lowvol": 0.5, "rs63": 0.5}},
}
FEATURE_LABEL = {"r1": "yesterday", "r5": "5-day momentum", "r21": "1-month momentum", "r63": "3-month momentum",
                 "r126x": "6-month momentum (ex last month)", "r252x": "12-month momentum (ex last month)",
                 "relvol": "volume surge", "rs5": "vs SPY · 5 days", "rs21": "vs SPY · 1 month",
                 "rs63": "vs SPY · 3 months", "trend": "trend (50/200-day)", "trend20": "above 20-day avg",
                 "lowvol": "low volatility"}


def _stdev(xs):
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def features(bars: list[dict], spy_close: dict) -> list[dict]:
    """Per-bar feature dict for one symbol (each uses data up to that bar only)."""
    c = [b["c"] for b in bars]
    v = [b["v"] for b in bars]
    lr = [0.0] + [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    out = []
    for i, b in enumerate(bars):
        f = {}
        sd20, sd63, sd126 = (_stdev(lr[max(1, i - n + 1):i + 1]) if i >= n else None for n in (20, 63, 126))
        ret = lambda n, skip=0: c[i - skip] / c[i - n] - 1 if i >= n else None
        spy = lambda n: (spy_close.get(b["d"]) / spy_close.get(bars[i - n]["d"]) - 1
                         if i >= n and spy_close.get(b["d"]) and spy_close.get(bars[i - n]["d"]) else None)
        if i >= 1:
            f["r1"] = ret(1)
        if sd20:
            f["r5"] = ret(5) / (sd20 * math.sqrt(5)) if ret(5) is not None else None
            f["r21"] = ret(21) / (sd20 * math.sqrt(21)) if ret(21) is not None else None
        if sd63 and ret(63) is not None:
            f["r63"] = ret(63) / (sd63 * math.sqrt(63))
            f["lowvol"] = -sd63
        if sd126 and ret(126, 21) is not None:
            f["r126x"] = ret(126, 21) / (sd126 * math.sqrt(105))
        if sd126 and ret(252, 21) is not None:
            f["r252x"] = ret(252, 21) / (sd126 * math.sqrt(231))
        if i >= 50 and sum(v[i - 49:i + 1]):
            f["relvol"] = (sum(v[i - 4:i + 1]) / 5) / (sum(v[i - 49:i + 1]) / 50) - 1
        for n in (5, 21, 63):
            if ret(n) is not None and spy(n) is not None:
                f[f"rs{n}"] = ret(n) - spy(n)
        if i >= 19:
            f["trend20"] = 1.0 if c[i] > sum(c[i - 19:i + 1]) / 20 else 0.0
        if i >= 199:
            s50, s200 = sum(c[i - 49:i + 1]) / 50, sum(c[i - 199:i + 1]) / 200
            f["trend"] = float((c[i] > s50) + (c[i] > s200) + (s50 > s200))
        out.append(f)
    return out


def prepare(series: dict[str, list[dict]], symbols=UNIVERSE) -> dict:
    """{symbol: {date: (bar, features)}} for the universe; series must include SPY."""
    spy_close = {b["d"]: b["c"] for b in series.get("SPY", [])}
    prep = {}
    for s in symbols:
        bars = series.get(s)
        if bars:
            prep[s] = {b["d"]: (b, f) for b, f in zip(bars, features(bars, spy_close))}
    return prep


def rank(prep: dict, d: date, period: str, min_price: float = 5.0) -> list[dict]:
    """Ranked picks as of the close of `d` (call with the PREVIOUS session to trade on the next one)."""
    w = PERIODS[period]["weights"]
    rows = [(s, bf[d]) for s, bf in prep.items() if d in bf and bf[d][0]["c"] >= min_price]
    if len(rows) < 5:
        return []
    z = {}
    for k in w:
        vals = [(s, f[k]) for s, (_, f) in rows if f.get(k) is not None]
        if len(vals) < 5:
            continue
        m = sum(x for _, x in vals) / len(vals)
        sd = _stdev([x for _, x in vals]) or 1.0
        z[k] = {s: max(-3.0, min(3.0, (x - m) / sd)) for s, x in vals}
    out = []
    for s, (b, f) in rows:
        parts = {k: z[k][s] for k in w if k in z and s in z[k]}
        if not parts:
            continue
        score = sum(w[k] * parts[k] for k in parts) / sum(w[k] for k in parts)
        out.append({"sym": s, "score": score, "parts": parts, "price": b["c"]})
    out.sort(key=lambda r: -r["score"])
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def annotate_ranks(series: dict, period: str = "swing", symbols=UNIVERSE, dates=None) -> dict:
    """Write each symbol's pick rank (as of that bar's close) into its daily bars as `prank_<period>`
    (only for `dates` if given — the live bot needs just the decision day)."""
    prep = prepare(series, symbols)
    for d in sorted(dates or {b["d"] for b in series["SPY"]}):
        for r in rank(prep, d, period):
            prep[r["sym"]][d][0][f"prank_{period}"] = r["rank"]
    return series


def allowed_by_day(prep: dict, days: list[date], period: str, top: int = 10) -> dict:
    """{trading day: set(symbols)} — the top picks as of the previous session's close."""
    out = {}
    for prev, d in zip(days, days[1:]):
        out[d] = {r["sym"] for r in rank(prep, prev, period)[:top]}
    return out


def evaluate(series: dict, prep: dict, period: str, span: tuple, top: int = 5, capital=100_000.0,
             costs: Costs | None = None) -> dict:
    """Hold the top-N picks equal-weight, rebalanced every `rebalance` sessions at the open; full costs.
    Returns an engine-style result (trades, curve, costs) plus the pick hit-rate statistics."""
    cm = costs or Costs()
    k = PERIODS[period]["rebalance"]
    days = sorted(d for d in {b["d"] for b in series["SPY"]} if span[0] <= d <= span[1])
    all_days = sorted({b["d"] for b in series["SPY"]})
    cash, pos, trades, curve = capital, {}, [], []
    tot = {"impact": 0.0, "fees": 0.0}
    hits = {"n": 0, "beat": 0, "pos": 0, "uni_pos": 0, "uni_n": 0}
    bar = lambda s, d: prep.get(s, {}).get(d, (None,))[0]

    def sell(s, d, ref):
        nonlocal cash
        q = pos.pop(s)
        px = cm.sell_px(ref)
        fee = cm.fees(q["qty"], px, True)
        cash += q["qty"] * px - fee
        tot["impact"] += q["qty"] * (ref - px)
        tot["fees"] += fee
        gross, net = (ref - q["ref"]) * q["qty"], (px - q["px"]) * q["qty"] - fee - q.get("fee_in", 0.0)
        trades.append({"sym": s, "t0": q["t0"].isoformat(), "t1": d.isoformat(), "entry": q["px"], "exit": px,
                       "qty": q["qty"], "gross": gross, "pnl": net, "cost": gross - net, "r": None, "reason": "rebalance"})

    last = {}
    for n, d in enumerate(days):
        if n % k == 0:
            prev = all_days[all_days.index(d) - 1] if all_days.index(d) else None
            picks = [r["sym"] for r in rank(prep, prev, period)[:top]] if prev else []
            # hit-rate bookkeeping: forward return over the holding period, picks vs whole universe
            fwd_end = days[min(n + k, len(days) - 1)]
            fwd = {}
            for s in prep:
                b0, b1 = bar(s, d), bar(s, fwd_end)
                if b0 and b1 and fwd_end > d:
                    fwd[s] = b1["o"] / b0["o"] - 1 if fwd_end != days[-1] else b1["c"] / b0["o"] - 1
            if fwd and picks:
                med = sorted(fwd.values())[len(fwd) // 2]
                for s in picks:
                    if s in fwd:
                        hits["n"] += 1
                        hits["beat"] += fwd[s] > med
                        hits["pos"] += fwd[s] > 0
                hits["uni_n"] += len(fwd)
                hits["uni_pos"] += sum(1 for x in fwd.values() if x > 0)
            for s in [s for s in pos if s not in picks]:
                b = bar(s, d)
                if b:
                    sell(s, d, b["o"])
            eq = cash + sum(q["qty"] * last.get(s, q["ref"]) for s, q in pos.items())
            for s in picks:
                b = bar(s, d)
                if s in pos or not b:
                    continue
                px = cm.buy_px(b["o"])
                qty = int(min(eq / top, cash) // px)
                if qty > 0:
                    fee = cm.fees(qty, px, False)
                    cash -= qty * px + fee
                    tot["impact"] += qty * (px - b["o"])
                    tot["fees"] += fee
                    pos[s] = {"qty": qty, "px": px, "ref": b["o"], "t0": d, "fee_in": fee}
        for s in list(pos) + list(prep):
            b = bar(s, d)
            if b:
                last[s] = b["c"]
        curve.append((d.isoformat(), cash + sum(q["qty"] * last.get(s, q["ref"]) for s, q in pos.items())))
    for s in list(pos):
        sell(s, days[-1], last[s])
    if curve:
        curve[-1] = (curve[-1][0], cash)
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot, "hits": hits}


def equal_weight(series: dict, prep: dict, span: tuple, capital=100_000.0, costs: Costs | None = None) -> dict:
    """Benchmark: the whole universe equal-weight, bought once at the first open and held."""
    cm = costs or Costs()
    days = sorted(d for d in {b["d"] for b in series["SPY"]} if span[0] <= d <= span[1])
    syms = [s for s in prep if days and days[0] in prep[s]]
    cash, pos, curve, tot = capital, {}, [], {"impact": 0.0, "fees": 0.0}
    for s in syms:
        b = prep[s][days[0]][0]
        px = cm.buy_px(b["o"])
        q = int((capital / len(syms)) // px)
        cash -= q * px
        tot["impact"] += q * (px - b["o"])
        pos[s] = (q, px, b["o"])
    last = {}
    for d in days:
        for s in syms:
            if d in prep[s]:
                last[s] = prep[s][d][0]["c"]
        curve.append((d.isoformat(), cash + sum(q * last.get(s, ref) for s, (q, _, ref) in pos.items())))
    trades = []
    for s, (q, px, ref) in pos.items():
        out = cm.sell_px(last[s])
        fee = cm.fees(q, out, True)
        cash += q * out - fee
        tot["impact"] += q * (last[s] - out)
        tot["fees"] += fee
        gross, net = (last[s] - ref) * q, (out - px) * q - fee
        trades.append({"sym": s, "t0": days[0].isoformat(), "t1": days[-1].isoformat(), "entry": px, "exit": out,
                       "qty": q, "gross": gross, "pnl": net, "cost": gross - net, "r": None, "reason": "hold"})
    if curve:
        curve[-1] = (curve[-1][0], cash)
    return {"trades": trades, "curve": curve, "capital": capital, "costs": tot}


def main():
    """Live lists for the dashboard and the bots -> picks.json (as of the latest completed session)."""
    import json
    from datetime import datetime, timedelta, timezone

    import alpaca_api as A
    import swing as W
    from strategy import ET

    now = datetime.now(timezone.utc)
    et = now.astimezone(ET)
    raw = A.bars(UNIVERSE + ["SPY"], "1Day", (now - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 adjustment="all")
    # today's daily bar is still forming until the close: use it only after 16:15 ET
    keep = lambda d: d < et.date() or (d == et.date() and et.time() >= __import__("datetime").time(16, 15))
    series = {s: W.add_daily_indicators([b for b in W.daily_bars(r) if keep(b["d"])]) for s, r in raw.items()}
    prep = prepare(series, UNIVERSE)
    asof = max(b["d"] for b in series["SPY"])
    out = {"as_of": now.isoformat(timespec="seconds"), "session": asof.isoformat(), "universe": UNIVERSE,
           "periods": {}}
    for p, cfg in PERIODS.items():
        ranked = rank(prep, asof, p)[:15]
        for r in ranked:
            r["score"] = round(r["score"], 3)
            r["parts"] = {k: round(v, 2) for k, v in r["parts"].items()}
        out["periods"][p] = {"label": cfg["label"], "weights": cfg["weights"], "top": ranked}
        print(f"{p}: " + ", ".join(f"{r['sym']} {r['score']:+.2f}" for r in ranked[:10]))
    out["feature_label"] = FEATURE_LABEL
    with open("picks.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"))


if __name__ == "__main__":
    main()
