"""Monthly training: weights are read safely, the safety check does what it says, nothing is learned from the future, one run a month."""
import json
import os
import tempfile
from datetime import date, timedelta

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import common
import retrain as T

FIXED = {"a": 1.0, "b": 2.0}


def with_file(content, fn):
    old = common.TRAINED, T.TRAINED
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "trained.json")
        if content is not None:
            open(p, "w").write(content if isinstance(content, str) else json.dumps(content))
        common.TRAINED = T.TRAINED = p
        try:
            return fn(p)
        finally:
            common.TRAINED, T.TRAINED = old


def test_weights_fall_back_when_missing_damaged_or_rejected():
    read = lambda c: with_file(c, lambda p: common.trained("small", FIXED, FIXED))
    good = {"small": {"used": "trained", "weights": {"a": 3.0}}}
    assert read(good) == {"a": 3.0}
    for bad in (None, "{broken", {}, {"small": {"used": "fixed", "weights": {"a": 3.0}}}, {"small": {"used": "trained", "weights": {"zz": 1.0}}},
                {"small": {"used": "trained", "weights": {"a": "3"}}}, {"small": {"used": "trained", "weights": {"a": 0}}}, {"small": {"used": "trained", "weights": {}}}):
        assert read(bad) == FIXED, bad


def series(seed, mean, n=900):
    return np.random.default_rng(seed).normal(mean, 0.01, n)


def test_safety_check_rejects_only_clearly_worse():
    dts = [date(2022, 1, 1) + timedelta(days=i) for i in range(900)]
    seen = np.ones(900, bool)
    a = series(1, 0.0008)
    same = T.check(a, a.copy(), dts, seen, 252, [(a, a)] * 3)
    assert same["ok"]
    worse = a - 0.001
    assert not T.check(a, worse, dts, seen, 252, [(a, worse)] * 3)["ok"]
    better = a + 0.0005
    assert T.check(a, better, dts, seen, 252, [(a, better)] * 3)["ok"]
    crash = better.copy()
    crash[400:445] = -0.02                       # same or better otherwise, but a far deeper fall
    c = T.check(a, crash, dts, seen, 252, [(a, better)] * 3)
    assert c["dd_trained"] < c["dd_fixed"] - 0.10 and not c["ok"]


def test_check_ignores_the_months_the_fixed_weights_were_tuned_on():
    dts = [date(2022, 1, 1) + timedelta(days=i) for i in range(900)]
    a = series(1, 0.0008)
    b = a.copy()
    b[:300] -= 0.01
    unseen = np.arange(900) >= 300
    assert T.check(a, b, dts, unseen, 252, [(a, b)] * 3)["ok"]
    assert not T.check(a, b, dts, np.ones(900, bool), 252, [(a, b)] * 3)["ok"]


def test_small_training_never_uses_unfinished_months():
    M = T.Small.__new__(T.Small)
    M.keys = ("x", "y")
    M.ics = np.tile([0.1, -0.1], (300, 1))
    M.ics[180:] = [-90.0, 90.0]                  # what comes later must not matter yet
    w = M.train(179 + T.H)
    assert w.tolist() == [1.0, 0.0]
    assert M.train(180 + T.H).tolist() == [0.0, 1.0] and M.train(50) is None


def test_month_ends_and_once_a_month():
    d = [date(2026, 1, 30), date(2026, 2, 2), date(2026, 2, 27), date(2026, 3, 2)]
    assert T.month_ends(d) == [0, 2]
    calls = []
    real = T.small, T.crypto
    bt = {"strategies": []}
    entry = {"weights": {"a": 1.0}, "to": "2026-11-30", "from": "2019-01-02", "check": {"ok": True}}

    def broken():
        calls.append("crypto")
        raise RuntimeError("no data")
    T.small, T.crypto = lambda: (calls.append("small"), (entry, bt))[1], lambda: (calls.append("crypto"), (entry, bt))[1]
    import research_daily as R
    fresh, R.needs_update = R.needs_update, lambda: False
    try:
        def story(p):
            T.main([])
            T.main([])                           # the second start in a month does nothing
            assert calls == ["small", "crypto"]
            j = json.load(open(p))
            assert j["failed"] == [] and j["small"]["used"] == "trained" and len(j["log"]) == 2
            T.crypto = broken
            T.main(["--force"])                  # trouble with one bot: its old weights stay, the month is tried again
            j = json.load(open(p))
            assert j["failed"] == ["crypto"] and j["crypto"]["weights"] == {"a": 1.0} and j["log"][-1]["error"] == "no data"
            n = len(calls)
            T.main([])
            assert len(calls) == n + 2
        with_file(None, story)
    finally:
        T.small, T.crypto = real
        R.needs_update = fresh


def test_live_bots_use_the_file():
    import crypto_trader as X
    import small_caps as SC
    assert set(SC.DEFAULT_WEIGHTS) == set(SC.FIXED_WEIGHTS)
    assert SC.DEFAULT_WEIGHTS == {**{k: 0 for k in SC.FIXED_WEIGHTS}, **common.trained("small", SC.FIXED_WEIGHTS, SC.FIXED_WEIGHTS)}
    import crypto_signals as C
    assert X.WEIGHTS == common.trained("crypto", C.KPIS, X.FIXED_WEIGHTS)
