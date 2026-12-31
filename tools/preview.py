"""Build a local preview of the dashboard from synthetic data (no network, no keys) for UI work.

  python -I tools/preview.py [out.html] [--reuse]   # default: /tmp/dashboard_preview.html; --reuse skips the slow fake
                                                    # backtests and takes them from the last run (page work only)
Market tab + both backtest sections are filled with clearly fake data ("TEST" symbols). Bot panels show their
"not run yet" state. Open the file in a browser, or screenshot it with Playwright.
"""
import json
import os
import random
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
from helpers import ROOT, daily_rows, intraday_rows, sessions  # noqa: E402

sys.path.insert(0, ROOT)
import alpaca_api as A  # noqa: E402
import backtest as BT  # noqa: E402
import strategy as S  # noqa: E402
import numpy as np  # noqa: E402
import tracked_qqq as Q  # noqa: E402
from render import render_html  # noqa: E402

REUSE = "--reuse" in sys.argv
args = [a for a in sys.argv[1:] if a != "--reuse"]
out = os.path.abspath(args[0]) if args else "/tmp/dashboard_preview.html"
CACHE = out + ".bt.json"
END = date(2026, 12, 18)
CAL = sessions(END - timedelta(days=720), END)


def fake_bars(symbols, timeframe, start, end=None, feed="iex", adjustment="split"):
    if timeframe == "1Day":
        symbols = list(symbols)
        return {s: daily_rows(s, CAL, seed=i, drift=0.0004 * ((i % 5) - 2)) for i, s in enumerate(symbols)}
    first = END - timedelta(days=365)
    return {s: intraday_rows(s, 366, seed=i, drift=0.00006, start=first) for i, s in enumerate(symbols)}


A.bars = fake_bars
REUSE = REUSE and os.path.exists(CACHE)
if REUSE:
    bt = json.load(open(CACHE))
else:
    bt = {"trending_5min": BT.run(["bbmr", "gapgo", "st", "v3", "ema"]), "daily": BT.run_swing("core"), "picks": BT.run_picks()}
    json.dump(bt, open(CACHE, "w"), default=str)
stocks = []
for i, s in enumerate(f"TST{c}" for c in "ABCDEFGHIJ"):
    rows = daily_rows(s, CAL[-260:], seed=i)
    intra = intraday_rows(s, 7, seed=i, start=END - timedelta(days=6))
    closes = [r["c"] for r in rows]
    stocks.append({"sym": s, "name": f"{s} Test Corporation (FAKE DATA) Class A Common Stock", "price": closes[-1], "prev": closes[-2],
                   "chg": (closes[-1] / closes[-2] - 1) * 100, "lo": min(r["l"] for r in rows),
                   "hi": max(r["h"] for r in rows), "vol": 1_000_000 * (10 - i),
                   "daily": {"d": [r["t"][:10] for r in rows], "c": closes, "h": [r["h"] for r in rows],
                             "l": [r["l"] for r in rows], "v": [r["v"] for r in rows]},
                   "intra": {"t": [int(datetime.fromisoformat(r["t"].replace("Z", "+00:00")).timestamp()) for r in intra],
                             "c": [r["c"] for r in intra], "v": [r["v"] for r in intra]}})
syms = [s["sym"] for s in stocks]
weights = {"day": {"r5": 1.0, "relvol": 0.75}, "swing": {"r21": 1.0, "trend": 0.75}, "position": {"r126x": 1.0, "lowvol": 0.5}}
picks = {"as_of": "preview", "session": END.isoformat(), "universe": syms * 4, "feature_label": {"r5": "5-day momentum",
         "relvol": "volume surge", "r21": "1-month momentum", "trend": "trend (50/200-day)", "r126x": "6-month momentum",
         "lowvol": "low volatility"}, "periods": {}}
for k, (p, w) in enumerate(weights.items()):
    order = syms[k:] + syms[:k]
    picks["periods"][p] = {"label": p.title(), "weights": w, "top": [
        {"sym": s, "rank": i + 1, "score": round(1.5 - i * 0.3, 2), "price": 100, "parts": {f: round(1.2 - i * 0.4 + j, 2) for j, f in enumerate(w)}}
        for i, s in enumerate(order)]}
