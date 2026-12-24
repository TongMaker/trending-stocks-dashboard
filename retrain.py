"""retrain.yml, on the first days of every month: train the learned parts of the bots again on ALL history up to the last completed month.

What is learned: the KPI weights of the small-company ranking and of the coin ranking. Everything else (hold 10, keep 30, 15% stop, 20-day
high, SPY's 200-day average, ...) is a fixed rule fed with fresh prices every day; re-choosing those rules every month did worse (PROGRESS row 49).
  small   mean rank correlation of each KPI with the next 21 sessions' return, negatives dropped, the largest set to 3
  crypto  mean rank correlation with the next 7 days, KPIs with |t| >= 1
A month only counts once its outcomes are complete, so the walk-forward test below never sees a month before trading it.

Safety check (declared on Dec 24 2026 before its first run): new data in the same method is upkeep, not a new idea, so the trained weights are
used unless they are clearly WORSE than the fixed weights of Dec 2026, on months neither was tuned on (small: all but Nov 2023 - Jun 2025;
crypto: since 2025). Clearly worse = median Sharpe over 40 draws that each leave out a random fifth of the names more than 0.10 lower, or
behind in >= 80% of the resampled months, or a worst drop more than 10 points deeper. Then the fixed weights are used for that month.

Writes data/trained.json (read by common.trained) and the test histories data/bt_small.json, data/bt_crypto.json; the workflow commits them.
`python retrain.py [--force] [small] [crypto]`; without --force it stops when this month is already done."""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np

from common import TRAINED, read_json, write_json

DRAWS, H = 40, 21


def sharpe(r, year):
    return float(r.mean() / r.std() * year ** 0.5) if len(r) and r.std() else 0.0


def drop(r):
    e = np.cumprod(1 + r)
    return float((e / np.maximum.accumulate(np.r_[1.0, e])[1:] - 1).min())


def check(fixed, new, dts, unseen, year, draws):
    """The declared safety check. fixed/new: daily returns; unseen: bool per day; draws: [(fixed, new) daily returns without some names]."""
    a, b = fixed[unseen], new[unseen]
    m = {}
    for d, x, y, u in zip(dts, fixed, new, unseen):
        if u:
            m[(d.year, d.month)] = m.get((d.year, d.month), 0.0) + np.log1p(y) - np.log1p(x)
    d = np.array(list(m.values()))
    rng, k = np.random.default_rng(0), math.ceil(len(d) / 6)
    at = (rng.integers(0, len(d), (4000, k))[:, :, None] + np.arange(6)) % len(d)
    behind = float((d[at].reshape(4000, -1)[:, :len(d)].mean(1) < 0).mean())
    sa, sb = (float(np.median([sharpe(x[i][unseen], year) for x in draws])) for i in (0, 1))
    out = {"months": len(d), "fixed": float(np.prod(1 + a) - 1), "trained": float(np.prod(1 + b) - 1), "dd_fixed": drop(a), "dd_trained": drop(b),
           "sharpe_fixed": sa, "sharpe_trained": sb, "behind": behind}
    out["ok"] = sb >= sa - 0.10 and behind < 0.80 and out["dd_trained"] >= out["dd_fixed"] - 0.10
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()}


def month_ends(dts):
    """Rows after which a new month starts."""
    return [i for i in range(len(dts) - 1) if dts[i].month != dts[i + 1].month]


# ---------------------------------------------------------------- small companies (full-market daily bars since 2018, delisted ones included)
class Small:
    def __init__(self, P=None):
        import research_daily as R
        self.R, self.P = R, P or R.panel(R.load())
        P, self.keys = self.P, R.R_KEYS
        self.days, self.ok, C = P["days"], P["hold"], P["C"]
        self.dts = [date.fromordinal(int(d)) for d in self.days]
        self.X = np.stack([np.where(self.ok, R.score_of(P, {k: 1.0}), np.nan) for k in self.keys], axis=2) / 100 - 0.5
        fwd = np.full_like(C, np.nan)
        fwd[:-H] = C[H:] / C[:-H] - 1
        self.y = np.where(self.ok & np.isfinite(fwd), fwd, np.nan)
        self.ics = np.array([[self.corr(self.X[i, :, k], i) for k in range(len(self.keys))] for i in range(len(self.days))])

    def corr(self, s, i):
        m = np.isfinite(self.y[i]) & np.isfinite(s)
        return np.corrcoef(s[m].argsort(kind="stable").argsort(), self.y[i, m].argsort(kind="stable").argsort())[0, 1] if m.sum() >= 20 and np.ptp(s[m]) > 0 else np.nan

    def train(self, e):
        """Weights known after session e: only rows whose next 21 sessions were over by then."""
        rows = [i for i in range(e - H + 1) if np.isfinite(self.ics[i]).any()]
        if len(rows) < 60:
            return None
        w = np.maximum(np.nanmean(self.ics[rows], axis=0), 0)
        return w / w.sum() if w.sum() > 0 else None

    def walk(self):
        """Score of every stock on every day with the weights trained at the last month's end."""
        S, ends = self.X @ np.full(len(self.keys), 1 / len(self.keys)), month_ends(self.dts)
        for e, nxt in zip(ends, ends[1:] + [len(self.dts)]):
            w = self.train(e)
            if w is not None:
                S[e:nxt] = self.X[e:nxt] @ w
        return S

    def rank(self, S):
        return self.R.picks(S, self.ok, 90)


