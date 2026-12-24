"""Monthly training: weights are read safely, nothing is learned from the future or from data older than the memory, one run a month."""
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


def test_weights_fall_back_only_when_missing_or_damaged():
    read = lambda c: with_file(c, lambda p: common.trained("small", FIXED, FIXED))
    assert read({"small": {"used": "trained", "weights": {"a": 3.0}}}) == {"a": 3.0}
    assert read({"small": {"used": "fixed", "weights": {"a": 3.0}}}) == {"a": 3.0}      # files from before Dec 24 2026: always trade what was trained
    for bad in (None, "{broken", {}, {"small": {"weights": {"zz": 1.0}}}, {"small": {"weights": {"a": "3"}}}, {"small": {"weights": {"a": 0}}},
                {"small": {"weights": {"a": 500.0}}}, {"small": {"weights": {}}}, {"small": {"weights": [1]}}, {"small": {}}):
        assert read(bad) == FIXED, bad


def series(seed, mean, n=900):
    return np.random.default_rng(seed).normal(mean, 0.01, n)


def test_comparison_counts_only_months_the_fixed_weights_were_not_tuned_on():
    dts = [date(2022, 1, 1) + timedelta(days=i) for i in range(900)]
    a = series(1, 0.0008)
    b = a.copy()
    b[:300] -= 0.01
    unseen = np.arange(900) >= 300
    c = T.compare(a, b, dts, unseen, 252, [(a, b)] * 3)
    assert c["fixed"] == c["trained"] == round(float(np.prod(1 + a[300:]) - 1), 4) and c["dd_fixed"] == c["dd_trained"] < 0
    assert c["sharpe_fixed"] == c["sharpe_trained"] and c["months"] == len({(d.year, d.month) for d in dts[300:]}) and "ok" not in c
    c = T.compare(a, b, dts, np.ones(900, bool), 252, [(a, b)] * 3)
    assert c["trained"] < c["fixed"] and c["sharpe_trained"] < c["sharpe_fixed"] and c["dd_trained"] < c["dd_fixed"]


def test_small_training_never_uses_unfinished_months():
    M = T.Small.__new__(T.Small)
    M.keys = ("x", "y")
    M.ics = np.tile([0.1, -0.1], (300, 1))
    M.ics[180:] = [-90.0, 90.0]                  # what comes later must not matter yet
    w = M.train(179 + T.H)
    assert w.tolist() == [1.0, 0.0]
    assert M.train(180 + T.H).tolist() == [0.0, 1.0] and M.train(50) is None


def test_old_data_leaves_the_memory():
    old, new = [-0.1, 0.1], [0.1, -0.1]
    n = 21 * T.MEMORY["small"]
    M = T.Small.__new__(T.Small)
    M.keys = ("x", "y")
    M.ics = np.array([[-90.0, 90.0]] * 500 + [new] * (n + T.H))
    e = len(M.ics) - 1
    assert M.train(e).tolist() == [1.0, 0.0] and M.train(e - 1).tolist() == [0.0, 1.0]      # one session earlier, one old row is still inside
    k = round(30.4 * T.MEMORY["crypto"])
    noise = np.random.default_rng(0).normal(0, 0.01, (500 + k + T.Coins.H + 1, 2))
    C = T.Coins.__new__(T.Coins)
    C.keys, C.a = ["x", "y"], 0
    C.ics = np.array([old] * 500 + [new] * (k + T.Coins.H + 1)) + noise
    w = C.train(len(C.ics))
    assert 0.09 < w["x"] < 0.11 and -0.11 < w["y"] < -0.09
    C.ics[-T.Coins.H - 1:] = 90.0                # outcomes that are not over yet must not matter
    assert C.train(len(C.ics)) == w and C.train(60) == {}


def test_live_lists_are_compared_with_the_ranking_of_the_day_before():
    import journal as J
    import research_daily as R
    M, days = T.Small.__new__(T.Small), [date(2026, 12, 21) + timedelta(days=i) for i in range(4)]
    M.R, M.keys, M.dts, M.days = R, ("x", "y"), days, np.array([d.toordinal() for d in days])
    M.P = {"syms": np.array([f"S{i:02d}" for i in range(50)])}
    M.ok = np.ones((4, 50), bool)
    M.X = np.zeros((4, 50, 2))
    M.X[2, :, 0], M.X[3, :, 0], M.X[:, :, 1] = -np.arange(50), np.arange(50), 99.0            # Dec 23 puts S00 first, Dec 24 turns it round; y has no weight
    day = lambda d, live, w=None: {"small": {"for": d, "weights": w or {"x": 2.0}, "ranking": [[s, 1.0] for s in live]}}
    old, J.decisions = J.decisions, lambda: [day("2026-12-24", [f"S{i:02d}" for i in (0, 1, 2, 3, 4, 5, 6, 7, 20, 45)]), day("2027-02-01", ["S01"]), day("2026-12-24", []), {"small": {"for": None, "ranking": []}}]
    try:
        r = T.live_lists(M)
    finally:
        J.decisions = old
    assert len(r) == 1 and (r[0]["in10"], r[0]["in30"], r[0]["of"], r[0]["not"]) == (8, 9, 10, ["S45"]) and r[0]["test"][0] == "S00", r


def test_month_ends_and_once_a_month():
    d = [date(2026, 1, 30), date(2026, 2, 2), date(2026, 2, 27), date(2026, 3, 2)]
    assert T.month_ends(d) == [0, 2]
    calls = []
    real = T.small, T.crypto
    bt = {"strategies": []}
    entry = {"weights": {"a": 1.0}, "to": "2026-11-30", "from": "2019-01-02", "check": {}}

    def broken():
        calls.append("crypto")
        raise RuntimeError("no data")
    T.small, T.crypto = lambda: (calls.append("small"), (entry, bt))[1], lambda: (calls.append("crypto"), (entry, bt))[1]
    import research_daily as R
    data = R.needs_update, R.load, R.ask_listing_dates
    R.needs_update, R.load, R.ask_listing_dates = (lambda: False), dict, (lambda d: None)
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
            T.crypto = lambda: ({**entry, "weights": {}}, bt)      # nothing usable was learned: the same as a failure
            T.main(["--force"])
            j = json.load(open(p))
            assert j["failed"] == ["crypto"] and j["crypto"]["weights"] == {"a": 1.0} and "unusable" in j["log"][-1]["error"]
        with_file(None, story)
    finally:
        T.small, T.crypto = real
        R.needs_update, R.load, R.ask_listing_dates = data


def test_live_bots_use_the_file():
    import crypto_trader as X
    import small_caps as SC
    assert set(SC.DEFAULT_WEIGHTS) == set(SC.FIXED_WEIGHTS)
    assert SC.DEFAULT_WEIGHTS == {**{k: 0 for k in SC.FIXED_WEIGHTS}, **common.trained("small", SC.FIXED_WEIGHTS, SC.FIXED_WEIGHTS)}
    import crypto_signals as C
    assert X.WEIGHTS == common.trained("crypto", C.KPIS, X.FIXED_WEIGHTS)
