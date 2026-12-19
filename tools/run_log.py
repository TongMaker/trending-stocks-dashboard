"""Fetch a GitHub Actions run log and print only the lines that matter (saves reading whole logs).

  python tools/run_log.py                       # latest run of update.yml
  python tools/run_log.py research.yml          # latest run of a workflow
  python tools/run_log.py 50449862375           # a specific run id
  python tools/run_log.py research.yml --table  # walk-forward RESULT lines as a table
  python tools/run_log.py update.yml --grep 'swing|error'
Needs the `gh` CLI (authenticated). Repo defaults to TongMaker/trending-stocks-dashboard (override: GH_REPO).
"""
import io
import json
import os
import re
import subprocess
import sys
import zipfile

REPO = os.environ.get("GH_REPO", "TongMaker/trending-stocks-dashboard")
KEY = r"trades, net|BEST|^== |bot status|swing bot|uploaded|backtest done|reusing|fetched|daily bars|^bars |SPY buy|Traceback|Error|failed|\[entry\]|\[exit\]|\[cancel\]"


def gh(path, raw=False):
    out = subprocess.run(["gh", "api", path], capture_output=True, check=True).stdout
    return out if raw else json.loads(out)


def main(argv):
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--grep")]
    target = pos[0] if pos else "update.yml"
    if target.isdigit():
        run = gh(f"repos/{REPO}/actions/runs/{target}")
    else:
        run = gh(f"repos/{REPO}/actions/workflows/{target}/runs?per_page=1")["workflow_runs"][0]
    print(f"run {run['id']} · {run['name']} · {run['status']}/{run['conclusion']} · {run['head_sha'][:7]} · {run['created_at']}")
    if run["status"] != "completed":
        return
    z = zipfile.ZipFile(io.BytesIO(gh(f"repos/{REPO}/actions/runs/{run['id']}/logs", raw=True)))
    lines = []
    for name in sorted(z.namelist()):
        if name.endswith(".txt") and "/" not in name.strip("/"):      # top-level step logs only (no duplicates)
            lines += [re.sub(r"^\S+Z ", "", l) for l in z.read(name).decode(errors="replace").splitlines()]
    if "--table" in argv:
        rows, seen = [json.loads(l[7:]) for l in lines if l.startswith("RESULT ")], set()
        f = lambda v: "—" if v is None else f"{v:.2f}"
        print(f"{'method':9} {'variant':28} | {'IS n':>5} {'IS net':>7} {'IS shp':>6} | {'OOS n':>5} {'OOS net':>7} {'OOS shp':>7} {'OOS DD':>7}")
        for r in rows:
            k = (r["method"], r["variant"])
            if k in seen:
                continue
            seen.add(k)
            i, o = r["is"], r["oos"]
            print(f"{r['method']:9} {r['variant'][:28]:28} | {i['trades']:5} {i['total_return']*100:+6.2f}% {f(i['sharpe']):>6} | "
                  f"{o['trades']:5} {o['total_return']*100:+6.2f}% {f(o['sharpe']):>7} {o['max_drawdown']*100:+6.2f}%")
    pat = re.compile(argv[argv.index("--grep") + 1] if "--grep" in argv else KEY)
    for l in dict.fromkeys(l for l in lines if pat.search(l) and not l.startswith(("RESULT ", "SUMMARY "))):
        print(l[:240])


if __name__ == "__main__":
    main(sys.argv[1:])
