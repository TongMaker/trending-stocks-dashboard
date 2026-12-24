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


def test_gain_curves_cover_each_stock_bot_and_skip_incomplete_reports():
    import fetch_data as FD
    import small_swing as SW
    seen, old = [], SW.gain_curve
    SW.gain_curve = lambda books, now: seen.append(books) or [["t", 1.0]]
    try:
        out = FD.gain_curves({"bot": {"trades": [{}], "stats": {"trades": 90}}, "small_swing": {"trades": []},
                              "swing_bot": {"holdings": [{"sym": "SPY", "qty": 1}], "trades": []}})
    finally:
        SW.gain_curve = old
    assert set(out) == {"small", "daily"}                       # the intraday report holds 1 of 90 trades
    assert seen[1][0]["positions"] == [{"side": "long", "managed": True, "sym": "SPY", "qty": 1}]


def test_every_method_the_page_can_list_is_described():
    import swing
    import trader
    with open(f"{ROOT}/templates/dashboard.html") as fh:
        html = fh.read()
    info = html[html.index("const METHOD_INFO={"):html.index("const isBench")]
    missing = [k for k in [*trader.KEYS, *swing.SWING, "spy"] if not re.search(rf'\b{k}:"<b>', info)]
    assert not missing, missing
