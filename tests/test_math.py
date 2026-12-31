"""research_math.py: 40 signals from mathematics and physics inside one day (nothing may look ahead; costs; learning only from months before; the quantum circuit)."""
from datetime import date, timedelta
from types import SimpleNamespace

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import intraday_data as I
    import research_math as R


def market(days=60, stocks=24, seed=1, reversal=0.0):
    """A made-up market in the format of intraday_data.py; reversal: share of each half hour's move that is given back in the next one."""
    rng = np.random.default_rng(seed)
    ds = [d for d in (date(2020, 1, 2) + timedelta(days=i) for i in range(days * 2)) if d.weekday() < 5][:days]
    names = I.FUNDS + [f"T{i:02d}" for i in range(stocks)]
    n, bars_of = len(names), np.full(days, 78)
    bars_of[12] = 42
    move = rng.normal(0, .002, (days, n, 78))
    for h in range(1, 13):
        move[:, 1:, h * 6:h * 6 + 6] -= reversal * move[:, 1:, h * 6 - 6:h * 6].sum(2)[..., None] / 6
    move[:, 1:] += rng.normal(0, .001, (days, 1, 78))
    path = np.cumsum(np.concatenate([rng.normal(0, .005, (days, n, 1)), move], 2).transpose(0, 2, 1).reshape(-1, n), 0).reshape(days, 79, n).transpose(0, 2, 1)
    p = 50 * np.exp(path)
    o, c = p[:, :, :-1], p[:, :, 1:]
    bars = np.stack([o, np.maximum(o, c) * 1.0003, np.minimum(o, c) * .9997, c, rng.lognormal(9, .5, o.shape)], 2).astype(np.float32)
    bars[12, :, :, 42:] = np.nan
    bars[30, 45, :, :20] = np.nan                                                           # one stock trades late that day
    months = sorted({(d.year, d.month) for d in ds})[1:]
    L = {"list_fund": np.arange(40), "list_trend": np.arange(40, n), "list_small": np.arange(40, n)}
    q = [(g, m, k, j) for g, v in enumerate(L.values()) for m in range(len(months)) for k in range(6) for j in v]
    return {"days": np.array([d.toordinal() for d in ds]), "bars_of": bars_of, "names": np.array(names), "row_day": np.repeat(np.arange(days), n), "row_name": np.tile(np.arange(n), days),
            "bars": bars.reshape(-1, 5, 78), "months": np.array(months), **{k: np.tile(v, (len(months), 1)) for k, v in L.items()},
            "quote_at": np.array(q), "quote": np.array([2.0 * (2, 1.5, 1, 1, 1, .8)[x[2]] for x in q], np.float32)}


def ready(z, g="trend"):
    M = R.Market(z)
    calm = R.regimes(M)
    G = R.Group(M, z, g)
    return G, {k: G.grid(v) for k, v in R.signals(G, calm).items()}, calm


def test_no_signal_knows_anything_of_the_future():
    if np is None:
        return
    z = market()
    G, sig, calm = ready(z)                                                                    # Jan 2 - Mar 25; the cut is on Mar 12, so everything that is fitted by month is in use
    assert len(sig) == 40 and all(np.isfinite(v[-1]).mean() > .9 for v in sig.values())
    day, q = 50, 6                                                                             # everything after this decision is replaced by another market
    other, k = market(seed=9), int(R.KS[q])
    y = {**z, "bars": z["bars"].copy()}
    at = z["row_day"]
    y["bars"][at > day] = other["bars"][at > day]
    y["bars"][at == day, :, k:] = other["bars"][at == day][:, :, k:]
    _, sig2, calm2 = ready(y)
    for name in sig:
        a, b = sig[name].copy(), sig2[name].copy()
        assert np.array_equal(a[:day], b[:day], equal_nan=True), name
        assert np.array_equal(a[day, :, :q + 1], b[day, :, :q + 1], equal_nan=True), name
    assert np.array_equal(calm[:day], calm2[:day]) and np.array_equal(calm[day, :q + 1], calm2[day, :q + 1])


def test_a_planted_reversal_is_found_and_an_empty_market_stays_empty():
    if np is None:
        return
    for size, found in ((.4, True), (0, False)):
        G, sig, _ = ready(market(reversal=size))
        ok = np.isfinite(G.cost) & np.isfinite(G.step)
        w = R.held(-sig["r30"], ok, 5, range(R.K), 0)
        g, c, turn = R.result(G, w, 5)
        live = turn > 0
        t = R.tstat(g[live])
        assert (t > 6) if found else abs(t) < 3.5, t
        assert live.sum() == len([d for d in range(len(G.M.days)) if G.month[d] >= 0 and G.M.bars_of[d] == 78]) and turn.max() <= 26 + 1e-3
        assert (c[live] > 0).all()


def test_gain_and_costs_of_a_day_by_hand():
    if np is None:
        return
    step = np.zeros((1, 4, R.K), np.float32)
    step[0, 0, 3], step[0, 1, 5] = .02, .01
    G = SimpleNamespace(size=None, step=step, cost=np.full((1, 4, R.K), .001), cost_out=np.full((1, 4), .002))
    sig = np.zeros((1, 4, R.K))
    sig[0, :, :] = np.array([4, 1, 2, 3])[:, None]                                             # name 0 the highest, name 1 the lowest
    sig[0, :, 8:] = np.array([1, 4, 2, 3])[:, None]                                            # from the ninth decision on the other way round
    w = R.held(sig, np.ones((1, 4, R.K), bool), 1, range(R.K), 0)
    assert w[0, 0].tolist() == [1] * 8 + [-1] * 5 and w[0, 1].tolist() == [-1] * 8 + [1] * 5
    g, c, turn = R.result(G, w, 1)
    assert np.isclose(g[0], .5 * .02 - .5 * .01)                                               # half the money long, half short
    assert np.isclose(turn[0], 1 + 2 + 1) and np.isclose(c[0], (1 + 2) * .001 + 1 * .002)       # in, turned round once, out at 15:55
    once = R.held(sig, np.ones((1, 4, R.K), bool), 1, *R.PLANS["at 10:00"])
    assert once[0, 0].tolist() == [0] + [1] * 12


