"""Render the dashboard: puts styles, scripts, font and data into one self-contained index.html.

templates/dashboard.html is the frame, page.css the styles, js/*.js the scripts (joined in the order of SCRIPTS)."""
import base64
import json
import pathlib

DIR = pathlib.Path(__file__).parent / "templates"
SCRIPTS = ("core", "charts", "market", "trading", "options", "strategies", "app")


def template() -> str:
    """The page without font and data."""
    read = lambda name: (DIR / name).read_text(encoding="utf-8").strip()
    return read("dashboard.html").replace("__CSS__", read("page.css")).replace("__JS__", "\n".join(read(f"js/{s}.js") for s in SCRIPTS))


def render_html(payload: dict) -> str:
    font = base64.b64encode((DIR / "fonts" / "geist-latin.woff2").read_bytes()).decode()
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")          # the data can never close the <script> tag
    return template().replace("__FONT__", font).replace("__DATA__", data)


if __name__ == "__main__":  # python render.py data.json out.html
    import sys
    pathlib.Path(sys.argv[2]).write_text(render_html(json.load(open(sys.argv[1]))), encoding="utf-8")
