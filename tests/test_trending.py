"""research_trending.py: the monthly search sees only the past, and changing setups costs money."""
from importlib.util import find_spec

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import research_trending as T


have = lambda name: find_spec(name) is not None


def test_search_chooses_from_the_past_only():
    n, rng = 600, np.random.default_rng(3)
    names = [((k, 50), (10, 15, 1.0)) for k in ("a", "b", "b", "c")]
    X = rng.normal(0, 0.01, (n, 4))
    X[:400, 0] += 0.01                                   # a was best, b (twice in the list) second
    X[:400, 1:3] += 0.006
    starts = list(range(252, n, 21))
    r, log = T.search(X, names, starts, window=12, top=2)
    assert log[0][1][0] == 0 and names[log[0][1][1]][0][0] == "b" and len(r) == n - 252
    late = X.copy()
    late[starts[3]:] += rng.normal(0, 0.5, (n - starts[3], 4))
    assert [p for _, p in T.search(late, names, starts, 12, 2)[1][:4]] == [p for _, p in log[:4]]          # what comes later changes no earlier choice
    free = T.search(X, names, starts, 12, 2, cost=0.0)[0]
    assert abs(free[0] - r[0] - T.COST) < 1e-12 and (free - r >= -1e-15).all()                             # buying the first setups: one side
    assert abs((free - r).sum() - T.COST * sum(len(set(p) ^ set(q)) / 2 for (_, p), (_, q) in zip([(0, [])] + log, log))) < 1e-12


def test_gain_beyond_spy():
    rng = np.random.default_rng(1)
    spy, months = rng.normal(0.0005, 0.01, 1260), np.arange(1260) // 21
    a, t, beta = T.beyond(1.5 * spy, spy, months)
    assert abs(beta - 1.5) < 0.05 and abs(a) < 0.02
    a, t, beta = T.beyond(spy + 0.001, spy, months)
    assert abs(a - 0.252) < 0.01 and t > 10


def test_learned_scores_never_use_unfinished_months():
    from datetime import date, timedelta
    n, k, rng = 500, 40, np.random.default_rng(0)
    good = np.linspace(-1, 1, k)                         # x knows part of what will happen, y nothing
    C = 50 * np.exp(np.cumsum(rng.normal(0, 0.02, (n, k)) + 0.004 * good, 0))
    pct = {"x": 50 + 30 * good + rng.uniform(-20, 20, (n, k)), "y": rng.uniform(0, 100, (n, k)), "swing mix": np.zeros((n, k))}
    ok, dts, starts = np.ones((n, k), bool), [date(2020, 1, 1) + timedelta(days=i) for i in range(n)], [300, 321, 342]
    a = T.learned({"C": C}, pct, ok, dts, starts, "KPI")
    for how in ("KPI", "TREES") if have("sklearn") else ("KPI",):
        c = T.learned({"C": C}, pct, ok, dts, starts, how)
        assert min(np.corrcoef(c[i], good)[0, 1] for i in (299, 330, 400)) > 0.7, how                  # what rose before is bought, not avoided
    D = C.copy()
    D[300:] *= rng.uniform(0.2, 5, (n - 300, k))
    b = T.learned({"C": D}, pct, ok, dts, starts, "KPI")
    assert np.isnan(a[:299]).all() and np.isfinite(a[299:]).all() and np.ptp(a[299]) > 0 and np.array_equal(a[299:320], b[299:320]) and not np.array_equal(a[341:], b[341:])
