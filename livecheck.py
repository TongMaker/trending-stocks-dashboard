"""Live against the test, on the same days: journal.yml runs this after journal.py -> data/live/compare.json, shown on the Strategies tab.

A backtest assumes things that live trading can break: fills at the opening price, a fixed cost, enough buying power. So the engines that made
the backtests also run on the days since START, with the rankings the bots really used that day (decisions.jsonl) and nothing learned later:
  live    the bot's gain from its own fills, valued at the official closing prices (crypto: at midnight UTC)
  test    the backtest engine from START's close on, starting with the bot's real holdings; `free` = the same without costs
  normal  where the result should lie after that many days if the long backtest is right: average +- 2 standard deviations of its months
  cost    what the fills cost against the middle of bid and ask, next to what the test charges per buy or sell
  tracked the test engine with the ranking that is only followed (tracked.py), next to the live ranking
live - free = real costs and timing, free - test = costs the test charges. Shares of the money the bot may use. Measured costs are a lower limit:
paper orders do not move the market. They are reported here, not fed into the tests by themselves.
  python livecheck.py              update data/live/compare.json
  python livecheck.py 2026-12-22   practice run from that day's close: prints, saves nothing (research.yml mode livecheck)"""
from __future__ import annotations

import json
import os
import statistics as stt
import sys
import traceback
from datetime import date, datetime, timedelta, timezone

import numpy as np

import alpaca_api as A
import journal as J
from common import ET, closings, f, now_utc, read_json, ts, write_json

START = date(2026, 12, 24)                     # every bot runs its present method since this close
OUT = os.path.join(J.ROOT, "compare.json")
HERE = os.path.dirname(os.path.abspath(__file__))
ENOUGH = 20                                    # fills with a quote before a measured cost means anything


# ---------------------------------------------------------------- prices
def daily(syms, a, now, adjustment="split"):
    """{symbol: {day: (open, high, low, close)}} of the full market, finished sessions only."""
    out, today = {}, now.astimezone(ET).date()
    over = closings(today, today)[today] + timedelta(minutes=20) <= now               # also right on a day that closes early
    for i in range(0, len(syms), 100):
        for s, rows in A.bars(syms[i:i + 100], "1Day", f"{a}T00:00:00Z", adjustment=adjustment, **A.full_market()).items():
            out[s] = {d: (r["o"], r["h"], r["l"], r["c"]) for r in rows if (d := ts(r["t"]).astimezone(ET).date()) < today or over}
    return out


def live_line(fills, close, days, scale=None, fee=0.0):
    """Total gain in $ at each day's close from a bot's own fills [(day, symbol, signed quantity, price)]. close(symbol, day) = last price
    known then, None without one (a renamed stock: its last trade counts); scale(symbol, day) = later splits; fee = share of every trade
    kept by the broker (crypto, taken out of what is received)."""
    out, pos, paid, cash, todo = [], {}, {}, 0.0, sorted(fills)
    for d in days:
        while todo and todo[0][0] <= d:
            at, s, q, p = todo.pop(0)
            k = scale(s, at) if scale else 1.0
            pos[s], paid[s] = pos.get(s, 0.0) + q / k * (1 - fee if q > 0 else 1), p * k
            cash -= q * p * (1 if q > 0 else 1 - fee)
        out.append(cash + sum(q * (close(s, d) or paid[s]) for s, q in pos.items() if abs(q) > 1e-9))
    return out


def fills_of(bot, coin=False):
    day = lambda r: ts(r["time"]).date() if coin else ts(r["time"]).astimezone(ET).date()
    return [(day(r), r["symbol"], float(r["qty"]) * (1 if r["side"] == "buy" else -1), float(r["price"])) for r in J.load("fills") if r["bot"] == bot]


def last(prices):
    """close(symbol, day): the latest close up to that day."""
    order = {s: sorted(v) for s, v in prices.items()}

    def close(s, d):
        i = np.searchsorted(order.get(s, []), d, side="right") if order.get(s) else 0
        return prices[s][order[s][i - 1]][3] if i else None
    return close


def scaler(split, raw):
    """scale(symbol, day): price adjusted for later splits / price paid that day."""
    def scale(s, d):
        a, b = split.get(s, {}).get(d), raw.get(s, {}).get(d)
        return a[3] / b[3] if a and b else 1.0
    return scale


