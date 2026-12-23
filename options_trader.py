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
# Books (research_options.py --v2, Dec 22 2026): the best strategies by robust in-sample Sharpe (2018–2023) that need
# no SPY shares (covered calls would collide with the TOM bot), checked on REAL option prices Feb 2024 → Dec 2026:
#   csp_atm_30+trend  robust IS 0.62 · real +10.9%, Sharpe 0.73, max DD −5.9%  — 1 contract (~$73k collateral)
#   bps_20d_7+trend   robust IS 0.48 · real +21.3%, Sharpe 0.56, max DD −17.5% — several small spreads
# Dec 23 2026: the put book no longer opens trades. It ties up ~75% of equity for SPY exposure the daily CORE earns more
# on (modelled 2018-23 / 2024-26: put +2.6% / +4.6% a year, core +12.3% / +12.1%). An open put is managed to expiry.
DEFAULT = "bps_20d_7+trend:0.25"
_raw = [x.strip() for x in (os.environ.get("OPT_STRATEGY") or DEFAULT).split(",") if x.strip()]
_parsed = [(x.split(":")[0], float(x.split(":")[1]) if ":" in x else None) for x in _raw]
_parsed = [(k, w) for k, w in _parsed if k in O.SPECS] or [("bps_20d_7+trend", 0.25)]
KEYS = [k for k, _ in _parsed]
SPECS = {k: O.SPECS[k] for k in KEYS}
SPEC = SPECS[KEYS[0]]
KEY = KEYS[0]
ALLOC = float(os.environ.get("OPT_ALLOC") or 1.0)        # multiplies the book weights (share of account equity)
WEIGHTS = {k: (w if w is not None else 1 / len(KEYS)) for k, w in _parsed}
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


