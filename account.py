"""The paper account for the dashboard -> run/account.json: its value, today's change split by bot, its history, every open position with the bot
it belongs to, the market hours and the market filter. live.py runs it after the bots, and alone every few minutes while the market is closed. It never trades."""
from __future__ import annotations

import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import alpaca_api as A
from common import BOTS, ET, f, now_utc, read_run, spy_trend, ts, write_run


def owners(reports) -> dict:
    """{symbol as Alpaca writes it in positions: bot}, from the bots' own reports."""
    return {(l["symbol"] if l else p["sym"].replace("/", "")): bot for bot, r in reports.items() for p in r.get("positions") or [] for l in p.get("legs") or [None]}


def closes_before(symbols, now, known) -> dict:
    """{symbol: last close before today}, remembered for the day: only needed for stocks sold today that were bought on an earlier day."""
    day = now.astimezone(ET).date()
    known = known if known.get("day") == day.isoformat() else {"day": day.isoformat()}
    new = sorted(set(symbols) - set(known))
    if new:
        span = [(now - timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%SZ"), (now - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")]
        for s, rows in A.bars(new, "1Day", *span, feed="sip").items():
            old = [r["c"] for r in rows if ts(r["t"]).astimezone(ET).date() < day]
            if old:
                known[s] = old[-1]
    return known


def today_by_bot(day_pl, reports, positions, now, closes) -> dict:
    """Today's change of the account per bot: what is still open since the last close (Alpaca's number) plus what was sold today, counted from the
    last close when it was bought on an earlier day. "other" = positions no bot holds, "rest" = fees, rounding and what a report no longer lists."""
    day, own = now.astimezone(ET).date(), owners(reports)
    out = {k: 0.0 for k in (*BOTS, "other")}
    for p in positions:
        out[own.get(p["symbol"], "other")] += f(p.get("unrealized_intraday_pl"), f(p.get("unrealized_pl"), 0.0))
    for bot, r in reports.items():
        for t in r.get("trades") or []:
            if ts(t["t1"]).astimezone(ET).date() == day:
                old = closes.get(t["sym"]) if ts(t["t0"]).astimezone(ET).date() < day else None
                out[bot] += (t["exit"] - old) * t["qty"] * (-1 if t["side"] == "short" else 1) if old else t["pnl"]
    return {**{k: round(v, 2) for k, v in out.items()}, "rest": round(day_pl - sum(out.values()), 2)}


def latest_prices(reports, acc) -> dict:
    """While the market is closed only the account is read again: its newer prices go into the bots' positions, so that every number on the page is
    from one moment. A position the account holds in another size (a fill in between, a second owner) keeps the price of its report."""
    now = {p["sym"]: p for p in acc.get("positions") or []}
    for r in reports.values():
        for p in r.get("positions") or [] if (r.get("as_of") or "") < (acc.get("as_of") or "") else []:
            legs = [(l["symbol"], 1 if l["side"] == "buy" else -1) for l in p.get("legs") or []] or [(p["sym"].replace("/", ""), 1)]
            mine = [now.get(s) for s, _ in legs]
            if all(m and m["price"] is not None and m["upl"] is not None and abs(m["qty"] / p["qty"] - 1) < 0.001 for m in mine):
                p["price"], p["upl"] = round(abs(sum(m["price"] * k for m, (_, k) in zip(mine, legs))), 4), round(sum(m["upl"] for m in mine), 2)
    return reports


def history(period, timeframe, **kw):
    try:
        h = A.trade("GET", "/v2/account/portfolio/history", period=period, timeframe=timeframe, **kw)
        pts = [(t, round(e, 2)) for t, e in zip(h.get("timestamp") or [], h.get("equity") or []) if e]
        return {"t": [t for t, _ in pts], "e": [e for _, e in pts]}
    except Exception as e:
        return {"t": [], "e": [], "error": str(e)[:200]}


def report(now, last) -> dict:
    reports = {b: read_run(b) for b in BOTS}
    with ThreadPoolExecutor(5) as ex:
        clock, account, positions, h1, h3 = [x.result() for x in (
            ex.submit(A.trade, "GET", "/v2/clock"), ex.submit(A.trade, "GET", "/v2/account"), ex.submit(A.trade, "GET", "/v2/positions"),
            ex.submit(history, "1D", "5Min", intraday_reporting="market_hours"), ex.submit(history, "3M", "1D"))]
    equity, before, day, own = f(account["equity"]), f(account.get("last_equity")), now.astimezone(ET).date(), owners(reports)
    sold = [t["sym"] for r in reports.values() for t in r.get("trades") or [] if not t.get("legs") and "/" not in t["sym"]
            and ts(t["t1"]).astimezone(ET).date() == day > ts(t["t0"]).astimezone(ET).date()]
    try:
        closes = closes_before(sold, now, last.get("closes") or {})
    except Exception as e:                                       # then these trades count with their whole gain
        print("no closing prices:", str(e)[:200])
        closes = last.get("closes") or {}
    try:
        trend = spy_trend(now)
    except Exception as e:                                       # the page keeps the last one
        print("no market filter:", str(e)[:200])
        trend = last.get("trend")
    day_pl = equity - before if before else None
    return {"equity": equity, "last_equity": before, "cash": f(account["cash"]), "day_pl": day_pl, "day_pct": day_pl / before * 100 if before else None,
            "today": today_by_bot(day_pl, reports, positions or [], now, closes) if before else None, "closes": closes, "history": {"1D": h1, "3M": h3},
            "clock": {k: clock.get(k) for k in ("is_open", "next_open", "next_close")}, "trend": trend,
            "positions": [{"sym": p["symbol"], "bot": own.get(p["symbol"], "other"), "side": p.get("side"), "qty": abs(f(p["qty"], 0)), "entry": f(p["avg_entry_price"]), "price": f(p["current_price"]),
                           "value": f(p.get("market_value")), "upl": f(p["unrealized_pl"])} for p in positions or []]}


def main():
    now, last = now_utc(), read_run("account")
    try:
        out = report(now, last)
    except Exception as e:                                       # the last good numbers stay, with the time they are from
        traceback.print_exc()
        out = {**last, "error": str(e)[:300]}
    else:
        out["as_of"] = now.isoformat(timespec="seconds")
    write_run("account", out)
    print("[account]", f"${out.get('equity') or 0:,.2f}", f"today {out.get('day_pl') or 0:+,.2f}", out.get("error") or "")


if __name__ == "__main__":
    main()