# ---------------------------------------------------------------- the engines
def small_test(split, spy, days, lists, held, capital, scale, close, cost, holds=None):
    """research_daily.book, the engine behind the small-company backtest, on the recorded rankings. -> daily returns after START.
    holds: a list that receives the symbols the engine holds at the end."""
    import research_daily as R
    import small_swing as B
    syms = sorted({s for v in lists.values() for s in v} | {h["symbol"] for h in held})
    col = {s: j for j, s in enumerate(syms)}
    all_days = sorted(spy)
    grid = lambda k: np.array([[split.get(s, {}).get(d, (np.nan,) * 4)[k] for s in syms] for d in all_days], float)
    rank, row = np.full((len(all_days), 90), -1), None
    for i, d in enumerate(all_days):                                     # the list used on day d stands in the row before it; a day without a record keeps the last one
        row = lists.get(d, row)
        if i and row:
            r = [col[s] for s in row][:90]
            rank[i - 1, :len(r)] = r
    pos = {}
    for h in held:
        s, k = h["symbol"], scale(h["symbol"], START)
        pos[col[s]] = (float(h["qty"]) / k / capital, float(h["entry"]) * k, close(s, START) or float(h["entry"]) * k)
    P = {"days": np.array([d.toordinal() for d in all_days]), "O": grid(0), "L": grid(2), "C": grid(3), "bench": {"SPY": (None, np.array([spy[d][3] for d in all_days]))}}
    acct = {"costs": 0.0, "deals": []}
    r = R.book(P, rank, n=B.TOP, keep=B.KEEP, stop=B.STOP, weak=B.WEAK, cost=cost, start=START.toordinal() + 1, pos0=pos, acct=acct)
    if holds is not None:
        holds += sorted(syms[j] for j in acct["open"])
    return [float(r[all_days.index(d)]) for d in days[1:]]


def daily_test(bars, prices, days, qty, capital, cost):
    """The SPY rule (swing.Core): decided at the close, switched at the next open. -> daily returns after START."""
    import swing as W
    rule, by = W.make("core"), {b["d"]: b for b in bars}
    cash, q, out, eq = 1 - qty * prices[START][3] / capital, qty / capital, [], 1.0
    for prev, d in zip(days, days[1:]):
        o, c = prices[d][0], prices[d][3]
        want = rule._want(by[prev])
        if q and not want:
            cash, q = cash + q * o * (1 - cost), 0.0
        elif not q and want:
            q, cash = cash / (o * (1 + cost)), 0.0
        new = cash + q * c
        out.append(new / eq - 1)
        eq = new
    return out


def crypto_test(now):
    """The coin rule of the backtest from the day after START on, scored with the weights that were live on each day.
    -> (days, returns, returns without costs, close(symbol, day), average cost per side)"""
    import crypto_signals as C
    import crypto_trader as X
    import research_crypto as Q
    n = (now.date() - START).days - 1                                    # finished UTC days
    if n < 1:
        return [START], [], [], None, None
    X.DAYS, X.CACHE = n + 131, "livecheck_hours.npz"
    pairs = sorted(a["symbol"] for a in A.trade("GET", "/v2/assets", status="active", asset_class="crypto") if a.get("tradable") and a["symbol"].endswith("/USD") and a["symbol"].split("/")[0] not in C.STABLE)
    H, t0 = X.load_hours(pairs, now)
    bars, d0 = C.days_of(H[:, :X.DAYS * 24], 0), datetime.fromtimestamp(t0, timezone.utc).date()
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F, lo = C.build(bars, pairs), dts.index(START) + 1
    log = sorted((r for r in read_json(os.path.join(HERE, "data", "trained.json")).get("log") or [] if r["bot"] == "crypto" and r.get("weights")), key=lambda r: r["month"])
    S = C.scores(F, log[0]["weights"] if log else X.WEIGHTS)
    for r in log[1:]:
        a = next((i for i, d in enumerate(dts) if f"{d:%Y-%m}" >= r["month"]), len(dts))
        S["fitted"][:, a:] = C.score(F["P"], r["weights"])[:, a:]
    now_ = A.crypto_quotes(pairs)
    gap = lambda q: (q["ap"] - q["bp"]) / (q["ap"] + q["bp"]) if q.get("ap") and q.get("bp") else 0.002
    cost = C.TAKER + np.array([gap(now_.get(s) or {}) for s in pairs])

    def ret(cost):
        eq = Q.run(X.RULE, bars, F, S, cost, lo, renew=X.RULE["renew"])[0]
        return [float(x) for x in eq[lo:] / eq[lo - 1:-1] - 1]

    def close(s, d):
        x = bars[3][pairs.index(s), :dts.index(d) + 1] if s in pairs else np.array([])
        return float(x[np.isfinite(x)][-1]) if np.isfinite(x).any() else None
    return [START, *dts[lo:]], ret(cost), ret(0 * cost), close, round(float(cost.mean()) * 1e4, 1)


