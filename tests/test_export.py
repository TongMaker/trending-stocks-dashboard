"""Strategies tab: the exported small-company and crypto histories have what renderBT needs and add up."""
import json
import os
import re
from datetime import date, timedelta

import helpers  # noqa: F401  (puts the repo on sys.path)
import export_backtests as E

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_pack_adds_up():
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(60)]
    rets = [0.01 if i % 2 else -0.005 for i in range(60)]
    split = {"is": (days[0], days[29]), "oos": (days[30], days[-1])}
    x = E.pack("k", "Name", "N", days, rets, [(days[3], 50.0), (days[40], -20.0)], 12.0, 0.2, split, 252)
    a, b, m = x["split"]["is"]["base"], x["split"]["oos"]["base"], x["metrics"]
    assert abs((1 + a["total_return"]) * (1 + b["total_return"]) - 1 - m["total_return"]) < 1e-4
    assert (a["trades"], b["trades"], m["profit_factor"], m["win_rate"]) == (1, 1, 2.5, 0.5)
    assert days[30].isoformat() in x["curve"]["d"] and x["curve"]["d"][-1] == days[-1].isoformat()      # split marker, last day
    assert abs(x["curve"]["e"][-1] / E.CAPITAL - 1 - m["total_return"]) < 1e-4


def test_committed_histories_match_the_page():
    html = open(os.path.join(ROOT, "templates", "dashboard.html")).read()
    for name, bench in (("small", "spy"), ("crypto", "btc")):
        T = json.load(open(os.path.join(ROOT, "data", f"bt_{name}.json")))
        assert T["strategies"][-1]["key"] == bench and sum(s["live"] for s in T["strategies"]) <= 1
        block = html[html.index(f"const {name.upper()}_TXT"):]
        info = block[block.index("info:{"):block.index("items:[")]
        for i, s in enumerate(T["strategies"]):
            assert re.search(rf"[{{,\n ]{s['key']}:\"<b>", info), f"{name}: no description for {s['key']}"
            assert s["key"] == bench or f"--s{i + 1}:" in html, "a line without a colour"
            assert T["split"]["oos"][0] in s["curve"]["d"]
