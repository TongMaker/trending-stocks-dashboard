"""Is the explanation page right?  Runs the page's own formulas against the bots' code on the same prices and uses every control in a real browser.

    python3 guide/check.py                    exit code 1 with a list if anything differs or breaks"""
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import numpy as np

import build
import crypto_signals as X
import options as O
import research_crypto as Q
import strategy as ST
import swing as W

HOOK = "\nwindow.T = { D, SPY, RES, IND, GATE, measure, breakout, ranked, spread, hits };\n}"
D, wrong = json.loads(build.read("data.json")), []
near = lambda a, b, tol=1e-9: (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= tol)


def expect(ok, text):
    print(("ok     " if ok else "WRONG  ") + text)
    if not ok:
        wrong.append(text)


def spy_days():
    """The live rule (swing.Core) for every session from the 200th on, decided at the close before."""
    s, d = D["spy"], [date.fromisoformat(D["spy"]["d0"])]
    for g in s["gap"]:
        d.append(d[-1] + timedelta(days=int(g)))
    c = np.cumsum(s["c"]) / 100
    B = W.add_daily_indicators([{"d": x, "o": p, "h": p, "l": p, "c": p, "v": 0.0} for x, p in zip(d, c.tolist())])
    month = [b for b in B if (b["d"].year, b["d"].month) == (d[-1].year, d[-1].month)]              # live: the exchange calendar knows the month's last session
    for k, b in enumerate(reversed(month)):
        b["tdm_end"] = -1 - s["left"] - k
    for i, b in enumerate(B):
        b["above200"] = bool(b["c"] > c[i - 199:i + 1].mean()) if i >= 199 else None
    rule = W.Core()
    return "".join(str(int(bool(rule._want(b)))) for b in B[199:-1])


def coin_trades(ask):
    """The same rule in the study's engine, one coin at a time, with a day's opening price = the close before."""
    names = ["BTC", "ETH", "SOL", "DOGE"]
    g = lambda k: np.array([D["coins"][n][k] for n in names], float)[:, :-1]                          # the last day is not finished
    h, l, c = g("h"), g("l"), g("c")
    bars = (np.c_[c[:, :1], c[:, :-1]], h, l, c, np.ones_like(c))
    F, out = X.build(bars, [n + "/USD" for n in names]), []
    for a in ask:
        i, n = names.index(a["sym"]), a["n"]
        cost = np.full(4, D["crypto"]["cost"][a["sym"]] / 1e5 if a["cost"] else 0.0)
        _, tr = Q.run({"kind": "breakout", "n": n, "score": "x", "N": 1, "gate": "BTC>100d" if a["gate"] else "none", "hold": a["hold"], "stop": 0.0}, bars, F, {"x": np.ones_like(c)}, cost, 101,
                      drop={k for k in range(4) if k != i})
        out.append([[t - held - 1, t - 1, r] for t, _, r, _, held, _ in tr])
    return out


