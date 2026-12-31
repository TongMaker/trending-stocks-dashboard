"""research_play.py: opening breakouts in the stocks in play (candidates known the evening before, fills, stops, the unknown order inside a minute, money per stock)."""
try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import research_play as P


def minutes(closes, spread=.0):
    """1-minute bars [5, 390] that open at the last close; from the last given minute on the price stands still."""
    c = np.full(390, float(closes[-1]))
    c[:len(closes)] = closes
    o = np.r_[c[0], c[:-1]]
    return np.stack([o, np.maximum(o, c) + spread, np.minimum(o, c) - spread, c, np.full(390, 100.)]).astype(np.float32)


def test_opening_range_and_breakout():
    if np is None:
        return
    m = minutes([100, 101, 100, 100.5, 100.8, 100.2, 101.5, 103])
    side, px = P.first_five(m)
    assert side == 1 and px == 101                                                              # up after five minutes: buy above their high
    assert P.breakout(m, side, px) == 6                                                         # not in minute 5: that one stays below
    m = minutes([100, 99, 99.5, 98, 98.5] + [98.4] * 385)
    assert P.first_five(m) == (-1, 98) and P.breakout(m, -1, 98) is None
    assert P.first_five(minutes([100, 100, 100, 100, 100])) is None                             # no direction, no trade


def test_a_trade_by_hand():
    if np is None:
        return
    m = minutes([100, 101, 100, 100.5, 100.8, 101.2, 103, 104, 99, 110])
    lost, later, known, stopped = P.trade(m, 1, 101, 5, .02)                                    # in at 101, stop at 98.98: minute 8 falls from 104 to 99, just above it
    assert known == 2 and not stopped and np.isclose(later, 110 / 101 - 1) and lost == -.02
    lost, later, known, stopped = P.trade(m, 1, 101, 5, .01)                                    # stop at 99.99: hit in minute 8
    assert stopped and np.isclose(later, 99.99 / 101 - 1) and known == 2
    m[0, 8] = m[1, 8] = 99.5                                                                    # that minute already opens below the stop: sold there, not at the stop
    assert np.isclose(P.trade(m, 1, 101, 5, .01)[1], 99.5 / 101 - 1)
    m = minutes([100, 101, 100, 100.5, 100.8, 105, 105])
    m[0, 5] = 104                                                                               # opens above the order: filled there
    assert np.isclose(P.trade(m, 1, 101, 5, .5)[1], 105 / 104 - 1)
    m[2, 5] = 90                                                                                # that whole minute comes after the entry: its low has hit the stop
    assert P.trade(m, 1, 101, 5, .1)[2] == 1
    m[0, 5] = 100.8                                                                             # opens below the order: was that low before or after the entry?
    assert P.trade(m, 1, 101, 5, .1)[2] == 0
    m[3, 5] = 90.5                                                                              # it even ends there: certainly stopped
    assert P.trade(m, 1, 101, 5, .1)[2] == 1
    down = minutes([100, 99, 99.5, 98.5, 98, 97.5, 97, 96])
    assert np.isclose(P.trade(down, -1, 98, 5, .05)[1], 1 - 96 / 98)                            # short: earns when it falls


def test_the_other_direction_enters_at_the_same_price():
    if np is None:
        return
    m = minutes([100, 101, 100, 100.5, 100.8, 105, 102])
    m[0, 5] = 104                                                                               # up through 101 with a jump to 104: a short sale gets 104 too, not 101
    lost, later, known, stopped = P.trade(m, -1, 101, 5, .5, way=1)
    assert known == 2 and np.isclose(later, 1 - 102 / 104)
    m[0, 5] = 100.8                                                                             # without the jump: sold at 101, and the high of 105 can only come after it
    assert P.trade(m, -1, 101, 5, .02, way=1)[2] == 1 and np.isclose(P.trade(m, -1, 101, 5, .5, way=1)[1], 1 - 102 / 101)


def test_money_per_stock_and_setups():
    if np is None:
        return
    ev = np.array([[0, 0, 7, 1, 6], [0, 1, 8, -1, 50], [1, 0, 7, 1, -1], [1, 1, 9, 1, 6]])      # day, place, company, direction, minute of the breakout
    res = np.zeros((4, 4, 2, 3))
    res[:, :, 0], res[:, :, 1] = .03, -.03
    R = np.full((2, 25), .05)
    out = {s: r for s, r in zip(P.setups(), P.daily(ev, res, R, 2))}
    assert np.allclose(out[5, 0, True, 390], [2 * .03 / 5, .03 / 5])                             # stop 0.5% away: 1% risk would allow twice the part, 100% is the limit
    assert np.allclose(out[5, 3, True, 390], [2 * .03 / 5 * .2, .03 / 5 * .2])                   # stop 5% away: a fifth of the part
    assert np.allclose(out[5, 0, False, 390], [.03 / 5, .03 / 5])                                # long only: without the second one
    assert np.allclose(out[5, 0, True, 30], [.03 / 5, .03 / 5])                                  # until 10:00: without the late one
    big = {s: r for s, r in zip(P.setups(), P.daily(ev, res, R, 2, most=4))}
    assert np.allclose(big[5, 0, True, 390], [2 * .03 / 5 * 2, .03 / 5 * 2])
    assert np.allclose({s: r for s, r in zip(P.setups(), P.daily(ev, res, R, 2, drop=ev[:, 2] == 7))}[5, 0, True, 390], [.03 / 5, .03 / 5])


def test_candidates_are_known_the_evening_before():
    if np is None:
        return
    rng = np.random.default_rng(0)
    C = 20 * np.exp(np.cumsum(rng.normal(0, .02, (40, 12)), 0))
    X = np.stack([C, C * 1.02, C * .98, C, np.full_like(C, 3e6)]).astype(np.float32)
    syms = np.array(["SPY"] + [f"S{i}" for i in range(11)])
    a = P.candidates({"X": X, "syms": syms})
    Y = X.copy()
    Y[:, 30:] *= 7
    b = P.candidates({"X": Y, "syms": syms})
    assert min(a) > 14 and 0 not in a[30][0]                                                    # no funds; needs three weeks of history
    assert np.array_equal(a[30][0], b[30][0]) and np.array_equal(a[30][1], b[30][1], equal_nan=True)
