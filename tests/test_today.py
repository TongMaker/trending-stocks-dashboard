"""research_today.py: today's methods of both 5-minute bots on the data of the mathematics study (same bars as the engine's own, lists known in time, costs per stock)."""
from datetime import date, timezone

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import research_today as T
    import strategy as S
    import test_math as TM


def ready():
    z = TM.market()
    T.D.clear()
    T.load(z)
    return z


def test_bars_are_the_engine_s_own():
    if np is None:
        return
    z = ready()
    name, d = "T03", T.D["days"][25]
    r = T.rows_of(name, d, d)
    x = z["bars"][(z["row_day"] == 25) & (z["row_name"] == T.D["col"][name])][0]
    rows = [{"t": b["dt"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **{k: b[k] for k in "ohlcv"}} for b in r]
    assert len(r) == 78 and (r[5]["o"], r[5]["c"]) == (float(x[0, 5]), float(x[3, 5])) and S.to_bars(rows, 5) == r
    assert S.to_bars(S.resample(rows, 15), 15) == T.wider(r, 15)


def test_the_lists_are_known_in_time():
    if np is None:
        return
    z = ready()
    a = T.D["lists"]
    y = {**z, "bars": z["bars"].copy()}
    late = z["row_day"] >= 40                                                                   # another market from day 40 on, except for the opening bar of day 40
    y["bars"][late] = TM.market(seed=5)["bars"][late]
    y["bars"][z["row_day"] == 40, :, 0] = z["bars"][z["row_day"] == 40, :, 0]
    b, days = T.lists(y), T.D["days"]
    for d in days[22:41]:
        assert d.month == 1 or (len(a["trend"][d]) == 10 and a["trend"][d] == b["trend"][d] and a["small"][d] == b["small"][d]), d
    assert any(a["trend"][d] != b["trend"][d] for d in days[42:])


def test_every_order_at_the_market_pays_half_the_gap_and_a_basis_point():
    if np is None:
        return
    ready()
    level = 2.0                                                                                 # the made-up half gap at 13:00; 2 x in the first minutes
    out = T.year(("trend", 2020))
    assert set(out) == set(T.SETS["trend"]) and sum(n for _, n in out.values()) > 0
    for key, (days, n) in out.items():
        assert all(c >= 0 for _, c in days.values()) and (n > 0) == (sum(c for _, c in days.values()) > 0), key
        assert sum(c for _, c in days.values()) <= 2 * n * .25 * (2 * level + 1) / 1e4 * 1.6, key          # never more than two fills of a full position at the widest gap
    assert date.fromisoformat(next(iter(out["st"][0]))).year == 2020
