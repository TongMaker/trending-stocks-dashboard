"""Daily swing method on the Alpaca PAPER account (one decision per day) -> swing_bot.json.

Runs on every scheduled workflow tick but acts at most once per trading day:
  * 08:00–09:27 ET: decide from yesterday's close and submit market-on-open ("opg") orders — the same fills the
    backtest assumes (next day's open).
  * if the morning window was missed (delayed runs), it submits regular market orders until 15:30 ET instead.
It reads its own history from orders tagged `sw-<method>-` (entries) and `swx-<reason>-` (exits); positions it did
not open are never touched. Each method uses SWING_ALLOC of account equity; the intraday bot uses INTRADAY_ALLOC.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY, BOT_ENABLED,
     SWING_STRATEGY  comma-separated daily methods (default "core" — SPY above its 200-day average plus the turn of
                     the month, swing.Core), each with its own tagged orders,
     SWING_ALLOC     share of account equity per method (default: what the intraday bot leaves, INTRADAY_ALLOC
                     default 0.10, and the small-company bots, SMALL_ALLOC 0.10 + SMALL_INTRADAY_ALLOC 0.05, leave,
                     minus 5% cash for option-spread collateral, split across the daily methods -> CORE gets 70%).
"""
from __future__ import annotations

import json
import os
import re
import time
import traceback
from datetime import date, datetime, time as dtime, timedelta, timezone

import alpaca_api as A
import strategy as S
import swing as W

TAG, XTAG = "sw-", "swx-"
KEYS = [k.strip() for k in (os.environ.get("SWING_STRATEGY") or "core").lower().split(",") if k.strip() in W.SWING] or ["core"]
MS = {k: W.make(k) for k in KEYS}
KEY, M = KEYS[0], MS[KEYS[0]]          # backwards-compatible names
ALLOC = float(os.environ.get("SWING_ALLOC") or 
              max(0.0, 0.95 - float(os.environ.get("INTRADAY_ALLOC") or 0.10) - float(os.environ.get("SMALL_ALLOC") or 0.10)
                  - float(os.environ.get("SMALL_INTRADAY_ALLOC") or 0.05)) / len(KEYS))
ACTIONS: list[dict] = []


def now_utc():
    return datetime.now(timezone.utc)


def ts(s):
    if not s:
        return None
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00")))


def f(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def act(kind, msg, **kw):
    print(f"[{kind}] {msg}")
    ACTIONS.append({"t": now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})


def tagged_orders(days=400):
    after = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = A.all_orders(after, nested=True)
    return [o for o in out if (o.get("client_order_id") or "").startswith((TAG, XTAG))]


def holdings_and_trips(orders):
    """FIFO-match filled swing entries and exits per symbol -> (open lots, closed round trips)."""
    fills = sorted((o for o in orders if f(o.get("filled_qty"), 0) > 0), key=lambda o: o["filled_at"])
    lots, trips = {}, []                       # lots keyed by (method, symbol)
    for o in fills:
        sym, qty, px, t = o["symbol"], f(o["filled_qty"]), f(o["filled_avg_price"]), o["filled_at"]
        cid = o["client_order_id"]
        parts = cid.split("-")
        if cid.startswith(TAG) and o["side"] == "buy":
            lots.setdefault((parts[1], sym), []).append({"qty": qty, "px": px, "t0": t, "method": parts[1]})
        elif cid.startswith(XTAG) and o["side"] == "sell":
            left, reason = qty, parts[1]
            key = parts[2] if len(parts) >= 5 else next((m for m, s_ in lots if s_ == sym and lots[(m, s_)]), None)
            while left > 1e-9 and lots.get((key, sym)):
                lot = lots[(key, sym)][0]
                q = min(left, lot["qty"])
                trips.append({"sym": sym, "method": lot["method"], "t0": lot["t0"], "t1": t, "entry": lot["px"],
                              "exit": px, "qty": q, "pnl": (px - lot["px"]) * q, "pct": (px / lot["px"] - 1) * 100,
                              "reason": reason})
                lot["qty"] -= q
                left -= q
                if lot["qty"] <= 1e-9:
                    lots[(key, sym)].pop(0)
    held = {(m, s): {"qty": sum(l["qty"] for l in ls), "t0": ls[0]["t0"], "method": m,
                     "entry": sum(l["qty"] * l["px"] for l in ls) / max(1e-9, sum(l["qty"] for l in ls))}
            for (m, s), ls in lots.items() if ls}
    trips.sort(key=lambda t: t["t1"], reverse=True)
    return held, trips


def calendar(start: date, end: date):
    rows = A.trade("GET", "/v2/calendar", start=start.isoformat(), end=end.isoformat()) or []
    return [date.fromisoformat(r["date"]) for r in rows]


def apply_calendar(bars, sessions):
    """Exact trading-day-of-month fields from the exchange calendar (bars alone can't know the month's end)."""
    by_month = {}
    for d in sessions:
        by_month.setdefault((d.year, d.month), []).append(d)
    for b in bars:
        days = by_month.get((b["d"].year, b["d"].month))
        if days and b["d"] in days:
            k = days.index(b["d"])
            b["tdm"], b["tdm_end"] = k + 1, k - len(days)


def stats(trips):
    if not trips:
        return {"trades": 0}
    wins = [t for t in trips if t["pnl"] > 0]
    gw, gl = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in trips if t["pnl"] <= 0)
    return {"trades": len(trips), "wins": len(wins), "win_rate": len(wins) / len(trips), "net_pnl": gw - gl,
            "profit_factor": gw / gl if gl else None, "best": max(t["pnl"] for t in trips),
            "worst": min(t["pnl"] for t in trips)}


