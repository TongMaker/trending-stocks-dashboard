"""retrain.yml, on the first days of every month: train the learned parts of the bots again, on the most recent MEMORY of data.

What is learned: the KPI weights of the small-company ranking and of the coin ranking. Everything else (hold 10, keep 30, 15% stop, 20-day
high, SPY's 200-day average, ...) is a fixed rule fed with fresh prices every day; re-choosing those rules every month did worse (PROGRESS row 49).
  small   mean rank correlation of each KPI with the next 21 sessions' return, negatives dropped, the largest set to 3
  crypto  mean rank correlation with the next 7 days over all days, KPIs with |t| >= 1
MEMORY: the last 3 years for both (research_window.py, PROGRESS row 51). Trained on 12 months that were 1-4 years old, the small-company ranking
was 0.012-0.023 of rank correlation worse than on fresh ones (one to two standard errors); for coins age made no measurable difference, and
windows of 6 and 12 months were clearly worse. 3 years is a CHOICE, not the study's own pick: its declared tie-break (most recent among equals)
pointed to 12 months for small companies and 24 for coins. All of these are within one standard error of the best, 12 months had by far the
deepest loss (-63%), and the user asked for a long window such as 3 years. Outcomes count once they are complete, so the walk-forward histories
never see a month before trading it.

The bots ALWAYS trade the trained weights (user decision, Dec 24 2026: one method from now on, so that the live record stays comparable).
`compare` only reports how they did against the fixed weights of Dec 2026 on months neither was tuned on. Unusable weights keep the last ones.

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

from common import TRAINED, read_json, usable, write_json

DRAWS, H = 40, 21
MEMORY = {"small": 36, "crypto": 36}      # months of data each ranking learns from


def sharpe(r, year):
    return float(r.mean() / r.std() * year ** 0.5) if len(r) and r.std() else 0.0


def drop(r):
    e = np.cumprod(1 + r)
    return float((e / np.maximum.accumulate(np.r_[1.0, e])[1:] - 1).min())


def compare(fixed, new, dts, unseen, year, draws):
    """How the trained weights did against the fixed ones. fixed/new: daily returns; unseen: bool per day (months the fixed weights were not
    tuned on); draws: [(fixed, new) daily returns without a random fifth of the names]. For the record only: it decides nothing."""
    a, b = fixed[unseen], new[unseen]
    sa, sb = (float(np.median([sharpe(x[i][unseen], year) for x in draws])) for i in (0, 1))
    out = {"months": len({(d.year, d.month) for d, u in zip(dts, unseen) if u}), "fixed": float(np.prod(1 + a) - 1), "trained": float(np.prod(1 + b) - 1),
           "dd_fixed": drop(a), "dd_trained": drop(b), "sharpe_fixed": sa, "sharpe_trained": sb}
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
        """Weights known after session e, from the last MEMORY months whose next 21 sessions were over by then."""
        rows = np.arange(max(0, e - H + 1 - 21 * MEMORY["small"]), max(0, e - H + 1))
        rows = rows[np.isfinite(self.ics[rows]).any(1)] if len(rows) else rows
        if len(rows) < 60:
            return None
        w = np.maximum(np.nan_to_num(np.nanmean(self.ics[rows], axis=0)), 0)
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


def live_lists(M):
    """The lists the live bot really traded (journal.py) against the ranking of the test for the same day and weights: do both pick the same stocks?"""
    import journal as J
    out, syms = [], M.P["syms"].tolist()
    for d in J.decisions():
        s = d["small"]
        row = np.flatnonzero(M.days < date.fromisoformat(s["for"]).toordinal()) if s.get("for") and s["ranking"] else []
        if not len(row) or M.dts[row[-1]].isoformat() < (date.fromisoformat(s["for"]) - timedelta(days=5)).isoformat():
            continue                                                                    # the prices do not reach that day
        w = np.array([s["weights"].get(k, 0.0) for k in M.keys])
        test = [syms[j] for j in M.rank(np.where(np.arange(len(M.days))[:, None] == row[-1], M.X @ (w / w.sum()), np.nan))[row[-1]] if j >= 0]
        live = [r[0] for r in s["ranking"][:10]]
        out.append({"day": s["for"], "in10": sum(x in test[:10] for x in live), "in30": sum(x in test[:30] for x in live), "of": len(live), "not": [x for x in live if x not in test[:30]], "test": test[:10]})
    return out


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
    c = compare(run(r_fix), run(r_new), dts, unseen, 252, draws)
    w = M.train(len(days) - 1)
    entry = {"weights": {k: round(float(x) * 3 / w.max(), 2) for k, x in zip(M.keys, w) if x > 0}, "to": M.dts[-1].isoformat(), "from": M.dts[0].isoformat(), "check": c}
    lists = live_lists(M)
    if lists:
        entry["lists"] = {"days": len(lists), **{k: round(sum(x[k] for x in lists) / sum(x["of"] for x in lists), 3) for k in ("in10", "in30")}}
        for x in lists[-5:]:
            print(f"LIVE LIST {x['day']}: {x['in10']} of {x['of']} in the test's top 10, {x['in30']} in its top 30; not: {x['not']} | test {x['test']}", flush=True)
    # ---- histories for the Strategies tab
    split = {"is": (dts[0], date(2023, 12, 31)), "oos": (next(d for d in dts if d.year == 2024), dts[-1])}
    out = []

    def add(key, name, short, rk, is_live=False, **kw):
        acct = {"costs": 0.0, "deals": []}
        r, g = run(rk, acct=acct, **kw), run(rk, **{**kw, "cost": 0.0})
        out.append(pack(key, name, short, dts, r.tolist(), [(M.dts[i], x * CAPITAL) for i, x in acct["deals"]], acct["costs"] * CAPITAL, float(np.prod(1 + g) - 1), split, 252, is_live))
    log = []
    run(r_new, log=log)
    gain = {}
    for i, j, g in log:
        if M.dts[i].year >= 2024:
            gain[j] = gain.get(j, 0.0) + g
    best = max(gain, key=gain.get)
    add("trained", "Trained every month", "Trained", r_new, True)
    add("fixed", "Fixed weights of Dec 2026", "Fixed", r_fix)
    add("nobest", f"Live rule without {P['syms'][best]}", f"No {P['syms'][best]}", r_new, drop=[best])
    add("cash", "Cash in weak markets", "Cash", r_new, weak=0.0)
    add("nostop", "No stop", "No stop", r_new, stop=0)
    fwd = np.where(M.ok[:-1], P["cc"][1:], np.nan)
    n = np.isfinite(fwd).sum(1)
    r = np.r_[0.0, np.where(n > 0, np.nansum(fwd, 1) / np.maximum(n, 1), 0.0)][lo]
    out.append(pack("all", "All newer companies", "All", dts, r.tolist(), [], 0.0, float(np.prod(1 + r) - 1), split, 252))
    s = P["bench"]["SPY"][1]
    r = np.r_[0.0, s[1:] / s[:-1] - 1][lo]
    out.append(pack("spy", "SPY buy & hold", "SPY", dts, r.tolist(), [], 0.0, float(np.prod(1 + r) - 1), split, 252))
    return entry, packed(out, dts, split)


# ---------------------------------------------------------------- crypto (hourly Alpaca bars since 2021)
class Coins:
    """The coin KPIs' daily record: how well each ranked the 7 days after the next open. Every start day counts, so the weekday cannot matter."""
    H = 7

    def __init__(self, F, opens, dts, a):
        self.P, self.keys, self.dts, self.a = F["P"], list(F["P"]), dts, a
        fwd = np.full(opens.shape, np.nan)
        fwd[:, :-self.H - 1] = opens[:, 1 + self.H:] / opens[:, 1:-self.H] - 1
        self.ics = np.array([[self.corr(self.P[k][:, t], fwd[:, t]) for k in self.keys] for t in range(opens.shape[1])])

    @staticmethod
    def corr(x, y):
        i = np.flatnonzero(np.isfinite(x) & np.isfinite(y))
        if len(i) < 6 or np.ptp(x[i]) == 0:
            return np.nan
        return np.corrcoef(x[i].argsort().argsort(), y[i].argsort().argsort())[0, 1]

    def train(self, e):
        """Weights known on the morning of day e, from the last MEMORY months whose outcomes were over by then."""
        rows = np.arange(self.a, max(self.a, e - self.H - 1))[-round(30.4 * MEMORY["crypto"]):]
        if len(rows) < 60:
            return {}
        v = self.ics[rows]
        m, t = np.nanmean(v, 0), np.nanmean(v, 0) / np.nanstd(v, 0) * np.sqrt(np.isfinite(v).sum(0) / self.H)
        return {k: round(float(x), 4) for k, x, z in zip(self.keys, m, t) if abs(z) >= 1}

    def walk(self, prior):
        """[coin, day] scores with the weights trained at each month's start."""
        from crypto_signals import score
        n, S = len(self.dts), prior.copy()
        starts = [i for i in range(self.a, n) if self.dts[i].day == 1]
        for e, nxt in zip(starts, starts[1:] + [n + 1]):
            w = self.train(e)
            if w:
                S[:, e - 1:nxt - 1] = score(self.P, w)[:, e - 1:nxt - 1]
        return S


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
    M = Coins(F, bars[0], dts, a)
    S1, w = {**S0, "fitted": M.walk(S0["prior"])}, M.train(len(dts))

    def run(S, out=()):
        eq = Q.run(T.RULE, bars, F, S, cost, a, out, renew=T.RULE["renew"])[0]
        return eq[a:] / eq[a - 1:-1] - 1
    rng, draws = np.random.default_rng(0), []
    for _ in range(DRAWS):
        out = tuple(int(i) for i in np.flatnonzero(rng.random(len(syms)) < 0.2) if i != F["btc"])
        draws.append((run(S0, out), run(S1, out)))
    c = compare(run(S0), run(S1), dts[a:], np.array([d >= Q.T_HI for d in dts[a:]]), 365, draws)
    entry = {"weights": w, "to": dts[-1].isoformat(), "from": dts[a].isoformat(), "check": c}
    return entry, packed(*crypto_histories(syms, bars, dts, F, S1, S0, cost))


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
            if not usable(e["weights"]):
                raise ValueError(f"unusable weights {e['weights']}")
        except Exception as x:
            import traceback
            traceback.print_exc()
            new["failed"].append(name)
            log.append({"month": month, "bot": name, "used": "previous", "error": str(x)[:200]})
            continue
        e["used"], e["memory"] = "trained", MEMORY[name]
        new[name] = e
        log = [r for r in log if (r["month"], r["bot"]) != (month, name)] + [{"month": month, "bot": name, "used": e["used"], "weights": e["weights"], "to": e["to"], "memory": e["memory"], "check": e["check"]}]
        write_json(os.path.join(os.path.dirname(TRAINED), f"bt_{name}.json"), bt)
        print(f"TRAINED {name} on the {MEMORY[name]} months to {e['to']} | {json.dumps(e['weights'])} | against the fixed weights: {json.dumps(e['check'])} | {time.time()-t:.0f}s", flush=True)
        for s in bt["strategies"]:
            x, y = (s["split"][k]["base"] for k in ("is", "oos"))
            print(f"  {s['name']:44s} {x['total_return']*100:+8.1f}% DD {x['max_drawdown']*100:4.0f}% | {y['total_return']*100:+8.1f}% DD {y['max_drawdown']*100:4.0f}% | {s['metrics']['trades']} trades")
    new["log"] = log[-72:]
    write_json(TRAINED, new)
    if new["failed"]:
        print("::warning::training failed for " + ", ".join(new["failed"]) + "; the previous weights stay")


if __name__ == "__main__":
    main(sys.argv[1:])