lists = {"active": syms, **{p: [r["sym"] for r in v["top"]] for p, v in picks["periods"].items()}}
fund = {s: {"name": f"{s} Test Corp", "industry": "Technology", "country": "US", "market_cap": 2.1e12 / (i + 1), "pe": 28.4 + i,
            "fwd_pe": 24.1, "ps": 7.2, "pb": 40.1, "eps": 6.1, "eps_growth": 11.2 - i * 3, "rev_growth": 6.5, "gross_margin": 45.9,
            "net_margin": 24.3, "roe": 150.8, "de": 1.8, "div_yield": 0.5, "beta": 1.2, "etf": False, "as_of_day": END.isoformat(),
            "analysts": {"period": "2026-12-01", "strong_buy": 12, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0}}
        for i, s in enumerate(syms[:6])}
fund[syms[6]] = {"etf": True, "as_of_day": END.isoformat()}
# options tab: model backtest on a synthetic SPY/VIX path, fake "real" replays, fake books
import options as O  # noqa: E402
from datetime import date as _d  # noqa: E402
_days, _x = [], _d(2018, 11, 1)
while _x <= END:
    if _x.weekday() < 5:
        _days.append(_x)
    _x += timedelta(days=1)
_spy = {d: 280 * (1.0003 ** i) * (1 + 0.04 * ((i % 90) - 45) / 45) for i, d in enumerate(_days)}
_vix = {d: 13 + (i % 40) / 4 for i, d in enumerate(_days)}
_spans = {k: tuple(_d.fromisoformat(x) for x in v) for k, v in O.SPLIT.items()}
_real = (_d(2024, 2, 1), _days[-1])
_rows, _curves = [], {}
for _n, (k, sp) in enumerate(O.SPECS.items()):
    r = {"method": k, "name": sp.name, **{lab: BT.slim(S.metrics(O.simulate(sp, _days, _spy, _vix, span))) for lab, span in _spans.items()}}
    r["robust_rank"], r["robust_is"] = _n + 1, round(1.2 - _n * 0.05, 2)
    if _n < 8 or k in ("csp_atm_30+trend", "bps_20d_7+trend"):
        res = O.simulate(sp, _days, _spy, _vix, _real)
        r["real"] = {**BT.slim(S.metrics(res)), "cycles": [{"t0": t["t0"], "t1": t["t1"], "pnl": t["pnl"], "reason": t["reason"],
                                                            "ret": t["pnl"] / 100_000} for t in res["trades"]]}
        _curves[k] = BT._weekly(res["curve"])
    else:
        r["real"] = None
    _rows.append(r)
_h = O.spy_hold(_days, _spy, _real)
_curves["spy"] = BT._weekly(_h["curve"])
bt["options"] = {"live": ["csp_atm_30+trend", "bps_20d_7+trend"], "rows": _rows, "curves": _curves,
                 "spy": {lab: BT.slim(S.metrics(O.spy_hold(_days, _spy, sp))) for lab, sp in _spans.items()},
                 "spy_real": BT.slim(S.metrics(_h)),
                 "real_span": [str(x) for x in _real], "split": O.SPLIT, "window": [str(_days[0]), str(_days[-1])],
                 "calibration": {"n": 225, "atm_mult": 0.80, "skew_a": 0.25, "err": 0.081, "half_spread": 0.006},
                 "examples": {k: {"legs": O.open_legs(sp, 100.0, sp.dte / 365, 0.18),
                                  "net": O.value(O.open_legs(sp, 100.0, sp.dte / 365, 0.18), 100.0, sp.dte / 365, 0.18),
                                  "shares": bool(sp.shares), "dte": sp.dte, "manage": sp.manage, "sizing": sp.sizing,
                                  "risk_pct": sp.risk_pct, "filter": sp.extra.get("filter"), "base": k.split("+")[0]}
                              for k, sp in O.SPECS.items()}}
import small_caps as SC  # noqa: E402
from test_small_caps import _fake  # noqa: E402
_saved = []
_fake(_saved)
try:
    small = SC.run()
finally:
    for _m, _n, _f in _saved:
        setattr(_m, _n, _f)