def next_turn(sessions, today):
    """For TOM: the next entry/exit dates from the calendar (for the dashboard)."""
    by_month = {}
    for d in sessions:
        by_month.setdefault((d.year, d.month), []).append(d)
    for (y, m), days in sorted(by_month.items()):
        nxt = by_month.get((y + (m == 12), m % 12 + 1))
        if len(days) >= 2 and nxt and len(nxt) >= 4 and days[-1] >= today:
            return {"buy_open": days[-1].isoformat(), "sell_open": nxt[3].isoformat()}
    return None


def main():
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "enabled": enabled, "method": ",".join(KEYS),
           "name": " + ".join(MS[k].name.split(" · ")[0] for k in KEYS), "settings": {k: MS[k].cfg for k in KEYS},
           "alloc": ALLOC * len(KEYS)}
    try:
        now = now_utc()
        today = now.astimezone(S.ET).date()
        t_et = now.astimezone(S.ET).time()
        sessions = calendar(today - timedelta(days=45), today + timedelta(days=45))
        orders = tagged_orders()
        held, trips = holdings_and_trips(orders)
        day_of = lambda o: ts(o.get("submitted_at") or o.get("created_at")).astimezone(S.ET).date()
        trading_day = today in sessions
        window = "opg" if dtime(8, 0) <= t_et <= dtime(9, 27) else ("market" if dtime(9, 31) <= t_et <= dtime(15, 30) else None)
        todo = [k for k in KEYS if not any(day_of(o) == today and (o["client_order_id"].startswith(f"{TAG}{k}-") or
                                                                    f"-{k}-" in o["client_order_id"][len(XTAG):])
                                           for o in orders if o.get("submitted_at") or o.get("created_at"))]
        if trading_day and window and todo:
            prev = [d for d in sessions if d < today]
            decision_day = prev[-1] if prev else None
            univ = sorted({s for k in todo for s in MS[k].universe()} | {"SPY"})
            raw = A.bars(univ, "1Day", (now - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
            series = {s: W.add_daily_indicators([b for b in W.daily_bars(r) if b["d"] <= decision_day])
                      for s, r in raw.items()}
            hist = calendar(decision_day - timedelta(days=40), today + timedelta(days=40))
            for bars in series.values():
                apply_calendar(bars, hist)
            if "rotation" in todo:
                W.add_ranks(series)
            if "picks" in todo:
                import picks as PK
                PK.annotate_ranks(series, MS["picks"].cfg["period"], [s for s in PK.UNIVERSE if s in series],
                                  dates=[decision_day])
            spy = series.get("SPY", [None])[-1]
            positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
            account = A.trade("GET", "/v2/account")
            mine = {s for (_, s) in held}
            for k in todo:
                Mk, plan = MS[k], []
                own = {s: h for (m, s), h in held.items() if m == k}
                for s, h in own.items():
                    bars = series.get(s)
                    if not bars or bars[-1]["d"] != decision_day:
                        continue
                    b = bars[-1]
                    i0 = next((x["i"] for x in bars if x["d"] >= ts(h["t0"]).astimezone(S.ET).date()), b["i"])
                    why = Mk.exit(b, {"side": "long", "t0": ts(h["t0"]).astimezone(S.ET).date(), "i0": i0})
                    if why:
                        plan.append(("sell", s, int(h["qty"]), why))
                equity = f(account["equity"]) * ALLOC
                slots = Mk.cfg["max_positions"] - (len(own) - sum(1 for p in plan if p[0] == "sell"))
                cands = []
                for s in Mk.universe():
                    bars = series.get(s)
                    if not bars or bars[-1]["d"] != decision_day or s in own:
                        continue
                    if s in positions or s in mine:   # held by another method, the intraday bot or by hand
                        continue
                    sig = Mk.signal(bars[-1], spy)
                    if sig and sig[0] == "long":
                        cands.append((sig[1], s, bars[-1]))
                for _, s, b in sorted(cands, reverse=True)[:max(0, slots)]:
                    qty = int(equity * Mk.cfg["max_notional_pct"] // b["c"])
                    if qty > 0:
                        plan.append(("buy", s, qty, "signal"))
                        mine.add(s)
                for side, s, qty, why in plan:
                    if side == "buy" and not enabled:
                        act("skip", f"{k}: BUY {qty} {s} skipped: bot disabled")
                        continue
                    stamp = int(time.time())
                    cid = f"{TAG}{k}-{s}-{stamp}" if side == "buy" else f"{XTAG}{why.replace(' ', '_').replace('-', '_')}-{k}-{s}-{stamp}"
                    A.trade("POST", "/v2/orders", {"symbol": s, "qty": str(qty), "side": side, "type": "market",
                                                   "time_in_force": "opg" if window == "opg" else "day",
                                                   "client_order_id": cid})
                    act("entry" if side == "buy" else "exit",
                        f"{k.upper()}: {side.upper()} {qty} {s} at {'the open' if window == 'opg' else 'market'} ({why}; decided on {decision_day} close)", sym=s, method=k)
                if not plan:
                    act("info", f"{k.upper()}: no orders today (decided on {decision_day} close)", method=k)
        orders = tagged_orders()
        held, trips = holdings_and_trips(orders)
        positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
        out["holdings"] = [{"sym": s, "qty": h["qty"], "entry": h["entry"], "t0": h["t0"], "method": m,
                            "price": f(positions.get(s, {}).get("current_price")),
                            "upl": f(positions.get(s, {}).get("unrealized_pl"))} for (m, s), h in held.items()]
        out["trades"], out["stats"] = trips[:60], stats(trips)
        out["methods"] = [{"key": k, "name": MS[k].name, "alloc": ALLOC,
                           "stats": stats([t for t in trips if t["method"] == k]),
                           "holdings": sum(1 for (m, _) in held if m == k)} for k in KEYS]
        out["pending"] = [{"t": o.get("submitted_at"), "sym": o["symbol"], "side": o["side"], "qty": f(o.get("qty")),
                           "tif": o.get("time_in_force"), "status": o["status"]}
                          for o in orders if o["status"] in ("new", "accepted", "pending_new", "held")]
        out["schedule"] = next_turn(sessions, today) if {"tom", "core"} & set(KEYS) else None
        out["status"] = "disabled" if not enabled else ("trading day" if trading_day else "market closed")
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = ACTIONS
    with open("swing_bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"), default=str)
    print("swing bot:", out.get("status"), "| actions:", len(ACTIONS))


if __name__ == "__main__":
    main()
