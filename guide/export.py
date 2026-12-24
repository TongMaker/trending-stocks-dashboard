"""The real history behind the explanation page: what every monthly training learned, how that month's ranking did afterwards, the daily
returns of both tests and their closed trades. Runs where the price archives are (research.yml, mode daily_crypto_guide) and prints
one compressed line per file; guide/build.py turns them into the page.  Same code as the training (retrain.py), nothing is recomputed differently."""
import base64
import gzip
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np

import retrain as T

whole = lambda v, k: [None if not np.isfinite(x) else int(round(float(x) * k)) for x in v]              # short numbers: value * k as a whole number


def month(name, trained_to, w, keys, ic, order, out, names, top):
    """One training: weights, mean rank correlation in the month it was used, and every name's later return, best score first."""
    return {"m": name, "to": trained_to.isoformat(), "w": [round(float(w.get(k, 0)), 4) for k in keys], "ic": None if ic is None or not np.isfinite(ic) else round(float(ic), 4),
            "y": whole(out[order], 1000), "top": [names[j] for j in order[:top]]}


def small():
    import small_caps as SC
    import small_swing as B
    M = T.Small()
    P, R, days, dts, keys = M.P, M.R, M.days, M.dts, list(M.keys)
    names, ends = P["syms"].tolist(), T.month_ends(dts)
    S, months = M.walk(), []
    for e, nxt in zip(ends, ends[1:] + [len(dts)]):
        w = M.train(e)
        if w is None or dts[e] < date(2018, 12, 1):
            continue
        ic = [M.corr(S[i], i) for i in range(e, nxt)]
        row = np.where(M.ok[e] & np.isfinite(S[e]), S[e], -np.inf)
        order = np.argsort(-row, kind="stable")[:int(np.isfinite(row).sum())]
        months.append(month(f"{dts[e + 1]:%Y-%m}", dts[max(0, e - T.H)], dict(zip(keys, w)), keys, np.nanmean(ic) if np.isfinite(ic).any() else None, order, M.y[e], names, 10))
    fix = np.array([SC.FIXED_WEIGHTS.get(k, 0.0) for k in keys])
    r_new, r_fix, rule = M.rank(S), M.rank(M.X @ (fix / fix.sum())), {"n": B.TOP, "keep": B.KEEP, "stop": B.STOP, "weak": B.WEAK}
    lo, raw, acct = days >= R.IS0, [], {"costs": 0.0, "deals": []}
    ret = {"trained": R.book(P, r_new, acct=acct, log=raw, **rule)[lo], "fixed": R.book(P, r_fix, **rule)[lo], "nostop": R.book(P, r_new, **{**rule, "stop": 0})[lo],
           "free": R.book(P, r_new, **rule, cost=0.0)[lo]}
    s = P["bench"]["SPY"][1]
    ret["spy"] = np.r_[0.0, s[1:] / s[:-1] - 1][lo]
    fwd = np.where(M.ok[:-1], P["cc"][1:], np.nan)
    n = np.isfinite(fwd).sum(1)
    ret["all"] = np.r_[0.0, np.where(n > 0, np.nansum(fwd, 1) / np.maximum(n, 1), 0.0)][lo]
    trades = []                                                                              # every closed trade: gain after costs in % of the money put in
    for (i, j, g), (_, net) in zip(raw, acct["deals"]):
        paid = ((g - net) / R.SM_COST - g) / 2                                               # g - net = the costs = cost share * (paid + received), g = received - paid
        trades.append([dts[i].isoformat(), names[j], round(float(net / paid), 4)])
    return {"keys": keys, "months": months, "d0": dts[int(np.flatnonzero(lo)[0])].isoformat(), "days": [int(x) for x in np.diff(days[lo], prepend=days[lo][0])],
            "ret": {k: whole(v, 1e5) for k, v in ret.items()}, "trades": trades}


def crypto():
    from datetime import datetime, timezone

    import crypto_trader as B
    import research_crypto as Q
    from crypto_signals import TAKER, build, days_of, score, scores
    syms, X, hs, epoch = Q.load()
    bars, d0 = days_of(X, 0), datetime.fromtimestamp(epoch, timezone.utc).date()
    dts = [d0 + timedelta(days=i) for i in range(bars[0].shape[1])]
    F, a, cost = build(bars, syms), dts.index(Q.T_LO), TAKER + hs
    S0 = scores(F, B.FIXED_WEIGHTS)
    M = T.Coins(F, bars[0], dts, a)
    S1, keys, coin = {**S0, "fitted": M.walk(S0["prior"])}, M.keys, [s.split("/")[0] for s in syms]
    fwd = np.full(bars[0].shape, np.nan)
    fwd[:, :-M.H - 1] = bars[0][:, 1 + M.H:] / bars[0][:, 1:-M.H] - 1
    starts, months = [i for i in range(a, len(dts)) if dts[i].day == 1], []
    for e, nxt in zip(starts, starts[1:] + [len(dts)]):
        w = M.train(e)
        if not w:
            continue
        s = score(F["P"], w)
        ic = [M.corr(s[:, t], fwd[:, t]) for t in range(e - 1, nxt - 1)]
        row = np.where(np.isfinite(s[:, e - 1]), s[:, e - 1], -np.inf)
        order = np.argsort(-row, kind="stable")[:int(np.isfinite(row).sum())]
        months.append(month(f"{dts[e]:%Y-%m}", dts[max(a, e - M.H - 2)], w, keys, np.nanmean(ic) if np.isfinite(ic).any() else None, order, fwd[:, e - 1], coin, 99))

    def run(S, c=cost, **kw):
        eq, tr = Q.run({**B.RULE, **kw}, bars, F, S, c, a, renew=B.RULE["renew"])
        return eq[a:] / eq[a - 1:-1] - 1, tr
    live, tr = run(S1)
    c = bars[3][F["btc"]]
    ret = {"trained": live, "fixed": run(S0)[0], "nofilter": run(S1, gate="none")[0], "free": run(S1, 0 * cost)[0], "btc": np.nan_to_num(c[a:] / c[a - 1:-1] - 1)}
    return {"keys": keys, "months": months, "d0": dts[a].isoformat(), "ret": {k: whole(v, 1e5) for k, v in ret.items()}, "cost": dict(zip(coin, whole(cost, 1e5))),
            "trades": [[dts[t].isoformat(), coin[i], round(float(r), 4), int(n), why] for t, i, r, _, n, why in tr]}


if __name__ == "__main__":
    for name in sys.argv[1:] or ("small", "crypto"):
        out = {"small": small, "crypto": crypto}[name]()
        text = base64.b64encode(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 9)).decode()
        print(name, len(out["months"]), "trainings,", {k: f"{(np.prod(1 + np.array(v) / 1e5) - 1) * 100:+.1f}%" for k, v in out["ret"].items()}, len(out["trades"]), "trades,", len(text), "characters", flush=True)
        for i in range(0, len(text), 4000):
            print(f"FILE {name} {text[i:i + 4000]}")
