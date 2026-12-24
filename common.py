"""Small helpers shared by every bot: clock, parsing, market filter, action log, trade statistics and report files."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alpaca_api as A

ET = ZoneInfo("America/New_York")
LIVE = ("new", "accepted", "pending_new", "partially_filled", "held", "accepted_for_bidding", "pending_cancel")   # order still working


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def ts(s):
    """Alpaca timestamps can carry nanoseconds; trim to microseconds for fromisoformat."""
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))) if s else None


def f(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def bot_enabled() -> bool:
    """BOT_ENABLED=false pauses new entries everywhere; exits keep running."""
    return os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")


def spy_trend(now) -> dict:
    """The one market filter of the daily, small-company and options bots: SPY's last finished close against the average of its last 200,
    on plain prices as charts show them (no dividends added back). Read once a day; "on" is None while the history is missing."""
    today = now.astimezone(ET).date()
    t = read_json("spy_trend.json")
    if t.get("day") == today.isoformat():
        return t
    rows = A.bars(["SPY"], "1Day", (now - timedelta(days=330)).strftime("%Y-%m-%dT%H:%M:%SZ")).get("SPY") or []
    c = [float(r["c"]) for r in rows if ts(r["t"]).astimezone(ET).date() < today]
    if len(c) < 200:
        return {"day": today.isoformat(), "on": None, "spy": c[-1] if c else None, "ma200": None}
    avg = sum(c[-200:]) / 200
    t = {"day": today.isoformat(), "on": c[-1] > avg, "spy": c[-1], "ma200": round(avg, 2)}
    write_json("spy_trend.json", t)
    return t


class Actions(list):
    """What a bot did this tick: call it to print and record one line."""

    def __init__(self, label=""):
        super().__init__()
        self.label = label

    def __call__(self, kind, msg, **kw):
        print(f"[{self.label}{kind}] {msg}")
        self.append({"t": now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})


def trade_stats(trips):
    """Summary of closed trades ({"pnl": $, "r": multiple of the risk or None})."""
    wins = [t["pnl"] for t in trips if t["pnl"] > 0]
    gw, gl = sum(wins), -sum(t["pnl"] for t in trips if t["pnl"] <= 0)
    if not trips:
        return {"trades": 0, "wins": 0, "win_rate": None, "net_pnl": 0.0}
    rs = [t["r"] for t in trips if t.get("r") is not None]
    return {"trades": len(trips), "wins": len(wins), "win_rate": len(wins) / len(trips), "net_pnl": gw - gl,
            "profit_factor": gw / gl if gl else None, "avg_r": sum(rs) / len(rs) if rs else None,
            "best": max(t["pnl"] for t in trips), "worst": min(t["pnl"] for t in trips)}


def read_json(path) -> dict:
    """A report written by another step ({} when missing or unreadable)."""
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


TRAINED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "trained.json")      # written once a month by retrain.py


def usable(w) -> bool:
    return isinstance(w, dict) and any(w.values()) and all(isinstance(x, (int, float)) and abs(x) < 100 for x in w.values())


def trained(bot, keys, fixed) -> dict:
    """KPI weights of the last monthly training, or `fixed` when there are none or the file is damaged."""
    w = (read_json(TRAINED).get(bot) or {}).get("weights")
    return w if usable(w) and set(w) <= set(keys) else dict(fixed)


def write_json(path, obj) -> None:
    """Replace the file in one step: the page is built while the bots run and must never read half a report."""
    with open(path + ".tmp", "w") as fh:
        json.dump(obj, fh, separators=(",", ":"), default=str)
    os.replace(path + ".tmp", path)
