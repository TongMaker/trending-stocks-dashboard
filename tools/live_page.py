"""The published page's data, opened here: checks a template against what is really live (the sandbox cannot reach the Space).

  research.yml mode live_page          prints the public data.json into the log (`--print`; no token, so nothing private can get there)
  python tools/live_page.py OUT.html   renders the working copy's template with the data of the latest finished live_page run,
                                       and OUT_start.html: the same without the reports that are missing right after a restart
"""
import base64
import gzip
import io
import json
import os
import re
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
URL = "https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard/resolve/main/data.json"


def show():
    raw = urllib.request.urlopen(URL, timeout=60).read()
    json.loads(raw)
    text = base64.b64encode(gzip.compress(raw)).decode()
    for i in range(0, len(text), 4000):
        print("PAGE", text[i:i + 4000])
    print(f"{len(raw):,} bytes, {len(text):,} characters")


def first_page(p):
    """The same page as it is published right after a start: no reports of the bots, no small companies and no tests of the day yet."""
    late = ("small_caps", "bots", "curves", "account")
    return {**{k: v for k, v in p.items() if k not in late}, "market": {"trend": p["market"]["trend"]}, "tests": {k: p["tests"][k] for k in ("small", "crypto")}}


def main(out):
    import render
    from run_log import REPO, gh
    runs = gh(f"repos/{REPO}/actions/workflows/research.yml/runs?per_page=20&status=success")["workflow_runs"]
    for r in runs:
        z = zipfile.ZipFile(io.BytesIO(gh(f"repos/{REPO}/actions/runs/{r['id']}/logs", raw=True)))
        log = "\n".join(z.read(n).decode(errors="replace") for n in sorted(z.namelist()) if n.endswith(".txt") and "/" not in n)
        parts = re.findall(r"^\S+Z PAGE (\S+)\s*$", log, re.M)
        if parts:
            data = json.loads(gzip.decompress(base64.b64decode("".join(parts))))
            with open(out, "w") as fh:
                fh.write(render.render_html(data))
            with open(out.replace(".html", "_start.html"), "w") as fh:
                fh.write(render.render_html(first_page(data)))
            print(f"wrote {out}: page data of {data['updated']} (run {r['id']})")
            return
    sys.exit("no finished live_page run found")


if __name__ == "__main__":
    show() if sys.argv[1:] == ["--print"] else main(sys.argv[1])
