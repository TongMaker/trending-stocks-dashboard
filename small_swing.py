"""Small-company paper bot, multi-day version -> small_bot.json (run every tick by live.py; stateless).

Rule tested in research_smallswing.py: every session take the screen's ranking (small_caps.json, data to yesterday's
close), hold the TOP names in equal slots, keep a name until it leaves the top KEEP, sell it when it trades STOP below
its entry, and hold nothing while SPY closed below its 200-day average. A stopped name is not rebought for a week.
Trades 09:31-10:30 ET (the test assumes the open); stops and exits all session. Orders are tagged `ss-` / `ssx-<why>-`;
symbols held by another bot are never touched.
Env: SMALL_ALLOC (share of equity, default 0.10), BOT_ENABLED.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from datetime import time as dtime, timedelta

import alpaca_api as A
import strategy as S
import trader as T            # shared helpers only: now_utc, ts, f

TAG, XTAG = "ss-", "ssx-"
TOP, KEEP, STOP, BLOCK_DAYS = 10, 20, 0.15, 7
ALLOC = float(os.environ.get("SMALL_ALLOC") or 0.10)
LIVE = ("new", "accepted", "pending_new", "partially_filled", "held", "accepted_for_bidding", "pending_cancel")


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
                          "qty": q, "pnl": (p - h["entry"]) * q, "reason": o["client_order_id"].split("-")[1].replace("_", " ")})
            h["qty"] -= q
            if h["qty"] < 1e-6:
                del held[s]
    return held, trips[::-1]


def main():
    acts = []

    def act(kind, msg, **kw):
        print(f"[small {kind}] {msg}")
        acts.append({"t": T.now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    out = {"as_of": T.now_utc().isoformat(timespec="seconds"), "enabled": enabled, "mode": "multi-day", "alloc": ALLOC,
           "strategy": "Daily re-ranked top 10, held for days", "rules": {"top": TOP, "keep": KEEP, "stop": STOP}}
    try:
        now = T.now_utc()
        et = now.astimezone(S.ET)
        is_open = bool(A.trade("GET", "/v2/clock").get("is_open"))
        after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

        def mine():
            got, until = {}, None                      # 500 per page and all bots share the account: page back
            for _ in range(20):
                page = A.trade("GET", "/v2/orders", status="all", limit=500, after=after, direction="desc",
                               **({"until": until} if until else {})) or []
                fresh = [o for o in page if o["id"] not in got]
                got.update({o["id"]: o for o in fresh})
                if len(page) < 500 or not fresh:
                    break
                until = page[-1]["submitted_at"]
            return [o for o in got.values() if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
        orders = mine()
        held, trips = orders_and_trips(orders)
        positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
        rows, fresh = [], False
        try:
            with open("small_caps.json") as fh:
                sc = json.load(fh)
            rows = [r["sym"] for r in sc.get("rows") or []]
            fresh = sc.get("as_of_day") == et.date().isoformat() and len(rows) >= KEEP
        except Exception as e:
            act("error", f"small_caps.json unreadable: {e}")
        out["universe"] = rows[:TOP]
        spy = A.bars(["SPY"], "1Day", (now - timedelta(days=330)).strftime("%Y-%m-%dT%H:%M:%SZ")).get("SPY") or []
        c = [b["c"] for b in spy if S.datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(S.ET).date() < et.date()]
        trend = c[-1] > sum(c[-200:]) / 200 if len(c) >= 200 else None        # None = unknown: keep, do not buy
        out["trend"] = {"on": trend, "spy": c[-1] if c else None, "ma200": round(sum(c[-200:]) / 200, 2) if len(c) >= 200 else None}
        if is_open:
            busy = {o["symbol"] for o in orders if o["status"] in LIVE}
            today = [o for o in orders if T.ts(o["submitted_at"]).astimezone(S.ET).date() == et.date()]
            window = dtime(9, 31) <= et.time() <= dtime(10, 30)

            def send(side, s, qty, why):
                tag = TAG if side == "buy" else f"{XTAG}{why}-"
                try:
                    A.trade("POST", "/v2/orders", {"symbol": s, "qty": f"{qty:g}", "side": side, "type": "market",
                                                   "time_in_force": "day", "client_order_id": f"{tag}{s}-{int(time.time())}"})
                    act("entry" if side == "buy" else "exit", f"{side.upper()} {qty:g} {s} ({why.replace('_', ' ')})", sym=s)
                except Exception as e:
                    act("error", f"{side} {s}: {str(e)[:160]}", sym=s)
            keep = set(rows[:KEEP])
            for s, h in held.items():
                px = T.f(positions.get(s, {}).get("current_price"))
                if s in busy or s not in positions:
                    continue
                why = ("stop" if px and px <= h["entry"] * (1 - STOP) else
                       "market_below_200_day" if trend is False else "left_top_20" if fresh and s not in keep else None)
                if why:
                    send("sell", s, h["qty"], why)
                    busy.add(s)
            stopped = {o["symbol"] for o in orders if o["client_order_id"].startswith(f"{XTAG}stop-")
                       and T.ts(o["submitted_at"]) > now - timedelta(days=BLOCK_DAYS)}
            if window and fresh and trend and enabled:
                bought = {o["symbol"] for o in today if o["client_order_id"].startswith(TAG)}
                slots = TOP - sum(1 for s in held if s not in busy) - sum(1 for s in busy if s not in held)
                slot = T.f(A.trade("GET", "/v2/account")["equity"]) * ALLOC / TOP
                want = [s for s in rows[:TOP] if s not in positions and s not in held and s not in busy | stopped | bought]
                quotes = A.bars(want, "1Day", (now - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")) if want and slots > 0 else {}
                for s in want[:max(0, slots)]:
                    b = quotes.get(s)
                    qty = int(slot // b[-1]["c"]) if b else 0
                    if qty > 0:
                        send("buy", s, qty, f"rank_{rows.index(s) + 1}")
            if acts:
                orders = mine()
                held, trips = orders_and_trips(orders)
                positions = {p["symbol"]: p for p in (A.trade("GET", "/v2/positions") or [])}
        out["positions"] = [{"sym": s, "managed": True, "method": "swing", "side": "long", "qty": h["qty"], "entry": h["entry"],
                             "price": T.f(positions.get(s, {}).get("current_price")), "t0": h["t0"],
                             "upl": T.f(positions.get(s, {}).get("unrealized_pl"))} for s, h in held.items()]
        out["trades"], out["stats"] = trips[:60], T.trade_stats(trips)
        out["methods"] = [{"key": "swing", "stats": out["stats"]}]
        out["status"] = ("disabled" if not enabled else "market closed" if not is_open else
                         "in cash" if trend is False and not held else "active")
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = acts
    with open("small_bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"), default=str)
    print("small bot:", out["status"], "| actions:", len(acts))


if __name__ == "__main__":
    main()