# ---------------------------------------------------------------- filters (trend / VIX), once a day
def gate_today():
    """(SPY above its 200-day average, VIX at or above its 1-year median) as of the previous close; cached per day."""
    path = "options_gate.json"
    today = now_utc().astimezone(S.ET).date().isoformat()
    try:
        with open(path) as fh:
            g = json.load(fh)
        if g.get("day") == today:
            return g
    except Exception:
        pass
    g = {"day": today, "trend": None, "vix": None}
    try:
        raw = A.bars([UNDER], "1Day", (now_utc() - timedelta(days=420)).strftime("%Y-%m-%dT%H:%M:%SZ"), adjustment="split")
        closes = [float(r["c"]) for r in raw.get(UNDER, []) if r["t"][:10] < today]
        if len(closes) >= 200:
            g["trend"] = closes[-1] > sum(closes[-200:]) / 200
            g["spy"], g["sma200"] = closes[-1], sum(closes[-200:]) / 200
        try:
            v = O.cboe_vix()
        except Exception:
            v = O.yahoo_daily("^VIX", date.today() - timedelta(days=400), date.today())
        vs = [v[d] for d in sorted(v) if d.isoformat() < today][-252:]
        if len(vs) >= 60:
            med = sorted(vs)[len(vs) // 2]
            g["vix"], g["vix_now"], g["vix_median"] = vs[-1] >= med, vs[-1], med
    except Exception as e:
        g["error"] = str(e)[:120]
    with open(path, "w") as fh:
        json.dump(g, fh)
    return g


def allowed(spec, gate):
    flt = spec.extra.get("filter")
    if not flt:
        return True, ""
    if flt in ("trend", "both") and gate.get("trend") is False:
        return False, "trend filter: SPY below its 200-day average"
    if flt in ("vix", "both") and gate.get("vix") is False:
        return False, "VIX filter: VIX below its 1-year median"
    return True, ""


def committed(orders, positions):
    """Collateral / maximum loss already tied up by every open option structure, per strategy family (the key
    before any "+filter"), in dollars: cash-secured puts = strike x 100; spreads = width x 100."""
    total, seen = {}, set()
    for o in orders:
        cid = o.get("client_order_id") or ""
        if not cid.startswith(TAG):
            continue
        k = cid.split("-")[1].replace(".", "+")
        if k in seen:
            continue
        seen.add(k)
        cur, _ = structures(book_orders(orders, k), positions)
        if not cur:
            continue
        legs = [(parse(s) or {}) | {"side": sd} for s, sd, _ in cur["legs"]]
        puts = sorted((l for l in legs if l.get("kind") == "put"), key=lambda l: l["k"])
        calls = sorted((l for l in legs if l.get("kind") == "call"), key=lambda l: l["k"])
        width = max([puts[1]["k"] - puts[0]["k"]] if len(puts) == 2 else [] +
                    ([calls[1]["k"] - calls[0]["k"]] if len(calls) == 2 else []) or [0.0])
        fam = k.split("+")[0]
        if width:
            total[fam] = total.get(fam, 0.0) + width * 100 * cur["qty"]
        else:
            total[fam] = total.get(fam, 0.0) + sum(l["k"] * 100 * cur["qty"] for l in legs
                                                   if l["side"] == "sell" and l.get("kind") == "put")
    return total


def slug(key):
    return key.replace("+", ".")


def book_orders(orders, key):
    sl = slug(key)
    out = []
    for o in orders:
        p = (o.get("client_order_id") or "").split("-")
        if (p[0] == "op" and len(p) >= 3 and p[1] == sl) or (p[0] == "opx" and len(p) >= 4 and p[2] == sl):
            out.append(o)
    return out


# ---------------------------------------------------------------- the tick
PENDING = ("new", "accepted", "pending_new", "partially_filled", "held")


def run_book(spec, alloc, ctx, can_open=True):
    """Manage or open one strategy's structure. Returns its report for options_bot.json."""
    key, today, t_et, now = spec.key, ctx["today"], ctx["t_et"], ctx["now"]
    orders = book_orders(ctx["orders"], key)
    cur, trips = structures(orders, ctx["positions"])
    pending = [o for o in orders if o.get("status") in PENDING]
    rep = {"key": key, "name": spec.name, "alloc": alloc, "dte": spec.dte, "managed": spec.manage,
           "filter": spec.extra.get("filter")}
    ok, why_not = allowed(spec, ctx["gate"])
    rep["filter_ok"], rep["filter_note"] = ok, why_not
    snaps = {}
    if ctx["is_open"] and pending:                         # cancel stale limit orders (re-priced on the next tick)
        for o in pending:
            age = now - ts(o.get("submitted_at") or o.get("created_at"))
            if age > timedelta(minutes=10):
                A.trade("DELETE", f"/v2/orders/{o['id']}")
                act("cancel", f"{key}: cancelled unfilled order after {age.seconds//60} min", method=key)
        pending = []
    if cur:
        for s_, _, _ in cur["legs"]:
            ctx["used"].add(s_)
        snaps = A.option_snapshots(UNDER, expiration_date=cur["exp"].isoformat())
        val = structure_value(cur["legs"], snaps)
        credit = -cur["open"]
        why = None
        if today >= cur["exp"] and t_et >= dtime(15, 30):
            if val is None or abs(val) > 0.05:
                why = "expiry day"
        elif spec.manage and val is not None and credit > 0:
            pnl_ps = val - cur["open"]
            if pnl_ps >= 0.5 * credit:
                why = "50% profit"
            elif (cur["exp"] - today).days <= 21:
                why = "21 days left"
            elif pnl_ps <= -2 * credit:
                why = "2x loss"

        def leg_info(s_):
            sn = snaps.get(s_) or {}
            g = sn.get("greeks") or {}
            m_, b_, a_ = mid(sn)
            return {"iv": f(sn.get("impliedVolatility")), "delta": f(g.get("delta")), "theta": f(g.get("theta")),
                    "mid": m_, "bid": b_, "ask": a_}
        rep["position"] = {"legs": [{"symbol": s_, "side": sd, **(parse(s_) or {}), **leg_info(s_)} for s_, sd, _ in cur["legs"]],
                           "qty": cur["qty"], "open": cur["open"], "value": val, "t0": cur["t0"],
                           "exp": cur["exp"].isoformat(), "dte": (cur["exp"] - today).days,
                           "upl": None if val is None else (val - cur["open"]) * 100 * cur["qty"]}
        if why and ctx["is_open"] and not pending:
            close_legs = flip([(s_, sd) for s_, sd, _ in cur["legs"]])
            cval = structure_value(close_legs, snaps)
            lim = cval if cval is not None else 0.05
            if why == "expiry day" and len(close_legs) == 1:
                a = mid(snaps.get(close_legs[0][0]))[2]
                lim = a if a else lim
            submit(close_legs, cur["qty"], round(lim, 2), "close",
                   f"{XTAG}{why.replace(' ', '_').replace('%', 'pct')}-{slug(key)}-{int(time.time())}")
            act("exit", f"{key}: closing ({why}) at {lim:.2f}/share", reason=why, method=key)
    elif not can_open:
        rep["note"] = "retired book: no new positions"
    elif ctx["is_open"] and not pending and dtime(10, 0) <= t_et <= dtime(15, 0) and not ok:
        rep["note"] = why_not
    elif ctx["is_open"] and not pending and dtime(10, 0) <= t_et <= dtime(15, 0):
        opened_today = any((o.get("submitted_at") or "")[:10] == today.isoformat() and o["client_order_id"].startswith(TAG)
                           and f(o.get("filled_qty"), 0) > 0 for o in orders)
        attempts = sum(1 for o in orders if (o.get("submitted_at") or "")[:10] == today.isoformat()
                       and o["client_order_id"].startswith(TAG))
        if not opened_today and attempts < 5:
            exp, contracts = pick_expiry(today, spec.dte)
            if not exp:
                act("info", f"{key}: no tradable contracts found", method=key)
            else:
                snaps = A.option_snapshots(UNDER, expiration_date=exp.isoformat())
                free = [c for c in contracts if c["symbol"] not in ctx["used"]]   # one book per contract
                t = max(1, (exp - today).days) / 365
                legs = choose_legs(spec, free, snaps, ctx["spot"], t)
                val = structure_value(legs, snaps) if legs else None
                if legs and val is not None:
                    eq = ctx["equity"] * alloc
                    if spec.sizing == "cash":
                        per = max(k for *_, k in legs) * 100 if not spec.shares else ctx["spot"] * 100
                    elif spec.sizing == "notional":
                        per = ctx["spot"] * 100
                    else:
                        per = max(0.01, O.max_loss([{"kind": kd, "side": 1 if sd == "buy" else -1, "k": k}
                                                    for _, sd, kd, k in legs], -val)) * 100 / spec.risk_pct
                    fam = key.split("+")[0]
                    used_all = sum(ctx["committed"].values())
                    room = max(0.0, ctx["equity"] * ctx["alloc_total"] - used_all)        # all books together
                    mine = max(0.0, eq - ctx["committed"].get(fam, 0.0))                 # this book's family
                    qty = int(min(mine, room) // per)
                    spread = sum((mid(snaps.get(s_))[2] or 0) - (mid(snaps.get(s_))[1] or 0) for s_, *_ in legs) / 2
                    lim = round(val + attempts * 0.25 * spread, 2)
                    if qty <= 0:
                        act("skip", f"{key}: size rounds to 0 (${per:,.0f} per structure > {alloc:.0%} of equity)", method=key)
                    elif not ctx["enabled"]:
                        act("skip", f"{key}: bot disabled (BOT_ENABLED=false)", method=key)
                    else:
                        submit(legs, qty, lim, "open", f"{TAG}{slug(key)}-{int(time.time())}")
                        ctx["committed"][fam] = ctx["committed"].get(fam, 0.0) + qty * (per if spec.sizing != "risk" else per * spec.risk_pct)
                        for s_, *_ in legs:
                            ctx["used"].add(s_)
                        what = " / ".join(f"{sd.upper()} {kd} {k:g}" for _, sd, kd, k in legs)
                        act("entry", f"{key}: {what} exp {exp} ×{qty} limit {lim:+.2f}/share "
                            f"({'credit' if lim < 0 else 'debit'}; SPY {ctx['spot']:.2f})", method=key)
                else:
                    act("info", f"{key}: no quotes for the {exp} chain yet", method=key)
    rep["_trips"] = trips
    return rep


def main():
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off")
    out = {"as_of": now_utc().isoformat(timespec="seconds"), "enabled": enabled, "strategy": ",".join(KEYS),
           "name": " + ".join(SPECS[k].name.split(",")[0] for k in KEYS), "alloc": ALLOC, "underlying": UNDER,
           "dte": SPEC.dte, "managed": SPEC.manage}
    try:
        now = now_utc()
        et = now.astimezone(S.ET)
        clock = A.trade("GET", "/v2/clock")
        ctx = {"now": now, "today": et.date(), "t_et": et.time(), "is_open": bool(clock.get("is_open")),
               "orders": my_orders(), "positions": A.trade("GET", "/v2/positions") or [], "enabled": enabled,
               "spot": A.latest_trade(UNDER), "used": set(),
               "gate": gate_today() if any(SPECS[k].extra.get("filter") for k in KEYS) else {}}
        ctx["equity"] = f(A.trade("GET", "/v2/account")["equity"])
        ctx["alloc_total"] = sum(WEIGHTS.values()) * ALLOC
        ctx["committed"] = committed(ctx["orders"], ctx["positions"])
        books = [run_book(SPECS[k], WEIGHTS[k] * ALLOC, ctx) for k in KEYS]
        # books no longer configured but still holding a structure (e.g. after a strategy change): manage only
        held = {(o.get("client_order_id") or "").split("-")[1].replace(".", "+") for o in ctx["orders"]
                if (o.get("client_order_id") or "").startswith(TAG)}
        for k in sorted(held - set(KEYS)):
            if k in O.SPECS and structures(book_orders(ctx["orders"], k), ctx["positions"])[0]:
                b = run_book(O.SPECS[k], 0.0, ctx, can_open=False)
                b["retired"] = True
                books.append(b)
        if ACTIONS:                                           # state after this tick's orders
            ctx["orders"], ctx["positions"] = my_orders(), A.trade("GET", "/v2/positions") or []
        trips_all = []
        for b in books:
            orders = book_orders(ctx["orders"], b["key"])
            cur, trips = structures(orders, ctx["positions"])
            if not cur:
                b.pop("position", None)
            b.pop("_trips", None)
            b["trades"] = trips[:30]
            w = [t for t in trips if t["pnl"] > 0]
            b["stats"] = {"trades": len(trips), "wins": len(w), "net_pnl": sum(t["pnl"] for t in trips),
                          "win_rate": len(w) / len(trips) if trips else None}
            b["pending"] = [{"t": o.get("submitted_at"), "limit": f(o.get("limit_price")), "status": o["status"]}
                            for o in orders if o.get("status") in PENDING]
            trips_all += [{**t, "book": b["key"]} for t in trips]
        out["books"] = books
        out["gate"] = ctx["gate"]
        trips_all.sort(key=lambda t: t["t1"], reverse=True)
        w = [t for t in trips_all if t["pnl"] > 0]
        out["trades"] = trips_all[:40]
        out["stats"] = {"trades": len(trips_all), "wins": len(w), "net_pnl": sum(t["pnl"] for t in trips_all),
                        "win_rate": len(w) / len(trips_all) if trips_all else None}
        first = next((b for b in books if b.get("position")), None)
        if first:
            out["position"] = first["position"]               # backwards compatible (first open book)
        out["spot"] = ctx["spot"]
        out["status"] = "disabled" if not enabled else ("trading day" if ctx["is_open"] else "market closed")
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = ACTIONS
    with open("options_bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"), default=str)
    print("options bot:", out.get("status"), "| books:", len(KEYS), "| actions:", len(ACTIONS))


if __name__ == "__main__":
    main()