# ---------------------------------------------------------------- results
def follow(lists, run, days, live, held):
    """The ranking of tracked.py next to the live one. run(lists, holds): the same engine; live: (its returns, what it holds now) with the live
    ranking; held: what the bot really holds."""
    import small_swing as B
    import tracked
    marks, mark, cut = tracked.rated(), None, {}
    for d in sorted(lists):                                              # a list without a rating keeps the last one; before the first, nothing is left out
        mark = marks.get(d, mark)
        cut[d] = [s for s in lists[d] if not mark or s not in mark["out"]]
    mine = []
    line = lambda r: [0.0, *(round(float(x) - 1, 5) for x in np.cumprod(1 + np.array(r)))]
    out = {"until": tracked.UNTIL.isoformat(), "days": len(days) - 1, "d": [d.isoformat() for d in days], "line": line(run(cut, mine)), "now": line(live[0]),
           "only": [s for s in mine if s not in live[1]], "instead": [s for s in live[1] if s not in mine]}
    if mark and (day := date.fromisoformat(mark["day"])) in lists:
        out.update(rated=mark["day"], out=[[s, i, mark["quality"].get(s), s in held] for i, s in enumerate(lists[day][:B.KEEP], 1) if s in mark["out"]])
    if out["days"] >= 20:
        gap = np.diff(np.array(out["line"]) - np.array(out["now"]))
        out["gap_error"] = round(float(gap.std(ddof=1) * len(gap) ** 0.5), 5)
    return out


def costs(bot, assumed, coin=False):
    """What the bot's buys and sells cost against the middle of bid and ask (hundredths of a percent), weighted by their size."""
    rows = [(f(r["cost_bps"]), f(r["qty"]) * f(r["price"])) for r in J.load("fills") if r["bot"] == bot and r["cost_bps"]]
    out = {"assumed": assumed, "n": len(rows), "enough": len(rows) >= ENOUGH}
    if rows:
        out["measured"] = round(sum(c * v for c, v in rows) / sum(v for _, v in rows) + (25 if coin else 0), 2)
    return out


def normal(monthly, n, per_month):
    """[low, high] of the gain after n days if the months of the long backtest are typical."""
    if len(monthly) < 12 or not n:
        return None
    k = n / per_month
    m, sd = stt.mean(monthly) * k, stt.stdev(monthly) * k ** 0.5
    return [round(m - 2 * sd, 4), round(m + 2 * sd, 4)]


def months_of(name, since="2019-01"):
    s = next((s for s in read_json(os.path.join(HERE, "data", f"bt_{name}.json")).get("strategies") or [] if s.get("live")), {})
    return [m["r"] for m in s.get("monthly") or [] if m["m"] >= since]


def entry(days, live, test, free, capital, monthly, per_month, cost):
    grow = lambda r: [0.0] + [float(x) - 1 for x in np.cumprod(1 + np.array(r))] if r else [0.0]
    L, T, F = [(x - live[0]) / capital for x in live], grow(test), grow(free)
    n = len(days) - 1
    out = {"capital": round(capital, 2), "days": n, "live": round(L[-1], 5), "test": round(T[-1], 5), "free": round(F[-1], 5), "normal": normal(monthly, n, per_month), "cost": cost,
           "line": {"d": [d.isoformat() for d in days], "live": [round(x, 5) for x in L], "test": [round(x, 5) for x in T]}}
    if n >= 20:                                                          # typical size of the daily difference: is the gap more than noise?
        gap = np.diff(np.array(L) - np.array(T))
        out["gap_error"] = round(float(gap.std(ddof=1) * n ** 0.5), 5)
    return out


