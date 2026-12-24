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
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
from helpers import ROOT, daily_rows, intraday_rows, sessions  # noqa: E402

sys.path.insert(0, ROOT)
import alpaca_api as A  # noqa: E402
import backtest as BT  # noqa: E402
import strategy as S  # noqa: E402
from render import render_html  # noqa: E402

REUSE = "--reuse" in sys.argv
args = [a for a in sys.argv[1:] if a != "--reuse"]
out = args[0] if args else "/tmp/dashboard_preview.html"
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
    bt = BT.run(["bbmr", "gapgo", "st", "v3", "ema"])
    bt["swing"] = BT.run_swing("core")
    bt["picks"] = BT.run_picks()
    json.dump(bt, open(CACHE, "w"), default=str)
stocks = []
for i, s in enumerate(f"TST{c}" for c in "ABCDEFGHIJ"):
    rows = daily_rows(s, CAL[-260:], seed=i)
    intra = intraday_rows(s, 7, seed=i, start=END - timedelta(days=6))
    closes = [r["c"] for r in rows]
    stocks.append({"sym": s, "name": f"{s} Test Corporation (FAKE DATA) Class A Common Stock", "price": closes[-1], "prev": closes[-2],
                   "chg": (closes[-1] / closes[-2] - 1) * 100, "lo": min(r["l"] for r in rows),
                   "hi": max(r["h"] for r in rows), "vol": 1_000_000 * (10 - i), "asof": rows[-1]["t"],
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
                 "calibration": {"n": 225, "atm_mult": 0.80, "skew_a": 0.25, "err": 0.081, "half_spread": 0.006},
                 "examples": {k: {"legs": O.open_legs(sp, 100.0, sp.dte / 365, 0.18),
                                  "net": O.value(O.open_legs(sp, 100.0, sp.dte / 365, 0.18), 100.0, sp.dte / 365, 0.18),
                                  "shares": bool(sp.shares), "dte": sp.dte, "manage": sp.manage, "sizing": sp.sizing,
                                  "risk_pct": sp.risk_pct, "filter": sp.extra.get("filter"), "base": k.split("+")[0]}
                              for k, sp in O.SPECS.items()}}
_csp = {"legs": [{"symbol": "SPY270122P00726000", "side": "sell", "kind": "put", "k": 726.0, "exp": "2027-01-22",
                  "iv": 0.141, "delta": -0.43, "mid": 10.1}], "qty": 1, "open": -10.52, "value": -10.09, "exp": "2027-01-22",
        "dte": 31, "upl": 43.0, "t0": "2026-12-22T18:19:08Z"}
_bps = {"legs": [{"symbol": "SPY261231P00715000", "side": "sell", "kind": "put", "k": 715.0, "exp": "2026-12-31", "iv": 0.15,
                  "delta": -0.2, "mid": 1.9}, {"symbol": "SPY261231P00700000", "side": "buy", "kind": "put", "k": 700.0,
                  "exp": "2026-12-31", "iv": 0.17, "delta": -0.06, "mid": 0.6}],
        "qty": 6, "open": -1.35, "value": -1.2, "exp": "2026-12-31", "dte": 8, "upl": 90.0, "t0": "2026-12-23T15:10:00Z"}
opt_bot = {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "enabled": True, "spot": 728.2, "status": "trading day",
           "strategy": "csp_atm_30+trend,bps_20d_7+trend",
           "gate": {"day": END.isoformat(), "trend": True, "vix": False, "spy": 728.2, "sma200": 690.4, "vix_now": 14.2, "vix_median": 16.1},
           "books": [{"key": "csp_atm_30+trend", "name": O.SPECS["csp_atm_30+trend"].name, "alloc": 0.75, "filter": "trend",
                      "filter_ok": True, "stats": {"trades": 0}},
                     {"key": "bps_20d_7+trend", "name": O.SPECS["bps_20d_7+trend"].name, "alloc": 0.25, "filter": "trend",
                      "filter_ok": True, "position": _bps, "stats": {"trades": 2, "wins": 2, "win_rate": 1.0, "net_pnl": 410.0}},
                     {"key": "csp_atm_30", "name": O.SPECS["csp_atm_30"].name, "alloc": 0.0, "retired": True, "position": _csp,
                      "stats": {"trades": 0}}],
           "stats": {"trades": 2, "wins": 2, "net_pnl": 410.0, "win_rate": 1.0},
           "actions": [{"kind": "entry", "msg": "bps_20d_7+trend: SELL put 715 / BUY put 700 exp 2026-12-31 ×6 (TEST)"}]}
_t0 = int(datetime.now(timezone.utc).timestamp()) - 59 * 300
bot = {"as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "enabled": True, "strategy": "BB-MR + EMA (TEST)",
       "method": "bbmr,ema", "alloc": 0.1, "status": "active", "params": {}, "methods": [],
       "account": {"equity": 100061.05, "last_equity": 100015.35, "cash": 101054.55, "day_pl": 45.70, "day_pl_pct": 0.0457,
                   "breakdown": {"intraday_realized": 5.75, "intraday_open": -1.03, "options_open": 41.0, "other_open": 0.0,
                                 "rest": -0.02}},
       "positions": [{"sym": "AMZN", "qty": -1, "entry": 271.06, "price": 271.93, "upl": -0.87, "upl_pct": -0.32, "managed": True,
                      "owner": "intraday", "method": "bbmr", "side": "short"},
                     {"sym": "SPY270122P00726000", "qty": -1, "entry": 10.52, "price": 10.11, "upl": 41.0, "upl_pct": 3.9,
                      "managed": False, "owner": "options", "side": "short"}],
       "trades": [], "stats": {"trades": 5, "wins": 3, "win_rate": 0.6, "profit_factor": 2.31, "net_pnl": 5.75, "avg_r": 0.2},
       "history": {"1D": {"t": [_t0 + 300 * i for i in range(59)], "e": [100015.35 + (66.65 if i > 47 else 2 * (i % 3)) for i in range(59)]},
                   "3M": {"t": [], "e": []}}, "scanner": [], "activity": [], "actions": []}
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
_now = datetime.now(timezone.utc)
bot.update(next_open=(_now + timedelta(hours=12, minutes=43)).isoformat(), next_close=(_now + timedelta(hours=16)).isoformat())      # the longest texts
payload = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "feed": "IEX", "options_bot": opt_bot, "bot": bot,
           "crypto_bot": crypto, "training": json.load(open(os.path.join(ROOT, "data", "trained.json"))), **{k: json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", k + ".json"))) for k in ("bt_small", "bt_crypto")},
           "small_caps": small, "small_market": small_market,
           "curves": {"crypto": crypto.pop("curve"), "small": [[(datetime.now(timezone.utc) - timedelta(minutes=5 * (40 - i))).isoformat(timespec="seconds"), round(0.2 * i - (i % 7) + (0 if i else 0), 2)] for i in range(41)]},
           "small_swing": {"as_of": bot["as_of"], "status": "in cash", "mode": "multi-day", "alloc": 0.1,
                         "rules": {"top": 10, "keep": 30, "stop": 0.15, "weak": 0.5}, "trend": {"on": False, "spy": 731.55, "ma200": 736.16},
                         "universe": [r["sym"] for r in small["rows"][:10]], "stats": {"trades": 0}, "positions": [], "trades": [],
                         "methods": [{"key": "swing", "stats": {"trades": 0}}]},
           "small_intraday": {"as_of": bot["as_of"], "status": "active", "alloc": 0.05,
                              "methods": [{"key": "ldm", "window": "15:30–15:30 ET"}, {"key": "orb", "window": "10:00–12:00 ET"}],
                              "scanner": [{"sym": r["sym"], "price": r["price"], "day_pct": 1.2, "note": "orb: inside the opening range", "action": ""} for r in small["rows"][1:10]],
                              "positions": [{"sym": small["rows"][0]["sym"], "managed": True, "method": "orb", "side": "long", "qty": 3, "entry": 140.0, "price": 142.0, "stop": 137.0, "upl": 6.0}],
                              "trades": [{"sym": "ZAB", "method": "drive", "side": "short", "entry": 50.0, "exit": 49.0, "pnl": 10.0, "reason": "eod", "t0": bot["as_of"], "t1": bot["as_of"]}]},
           "source": "LOCAL PREVIEW · FAKE DATA", "stocks": stocks, "backtest": bt, "lists": lists, "picks": picks,
           "fundamentals": fund, "fundamentals_enabled": True}
_g = random.Random(4)
_days = [(date(2026, 12, 24) + timedelta(days=i)).isoformat() for i in range(40) if (date(2026, 12, 24) + timedelta(days=i)).weekday() < 5][:26]


def _line(drift):
    out = [0.0]
    for _ in _days[1:]:
        out.append(round(out[-1] + _g.gauss(drift, 0.011), 5))
    return out


_a, _b = _line(0.002), _line(0.001)
_cost = {"measured": 4.4, "assumed": 30, "n": 57, "enough": True}
payload["compare"] = {"as_of": payload["updated"], "start": _days[0], "bots": {                       # its three states: running, just started, paused
    "small": {"capital": 10085.0, "days": 25, "live": _a[-1], "test": _b[-1], "free": _b[-1] + .004, "normal": [-.1234, .1511], "gap_error": .04, "cost": _cost, "line": {"d": _days, "live": _a, "test": _b}},
    "daily": {"capital": 70595.0, "days": 0, "live": 0.0, "test": 0.0, "free": 0.0, "normal": None, "cost": {"measured": .2, "assumed": 3, "n": 4, "enough": False}, "line": {"d": _days[:1], "live": [0.0], "test": [0.0]}},
    "crypto": {"capital": 2017.0, "days": 1, "live": 0.0, "test": .0021, "free": .0021, "normal": [-.0711, .0742], "cost": {"assumed": 38.2, "n": 0, "enough": False}, "line": {"d": _days[:2], "live": [0.0, 0.0], "test": [0.0, .0021]}},
    "trending_5min": {"cost": {"measured": 1.3, "assumed": 3, "n": 46, "enough": True}}}}
with open(out, "w", encoding="utf-8") as fh:
    fh.write(render_html(payload))
print("wrote", out, f"({os.path.getsize(out)//1024} KB)")
