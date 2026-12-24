"""The page is put together completely, and its parts fit each other."""
import json
import re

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
