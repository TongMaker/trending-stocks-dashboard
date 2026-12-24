"""One tick of the intraday paper bot: up to five intraday methods side by side on the Alpaca PAPER account -> bot.json.

Runs every ~60 s from live.py. Stateless between runs: each method's entries, stops, targets and exits are read back
from Alpaca orders tagged `mp3-<method>-<sym>-<ts>` (entries, bracket orders with a broker-side stop and target)
and `mp3x-<reason>-<method>-<sym>-<ts>` (exits). Long and short. Positions it did not open are never touched, and a
symbol is traded by one method at a time.

Universe: the dashboard's trending stocks — the Day-trade picks list (picks.py, top 10 from the previous close; the
same list the benchmark used), falling back to Alpaca's most-active screener.
Env: ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY,
     BOT_ENABLED   ("false" pauses new entries; exits still run),
     BOT_STRATEGY  comma-separated intraday methods (strategy.METHODS keys; default: the benchmark's top 5),
     INTRADAY_ALLOC share of account equity for the intraday bot (default 0.10), split evenly across the methods,
     BOT_UNIVERSE  "picks" (default) or "active".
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

BOT_TAG = (os.environ.get("BOT_TAG") or "mp3").strip()       # a second instance (small companies) uses "sc"
TAG, XTAG = f"{BOT_TAG}-", f"{BOT_TAG}x-"
OUT = os.environ.get("BOT_OUT") or "bot.json"
PROFILE = (os.environ.get("BOT_PROFILE") or "").strip().lower()   # "small": small-company bot (5-min bars only)
VARIANTS = S.SMALL_VARIANTS if PROFILE == "small" else S.LIVE_VARIANTS
DEFAULT = (",".join(S.SMALL_VARIANTS) if PROFILE == "small" and S.SMALL_VARIANTS
           else "bbmr,gapgo,st,v3,ema")   # top 5 after research.py --improve (Dec 22 2026); variants: strategy.LIVE_VARIANTS
KEYS = [k.strip() for k in (os.environ.get("BOT_STRATEGY") or DEFAULT).lower().split(",") if k.strip() in S.METHODS
        and k.strip() != "v2"] or ["orb"]
TF = {k: (5 if PROFILE == "small" else VARIANTS.get(k, {}).get("tf", 5)) for k in KEYS}   # bar minutes per method
MS = {k: S.METHODS[k](None, **VARIANTS[k]["cfg"]) if PROFILE == "small" and k in VARIANTS and VARIANTS[k].get("raw")
      else S.make(k, **VARIANTS.get(k, {}).get("cfg", {})) for k in KEYS}
for _k in KEYS:
    if VARIANTS.get(_k, {}).get("max_entries"):
        MS[_k].p.max_entries_per_day = VARIANTS[_k]["max_entries"]
M, P = MS[KEYS[0]], MS[KEYS[0]].p          # backwards-compatible names (first method)
ALLOC = float(os.environ.get("INTRADAY_ALLOC") or 0.10)
MIN_PRICE = float(os.environ.get("MIN_PRICE", "5"))
UNIVERSE_N = 10
FLATTEN_LAST = dtime(15, 55)               # nothing is carried into the closing auction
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


def parse_cid(cid):
    """mp3-<method>-<sym>-<ts> -> (method, sym); mp3x-<reason>-<method>-<sym>-<ts> -> (reason, method, sym)."""
    parts = (cid or "").split("-")
    if cid.startswith(XTAG):
        return (parts[1], parts[2], parts[3]) if len(parts) >= 5 else (parts[1], None, parts[2] if len(parts) > 2 else None)
    if cid.startswith(TAG):
        return (parts[1], parts[2]) if len(parts) >= 4 and parts[1] in S.METHODS else ("v3", parts[1])
    return None


# ---------------------------------------------------------------- broker helpers
def open_orders():
    return A.trade("GET", "/v2/orders", status="open", nested="true", limit=500) or []


def recent_orders(days=90):
    after = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return A.all_orders(after, nested=True)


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


def exit_position(pos, method, reason):
    sym, qty = pos["symbol"], int(abs(f(pos["qty"], 0)))
    if qty <= 0:
        return
    side = "buy" if (pos.get("side") == "short" or f(pos["qty"], 0) < 0) else "sell"
    if not cancel_for(sym):
        act("error", f"{sym}: could not cancel bracket orders before {reason} exit")
        return
    A.trade("POST", "/v2/orders", {"symbol": sym, "qty": str(qty), "side": side, "type": "market", "time_in_force": "day",
                                   "client_order_id": f"{XTAG}{reason}-{method}-{sym}-{int(time.time())}"})
    act("exit", f"{method.upper()}: {'COVER' if side == 'buy' else 'SELL'} {qty} {sym} at market ({reason} exit)",
        sym=sym, reason=reason, method=method)


# ---------------------------------------------------------------- trade history
def round_trips(orders):
    """Closed bot trades from tagged orders (entry = bracket parent; exit = its filled leg or an mp3x- order)."""
    orders = sorted(orders, key=lambda o: o.get("filled_at") or o.get("created_at") or "")
    xs = [o for o in orders if (o.get("client_order_id") or "").startswith(XTAG) and o.get("status") == "filled"]
    used, trips, open_entries = set(), [], {}
    for o in orders:
        cid = o.get("client_order_id") or ""
        if not cid.startswith(TAG) or f(o.get("filled_qty"), 0) <= 0:
            continue
        method, _ = parse_cid(cid)
        sym, entry, qty, t0 = o["symbol"], f(o["filled_avg_price"]), f(o["filled_qty"]), o["filled_at"]
        side = "long" if o["side"] == "buy" else "short"
        legs = o.get("legs") or []
        stop = next((f(l.get("stop_price")) for l in legs if l.get("type") in ("stop", "stop_limit")), None)
        target = next((f(l.get("limit_price")) for l in legs if l.get("type") == "limit"), None)
        leg = next((l for l in legs if l.get("status") == "filled"), None)
        if leg:
            px, t1, why = f(leg["filled_avg_price"]), leg["filled_at"], "target" if leg["type"] == "limit" else "stop"
        else:
            x = next((x for x in xs if x["symbol"] == sym and x["id"] not in used and (x["filled_at"] or "") >= t0
                      and x["side"] != o["side"]), None)
            if not x:
                open_entries[sym] = {"t0": t0, "entry": entry, "stop": stop, "target": target, "method": method,
                                     "side": side, "qty": qty}
                continue
            used.add(x["id"])
            px, t1, why = f(x["filled_avg_price"]), x["filled_at"], parse_cid(x["client_order_id"])[0]
        sgn = 1 if side == "long" else -1
        risk = abs(entry - stop) if stop else None
        trips.append({"sym": sym, "method": method, "side": side, "t0": t0, "t1": t1, "entry": entry, "exit": px,
                      "qty": qty, "stop": stop, "target": target, "pnl": sgn * (px - entry) * qty,
                      "pct": sgn * (px / entry - 1) * 100, "r": sgn * (px - entry) / risk if risk else None,
                      "reason": why})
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


# ---------------------------------------------------------------- market data
def small_report(path):
    """Last report of a small-company bot ({} when missing)."""
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def small_opening(usual):
    """Today's newer companies ranked by first-5-minute volume against their own usual; [] before 09:36 ET. Saved for the page."""
    import small_caps as SC
    et = now_utc().astimezone(S.ET)
    try:
        with open("small_opening.json") as fh:
            j = json.load(fh)
        if j["day"] == et.date().isoformat():
            return j["rows"]
    except (OSError, ValueError, KeyError):
        pass
    if not usual or et.weekday() > 4 or not dtime(9, 36) <= et.time() < dtime(16, 0):
        return []
    try:
        rows = SC.opening_list(SC.opening_bars(usual, et.date()), usual)
    except Exception as e:
        act("error", f"opening volumes unavailable: {str(e)[:120]}")
        return []
    if len(rows) >= UNIVERSE_N:
        with open("small_opening.json", "w") as fh:
            json.dump({"day": et.date().isoformat(), "rows": rows}, fh)
        print("opening list:", " ".join(f"{s} {x}x" for s, x in rows[:UNIVERSE_N]))
    return rows


