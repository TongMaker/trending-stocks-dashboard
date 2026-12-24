"""Crypto paper bot: buys coins that break out to a new high, best KPI score first, and holds them for days (long only).
live.py calls it every minute, day and night; the decision is made once a day from completed UTC days, with the KPIs and
the rule of research_crypto.py (same code: crypto_signals.py).

Stateless: everything is read back from its own Alpaca paper orders, `cr-<COIN>-<yyyymmdd>-<try>` (entries) and
`crx-<why>-<COIN>-<time>` (exits). If RULE has a stop, it rests at Alpaca as a stop-limit order and works between ticks too.
Env: CRYPTO_ALLOC (share of the account, default 0.02; 0 = manage what is open, buy nothing), BOT_ENABLED.
Alpaca takes the buy fee out of the coins received, so the amount held is a little below the amount bought.
"""
from __future__ import annotations

import math
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zipfile import BadZipFile

import numpy as np

import alpaca_api as A
import common
import crypto_signals as C
from common import LIVE, Actions, bot_enabled, f, trade_stats, trained, ts, write_json

TAG, XTAG = "cr-", "crx-"
ALLOC = float(os.environ.get("CRYPTO_ALLOC") or 0.02)
# Chosen on Apr 2021 - Dec 2024, checked on 2025-26 (research_crypto.py, runs 51554473082 and 51559395417; PROGRESS row 44).
# No fixed stop: 15, 25 and 35% all did worse in both periods; the daily exit below the 10-day low limits losses instead.
RULE = {"kind": "breakout", "n": 20, "score": "fitted", "N": 3, "gate": "BTC>100d", "hold": 7, "renew": False, "stop": 0.0}
FIXED_WEIGHTS = {"calm": 0.0765, "nolotto": 0.0574, "liquid": 0.051, "high": 0.0437, "mom7": -0.0433, "trend": -0.0229}
WEIGHTS = trained("crypto", C.KPIS, FIXED_WEIGHTS)      # retrain.py renews them every month
# short name with a positive weight, short name and description with a negative one (the training decides the sign)
NAMES = {"mom7": ("Up this week", "No recent jump", "did not just jump last week"), "mom30": ("Up this month", "Not up this month", "did not run up in the last 30 days"),
         "mom90": ("Up 3 months", "Not up 3 months", "did not run up in the last 90 days"), "smooth": ("Steady climb", "No steady climb", "no steady climb behind it"),
         "high": ("Near high", "Far from high", "well below its 30-day high"), "trend": ("Above average", "Not stretched", "not far above its 50-day average"),
         "calm": ("Calm", "Large moves", "large daily moves"), "liquid": ("Volume", "Little volume", "traded little"),
         "nolotto": ("No huge jump", "Had a jump", "had a huge jump"), "rev1": ("Fell yesterday", "Rose yesterday", "rose yesterday"),
         "resid": ("Beat Bitcoin", "Behind Bitcoin", "lagged Bitcoin over 30 days")}
