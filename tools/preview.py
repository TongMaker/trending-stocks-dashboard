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
payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "feed": "IEX",
           "source": "LOCAL PREVIEW · FAKE DATA", "stocks": stocks, "backtest": bt}
with open(out, "w", encoding="utf-8") as fh:
    fh.write(render_html(payload))
print("wrote", out, f"({os.path.getsize(out)//1024} KB)")
