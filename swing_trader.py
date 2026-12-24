"""The daily SPY bot on the Alpaca PAPER account (one decision per day) -> run/daily.json.

Runs on every scheduled workflow tick but acts at most once per trading day:
  * 08:00–09:27 ET: decide from yesterday's close and send market orders that wait for the bell — the same fills the
    backtest assumes (next day's open). Plain "day" orders: the paper account let a market-on-open ("opg") order
    expire unfilled on Dec 24 2026.
  * if that window was missed (delayed runs) or the order was rejected or expired, it sends a market order while the
    market is open, until 15:30 ET. An order cancelled by hand is not sent again that day.
It reads its own history from orders tagged `sw-<method>-` (entries) and `swx-<reason>-` (exits); positions it did
not open are never touched. Each method uses SWING_ALLOC of account equity; the intraday bot uses INTRADAY_ALLOC.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY, BOT_ENABLED,
     SWING_STRATEGY  comma-separated daily methods (default "core" — SPY above its 200-day average plus the turn of
                     the month and the year's last five sessions, swing.Core), each with its own tagged orders,
     SWING_ALLOC     share of account equity per method (default: what the intraday bot leaves, INTRADAY_ALLOC
                     default 0.10, and the small-company bots, SMALL_ALLOC 0.10 + SMALL_INTRADAY_ALLOC 0.05, leave,
                     minus 5% cash for option-spread collateral, split across the daily methods -> CORE gets 70%).
"""
from __future__ import annotations

import os
import time
from datetime import date, time as dtime, timedelta

import alpaca_api as A
import swing as W
from common import ET, Actions, f, long_book, position, run_bot, spy_trend, ts

TAG, XTAG = "sw-", "swx-"
KEYS = [k.strip() for k in (os.environ.get("SWING_STRATEGY") or "core").lower().split(",") if k.strip() in W.SWING] or ["core"]
MS = {k: W.make(k) for k in KEYS}
ALLOC = float(os.environ.get("SWING_ALLOC") or
              max(0.0, 0.95 - float(os.environ.get("INTRADAY_ALLOC") or 0.10) - float(os.environ.get("SMALL_ALLOC") or 0.10)
                  - float(os.environ.get("SMALL_INTRADAY_ALLOC") or 0.05)) / len(KEYS))
act = Actions("daily ")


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


def next_turn(sessions, today):
    """The next calendar trade (month turn, or the year's last five sessions), for the dashboard."""
    by_month = {}
    for d in sessions:
        by_month.setdefault((d.year, d.month), []).append(d)
    for (y, m), days in sorted(by_month.items()):
        nxt = by_month.get((y + (m == 12), m % 12 + 1))
        if len(days) >= 2 and nxt and len(nxt) >= 4 and days[-1] >= today:
            first = days[-5] if m == 12 and "core" in KEYS and len(days) >= 5 else days[-1]
            return {"buy_open": first.isoformat(), "sell_open": nxt[3].isoformat()}
    return None


def method_of(o):
    """sw-<method>-<sym>-<time> and swx-<reason>-<method>-<sym>-<time>"""
    x = o["client_order_id"].split("-")
    return x[1] if x[0] == TAG[:-1] else x[2]


