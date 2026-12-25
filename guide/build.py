"""Puts the explanation page together: page.html + page.css + the dashboard's font + js/*.js + data.json -> how-it-works.html (one file, works offline).

    python3 guide/build.py                       (data.json is made by data.py)"""
import base64
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ("base", "start", "bots", "five", "test", "rest")                    # rest.js starts the page, so it is last


def read(*path):
    with open(os.path.join(HERE, *path), encoding="utf-8") as f:
        return f.read()


def build():
    with open(os.path.join(HERE, "..", "templates", "fonts", "geist-latin.woff2"), "rb") as f:
        font = base64.b64encode(f.read()).decode()
    parts = {"__CSS__": read("page.css").replace("__FONT__", font), "__DATA__": read("data.json").strip().replace("</", "<\\/"),
             "__JS__": "{\n" + "\n".join(read("js", f + ".js") for f in FILES) + "}"}
    page = read("page.html")
    for key, text in parts.items():
        assert page.count(key) == 1, key
        page = page.replace(key, text)
    return page


if __name__ == "__main__":
    out = os.path.join(HERE, "how-it-works.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(build())
    print(f"{out}: {os.path.getsize(out) / 1024:.0f} KB")
