"""intraday_data.py: the 5-minute history of the mathematical study (lists without hindsight, right slot for every bar, short days, price gaps)."""
from datetime import date

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import alpaca_api as A
    import intraday_data as I


def test_bars_land_in_their_slot_summer_winter_and_on_short_days():
    if np is None:
        return
    bar = lambda t, p: {"t": t, "o": p, "h": p + 1, "l": p - 1, "c": p + .5, "v": 10}
    x = I.slots(date(2026, 7, 1), [bar("2026-07-01T13:30:00Z", 5), bar("2026-07-01T19:55:00Z", 7), bar("2026-07-01T20:00:00Z", 9), bar("2026-07-01T13:25:00Z", 9)], 78)
    assert x[0, 0] == 5 and x[3, 77] == 7.5 and np.isfinite(x[3]).sum() == 2                  # summer time: 09:30 ET = 13:30 UTC
    x = I.slots(date(2026, 1, 2), [bar("2026-01-02T14:30:00Z", 5), bar("2026-01-02T13:30:00Z", 9)], 78)
    assert x[0, 0] == 5 and np.isfinite(x[3]).sum() == 1                                       # winter time: 14:30 UTC
    x = I.slots(date(2026, 12, 24), [bar("2026-12-24T17:55:00Z", 5), bar("2026-12-24T18:00:00Z", 9)], 42)
    assert x[0, 41] == 5 and np.isfinite(x[3]).sum() == 1                                      # closes at 13:00: later trades are after hours
    assert I.utc(date(2026, 12, 24), 570, 3) == "2026-12-24T14:30:03Z"


def test_lists_are_made_before_the_month_begins():
    if np is None:
        return
    days = [date(2026, 1, 29), date(2026, 1, 30), date(2026, 2, 2), date(2026, 2, 27), date(2026, 3, 2)]
    P = {"days": np.array([d.toordinal() for d in days]), "syms": np.array(["A", "B", "C"]),
         "dv": np.array([[1, 2, 3], [3, 2, 1], [1, 2, 3], [1, 3, 2], [9, 1, 1]], float),
         "group": {"active": np.ones((5, 3), bool), "new": np.array([[0, 0, 1]] * 5, bool)}}
    L = I.monthly(P)
    assert L[2026, 2] == {"trend": ["A", "B", "C"], "small": ["C"]}                             # by the values of Jan 30, not of February
    assert L[2026, 3]["trend"] == ["B", "C", "A"] and (2026, 1) not in L


def test_price_gap_is_the_median_over_all_pages():
    if np is None:
        return
    pages = [{"quotes": {"X": [{"bp": 99.0, "ap": 101.0}, {"bp": 0, "ap": 5}]}, "next_page_token": "2"}, {"quotes": {"X": [{"bp": 100.0, "ap": 100.0}, {"bp": 98.0, "ap": 102.0}], "Y": None}}]
    old, A.patient = A.patient, lambda url: pages.pop(0)
    try:
        assert I.gaps(["X", "Y"], "a", "b") == {"X": 100.0}
    finally:
        A.patient = old