def indicators():
    rows, start = D["avgo"]["lab"], datetime(2026, 12, 18, 9, 30)
    bars = []
    for i, (o, h, l, c, v) in enumerate(rows):
        t = start + timedelta(days=(0, 3, 4)[i // 78], minutes=5 * (i % 78))
        bars.append({"dt": t, "end": t + timedelta(minutes=5), "day": t.date(), "o": o, "h": h, "l": l, "c": c, "v": v})
    B = ST.add_indicators(bars)
    mid = ST.sma([b["c"] for b in B], 20)
    return {"ema9": [b["ema9"] for b in B], "ema21": [b["ema21"] for b in B], "rsi14": [b["rsi"] for b in B], "atr14": [b["atr"] for b in B], "vwap0": [b["vwap"] for b in B],
            "sma20": mid, "sd20": [None if b["bbl"] is None else (m - b["bbl"]) / 2 for b, m in zip(B, mid)], "st14": [b["st_dir"] if b["atr"] is not None else None for b in B]}


def met(r, per):
    r = np.array(r, float)
    e = np.r_[1, np.cumprod(1 + r)]
    return [e[-1] - 1, e[-1] ** (per / len(r)) - 1, (e / np.maximum.accumulate(e) - 1).min(), r.mean() / r.std() * per ** 0.5]


def main():
    O.ATM_MULT, O.SKEW_A, O.SKEW_B = (D["options"]["model"][k] for k in "kab")
    ask = {"spreads": [{"s": s, "vix": v, "days": d, "delta": k, "width": w} for s in (610, 740.23, 838) for v in (11, 15.68, 34) for d in (2, 7, 30) for k in (0.1, 0.2, 0.45) for w in (1, 2, 5)],
           "coins": [{"sym": s, "n": n, "m": n // 2, "hold": h, "gate": g, "cost": True} for s in ("BTC", "ETH", "SOL", "DOGE") for n in (10, 20, 40) for h in (7, 30) for g in (True, False)],
           "ind": [["ema", 9], ["ema", 21], ["rsi", 14], ["atr", 14], ["vwap", 0], ["sma", 20], ["sd", 20], ["st", 14]]}
    page = build.build()
    end = page.rindex("}\n</script>")
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (("page.html", page[:end] + HOOK + page[end + 1:]), ("ask.json", json.dumps(ask))):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        run = subprocess.run(["node", os.path.join(HERE, "check.js"), os.path.join(tmp, "page.html"), os.path.join(tmp, "ask.json")], capture_output=True, text=True, timeout=900)
    if run.returncode or not run.stdout:
        sys.exit(run.stderr[-3000:])
    out = json.loads(run.stdout)
    got = out["got"]

    days = spy_days()
    expect(got["spy"] == days, f"SPY daily: {len(days):,} decisions as the bot's code ({sum(a != b for a, b in zip(got['spy'], days))} differ)")
    n = 0
    for a, g in zip(ask["spreads"], got["spreads"]):
        t, atm = max(1, a["days"]) / 365, O.ATM_MULT * a["vix"] / 100
        k1 = O.strike_for_delta("put", a["s"], t, atm, a["delta"])
        k2 = round(k1 - a["width"] / 100 * a["s"])                                              # as options.open_legs
        (p1, d1), (p2, _) = (O.bs("put", a["s"], k, t, O.iv_at(k, a["s"], t, atm)) for k in (k1, k2))
        credit = p1 - p2 - O.half_spread(p1) - O.half_spread(p2) - 2 * O.FEE / 100
        n += not (g["k1"] == k1 and g["k2"] == k2 and near(g["a"]["price"], p1, 1e-4) and near(g["a"]["delta"], d1, 1e-5) and near(g["credit"], credit, 1e-4) and near(g["loss"], k1 - k2 - credit, 1e-4))
    expect(not n, f"options: {len(ask['spreads'])} spreads as options.py ({n} differ)")
    want, bad = indicators(), []
    for k, v in want.items():
        d = [i for i, (a, b) in enumerate(zip(got["ind"][k], v)) if not near(a, b, 1e-6)]
        bad += [f"{k} at bar {d[0]}: page {got['ind'][k][d[0]]}, code {v[d[0]]}, {len(d)} bars"] if d else []
    expect(not bad, "indicators: 8 series of 234 bars as strategy.py" + "".join("; " + b for b in bad))
    n, total = 0, 0
    for a, g, w in zip(ask["coins"], got["coins"], coin_trades(ask["coins"])):
        closed = [t[:3] for t in g if t[3] != "open"]
        total += len(w)
        if len(closed) != len(w) or any(x[0] != y[0] or x[1] != y[1] or not near(x[2], y[2], 1e-9) for x, y in zip(closed, w)):
            n += 1
            print("      ", a, "page", [c for c in closed if c not in w][:2], "code", [c for c in w if c not in closed][:2], len(closed), len(w))
    expect(not n, f"crypto: {total} trades of {len(ask['coins'])} settings as the study's engine ({n} settings differ)")
    ret = lambda src, k: [x / 1e5 for x in D[src]["ret"][k]]
    wk = lambda k: [b / a - 1 for a, b in zip(D["options"]["e"][k], D["options"]["e"][k][1:])]
    for k, a, b, per in (("small", ret("small", "trained"), ret("small", "spy"), 252), ("crypto", ret("crypto", "trained"), ret("crypto", "btc"), 365), ("options", wk("bps_20d_7+trend"), wk("spy"), 52)):
        expect(all(near(x, y, 1e-6) for r, g in zip((a, b), got["measures"][k]) for x, y in zip(met(r, per), g)), f"results of {k}: " + ", ".join(f"{x:.4f}" for x in got["measures"][k][0]))
    dates = [date.fromisoformat(D["spy"]["d0"]) + timedelta(days=int(x)) for x in np.cumsum([0] + [int(g) for g in D["spy"]["gap"]])]
    at = lambda day: next(i for i, x in enumerate(dates) if x >= day)
    r, hold = np.array(D["spy"]["r"]) / 1e5, np.array([int(x) for x in days], float)
    i0 = at(date(1994, 1, 3))
    pos = np.r_[np.zeros(200), hold][:-1]
    R = pos * r - 3e-4 * (np.diff(np.r_[0, pos]) != 0)
    expect(all(near(x, y, 1e-6) for x, y in zip(met(R[i0:], 252) + met(r[i0:], 252), sum(got["measures"]["daily"], []))), "results of SPY daily: " + ", ".join(f"{x:.4f}" for x in got["measures"]["daily"][0]))
    i1, c1 = at(date(2010, 1, 4)), (date(2025, 1, 1) - date.fromisoformat(D["crypto"]["d0"])).days
    for name, a, b, per in (("SPY daily", R[i1:], r[i1:], 252), ("Small companies", ret("small", "trained"), ret("small", "spy"), 252), ("Options", wk("bps_20d_7+trend"), wk("spy"), 52),
                            ("Crypto", ret("crypto", "trained")[c1:], ret("crypto", "btc")[c1:], 365)):
        shown = [float(x.replace("−", "-")) for x in re.findall(r"[+−]\d+\.\d", re.search(f"<tr><td>{name}</td>.*", page).group())]
        want = [round(float(met(x, per)[1]) * 100, 1) for x in (a, b)]
        expect(shown == want, f"start table, {name}: {shown[0]}% and {shown[1]}% a year" + ("" if shown == want else f", but the data says {want}"))
    page_score = {x[0]: x[1] for x in got["scores"]}
    off = max(abs(page_score[row[0]] - row[3]) for row in D["rank"]["rows"])
    expect(off < 0.06, f"ranking: {len(page_score)} scores as published (largest difference {off:.3f}, percentiles are rounded)")
    expect([x[0] for x in got["scores"][:10]] == [row[0] for row in D["rank"]["rows"][:10]], "ranking: the same first ten")
    for w, c in sorted(out["counts"].items(), key=lambda x: int(x[0].split()[0])):
        print(f"       {w}: {c['buttons']} clicks, {c['sliders']} slider moves, {c['boxes']} boxes")
    expect(not out["bad"], "every control works at every width" + "".join("\n         " + b for b in out["bad"][:40]))
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