_m = small["market"]
_ss = list(dict.fromkeys(s for v in _m["lists"].values() for s in v))
_short = {_m["lists"]["newest"][0]: 6}
small_market = {"years": 3, "lists": _m["lists"], "picks": {**{k: _m[k] for k in ("session", "periods", "feature_label")}, "universe": []},
                "stocks": []}
for _i, _s in enumerate(_ss):
    _b = stocks[_i % len(stocks)]
    _n = _short.get(_s, 260)
    small_market["stocks"].append({**_b, "sym": _s, "name": f"{_s} Young Company (FAKE DATA) Ordinary Shares", "daily": {k: v[-_n:] for k, v in _b["daily"].items()}})
import test_crypto as TC  # noqa: E402
with TC.desk(**{k: v for k, v in TC.X.RULE.items() if k != "gate"}, gate="none") as _d:          # the real bot code on fake coins
    for _s in TC.PAIRS:
        _d.path(_s, -0.004)
    TC._to(_d, 1, AAA=1.3, CCC=1.25)
    TC.tick(_d)
    TC._to(_d, 2)
    crypto, _ = TC.tick(_d)
crypto["filter"] = {"days": 100, "btc": 87250.0, "average": 98400.0, "on": False}
import common  # noqa: E402
NOW = datetime.now(timezone.utc).replace(microsecond=0)
ago = lambda **kw: (NOW - timedelta(**kw)).isoformat()


def report(name, alloc, status, positions=(), trades=(), actions=(), live=True, **details):
    """A bot's report through the frame every live bot uses (common.run_bot)."""
    act = common.Actions()

    def tick(out, now):
        out.update(details)
        for kind, msg in actions:
            act(kind, msg)
        return list(positions), list(trades), [], status
    return common.run_bot(name, alloc, tick, act, live=live)


