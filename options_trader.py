"""Options bot on the Alpaca PAPER account: one SPY option structure at a time (options.SPECS) -> options_bot.json.

Default strategy: a cash-secured, at-the-money SPY put, about 30 days to expiry, held to expiry — the put-call-parity
twin of the at-the-money covered call that ranked first by research_options.py (chosen by the worse of its in-sample
Sharpe under the uncalibrated and the quote-calibrated pricing model). Selling the put instead of holding shares and
selling a call keeps SPY shares free for the turn-of-the-month bot.

Each tick (live.py, ~60 s):
  * manage: on expiry day from 15:30 ET, buy back anything still worth more than $0.05 (no assignment); managed
    specs also close at 50% of the credit, 21 days left or a loss of 2x the credit.
  * open (10:00–15:00 ET, when flat): expiry = listed date nearest the target days; strikes by delta from Alpaca's
    option snapshots (greeks); a limit order at the mid, re-priced toward the market every ~10 minutes (up to 4 times).
Orders are tagged `op-<spec>-<ts>` (open) and `opx-<reason>-<spec>-<ts>` (close); stateless between runs.
Env: OPT_STRATEGY (options.SPECS key, default csp_atm_30), OPT_ALLOC (share of account equity used as collateral /
risk budget, default 0.75 — one SPY contract on a $100k account), BOT_ENABLED.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import traceback
from datetime import date, datetime, time as dtime, timedelta, timezone

import alpaca_api as A
import options as O
import strategy as S

TAG, XTAG = "op-", "opx-"
KEY = (os.environ.get("OPT_STRATEGY") or "csp_atm_30").strip()
SPEC = O.SPECS.get(KEY) or O.SPECS["csp_atm_30"]
ALLOC = float(os.environ.get("OPT_ALLOC") or 0.75)
UNDER = "SPY"
ACTIONS: list[dict] = []
OCC = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")


def now_utc():
    return datetime.now(timezone.utc)


def act(kind, msg, **kw):
    print(f"[{kind}] {msg}")
    ACTIONS.append({"t": now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})


def f(x, d=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def ts(s):
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))) if s else None


def parse(sym):
    m = OCC.match(sym or "")
    if not m:
        return None
    return {"under": m.group(1), "exp": datetime.strptime(m.group(2), "%y%m%d").date(),
            "kind": "call" if m.group(3) == "C" else "put", "k": int(m.group(4)) / 1000}


def mid(snap):
    q = (snap or {}).get("latestQuote") or {}
    a, b = f(q.get("ap")), f(q.get("bp"))
    if a and b and a >= b > 0:
        return (a + b) / 2, b, a
    p = f(((snap or {}).get("latestTrade") or {}).get("p"))
    return (p, p, p) if p else (None, None, None)


# ---------------------------------------------------------------- orders and history
def my_orders(days=120):
    after = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = A.trade("GET", "/v2/orders", status="all", nested="true", limit=500, after=after, direction="desc") or []
    return [o for o in out if (o.get("client_order_id") or "").startswith((TAG, XTAG))]


def legs_of(o):
    """[(symbol, side, ratio)] of an order (single-leg or mleg)."""
    if o.get("legs") and o.get("order_class") == "mleg":
        return [(l["symbol"], l["side"], int(f(l.get("ratio_qty"), 1))) for l in o["legs"]]
    return [(o["symbol"], o["side"], 1)]


def structures(orders, positions):
    """(open structure or None, closed round trips) from tagged orders + current option positions."""
    held = {p["symbol"]: f(p["qty"], 0) for p in positions if parse(p["symbol"])}
    fills = sorted((o for o in orders if f(o.get("filled_qty"), 0) > 0), key=lambda o: o.get("filled_at") or "")
    trips, cur = [], None
    for o in fills:
        cid = o["client_order_id"]
        net = f(o.get("filled_avg_price"), 0)              # per share; mleg: net (credit negative)
        qty = f(o["filled_qty"])
        if cid.startswith(TAG):
            legs = legs_of(o)
            if o.get("order_class") != "mleg":             # single leg: signed like mleg (sell = credit = negative)
                net = -net if o["side"] == "sell" else net
            cur = {"spec": cid.split("-")[1], "legs": legs, "qty": qty, "open": net, "t0": o["filled_at"],
                   "exp": min(parse(s)["exp"] for s, _, _ in legs)}
        elif cid.startswith(XTAG) and cur:
            if o.get("order_class") != "mleg":
                net = net if o["side"] == "buy" else -net  # buying back = paying = positive
            trips.append(_trip(cur, net, o["filled_at"], cid.split("-")[1]))
            cur = None
    if cur and not any(abs(held.get(s, 0)) > 0 for s, _, _ in cur["legs"]):
        if now_utc().astimezone(S.ET).date() >= cur["exp"]:
            trips.append(_trip(cur, 0.0, cur["exp"].isoformat() + "T21:00:00Z", "expired"))
            cur = None
    trips.sort(key=lambda t: t["t1"], reverse=True)
    return cur, trips


def _trip(cur, close_net, t1, why):
    """P&L per structure: opening net (credit < 0) and closing net (paid > 0) are per share."""
    pnl = -(cur["open"] + close_net) * 100 * cur["qty"]
    return {"spec": cur["spec"], "legs": [s for s, _, _ in cur["legs"]], "qty": cur["qty"], "t0": cur["t0"], "t1": t1,
            "open": cur["open"], "close": close_net, "pnl": pnl, "reason": why}


# ---------------------------------------------------------------- chain
def pick_expiry(today, dte):
    target = today + timedelta(days=dte)
    cs = A.option_contracts(UNDER, status="active", expiration_date_gte=(today + timedelta(days=max(1, dte - 12))).isoformat(),
                            expiration_date_lte=(today + timedelta(days=dte + 12)).isoformat())
    exps = sorted({date.fromisoformat(c["expiration_date"]) for c in cs if c.get("tradable", True)})
    if not exps:
        return None, []
    exp = min(exps, key=lambda e: (abs((e - target).days), e.weekday() != 4))
    return exp, [c for c in cs if date.fromisoformat(c["expiration_date"]) == exp]


def choose_legs(spec, contracts, snaps, spot, t):
    """[(symbol, side, kind, strike)] for the spec: short/long legs by |delta| (snapshot greeks, else model), wings
    by % of spot beyond the short strike of the same type."""
    by_kind = {"put": [], "call": []}
    for c in contracts:
        k, kind = f(c["strike_price"]), c["type"]
        sn = snaps.get(c["symbol"]) or {}
        d = f(((sn.get("greeks") or {}).get("delta")))
        if d is None:
            iv = f(sn.get("impliedVolatility")) or 0.18
            d = O.bs(kind, spot, k, t, iv)[1]
        by_kind[kind].append((k, c["symbol"], abs(d)))
    legs, shorts = [], {}
    for kind, side, delta, wing in spec.legs:
        rows = sorted(by_kind[kind])
        if not rows:
            return None
        if delta is not None:
            k, sym, _ = min(rows, key=lambda r: abs(r[2] - delta) if delta != 0.5 else abs(r[0] - spot))
            if side < 0:
                shorts[kind] = k
        else:
            want = shorts[kind] - wing * spot if kind == "put" else shorts[kind] + wing * spot
            k, sym, _ = min(rows, key=lambda r: abs(r[0] - want))
        legs.append((sym, "buy" if side > 0 else "sell", kind, k))
    return legs


def structure_value(legs, snaps):
    """Net mid value per share (long positive) of [(symbol, side, ...)], or None without quotes."""
    v = 0.0
    for sym, side, *_ in legs:
        m, _, _ = mid(snaps.get(sym))
        if m is None:
            return None
        v += m if side == "buy" else -m
    return v


def submit(legs, qty, limit_net, intent, tag):
    """Single leg: plain option order; several legs: mleg. limit_net per share, credit negative (Alpaca's sign)."""
    if len(legs) == 1:
        sym, side = legs[0][0], legs[0][1]
        body = {"symbol": sym, "qty": str(int(qty)), "side": side, "type": "limit",
                "limit_price": f"{abs(limit_net):.2f}", "time_in_force": "day", "client_order_id": tag,
                "position_intent": f"{side}_to_{intent}"}
    else:
        body = {"order_class": "mleg", "qty": str(int(qty)), "type": "limit", "limit_price": f"{limit_net:.2f}",
                "time_in_force": "day", "client_order_id": tag,
                "legs": [{"symbol": s, "side": sd, "ratio_qty": "1", "position_intent": f"{sd}_to_{intent}"}
                         for s, sd, *_ in legs]}
    return A.trade("POST", "/v2/orders", body)


def flip(legs):
    return [(s, "sell" if sd == "buy" else "buy", *rest) for s, sd, *rest in legs]


# ---------------------------------------------------------------- the tick
def main():
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "enabled": enabled, "strategy": SPEC.key,
           "name": SPEC.name, "alloc": ALLOC, "underlying": UNDER, "dte": SPEC.dte, "managed": SPEC.manage}
    try:
        now = now_utc()
        et = now.astimezone(S.ET)
        today, t_et = et.date(), et.time()
        clock = A.trade("GET", "/v2/clock")
        is_open = bool(clock.get("is_open"))
        orders = my_orders()
        positions = A.trade("GET", "/v2/positions") or []
        cur, trips = structures(orders, positions)
        account = A.trade("GET", "/v2/account")
        spot = A.latest_trade(UNDER)
        pending = [o for o in orders if o.get("status") in ("new", "accepted", "pending_new", "partially_filled", "held")]
        snaps = {}
        if is_open and pending:                                   # re-price or cancel stale limit orders
            for o in pending:
                age = now - ts(o.get("submitted_at") or o.get("created_at"))
                if age > timedelta(minutes=10):
                    A.trade("DELETE", f"/v2/orders/{o['id']}")
                    act("cancel", f"cancelled unfilled {o['client_order_id'].split('-')[0]} order after {age.seconds//60} min")
            orders = my_orders()
            pending = [o for o in orders if o.get("status") in ("new", "accepted", "pending_new", "partially_filled", "held")]
        if cur:
            snaps = A.option_snapshots(UNDER, expiration_date=cur["exp"].isoformat())
            val = structure_value(cur["legs"], snaps)
            credit = -cur["open"]
            why = None
            if today >= cur["exp"] and t_et >= dtime(15, 30):
                if val is None or abs(val) > 0.05:
                    why = "expiry day"
            elif SPEC.manage and val is not None and credit > 0:
                pnl_ps = val - cur["open"]                         # credit received minus the cost to close now
                if pnl_ps >= 0.5 * credit:
                    why = "50% profit"
                elif (cur["exp"] - today).days <= 21:
                    why = "21 days left"
                elif pnl_ps <= -2 * credit:
                    why = "2x loss"
            def leg_info(s):
                sn = snaps.get(s) or {}
                g = sn.get("greeks") or {}
                m_, b_, a_ = mid(sn)
                return {"iv": f(sn.get("impliedVolatility")), "delta": f(g.get("delta")), "theta": f(g.get("theta")),
                        "mid": m_, "bid": b_, "ask": a_}
            out["position"] = {"legs": [{"symbol": s, "side": sd, **(parse(s) or {}), **leg_info(s)} for s, sd, _ in cur["legs"]],
                               "qty": cur["qty"], "open": cur["open"], "value": val, "t0": cur["t0"],
                               "exp": cur["exp"].isoformat(), "dte": (cur["exp"] - today).days,
                               "upl": None if val is None else (val - cur["open"]) * 100 * cur["qty"]}
            if why and is_open and not pending:
                close_legs = flip([(s, sd) for s, sd, _ in cur["legs"]])
                cval = structure_value(close_legs, snaps)           # cost to close, per share (positive = pay)
                lim = cval if cval is not None else 0.05
                if why == "expiry day" and len(close_legs) == 1:
                    a = mid(snaps.get(close_legs[0][0]))[2]
                    lim = a if a else lim                           # take the offer: must be flat today
                submit(close_legs, cur["qty"], round(lim, 2), "close", f"{XTAG}{why.replace(' ', '_').replace('%', 'pct')}-{SPEC.key}-{int(time.time())}")
                act("exit", f"closing {SPEC.key} ({why}) at {lim:.2f}/share", reason=why)
        elif is_open and not pending and dtime(10, 0) <= t_et <= dtime(15, 0):
            opened_today = any((o.get("submitted_at") or "")[:10] == today.isoformat() and o["client_order_id"].startswith(TAG)
                               and f(o.get("filled_qty"), 0) > 0 for o in orders)
            attempts = sum(1 for o in orders if (o.get("submitted_at") or "")[:10] == today.isoformat()
                           and o["client_order_id"].startswith(TAG))
            if not opened_today and attempts < 5:
                exp, contracts = pick_expiry(today, SPEC.dte)
                if not exp:
                    act("info", "no tradable contracts found")
                else:
                    snaps = A.option_snapshots(UNDER, expiration_date=exp.isoformat())
                    t = max(1, (exp - today).days) / 365
                    legs = choose_legs(SPEC, contracts, snaps, spot, t)
                    val = structure_value(legs, snaps) if legs else None
                    if legs and val is not None:
                        eq = f(account["equity"]) * ALLOC
                        if SPEC.sizing == "cash":
                            per = max(k for *_, k in legs) * 100 if not SPEC.shares else spot * 100
                        elif SPEC.sizing == "notional":
                            per = spot * 100
                        else:
                            per = max(0.01, O.max_loss([{"kind": kd, "side": 1 if sd == "buy" else -1, "k": k}
                                                        for _, sd, kd, k in legs], -val)) * 100 / SPEC.risk_pct
                        qty = int(eq // per)
                        # mid, nudged toward the market on each re-attempt (credit: accept a little less)
                        spread = sum((mid(snaps.get(s))[2] or 0) - (mid(snaps.get(s))[1] or 0) for s, *_ in legs) / 2
                        lim = round(val + attempts * 0.25 * spread, 2)   # credit: a little less; debit: a little more
                        if qty <= 0:
                            act("skip", f"size rounds to 0 (collateral/risk per structure ${per:,.0f} > {ALLOC:.0%} of equity)")
                        elif not enabled:
                            act("skip", "bot disabled (BOT_ENABLED=false)")
                        else:
                            submit(legs, qty, lim, "open", f"{TAG}{SPEC.key}-{int(time.time())}")
                            what = " / ".join(f"{sd.upper()} {kd} {k:g}" for _, sd, kd, k in legs)
                            act("entry", f"{SPEC.key}: {what} exp {exp} ×{qty} limit {lim:+.2f}/share "
                                f"({'credit' if lim < 0 else 'debit'}; SPY {spot:.2f})")
                    else:
                        act("info", f"no quotes for the {exp} chain yet")
        if ACTIONS:                                           # state after this tick's orders
            orders = my_orders()
            positions = A.trade("GET", "/v2/positions") or []
            cur2, trips = structures(orders, positions)
            pending = [o for o in orders if o.get("status") in ("new", "accepted", "pending_new", "partially_filled", "held")]
            if not cur2:
                out.pop("position", None)
        out["trades"] = trips[:40]
        wins = [t for t in trips if t["pnl"] > 0]
        out["stats"] = {"trades": len(trips), "wins": len(wins), "net_pnl": sum(t["pnl"] for t in trips),
                        "win_rate": len(wins) / len(trips) if trips else None}
        out["pending"] = [{"t": o.get("submitted_at"), "tag": o["client_order_id"].split("-")[0], "limit": f(o.get("limit_price")),
                           "status": o["status"]} for o in pending]
        out["spot"] = spot
        out["status"] = "disabled" if not enabled else ("trading day" if is_open else "market closed")
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = ACTIONS
    with open("options_bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"), default=str)
    print("options bot:", out.get("status"), "| actions:", len(ACTIONS))


if __name__ == "__main__":
    main()
