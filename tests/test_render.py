"""The page template renders with and without optional sections."""
import json
import re

import render
from helpers import ROOT


def test_template_has_placeholder_once():
    with open(f"{ROOT}/templates/dashboard.html") as fh:
        assert fh.read().count("__DATA__") == 1


def test_render_escapes_script_close():
    html = render.render_html({"updated": "2026-01-01T00:00:00+00:00", "stocks": [], "x": "</script><b>"})
    assert "__DATA__" not in html and "__FONT__" not in html and "</script><b>" not in html
    start = html.index("let DATA = ") + len("let DATA = ")
    json.loads(html[start:html.index(";\n", start)].replace("<\\/", "</"))


def test_every_element_the_script_uses_exists():
    with open(f"{ROOT}/templates/dashboard.html") as fh:
        page = fh.read()
    html, js = page.split("<script>\n", 1)
    ids = set(re.findall(r'id="([^"]+)"', html))
    assert len(ids) == len(re.findall(r' id="([^"]+)"', html)), "duplicate id"
    missing = {i for i in re.findall(r'\$\("([\w-]+)"\)', js) if i not in ids}
    missing |= {f"{p}{i}" for p in ("bt", "sw", "sm", "cr") for i in re.findall(r'\$\(P\+"(\w+)"\)', js) if p + i not in ids}
    assert not missing, missing
    assert html.count("<section") == html.count("</section>") and html.count("<div") == html.count("</div>")


def test_gain_curves_cover_every_bot_and_use_the_record_when_a_report_is_too_short():
    from datetime import datetime, timedelta, timezone
    import fetch_data as FD
    import small_swing as SW
    seen, old, load = [], SW.gain_curve, FD.journal.load
    SW.gain_curve = lambda books, now: seen.append(books) or [["t", 1.0]]
    day = lambda d, bot, gain: {"day": f"2026-12-{d}", "page": f"2026-12-{d}T21:10:00Z", "bot": bot, "gain": gain}
    FD.journal.load = lambda name: [day(22, "trending_5min", "4.5"), day(23, "trending_5min", "-1"), day(22, "account", ""), day(23, "options", "100"), day(23, "small", "7"), day(23, "small_5min", "-2")]
    now = datetime.now(timezone.utc)
    t = lambda days: (now - timedelta(days=days)).isoformat()
    try:
        p = {"bot": {"trades": [{"t0": t(1)}], "stats": {"trades": 90, "net_pnl": -3.0}, "positions": [{"managed": True, "t0": t(0), "upl": 1.0}]}, "small_swing": {"trades": []},
             "swing_bot": {"holdings": [{"sym": "SPY", "qty": 1, "t0": t(2)}], "trades": []}, "options_bot": {"stats": {"net_pnl": 10.0}, "books": [{"position": {"upl": 95.5}}, {}]}}
        out = FD.gain_curves(p)
        assert set(out) == {"small", "daily", "intraday", "options"} and [s[0]["positions"] for s in seen[1:]] == [[{"side": "long", "managed": True, "sym": "SPY", "qty": 1, "t0": p["swing_bot"]["holdings"][0]["t0"]}]]
        assert [y for _, y in out["intraday"]] == [4.5, -1.0, -2.0]     # its report holds 1 of 90 trades: one point a day, then the live value
        assert [y for _, y in out["options"]] == [100.0, 105.5]
        p["small_swing"]["positions"] = [{"managed": True, "t0": t(60), "upl": 3.0}]                 # older than price bars are worth
        assert [y for _, y in FD.gain_curves(p)["small"]] == [5.0, 3.0]
    finally:
        SW.gain_curve, FD.journal.load = old, load


def test_every_method_the_page_can_list_is_described():
    import swing
    import trader
    with open(f"{ROOT}/templates/dashboard.html") as fh:
        html = fh.read()
    info = html[html.index("const METHOD_INFO={"):html.index("const isBench")]
    missing = [k for k in [*trader.KEYS, *swing.SWING, "spy"] if not re.search(rf'\b{k}:"<b>', info)]
    assert not missing, missing
