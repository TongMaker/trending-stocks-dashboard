"""The two 5-minute bots on the Alpaca PAPER account. The same code trades today's trending stocks (`trending_5min`) and the newer small
companies (`small_5min`: python trader.py small_5min) -> run/<name>.json.

live.py starts each once a minute. Nothing is kept between rounds: entries, stops, targets and exits are read back from Alpaca orders
tagged `<tag>-<method>-<symbol>-<time>` (entries: bracket orders whose stop and target rest at Alpaca) and
`<tag>x-<reason>-<method>-<symbol>-<time>` (exits). Long and short; everything is closed before the bell. Positions of others are never
touched, and one method at a time trades a symbol.

Lists: trending_5min = the Day-trade picks (picks.py, top 10 at the previous close; the list the benchmark used), else Alpaca's most active
stocks; it opens no trade against the news of the last hours (news.py). small_5min = the newer companies with today's busiest first 5 minutes (small_caps.py), without those the multi-day bot holds.
Env: BOT_ENABLED ("false" pauses new entries of every bot; exits still run),
     INTRADAY_LIVE ("on" lets these two bots open trades; paused since Dec 24 2026 at the user's request),
     BOT_STRATEGY, SMALL_STRATEGY (comma-separated strategy.METHODS keys; default: the benchmark's best),
     INTRADAY_ALLOC (0.10), SMALL_INTRADAY_ALLOC (0.05): share of the account, split evenly across the methods.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import time as dtime, timedelta

import alpaca_api as A
import news as N
import strategy as S
from common import Actions, f, position, read_run, run_bot, trip, ts, write_run

UNIVERSE_N = 10
FLATTEN_LAST = dtime(15, 55)               # nothing is carried into the closing auction
LIVE_ENTRIES = (os.environ.get("INTRADAY_LIVE") or "off").strip().lower() == "on"      # paused: no tested edge; the share stays in cash
MAX_GAP = 0.003                            # no entry when buying and selling prices are further apart (measured: research_daily.py timing)
act = Actions()


def setup(bot):
    """Point this module at one of the two bots."""
    global BOT, TAG, XTAG, ALLOC, MIN_PRICE, VARIANTS, KEYS, TF, MS
    small, env = bot == "small_5min", lambda name, default: os.environ.get(name) or default
    BOT, TAG, act.label = bot, "sc-" if small else "mp3-", bot + " "
    XTAG = TAG[:-1] + "x-"
    ALLOC = float(env("SMALL_INTRADAY_ALLOC", 0.05) if small else env("INTRADAY_ALLOC", 0.10))
    MIN_PRICE, VARIANTS = (2.0, S.SMALL_VARIANTS) if small else (5.0, S.LIVE_VARIANTS)
    want = env("SMALL_STRATEGY", ",".join(S.SMALL_VARIANTS)) if small else env("BOT_STRATEGY", "bbmr,gapgo,st,v3,ema")   # research.py --improve
    KEYS = [k for k in (x.strip() for x in want.lower().split(",")) if k in S.METHODS and k != "v2"] or ["orb"]
    TF = {k: 5 if small else VARIANTS.get(k, {}).get("tf", 5) for k in KEYS}                                           # bar minutes per method
    MS = {}
    for k in KEYS:
        v = VARIANTS.get(k, {})
        MS[k] = S.METHODS[k](None, **v["cfg"]) if small and v.get("raw") else S.make(k, **v.get("cfg", {}))
        if v.get("max_entries"):
            MS[k].p.max_entries_per_day = v["max_entries"]


setup("trending_5min")


def parse_cid(cid):
    """<tag>-<method>-<sym>-<ts> -> (method, sym); <tag>x-<reason>-<method>-<sym>-<ts> -> (reason, method, sym)."""
    parts = (cid or "").split("-")
    if cid.startswith(XTAG):
        return (parts[1], parts[2], parts[3]) if len(parts) >= 5 else (parts[1], None, parts[2] if len(parts) > 2 else None)
    if cid.startswith(TAG):
        return (parts[1], parts[2]) if len(parts) >= 4 and parts[1] in S.METHODS else ("v3", parts[1])
    return None


def recent_orders(now, days=400):
    return A.all_orders((now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"), nested=True)


def exit_position(pos, method, reason):
    sym, qty = pos["symbol"], int(abs(f(pos["qty"], 0)))
    if qty <= 0:
        return
    side = "buy" if (pos.get("side") == "short" or f(pos["qty"], 0) < 0) else "sell"
    if not A.cancel_for(sym):
        act("error", f"{sym}: could not cancel bracket orders before {reason} exit")
        return
    A.trade("POST", "/v2/orders", {"symbol": sym, "qty": str(qty), "side": side, "type": "market", "time_in_force": "day",
                                   "client_order_id": f"{XTAG}{reason}-{method}-{sym}-{int(time.time())}"})
    act("exit", f"{method.upper()}: {'COVER' if side == 'buy' else 'SELL'} {qty} {sym} at market ({reason} exit)",
        sym=sym, reason=reason, method=method)


# ---------------------------------------------------------------- trade history
def round_trips(orders):
    """(closed trades newest first, {symbol: open entry}) from tagged orders: entry = bracket parent, exit = its filled leg or a tagged exit order."""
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
        gain, risk = px - entry if side == "long" else entry - px, abs(entry - stop) if stop else None
        trips.append(trip(sym, method, side, qty, entry, px, t0, t1, why, r=gain / risk if risk else None))
    trips.sort(key=lambda t: t["t1"], reverse=True)
    return trips, open_entries


# ---------------------------------------------------------------- market data
def small_opening(usual, now):
    """Today's newer companies ranked by first-5-minute volume against their own usual; [] before 09:36 ET. Saved for the page."""
    import small_caps as SC
    et = now.astimezone(S.ET)
    saved = read_run("small_opening")
    if saved.get("day") == et.date().isoformat():
        return saved["rows"]
    if not usual or et.weekday() > 4 or not dtime(9, 36) <= et.time() < dtime(16, 0):
        return []
    try:
        rows = SC.opening_list(SC.opening_bars(usual, et.date()), usual)
    except Exception as e:
        act("error", f"opening volumes unavailable: {str(e)[:120]}")
        return []
    if len(rows) >= UNIVERSE_N:
        write_run("small_opening", {"day": et.date().isoformat(), "rows": rows})
        print("opening list:", " ".join(f"{s} {x}x" for s, x in rows[:UNIVERSE_N]))
    return rows


