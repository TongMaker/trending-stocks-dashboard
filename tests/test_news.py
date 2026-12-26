"""news.py: what counts as news, how it is read, faded and compared (no network)."""
import numpy as np

import news as N

KINDS = [("NVDA", "Is Now the Time to Buy Plug Power?", "other company"), ("PFE", "Pfizer Falls 4% on Soft 2027 Outlook: CEO Sees Growth", "price report"),
         ("TSLA", "Tesla deliveries fall 8% in second quarter, missing estimates", "news"), ("BA", "Boeing shares slide despite 200-plane China deal", "price report"),
         ("AAPL", "Apple (AAPL) Declines More Than Market: Some Information for Investors", "price report"), ("TSLA", "Tesla: Finally, Time To Say Enough Is Enough", "opinion"),
         ("CRM", "Salesforce, Inc. (CRM) is Attracting Investor Attention: Here is What You Should Know", "opinion"), ("GS", "Goldman Sachs Raises Price Target on Nvidia to $300", "as analyst"),
         ("GS", "Barclays Raises Goldman Sachs Price Target to $900", "news"), ("NVDA", "Goldman Sachs Raises Price Target on Nvidia to $300", "news"), ("JNJ", "Johnson & Johnson reaches $5.5 billion baby powder settlement", "news")]
TONES = [("Citigroup Maintains Buy on Walmart, Lowers Price Target to $132", 0.99, -1, "rating"), ("HSBC Downgrades Nike to Hold", 0.0, -1, "rating"), ("TD Cowen Initiates Coverage of Adobe at Buy", 0.0, 1, "rating"),
         ("Rosenblatt Reiterates Neutral on Apple", 0.9, 0, "rating"), ("Apple sued by Justice Department over monopoly claims", 0.0, -1, "legal"), ("Google wins dismissal of antitrust lawsuit", 0.8, 1, "legal"),
         ("Merck statement on investigational programs", 0.0, 0, "other"), ("Salesforce opens new tower", 0.0, 0, "other"), ("Costco sales rise 7% in May", 0.9, 1, "results")]


def test_only_events_about_the_company_count():
    for sym, text, want in KINDS:
        assert N.kind(sym, text) == want, (sym, text, N.kind(sym, text))


def test_ratings_and_legal_trouble_are_read_by_rule():
    for text, model, want, what in TONES:
        tone, kind = N.tone_of(text, model)
        assert ((tone > 0.3) - (tone < -0.3), kind) == (want, what), (text, tone, kind)


def test_a_headline_counts_only_after_its_release_and_fades():
    rows = [[1, 10_000, "Apple signs chip deal with Intel", "x", "AAPL", 0.8], [2, 10_600, "Apple signs a chip deal with Intel", "x", "AAPL", 0.8], [3, 10_000, "Tesla and Apple settle patent case", "x", "TSLA", 0.5]]
    w = N.weigh(rows, ["AAPL", "TSLA"])
    assert w["AAPL"][0][1] == 1 and w["AAPL"][1][1] == 0, w                               # the repeat has nothing new
    assert w["TSLA"][0][1] == 0.5                                                        # two of our companies: half each
    flow = N.News(w, ["AAPL", "TSLA"])
    assert flow.sums("AAPL", 10_000 + N.DELAY - 1, 1) == (0.0, 0.0)
    now, later = flow.sums("AAPL", 10_000 + N.DELAY, 1)[0], flow.sums("AAPL", 13_600 + N.DELAY, 1)[0]
    assert abs(now - 0.8) < 1e-9 and abs(later - 0.4) < 1e-9


def test_relative_news_uses_only_earlier_sessions():
    rng = np.random.default_rng(1)
    p, a = rng.normal(0, 1, (60, 5)), rng.random((60, 5)) + 0.1
    news, att = N.relative(p, a, 2)
    assert (news[:10] == 0).all() and np.abs(news).max() <= 1 and news[10:].std() > 0
    q, b = p.copy(), a.copy()
    q[40:], b[40:] = 9 * q[40:], 9 * b[40:]                                              # another future changes nothing before it
    n2, a2 = N.relative(q, b, 2)
    assert np.allclose(news[:40], n2[:40]) and np.allclose(att[:40], a2[:40])


