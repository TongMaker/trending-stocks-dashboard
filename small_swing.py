"""The small-company bot on the Alpaca PAPER account (multi-day part) -> run/small.json; every tick by live.py; stateless.

Rule tested in research_smallswing.py: every session take the screen's ranking (run/small_caps.json, data to yesterday's
close), hold the TOP names in equal slots, keep a name until it leaves the top KEEP, sell it when it trades STOP below
its entry (a resting GTC stop at Alpaca), and open new positions at WEAK size while SPY closed below its 200-day average.
A stopped name is not rebought for a week. Buys and list exits wait until 10:35 ET: at 09:31 the gap between bid and ask
costs about 0.40% a side, at 10:35 0.06% (measured, research_daily.py timing); the stop works all session. Orders are tagged `ss-` / `ssx-<why>-`; symbols held by another bot are never touched.
Env: SMALL_ALLOC (share of equity, default 0.10), SMALL_WEAK (default 0.5; 0 = cash below the average), BOT_ENABLED.
"""
from __future__ import annotations

import os
import time
from datetime import time as dtime, timedelta

import alpaca_api as A
from common import ET, LIVE, Actions, f, long_book, position, read_run, run_bot, spy_trend, ts

TAG, XTAG = "ss-", "ssx-"
TOP, KEEP, STOP, BLOCK_DAYS = 10, 30, 0.15, 7
FROM, UNTIL = dtime(10, 35), dtime(15, 30)             # ET: when it buys and changes its list
ALLOC = float(os.environ.get("SMALL_ALLOC") or 0.10)
WEAK = float(os.environ.get("SMALL_WEAK") or 0.5)      # position size while SPY is below its 200-day average (0 = cash)
act = Actions("small ")


def tick(out, now):
    et = now.astimezone(ET)
    is_open = bool(A.trade("GET", "/v2/clock").get("is_open"))
    after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def state():
        """Its own orders, open holdings {symbol: ...} and closed trades, and every position of the account."""
        orders = [o for o in A.all_orders(after) if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
        book, trips = long_book(orders, TAG, lambda o: "swing", STOP)
        held = {s: h for (_, s), h in book.items()}
        positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
        gone = [s for s, h in held.items() if s not in positions and now - ts(h["t0"]) > timedelta(days=1)
                and not any(o["symbol"] == s and o["status"] in LIVE for o in orders)]
        if positions and len(gone) <= 2:                 # bought out, renamed or sold by hand: the place is free again (more at once = a bad answer)
            out["gone"] = {s: held.pop(s) for s in gone}
        for s, h in held.items():                        # Alpaca's own numbers: they follow splits, fills do not
            if s in positions:
                h["qty"], h["entry"] = f(positions[s]["qty"]), f(positions[s]["avg_entry_price"], h["entry"])
        return orders, held, trips, positions
    orders, held, trips, positions = state()
    out["rules"] = {"top": TOP, "keep": KEEP, "stop": STOP, "weak": WEAK}
    sc = read_run("small_caps")                                  # not there yet right after a start: hold, do nothing
    rows = [r["sym"] for r in sc.get("rows") or []]
    fresh = sc.get("as_of_day") == et.date().isoformat() and len(rows) >= KEEP
    out["universe"], out["trend"] = rows[:TOP], spy_trend(now)
    trend = out["trend"]["on"]                               # None = unknown: keep, do not buy
    if is_open:
        is_stop = lambda o: o["client_order_id"].startswith(f"{XTAG}stop-")
        busy = {o["symbol"] for o in orders if o["status"] in LIVE and not is_stop(o)}
        guarded = {o["symbol"] for o in orders if o["status"] in LIVE and is_stop(o)}
        day = lambda o, k="submitted_at": o.get(k) and ts(o[k]).astimezone(ET).date() == et.date()

        def send(side, s, qty, why, **kw):
            tag = TAG if side == "buy" else f"{XTAG}{why}-"
            try:
                A.trade("POST", "/v2/orders", {"symbol": s, "qty": f"{qty:g}", "side": side, "type": "market",
                                               "time_in_force": "day", "client_order_id": f"{tag}{s}-{int(time.time())}", **kw})
                act("entry" if side == "buy" else "protect" if kw else "exit",
                    f"{side.upper()} {qty:g} {s} ({why.replace('_', ' ')}{' at ' + kw['stop_price'] if kw else ''})", sym=s)
                return True
            except Exception as e:                           # one rejected order must not stop the others
                act("error", f"{side} {s}: {str(e)[:160]}", sym=s)
        keep = set(rows[:KEEP])
        for s, h in held.items():
            if s in busy or s not in positions or h["qty"] <= 0:
                continue
            px, line = f(positions[s].get("current_price")), h["entry"] * (1 - STOP)
            why = (None if et.time() < FROM else f"left_top_{KEEP}" if fresh and s not in keep else
                   "market_below_200_day" if trend is False and WEAK == 0 else None)
            if why or (px and px <= line and s not in guarded):
                if s in guarded and not A.cancel_for(s):
                    act("error", f"{s}: could not cancel its stop before selling", sym=s)
                    continue
                if send("sell", s, h["qty"], why or "stop"):
                    busy.add(s)
            elif s not in guarded:                           # the stop rests at Alpaca, so it works without this runner
                send("sell", s, h["qty"], "stop", type="stop", stop_price=f"{line:.2f}", time_in_force="gtc")
        stops = [o for o in orders if is_stop(o) and f(o.get("filled_qty"), 0) > 0]
        stopped = {o["symbol"] for o in stops if ts(o["filled_at"]) > now - timedelta(days=BLOCK_DAYS)}
        size = 1.0 if trend else WEAK if trend is False else 0.0
        if FROM <= et.time() <= UNTIL and fresh and size and out["enabled"]:
            bought = {o["symbol"] for o in orders if o["client_order_id"].startswith(TAG) and day(o)}
            slots = (TOP - sum(1 for s in held if s not in busy) - sum(1 for s in busy if s not in held)
                     - sum(1 for o in stops if day(o, "filled_at")))           # a slot freed by a stop refills tomorrow
            slot = f(A.trade("GET", "/v2/account")["equity"]) * ALLOC / TOP * size
            want = [s for s in rows[:TOP] if s not in positions and s not in held and s not in busy | stopped | bought]
            for s in want[:max(0, slots)]:
                try:
                    qty = int(slot // A.latest_trade(s))
                except Exception as e:
                    act("error", f"no price for {s}: {str(e)[:120]}", sym=s)
                    continue
                if qty > 0:
                    send("buy", s, qty, f"rank_{rows.index(s) + 1}")
        if act:
            orders, held, trips, positions = state()
    now_of = lambda s, k: f((positions.get(s) or {}).get(k))
    return ([position(s, "swing", "long", h["qty"], h["entry"], h["t0"], now_of(s, "current_price"), now_of(s, "unrealized_pl"), round(h["entry"] * (1 - STOP), 2)) for s, h in held.items()],
            trips, orders, "market closed" if not is_open else "in cash" if trend is False and WEAK == 0 and not held else "active")


def main():
    return run_bot("small", ALLOC, tick, act)


if __name__ == "__main__":
    main()