def universe(now):
    """(symbols to watch, where the list comes from)"""
    if BOT == "small_5min":
        sc = read_run("small_caps")                                                       # the screen (small_caps.py)
        own = {x["sym"] for x in read_run("small").get("positions") or []}                 # held by the multi-day bot
        M, free = sc.get("market") or {}, lambda syms: [s for s in syms if s not in own][:UNIVERSE_N]
        top = free(s for s, _ in small_opening(M.get("usual_open") or {}, now))
        if top:
            return top, "Newer companies with the busiest first 5 minutes today, against their own usual"
        top = free((M.get("lists") or {}).get("day") or [r["sym"] for r in sc.get("rows") or []])
        return top, "Small companies: best-ranked at the last close, until today's opening volume is known (9:36 AM ET)" if top else "small companies (screen not available yet)"
    day = (read_run("picks").get("periods") or {}).get("day") or {}                        # picks.py, previous close
    top = [r["sym"] for r in day.get("top") or []][:UNIVERSE_N]
    return (top, "Day-trade picks (top 10, previous close)") if top else (A.most_active(50), "most active by volume")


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


def price_gap(sym, now):
    """Alpaca's gap between bid and ask 16 minutes ago; None if unknown or if that was before the first quiet minute."""
    if now.astimezone(S.ET).time() < dtime(9, 47):
        return None
    try:
        return A.price_gap(sym, now)
    except Exception as e:                     # a missing quote must not stop the bot
        act("error", f"no price gap for {sym}: {str(e)[:120]}", sym=sym)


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


def scan_and_trade(clock, account, positions, orders, series, picked, now):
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
            until = ts(t["t1"]) + timedelta(minutes=MS[t["method"]].p.cooldown_min)
            if until > now:
                cooldown[(t["method"], t["sym"])] = until
    spy = series[5].get("SPY")
    held = {p["symbol"] for p in positions}
    busy = {o["symbol"] for o in A.open_orders()}
    full_eq = f(account["equity"])
    day_pl = full_eq / f(account["last_equity"], full_eq) - 1 if f(account.get("last_equity")) else 0.0
    sleeve = full_eq * ALLOC / len(KEYS)
    t_et = now_et.time()
    scanner = []
    for s in picked:
        b = series[5][s][-1]
        row = {"sym": s, "price": b["c"], "day_pct": (b["c"] / b["prev_close"] - 1) * 100 if b["prev_close"] else None,
               "signal": False, "note": "", "action": ""}
        if BOT == "trending_5min":
            row["news"] = N.against(s, "long", now)[1]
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
            elif day_pl <= p.daily_loss_halt:
                reason = f"daily loss limit hit ({day_pl*100:.1f}%)"
            elif not (p.entry_start <= b["end"].time() <= entry_end(Mk)):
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
            elif BOT == "trending_5min":
                reason = N.against(s, side, now)[0]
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
            gap = price_gap(s, now)
            if gap and gap > MAX_GAP:
                row["action"] = f"{k}: skipped: buying and selling prices are {gap*100:.2f}% apart"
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
    return scanner, day_pl <= min(m.p.daily_loss_halt for m in MS.values())


