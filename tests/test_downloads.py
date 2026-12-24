"""Long downloads: steady pace, refused requests are asked again, and nothing is ever left out silently."""
import helpers  # noqa: F401  (puts the repo on sys.path)
import alpaca_api as A
import small_caps as SC


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def time(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def with_answers(answer, fn):
    clock, keep = Clock(), (A.call, A.time, A._next[0])
    A.call, A.time, A._next[0] = answer, clock, 0.0
    try:
        return fn(clock)
    finally:
        A.call, A.time, A._next[0] = keep


def test_refused_requests_are_asked_again_and_the_pace_is_kept():
    asked = []

    def answer(method, url, body=None, retries=3):
        asked.append(url)
        if len(asked) in (2, 3):
            raise A.AlpacaError(429, "too many requests")
        return {"bars": {"AAA": [{"t": len(asked)}]}, "next_page_token": "p2" if len(asked) == 1 else None}

    def story(clock):
        got = A.bars(["AAA"], "1Day", "2026-01-01", long=True)
        assert got == {"AAA": [{"t": 1}, {"t": 4}]} and "page_token=p2" in asked[3]
        assert sum(clock.slept) >= 30                                      # 10 and 20 seconds after the two refusals
        t, n = clock.t, len(asked)
        for _ in range(140):
            A.bars(["AAA"], "1Day", "2026-01-01", long=True)
        assert len(asked) - n == 140 and 55 <= clock.t - t <= 62            # 140 requests a minute
    with_answers(answer, story)


def test_a_download_is_complete_or_fails():
    for status, tries in ((429, 8), (400, 1)):
        asked = []

        def answer(method, url, body=None, retries=3):
            asked.append(url)
            if "S250" in url:
                raise A.AlpacaError(status, "no")
            return {"bars": {"S1": [{"t": "2026-01-02"}]}}

        def story(clock):
            try:
                SC.chunked_bars([f"S{i}" for i in range(400)], "1Day", "2026-01-01")
                raise AssertionError("200 companies were left out without a word")
            except A.AlpacaError as e:
                assert e.status == status
        with_answers(answer, story)
        assert len(asked) == 1 + tries