def small():
    import small_caps as SC
    import small_swing as B
    from export_backtests import CAPITAL, pack, packed
    M = Small()
    R, P, days = M.R, M.P, M.days
    fix = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in M.keys])
    r_fix, r_new = M.rank(M.X @ (fix / fix.sum())), M.rank(M.walk())
    rule = {"n": B.TOP, "keep": B.KEEP, "stop": B.STOP, "weak": 0.5}
    lo = days >= R.IS0
    dts = [d for d, x in zip(M.dts, lo) if x]
    run = lambda rk, **kw: R.book(P, rk, **{**rule, **kw})[lo]
    rng, draws = np.random.default_rng(0), []
    for _ in range(DRAWS):
        out = np.flatnonzero(rng.random(P["C"].shape[1]) < 0.2).tolist()
        draws.append((run(r_fix, drop=out), run(r_new, drop=out)))
    unseen = np.array([not date(2023, 11, 1) <= d <= date(2025, 6, 30) for d in dts])
    c = check(run(r_fix), run(r_new), dts, unseen, 252, draws)
    w = M.train(len(days) - 1)
    entry = {"weights": {k: round(float(x) * 3 / w.max(), 2) for k, x in zip(M.keys, w) if x > 0}, "to": M.dts[-1].isoformat(), "from": M.dts[0].isoformat(), "check": c}
    # ---- histories for the Strategies tab
    split = {"is": (dts[0], date(2023, 12, 31)), "oos": (next(d for d in dts if d.year == 2024), dts[-1])}
    out, live = [], r_new if c["ok"] else r_fix

    def add(key, name, short, rk, is_live=False, **kw):
        acct = {"costs": 0.0, "deals": []}
        r, g = run(rk, acct=acct, **kw), run(rk, **{**kw, "cost": 0.0})
        out.append(pack(key, name, short, dts, r.tolist(), [(M.dts[i], x * CAPITAL) for i, x in acct["deals"]], acct["costs"] * CAPITAL, float(np.prod(1 + g) - 1), split, 252, is_live))
    log = []
    run(live, log=log)
    gain = {}
    for i, j, g in log:
        if M.dts[i].year >= 2024:
            gain[j] = gain.get(j, 0.0) + g
    best = max(gain, key=gain.get)
    add("trained", "Trained every month", "Trained", r_new, c["ok"])
    add("fixed", "Fixed weights of Dec 2026", "Fixed", r_fix, not c["ok"])
    add("nobest", f"Live rule without {P['syms'][best]}", f"No {P['syms'][best]}", live, drop=[best])
    add("cash", "Cash in weak markets", "Cash", live, weak=0.0)
    add("nostop", "No stop", "No stop", live, stop=0)
    fwd = np.where(M.ok[:-1], P["cc"][1:], np.nan)
    n = np.isfinite(fwd).sum(1)
    r = np.r_[0.0, np.where(n > 0, np.nansum(fwd, 1) / np.maximum(n, 1), 0.0)][lo]
    out.append(pack("all", "All newer companies", "All", dts, r.tolist(), [], 0.0, float(np.prod(1 + r) - 1), split, 252))
    s = P["bench"]["SPY"][1]
    r = np.r_[0.0, s[1:] / s[:-1] - 1][lo]
    out.append(pack("spy", "SPY buy & hold", "SPY", dts, r.tolist(), [], 0.0, float(np.prod(1 + r) - 1), split, 252))
    return entry, packed(out, dts, split)