def universe():
    if (os.environ.get("BOT_UNIVERSE") or "").strip().lower() == "smallcaps":
        try:                                        # small-company screen (small_caps.py): top 10 by the research score
            with open("small_caps.json") as fh:
                sc = json.load(fh)
            rows, M = sc.get("rows") or [], sc.get("market") or {}
            own = {x["sym"] for x in small_report("small_swing.json").get("positions") or []}   # held by the multi-day bot
            opened = small_opening(M.get("usual_open") or {})
            top = [s for s, _ in opened if s not in own][:UNIVERSE_N]
            if top:
                return top, "Newer companies with the busiest first 5 minutes today, against their own usual"
            top = [s for s in (M.get("lists") or {}).get("day") or [r["sym"] for r in rows] if s not in own][:UNIVERSE_N]
            if top:
                return top, "Small companies: best-ranked at the last close, until today's opening volume is known (09:36 ET)"
        except Exception as e:
            act("error", f"small_caps.json unreadable: {e}")
        return [], "small companies (screen not available yet)"
    if (os.environ.get("BOT_UNIVERSE") or "picks").strip().lower() == "picks" and os.path.exists("picks.json"):
        try:
            with open("picks.json") as fh:              # the day-trade picks (picks.py, previous close)
                top = [r["sym"] for r in json.load(fh)["periods"]["day"]["top"][:UNIVERSE_N]]
            if top:
                return top, "Day-trade picks (top 10, previous close)"
        except Exception as e:
            act("error", f"picks.json unreadable: {e}")
    return A.most_active(50), "most active by volume"


