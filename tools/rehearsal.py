"""Rehearsal: one whole session of every stock bot against the in-memory broker of tests/ (made-up prices).

    python3 tools/rehearsal.py [minutes between rounds, default 16: ~40 s]

The day is Dec 24, 2026: early close at 13:00 ET, year-end SPY purchase, little room for overnight positions, ten small
companies held of which one has dropped off the list. Prints every order and any error. The unit tests check each bot
alone; this shows them sharing one account."""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), ROOT]
import alpaca_api as A
import common
from helpers import Broker, S, daily_rows, intraday_rows, sessions

DAY, BEFORE, NEXT = date(2026, 12, 24), date(2026, 12, 23), date(2026, 12, 28)
SMALL = [f"N{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(40)]
BIG = [f"T{chr(65 + i)}" for i in range(10)]
SMALL_BOT = {"BOT_TAG": "sc", "BOT_OUT": "small_intraday.json", "BOT_UNIVERSE": "smallcaps", "MIN_PRICE": "2", "BOT_PROFILE": "small",
             "INTRADAY_ALLOC": "0.05", "BOT_STRATEGY": ""}                  # as in live.py
BOTS = [("trending", "trader", "bot.json", {}), ("multi-day", "small_swing", "small_swing.json", {}),
        ("5-minute", "trader", "small_intraday.json", SMALL_BOT), ("daily", "swing_trader", "swing_bot.json", {}),
        ("options", "options_trader", "options_bot.json", {})]


def at(hour, minute, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=S.ET).astimezone(timezone.utc)


def market():
    """The broker with 18 months of daily and six weeks of 5-minute prices; SPY has fallen below its 200-day average."""
    cal = sessions(date(2025, 6, 2), date(2027, 3, 31))
    past, start = [d for d in cal if d <= DAY], date(2026, 11, 10)
    daily = {s: daily_rows(s, past, seed=i) for i, s in enumerate(SMALL + BIG)}
    spy = lambda i: {"o": 900 - i / 2, "h": 901 - i / 2, "l": 899 - i / 2, "c": 900 - i / 2}
    daily["SPY"] = [{**r, **spy(i)} for i, r in enumerate(daily_rows("SPY", past))]
    bars = {}
    for i, s in enumerate(daily):
        rows = [r for r in intraday_rows(s, (DAY - start).days + 1, seed=i, start=start, vol=0.0022 if s in SMALL else 0.0014)
                if r["t"][:10] != "2026-11-26"]
        k = daily[s][-2]["c"] / [r for r in rows if r["t"][:10] == BEFORE.isoformat()][-1]["c"]
        bars[s] = [{**r, **{x: r[x] * k for x in "ohlc"}} for r in rows]
    b = Broker(raw5=bars, raw1d=daily, cal=cal)
    plain = b.call

    def call(method, url, *a, **kw):
        path = url.split("?")[0]
        if path.endswith("/v2/clock"):
            bell, close = at(9, 30), at(13, 0)
            return {"is_open": bell <= b.now < close, "next_open": (bell if b.now < bell else at(9, 30, NEXT)).isoformat(),
                    "next_close": (close if b.now < close else at(16, 0, NEXT)).isoformat()}
        got = plain(method, url, *a, **kw)
        return {**got, "regt_buying_power": "52000"} if path.endswith("/v2/account") else got
    b.call = A.call = call
    return b


def run(b, module, report, env):
    """One tick of a bot in its own environment -> (its report, what it printed)."""
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    m, said = importlib.reload(importlib.import_module(module)), io.StringIO()
    m.now_utc = lambda: b.now
    if hasattr(m, "T"):
        m.T.now_utc = m.now_utc
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        m.main()
    for k, v in old.items():
        if v is None:
            os.environ.pop(k)
        else:
            os.environ[k] = v
    with open(report) as fh:
        return json.load(fh), said.getvalue()


def main(step):
    os.chdir(tempfile.mkdtemp())
    b, errors, began = market(), [], time.perf_counter()
    time.sleep, time.time, common.now_utc = (lambda s: None), (lambda: b.now.timestamp()), (lambda: b.now)
    b.now = at(11, 0, BEFORE)
    for s in SMALL[:10]:
        b.orders.append(b._new({"symbol": s, "side": "buy", "type": "market", "qty": "5", "client_order_id": f"ss-{s}-1"}))
        b.fill(b.orders[-1], b.price(s))
    ranking = [s for s in SMALL if s != "NAC"] + ["NAC"]
    common.write_json("small_caps.json", {"as_of_day": DAY.isoformat(), "rows": [{"sym": s} for s in ranking],
                                          "market": {"lists": {"day": SMALL[10:20]}, "usual_open": {s: 3000 for s in SMALL[5:30]}}})
    common.write_json("picks.json", {"periods": {"day": {"top": [{"sym": s} for s in BIG]}}})
    rounds = [at(8, 5), at(8, 10), at(9, 25)] + [at(9, 31) + timedelta(minutes=k) for k in range(0, 204, step)] + [at(12, 56), at(13, 2)]
    for before, now in zip([None] + rounds, rounds):
        if before and before < at(9, 30) <= now:
            b.now = at(9, 30)
            b.fill_open(DAY)
        b.now = now
        for o in b.orders:                                                  # resting stops
            if o["status"] == "new" and o["type"] == "stop" and o["symbol"] in b.pos and b.price(o["symbol"]) <= float(o["stop_price"]):
                b.fill(o, float(o["stop_price"]))
        for name, module, report, env in BOTS:
            out, said = run(b, module, report, env)
            clock = f"{now.astimezone(S.ET):%H:%M} {name:9s}"
            for a in out.get("actions") or []:
                if a["kind"] != "info":
                    print(f"{clock} {a['kind']:7s} {a['msg'][:150]}")
            if out.get("status") == "error" or any(a["kind"] == "error" for a in out.get("actions") or []):
                errors.append(f"{clock} {out.get('error') or 'rejected order'}\n{said[-600:]}")
    print("positions at the end:", {s: p["qty"] for s, p in b.pos.items()})
    print(f"{len(errors)} errors, {time.perf_counter() - began:.0f} s", *errors[:5], sep="\n")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 16))