pos, trip = common.position, common.trip
put = lambda sym, side, kind, k, **kw: {"symbol": sym, "side": side, "kind": kind, "k": k, "exp": f"20{sym[3:5]}-{sym[5:7]}-{sym[7:9]}", **kw}
_names = [r["sym"] for r in small["rows"]]
_held = [pos(s, "swing", "long", 5 + i, 40.0 + i, ago(days=2, hours=i), 40.0 + i + (i % 4 - 1) * 1.7, (5 + i) * (i % 4 - 1) * 1.7, (40.0 + i) * .85) for i, s in enumerate(_names[:10])]
_down = {"on": False, "spy": 731.55, "ma200": 736.16}
os.chdir(tempfile.mkdtemp())
bots = {
    "trending_5min": report("trending_5min", 0.10, "active", trades=[trip("AMZN", "bbmr", "short", 1, 271.06, 270.2, ago(hours=30), ago(hours=29), "target", r=1.4), trip("NVDA", "orb", "long", 3, 188.0, 187.1, ago(hours=31), ago(hours=30), "stop", r=-1.0)],
                            live=False, methods=[{"key": k, "name": k.upper(), "tf": 15, "window": "10:00–15:30"} for k in ("bbmr", "gapgo", "st", "v3", "ema")], universe=syms, source="Day-trade picks (top 10, previous close)"),
    "small_5min": report("small_5min", 0.05, "active", [pos(_names[12], "orb", "long", 3, 140.0, ago(minutes=50), 142.0, 6.0, 137.0, target=149.0)], [trip("ZAB", "drive", "short", 10, 50.0, 49.0, ago(hours=26), ago(hours=25), "eod", r=.6)],
                         [("entry", f"ORB: BUY 3 {_names[12]} (market) ~140.00 (stop 137.00, target 149.00, risk $9)")], methods=[{"key": "v3", "name": "VWAP pullback", "tf": 5, "window": "10:00–15:00"}, {"key": "orb", "name": "Opening range", "tf": 5, "window": "10:00–12:00"}],
                         universe=_names[11:21], source="Newer companies with the busiest first 5 minutes today, against their own usual",
                         scanner=[{"sym": s, "price": 20.0 + i, "day_pct": 1.2 - i / 3, "signal": i == 1, "note": "orb: inside the opening range · v3: price below VWAP", "action": "orb: BUY 3 (market) · stop 137.00 · target 149.00" if i == 1 else ""} for i, s in enumerate(_names[11:21])]),
    "small": report("small", 0.10, "active", _held, [trip("ZAC", "swing", "long", 9, 30.0, 25.5, ago(days=9), ago(days=3), "stop", r=-1.0), trip("ZAD", "swing", "long", 4, 30.0, 39.1, ago(days=15), ago(days=2), "left_top_30", r=2.02)], [("protect", "SELL 5 (stop at 34.00)")],
                    rules={"top": 10, "keep": 30, "stop": 0.15, "weak": 0.5}, universe=_names[:10]),
    "daily": report("daily", 0.70, "active", [pos("SPY", "core", "long", 68, 737.15, ago(days=1), 739.6, 166.6)], schedule={"buy_open": "2026-12-24", "sell_open": "2027-01-07"}),
    "options": report("options", 0.25, "active", [
        pos("SPY 715/700 puts", "bps_20d_7+trend", "short", 6, 1.35, ago(days=1), 1.2, 90.0, exp="2026-12-31", dte=8, legs=[put("SPY261231P00715000", "sell", "put", 715.0, iv=0.15, delta=-0.2, mid=1.9), put("SPY261231P00700000", "buy", "put", 700.0, iv=0.17, delta=-0.06, mid=0.6)]),
        pos("SPY 726 put", "csp_atm_30", "short", 1, 10.52, ago(days=2), 10.09, 43.0, exp="2027-01-22", dte=31, legs=[put("SPY270122P00726000", "sell", "put", 726.0, iv=0.141, delta=-0.43, mid=10.1)])],
        [trip("SPY 700/685 puts", "bps_20d_7+trend", "short", 5, 1.3, 0.48, ago(days=9), ago(days=3), "expiry_day", pnl=410.0, legs=[{"symbol": "SPY261218P00700000", "side": "sell"}, {"symbol": "SPY261218P00685000", "side": "buy"}])],
        [("entry", "bps_20d_7+trend: SELL put 715 / BUY put 700 exp 2026-12-31 ×6 (TEST)")], spot=728.2, gate={"day": END.isoformat(), "trend": True, "vix": False, "spy": 728.2, "sma200": 690.4, "vix_now": 14.2, "vix_median": 16.1},
        books=[{"key": k, "name": O.SPECS[k].name, "alloc": w, "dte": O.SPECS[k].dte, "managed": O.SPECS[k].manage, "filter": O.SPECS[k].extra.get("filter"), "retired": not w, "filter_ok": True, "stats": {"trades": 1 if w else 0}} for k, w in (("bps_20d_7+trend", .25), ("csp_atm_30", 0.0))]),
    "crypto": crypto}
_open = NOW + timedelta(hours=12, minutes=43)                                                    # closed market: the longest texts
_marks, _g = [int(NOW.timestamp()) - 300 * (58 - i) for i in range(59)], random.Random(4)
account = {"as_of": NOW.isoformat(), "equity": 100061.05, "last_equity": 100015.35, "cash": 44054.55, "day_pl": 45.70, "day_pct": 0.0457,
           "today": {"trending_5min": 0.0, "small_5min": 6.0, "small": -12.4, "daily": 11.1, "options": 41.0, "crypto": 0.0, "other": 0.0, "rest": -0.0},
           "history": {"1D": {"t": _marks, "e": [100015.35 + (45.7 if i == 58 else 66.65 if i > 47 else 2 * (i % 3)) for i in range(59)]},
                       "3M": {"t": [int(NOW.timestamp()) - 86400 * (60 - i) for i in range(61)], "e": [round(100000 + 40 * _g.gauss(0, 1) + 3 * i, 2) for i in range(61)]}},
           "clock": {"is_open": False, "next_open": _open.isoformat(), "next_close": (_open + timedelta(hours=6, minutes=30)).isoformat()}, "trend": _down,
           "positions": [{"sym": (l["symbol"] if l else p["sym"].replace("/", "")), "bot": b, "side": p["side"], "qty": p["qty"], "entry": p["entry"], "price": p["price"], "value": (p["price"] or 0) * p["qty"], "upl": p["upl"]}
                         for b, r in bots.items() for p in r["positions"] for l in p.get("legs") or [None]]}


