"""The bots' permanent record: .github/workflows/journal.yml runs this after every US close and commits data/live/<year-month>/.

  orders.csv       every order of every bot, also cancelled and rejected ones: type, limit, stop, times, fill
  fills.csv        every execution, with the best bid and ask of the whole market just before it = what the trade really cost
  cash.csv         fees, dividends, interest, option expiries and assignments
  trades.csv       finished round trips as the bots count them: gain, reason, multiple of the risk
  holdings.csv     what every bot held after the close
  days.csv         every bot's total gain and the account's value after the close
  equity.csv       account value every 15 minutes
  decisions.jsonl  what the bots knew that day: rankings with every KPI, weights, market filters, schedules, code version

Orders, fills and cash come from Alpaca, the rest from the last page published after the close (the page's own history keeps the older ones).
A day without a run is therefore caught up by the next run, and running twice changes nothing. Rows are updated by key and never dropped.
Why: the bots only read back 400 days, rankings are rebuilt every day and nobody keeps quotes. livecheck.py compares this record with the tests.
Paper account: fills have no effect on the market, so real money would pay at least the costs measured here."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone

import alpaca_api as A
from common import f, now_utc, ts
from strategy import ET

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "live")
SPACE = "Tongmaker/trending-stocks-dashboard"
FIRST = date(2026, 12, 22)                                          # nothing was traded before
BOTS = {"mp": "trending_5min", "sc": "small_5min", "ss": "small", "sw": "daily", "op": "options", "cr": "crypto"}
FIELDS = {
    "orders": ("id", "bot", "symbol", "side", "type", "tif", "qty", "limit", "stop", "submitted", "filled", "ended", "status", "filled_qty", "price", "parent", "replaces", "tag"),
    "fills": ("id", "bot", "time", "symbol", "side", "qty", "price", "bid", "ask", "cost_bps", "open", "order"),
    "cash": ("id", "date", "type", "symbol", "qty", "price", "amount", "note"),
    "trades": ("bot", "symbol", "side", "method", "qty", "opened", "closed", "entry", "exit", "gain", "r", "reason", "best_pct", "worst_pct"),
    "holdings": ("day", "bot", "symbol", "side", "qty", "entry", "price", "gain", "stop", "since"),
    "days": ("day", "page", "bot", "gain", "closed_gain", "open_gain", "trades", "wins", "positions", "equity"),
    "equity": ("time", "equity")}
KEYS = {"orders": ("id",), "fills": ("id",), "cash": ("id",), "trades": ("bot", "symbol", "opened", "closed"), "holdings": ("day", "bot", "symbol"),
        "days": ("day", "bot"), "equity": ("time",)}
WHEN = {"orders": "submitted", "fills": "time", "cash": "date", "trades": "closed", "holdings": "day", "days": "day", "equity": "time"}     # decides the month


def bot_of(tag):
    m = re.match(r"(mp|sc|ss|sw|op|cr)\d?x?-", tag or "")
    return BOTS[m[1]] if m else "other"


def text(v):
    """Numbers short, times to the millisecond, nothing as an empty cell."""
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.10g}"
    return re.sub(r"(T\d\d:\d\d:\d\d\.\d{3})\d+", r"\1", str(v))


# ---------------------------------------------------------------- files
def months(name):
    """Paths of one table's files, oldest first."""
    return [p for m in sorted(os.listdir(ROOT) if os.path.isdir(ROOT) else []) if os.path.exists(p := os.path.join(ROOT, m, name))]


def load(name):
    """All rows of a table: [dict of texts]."""
    out = []
    for p in months(name + ".csv"):
        with open(p, newline="") as fh:
            out += list(csv.DictReader(fh))
    return out


def decisions():
    return [json.loads(line) for p in months("decisions.jsonl") for line in open(p) if line.strip()]


def write(path, body):
    """Only touches the file when something changed; True if it did."""
    old = open(path, newline="").read() if os.path.exists(path) else None
    if old == body:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", newline="") as fh:
        fh.write(body)
    os.replace(path + ".tmp", path)
    return True