def load_series(symbols, now):
    """{bar minutes: {symbol: bars}} for 5-minute bars and any larger size a live method uses (resampled)."""
    start = (now - timedelta(days=35)).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = A.bars(sorted(set(symbols) | {"SPY"}), "5Min", start)      # 35 days: the daily-trend filter needs 20 sessions
    out = {tf: {} for tf in {5, *TF.values()}}
    for s, rows in raw.items():
        for tf in out:
            r = rows if tf == 5 else S.resample(rows, tf)
            bars = [b for b in S.to_bars(r, tf) if b["end"] <= now]  # completed bars only
            if len(bars) > 60:
                out[tf][s] = S.add_indicators(bars)
    return out


# ---------------------------------------------------------------- the tick
def manage_positions(positions, open_entries, series, now):
    """Per method: end-of-day flatten, overnight cleanup, time stop and the method's own signal exit."""
    now_et = now.astimezone(S.ET)
    for p in positions:
        e = open_entries.get(p["symbol"])
        if not e:
            continue                                   # not opened by this bot: never touched
        k = e["method"]
        Mk = (MS.get(k) or S.make(k)) if k in S.METHODS else None
        t0 = ts(e["t0"])
        flat = min(Mk.p.flatten_at, FLATTEN_LAST) if Mk else FLATTEN_LAST
        if t0.astimezone(S.ET).date() < now_et.date():
            exit_position(p, k, "overnight")
        elif now_et.time() >= flat:
            exit_position(p, k, "eod")
        elif Mk:
            bars = series.get(TF.get(k, 5), series[5]).get(p["symbol"])
            if not bars:
                continue
            b = bars[-1]
            if b["end"].time() >= flat:
                continue
            why = Mk.exit_signal(b, {"t0": t0.astimezone(S.ET), "side": e["side"]})
            if why and why != "eod":
                exit_position(p, k, why)


