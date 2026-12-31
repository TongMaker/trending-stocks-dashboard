"""research_noise.py and research_math.noise_area: the published noise-area rule on index funds (no look into the future, orders, late orders, the same market from raw bars)."""
from datetime import date

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import research_math as R
    import research_noise as N
    import test_math as TM


def ready(z):
    M = R.Market(z)
    return R.Group(M, z, "fund")


def test_positions_use_only_what_is_known():
    if np is None:
        return
    z, day, q = TM.market(), 50, 6
    a, _, _ = R.noise_area(ready(z), 1)
    y, k = {**z, "bars": z["bars"].copy()}, int(R.KS[q])
    other, at = TM.market(seed=9)["bars"], z["row_day"]
    y["bars"][at > day] = other[at > day]
    y["bars"][at == day, :, k:] = other[at == day][:, :, k:]
    b, _, _ = R.noise_area(ready(y), 1)
    assert (a[:day] == b[:day]).all() and (a[day, :q + 1] == b[day, :q + 1]).all() and (a[day + 1:] != b[day + 1:]).any()
    assert set(np.unique(a)) <= {-1, 0, 1} and (a[:, 0] == 0).all() and (a != 0).any()                    # nothing before 10:00


def test_the_rule_in_one_example():
    """Above the higher of open and last close by more than the usual distance, and above the day's average price -> long."""
    if np is None:
        return
    G = ready(TM.market())
    M, flat = G.M, np.flatnonzero(G.i == 1)
    p, _, _ = R.noise_area(G, 1)
    r = flat[-1]
    d, row, t = G.d[r], G.rows[r], 8
    k = int(R.KS[t])
    before = [M.row[M.name[row], x] for x in range(d - 14, d)]
    usual = np.mean([abs(M.S[b, k]) for b in before])
    move, gap = M.S[row, k], M.on[row]
    x = M.C[row], M.H[row], M.L[row], M.V[row]
    day_price = np.log(((x[0] + x[1] + x[2]) / 3 * x[3])[:k].sum() / x[3][:k].sum() / M.open[row])
    want = 1 if move > max(max(0, -gap) + usual, day_price) else -1 if move < min(min(0, -gap) - usual, day_price) else 0
    assert p[d, t] == want


def test_orders_and_late_orders():
    if np is None:
        return
    p = np.zeros((2, R.K))
    p[0, 2:5], p[1, 4:] = 1, -1
    p[0, 5] = -1
    assert N.orders(p) == [(0, 2, 1.0), (0, 5, -2.0), (0, 6, 1.0), (1, 4, -1.0), (1, R.K, 1.0)]
    G = ready(TM.market())
    q, _, _ = R.noise_area(G, 1)
    g, _ = R.fund_result(G, 1, q)
    assert np.allclose(N.late_gain(G, 1, q, 0), g, atol=2e-6) and not np.allclose(N.late_gain(G, 1, q, 1), g, atol=2e-6)


def test_the_same_market_from_raw_bars():
    if np is None:
        return
    z = TM.market()
    G, n = ready(z), len(z["names"])
    cube = z["bars"].reshape(len(z["days"]), n, 5, 78)[:, :3]
    x = N.as_group(z["days"], z["bars_of"], list(z["names"][:3]), cube, lambda j, m: 2.0 + j)
    a, b = R.noise_area(G, 1)[0], R.noise_area(x, 1)[0]
    assert (a[25:] == b[25:]).all()                                                             # the first month has no list in the monthly file, but one here
    assert np.allclose(x.cost[30, 1], (3.0 + R.SLIP["fund"]) / 1e4) and date.fromordinal(int(z["days"][30])) == x.M.date[30]
