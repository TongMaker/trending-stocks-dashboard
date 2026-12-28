"""The ranking that is only followed (tracked.py): rated like the study, with what was public the evening before, and every list once."""
import contextlib
import json
import os
import tempfile
from datetime import date, datetime, timedelta, timezone

import helpers  # noqa: F401  (puts the repo on sys.path)
import journal as J
import research_quality as Q
import tracked as T

DAYS = [d for i in range(120) if (d := date(2026, 9, 1) + timedelta(days=i)).weekday() < 5]
NAMES = [f"S{i}" for i in range(6)]
O = lambda y, m, d: date(y, m, d).toordinal()


def company(profit, filed, before=None):
    """A yearly report, and a corrected one filed later."""
    a, b, old = O(2025, 1, 1), O(2025, 12, 31), O(2026, 3, 1)
    rows = lambda v: [[a, b, v / 2 if before is None else before, old, 0, "USD"], [a, b, v, filed, 0, "USD"]]
    return {"facts": {"assets": [[b, b, 1000, old, 0, "USD"]], "sales": [], "income": rows(profit), "gross": rows(profit), "cost": [], "cash": rows(profit)}, "forms": []}


def test_rated_with_what_was_public_the_evening_before():
    last, d = DAYS[-2], DAYS[-1]
    closes = {s: {x: 10.0 for x in DAYS} for s in ["SPY", *NAMES]}
    D = {s: company(100 * i, last.toordinal()) for i, s in enumerate(NAMES[:5])}
    D["S0"] = company(900, d.toordinal(), before=-100)                                     # the great report comes on the day itself: too late
    D["S1"] = company(100, last.toordinal(), before=990)                                   # the best company until its corrected report
    want = {d: {s: date(2025, 6, 2) for s in NAMES}}
    r = T.ratings(want, closes, D)[d]
    assert r["known"] == last.isoformat() and r["quality"]["S5"] is None and "S5" not in r["out"]      # no numbers: neither good nor bad
    assert r["out"] == ["S0", "S1"], r                                                     # the lower third of five, by middle rank
    both = T.ratings({DAYS[-3]: want[d], **want}, closes, D)
    assert both[d] == r and both[DAYS[-3]]["out"] == ["S0", "S2"] and both[DAYS[-3]]["known"] == DAYS[-4].isoformat()      # an older day catches up without the newer reports


def test_every_list_is_rated_once():
    day = lambda d, names: {"day": d, "small": {"for": d, "all": {s: "2025-06-02" for s in names}, "ranking": [[s, 1.0] for s in names]}}
    asked, old = [], (J.ROOT, T.collect, T.now_utc)
    closes = {s: {x: 10.0 for x in DAYS} for s in ["SPY", *NAMES]}

    def collect(want, now):
        asked.append(sorted(want))
        return closes, {s: company(100 * i, O(2026, 11, 2)) for i, s in enumerate(NAMES)}
    with tempfile.TemporaryDirectory() as root:
        try:
            J.ROOT, T.collect, T.now_utc = root, collect, lambda: datetime(2026, 12, 30, 1, tzinfo=timezone.utc)
            rows = [day("2026-12-24", NAMES), day("2026-12-26", NAMES), day("2026-12-28", NAMES), {"day": "2026-12-27", "small": {"for": "2026-12-27", "ranking": []}}]
            J.write(os.path.join(root, "2026-12", "decisions.jsonl"), "\n".join(map(json.dumps, rows)) + "\n")
            with contextlib.redirect_stdout(None):
                T.main()
                T.main()
            assert asked == [[date(2026, 12, 28)]]                                         # not the starting day, no weekend, nothing twice
            r = T.rated()
            assert list(r) == [date(2026, 12, 28)] and set(r[date(2026, 12, 28)]["quality"]) == set(NAMES) and len(r[date(2026, 12, 28)]["out"]) == 2
        finally:
            J.ROOT, T.collect, T.now_utc = old


def test_strong_keeps_two_thirds_and_the_unknown():
    import numpy as np
    q = np.array([[10.0, 20, 30, 40, 50, 60, np.nan, 5]])
    ok = np.array([[True] * 7 + [False]])
    assert Q.strong(q, ok)[0, :7].tolist() == [False, False, True, True, True, True, True]
