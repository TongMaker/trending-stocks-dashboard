"""Crypto paper bot: long-only, 5/10-minute bars, around the clock (live.py calls it every minute, weekends too).

Rule and coin list come from research_crypto.py and use the same code (crypto_signals.py). Stateless: everything is read
back from its own Alpaca paper orders, `cr-<COIN>-<signal bar>` (entries) and `crx-<why>-<COIN>-<time>` (exits).
A stop-limit order rests at Alpaca, so the stop works between ticks and while the runner is handing over.
Env: CRYPTO_ALLOC (share of the account, default 0.02; 0 = manage what is open, buy nothing), BOT_ENABLED.
Alpaca takes the buy fee out of the coins received, so the amount held is a little below the amount bought.
"""
from __future__ import annotations

import json
import math
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

import alpaca_api as A
import crypto_signals as C
import trader as T            # shared helpers only: now_utc, ts, f, trade_stats

TAG, XTAG = "cr-", "crx-"
ALLOC = float(os.environ.get("CRYPTO_ALLOC") or 0.02)
# The study (run 51444863293): 0 of 792 variants made money after fees in either period. This is the smallest loss among
# its top-ranked ones; it runs on paper, small, because the user asked for a live crypto bot, not because it passed.
RULE = {"tf": 10, "method": "range breakout 0.8", "trend": "coin > 20d", "entry": "limit", "list": "most traded"}
RESEARCH = {"is": "Feb 2024 – Dec 2025", "oos": "2026",
            "rows": [["This rule, after fees", -0.145, -0.144], ["This rule, before fees", 0.39, 0.08], ["Worst drop of this rule", -0.160, -0.181],
                     ["Median of the 396 versions on 10-minute bars", -0.918, -0.736], ["Holding Bitcoin", 0.684, -0.452]],
            "verdict": "In tests: loses money after fees (about 14% of its share of the account in 2026). None of 792 versions made a profit, so this is an experiment on a small share.",
            "note": "Fees 0.15% per filled limit buy and 0.25% per sale, plus each coin's own price gap. The rule had the smallest loss among the best-ranked versions."}
CACHE, KEEP_DAYS, HOLD_H = "crypto_cache.npz", 34, 24
LIVE = ("new", "accepted", "pending_new", "partially_filled", "held", "pending_cancel")
flat = lambda s: s.replace("/", "")