def scan_and_trade(clock, account, positions, orders, enabled, series, picked, now):
    """Evaluate each method on the last completed 5-minute bar of each trending stock; place bracket entries."""
    now_et = now.astimezone(S.ET)
    trips, open_entries = round_trips(orders)
    today = now_et.date()
    entries_today, last_entry, cooldown = {}, {}, {}
    for o in orders:
        cid = o.get("client_order_id") or ""
        if not cid.startswith(TAG):
            continue
        k, sym = parse_cid(cid)
        t = ts(o.get("submitted_at") or o.get("created_at"))
        if t and t.astimezone(S.ET).date() == today:
            last_entry[(k, sym)] = max(last_entry.get((k, sym), t), t)
            if f(o.get("filled_qty"), 0) > 0:
                entries_today[(k, sym)] = entries_today.get((k, sym), 0) + 1
    for t in trips:
        if t["reason"] == "stop" and t["method"] in MS:
            until = ts(t["t1"]) + timedelta(minutes=(MS.get(t["method"]) or M).p.cooldown_min)
            if until > now:
                cooldown[(t["method"], t["sym"])] = until
    spy = series[5].get("SPY")
    held = {p["symbol"] for p in positions}
    busy = {o["symbol"] for o in open_orders()}
    full_eq = f(account["equity"])
    day_pl = full_eq / f(account["last_equity"], full_eq) - 1 if f(account.get("last_equity")) else 0.0
    sleeve = full_eq * ALLOC / len(KEYS)
    t_et = now_et.time()
    scanner = []
    for s in picked:
        b = series[5][s][-1]
        row = {"sym": s, "price": b["c"], "day_pct": (b["c"] / b["prev_close"] - 1) * 100 if b["prev_close"] else None,
               "vs_vwap": (b["c"] / b["vwap"] - 1) * 100, "trend": b["ema9"] > b["ema21"], "rsi": b["rsi"],
               "atr_pct": b["atr"] / b["c"] * 100 if b["atr"] else None, "signal": False, "note": "", "action": ""}
        scanner.append(row)
        if now - b["end"] > timedelta(minutes=6):
            row["note"] = "no recent bar"
            continue
        notes = []
        for k, Mk in MS.items():
            ser_k = series.get(TF[k], {})
            if s not in ser_k:
                continue
            b = ser_k[s][-1]
            if now - b["end"] > timedelta(minutes=6):
                notes.append(f"{k}: waiting for the {TF[k]}-min bar")
                continue
            Mk.spy = ser_k.get("SPY")
            if k == "nm":
                Mk.cfg["syms"] = list(picked)
            side = Mk.decide(b, s)
            if not side:
                notes.append(f"{k}: {Mk.check(b, S.spy_bar_at(spy, b['end']))[1]}")
                continue
            row["signal"] = True
            p, mine = Mk.p, [e for e in open_entries.values() if e["method"] == k]
            reason = None
            if not clock.get("is_open"):
                reason = "market closed"
            elif not enabled:
                reason = "bot disabled (BOT_ENABLED=false)"
            elif day_pl <= p.daily_loss_halt:
                reason = f"daily loss limit hit ({day_pl*100:.1f}%)"
            elif not (p.entry_start <= b["end"].time() <= Mk.window_end()):
                reason = "outside entry window"
            elif t_et >= min(p.flatten_at, FLATTEN_LAST):
                reason = "too close to the flatten time"
            elif s in held or s in busy:
                reason = "already in position / order pending"
            elif len(mine) >= p.max_positions:
                reason = f"max {p.max_positions} positions"
            elif entries_today.get((k, s), 0) >= p.max_entries_per_day:
                reason = "max entries today"
            elif (k, s) in cooldown:
                reason = "cooldown after stop"
            elif last_entry.get((k, s)) and last_entry[(k, s)] >= b["end"]:
                reason = "already acted on this bar"
            if reason:
                row["action"] = (row["action"] + "; " if row["action"] else "") + f"{k}: skipped: {reason}"
                continue
            kind, trig = Mk.order(b, side)
            price = trig if trig is not None else A.latest_trade(s)
            stop, target = Mk.levels_side(price, b, side)
            if side == "short":
                target = max(target, round(price * 0.05, 2), 0.01)     # "no target" shorts: keep the price valid
            if kind == "market" and abs(price - b["c"]) > 0.5 * b["atr"]:
                row["action"] = f"{k}: skipped: price moved away from signal"
                continue
            used = sum(e["qty"] * e["entry"] for e in mine)
            qty = Mk.size(sleeve, min(max(0.0, sleeve - used), f(account.get("buying_power"), sleeve)), price, stop)
            if qty <= 0:
                row["action"] = f"{k}: skipped: size rounds to 0"
                continue
            if side == "short" and not (stop > price > target) or side == "long" and not (stop < price < target):
                row["action"] = f"{k}: skipped: levels inverted"
                continue
            order = {"symbol": s, "qty": str(qty), "side": "buy" if side == "long" else "sell", "type": kind,
                     "time_in_force": "day", "order_class": "bracket", "client_order_id": f"{TAG}{k}-{s}-{int(time.time())}",
                     "take_profit": {"limit_price": f"{target:.2f}"}, "stop_loss": {"stop_price": f"{stop:.2f}"}}
            if kind == "limit":
                order["limit_price"] = f"{trig:.2f}"
            elif kind == "stop":
                order["stop_price"] = f"{trig:.2f}"
            try:
                A.trade("POST", "/v2/orders", order)
            except A.AlpacaError as e:                 # e.g. not shortable: the other symbols must still be scanned
                row["action"] = f"{k}: rejected by Alpaca: {str(e)[:120]}"
                act("error", f"{k.upper()} {s}: order rejected: {str(e)[:140]}", sym=s, method=k)
                continue
            held.add(s)
            what = f"{'BUY' if side == 'long' else 'SHORT'} {qty} ({kind}{f' {trig:.2f}' if trig else ''})"
            row["action"] = f"{k}: {what} · stop {stop:.2f} · target {target:.2f}"
            act("entry", f"{k.upper()}: {what.replace(' (', f' {s} (', 1)} ~{price:.2f} (stop {stop:.2f}, target "
                f"{target:.2f}, risk ${qty*abs(price-stop):,.0f})", sym=s, method=k, side=side)
            break                                      # one method per symbol
        row["note"] = "signal" if row["signal"] else " · ".join(notes)[:160]
    return scanner, day_pl <= min(m.p.daily_loss_halt for m in MS.values()), day_pl


