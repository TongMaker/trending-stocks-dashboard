"""research.yml mode order_check: does the crypto bot's order path work on the real paper account?

Buys about $12 of Bitcoin with the bot's own order format (tag `ct-`, so no bot counts it) and sells it again at once.
Costs a few cents of paper money. Prints what Alpaca answers, and whether the bot's own parsing understands it."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import alpaca_api as A
import crypto_trader as B
from common import f

SYM, stamp = "BTC/USD", int(time.time())
show = lambda o: {k: o.get(k) for k in ("symbol", "side", "type", "time_in_force", "status", "qty", "filled_qty", "filled_avg_price", "limit_price", "filled_at", "client_order_id")}


def wait(oid, s=20):
    for _ in range(s):
        o = A.trade("GET", f"/v2/orders/{oid}")
        if o["status"] in ("filled", "canceled", "rejected", "expired"):
            return o
        time.sleep(1)
    return o


def position():
    return next((p for p in A.trade("GET", "/v2/positions") or [] if B.flat(p["symbol"]) == B.flat(SYM)), None)


a = next(x for x in A.trade("GET", "/v2/assets", status="active", asset_class="crypto") if x["symbol"] == SYM)
print("ASSET", {k: a.get(k) for k in ("symbol", "tradable", "min_order_size", "min_trade_increment", "price_increment")})
if position():
    sys.exit("a Bitcoin position is already open: not touching it")
q = A.crypto_quotes([SYM])[SYM]
px = f(q["ap"]) * 1.001
n = B.num(12 / px, a.get("min_trade_increment"))
body = dict(symbol=SYM, qty=n, side="buy", type="limit", time_in_force="gtc", limit_price=B.num(px, a.get("price_increment")), client_order_id=f"ct-{B.flat(SYM)}-{stamp}")
print("QUOTE", q["bp"], q["ap"], "| BODY", body)
buy = wait(A.trade("POST", "/v2/orders", body)["id"])
print("BUY", show(buy))
p = position()
print("POSITION", p and {k: p.get(k) for k in ("symbol", "asset_class", "qty", "qty_available", "avg_entry_price", "current_price", "market_value", "unrealized_pl", "unrealized_intraday_pl")})
if p:
    sell = wait(A.trade("POST", "/v2/orders", dict(symbol=SYM, qty=B.num(f(p["qty"]), a.get("min_trade_increment")), side="sell", type="market", time_in_force="gtc",
                                                   client_order_id=f"ctx-test-{B.flat(SYM)}-{stamp}"))["id"])
    print("SELL", show(sell))
    held, trips = B.round_trips([{**o, "symbol": SYM, "client_order_id": o["client_order_id"].replace("ctx-", B.XTAG).replace("ct-", B.TAG)} for o in (sell, buy)])
    print("PARSED held", held, "| trips", trips)
elif buy["status"] != "filled":
    A.trade("DELETE", f"/v2/orders/{buy['id']}")
print("LEFT", position())