def stocks(now, equity):
    """Small companies (multi-day) and daily SPY."""
    import small_swing as B
    import swing as W
    import swing_trader as SW
    lists = {}
    for d in sorted(J.decisions(), key=lambda d: d["small"].get("built") or ""):
        if d["small"].get("for") and d["small"]["ranking"]:
            lists[date.fromisoformat(d["small"]["for"])] = [r[0] for r in d["small"]["ranking"]]
    held = [h for h in J.load("holdings") if h["day"] == START.isoformat()]
    mine, spy_held = [h for h in held if h["bot"] == "small"], sum(float(h["qty"]) for h in held if h["bot"] == "daily")
    fills = {b: fills_of(b) for b in ("small", "daily")}
    syms = sorted({s for v in lists.values() for s in v} | {h["symbol"] for h in mine} | {x[1] for v in fills.values() for x in v})
    spy = daily(["SPY"], START - timedelta(days=330), now)["SPY"]
    split = {**daily([s for s in syms if s != "SPY"], START - timedelta(days=7), now), "SPY": spy}
    raw = daily(sorted({x[1] for v in fills.values() for x in v}), START - timedelta(days=7), now, "raw")
    days = [d for d in sorted(spy) if d >= START]
    if not days or days[0] != START:
        raise RuntimeError("the starting day is not over yet")
    close, scale, out = last(split), scaler(split, raw), {}
    cap = equity * B.ALLOC
    test = lambda ranking, holds=None, c=0.003: small_test(split, spy, days, ranking, mine, cap, scale, close, c, holds)
    theirs = []
    r, r0 = test(lists, theirs), test(lists, c=0.0)
    out["small"] = entry(days, live_line(fills["small"], close, days, scale), r, r0, cap, months_of("small"), 21, costs("small", 30))
    try:
        own = {}
        for _, s, q, _ in fills["small"]:
            own[s] = own.get(s, 0.0) + q
        out["small"]["tracked"] = follow(lists, test, days, (r, theirs), {s for s, q in own.items() if q > 1e-9})
    except Exception as e:                                               # the ranking that is only followed must not cost the live comparison its update
        traceback.print_exc()
        print(f"::warning::tracked ranking failed: {str(e)[:200]}")
        old = ((read_json(OUT).get("bots") or {}).get("small") or {}).get("tracked")
        out["small"].update({"tracked": old} if old else {})
    cap = equity * SW.ALLOC * len(SW.KEYS)
    ind = W.add_daily_indicators(W.daily_bars(A.bars(["SPY"], "1Day", "2016-01-01T00:00:00Z", adjustment="all", **A.full_market())["SPY"]))
    W.mark_plain(ind, A.bars(["SPY"], "1Day", "2016-01-01T00:00:00Z", **A.full_market())["SPY"])
    SW.apply_calendar(ind, SW.calendar(date(2016, 1, 1), now.date() + timedelta(days=40)))
    r, r0 = (daily_test(ind, spy, days, spy_held, cap, c) for c in (0.0003, 0.0))
    out["daily"] = entry(days, live_line(fills["daily"], close, days, scale), r, r0, cap, core_months(ind), 21, costs("daily", 3))
    return out


def core_months(ind):
    """Monthly returns of the SPY rule since 2016, open to open, from the same bars."""
    import swing as W
    rule, m, inn = W.make("core"), {}, False
    for a, b in zip(ind[200:], ind[201:]):
        want = rule._want(a)
        r = (b["c"] / b["o"] - 1 if not inn else b["c"] / a["c"] - 1) if want else (b["o"] / a["c"] - 1 if inn else 0.0)
        m[b["d"].strftime("%Y-%m")] = (1 + m.get(b["d"].strftime("%Y-%m"), 0.0)) * (1 + r) - 1
        inn = want
    return list(m.values())


def crypto(now, equity):
    import crypto_trader as X
    days, r, r0, close, assumed = crypto_test(now)
    fills = fills_of("crypto", coin=True)
    live = live_line(fills, close, days, fee=0.0025) if fills and close else [0.0] * len(days)
    return {"crypto": entry(days, live, r, r0, equity * X.ALLOC, months_of("crypto", "2022-01"), 30.4, costs("crypto", assumed, coin=True))}


def main(practice=None):
    global START
    START = date.fromisoformat(practice) if practice else START
    now, out = now_utc(), {"as_of": now_utc().isoformat(timespec="seconds"), "start": START.isoformat(), "bots": {}}
    eq = next((f(r["equity"]) for r in J.load("days") if r["bot"] == "account" and r["day"] == START.isoformat()), None)
    if not eq:
        print("[livecheck] waiting for the record of " + START.isoformat())
        return
    old = read_json(OUT).get("bots") or {}
    for name, fn in (("stocks", stocks), ("crypto", crypto)):
        try:                                                             # one engine in trouble must not cost the others their update
            out["bots"].update(fn(now, eq))
        except Exception as e:
            traceback.print_exc()
            out["bots"].update({k: old[k] for k in (("small", "daily") if name == "stocks" else ("crypto",)) if k in old})
            print(f"::warning::live check of {name} failed: {str(e)[:200]}")
    for bot, assumed in (("trending_5min", 3), ("small_5min", None)):
        c = costs(bot, assumed)
        if c["n"]:
            out["bots"][bot] = {"cost": c}
    if practice:
        print(json.dumps(out))
    else:
        write_json(OUT, out)
    t = (out["bots"].get("small") or {}).get("tracked")
    if t:
        print(f"[livecheck] without weak companies {t['line'][-1]*100:+.2f}%, live ranking {t['now'][-1]*100:+.2f}% | only there {t['only']}, instead of {t['instead']} | left out of the top 30 {t.get('out')}")
    for k, b in out["bots"].items():
        c = b["cost"]
        print(f"[livecheck] {k}: " + (f"{b['days']} days | live {b['live']*100:+.2f}% | test {b['test']*100:+.2f}% (without costs {b['free']*100:+.2f}%) | normal {b['normal']} | " if "live" in b else "")
              + f"cost {c.get('measured')} bps over {c['n']} fills, the test charges {c['assumed']}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
