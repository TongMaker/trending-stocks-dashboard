"""The page template renders with and without optional sections."""
import json

import render
from helpers import ROOT


def test_template_has_placeholder_once():
    with open(f"{ROOT}/templates/dashboard.html") as fh:
        assert fh.read().count("__DATA__") == 1


def test_render_escapes_script_close():
    html = render.render_html({"updated": "2026-01-01T00:00:00+00:00", "stocks": [], "x": "</script><b>"})
    assert "__DATA__" not in html and "</script><b>" not in html
    start = html.index("let DATA = ") + len("let DATA = ")
    json.loads(html[start:html.index(";\n", start)].replace("<\\/", "</"))