def save(name, rows):
    """Insert or update rows by key, in the file of the month they belong to."""
    cols, key, when, by = FIELDS[name], KEYS[name], WHEN[name], {}
    for r in rows:
        r = {c: text(r.get(c)) for c in cols}
        by.setdefault(r[when][:7], []).append(r)
    changed = 0
    for month, new in by.items():
        if not re.fullmatch(r"\d{4}-\d\d", month):
            raise ValueError(f"{name}: no date in {new[0]}")
        path, have = os.path.join(ROOT, month, name + ".csv"), {}
        if os.path.exists(path):
            with open(path, newline="") as fh:
                have = {tuple(r[k] for k in key): r for r in csv.DictReader(fh)}
        for r in new:
            k = tuple(r[c] for c in key)
            old = have.get(k, {})
            have[k] = {c: r[c] or old.get(c, "") for c in cols}              # a value once known is not lost again
        buf = io.StringIO()
        w = csv.DictWriter(buf, cols, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(have.values(), key=lambda r: (r[when], *(r[c] for c in key))))
        changed += write(path, buf.getvalue())
    return changed


# ---------------------------------------------------------------- from Alpaca
def order_rows():
    out = []

    def add(o, bot, parent=None):
        out.append({"id": o["id"], "bot": bot, "symbol": o.get("symbol"), "side": o.get("side"), "type": o.get("type"), "tif": o.get("time_in_force"), "qty": o.get("qty"),
                    "limit": o.get("limit_price"), "stop": o.get("stop_price"), "submitted": o.get("submitted_at") or o.get("created_at"), "filled": o.get("filled_at"),
                    "ended": o.get("canceled_at") or o.get("expired_at") or o.get("failed_at"), "status": o.get("status"), "filled_qty": o.get("filled_qty"),
                    "price": o.get("filled_avg_price"), "parent": parent, "replaces": o.get("replaces"), "tag": o.get("client_order_id")})
        for leg in o.get("legs") or []:
            add(leg, bot, o["id"])
    for o in A.all_orders(f"{FIRST}T00:00:00Z", nested=True, pages=400):
        add(o, bot_of(o.get("client_order_id")))
    return out


def activities(after, **kw):
    token = None
    while True:
        page = A.trade("GET", "/v2/account/activities", after=f"{after}T00:00:00Z", direction="asc", page_size=100, page_token=token, **kw) or []
        yield from page
        if len(page) < 100:
            return
        token = page[-1]["id"]


def quote(sym, t):
    """(best bid, best ask) of the whole market just before `t`; the free plan serves stock quotes once they are 15 minutes old."""
    coin = "/" in sym
    z = lambda x: x.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    for back in (2, 60, 900):                                  # a quote stays valid until the next one
        j = A.call("GET", A.DATA + ("/v1beta3/crypto/us/quotes" if coin else "/v2/stocks/quotes")
                   + A._q({"symbols": sym, "start": z(t - timedelta(seconds=back)), "end": z(t), "limit": 1, "sort": "desc", "feed": None if coin else "sip"}))
        for q in (j.get("quotes") or {}).get(sym) or []:
            if (q.get("ap") or 0) >= (q.get("bp") or 0) > 0:
                return q["bp"], q["ap"]
    return None