def test_trades_only_when_the_forecast_pays_for_the_costs():
    if np is None:
        return
    pred, need = np.zeros((1, 3, R.K)), np.full((1, 3, R.K), .002)
    pred[0, 0, 2:6], pred[0, 0, 4], pred[0, 1, 3], pred[0, 2, 1:3] = .003, .0005, .001, -.004
    w = R.held_if_pays(pred, need, np.ones((1, 3, R.K), bool), 1)
    assert w[0, 0].tolist() == [0, 0, 1, 1, 1, 1] + [0] * 7                                     # stays while the forecast has the same sign, although it is small in between
    assert not w[0, 1].any() and w[0, 2].tolist() == [0, -1, -1] + [0] * 10


def test_models_learn_only_from_the_months_before():
    if np is None:
        return
    rng = np.random.default_rng(0)
    month = np.repeat(np.arange(8), 400)
    X = rng.normal(size=(3200, 3)).astype(np.float32)
    y = np.stack([X[:, 0] * .5 + rng.normal(size=3200), X[:, 1] * -.5 + rng.normal(size=3200)], 1).astype(np.float32)
    a = R.rolling_ridge(X, y, month, (1, 3), 4)
    y2 = y.copy()
    y2[month >= 6] = 99
    b = R.rolling_ridge(X, y2, month, (1, 3), 4)
    for w in (1, 3):
        assert not a[w][month < 4].any() and np.array_equal(a[w][month <= 6], b[w][month <= 6]) and not np.allclose(a[w][month == 7], b[w][month == 7])
    assert np.corrcoef(a[3][month >= 4][:, 0], X[month >= 4][:, 0])[0, 1] > .9


def test_the_search_uses_only_the_window_before_each_month():
    if np is None:
        return
    old = R.START
    R.START = date(2020, 4, 1)
    try:
        days = [date(2020, 1, 1) + timedelta(days=i) for i in range(180)]
        ym = np.array([d.year * 12 + d.month - 1 for d in days])
        x = np.random.default_rng(2).normal(0, .001, (6, 180))
        x[3, ym == 2020 * 12 + 2] += .01                                                        # setup 3 was best in March
        x[5, ym == 2020 * 12 + 3] += .01                                                        # setup 5 in April
        (r,), picks = R.search(x, [x], ym, 1, best=1)
        assert list(picks[2020 * 12 + 3]) == [3] and list(picks[2020 * 12 + 4]) == [5]
        assert not r[ym < 2020 * 12 + 3].any() and np.allclose(r[ym == 2020 * 12 + 4], x[5, ym == 2020 * 12 + 4])
    finally:
        R.START = old


def test_quantum_circuit_equals_the_textbook_calculation():
    if np is None:
        return
    C, x = R.Circuit(3), np.random.default_rng(4).uniform(-1, 1, (2, 8))
    for row in x:
        turn = np.eye(1)
        for a in row:
            turn = np.kron(turn, [[np.cos(np.pi * a / 2), -np.sin(np.pi * a / 2)], [np.sin(np.pi * a / 2), np.cos(np.pi * a / 2)]])
        psi = np.eye(256)[0].astype(complex)
        for _ in range(2):
            psi = C.U.T @ (turn @ psi)
        p = np.abs(psi) ** 2
        assert np.isclose(p.sum(), 1, atol=1e-5)                                                # a quantum state: the probabilities add up to one
        assert np.allclose(C(row[None].astype(np.float32))[0], p @ C.read, atol=1e-4)
    assert C(x.astype(np.float32)).shape == (2, 36) and np.abs(C(x.astype(np.float32))).max() <= 1 + 1e-5


def test_quantum_levels_rise_and_the_price_gap_model_fills_holes():
    if np is None:
        return
    E = R.quantum_levels(1.0)
    assert E[0] == 1 and (np.diff(E) > 0).all()
    z = market()
    z["quote_at"], z["quote"] = z["quote_at"].copy(), z["quote"].copy()
    keep = ~((z["quote_at"][:, 0] == 1) & (z["quote_at"][:, 3] == 45))                         # nobody measured T05
    z["quote_at"], z["quote"] = z["quote_at"][keep], z["quote"][keep]
    out, tod = R.gap_model(z, 1, len(z["months"]))
    assert np.allclose(out[:, 41], 2) and np.allclose(out[:, 45], 3)                            # measured: 2 bps at 13:00; unknown: half as much again as the group
    assert tod[0] > tod[1] > tod[6] and tod[-1] < 1 and len(tod) == R.K + 1


def test_a_fund_is_followed_and_paid_for():
    if np is None:
        return
    s = np.zeros((1, R.K))
    s[0, 1:7] = 1.5, .7, .4, -2, -.7, 0
    assert R.on_fund(s, 1, range(R.K), 3)[0].tolist() == [0, 1, 1, 0, -1, -1] + [0] * 7          # kept until weaker than half of the threshold
    assert R.on_fund(s, 1, (1,), 0)[0].tolist() == [0] + [1] * 12
    G = SimpleNamespace(step=np.full((1, 1, R.K), .001), cost=np.full((1, 1, R.K), .0001), cost_out=np.full((1, 1), .0003))
    p = np.array([[0] + [1] * 12], np.float32)
    g, c = R.fund_result(G, 0, p)
    assert np.isclose(g[0], .012) and np.isclose(c[0], .0004)
