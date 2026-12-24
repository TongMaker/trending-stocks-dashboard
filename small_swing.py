"""Small-company paper bot, multi-day version -> small_swing.json (run every tick by live.py; stateless).

Rule tested in research_smallswing.py: every session take the screen's ranking (small_caps.json, data to yesterday's
close), hold the TOP names in equal slots, keep a name until it leaves the top KEEP, sell it when it trades STOP below
its entry (a resting GTC stop at Alpaca), and open new positions at WEAK size while SPY closed below its 200-day average.
A stopped name is not rebought for a week. Buys and list exits wait until 10:35 ET: at 09:31 the gap between bid and ask
costs about 0.40% a side, at 10:35 0.06% (measured, research_daily.py timing); the stop works all session. Orders are tagged `ss-` / `ssx-<why>-`; symbols held by another bot are never touched.
Env: SMALL_ALLOC (share of equity, default 0.10), SMALL_WEAK (default 0.5; 0 = cash below the average), BOT_ENABLED.
"""
from __future__ import annotations

import os
import time
import traceback
from datetime import time as dtime, timedelta

import alpaca_api as A
import strategy as S
import trader as T            # shared helpers only: now_utc, ts, f, cancel_for
from common import LIVE, Actions, bot_enabled, read_json, spy_trend, write_json

TAG, XTAG = "ss-", "ssx-"
TOP, KEEP, STOP, BLOCK_DAYS = 10, 30, 0.15, 7
FROM, UNTIL = dtime(10, 35), dtime(15, 30)             # ET: when it buys and changes its list
ALLOC = float(os.environ.get("SMALL_ALLOC") or 0.10)
WEAK = float(os.environ.get("SMALL_WEAK") or 0.5)      # position size while SPY is below its 200-day average (0 = cash)


def orders_and_trips(orders):
    """Average-cost holdings and closed trades from this bot's own fills."""
    held, trips = {}, []
    for o in sorted((o for o in orders if T.f(o.get("filled_qty"), 0) > 0), key=lambda o: o["filled_at"]):
        s, q, p, t = o["symbol"], T.f(o["filled_qty"]), T.f(o["filled_avg_price"]), o["filled_at"]
        if o["client_order_id"].startswith(TAG):
            h = held.setdefault(s, {"qty": 0.0, "entry": 0.0, "t0": t})
            h["entry"] = (h["entry"] * h["qty"] + p * q) / (h["qty"] + q)
            h["qty"] += q
        elif s in held:
            h = held[s]
            q = min(q, h["qty"])
            trips.append({"sym": s, "side": "long", "method": "swing", "t0": h["t0"], "t1": t, "entry": h["entry"], "exit": p,
                          "qty": q, "pnl": (p - h["entry"]) * q, "r": (p / h["entry"] - 1) / STOP, "reason": o["client_order_id"].split("-")[1].replace("_", " ")})
            h["qty"] -= q
            if h["qty"] < 1e-6:
                del held[s]
    return held, trips[::-1]