def opens(want, now):
    """{(symbol, day): the opening price the tests trade at}: a stock's official open, a coin's first price after midnight UTC."""
    old = (now - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")                 # the free plan refuses any newer full-market price
    out = {}
    for coin in (False, True):
        for d in sorted({d for s, d in want if ("/" in s) == coin}):
            syms, a, b = sorted({s for s, x in want if x == d and ("/" in s) == coin}), f"{d}T00:00:00Z", f"{date.fromisoformat(d) + timedelta(days=1)}T00:00:00Z"
            got = A.crypto_bars(syms, "1Hour", a, b) if coin else A.bars(syms, "1Day", a, min(b, old), feed="sip", adjustment="raw")
            out.update({(s, d): r[0]["o"] for s, r in got.items() if r})
    return out


def fill_rows(orders, now):
    """New executions, and older ones that still miss their quote. A quote that Alpaca does not have after 5 days stays empty."""
    owner, have = {o["id"]: o["bot"] for o in orders}, {r["id"]: r for r in load("fills")}
    last = max((r["time"] for r in have.values()), default="")
    after = max(FIRST, date.fromisoformat(last[:10]) - timedelta(days=7)) if last else FIRST
    rows = []
    for a in activities(after, activity_types="FILL"):
        old = have.get(a["id"])
        t, stock = ts(a["transaction_time"]), len(a["symbol"]) <= 6 or "/" in a["symbol"]
        if old and (old["bid"] and old["open"] or not stock or now - t > timedelta(days=5)):
            continue
        r = {"id": a["id"], "bot": owner.get(a["order_id"], "other"), "time": a["transaction_time"], "symbol": a["symbol"], "side": "buy" if a["side"].startswith("buy") else "sell",
             "qty": a["qty"], "price": a["price"], "order": a["order_id"]}
        q = quote(a["symbol"], t) if stock and now - t > timedelta(minutes=16) else None
        if q:
            r["bid"], r["ask"] = q
            r["cost_bps"] = round((f(a["price"]) / ((q[0] + q[1]) / 2) - 1) * 1e4 * (1 if r["side"] == "buy" else -1), 2)
        rows.append(r)
    day = lambda r: (ts(r["time"]) if "/" in r["symbol"] else ts(r["time"]).astimezone(ET)).date().isoformat()
    ready = {(r["symbol"], day(r)) for r in rows if "bid" in r}
    first = opens(ready, now) if ready else {}
    for r in rows:
        r["open"] = first.get((r["symbol"], day(r)))
    return rows


def private(note):
    """Alpaca writes the account number into fee notes; it has no place in a public repository."""
    return re.sub(r"( by)? ?\bPA[0-9A-Z]{8,}\b", "", note or "")


def cash_rows():
    seen = load("cash")
    after = max(FIRST, date.fromisoformat(max(r["date"] for r in seen)) - timedelta(days=30)) if seen else FIRST
    return [{"id": a["id"], "date": a.get("date") or (a.get("transaction_time") or "")[:10], "type": a.get("activity_type"), "symbol": a.get("symbol"), "qty": a.get("qty"),
             "price": a.get("price") or a.get("per_share_amount"), "amount": a.get("net_amount"), "note": private(a.get("description"))} for a in activities(after, category="non_trade_activity")]


def equity_rows(now):
    seen = load("equity")
    start = max(ts(seen[-1]["time"]) - timedelta(days=1), datetime(FIRST.year, FIRST.month, FIRST.day, tzinfo=timezone.utc)) if seen else datetime(FIRST.year, FIRST.month, FIRST.day, tzinfo=timezone.utc)
    start = max(start, now - timedelta(days=28))                                  # Alpaca has no finer values than hours beyond 30 days
    h = A.trade("GET", "/v2/account/portfolio/history", timeframe="15Min", start=start.strftime("%Y-%m-%dT%H:%M:%SZ"), end=now.strftime("%Y-%m-%dT%H:%M:%SZ"), intraday_reporting="market_hours")
    return [{"time": datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "equity": round(e, 2)} for t, e in zip(h.get("timestamp") or [], h.get("equity") or []) if e]


# ---------------------------------------------------------------- from the published page
def closings(a, b):
    """{day: time the US session closed}; other days count as closed at 16:00."""
    out = {a + timedelta(days=i): datetime(*(a + timedelta(days=i)).timetuple()[:3], 16, tzinfo=ET) for i in range((b - a).days + 1)}
    for r in A.trade("GET", "/v2/calendar", start=a.isoformat(), end=b.isoformat()) or []:
        d, (h, m) = date.fromisoformat(r["date"]), map(int, r["close"].split(":"))
        out[d] = datetime(d.year, d.month, d.day, h, m, tzinfo=ET)
    return out


def commits():
    """(id, time) of every published page, newest first."""
    url, auth = f"https://huggingface.co/api/spaces/{SPACE}/commits/main?limit=100", os.environ.get("HF_TOKEN")
    while url:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Authorization": f"Bearer {auth}"} if auth else {}), timeout=60) as r:
            page, link = json.load(r), r.headers.get("Link") or ""
        yield from ((c["id"], ts(c["date"])) for c in page)
        m = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = m and m[1]


def page_at(sha):
    from huggingface_hub import hf_hub_download
    with open(hf_hub_download(SPACE, "data.json", repo_type="space", revision=sha, token=os.environ.get("HF_TOKEN"))) as fh:
        return json.load(fh)


def missing(now):
    """{day: (from, to)} of the days without a record: its page is the last one between the close and 18:30 New York time (later the lists of
    the next day may already be on it)."""
    done, today = {d["day"] for d in decisions()}, now.astimezone(ET).date()
    days = [d for i in range((today - FIRST).days + 1) if (d := FIRST + timedelta(days=i)).isoformat() not in done]
    if not days:
        return {}
    end = closings(days[0], today)
    return {d: (end[d] + timedelta(minutes=4), datetime(d.year, d.month, d.day, 18, 30, tzinfo=ET)) for d in days if end[d] + timedelta(minutes=4) < now}


def books(p):
    """{bot: (report, open positions)} of a published page, in one shape."""
    own = lambda b, k="positions": [x for x in (b or {}).get(k) or [] if x.get("managed", True)]
    out = {"trending_5min": (p.get("bot"), own(p.get("bot"))), "small_5min": (p.get("small_intraday"), own(p.get("small_intraday"))), "small": (p.get("small_swing"), own(p.get("small_swing"))),
           "daily": (p.get("swing_bot"), [{"side": "long", **h} for h in own(p.get("swing_bot"), "holdings")]), "crypto": (p.get("crypto_bot"), own(p.get("crypto_bot")))}
    held = [b["position"] for b in (p.get("options_bot") or {}).get("books") or [] if b.get("position")]
    out["options"] = (p.get("options_bot"), [{"sym": "+".join(("-" if l["side"] == "sell" else "") + l["symbol"] for l in x["legs"]), "side": "short" if x["open"] < 0 else "long",
                                               "qty": x["qty"], "entry": abs(x["open"]), "price": abs(x["value"]) if x.get("value") is not None else None, "upl": x.get("upl"), "t0": x.get("t0")} for x in held])
    return {k: v for k, v in out.items() if v[0]}


def snapshot(day, p):
    """One page -> rows of days, holdings and trades, and the day's decisions."""
    days, held, trades = [], [], []
    for bot, (b, pos) in books(p).items():
        s, up = b.get("stats") or {}, sum(f(x.get("upl"), 0.0) for x in pos)
        days.append({"day": day, "page": p["updated"], "bot": bot, "gain": round(f(s.get("net_pnl"), 0.0) + up, 2), "closed_gain": round(f(s.get("net_pnl"), 0.0), 2), "open_gain": round(up, 2),
                     "trades": s.get("trades"), "wins": s.get("wins"), "positions": len(pos)})
        held += [{"day": day, "bot": bot, "symbol": x["sym"], "side": x.get("side"), "qty": f(x.get("qty")), "entry": f(x.get("entry")), "price": f(x.get("price")), "gain": f(x.get("upl")), "stop": f(x.get("stop")),
                  "since": x.get("t0")} for x in pos]
        for t in b.get("trades") or []:
            legs = t.get("legs") or []
            trades.append({"bot": bot, "symbol": t.get("sym") or "+".join(str(l.get("symbol") if isinstance(l, dict) else l) for l in legs), "side": t.get("side"), "method": t.get("method"), "qty": f(t.get("qty")),
                           "opened": t.get("t0"), "closed": t.get("t1"), "entry": f(t.get("entry"), f(t.get("open"))), "exit": f(t.get("exit"), f(t.get("close"))), "gain": round(f(t.get("pnl"), 0.0), 4),
                           "r": f(t.get("r")), "reason": t.get("reason")})
    acc = (p.get("bot") or {}).get("account") or {}
    days.append({"day": day, "page": p["updated"], "bot": "account", "equity": f(acc.get("equity"))})
    sc, sw, x, w, o = (p.get(k) or {} for k in ("small_caps", "small_swing", "crypto_bot", "swing_bot", "options_bot"))
    use = [k for k, v in (sc.get("default_weights") or {}).items() if v]
    out = {"day": day, "page": p["updated"], "code": p.get("code"),
           "small": {"built": sc.get("as_of"), "for": sc.get("as_of_day"), "candidates": (sc.get("universe") or {}).get("candidates"), "weights": {k: sc["default_weights"][k] for k in use}, "spy": sw.get("trend"),
                     "columns": ["symbol", "price", *use], "ranking": [[r["sym"], r.get("price"), *((r.get("pct") or {}).get(k) for k in use)] for r in (sc.get("rows") or [])[:90]]},
           "crypto": {"filter": x.get("filter"), "weights": x.get("weights"), "kpis": x.get("kpis"), "ranking": [[r["sym"], r.get("score"), r.get("price"), r.get("note")] for r in x.get("ranking") or []]},
           "daily": {k: w.get(k) for k in ("method", "schedule", "status")}, "options": {"gate": o.get("gate"), "books": [{k: b.get(k) for k in ("key", "alloc", "filter_ok", "filter_note")} for b in o.get("books") or []]},
           "five_minute": {"trending": (p.get("bot") or {}).get("universe"), "small": (p.get("small_intraday") or {}).get("universe")},
           "status": {k: (p.get(k) or {}).get("status") for k in ("bot", "small_intraday", "small_swing", "swing_bot", "options_bot", "crypto_bot")}}
    return days, held, [t for t in trades if t["closed"]], out


def extremes(now):
    """Closed trades: how far each was ahead at its best and behind at its worst moment, in % of the entry price before costs. Real trades to judge stops by."""
    rows = []
    for r in load("trades"):
        a, b, entry = ts(r["opened"]), ts(r["closed"]), f(r["entry"])
        if r.get("best_pct") or r["bot"] == "options" or not entry or not timedelta(minutes=16) < now - b < timedelta(days=30):
            continue
        tf, step = ("1Min", 1) if b - a < timedelta(days=1) else ("15Min", 15) if b - a < timedelta(days=15) else ("1Hour", 60)
        span = [t.strftime("%Y-%m-%dT%H:%M:%SZ") for t in (a - timedelta(minutes=a.minute % step), b)]
        coin = "/" in r["symbol"]
        bars = (A.crypto_bars([r["symbol"]], tf, *span) if coin else A.bars([r["symbol"]], tf, *span, feed="sip", adjustment="raw")).get(r["symbol"]) or []
        if not coin:                                                              # stops only work in the regular session
            bars = [x for x in bars if "09:30" <= ts(x["t"]).astimezone(ET).strftime("%H:%M") < "16:00"]
        seen = [entry, f(r["exit"], entry)]
        up, down = max(seen + [x["h"] for x in bars]) / entry - 1, min(seen + [x["l"] for x in bars]) / entry - 1
        if bars and up < 3 and down > -0.75:                                      # beyond that it is a split, not a move
            best, worst = (-down, -up) if r["side"] == "short" else (up, down)
            rows.append({**r, "best_pct": round(best * 100, 3), "worst_pct": round(worst * 100, 3)})
    return rows


def snapshots(now):
    want, got = missing(now), []
    if not want:
        return got
    left = dict(want)
    for sha, t in commits():
        for d in [d for d, (a, b) in left.items() if a <= t < b]:
            got.append((d, sha))
            del left[d]
        if not left or t < min(a for a, _ in left.values()):
            break
    if left:
        print("no page after the close of " + ", ".join(map(str, left)))
    return sorted(got)


# ----------------------------------------------------------------
def main():
    now, changed, trouble, parts = now_utc(), 0, [], 0

    def part(name, fn):                                                          # one source in trouble must not cost the others their record
        nonlocal changed, parts
        parts += 1
        try:
            n = fn()
            changed += n
            print(f"[journal] {name}: {n} files changed")
        except Exception as e:
            import traceback
            traceback.print_exc()
            trouble.append(f"{name}: {str(e)[:200]}")
    orders = []
    part("orders", lambda: (orders.extend(order_rows()), save("orders", orders))[1])
    part("fills", lambda: save("fills", fill_rows(orders, now)))
    part("cash", lambda: save("cash", cash_rows()))
    part("equity", lambda: save("equity", equity_rows(now)))

    def pages():
        n = 0
        for d, sha in snapshots(now):
            days, held, trades, out = snapshot(d.isoformat(), page_at(sha))
            n += save("days", days) + save("holdings", held) + save("trades", trades)
            path = os.path.join(ROOT, f"{d:%Y-%m}", "decisions.jsonl")
            old = {json.loads(x)["day"]: x for x in open(path).read().splitlines()} if os.path.exists(path) else {}
            old[out["day"]] = json.dumps(out, separators=(",", ":"))
            n += write(path, "\n".join(old[k] for k in sorted(old)) + "\n")
            print(f"[journal] {d}: page of {out['page']}")
        return n
    part("pages", pages)
    part("extremes", lambda: save("trades", extremes(now)))
    by = {}
    for o in orders:
        by[o["bot"]] = by.get(o["bot"], 0) + 1
    print(f"[journal] {len(orders)} orders {by} | {changed} files changed" + (f" | TROUBLE {trouble}" if trouble else ""))
    if trouble:
        print("::warning::journal incomplete: " + " | ".join(trouble))
    return 1 if len(trouble) == parts else 0


if __name__ == "__main__":
    sys.exit(main())
