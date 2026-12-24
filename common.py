"""What every bot shares: clock, parsing, the market filter, the shape of positions, trades and reports, and the files of a run."""
from __future__ import annotations

import json
import os
import re
import traceback
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import alpaca_api as A

ET = ZoneInfo("America/New_York")
SPACE = os.environ.get("HF_SPACE") or "Tongmaker/trending-stocks-dashboard"       # the dashboard
BOTS = ("trending_5min", "small_5min", "small", "daily", "options", "crypto")     # one name each: file run/<name>.json, page, record, comparison
RUN = "run"                                                                     # reports, lists and caches of the running machine; nothing in it is committed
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


def closings(a, b):
    """{day: time the US session closed}; other days count as closed at 16:00."""
    out = {a + timedelta(days=i): datetime(*(a + timedelta(days=i)).timetuple()[:3], 16, tzinfo=ET) for i in range((b - a).days + 1)}
    for r in A.trade("GET", "/v2/calendar", start=a.isoformat(), end=b.isoformat()) or []:
        d, (h, m) = date.fromisoformat(r["date"]), map(int, r["close"].split(":"))
        out[d] = datetime(d.year, d.month, d.day, h, m, tzinfo=ET)
    return out


def spy_trend(now) -> dict:
    """The one market filter of the daily, small-company and options bots: SPY's last official close against the average of its last 200, on plain
    prices as charts show them (no dividends added back). Today's close counts from 20 minutes after the bell, so nothing changes while the market
    is open. Kept until the next close is due; "on" is None while the history is missing."""
    t = read_run("spy_trend")
    if t.get("until") and now < ts(t["until"]):
        return t
    today = now.astimezone(ET).date()
    done = closings(today, today)[today] + timedelta(minutes=20)
    rows = A.bars(["SPY"], "1Day", (now - timedelta(days=330)).strftime("%Y-%m-%dT%H:%M:%SZ"), **A.full_market()).get("SPY") or []
    c = [(d, float(r["c"])) for r in rows if (d := ts(r["t"]).astimezone(ET).date()) < today or now >= done]
    if len(c) < 200:
        return {"day": None, "on": None, "spy": c[-1][1] if c else None, "ma200": None}
    avg = sum(x for _, x in c[-200:]) / 200
    t = {"day": c[-1][0].isoformat(), "on": c[-1][1] > avg, "spy": c[-1][1], "ma200": round(avg, 2),
         "until": (done if now < done else datetime.combine(today + timedelta(days=1), dtime(0), ET)).isoformat()}
    write_run("spy_trend", t)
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


def position(sym, method, side, qty, entry, t0, price=None, upl=None, stop=None, **more) -> dict:
    """An open position as every report shows it (upl = gain in $ now)."""
    return {"sym": sym, "method": method, "side": side, "qty": qty, "entry": entry, "price": price, "upl": upl, "stop": stop, "t0": t0, **more}


def trip(sym, method, side, qty, entry, exit, t0, t1, reason, pnl=None, r=None, **more) -> dict:
    """A closed trade as every report shows it (r = gain as a multiple of the risk to the stop)."""
    gain = (entry - exit if side == "short" else exit - entry) * qty
    return {"sym": sym, "method": method, "side": side, "qty": qty, "entry": entry, "exit": exit, "pnl": gain if pnl is None else pnl, "r": r,
            "reason": reason.replace("_", " "), "t0": t0, "t1": t1, **more}


def long_book(orders, tag, method, risk=None) -> tuple:
    """({(method, symbol): {qty, entry, t0}}, closed trades newest first) of a long-only bot from its own filled orders, at average cost.
    Orders tagged `tag` are buys, the others exits named <tag>-<reason>-...; method(order) = the method it belongs to; risk = distance of the stop."""
    held, trips = {}, []
    for o in sorted((o for o in orders if f(o.get("filled_qty"), 0) > 0), key=lambda o: o["filled_at"]):
        k, q, p, t = (method(o), o["symbol"]), f(o["filled_qty"]), f(o["filled_avg_price"]), o["filled_at"]
        if o["client_order_id"].startswith(tag):
            h = held.setdefault(k, {"qty": 0.0, "entry": 0.0, "t0": t})
            h["entry"] = (h["entry"] * h["qty"] + p * q) / (h["qty"] + q)
            h["qty"] += q
        elif k in held:
            h = held[k]
            q = min(q, h["qty"])
            trips.append(trip(k[1], k[0], "long", q, h["entry"], p, h["t0"], t, o["client_order_id"].split("-")[1], r=(p / h["entry"] - 1) / risk if risk else None))
            h["qty"] -= q
            if h["qty"] < 1e-6:
                del held[k]
    return held, trips[::-1]


def run_bot(name, alloc, tick, act, live=True) -> dict:
    """One round of a bot -> run/<name>.json, in the same shape for every bot and whatever happens in tick(out, now).

    tick puts the bot's own details into `out` and returns (open positions, all closed trades, its orders, status):
      positions  its own open positions, see position()
      trades     the latest 60 closed trades, newest first, see trip(); stats = of all of them, by_method = the same per method
      pending    its orders that are still working
      status     active | market closed | in cash | halted; paused when it may not open trades; error
    A failed round keeps what the last good one reported, so that one refused request never empties the page."""
    act.clear()
    now, last = now_utc(), read_run(name)
    head = {"bot": name, "as_of": now.isoformat(timespec="seconds"), "enabled": live and alloc > 0 and bot_enabled(), "alloc": alloc}
    out = dict(head)
    try:
        positions, trades, orders, status = tick(out, now)
        out |= {"positions": positions, "trades": trades[:60], "stats": trade_stats(trades), "status": status if out["enabled"] else "paused",
                "by_method": {m: trade_stats([t for t in trades if t["method"] == m]) for m in dict.fromkeys(t["method"] for t in trades)},
                "pending": [{"sym": o.get("symbol") or "", "side": o.get("side"), "qty": f(o.get("qty")), "status": o["status"], "t": o.get("submitted_at"),
                             "tag": o.get("client_order_id")} for o in orders if o.get("status") in LIVE]}
    except Exception as e:
        traceback.print_exc()
        out = {**last, **head, "status": "error", "error": str(e)[:300]}
    out["actions"] = act
    write_run(name, out)
    print(f"[{name}] {out['status']} | {len(out.get('positions') or [])} open | {len(act)} actions", flush=True)
    return out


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
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w") as fh:
        json.dump(obj, fh, separators=(",", ":"), default=str)
    os.replace(path + ".tmp", path)


def read_run(name) -> dict:
    return read_json(os.path.join(RUN, name + ".json"))


def write_run(name, obj) -> None:
    write_json(os.path.join(RUN, name + ".json"), obj)


def published() -> dict:
    """The data of the page as it was published last: what a new machine starts from ({} when unreachable)."""
    try:
        from huggingface_hub import hf_hub_download
        return read_json(hf_hub_download(SPACE, "data.json", repo_type="space", token=os.environ.get("HF_TOKEN")))
    except Exception as e:
        print("no published page:", str(e)[:200])
        return {}