def gain_curve(books, now):
    """Total gain ($, open + closed) of the small-company books since their first trade: [[iso time, $], ...].
    Rebuilt from price bars; the last point is the live value from Alpaca's positions. A stock without a bar yet counts as 0."""
    legs = [(t["sym"], T.ts(t["t0"]), T.ts(t["t1"]), t["entry"], t["qty"], t["side"], t["pnl"])
            for b in books for t in b.get("trades") or []]
    held = [p for b in books for p in b.get("positions") or [] if p.get("managed") and p.get("t0")]
    legs += [(p["sym"], T.ts(p["t0"]), None, p["entry"], abs(p["qty"]), p["side"], None) for p in held]
    if not legs:
        return []
    first = min(l[1] for l in legs)
    days = (now - first).days
    tf, step = ("5Min", 5) if days < 3 else ("1Hour", 60) if days < 45 else ("1Day", 390)
    marks = {}
    for s, rows in A.bars(sorted({l[0] for l in legs}), tf, (first - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")).items():
        for r in rows:
            et = T.ts(r["t"]).astimezone(S.ET)
            if tf == "1Day":
                et = et.replace(hour=9, minute=30)
            elif not dtime(9, 0) <= et.time() < dtime(16, 0):
                continue
            end = min(et + timedelta(minutes=step), et.replace(hour=16, minute=0))
            if first < end <= now:
                marks.setdefault(end, {})[s] = r["c"]
    out, last = [[first.isoformat(timespec="seconds"), 0.0]], {}
    for t in sorted(marks):
        last.update({s: (t, c) for s, c in marks[t].items()})
        total = 0.0
        for s, t0, t1, entry, qty, side, pnl in legs:
            if t1 and t1 <= t:
                total += pnl
            elif t0 < t and s in last and last[s][0] > t0:
                total += (last[s][1] - entry) * qty * (-1 if side == "short" else 1)
        out.append([t.astimezone(now.tzinfo).isoformat(timespec="seconds"), round(total, 2)])
    live = sum(l[6] or 0 for l in legs) + sum(p.get("upl") or 0 for p in held)
    out.append([now.isoformat(timespec="seconds"), round(live, 2)])
    return out[:1] + out[1:][-600:]


def main():
    acts = act = Actions("small ")
    enabled = bot_enabled()
    out = {"as_of": T.now_utc().isoformat(timespec="seconds"), "enabled": enabled, "mode": "multi-day", "alloc": ALLOC,
           "strategy": "Daily re-ranked top 10, held for days", "rules": {"top": TOP, "keep": KEEP, "stop": STOP, "weak": WEAK}}
    try:
        now = T.now_utc()
        et = now.astimezone(S.ET)
        is_open = bool(A.trade("GET", "/v2/clock").get("is_open"))
        after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

        def state():
            """Its own orders, open holdings and closed trades, and every position of the account."""
            orders = [o for o in A.all_orders(after) if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
            held, trips = orders_and_trips(orders)
            positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
            gone = [s for s, h in held.items() if s not in positions and now - T.ts(h["t0"]) > timedelta(days=1)
                    and not any(o["symbol"] == s and o["status"] in LIVE for o in orders)]
            if positions and len(gone) <= 2:             # bought out, renamed or sold by hand: the place is free again (more at once = a bad answer)
                out["gone"] = {s: held.pop(s) for s in gone}
            for s, h in held.items():                    # Alpaca's own numbers: they follow splits, fills do not
                if s in positions:
                    h["qty"], h["entry"] = T.f(positions[s]["qty"]), T.f(positions[s]["avg_entry_price"], h["entry"])
            return orders, held, trips, positions
        orders, held, trips, positions = state()
        sc = read_json("small_caps.json")                        # not there yet right after a start: hold, do nothing
        rows = [r["sym"] for r in sc.get("rows") or []]
        fresh = sc.get("as_of_day") == et.date().isoformat() and len(rows) >= KEEP
        out["universe"] = rows[:TOP]
        out["trend"] = spy_trend(now)
        trend = out["trend"]["on"]                           # None = unknown: keep, do not buy
        if is_open:
            is_stop = lambda o: o["client_order_id"].startswith(f"{XTAG}stop-")
            busy = {o["symbol"] for o in orders if o["status"] in LIVE and not is_stop(o)}
            guarded = {o["symbol"] for o in orders if o["status"] in LIVE and is_stop(o)}
            day = lambda o, k="submitted_at": o.get(k) and T.ts(o[k]).astimezone(S.ET).date() == et.date()

            def send(side, s, qty, why, **kw):
                tag = TAG if side == "buy" else f"{XTAG}{why}-"
                try:
                    A.trade("POST", "/v2/orders", {"symbol": s, "qty": f"{qty:g}", "side": side, "type": "market",
                                                   "time_in_force": "day", "client_order_id": f"{tag}{s}-{int(time.time())}", **kw})
                    act("entry" if side == "buy" else "protect" if kw else "exit",
                        f"{side.upper()} {qty:g} {s} ({why.replace('_', ' ')}{' at ' + kw['stop_price'] if kw else ''})", sym=s)
                    return True
                except Exception as e:
                    act("error", f"{side} {s}: {str(e)[:160]}", sym=s)
            keep = set(rows[:KEEP])
            for s, h in held.items():
                if s in busy or s not in positions or h["qty"] <= 0:
                    continue
                px, line = T.f(positions[s].get("current_price")), h["entry"] * (1 - STOP)
                why = (None if et.time() < FROM else f"left_top_{KEEP}" if fresh and s not in keep else
                       "market_below_200_day" if trend is False and WEAK == 0 else None)
                if why or (px and px <= line and s not in guarded):
                    if s in guarded and not T.cancel_for(s):
                        act("error", f"{s}: could not cancel its stop before selling", sym=s)
                        continue
                    if send("sell", s, h["qty"], why or "stop"):
                        busy.add(s)
                elif s not in guarded:                       # the stop rests at Alpaca, so it works without this runner
                    send("sell", s, h["qty"], "stop", type="stop", stop_price=f"{line:.2f}", time_in_force="gtc")
            stops = [o for o in orders if is_stop(o) and T.f(o.get("filled_qty"), 0) > 0]
            stopped = {o["symbol"] for o in stops if T.ts(o["filled_at"]) > now - timedelta(days=BLOCK_DAYS)}
            size = 1.0 if trend else WEAK if trend is False else 0.0
            if FROM <= et.time() <= UNTIL and fresh and size and enabled:
                bought = {o["symbol"] for o in orders if o["client_order_id"].startswith(TAG) and day(o)}
                slots = (TOP - sum(1 for s in held if s not in busy) - sum(1 for s in busy if s not in held)
                         - sum(1 for o in stops if day(o, "filled_at")))       # a slot freed by a stop refills tomorrow
                slot = T.f(A.trade("GET", "/v2/account")["equity"]) * ALLOC / TOP * size
                want = [s for s in rows[:TOP] if s not in positions and s not in held and s not in busy | stopped | bought]
                for s in want[:max(0, slots)]:
                    try:
                        qty = int(slot // A.latest_trade(s))
                    except Exception as e:
                        act("error", f"no price for {s}: {str(e)[:120]}", sym=s)
                        continue
                    if qty > 0:
                        send("buy", s, qty, f"rank_{rows.index(s) + 1}")
            if acts:
                orders, held, trips, positions = state()
        out["positions"] = [{"sym": s, "managed": True, "method": "swing", "side": "long", "qty": h["qty"], "entry": h["entry"],
                             "price": T.f(positions.get(s, {}).get("current_price")), "t0": h["t0"], "stop": round(h["entry"] * (1 - STOP), 2),
                             "upl": T.f(positions.get(s, {}).get("unrealized_pl"))} for s, h in held.items()]
        out["trades"], out["stats"] = trips[:60], T.trade_stats(trips)
        out["methods"] = [{"key": "swing", "stats": out["stats"]}]
        out["status"] = ("disabled" if not enabled else "market closed" if not is_open else
                         "in cash" if trend is False and WEAK == 0 and not held else "active")
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = acts
    write_json("small_swing.json", out)
    print("small bot:", out["status"], "| actions:", len(acts))


if __name__ == "__main__":
    main()
