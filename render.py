"""Render the dashboard: injects data and the font into templates/dashboard.html and returns a self-contained index.html."""
import base64, json, pathlib

TEMPLATE = pathlib.Path(__file__).parent / "templates" / "dashboard.html"
FONT = TEMPLATE.parent / "fonts" / "geist-latin.woff2"


def render_html(payload: dict) -> str:
    # escape "</" so the JSON can never close the <script> tag
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("__FONT__", base64.b64encode(FONT.read_bytes()).decode())
    return page.replace("__DATA__", data)


if __name__ == "__main__":  # python render.py data.json out.html
    import sys
    pathlib.Path(sys.argv[2]).write_text(render_html(json.load(open(sys.argv[1]))), encoding="utf-8")
