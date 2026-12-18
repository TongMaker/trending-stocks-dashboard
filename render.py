"""Render the dashboard: injects data into templates/dashboard.html and returns a self-contained index.html."""
import json, pathlib

TEMPLATE = pathlib.Path(__file__).parent / "templates" / "dashboard.html"


def render_html(payload: dict) -> str:
    # escape "</" so the JSON can never close the <script> tag
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)


if __name__ == "__main__":  # python render.py data.json out.html
    import sys
    pathlib.Path(sys.argv[2]).write_text(render_html(json.load(open(sys.argv[1]))), encoding="utf-8")
