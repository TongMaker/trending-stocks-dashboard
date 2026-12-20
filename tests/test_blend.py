"""Best daily model (blend.py): no look-ahead, fixed weights reproduce a method, switching is charged."""
from datetime import date

from helpers import sessions  # noqa: I001  (puts the repo on sys.path)
import blend as B

CAL = sessions(date(2025, 6, 2), date(2026, 12, 18))


def _res(daily):
    """Fake engine result: equity path from a {date: return} function."""
    e, curve = 100_000.0, []
    for d in CAL:
        e *= 1 + daily(d)
        curve.append((d.isoformat(), e))
    return {"trades": [], "curve": curve, "capital": 100_000.0, "costs": {"impact": 0.0, "fees": 0.0}}


def _results():
    # "a" earns in 2025 and loses in 2026, "b" the reverse, "c" is flat
    wig = lambda d: 0.0005 * (-1) ** d.day             # a little noise so Sharpe is defined
    return {"a": _res(lambda d: (0.002 if d.year == 2025 else -0.002) + wig(d)),
            "b": _res(lambda d: (-0.001 if d.year == 2025 else 0.002) + wig(d)),
            "c": _res(lambda d: wig(d) - 0.0001)}


def test_fixed_single_weight_reproduces_the_method():
    res = _results()
    out = B.blend(res, {"kind": "fixed", "w": {"a": 1.0}}, CAL, CAL[0], CAL[-1])
    first = out["curve"][0][1]
    # only the first month's entry is charged; afterwards the curve follows method "a" exactly
    assert abs(first - 100_000 * (1 - B.Costs().impact) * (1.002 + 0.0005 * (-1) ** CAL[0].day)) < 1e-6
    assert abs(out["curve"][-1][1] / first - res["a"]["curve"][-1][1] / res["a"]["curve"][0][1]) < 1e-9
    assert abs(sum(t["pnl"] for t in out["trades"]) - (out["curve"][-1][1] - 100_000)) < 1e-6


def test_top_rule_switches_after_the_fact_and_pays_for_it():
    rule = {"kind": "top", "n": 1, "lookback": 21}
    out = B.blend(_results(), rule, CAL, CAL[0], CAL[-1])
    months = {t["t0"][:7]: t["weights"] for t in out["trades"]}
    assert months["2025-06"] == {}                       # not enough history yet -> cash
    assert months["2025-12"] == {"a": 1.0}
    assert months["2026-01"] == {"a": 1.0}               # decided on Dec 31: 2026 not seen yet
    assert months["2026-03"] == {"b": 1.0}
    assert out["costs"]["impact"] > 0
    # a method with a losing lookback is never held: "c" (slightly negative) neither
    assert all("c" not in w for w in months.values())


def test_weights_use_only_past_returns():
    res = _results()
    rets = {k: B.returns(r["curve"], r["capital"]) for k, r in res.items()}
    rule = {"kind": "core+top", "core": {"c": 0.5}, "n": 1, "lookback": 21}
    asof = date(2025, 12, 31)
    w = B.weights(rule, rets, asof, CAL)
    assert w == {"c": 0.5, "a": 0.5}
    # changing returns after `asof` must not change the decision
    rets["b"] = {d: (0.05 if d > asof else r) for d, r in rets["b"].items()}
    assert B.weights(rule, rets, asof, CAL) == w


def test_window_rebases():
    out = B.blend(_results(), {"kind": "fixed", "w": {"b": 1.0}}, CAL, CAL[0], CAL[-1])
    w = B.window(out, date(2026, 1, 1), CAL[-1])
    assert w["curve"][0][0] >= "2026-01-01"
    d0 = date.fromisoformat(w["curve"][0][0])
    assert abs(w["curve"][0][1] / 100_000 - (1.002 + 0.0005 * (-1) ** d0.day)) < 1e-6   # first 2026 day: +0.2% from the re-based start
