"""Backtest v3 against the legacy v2 scalper on the same recent data and cost model -> backtest.json.

Universe: a fixed basket of liquid large caps (not today's most-active list, which would bias the test toward
stocks that already moved). Window: the last ~30 calendar days of IEX bars.

  python backtest.py            # always recompute
  python backtest.py --if-stale # reuse today's result from the Space's data.json when present
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone

import alpaca_api as A
import strategy as S

BASKET = ["AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "NFLX"]
DAYS = int(os.environ.get("BACKTEST_DAYS", "30"))
CAPITAL = 100_000.0
SPACE = os.environ.get("HF_SPACE", "Tongmaker/trending-stocks-dashboard")


def run():
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw5 = A.bars(BASKET + ["SPY"], "5Min", start)
    raw1 = A.bars(BASKET, "1Min", start)
    s5 = {s: S.add_v3_indicators(S.to_bars(r, 5)) for s, r in raw5.items()}
    spy = s5.pop("SPY", None)
    s1 = {s: S.add_legacy_indicators(S.to_bars(r, 1)) for s, r in raw1.items()}
    out = []
    for strat, series in ((S.V3(spy), s5), (S.LegacyV2(), s1)):
        res = S.simulate(series, strat, CAPITAL)
        m = S.metrics(res)
        out.append({"key": strat.key, "name": strat.name, "metrics": m,
                    "curve": {"d": [d for d, _ in res["curve"]], "e": [round(e, 2) for _, e in res["curve"]]},
                    "recent": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.items()}
                               for t in res["trades"][-15:]]})
        print(f"{strat.name}: {m['trades']} trades, return {m['total_return']*100:+.2f}%, "
              f"PF {m['profit_factor']}, maxDD {m['max_drawdown']*100:.2f}%")
    days = sorted({b["day"] for bars in s5.values() for b in bars})
    return {"as_of": now.isoformat(timespec="seconds"), "as_of_day": now.astimezone(S.ET).date().isoformat(),
            "universe": BASKET, "capital": CAPITAL, "slippage_bps": S.V3Params().slippage_bps,
            "window": {"start": days[0].isoformat() if days else None, "end": days[-1].isoformat() if days else None,
                       "sessions": len(days)}, "strategies": out}


def cached():
    try:
        from huggingface_hub import hf_hub_download
        path = hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN"))
        bt = json.load(open(path)).get("backtest")
        if bt and bt.get("as_of_day") == datetime.now(S.ET).date().isoformat():
            return bt
    except Exception as e:
        print("no cached backtest:", e)
    return None


if __name__ == "__main__":
    bt = cached() if "--if-stale" in sys.argv else None
    if bt:
        print("reusing today's backtest from", bt["as_of"])
    else:
        bt = run()
    with open("backtest.json", "w") as fh:
        json.dump(bt, fh, separators=(",", ":"))
