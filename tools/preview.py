"""Build a local preview of the dashboard from synthetic data (no network, no keys) for UI work.

  python -I tools/preview.py [out.html]      # default: /tmp/dashboard_preview.html
Market tab + both backtest sections are filled with clearly fake data ("TEST" symbols). Bot panels show their
"not run yet" state. Open the file in a browser, or screenshot it with Playwright.
"""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
from helpers import ROOT, daily_rows, intraday_rows, sessions  # noqa: E402

sys.path.insert(0, ROOT)
import alpaca_api as A  # noqa: E402
import backtest as BT  # noqa: E402
from render import render_html  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/dashboard_preview.html"
END = date(2026, 12, 18)
CAL = sessions(END - timedelta(days=720), END)


def fake_bars(symbols, timeframe, start, end=None, feed="iex", adjustment="split"):
    if timeframe == "1Day":
        symbols = list(symbols)
        return {s: daily_rows(s, CAL, seed=i, drift=0.0004 * ((i % 5) - 2)) for i, s in enumerate(symbols)}
    first = END - timedelta(days=365)
    return {s: intraday_rows(s, 366, seed=i, drift=0.00006, start=first) for i, s in enumerate(symbols)}


A.bars = fake_bars
bt = BT.run("orb")
bt["swing"] = BT.run_swing("tom")
stocks = []
for i, s in enumerate(f"TST{c}" for c in "ABCDEFGHIJ"):
    rows = daily_rows(s, CAL[-260:], seed=i)
    intra = intraday_rows(s, 7, seed=i, start=END - timedelta(days=6))
    closes = [r["c"] for r in rows]
    stocks.append({"sym": s, "name": f"{s} Test Corp (FAKE DATA)", "price": closes[-1], "prev": closes[-2],
                   "chg": (closes[-1] / closes[-2] - 1) * 100, "lo": min(r["l"] for r in rows),
                   "hi": max(r["h"] for r in rows), "vol": 1_000_000 * (10 - i), "asof": rows[-1]["t"],
                   "daily": {"d": [r["t"][:10] for r in rows], "c": closes, "h": [r["h"] for r in rows],
                             "l": [r["l"] for r in rows], "v": [r["v"] for r in rows]},
                   "intra": {"t": [int(datetime.fromisoformat(r["t"].replace("Z", "+00:00")).timestamp()) for r in intra],
                             "c": [r["c"] for r in intra], "v": [r["v"] for r in intra]}})
bt["picks"] = BT.run_picks()
syms = [s["sym"] for s in stocks]
weights = {"day": {"r5": 1.0, "relvol": 0.75}, "swing": {"r21": 1.0, "trend": 0.75}, "position": {"r126x": 1.0, "lowvol": 0.5}}
picks = {"as_of": "preview", "session": END.isoformat(), "universe": syms * 4, "feature_label": {"r5": "5-day momentum",
         "relvol": "volume surge", "r21": "1-month momentum", "trend": "trend (50/200-day)", "r126x": "6-month momentum",
         "lowvol": "low volatility"}, "periods": {}}
for k, (p, w) in enumerate(weights.items()):
    order = syms[k:] + syms[:k]
    picks["periods"][p] = {"label": p.title(), "weights": w, "top": [
        {"sym": s, "rank": i + 1, "score": round(1.5 - i * 0.3, 2), "price": 100, "parts": {f: round(1.2 - i * 0.4 + j, 2) for j, f in enumerate(w)}}
        for i, s in enumerate(order)]}
lists = {"active": syms, **{p: [r["sym"] for r in v["top"]] for p, v in picks["periods"].items()}}
fund = {s: {"name": f"{s} Test Corp", "industry": "Technology", "country": "US", "market_cap": 2.1e12 / (i + 1), "pe": 28.4 + i,
            "fwd_pe": 24.1, "ps": 7.2, "pb": 40.1, "eps": 6.1, "eps_growth": 11.2 - i * 3, "rev_growth": 6.5, "gross_margin": 45.9,
            "net_margin": 24.3, "roe": 150.8, "de": 1.8, "div_yield": 0.5, "beta": 1.2, "etf": False, "as_of_day": END.isoformat(),
            "analysts": {"period": "2026-12-01", "strong_buy": 12, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0}}
        for i, s in enumerate(syms[:6])}
fund[syms[6]] = {"etf": True, "as_of_day": END.isoformat()}
payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "feed": "IEX",
           "source": "LOCAL PREVIEW · FAKE DATA", "stocks": stocks, "backtest": bt, "lists": lists, "picks": picks,
           "fundamentals": fund, "fundamentals_enabled": True}
with open(out, "w", encoding="utf-8") as fh:
    fh.write(render_html(payload))
print("wrote", out, f"({os.path.getsize(out)//1024} KB)")