def cancel_stale_entries(max_age_min=10):
    """Limit/stop entries that did not fill within about one of their method's bars are cancelled (the backtest
    gives a limit entry exactly one bar)."""
    now = now_utc()
    for o in open_orders():
        cid = o.get("client_order_id") or ""
        age = max(max_age_min, TF.get((parse_cid(cid) or ("", ""))[0], 5)) if cid.startswith(TAG) else max_age_min
        if (cid.startswith(TAG) and f(o.get("filled_qty"), 0) == 0
                and o.get("status") in ("new", "accepted", "pending_new")
                and now - ts(o.get("submitted_at") or o.get("created_at")) > timedelta(minutes=age)):
            try:
                A.trade("DELETE", f"/v2/orders/{o['id']}")
                act("cancel", f"cancelled unfilled {o['symbol']} entry", sym=o["symbol"])
            except A.AlpacaError as e:
                if e.status not in (404, 422):
                    raise


SMALL_FILES = ("small_swing.json", "small_intraday.json")


def last_flatten(clock):
    """Latest time to be flat today: 5 minutes before the close, also on half days (13:00 ET close)."""
    if clock.get("is_open") and clock.get("next_close"):
        return min(dtime(15, 55), (ts(clock["next_close"]).astimezone(S.ET) - timedelta(minutes=5)).time())
    return dtime(15, 55)


