"""Real days for the 5-minute part of the explanation page: runs the live methods (strategy.py, live settings) over the last 60 sessions and keeps, per
method, one day that won and one that lost, with every indicator and every condition the engine saw on each bar.
  python guide/examples.py prices.json out.json      prices: {"m5": {symbol: Yahoo chart}, "d1": {symbol: Yahoo chart}, "small": the same two}
The page only plays these numbers back, so what it shows is what the bots' own code decided."""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import picks as P
import strategy as S
import swing as W

up = lambda b: S.LUNCH[0] < b["end"].time() <= S.LUNCH[1]


def rows(chart):
    """A Yahoo chart as Alpaca rows."""
    q = chart["indicators"]["quote"][0]
    return [{"t": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": o, "h": h, "l": lo, "c": c, "v": v or 0}
            for t, o, h, lo, c, v in zip(chart["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"]) if None not in (o, h, lo, c)]


def conditions(m, b, sb, side):
    """[(name, what is needed, value, decimals, unit, met)] of the method's entry rule for one side; together they equal Method.check."""
    L, c, p, out = side == "long", m.cfg, m.p, []
    add = lambda name, need, v, ok, d=2, unit="": out.append((name, need, v, d, unit, bool(ok)))
    word = lambda a, z: a if L else z
    t = b["end"].time()
    hm = lambda x: f"{x.hour % 12 or 12}:{x.minute:02d}"
    if m.key == "gapgo":
        gap = (b["o"] / b["prev_close"] - 1) * 100 if b["prev_close"] and b.get("first") else None
        add("Gap at the open", word("at least +2%", "at most −2%"), gap, gap is not None and (gap >= 2 if L else gap <= -2), 1, "%")
        add("Opening volume", "1.5 × the usual or more", b.get("f5_rvol") if b.get("first") else None, b.get("first") and (b["f5_rvol"] or 0) >= c["rvol"], 1, "×")
        add("First candle", word("closes above its open", "closes below its open"), (b["c"] / b["o"] - 1) * 100, b["c"] > b["o"] if L else b["c"] < b["o"], 2, "%")
    if m.key == "bbmr":
        add("Closing price", word("below the lower band", "above the upper band"), b["c"], b["bbl"] is not None and (b["c"] < b["bbl"] if L else b["c"] > b["bbu"]))
        add("RSI", word("under 30", "over 70"), b["rsi"], b["rsi"] is not None and (b["rsi"] < c["rsi_lo"] if L else b["rsi"] > c["rsi_hi"]), 0)
        add("Daily trend", word("not down", "not up"), {True: "up", False: "down", None: "—"}[b["dtrend"]], b["dtrend"] is not (not L))
    if m.key == "st":
        add("Supertrend line", word("turns up", "turns down"), "up" if b["st_dir"] > 0 else "down", (b["st_dir"], b["st_dir_prev"]) == ((1, -1) if L else (-1, 1)))
    if m.key == "ema":
        add("9-bar minus 21-bar average", word("turns positive", "turns negative"), b["ema_x"], b["ema_x_prev"] is not None and (b["ema_x"] > 0 >= b["ema_x_prev"] if L else b["ema_x"] < 0 <= b["ema_x_prev"]))
    if m.key in ("v3", "orb"):
        add("SPY", "above its VWAP", (sb["c"] / sb["vwap"] - 1) * 100 if sb else None, sb is None or sb["c"] > sb["vwap"], 2, "%")
    if m.key in ("st", "ema", "v3", "orb"):
        add("Price against VWAP", word("above", "below"), (b["c"] / b["vwap"] - 1) * 100, b["c"] > b["vwap"] if L else b["c"] < b["vwap"], 2, "%")
    if m.key == "v3":
        add("9-bar average", "above the 21-bar one", b["ema9"] - b["ema21"], b["ema9"] > b["ema21"])
        near = max(b["ema21"], b["vwap"]) + 0.25 * (b["atr"] or 0)
        add("Dip", "low touches the 21-bar average or VWAP", b["l"], b["l"] <= near)
        add("Candle", "closes higher, above the 9-bar average", (b["c"] / b["o"] - 1) * 100, b["c"] > b["ema9"] and b["c"] > b["o"], 2, "%")
        add("RSI", "45 to 70", b["rsi"], b["rsi"] is not None and c["rsi_lo"] <= b["rsi"] <= c["rsi_hi"], 0)
        add("Volume", "at least the 20-bar average", b["v"] / b["vsma"] if b["vsma"] else None, b["vsma"] and b["v"] >= c["vol_mult"] * b["vsma"], 1, "×")
    if m.key == "orb":
        hi, lo = b["orh"].get(30), b["orl"].get(30)
        rng = (hi - lo) / b["c"] * 100 if hi else None
        add("Opening range", "0.3% to 3% wide", rng, rng is not None and 0.3 <= rng <= 3, 1, "%")
        add("Closing price", "first close above the range", b["c"], hi is not None and b["c"] > hi and (b["prev_c"] or 0) <= hi)
        add("Volume", "at least 1.2 × the 20-bar average", b["v"] / b["vsma"] if b["vsma"] else None, b["vsma"] and b["v"] >= c["vol_mult"] * b["vsma"], 1, "×")
    if c["daily_trend"]:
        add("Daily trend", word("not down", "not up"), {True: "up", False: "down", None: "—"}[b["dtrend"]], b["dtrend"] is not (not L))
    if c["rel_strength"]:
        rs = (b["day_ret"] - sb["day_ret"]) * 100 if sb and b["day_ret"] is not None and sb.get("day_ret") is not None else None
        add("Today against SPY", word("stronger", "weaker"), rs, rs is None or (rs > 0 if L else rs < 0), 2, "%")
    add("Time", f"{hm(p.entry_start)} to {hm(m.window_end())}" + (", not at lunch" if c["skip_lunch"] else "") if p.entry_start != m.window_end() else f"only {hm(p.entry_start)}", hm(t), p.entry_start <= t <= m.window_end() and not (c["skip_lunch"] and up(b)))
    a = b["atr"] / b["c"] * 100 if b["atr"] else None
    add("Usual bar size (ATR)", "0.08% to 1.5% of the price", a, a is not None and 0.0008 <= a / 100 <= c["max_atr"], 2, "%")
    return out


LINES = {"bbmr": [("Upper band", "bbu"), ("Middle band", "bb_mid"), ("Lower band", "bbl")], "gapgo": [("Yesterday's close", "prev_close")],
         "st": [("VWAP", "vwap"), ("Supertrend", "st")], "ema": [("9-bar average", "ema9"), ("21-bar average", "ema21"), ("VWAP", "vwap")],
         "v3": [("9-bar average", "ema9"), ("21-bar average", "ema21"), ("VWAP", "vwap")], "orb": [("VWAP", "vwap"), ("Range high", "orh"), ("Range low", "orl")]}


def supertrend(bars):
    """The line itself (add_extra keeps only its direction)."""
    u = d = None
    for i, b in enumerate(bars):
        a, pc = b["atr"], bars[i - 1]["c"] if i else b["c"]
        if a is not None:
            m = (b["h"] + b["l"]) / 2
            u = m + 3 * a if u is None or m + 3 * a < u or pc > u else u
            d = m - 3 * a if d is None or m - 3 * a > d or pc < d else d
        b["st"] = None if a is None else d if b["st_dir"] > 0 else u


num = lambda v, d=2: None if v is None else v if isinstance(v, str) else round(float(v), d)


def example(m, sym, bars, day, tf, trades):
    side = trades[0]["side"]
    D = [b for b in bars if b["day"] == day]
    cond = []
    for b in D:
        sb = S.spy_bar_at(m.spy, b["end"])
        cond.append(conditions(m, b, sb, side))
        ok, _ = m.check(b, sb)
        if ok and m._side == side or all(x[5] for x in cond[-1]):
            assert ok and m._side == side and all(x[5] for x in cond[-1]), (m.key, sym, day, b["end"], cond[-1], m.check(b, sb))
    at = {b["dt"].isoformat(): i for i, b in enumerate(D)}
    end = {b["end"].isoformat(): i for i, b in enumerate(D)}
    out = {"method": m.key, "sym": sym, "day": day.isoformat(), "tf": tf, "side": side, "prev": num(D[0]["prev_close"]), "start": D[0]["dt"].hour * 60 + D[0]["dt"].minute,
           "bars": [[num(b[k]) for k in "ohlc"] for b in D], "vol": [int(b["v"]) for b in D], "atr": [num(b["atr"], 3) for b in D],
           "lines": [[name, [num(b[k].get(30) if isinstance(b[k], dict) else b[k]) for b in D]] for name, k in LINES[m.key]],
           "cond": [{"name": n, "need": need, "dec": d, "unit": u, "v": [num(c[k][2], d) for c in cond], "ok": "".join("1" if c[k][5] else "0" for c in cond)} for k, (n, need, _, d, u, _) in enumerate(cond[0])],
           "trades": []}
    for t in trades:
        i = at[t["t0"]]
        x = end.get(t["t1"], at.get(t["t1"]))
        sig = D[i - 1]
        stop, target = m.levels_side(t["entry"], sig, side)
        out["trades"].append({"i": i, "x": x, "open": t["t1"] in at and t["t1"] not in end or t["reason"] in ("signal", "time"), "entry": num(t["entry"], 3), "exit": num(t["exit"], 3), "stop": num(stop, 3), "target": num(target, 3) if abs(target / t["entry"] - 1) < 0.2 else None,
                              "qty": t["qty"], "pnl": num(t["pnl"]), "gross": num(t["gross"]), "cost": num(t["cost"]), "r": num(t["r"]), "why": t["reason"]})
        if t["reason"] in ("signal", "time"):
            out["trades"][-1]["x"] = at[t["t1"]]                       # closed at the open of this bar
    return out


def main(src, dst):
    data = json.load(open(src))
    out = []
    for name, keys, variants in (("trending", ("bbmr", "gapgo", "st", "v3", "ema"), S.LIVE_VARIANTS), ("small", ("v3", "orb"), S.SMALL_VARIANTS)):
        d = data if name == "trending" else data["small"]
        raw = {s: rows(x) for s, x in d["m5"].items() if x}
        raw["SPY"] = rows(data["m5"]["SPY"])
        if name == "trending":
            daily = {s: W.add_daily_indicators(W.daily_bars(rows(x))) for s, x in d["d1"].items() if x}
            allowed = P.allowed_by_day(P.prepare(daily, [s for s in P.UNIVERSE if s in daily]), sorted(b["d"] for b in daily["SPY"]), "day", 10)
        for key in keys:
            v = variants.get(key, {})
            tf = v.get("tf", 5)
            ser = {s: S.add_indicators(S.to_bars(r if tf == 5 else S.resample(r, tf), tf)) for s, r in raw.items()}
            spy = ser.pop("SPY")
            m = S.make(key, spy, **v.get("cfg", {}))
            if v.get("max_entries"):
                m.p.max_entries_per_day = v["max_entries"]
            if name == "trending":
                m.allowed = allowed
            found = []
            for s, bars in ser.items():
                supertrend(bars)
                res = S.simulate({s: bars}, m, 100_000.0)
                by = {}
                for t in res["trades"]:
                    by.setdefault(t["t0"][:10], []).append(t)
                found += [(s, day, ts) for day, ts in by.items() if len(ts) == 1]
            won, lost = [f for f in found if f[2][0]["r"] > 0], [f for f in found if f[2][0]["r"] <= 0]
            tot = sum(t["pnl"] for f in found for t in f[2])
            print(f"{name} {key}: {len(found)} single-trade days, {len(won)} won, sum {tot:+.0f}")
            # one won and one lost day each, of ordinary size, with a signal late enough to watch the conditions build up
            minute = lambda f: int(f[2][0]["t0"][11:13]) * 60 + int(f[2][0]["t0"][14:16])
            for L, r in ((won, 1.2), (lost, -1.05)):
                late = [f for f in L if key == "gapgo" or 640 <= minute(f) <= 830] or L
                for s, day, ts in sorted(late, key=lambda f: (abs(f[2][0]["r"] - r), f[0]))[:1]:
                    b = ser[s]
                    e = example(m, s, b, datetime.fromisoformat(day).date(), tf, ts)
                    e["bot"] = name
                    out.append(e)
                    print("   ", s, day, e["side"], e["trades"])
    json.dump(out, open(dst, "w"), separators=(",", ":"))
    print(len(out), "examples,", os.path.getsize(dst), "bytes")


if __name__ == "__main__":
    main(*sys.argv[1:])