EPOCH = date(2021, 4, 1)                                # the study's first day: "every N days" counts from here
CACHE, DAYS = "crypto_cache.npz", 130                   # completed days the KPIs need (longest: 100-day average)
MAX_GAP, ENTRY_MIN = 0.015, 10                          # no buying across a wider bid-ask gap; unfilled entries end after 10 min
flat = lambda s: s.replace("/", "")
iso = lambda e: datetime.fromtimestamp(e, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_hours(pairs, now):
    """([coin, hour, ohlcv] from DAYS days ago to this hour, start epoch). A tick only fetches the last hours; the long
    first download is cached group by group, so a time-out or a refused request does not start it over."""
    day0 = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    t0, n = day0 - DAYS * 86400, (DAYS + 1) * 24
    X, upto = np.full((len(pairs), n, 5), np.nan), np.full(len(pairs), t0)
    row = {s: i for i, s in enumerate(pairs)}
    try:
        with np.load(CACHE) as z:
            shift = (t0 - int(z["t0"])) // 3600
            for k, s in enumerate(z["pairs"].tolist()):
                if s in row and 0 <= shift < n:
                    got = z["X"][k, shift:]
                    X[row[s], :len(got)], upto[row[s]] = got, max(t0, int(z["upto"][k]))
    except (OSError, KeyError, ValueError, IndexError, BadZipFile):
        pass
    known, new = [s for s in pairs if upto[row[s]] > t0], [s for s in pairs if upto[row[s]] == t0]
    for g in [known] * bool(known) + [new[i:i + 6] for i in range(0, len(new), 6)]:
        got = A.crypto_bars(g, "1Hour", iso(max(t0, min(upto[row[s]] for s in g) - 2 * 3600)))
        for s in g:
            for r in got.get(s) or []:
                i = (int(ts(r["t"]).timestamp()) - t0) // 3600
                if 0 <= i < n:
                    X[row[s], i] = r["o"], r["h"], r["l"], r["c"], r.get("v") or 0
            upto[row[s]] = int(now.timestamp())
        np.savez("tmp_" + CACHE, t0=t0, upto=upto, pairs=np.array(pairs), X=X)
        os.replace("tmp_" + CACHE, CACHE)
    return X, t0


def round_trips(orders):
    """({pair: open entry}, closed trades with fees, newest first) from this bot's filled orders."""
    held, trips = {}, []
    for o in sorted((o for o in orders if f(o.get("filled_qty"), 0) > 0), key=lambda o: o.get("filled_at") or o["submitted_at"]):
        s, q, p, t = o["symbol"], f(o["filled_qty"]), f(o["filled_avg_price"]), o.get("filled_at") or o["submitted_at"]
        if o["client_order_id"].startswith(TAG):
            h = held.setdefault(s, {"qty": 0.0, "cost": 0.0, "t0": t, "got": 0.0, "sold": 0.0})
            h["qty"] += q
            h["cost"] += p * q
        elif s in held:
            h = held[s]
            h["got"] += p * q * (1 - C.TAKER)
            h["sold"] += q
            if h["sold"] >= h["qty"] * (1 - 2 * C.TAKER) - 1e-9:
                trips.append({"sym": s, "side": "long", "method": "crypto", "t0": h["t0"], "t1": t, "entry": h["cost"] / h["qty"], "exit": p,
                              "qty": h["qty"], "pnl": h["got"] - h["cost"], "r": None, "reason": o["client_order_id"].split("-")[1].replace("_", " ")})
                del held[s]
    for h in held.values():
        h["entry"] = h["cost"] / h["qty"]
    return held, trips[::-1]


def curve(trips, held, X, row, t0, now):
    """[[time, $]] total gain, open and closed, after fees; rebuilt from the hourly bars, last point live."""
    legs = [(t["sym"], ts(t["t0"]).timestamp(), ts(t["t1"]).timestamp(), t["entry"], t["qty"], t["pnl"]) for t in trips]
    legs += [(s, ts(h["t0"]).timestamp(), math.inf, h["entry"], h["qty"], None) for s, h in held.items()]
    if not legs:
        return []
    stamp = lambda e: datetime.fromtimestamp(e, timezone.utc).isoformat(timespec="seconds")
    first = min(l[1] for l in legs)
    start = max(first, t0)
    out = [[stamp(start), 0.0 if start == first else round(sum(l[5] for l in legs if l[2] <= start), 2)]]
    for i in range(int(start - t0) // 3600, int(now.timestamp() - t0) // 3600):
        t, tot = t0 + (i + 1) * 3600, 0.0
        for s, a, b, entry, qty, pnl in legs:
            if b <= t:
                tot += pnl
            elif a < t and s in row:
                seen = X[row[s], :i + 1, 3]
                seen = seen[np.isfinite(seen)]
                tot += (seen[-1] - entry) * qty - entry * qty * C.TAKER if len(seen) else 0.0
        out.append([stamp(t), round(tot, 2)])
    return out[-600:] + [[stamp(now.timestamp()), round(sum(t["pnl"] for t in trips) + sum(h.get("upl") or 0 for h in held.values()), 2)]]


def num(x, inc):
    """x as text, rounded down to the pair's increment."""
    inc = f(inc) or 1e-9
    return f"{math.floor(x / inc + 1e-9) * inc:.{max(0, -math.floor(math.log10(inc) + 1e-9))}f}"


def plan(X, t0, pairs, held):
    """Today's decision from completed days: (pairs to keep, pairs to buy in order, features, scores, today's index)."""
    bars = C.days_of(X[:, :DAYS * 24], 0)
    F = C.build(bars, pairs)
    S = C.scores(F, WEIGHTS)
    lo = (EPOCH - datetime.fromtimestamp(t0, timezone.utc).date()).days
    keep, buy = C.rule(RULE, F, S, lo)(DAYS, {pairs.index(s) for s in held if s in pairs})
    return {pairs[i] for i in keep}, [pairs[i] for i in buy], F, S, bars


def expired(e, i, F):
    """Is the holding time of coin i, bought on day index e, over today? A new breakout on the last day extends it."""
    n = RULE["hold"]
    if not n:
        return False
    if e < 0:
        e %= n                                                         # bought before the history starts
    while DAYS - e >= n:
        e += n
        if not (RULE.get("renew") and F["B"][RULE["n"]][i, e - 1] and F["G"][RULE["gate"]][i, e - 1]):
            return True
    return False


def tick(out, act, now):
    today, day = now.replace(hour=0, minute=0, second=0, microsecond=0), now.strftime("%Y%m%d")
    after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ThreadPoolExecutor(4) as ex:
        got = [ex.submit(A.trade, "GET", "/v2/assets", status="active", asset_class="crypto"), ex.submit(A.all_orders, after),
               ex.submit(A.trade, "GET", "/v2/positions"), ex.submit(A.trade, "GET", "/v2/account")]
        assets, orders, positions, account = [g.result() for g in got]
    assets = {a["symbol"]: a for a in assets if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in C.STABLE}
    pairs = sorted(assets)
    name = {flat(s): s for s in pairs}                                 # positions say BTCUSD, orders BTC/USD
    mine = lambda os_: [{**o, "symbol": name.get(flat(o["symbol"]), o["symbol"])} for o in os_ if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
    where = lambda ps: {flat(p["symbol"]): p for p in ps or []}
    orders, positions = mine(orders), where(positions)
    held, trips = round_trips(orders)
    X, t0 = load_hours(pairs, now)
    row = {s: i for i, s in enumerate(pairs)}
    keep, buy, F, S, bars = plan(X, t0, pairs, held)
    working = [o for o in orders if o["status"] in LIVE]

    def cancel(o):
        try:
            A.trade("DELETE", f"/v2/orders/{o['id']}")
        except A.AlpacaError as e:
            if e.status not in (404, 422):
                raise

    def send(kind, msg, sym, **body):
        try:
            A.trade("POST", "/v2/orders", {"symbol": sym, "time_in_force": "gtc", **body})
            act(kind, msg, sym=sym)
            return True
        except Exception as e:                                         # one rejected order must not stop the other coins
            act("error", f"{sym}: {str(e)[:180]}", sym=sym)

    def details():
        for s, h in held.items():
            p = positions.get(flat(s)) or {}
            h.update(price=f(p.get("current_price")), upl=f(p.get("unrealized_pl"), 0.0), stop=h["entry"] * (1 - RULE["stop"]) if RULE["stop"] else None)
    details()
    for o in working:                                                  # an entry that did not fill: try again at a new price
        if o["client_order_id"].startswith(TAG) and now - ts(o["submitted_at"]) >= timedelta(minutes=ENTRY_MIN):
            cancel(o)
    gate = F["G"][RULE["gate"]][:, -1]
    for s, h in held.items():
        p = positions.get(flat(s))
        if not p or s not in assets:
            continue
        guard = [o for o in working if o["symbol"] == s and o["client_order_id"].startswith(f"{XTAG}stop-")]
        if any(o["symbol"] == s and o["client_order_id"].startswith(XTAG) and o not in guard for o in working):
            continue                                                   # an exit is already on its way
        born = int(ts(h["t0"]).timestamp() - t0) // 86400              # day index of the purchase
        why = ("stop_market" if h["stop"] and h["price"] and h["price"] < h["stop"] * 0.995 else
               "time" if born < DAYS and expired(born, row[s], F) else
               "low" if RULE["kind"] == "breakout" and F["X"][RULE["n"]][row[s], max(0, born):].any() else      # any day since, in case a day was missed
               ("rank" if gate[row[s]] else "trend") if RULE["kind"] == "rank" and born < DAYS and s not in keep else None)
        inc, pinc, stamp = assets[s].get("min_trade_increment"), assets[s].get("price_increment"), int(now.timestamp())
        if why:
            for o in guard:
                cancel(o)
            for _ in range(10 if guard else 0):                        # cancelled asynchronously
                if not {g["id"] for g in guard} & {o["id"] for o in A.trade("GET", "/v2/orders", status="open", limit=500) or []}:
                    break
                time.sleep(1)
            p = where(A.trade("GET", "/v2/positions")).get(flat(s))
            if p:
                q = num(f(p["qty"]), inc)
                send("exit", f"SELL {q} {s} ({why.replace('_', ' ')})", s, qty=q, side="sell", type="market", client_order_id=f"{XTAG}{why}-{flat(s)}-{stamp}")
        elif h["stop"] and not guard:
            q = num(f(p.get("qty_available") or p["qty"]), inc)
            if float(q) > 0:
                send("protect", f"stop for {s} at {num(h['stop'], pinc)}", s, qty=q, side="sell", type="stop_limit", stop_price=num(h["stop"], pinc),
                     limit_price=num(h["stop"] * 0.98, pinc), client_order_id=f"{XTAG}stop-{flat(s)}-{stamp}")
    gone = {t["sym"] for t in trips if ts(t["t1"]) >= today and t["reason"] != "time"}      # not bought back before tomorrow
    busy = set(held) | {o["symbol"] for o in working}
    stopped = {t["sym"] for t in trips if ts(t["t1"]) >= today and t["reason"].startswith("stop")}
    slot, cash = f(account["equity"]) * ALLOC / RULE["N"], min(f(account.get("cash"), 0), f(account.get("non_marginable_buying_power"), f(account.get("cash"), 0)))
    wanted = [s for s in buy if s not in busy | gone]
    quotes = A.crypto_quotes(wanted[:RULE["N"]]) if wanted and out["enabled"] else {}
    notes = {}
    leaving = {a["sym"] for a in act if a["kind"] == "exit"}
    for s in wanted[:RULE["N"]]:
        if not out["enabled"] or len((busy - leaving) | stopped) >= RULE["N"]:
            break
        q = quotes.get(s) or {}
        bid, ask, a = f(q.get("bp"), 0), f(q.get("ap"), 0), assets[s]
        tries = sum(o["client_order_id"].startswith(f"{TAG}{flat(s)}-{day}-") for o in orders)
        if not (0 < bid <= ask) or ask - bid > MAX_GAP * ask:
            notes[s] = "gap between buying and selling price too wide right now"
        elif cash < slot * 1.01:
            notes[s] = "not enough cash"
        elif abs(f((positions.get(flat(s)) or {}).get("market_value"), 0)) < 5:
            px = ask * 1.001                                           # fills at once like a market order, but never far above the quote
            n = num(slot / px, a.get("min_trade_increment"))
            if float(n) >= (f(a.get("min_order_size")) or 0) and float(n) > 0 and send(
                    "entry", f"BUY {n} {s} at about {ask:g}", s, qty=n, side="buy", type="limit", limit_price=num(px, a.get("price_increment")), client_order_id=f"{TAG}{flat(s)}-{day}-{tries}"):
                busy.add(s)
                cash -= slot
                notes[s] = "buying"
    if act:
        orders, positions = mine(A.all_orders(after)), where(A.trade("GET", "/v2/positions"))
        held, trips = round_trips(orders)
        details()
    report(out, now, today, X, t0, pairs, F, S, bars, held, trips, positions, buy, notes)


def report(out, now, today, X, t0, pairs, F, S, bars, held, trips, positions, buy, notes):
    """The coin ranking with every KPI (0-100, higher = better), the market filter, positions, trades and the gain curve."""
    row, sc, gate = {s: i for i, s in enumerate(pairs)}, S[RULE["score"]][:, -1], F["G"][RULE["gate"]][:, -1]
    use = {"fitted": WEIGHTS or C.PRIOR, "prior": C.PRIOR}.get(RULE["score"], {RULE["score"]: 1})
    good = lambda k, i: F["P"][k][i, -1] if use[k] > 0 else 1 - F["P"][k][i, -1]
    n = RULE.get("n") or 20
    level = np.nanmax(bars[1][:, -n:], 1)                              # today's close must beat this high
    order = sorted((i for i in range(len(pairs)) if np.isfinite(sc[i])), key=lambda i: -sc[i])
    h = int(now.timestamp() - t0) // 3600
    fin = lambda x, d=4: round(float(x), d) if math.isfinite(x) else None      # NaN would break the page
    rows = []
    for rank, i in enumerate(order, 1):
        s, px = pairs[i], X[i, :h + 1, 3]
        seen = px[np.isfinite(px)]
        ago = px[:max(0, h - 23)]
        ago = ago[np.isfinite(ago)]
        gap = float(seen[-1] / level[i] - 1) * 100 if len(seen) else math.nan
        rows.append({"sym": s, "rank": rank, "score": fin((sc[i] + 0.5) * 100, 1), "price": fin(seen[-1], 8) if len(seen) else None,
                     "day_pct": fin((seen[-1] / ago[-1] - 1) * 100, 2) if len(ago) else None, "parts": {k: fin(good(k, i) * 100, 0) for k in use},
                     "to_high": fin(gap, 2), "note": "holding" if s in held else notes.get(s) or (
                         ("new high: every slot is in use" if RULE["kind"] == "breakout" else "next in line") if s in buy else
                         "waiting for Bitcoin" if not gate[i] else f"waiting for a new {n}-day high" if RULE["kind"] == "breakout" else "ranked too low")})
    c, k = bars[3][F["btc"]], int(RULE["gate"].rsplit(">", 1)[-1].rstrip("d")) if "BTC" in RULE["gate"] else 0
    out["filter"] = {"days": k, "btc": fin(c[-1], 2), "average": fin(np.nanmean(c[-k:]), 2), "on": bool(F["ma"][k][F["btc"], -1])} if k else None
    out["ranking"], out["weights"] = rows, {k: fin(abs(w) / max(map(abs, use.values()))) for k, w in use.items()}
    out["kpis"] = {k: NAMES[k][2] if w < 0 else C.KPIS[k] for k, w in use.items()}
    out["labels"] = {k: NAMES[k][w < 0] for k, w in use.items()}
    out["universe"] = buy[:RULE["N"]]
    out["positions"] = [{"sym": s, "managed": True, "method": "crypto", "side": "long", "qty": f(positions[flat(s)]["qty"]), "entry": p["entry"],
                         "price": p["price"], "t0": p["t0"], "stop": p["stop"], "upl": p["upl"]} for s, p in held.items() if flat(s) in positions]
    out["trades"], out["stats"] = trips[:60], trade_stats(trips)
    out["today"] = round(sum(t["pnl"] for t in trips if ts(t["t1"]) >= today)
                         + sum(f(positions[flat(s)].get("unrealized_intraday_pl"), p["upl"]) for s, p in held.items() if flat(s) in positions), 2)
    out["curve"] = curve(trips, held, X, row, t0, now)


def main():
    act, now = Actions("crypto "), common.now_utc()
    out = {"as_of": now.isoformat(timespec="seconds"), "enabled": bot_enabled() and ALLOC > 0, "alloc": ALLOC, "rule": RULE}
    try:
        tick(out, act, now)
        out["status"] = "active" if out["enabled"] else "disabled"
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = act
    write_json("crypto_bot.json", out)
    print("crypto bot:", out["status"], "| filter:", "on" if (out.get("filter") or {}).get("on", True) else "off", "| new highs:", " ".join(out.get("universe") or []) or "none", "| open:", len(out.get("positions") or []), "| actions:", len(act))


if __name__ == "__main__":
    main()