def owner(sym, open_entries, orders=()):
    """Which bot a position belongs to: this intraday bot (tagged entry), the options bot (OCC option symbol) or
    another (the daily bot's SPY, or manual)."""
    if sym in open_entries:
        return "intraday"
    if any(x["sym"] == sym for n in SMALL_FILES for x in small_report(n).get("positions") or [] if x.get("managed")):
        return "small"
    tag = next((o["client_order_id"] for o in orders if o.get("symbol") == sym and f(o.get("filled_qty"), 0) > 0
                and re.match(r"(ss|sc|sw|mp3|op)-", o.get("client_order_id") or "")), "")      # newest entry order
    if tag.startswith(("ss-", "sc-")):       # right after a restart the small bots have not reported yet
        return "small"
    if re.fullmatch(r"[A-Z]{1,6}\d{6}[CP]\d{8}", sym or ""):
        return "options"
    return "other"


def day_breakdown(day_pl, trips, positions, open_entries, orders=()):
    """Today's account change split by source: intraday realized (closed today) + today's unrealized change per
    owner (Alpaca's unrealized_intraday_pl) + the rest (other bots' closed trades, fees, rounding)."""
    if day_pl is None:
        return None
    today = now_utc().astimezone(S.ET).date().isoformat()
    parts = {"intraday_realized": sum(t["pnl"] for t in trips if ts(t["t1"]).astimezone(S.ET).date().isoformat() == today),
             "intraday_open": 0.0, "options_open": 0.0, "other_open": 0.0, "small_open": 0.0, "crypto_open": 0.0,
             "crypto_realized": sum(t["pnl"] for t in small_report("crypto_bot.json").get("trades") or []
                                    if ts(t["t1"]).astimezone(S.ET).date().isoformat() == today),
             "small_realized": sum(t["pnl"] for n in SMALL_FILES for t in small_report(n).get("trades") or []
                                   if ts(t["t1"]).astimezone(S.ET).date().isoformat() == today)}
    for p in positions:
        upl = f(p.get("unrealized_intraday_pl"), f(p.get("unrealized_pl"), 0.0))
        parts[("crypto" if p.get("asset_class") == "crypto" else owner(p["symbol"], open_entries, orders)) + "_open"] += upl
    parts["rest"] = day_pl - sum(parts.values())
    return {k: round(v, 2) for k, v in parts.items()}


def history(period, timeframe, **kw):
    try:
        h = A.trade("GET", "/v2/account/portfolio/history", period=period, timeframe=timeframe, **kw)
        pts = [(t, e) for t, e in zip(h.get("timestamp") or [], h.get("equity") or []) if e]
        return {"t": [t for t, _ in pts], "e": [round(e, 2) for _, e in pts]}
    except Exception as e:
        return {"t": [], "e": [], "error": str(e)[:200]}


