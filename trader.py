"""One tick of the v3 short-term strategy on the Alpaca PAPER account, then a status snapshot -> bot.json.

Runs from the scheduled workflow (every ~10 min in market hours). It is stateless between runs: everything it
needs (its own entries, stops, targets, exits) is read back from Alpaca orders tagged with client_order_id
prefixes `mp3-` (entries) and `mp3x-<reason>-` (exits). Positions it did not open are shown but never touched.

Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY,
     BOT_ENABLED  ("false" pauses new entries; exits still run),
     BOT_STRATEGY (v3 | orb | mr — which method trades live; default orb).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, time as dtime, timedelta, timezone

import alpaca_api as A
import strategy as S

TAG, XTAG = "mp3-", "mp3x-"
METHOD_KEY = (os.environ.get("BOT_STRATEGY") or "orb").strip().lower()
if METHOD_KEY not in S.LIVE_METHODS:
    print(f"unknown BOT_STRATEGY {METHOD_KEY!r}; using orb")
    METHOD_KEY = "orb"
M = S.make(METHOD_KEY)          # improved settings from strategy.IMPROVED
P = M.p
MIN_PRICE = float(os.environ.get("MIN_PRICE", "5"))
UNIVERSE_N = 10
ACTIONS: list[dict] = []


def now_utc():
    return datetime.now(timezone.utc)


def ts(s):
    """Alpaca timestamps can carry nanoseconds; trim to microseconds for fromisoformat."""
    if not s:
        return None
    s = re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))
    return datetime.fromisoformat(s)


def act(kind, msg, **kw):
    print(f"[{kind}] {msg}")
    ACTIONS.append({"t": now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})


def f(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


# ---------------------------------------------------------------- broker helpers
def open_orders():
    return A.trade("GET", "/v2/orders", status="open", nested="true", limit=500) or []


def recent_orders(days=90):
    after = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return A.trade("GET", "/v2/orders", status="all", nested="true", limit=500, after=after, direction="desc") or []


def cancel_for(sym):
    for o in open_orders():
        if o["symbol"] == sym:
            try:
                A.trade("DELETE", f"/v2/orders/{o['id']}")
            except A.AlpacaError as e:
                if e.status not in (404, 422):
                    raise
    for _ in range(10):  # cancellation is asynchronous: wait until the shares are released
        if not any(o["symbol"] == sym for o in open_orders()):
            return True
        time.sleep(1)
    return False


def exit_position(pos, reason):
    sym, qty = pos["symbol"], int(abs(f(pos["qty"], 0)))
    if qty <= 0 or pos.get("side") == "short":
        return
    if not cancel_for(sym):
        act("error", f"{sym}: could not cancel bracket orders before {reason} exit")
        return
    A.trade("POST", "/v2/orders", {"symbol": sym, "qty": str(qty), "side": "sell", "type": "market",
                                   "time_in_force": "day", "client_order_id": f"{XTAG}{reason}-{sym}-{int(time.time())}"})
    act("exit", f"SELL {qty} {sym} at market ({reason} exit)", sym=sym, reason=reason)


# ---------------------------------------------------------------- trade history
def round_trips(orders):
    """Rebuild closed bot trades from tagged orders (entries = bracket parents; exits = filled leg or mp3x- order)."""
    orders = sorted(orders, key=lambda o: o.get("filled_at") or o.get("created_at") or "")
    xs = [o for o in orders if (o.get("client_order_id") or "").startswith(XTAG) and o.get("status") == "filled"]
    used, trips, open_entries = set(), [], {}
    for o in orders:
        if not (o.get("client_order_id") or "").startswith(TAG) or f(o.get("filled_qty"), 0) <= 0:
            continue
        sym, entry, qty, t0 = o["symbol"], f(o["filled_avg_price"]), f(o["filled_qty"]), o["filled_at"]
        legs = o.get("legs") or []
        stop = next((f(l.get("stop_price")) for l in legs if l.get("type") in ("stop", "stop_limit")), None)
        target = next((f(l.get("limit_price")) for l in legs if l.get("type") == "limit"), None)
        leg = next((l for l in legs if l.get("status") == "filled"), None)
        if leg:
            px, t1, why = f(leg["filled_avg_price"]), leg["filled_at"], "target" if leg["type"] == "limit" else "stop"
        else:
            x = next((x for x in xs if x["symbol"] == sym and x["id"] not in used and (x["filled_at"] or "") >= t0), None)
            if not x:
                open_entries[sym] = {"t0": t0, "entry": entry, "stop": stop, "target": target}
                continue
            used.add(x["id"])
            px, t1, why = f(x["filled_avg_price"]), x["filled_at"], x["client_order_id"].split("-")[1]
        parts = o["client_order_id"].split("-")
        method = parts[1] if len(parts) > 3 and parts[1] in S.METHODS else "v3"
        trips.append({"sym": sym, "method": method, "t0": t0, "t1": t1, "entry": entry, "exit": px, "qty": qty, "stop": stop,
                      "target": target, "pnl": (px - entry) * qty, "pct": (px / entry - 1) * 100,
                      "r": (px - entry) / (entry - stop) if stop and entry > stop else None, "reason": why})
    trips.sort(key=lambda t: t["t1"], reverse=True)
    return trips, open_entries


def trade_stats(trips):
    if not trips:
        return {"trades": 0}
    wins = [t for t in trips if t["pnl"] > 0]
    gw, gl = sum(t["pnl"] for t in wins), -sum(t["pnl"] for t in trips if t["pnl"] <= 0)
    rs = [t["r"] for t in trips if t["r"] is not None]
    return {"trades": len(trips), "wins": len(wins), "win_rate": len(wins) / len(trips),
            "profit_factor": gw / gl if gl else None, "net_pnl": gw - gl,
            "avg_r": sum(rs) / len(rs) if rs else None, "best": max(t["pnl"] for t in trips),
            "worst": min(t["pnl"] for t in trips)}


# ---------------------------------------------------------------- the tick
def scan_and_trade(clock, account, positions, orders, enabled):
    """Evaluate the universe on completed 5-minute bars; place bracket entries for fresh signals."""
    now = now_utc()
    now_et = now.astimezone(S.ET)
    trips, open_entries = round_trips(orders)
    today = now_et.date().isoformat()
    entries_today, cooldown = {}, {}
    for o in orders:
        cid = o.get("client_order_id") or ""
        if cid.startswith(TAG) and (o.get("filled_at") or "") and ts(o["filled_at"]).astimezone(S.ET).date().isoformat() == today:
            entries_today[o["symbol"]] = entries_today.get(o["symbol"], 0) + 1
    for t in trips:
        if t["reason"] == "stop":
            until = ts(t["t1"]) + timedelta(minutes=P.cooldown_min)
            if until > now:
                cooldown[t["sym"]] = until

    universe = A.most_active(50)
    if os.environ.get("BOT_UNIVERSE", "").strip().lower() == "picks" and os.path.exists("picks.json"):
        with open("picks.json") as fh:          # the day-trade picks list (picks.py, previous close)
            universe = [r["sym"] for r in json.load(fh)["periods"]["day"]["top"][:UNIVERSE_N]] or universe
    start = (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = A.bars(universe + ["SPY"], "5Min", start)
    series = {}
    for s, rows in raw.items():
        bars = [b for b in S.to_bars(rows, 5) if b["end"] <= now]  # completed bars only
        if len(bars) > P.warmup_bars:
            series[s] = S.add_indicators(bars)
    spy = series.pop("SPY", None)
    picked = [s for s in universe if s in series and series[s][-1]["c"] >= MIN_PRICE][:UNIVERSE_N]

    held = {p["symbol"] for p in positions}
    busy = {o["symbol"] for o in open_orders()}
    bot_positions = [p for p in positions if p["symbol"] in open_entries]
    alloc = float(os.environ.get("INTRADAY_ALLOC") or 1 / 3)   # the daily methods use the rest
    equity, cash = f(account["equity"]) * alloc, f(account["cash"]) * alloc
    full_eq = f(account["equity"])   # daily-loss check on the whole account, not the allocation
    day_pl = full_eq / f(account["last_equity"], full_eq) - 1 if f(account.get("last_equity")) else 0.0
    halted = day_pl <= P.daily_loss_halt
    t_et = now_et.time()
    scanner = []
    slots = P.max_positions - len(bot_positions)
    for s in picked:
        bars = series[s]
        b = bars[-1]
        fresh = (now - b["end"]) <= timedelta(minutes=11)
        sig_bar, ok, why = None, False, "no recent bar"
        for cand in reversed(bars[-2:]):                 # runs are ~10 min apart: look at the last two bars
            if now - cand["end"] > timedelta(minutes=11):
                continue
            ok, why = M.check(cand, S.spy_bar_at(spy, cand["end"]))
            if ok:
                sig_bar = cand
                break
        row = {"sym": s, "price": b["c"], "day_pct": (b["c"] / b["prev_close"] - 1) * 100 if b["prev_close"] else None,
               "vs_vwap": (b["c"] / b["vwap"] - 1) * 100, "trend": b["ema9"] > b["ema21"], "rsi": b["rsi"],
               "atr_pct": b["atr"] / b["c"] * 100 if b["atr"] else None, "signal": ok, "note": why, "action": ""}
        scanner.append(row)
        if not ok:
            continue
        reason = None
        if not clock.get("is_open"):
            reason = "market closed"
        elif not enabled:
            reason = "bot disabled (BOT_ENABLED=false)"
        elif halted:
            reason = f"daily loss limit hit ({day_pl*100:.1f}%)"
        elif not (P.entry_start <= t_et <= P.entry_end):
            reason = "outside entry window"
        elif s in held or s in busy:
            reason = "already in position / order pending"
        elif slots <= 0:
            reason = f"max {P.max_positions} positions"
        elif entries_today.get(s, 0) >= P.max_entries_per_day:
            reason = "max entries today"
        elif s in cooldown:
            reason = "cooldown after stop"
        if reason:
            row["action"] = "skipped: " + reason
            continue
        limit = M.limit_price(sig_bar)
        price = limit if limit is not None else A.latest_trade(s)
        stop, target = M.levels(price, sig_bar)
        if limit is None and (price > sig_bar["c"] + 0.25 * sig_bar["atr"] or price < sig_bar["c"] - 0.5 * sig_bar["atr"]):
            row["action"] = "skipped: price moved away from signal"
            continue
        qty = M.size(equity, min(cash, f(account.get("buying_power"), cash)), price, stop)
        if qty <= 0:
            row["action"] = "skipped: size rounds to 0"
            continue
        cid = f"{TAG}{M.key}-{s}-{int(time.time())}"
        order = {"symbol": s, "qty": str(qty), "side": "buy", "type": "market", "time_in_force": "gtc",
                 "order_class": "bracket", "client_order_id": cid,
                 "take_profit": {"limit_price": f"{target:.2f}"}, "stop_loss": {"stop_price": f"{stop:.2f}"}}
        if limit is not None:
            order.update(type="limit", limit_price=f"{limit:.2f}")
        A.trade("POST", "/v2/orders", order)
        slots -= 1
        held.add(s)
        kind = f"limit {limit:.2f}" if limit is not None else "market"
        row["action"] = f"BUY {qty} ({kind}) · stop {stop:.2f} · target {target:.2f}"
        act("entry", f"BUY {qty} {s} {kind} ~{price:.2f} (stop {stop:.2f}, target {target:.2f}, risk ${qty*(price-stop):,.0f})",
            sym=s)
    return scanner, halted, day_pl


def cancel_stale_entries(max_age_min=10):
    """Limit entries that did not fill within ~one bar are cancelled (the backtest gives them one bar too)."""
    now = now_utc()
    for o in open_orders():
        if ((o.get("client_order_id") or "").startswith(TAG) and f(o.get("filled_qty"), 0) == 0
                and o.get("status") in ("new", "accepted", "pending_new")
                and now - ts(o.get("submitted_at") or o.get("created_at")) > timedelta(minutes=max_age_min)):
            try:
                A.trade("DELETE", f"/v2/orders/{o['id']}")
                act("cancel", f"cancelled unfilled {o['symbol']} limit entry", sym=o["symbol"])
            except A.AlpacaError as e:
                if e.status not in (404, 422):
                    raise


def manage_positions(clock, positions, orders):
    """Time stop (60 min), end-of-day flatten, and cleanup of bot positions carried overnight."""
    now = now_utc()
    now_et = now.astimezone(S.ET)
    _, open_entries = round_trips(orders)
    for p in positions:
        e = open_entries.get(p["symbol"])
        if not e:
            continue  # not opened by this bot: never touched
        t0 = ts(e["t0"])
        if now_et.time() >= P.flatten_at:
            exit_position(p, "eod")
        elif t0.astimezone(S.ET).date() < now_et.date():
            exit_position(p, "overnight")
        elif P.time_stop_min and now - t0 >= timedelta(minutes=P.time_stop_min):
            exit_position(p, "time")
        else:
            try:
                rows = A.bars([p["symbol"]], "5Min", (now - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ"))
                bars = [b for b in S.to_bars(rows.get(p["symbol"], []), 5) if b["end"] <= now]
                if len(bars) > 30:
                    b = S.add_indicators(bars)[-1]
                    if M.exit_signal(b, {"t0": t0.astimezone(S.ET)}) == "signal":
                        exit_position(p, "signal")
            except Exception as e:
                act("error", f"{p['symbol']}: exit check failed: {e}")


def history(period, timeframe, **kw):
    try:
        h = A.trade("GET", "/v2/account/portfolio/history", period=period, timeframe=timeframe, **kw)
        pts = [(t, e) for t, e in zip(h.get("timestamp") or [], h.get("equity") or []) if e]
        return {"t": [t for t, _ in pts], "e": [round(e, 2) for _, e in pts]}
    except Exception as e:
        return {"t": [], "e": [], "error": str(e)[:200]}


def main():
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "enabled": enabled, "strategy": M.name,
           "method": M.key, "settings": M.describe(), "alloc": float(os.environ.get("INTRADAY_ALLOC") or 1 / 3),
           "params": {"risk_pct": P.risk_pct, "max_positions": P.max_positions, "rr": P.rr if M.key != "mr" else None,
                      "time_stop_min": P.time_stop_min, "daily_loss_halt": P.daily_loss_halt,
                      "entry_window": f"{P.entry_start:%H:%M}–{(dtime(12, 0) if M.key == 'orb' else P.entry_end):%H:%M} ET",
                      "flatten_at": f"{P.flatten_at:%H:%M} ET"}}
    try:
        clock = A.trade("GET", "/v2/clock")
        out["market_open"] = bool(clock.get("is_open"))
        orders = recent_orders()
        positions = A.trade("GET", "/v2/positions") or []
        if clock.get("is_open"):
            cancel_stale_entries()
            manage_positions(clock, positions, orders)
            positions = A.trade("GET", "/v2/positions") or []
            orders = recent_orders()
        account = A.trade("GET", "/v2/account")
        try:
            out["scanner"], halted, day_pl = scan_and_trade(clock, account, positions, orders, enabled)
        except Exception as e:  # scanning problems must not hide the account snapshot
            act("error", f"scan failed: {e}")
            out["scanner"], halted, day_pl = [], False, 0.0
        orders = recent_orders()
        positions = A.trade("GET", "/v2/positions") or []
        account = A.trade("GET", "/v2/account")
        trips, open_entries = round_trips(orders)
        legs = {}
        for o in open_orders():
            for l in [o] + (o.get("legs") or []):
                if l.get("type") in ("stop", "stop_limit"):
                    legs.setdefault(l["symbol"], {})["stop"] = f(l.get("stop_price"))
                elif l.get("type") == "limit" and l.get("side") == "sell":
                    legs.setdefault(l["symbol"], {})["target"] = f(l.get("limit_price"))
        out["positions"] = [{
            "sym": p["symbol"], "qty": f(p["qty"]), "entry": f(p["avg_entry_price"]), "price": f(p["current_price"]),
            "upl": f(p["unrealized_pl"]), "upl_pct": f(p["unrealized_plpc"], 0) * 100,
            "stop": legs.get(p["symbol"], {}).get("stop"), "target": legs.get(p["symbol"], {}).get("target"),
            "t0": (open_entries.get(p["symbol"]) or {}).get("t0"), "managed": p["symbol"] in open_entries}
            for p in positions]
        eq, last_eq = f(account["equity"]), f(account.get("last_equity"))
        out["account"] = {"equity": eq, "last_equity": last_eq, "cash": f(account["cash"]),
                          "buying_power": f(account.get("buying_power")), "day_pl": eq - last_eq if last_eq else None,
                          "day_pl_pct": (eq / last_eq - 1) * 100 if last_eq else None}
        out["trades"] = trips[:60]
        out["stats"] = trade_stats(trips)
        out["history"] = {"1D": history("1D", "5Min", intraday_reporting="market_hours"),
                          "3M": history("3M", "1D")}
        out["status"] = ("disabled" if not enabled else "halted" if halted
                         else "active" if clock.get("is_open") else "market closed")
        out["next_open"] = clock.get("next_open")
        out["activity"] = [{"t": o.get("filled_at") or o.get("submitted_at"), "sym": o["symbol"], "side": o["side"],
                            "qty": f(o.get("filled_qty")) or f(o.get("qty")), "price": f(o.get("filled_avg_price")),
                            "status": o["status"], "tag": (o.get("client_order_id") or "").split("-")[0]}
                           for o in orders if (o.get("client_order_id") or "").startswith(("mp3-", "mp3x-"))][:25]
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = ACTIONS
    with open("bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print("bot status:", out.get("status"), "| actions:", len(ACTIONS))


if __name__ == "__main__":
    main()