def cancel_stale_entries(now, max_age_min=10):
    """Limit/stop entries that did not fill within about one of their method's bars are cancelled (the backtest
    gives a limit entry exactly one bar)."""
    for o in A.open_orders():
        cid = o.get("client_order_id") or ""
        age = max(max_age_min, TF.get((parse_cid(cid) or ("", ""))[0], 5)) if cid.startswith(TAG) else max_age_min
        if (cid.startswith(TAG) and f(o.get("filled_qty"), 0) == 0
                and o.get("status") in ("new", "accepted", "pending_new")
                and now - ts(o.get("submitted_at") or o.get("created_at")) > timedelta(minutes=age)):
            A.cancel(o["id"])
            act("cancel", f"cancelled unfilled {o['symbol']} entry", sym=o["symbol"])


def last_flatten(clock):
    """Latest time to be flat today: 5 minutes before the close, also on half days (13:00 ET close)."""
    if clock.get("is_open") and clock.get("next_close"):
        return min(dtime(15, 55), (ts(clock["next_close"]).astimezone(S.ET) - timedelta(minutes=5)).time())
    return dtime(15, 55)


def entry_end(Mk):
    """End of the last bar that may open a trade: on a half day as long before the forced exit as on a normal day, an hour at most."""
    mins = lambda t: t.hour * 60 + t.minute
    end, normal, today = mins(Mk.window_end()), mins(min(Mk.p.flatten_at, dtime(15, 55))), mins(min(Mk.p.flatten_at, FLATTEN_LAST))
    return dtime(*divmod(min(end, today - min(60, normal - end)), 60))


def tick(out, now):
    global FLATTEN_LAST
    with ThreadPoolExecutor(4) as ex:                            # four independent reads at once
        clock, orders, positions, account = (x.result() for x in [
            ex.submit(A.trade, "GET", "/v2/clock"), ex.submit(recent_orders, now), ex.submit(A.trade, "GET", "/v2/positions"),
            ex.submit(A.trade, "GET", "/v2/account")])
    positions, is_open, halted = positions or [], bool(clock.get("is_open")), False
    FLATTEN_LAST = last_flatten(clock)
    out["methods"] = [{"key": k, "name": m.name.split(" · ")[-1], "tf": TF[k], "window": f"{m.p.entry_start:%H:%M}–{m.window_end():%H:%M}"} for k, m in MS.items()]
    out["universe"], out["source"] = universe(now)
    trips, held = round_trips(orders)
    watch = [*held, *(out["universe"] if out["enabled"] else [])]          # paused: prices only for what is still open
    series = load_series(watch, now) if watch else {5: {}}
    if out["enabled"]:
        out["universe"] = [s for s in out["universe"] if s in series[5] and series[5][s][-1]["c"] >= MIN_PRICE]
    out["universe"] = out["universe"][:UNIVERSE_N]
    if is_open:
        cancel_stale_entries(now)
        manage_positions(positions, held, series, now)
    if out["enabled"]:
        try:
            if act:                                              # nothing sent: what was read above still holds
                orders, positions = recent_orders(now), A.trade("GET", "/v2/positions") or []
            out["scanner"], halted = scan_and_trade(clock, account, positions, orders, series, out["universe"], now)
        except Exception as e:                                   # scanning problems must not hide the open positions
            traceback.print_exc()
            act("error", f"scan failed: {e}")
    if act:
        orders, positions = recent_orders(now), A.trade("GET", "/v2/positions") or []
        trips, held = round_trips(orders)
    legs = {}
    for o in A.open_orders() if held else []:
        for l in [o] + (o.get("legs") or []):
            if l.get("type") in ("stop", "stop_limit"):
                legs.setdefault(l["symbol"], {})["stop"] = f(l.get("stop_price"))
            elif l.get("type") == "limit":
                legs.setdefault(l["symbol"], {})["target"] = f(l.get("limit_price"))
    rows = []
    for p in positions:
        e, l = held.get(p["symbol"]), legs.get(p["symbol"], {})
        if e:
            rows.append(position(p["symbol"], e["method"], e["side"], abs(f(p["qty"], 0)), f(p["avg_entry_price"]), e["t0"], f(p["current_price"]), f(p["unrealized_pl"]),
                                 l.get("stop") or e["stop"], target=l.get("target")))
    mine = [o for o in orders if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
    return rows, trips, mine, "halted" if halted else "active" if is_open else "market closed"


def main():
    return run_bot(BOT, ALLOC, tick, act, live=LIVE_ENTRIES)


if __name__ == "__main__":
    setup(sys.argv[1] if len(sys.argv) > 1 else BOT)
    main()