def main():
    global FLATTEN_LAST
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    names = [MS[k].name.split(" · ")[0] for k in KEYS]
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "enabled": enabled, "strategy": " + ".join(names),
           "method": ",".join(KEYS), "settings": {k: MS[k].describe() for k in KEYS}, "alloc": ALLOC,
           "methods": [{"key": k, "name": MS[k].name, "alloc": ALLOC / len(KEYS), "tf": TF[k],
                        "variant": S.LIVE_VARIANTS.get(k, {}).get("cfg", {}),
                        "window": f"{MS[k].p.entry_start:%H:%M}–{MS[k].window_end():%H:%M} ET"} for k in KEYS],
           "params": {"risk_pct": P.risk_pct, "max_positions": sum(MS[k].p.max_positions for k in KEYS), "rr": None,
                      "time_stop_min": P.time_stop_min, "daily_loss_halt": P.daily_loss_halt,
                      "entry_window": " / ".join(f"{k.upper()} {MS[k].p.entry_start:%H:%M}–{MS[k].window_end():%H:%M}"
                                                 for k in KEYS),
                      "flatten_at": f"{min(min(MS[k].p.flatten_at for k in KEYS), FLATTEN_LAST):%H:%M} ET"}}
    try:
        now = now_utc()
        clock = A.trade("GET", "/v2/clock")
        out["market_open"] = bool(clock.get("is_open"))
        FLATTEN_LAST = last_flatten(clock)
        out["params"]["flatten_at"] = f"{min(min(MS[k].p.flatten_at for k in KEYS), FLATTEN_LAST):%H:%M} ET"
        orders = recent_orders()
        positions = A.trade("GET", "/v2/positions") or []
        univ, out["universe_source"] = universe()
        _, open_entries = round_trips(orders)
        series = load_series(list(univ) + list(open_entries), now)
        picked = [s for s in univ if s in series[5] and series[5][s][-1]["c"] >= MIN_PRICE][:UNIVERSE_N]
        out["universe"] = picked
        if clock.get("is_open"):
            cancel_stale_entries()
            manage_positions(positions, open_entries, series, now)
            positions = A.trade("GET", "/v2/positions") or []
            orders = recent_orders()
        account = A.trade("GET", "/v2/account")
        try:
            out["scanner"], halted, day_pl = scan_and_trade(clock, account, positions, orders, enabled, series, picked, now)
        except Exception as e:  # scanning problems must not hide the account snapshot
            traceback.print_exc()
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
                elif l.get("type") == "limit":
                    legs.setdefault(l["symbol"], {})["target"] = f(l.get("limit_price"))
        out["positions"] = [{
            "sym": p["symbol"], "qty": f(p["qty"]), "entry": f(p["avg_entry_price"]), "price": f(p["current_price"]),
            "upl": f(p["unrealized_pl"]), "upl_pct": f(p["unrealized_plpc"], 0) * 100,
            "stop": legs.get(p["symbol"], {}).get("stop") or (open_entries.get(p["symbol"]) or {}).get("stop"), "target": legs.get(p["symbol"], {}).get("target"),
            "t0": (open_entries.get(p["symbol"]) or {}).get("t0"), "managed": p["symbol"] in open_entries,
            "owner": "crypto" if p.get("asset_class") == "crypto" else owner(p["symbol"], open_entries, orders),
            "method": (open_entries.get(p["symbol"]) or {}).get("method"),
            "side": "short" if f(p["qty"], 0) < 0 or p.get("side") == "short" else "long"}
            for p in positions]
        eq, last_eq = f(account["equity"]), f(account.get("last_equity"))
        out["account"] = {"equity": eq, "last_equity": last_eq, "cash": f(account["cash"]),
                          "buying_power": f(account.get("buying_power")), "day_pl": eq - last_eq if last_eq else None,
                          "day_pl_pct": (eq / last_eq - 1) * 100 if last_eq else None,
                          "breakdown": day_breakdown(eq - last_eq if last_eq else None, trips, positions, open_entries, orders)}
        out["trades"] = trips[:60]
        out["stats"] = trade_stats(trips)
        for m in out["methods"]:
            m["stats"] = trade_stats([t for t in trips if t["method"] == m["key"]])
            m["open"] = sum(1 for e in open_entries.values() if e["method"] == m["key"])
        out["history"] = {"1D": history("1D", "5Min", intraday_reporting="market_hours"),
                          "3M": history("3M", "1D")}
        out["status"] = ("disabled" if not enabled else "halted" if halted
                         else "active" if clock.get("is_open") else "market closed")
        out["next_open"] = clock.get("next_open")
        out["activity"] = [{"t": o.get("filled_at") or o.get("submitted_at"), "sym": o["symbol"], "side": o["side"],
                            "qty": f(o.get("filled_qty")) or f(o.get("qty")), "price": f(o.get("filled_avg_price")),
                            "status": o["status"], "tag": (o.get("client_order_id") or "").split("-")[0]}
                           for o in orders if (o.get("client_order_id") or "").startswith((TAG, XTAG))][:25]
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = ACTIONS
    with open(OUT, "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"bot status{'' if BOT_TAG == 'mp3' else ' (' + BOT_TAG + ')'}:", out.get("status"), "| actions:", len(ACTIONS))


if __name__ == "__main__":
    main()