def tick(out, now):
    et = now.astimezone(ET)
    today, t_et = et.date(), et.time()
    after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def state():
        orders = [o for o in A.all_orders(after, nested=True) if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
        return orders, *long_book(orders, TAG, method_of)
    sessions = calendar(today - timedelta(days=45), today + timedelta(days=45))
    orders, held, trips = state()
    day_of = lambda o: ts(o.get("submitted_at") or o.get("created_at")).astimezone(ET).date()
    is_open = bool(A.trade("GET", "/v2/clock").get("is_open"))             # the calendar's early closes included
    window = "open" if dtime(8, 0) <= t_et <= dtime(9, 27) else "market" if is_open and dtime(9, 31) <= t_et <= dtime(15, 30) else None
    sent = {k: [o for o in orders if (o.get("submitted_at") or o.get("created_at")) and day_of(o) == today and method_of(o) == k] for k in KEYS}
    lost = lambda o: not f(o.get("filled_qty"), 0) and o["status"] in ("expired", "rejected")
    todo = [k for k in KEYS if all(map(lost, sent[k])) and len(sent[k]) < 3]          # nothing sent today, or nothing came of it
    if today in sessions and window and todo:
        trade_day(out, now, sessions, held, todo, window)
        if any(a["kind"] in ("entry", "exit") for a in act):
            orders, held, trips = state()
    positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
    now_of = lambda s, k: f((positions.get(s) or {}).get(k))
    out["schedule"] = next_turn(sessions, today) if {"tom", "core"} & set(KEYS) else None
    out["trend"] = spy_trend(now)
    return ([position(s, m, "long", h["qty"], h["entry"], h["t0"], now_of(s, "current_price"), now_of(s, "unrealized_pl")) for (m, s), h in held.items()],
            trips, orders, "active" if is_open else "market closed")


def trade_day(out, now, sessions, held, todo, window):
    """Decide from the previous close and send the day's orders."""
    today = now.astimezone(ET).date()
    decision_day = [d for d in sessions if d < today][-1]
    univ = sorted({s for k in todo for s in MS[k].universe()} | {"SPY"})
    raw = A.bars(univ, "1Day", (now - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="all")
    series = {s: W.add_daily_indicators([b for b in W.daily_bars(r) if b["d"] <= decision_day]) for s, r in raw.items()}
    hist = calendar(decision_day - timedelta(days=40), today + timedelta(days=40))
    for bars in series.values():
        apply_calendar(bars, hist)
    if "rotation" in todo:
        W.add_ranks(series)
    if "picks" in todo:
        import picks as PK
        PK.annotate_ranks(series, MS["picks"].cfg["period"], [s for s in PK.UNIVERSE if s in series], dates=[decision_day])
    spy = series.get("SPY", [None])[-1]
    if spy and spy["d"] == decision_day:
        spy["above200"] = spy_trend(now)["on"]                   # the same answer the small-company and options bots act on
    positions = {p["symbol"] for p in (A.trade("GET", "/v2/positions") or [])}
    account = A.trade("GET", "/v2/account")
    room = f(account.get("regt_buying_power"), 1e12) * 0.97        # what may be held overnight (option collateral uses some)
    mine = {s for (_, s) in held}
    for k in todo:
        Mk, plan = MS[k], []
        own = {s: h for (m, s), h in held.items() if m == k}
        for s, h in own.items():
            bars = series.get(s)
            if not bars or bars[-1]["d"] != decision_day:
                continue
            b, t0 = bars[-1], ts(h["t0"]).astimezone(ET).date()
            why = Mk.exit(b, {"side": "long", "t0": t0, "i0": next((x["i"] for x in bars if x["d"] >= t0), b["i"])})
            if why:
                plan.append(("sell", s, int(h["qty"]), why))
        equity = f(account["equity"]) * ALLOC
        slots = Mk.cfg["max_positions"] - (len(own) - len(plan))
        cands = []
        for s in Mk.universe():
            bars = series.get(s)
            if not bars or bars[-1]["d"] != decision_day or s in own or s in positions or s in mine:   # held by another method, another bot or by hand
                continue
            sig = Mk.signal(bars[-1], spy)
            if sig and sig[0] == "long":
                cands.append((sig[1], s, bars[-1]))
        for _, s, b in sorted(cands, reverse=True)[:max(0, slots)]:
            want = int(equity * Mk.cfg["max_notional_pct"] // b["c"])
            qty = min(want, max(0, int(room // b["c"])))
            room -= qty * b["c"]
            if qty > 0:
                plan.append(("buy", s, qty, "signal" if qty == want else f"signal, cut from {want} by buying power"))
                mine.add(s)
            elif want:
                act("skip", f"{k.upper()}: no buying power left for {want} {s}", sym=s, method=k)
        for side, s, qty, why in plan:
            if side == "buy" and not out["enabled"]:
                act("skip", f"{k}: BUY {qty} {s} skipped: bot disabled")
                continue
            stamp = int(time.time())
            cid = f"{TAG}{k}-{s}-{stamp}" if side == "buy" else f"{XTAG}{why.replace(' ', '_').replace('-', '_')}-{k}-{s}-{stamp}"
            try:
                A.trade("POST", "/v2/orders", {"symbol": s, "qty": str(qty), "side": side, "type": "market", "time_in_force": "day", "client_order_id": cid})
            except A.AlpacaError as e:                      # the other orders still go out; this one is tried again next tick
                act("error", f"{k.upper()}: {side.upper()} {qty} {s} rejected: {str(e)[:140]}", sym=s, method=k)
                continue
            act("entry" if side == "buy" else "exit",
                f"{k.upper()}: {side.upper()} {qty} {s} at {'the open' if window == 'open' else 'market'} ({why}; decided on {decision_day} close)", sym=s, method=k)
        if not plan:
            act("info", f"{k.upper()}: no orders today (decided on {decision_day} close)", method=k)


def main():
    return run_bot("daily", ALLOC * len(KEYS), tick, act)


if __name__ == "__main__":
    main()