# ---------------------------------------------------------------- crypto (hourly Alpaca bars since 2021)
def crypto_walk(F, bars, dts, a, prior):
    """[coin, day] scores with the weights trained at each month's start, and the last weights."""
    import research_crypto as Q
    from crypto_signals import score
    n, fit, w = len(dts), prior.copy(), {}
    starts = [i for i in range(a, n) if dts[i].day == 1]

    def train(e):                                        # on the morning of day e: 7 days after the next open are complete up to e-9
        ic = Q.ics(F["P"], bars[0], dts, dts[a], dts[max(a, e - 9)], 7)
        return {k: round(m, 4) for k, (m, t) in ic.items() if abs(t) >= 1}
    for e, nxt in zip(starts, starts[1:] + [n + 1]):
        w = train(e)
        if w:
            fit[:, e - 1:nxt - 1] = score(F["P"], w)[:, e - 1:nxt - 1]
    return fit, train(n)


def crypto():
    import crypto_trader as T
    import research_crypto as Q
    from crypto_signals import TAKER, build, days_of, scores
    from export_backtests import crypto_histories, packed
    syms, X, hs, epoch = Q.load()
    bars, d0 = days_of(X, 0), datetime.fromtimestamp(epoch, timezone.utc).date()
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F, a, cost = build(bars, syms), dts.index(Q.T_LO), TAKER + hs
    S0 = scores(F, T.FIXED_WEIGHTS)
    fit, w = crypto_walk(F, bars, dts, a, S0["prior"])
    S1 = {**S0, "fitted": fit}

    def run(S, out=()):
        eq = Q.run(T.RULE, bars, F, S, cost, a, out, renew=T.RULE["renew"])[0]
        return eq[a:] / eq[a - 1:-1] - 1
    rng, draws = np.random.default_rng(0), []
    for _ in range(DRAWS):
        out = tuple(int(i) for i in np.flatnonzero(rng.random(len(syms)) < 0.2) if i != F["btc"])
        draws.append((run(S0, out), run(S1, out)))
    c = check(run(S0), run(S1), dts[a:], np.array([d >= Q.T_HI for d in dts[a:]]), 365, draws)
    if not w:
        c["ok"] = False
    entry = {"weights": w, "to": dts[-1].isoformat(), "from": dts[a].isoformat(), "check": c}
    return entry, packed(*crypto_histories(syms, bars, dts, F, S1 if c["ok"] else S0, S0 if c["ok"] else S1, cost, c["ok"]))


def main(argv):
    old, now = read_json(TRAINED), datetime.now(timezone.utc)
    month = now.strftime("%Y-%m")
    names = [a for a in argv if a in ("small", "crypto")] or ["small", "crypto"]
    if "--force" not in argv and old.get("month") == month and not old.get("failed"):
        print(f"{month} is already done")
        return
    new = {**old, "month": month, "as_of": now.isoformat(timespec="seconds"), "failed": []}
    log = old.get("log") or []
    for name in names:
        t = time.time()
        try:                                             # one bot's trouble must not cost the other its update
            if name == "small":
                import research_daily as R
                if R.needs_update():
                    R.fetch()
            e, bt = {"small": small, "crypto": crypto}[name]()
        except Exception as x:
            import traceback
            traceback.print_exc()
            new["failed"].append(name)
            log.append({"month": month, "bot": name, "used": "unchanged", "error": str(x)[:200]})
            continue
        e["used"] = "trained" if e["check"]["ok"] else "fixed"
        new[name] = e
        log = [r for r in log if (r["month"], r["bot"]) != (month, name)] + [{"month": month, "bot": name, "used": e["used"], "weights": e["weights"], "to": e["to"], "check": e["check"]}]
        write_json(os.path.join(os.path.dirname(TRAINED), f"bt_{name}.json"), bt)
        print(f"TRAINED {name} on data to {e['to']}: {'use the new weights' if e['check']['ok'] else 'did not pass the safety check, fixed weights stay'} | {json.dumps(e['weights'])} | {json.dumps(e['check'])} | {time.time()-t:.0f}s", flush=True)
        for s in bt["strategies"]:
            x, y = (s["split"][k]["base"] for k in ("is", "oos"))
            print(f"  {s['name']:44s} {x['total_return']*100:+8.1f}% DD {x['max_drawdown']*100:4.0f}% | {y['total_return']*100:+8.1f}% DD {y['max_drawdown']*100:4.0f}% | {s['metrics']['trades']} trades")
    new["log"] = log[-72:]
    write_json(TRAINED, new)
    if new["failed"]:
        print("::warning::training failed for " + ", ".join(new["failed"]) + "; the previous weights stay")


if __name__ == "__main__":
    main(sys.argv[1:])