def test_walks_back_through_a_period_with_more_items_than_one_answer():
    from datetime import date
    day = lambda d: 1_767_225_600 + (d - 1) * 86_400                                     # d-th of January 2026, 00:00 UTC
    items = [{"id": 10 * d + i, "datetime": day(d) + 3600 * i, "headline": f"h{d}{i}", "source": "x"} for d in range(1, 9) for i in range(3)]
    old = N.ask
    N.ask = lambda sym, a, b: sorted((x for x in items if day(a.day) <= x["datetime"] < day(b.day) + 86_400), key=lambda x: -x["datetime"])[:5]
    try:
        rows, cut = N.fetch("AAPL", date(2026, 1, 1), date(2026, 1, 8))
    finally:
        N.ask = old
    assert len(rows) == len(items) and cut == 0 and rows == sorted(rows, key=lambda r: r[1])


def test_the_live_factor_is_the_number_of_the_study():
    import random
    from datetime import date, timedelta
    rnd, days = random.Random(3), [date(2026, 11, 2) + timedelta(days=i) for i in range(40) if (date(2026, 11, 2) + timedelta(days=i)).weekday() < 5]
    rows = sorted([[i, N.at(rnd.choice(days), rnd.randrange(6, 20), rnd.randrange(60)), f"{rnd.choice(['Apple', 'Tesla', 'Nvidia', 'Boeing'])} signs deal {rnd.random()}", "x", "", rnd.uniform(-1, 1)] for i in range(900)], key=lambda r: r[1])
    for r in rows:
        r[4] = next(s for s, p in N.IS.items() if p.search(r[2]))
    names = list(N.NAMES)
    study = N.relative(*N.News(N.weigh(rows, names), names).table([N.at(d, *hm) for d in days for hm in N.GRID], N.H), len(N.GRID))[0]
    for k, slot in ((-1, 0), (-1, 40), (-3, 77)):
        now = N.at(days[k], *N.GRID[slot])
        live = N.values([r for r in rows if r[1] <= now], days[:k], now)            # only what is out by then
        assert np.allclose([live[s] for s in names], study[(len(days) + k) * len(N.GRID) + slot], atol=6e-4)
    assert max(abs(v) for v in live.values()) > 0.3


def test_a_round_loads_what_is_missing_and_goes_on_from_there():
    import os
    import tempfile
    from datetime import datetime, timezone

    import alpaca_api as A
    os.chdir(tempfile.mkdtemp())
    now, asked, read = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc), [], []
    saved = N.fetch, N.tones, N.now_utc, A.trade, N.GAP
    N.fetch = lambda s, a, b: (asked.append((s, a, b)) or ([[k, now.timestamp() - 3600 * k, f"Apple signs deal {k} {'abcdefghij'[k % 10] * 5}{k}", "x", s] for k in range(1, 700, 7)] if s == "AAPL" and a < b else []), 0)
    N.tones = lambda texts: read.append(len(texts)) or [0.9] * len(texts)
    N.now_utc = lambda: now
    A.trade = lambda method, path: [{"date": f"2026-12-{d:02d}"} for d in (1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 21, 22, 23)]
    try:
        N.refresh()
        assert {a for _, a, _ in asked} == {(now - N.timedelta(days=N.KEEP)).date()} and read == [100]
        first = N.read_run("news")
        assert first["news"]["AAPL"] > 0.3 and N.against("AAPL", "short", now)[0] and N.against("AAPL", "long", now) == (None, first["news"]["AAPL"])
        asked.clear()
        N.refresh()
        assert {a for _, a, _ in asked} == {now.date()} and read == [100], "only today is asked again, and nothing read twice"
        assert N.read_run("news")["news"] == first["news"]
        assert N.against("AAPL", "long", now + N.timedelta(minutes=31))[0] == "news not read yet"
    finally:
        N.fetch, N.tones, N.now_utc, A.trade, N.GAP = saved


def test_every_stock_of_the_list_has_its_name():
    import picks
    assert set(N.NAMES) == set(picks.UNIVERSE)