def wander(points, last, scale):
    """A gain curve that ends at the report's own total."""
    y = [0.0]
    for _ in range(points - 1):
        y.append(y[-1] + _g.gauss(0, scale))
    return [[(NOW - timedelta(minutes=30 * (points - 1 - i))).isoformat(), round(v + (last - y[-1]) * i / (points - 1), 2)] for i, v in enumerate(y)]


payload = {"code": "preview", "updated": NOW.isoformat(), "feed": "IEX", "source": "LOCAL PREVIEW · FAKE DATA", "account": account, "bots": bots,
           "curves": {b: wander(41, r["stats"]["net_pnl"] + sum(p["upl"] or 0 for p in r["positions"]), 4) for b, r in bots.items()},
           "market": {"trend": {"stocks": stocks, "lists": lists, "picks": picks}, "small": small_market}, "small_caps": small, "fundamentals": fund, "fundamentals_enabled": True,
           "tests": {**bt, **{k: json.load(open(os.path.join(ROOT, "data", f"bt_{k}.json"))) for k in ("small", "crypto")}}, "training": json.load(open(os.path.join(ROOT, "data", "trained.json")))}
_days = [(date(2026, 12, 24) + timedelta(days=i)).isoformat() for i in range(40) if (date(2026, 12, 24) + timedelta(days=i)).weekday() < 5][:26]


def _line(drift):
    out = [0.0]
    for _ in _days[1:]:
        out.append(round(out[-1] + _g.gauss(drift, 0.011), 5))
    return out


_a, _b = _line(0.002), _line(0.001)
_t = [round(x + _g.gauss(0, .003) * i ** .5, 5) for i, x in enumerate(_b)]
_cost = {"measured": 4.4, "assumed": 30, "n": 57, "enough": True}
payload["compare"] = {"as_of": payload["updated"], "start": _days[0], "bots": {                       # its three states: running, just started, paused
    "small": {"capital": 10085.0, "days": 25, "live": _a[-1], "test": _b[-1], "free": _b[-1] + .004, "normal": [-.1234, .1511], "gap_error": .04, "cost": _cost, "line": {"d": _days, "live": _a, "test": _b},
              "tracked": {"until": "2027-06-30", "days": 25, "d": _days, "line": _t, "now": _b, "gap_error": .015, "only": _names[10:12], "instead": _names[3:5], "rated": _days[-1],
                          "out": [[_names[3], 4, 31.2, True], [_names[4], 5, 28.7, True], [_names[8], 9, 35.0, False], [_names[15], 16, 22.4, False]]}},
    "daily": {"capital": 70595.0, "days": 0, "live": 0.0, "test": 0.0, "free": 0.0, "normal": None, "cost": {"measured": .2, "assumed": 3, "n": 4, "enough": False}, "line": {"d": _days[:1], "live": [0.0], "test": [0.0]}},
    "crypto": {"capital": 2017.0, "days": 1, "live": 0.0, "test": .0021, "free": .0021, "normal": [-.0711, .0742], "cost": {"assumed": 38.2, "n": 0, "enough": False}, "line": {"d": _days[:2], "live": [0.0, 0.0], "test": [0.0, .0021]}},
    "trending_5min": {"cost": {"measured": 1.3, "assumed": 3, "n": 46, "enough": True}}}}
Q.now_utc = lambda: NOW                                                                                # the QQQ rule that is only followed, on made-up prices
_cal = [(d, 78) for d in sessions(date(2026, 10, 19), date(2027, 2, 3))]
_bars = {}
for r in intraday_rows("QQQ", 120, seed=5, start=_cal[0][0], vol=.0006):
    _bars.setdefault(r["t"][:10], []).append({**r, **{k: r[k] * 7.2 for k in "ohlc"}})
_x = Q.calculate(_cal, np.stack([Q.slots(d, _bars[d.isoformat()], n) for d, n in _cal])[:, None])
payload["qqq_rule"] = Q.page([{**r, "orders": [[*o, round(_g.gauss(.4, .3), 2)] for o in r["orders"]]} for d, r in Q.record(_cal, *_x).items() if d > Q.START], Q.drawing(_cal, *_x[:2]))
with open(out, "w", encoding="utf-8") as fh:
    fh.write(render_html(payload))
print("wrote", out, f"({os.path.getsize(out)//1024} KB)")