def load_bars(pairs, now):
    """({pair: gap-free 5-minute bars up to the end of today}, start epoch, completed bars). Cached between ticks."""
    t0 = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) - KEEP_DAYS * 86400
    n = (KEEP_DAYS + 1) * C.DAY
    raw = {s: np.full((n, 5), np.nan) for s in pairs}
    since = t0
    try:
        with np.load(CACHE) as z:
            shift, old = (t0 - int(z["t0"])) // 300, set(z["pairs"].tolist())
            if set(pairs) <= old and 0 <= shift < n:
                for s in pairs:
                    a = z[flat(s)][shift:]
                    raw[s][:len(a)] = a
                since = max(t0, int(z["upto"]) - 1800)
    except (OSError, KeyError, ValueError):
        pass
    iso = lambda e: datetime.fromtimestamp(e, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    groups = [pairs[i::6] for i in range(6) if pairs[i::6]]            # in parallel: the first run needs 34 days
    with ThreadPoolExecutor(6) as ex:
        for got in ex.map(lambda g: A.crypto_bars(g, "5Min", iso(since)), groups):
            for s, rows in got.items():
                for r in rows:
                    i = (int(T.ts(r["t"]).timestamp()) - t0) // 300
                    if s in raw and 0 <= i < n:
                        raw[s][i] = r["o"], r["h"], r["l"], r["c"], r.get("v") or 0
    np.savez(CACHE, t0=t0, upto=int(now.timestamp()), pairs=np.array(pairs), **{flat(s): x for s, x in raw.items()})
    done = (int(now.timestamp()) - t0) // 300                           # completed 5-minute bars
    out = {}
    for s, x in raw.items():
        x = x.copy()
        x[done:] = np.nan
        have = ~np.isnan(x[:, 3])
        if have.sum() < 5 * C.DAY:
            continue
        last = np.maximum.accumulate(np.where(have, np.arange(n), -1))
        c = np.where(last >= 0, x[np.maximum(last, 0), 3], np.nan)
        for k in range(4):
            x[:, k] = np.where(have, x[:, k], c)
        x[:, 4] = np.where(have, x[:, 4], 0.0)
        x[done:, :4] = np.nan
        out[s] = x
    return out, t0, done


def round_trips(orders):
    """({pair: open entry}, closed trades with fees) from this bot's filled orders."""
    held, trips = {}, []
    for o in sorted((o for o in orders if T.f(o.get("filled_qty"), 0) > 0), key=lambda o: o.get("filled_at") or o["submitted_at"]):
        s, q, p, t = o["symbol"], T.f(o["filled_qty"]), T.f(o["filled_avg_price"]), o.get("filled_at") or o["submitted_at"]
        cid = o["client_order_id"]
        if cid.startswith(TAG):
            fee = C.MAKER if o.get("type") == "limit" else C.TAKER
            h = held.setdefault(s, {"qty": 0.0, "cost": 0.0, "t0": t, "bar": int(cid.rsplit("-", 1)[1]), "got": 0.0, "sold": 0.0})
            h["qty"] += q
            h["cost"] += p * q
            h["fee"] = fee
        elif s in held:
            h = held[s]
            h["got"] += p * q * (1 - C.TAKER)
            h["sold"] += q
            if h["sold"] >= h["qty"] * (1 - 2 * C.TAKER) - 1e-9:
                entry = h["cost"] / h["qty"]
                trips.append({"sym": s, "side": "long", "method": "crypto", "t0": h["t0"], "t1": t, "entry": entry, "exit": p,
                              "qty": h["qty"], "pnl": h["got"] - h["cost"] - max(0.0, h["sold"] - h["qty"] * (1 - h["fee"])) * p,
                              "r": None, "reason": cid.split("-")[1].replace("_", " ")})
                del held[s]
    for h in held.values():
        h["entry"] = h["cost"] / h["qty"]
    return held, trips[::-1]


def curve(trips, held, positions, bars, t0, done, now):
    """[[time, $]] total gain, open and closed, after fees; rebuilt from the cached bars."""
    if not trips and not held:
        return []
    legs = [(t["sym"], T.ts(t["t0"]).timestamp(), T.ts(t["t1"]).timestamp(), t["entry"], t["qty"], t["pnl"]) for t in trips]
    legs += [(s, T.ts(h["t0"]).timestamp(), math.inf, h["entry"], h["qty"], None) for s, h in held.items()]
    first = max(min(l[1] for l in legs), t0)
    step = 1 if now.timestamp() - first < 3 * 86400 else 12
    iso = lambda e: datetime.fromtimestamp(e, timezone.utc).isoformat(timespec="seconds")
    out = [[iso(first), 0.0 if first == min(l[1] for l in legs) else round(sum(l[5] for l in legs if l[2] <= first), 2)]]
    for i in range(int(first - t0) // 300, done, step):
        t, tot = t0 + (i + 1) * 300, 0.0
        if t <= first:
            continue
        for s, a, b, entry, qty, pnl in legs:
            if b <= t:
                tot += pnl
            elif a < t and s in bars:
                tot += (bars[s][i, 3] - entry) * qty - entry * qty * C.TAKER
        out.append([iso(t), round(tot, 2)])
    live = sum(t["pnl"] for t in trips) + sum(T.f(positions[flat(s)].get("unrealized_pl"), 0) for s in held if flat(s) in positions)
    return out[-600:] + [[iso(now.timestamp()), round(live, 2)]]


def main():
    acts = []

    def act(kind, msg, **kw):
        print(f"[crypto {kind}] {msg}")
        acts.append({"t": T.now_utc().isoformat(timespec="seconds"), "kind": kind, "msg": msg, **kw})
    enabled = os.environ.get("BOT_ENABLED", "").strip().lower() not in ("false", "0", "no", "off") and ALLOC > 0
    now = T.now_utc()
    out = {"as_of": now.isoformat(timespec="seconds"), "enabled": enabled, "alloc": ALLOC, "rule": RULE, "research": RESEARCH}
    try:
        assets = {a["symbol"]: a for a in A.trade("GET", "/v2/assets", status="active", asset_class="crypto")
                  if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in C.STABLE}
        after = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
        pair = {flat(s): s for s in assets}                            # positions say BTCUSD, orders BTC/USD

        def mine():
            return [{**o, "symbol": pair.get(flat(o["symbol"]), o["symbol"])} for o in A.all_orders(after)
                    if (o.get("client_order_id") or "").startswith((TAG, XTAG))]
        where = lambda: {p["symbol"].replace("/", ""): p for p in A.trade("GET", "/v2/positions") or []}
        orders, positions = mine(), where()
        held, trips = round_trips(orders)
        bars, t0, done = load_bars(sorted(assets), now)
        tf, per = RULE["tf"], RULE["tf"] // 5
        end = done // per                                              # completed bars of the rule's size
        sig = {}
        for s, x in bars.items():
            y = x if per == 1 else C.tenmin(x)
            en, ex, sd = C.signals(y, tf)[0][RULE["method"]]
            sig[s] = (y, en, ex, sd, C.signals(y, tf)[1])
        today = KEEP_DAYS                                              # index of the current UTC day
        coins = [s for s, m in C.lists(bars, KEEP_DAYS + 1)[0][RULE["list"]].items() if m[today]] if "BTC/USD" in bars else []
        ok_btc = "BTC/USD" in sig and bool(sig["BTC/USD"][4][end - 1])
        working = [o for o in orders if o["status"] in LIVE]

        def cancel(o):
            try:
                A.trade("DELETE", f"/v2/orders/{o['id']}")
            except A.AlpacaError as e:
                if e.status not in (404, 422):
                    raise

        def send(body, kind, msg, sym):
            try:
                o = A.trade("POST", "/v2/orders", body)
                act(kind, msg, sym=sym)
                return o
            except Exception as e:
                act("error", f"{sym}: {str(e)[:180]}", sym=sym)

        def num(x, inc):                                               # rounded down to the pair's increment
            inc = T.f(inc) or 1e-9
            k = max(0, -math.floor(math.log10(inc) + 1e-9))
            return f"{math.floor(x / inc + 1e-9) * inc:.{k}f}"
        for o in working:                                              # resting entry not filled within one bar
            if o["client_order_id"].startswith(TAG) and now - T.ts(o["submitted_at"]) >= timedelta(minutes=tf):
                cancel(o)
        view = []
        for s, h in list(held.items()):
            p = positions.get(flat(s))
            if not p or s not in assets:
                continue
            inc, pinc = assets[s].get("min_trade_increment"), assets[s].get("price_increment")
            a = (h["bar"] - t0) // (tf * 60) + 1                       # first bar after the signal
            sd = float(sig[s][3][a - 1]) if s in sig and 0 < a <= end else math.nan
            stop = h["entry"] * (1 - C.stop_frac(sd if sd == sd else 0.05))
            px = T.f(p.get("current_price"))
            h.update(stop=stop, price=px, upl=T.f(p.get("unrealized_pl"), 0.0))
            guard = [o for o in working if o["symbol"] == s and o["client_order_id"].startswith(f"{XTAG}stop-")]
            if any(o["symbol"] == s and o["client_order_id"].startswith(XTAG) and o not in guard for o in working):
                continue                                               # an exit is already on its way
            why = ("time" if now - T.ts(h["t0"]) >= timedelta(hours=HOLD_H) else
                   "signal" if s in sig and a < end and bool(sig[s][2][a:end].any()) else
                   "stop_market" if px and px < stop * 0.995 else None)
            if why:
                for o in guard:
                    cancel(o)
                for _ in range(10 if guard else 0):                    # cancelled asynchronously
                    if not any(o["id"] in {g["id"] for g in guard} for o in A.trade("GET", "/v2/orders", status="open", limit=500) or []):
                        break
                    time.sleep(1)
                p = where().get(flat(s))
                if p:
                    q = num(T.f(p["qty"]), inc)
                    send({"symbol": s, "qty": q, "side": "sell", "type": "market", "time_in_force": "gtc",
                          "client_order_id": f"{XTAG}{why}-{flat(s)}-{int(now.timestamp())}"}, "exit", f"SELL {q} {s} ({why.replace('_', ' ')})", s)
            elif not guard:
                q = num(T.f(p.get("qty_available") or p["qty"]), inc)
                if float(q) > 0:
                    send({"symbol": s, "qty": q, "side": "sell", "type": "stop_limit", "stop_price": num(stop, pinc),
                          "limit_price": num(stop * 0.98, pinc), "time_in_force": "gtc",
                          "client_order_id": f"{XTAG}stop-{flat(s)}-{int(now.timestamp())}"}, "protect", f"stop for {s} at {num(stop, pinc)}", s)
        account = A.trade("GET", "/v2/account")
        slot = T.f(account["equity"]) * ALLOC / (C.SLOTS if RULE["list"] != "all coins" else max(1, len(sig)))
        cash = min(T.f(account.get("cash"), 0), T.f(account.get("non_marginable_buying_power"), T.f(account.get("cash"), 0)))
        busy = {o["symbol"] for o in working} | set(held)
        bar = t0 + (end - 1) * tf * 60
        fresh = now.timestamp() - (bar + tf * 60) < tf * 60
        for s in coins:
            y, en, ex, sd, ok = sig[s]
            px, note = float(y[end - 1, 3]), "waiting for a signal"
            if RULE["trend"] != "no filter" and not ok[end - 1]:
                note = "below its 20-day average"
            elif RULE["trend"] == "coin+BTC > 20d" and not ok_btc:
                note = "Bitcoin is below its 20-day average"
            elif s in held:
                note = "holding"
            elif en[end - 1]:
                note = "signal"
                cid = f"{TAG}{flat(s)}-{bar}"
                if enabled and fresh and s not in busy and abs(T.f((positions.get(flat(s)) or {}).get("market_value"), 0)) < 5 and len(busy) < C.SLOTS and cash > slot * 1.01 \
                        and not any(o["client_order_id"] == cid for o in orders):
                    a = assets[s]
                    q = num(slot / px, a.get("min_trade_increment"))
                    body = {"symbol": s, "qty": q, "side": "buy", "type": RULE["entry"], "time_in_force": "gtc", "client_order_id": cid}
                    if RULE["entry"] == "limit":
                        body["limit_price"] = num(px, a.get("price_increment"))
                    if float(q) >= (T.f(a.get("min_order_size")) or 0) and float(q) > 0 and send(body, "entry", f"BUY {q} {s} at about {px:g}", s):
                        busy.add(s)
                        cash -= slot
                        note = "buying"
            day = float(px / y[end - 1 - 24 * 60 // tf, 3] - 1) * 100
            view.append({"sym": s, "price": px, "day_pct": day if math.isfinite(day) else None, "note": note})      # NaN would break the page
        if acts:
            orders, positions = mine(), where()
            old = held
            held, trips = round_trips(orders)
            for s, h in held.items():
                p = positions.get(flat(s)) or {}
                h.update(price=T.f(p.get("current_price")), upl=T.f(p.get("unrealized_pl"), 0.0), stop=(old.get(s) or {}).get("stop"))
        out["universe"], out["scanner"] = coins, view
        out["positions"] = [{"sym": s, "managed": True, "method": "crypto", "side": "long", "qty": T.f(positions[flat(s)]["qty"]),
                             "entry": h["entry"], "price": h.get("price"), "t0": h["t0"], "stop": h.get("stop"), "upl": h.get("upl") or 0.0}
                            for s, h in held.items() if flat(s) in positions]
        out["trades"], out["stats"] = trips[:60], T.trade_stats(trips)
        day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
        out["today"] = round(sum(t["pnl"] for t in trips if T.ts(t["t1"]) >= day0)
                             + sum(T.f(positions[flat(s)].get("unrealized_intraday_pl"), h.get("upl") or 0) for s, h in held.items() if flat(s) in positions), 2)
        out["curve"] = curve(trips, held, positions, bars, t0, done, now)
        out["btc_up"] = ok_btc
        out["status"] = "active" if enabled else "disabled"
    except Exception as e:
        traceback.print_exc()
        out["status"], out["error"] = "error", str(e)[:300]
    out["actions"] = acts
    with open("crypto_bot.json", "w") as fh:
        json.dump(out, fh, separators=(",", ":"), default=str)
    print("crypto bot:", out["status"], "| coins:", " ".join(out.get("universe") or []), "| open:", len(out.get("positions") or []), "| actions:", len(acts))


if __name__ == "__main__":
    main()
