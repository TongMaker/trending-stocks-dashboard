"""The page is put together completely, and its parts fit each other."""
import json
import os
import re
import sys
import types
from unittest import mock

import helpers  # noqa: F401  (puts the repo on sys.path)
import render


def test_placeholders_are_filled():
    page = render.template()
    assert page.count("__DATA__") == page.count("__FONT__") == 1 and "__CSS__" not in page and "__JS__" not in page


def test_render_escapes_script_close():
    html = render.render_html({"updated": "2026-01-01T00:00:00+00:00", "x": "</script><b>"})
    assert "__DATA__" not in html and "__FONT__" not in html and "</script><b>" not in html
    start = html.index("let DATA = ") + len("let DATA = ")
    json.loads(html[start:html.index(";\n", start)].replace("<\\/", "</"))


def test_every_element_the_script_uses_exists():
    html, js = render.template().split("<script>\n", 1)
    ids = re.findall(r' id="([^"]+)"', html)
    assert len(set(ids)) == len(ids), "duplicate id"
    missing = {i for i in re.findall(r'\$\("([\w-]+)"\)', js) if i not in ids}
    assert not missing, missing
    assert html.count("<div") == html.count("</div>")


def test_every_script_file_is_joined():
    assert {p.stem for p in (render.DIR / "js").glob("*.js")} == set(render.SCRIPTS)


def test_every_method_the_page_can_list_is_described():
    import swing
    import trader
    page = render.template()
    info = page[page.index("const METHOD_INFO={"):page.index("const SMALL_TXT")]
    missing = [k for k in [*trader.KEYS, *swing.SWING, "spy"] if not re.search(rf'\b{k}:"<b>', info)]
    assert not missing, missing


def test_the_guide_button_opens_a_file_that_goes_online_with_the_page():
    import fetch_data
    sent = {}
    hub = types.ModuleType("huggingface_hub")
    hub.CommitOperationAdd = lambda path, data: (path, data)
    hub.HfApi = lambda: types.SimpleNamespace(create_commit=lambda operations, **k: sent.update(operations))
    page = {"updated": "2026-01-01T00:00:00+00:00", "market": {"trend": {"stocks": [{}] * 5}}}
    with mock.patch.dict(sys.modules, huggingface_hub=hub), mock.patch.object(fetch_data, "collect", lambda: page):
        fetch_data.main()
    name = re.search(r'id="guide" href="([\w.-]+)', render.template()).group(1)
    assert set(sent) == {"index.html", "data.json", name} and render.template().count(name) == 2      # the button, and the link that follows the theme
    sys.path.insert(0, os.path.join(render.DIR.parent, "guide"))
    import build
    with open(sent[name], encoding="utf-8") as f:
        assert f.read() == build.build(), "run guide/build.py: the page is older than its parts"
