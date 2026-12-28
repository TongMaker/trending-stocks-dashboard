"""Company accounts as ranking parts (research_quality.py): only what was filed counts, and the arithmetic is right."""
from datetime import date, timedelta

import numpy as np

import helpers  # noqa: F401  (puts the repo on sys.path)
import research_quality as Q

D = lambda y, m, d: date(y, m, d).toordinal()


def rows(*r, unit="USD", n=0):
    return [[a, b, v, f, n, unit] for a, b, v, f in r]


def company():
    """Year 2023 and the first quarters of 2023 and 2024."""
    y, q1, q0 = (D(2023, 1, 1), D(2023, 12, 31)), (D(2024, 1, 1), D(2024, 3, 31)), (D(2023, 1, 1), D(2023, 3, 31))
    k, t = D(2024, 3, 1), D(2024, 5, 10)
    flow = lambda full, now, before: rows((*y, full, k), (*q1, now, t), (*q0, before, t))
    return {"assets": rows((y[1], y[1], 1000, k), (q1[1], q1[1], 2000, t)), "sales": flow(400, 150, 100), "income": flow(-40, 20, -10),
            "gross": [], "cost": flow(100, 50, 25), "cash": flow(80, 30, 10)}, k, t


def test_numbers_count_from_the_day_they_were_filed():
    F, k, t = company()
    assert Q.snapshot(F, k - 1) == ({}, 0)
    old, new = Q.snapshot(F, t - 1)[0], Q.snapshot(F, t)[0]
    assert old == {"roa": -0.04, "gpa": 0.3, "cash": 0.08}                              # the year alone: nothing to compare with yet
    assert abs(new["roa"] - (-40 + 20 + 10) / 2000) < 1e-12 and abs(new["cash"] - (80 + 30 - 10) / 2000) < 1e-12
    assert abs(new["gpa"] - ((400 + 150 - 100) - (100 + 50 - 25)) / 2000) < 1e-12        # sales minus cost where no gross profit is reported
    assert new["growth"] == 0.5 and abs(new["turn"] - 30 * 365 / 91 / 2000) < 1e-12
    assert Q.snapshot(F, D(2024, 3, 31) + Q.OLD + 1) == ({}, 0)                          # numbers that old no longer count


def test_corrections_currencies_and_short_histories():
    F, k, t = company()
    F["income"] += rows((D(2024, 1, 1), D(2024, 3, 31), 50, t + 20))
    assert Q.snapshot(F, t + 19)[0]["turn"] < Q.snapshot(F, t + 20)[0]["turn"]           # a corrected report replaces the first one, but only from then on
    F["assets"] += rows((D(2024, 3, 31), D(2024, 3, 31), 9, t), unit="EUR")              # a translation beside the real books
    assert Q.snapshot(F, t)[0]["cash"] == 0.05
    young = {**{k: [] for k in Q.CONCEPTS}, "assets": rows((t - 40, t - 40, 100, t)), "income": rows((t - 220, t - 40, -10, t))}
    v = Q.snapshot(young, t)[0]
    assert abs(v["roa"] + 10 * 365 / 181 / 100) < 1e-12 and "turn" not in v              # half a year only: scaled to a year


def test_parts_on_the_calendar():
    days = np.array([D(2024, 1, 1) + i for i in range(500) if (date(2024, 1, 1) + timedelta(days=i)).weekday() < 5])
    C = np.full((len(days), 2), 10.0)
    at = int(np.searchsorted(days, D(2024, 6, 12)))
    C[at:, 0] = 12.0                                                                     # jumps 20% on the day after the evening report
    P = {"days": days, "C": C, "syms": np.array(["AAA", "BBB"]), "first": np.array([D(2024, 1, 1)] * 2), "bench": {"SPY": (None, np.full(len(days), 100.0))}}
    F, k, t = company()
    X = Q.raw_parts(P, {"AAA": {"facts": F, "forms": [["424B4", "2024-01-03", "", ""], ["424B5", "2024-08-01", "", ""], ["8-K", "2024-06-11", "2024-06-11T20:30:00.000Z", "2.02"]]}})
    row = lambda d: int(np.searchsorted(days, d))
    assert all(np.isnan(x[:, 1]).all() for x in X.values())
    assert np.isnan(X["roa"][row(k) - 1, 0]) and X["roa"][row(k), 0] == -0.04
    assert X["noissue"][row(D(2024, 2, 1)), 0] == 1 and X["noissue"][row(D(2024, 8, 1)) - 1, 0] == 1 and X["noissue"][row(D(2024, 8, 1)), 0] == 0
    assert X["noissue"][row(D(2025, 2, 3)), 0] == 1                                      # half a year later it is forgotten
    e = X["ear"][:, 0]
    assert np.isnan(e[at]) and abs(e[at + 1] - 0.2) < 1e-12 and np.isfinite(e).sum() == 63    # 16:30 in New York: the next session reacts, known one day later


def test_names_evidence_and_groups():
    assert Q.plain("Reddit, Inc. Class A Common Stock") == Q.plain("REDDIT INC") == "REDDIT"
    assert Q.plain("Birkenstock Holding plc Ordinary Shares") == Q.plain("Birkenstock Holding plc /ADR/") == "BIRKENSTOCK HOLDING"
    f = D(2024, 3, 1)
    assert Q.evidence([["8-A12B", "2024-03-15", "", ""], ["10-Q", "2024-05-15", "", ""]], f, False) == 5
    assert Q.evidence([["10-Q", "2021-05-15", "", ""]], f, False) == 0 and Q.evidence([["10-Q", "2021-05-15", "", ""]], f, True) == 2
    r = Q.capped(np.array([[0, 1, 2, 3, 4, -1]]), np.array(["28", "28", "28", "73", ""]), 3, 2)
    assert r.tolist() == [[0, 1, 3, 2, 4, -1]]
    ok = np.ones((1, 4), bool)
    q = Q.quality({"a": np.array([[1.0, 2, 3, np.nan]]), "b": np.array([[1.0, 2, 3, np.nan]]), "c": np.array([[3.0, 2, np.nan, 1]])}, ok)
    assert np.isfinite(q).tolist() == [[True, True, False, False]] and q[0, 1] >= q[0, 0]
