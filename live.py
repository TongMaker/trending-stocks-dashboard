"""Market-hours loop: keeps both paper bots and the dashboard fresh without relying on GitHub's cron.

GitHub drops most `*/10` schedule events (this repo got one scheduled run in its first three days), so one workflow
run stays alive through the session instead of waiting to be woken every 10 minutes:

  start   picks.py and backtest.py --if-stale (both depend on the previous close only)
  loop    trader.py + swing_trader.py every BOT_EVERY seconds (default 60; 300 before the open)
          fetch_data.py (market data -> Space) every DATA_EVERY seconds (default 120)
  stop    5 minutes after the close (final snapshot), or at --budget minutes; if the market is still open then,
          it dispatches the workflow again (GitHub queues it behind this run) so the next run carries on.

Outside the session (more than PRE_OPEN_MIN before the open, or after the close) it runs one cycle, then sleeps
until the next pre-open (only crypto_trader.py keeps running, every minute), handing over to a new run whenever its budget runs out — so the chain never depends on
GitHub's cron (which dropped most events for this repo; public repos have free Actions minutes). LIVE_CHAIN=off
restores one cycle and exit; the cron entries stay as a backstop that restarts a broken chain. Each step is a separate process, so one failing step never stops the others.
Env: as the scripts it runs, plus GH_TOKEN + GITHUB_REPOSITORY (to dispatch the next run), LIVE_LOOP=off to disable.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import alpaca_api as A

BOT_EVERY = int(os.environ.get("BOT_EVERY") or 60)
DATA_EVERY = int(os.environ.get("DATA_EVERY") or 120)
PRE_OPEN_MIN = 90
NIGHT_DATA = int(os.environ.get("NIGHT_DATA") or 600)
STEP_TIMEOUT = 240


def now_utc() -> datetime:          # patched in tests
    return datetime.now(timezone.utc)


def sleep(sec: float) -> None:     # patched in tests
    time.sleep(sec)


def ts(s: str) -> datetime:
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00")))


SMALL_BOT = {"BOT_TAG": "sc", "BOT_OUT": "small_intraday.json", "BOT_UNIVERSE": "smallcaps", "MIN_PRICE": "2", "BOT_PROFILE": "small",
             "INTRADAY_ALLOC": os.environ.get("SMALL_INTRADAY_ALLOC") or "0.05",
             "BOT_STRATEGY": os.environ.get("SMALL_STRATEGY") or ""}      # small-company paper bot (trader.py again)


def run(script: str, *args: str, timeout: int = STEP_TIMEOUT, env: dict | None = None) -> bool:
    t = time.time()
    try:
        r = subprocess.run([sys.executable, script, *args], timeout=timeout, env={**os.environ, **env} if env else None)
        ok = r.returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
        print(f"[live] {script} timed out after {timeout}s", flush=True)
    print(f"[live] {script} {'ok' if ok else 'FAILED'} in {time.time() - t:.0f}s", flush=True)
    return ok


def clock() -> dict | None:
    try:
        return A.trade("GET", "/v2/clock")
    except Exception as e:
        print("[live] clock unavailable:", e, flush=True)
        return None


def in_session(c: dict | None, now: datetime) -> tuple[bool, datetime | None]:
    """(keep looping?, today's close) — open, or opening within PRE_OPEN_MIN minutes."""
    if not c:
        return False, None
    if c.get("is_open"):
        return True, ts(c["next_close"])
    nxt = ts(c["next_open"])
    if nxt - now <= timedelta(minutes=PRE_OPEN_MIN):
        return True, ts(c["next_close"])
    return False, None


def dispatch_next() -> None:
    repo, ref = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_REF_NAME") or "main"
    if not (repo and os.environ.get("GH_TOKEN")):
        print("[live] no GH_TOKEN/GITHUB_REPOSITORY: not dispatching a successor", flush=True)
        return
    r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/actions/workflows/update.yml/dispatches",
                        "-f", f"ref={ref}"], capture_output=True, text=True)
    print("[live] dispatched the next run" if r.returncode == 0 else f"[live] dispatch failed: {r.stderr[:200]}",
          flush=True)


def cycle(publish: bool) -> None:
    run("crypto_trader.py")
    run("trader.py")
    mode = (os.environ.get("SMALL_MODE") or "both").strip().lower()       # small companies: both | swing | intraday
    if mode != "intraday":
        run("small_swing.py")
    if mode != "swing":
        run("trader.py", env=SMALL_BOT)                       # 5-minute bars, flat every evening
    run("swing_trader.py")
    run("options_trader.py")
    if publish:
        run("fetch_data.py")


def off(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("off", "false", "0", "no")


def crypto_until(end: datetime) -> None:
    """Crypto never closes: while the stock market does, run the crypto bot every BOT_EVERY seconds and refresh the
    page every NIGHT_DATA seconds (trader.py first: it reports the account)."""
    last = now_utc()
    while (end - now_utc()).total_seconds() > 5:
        t = now_utc()
        run("crypto_trader.py")
        if (t - last).total_seconds() >= NIGHT_DATA - 5:
            last = t
            run("trader.py")
            run("fetch_data.py")
        sleep(max(1.0, min(BOT_EVERY - (now_utc() - t).total_seconds(), (end - now_utc()).total_seconds())))


def wait_for_session(deadline: datetime) -> bool:
    """Sleep until PRE_OPEN_MIN (less 5) minutes before the next open. True when that moment arrives within this
    run's budget; otherwise sleep to the budget, dispatch the next run (which keeps waiting) and return False."""
    c = clock()
    if not c or not c.get("next_open"):
        return False
    wake = ts(c["next_open"]).astimezone(timezone.utc) - timedelta(minutes=PRE_OPEN_MIN - 5)
    now = now_utc()
    if wake <= deadline:
        print(f"[live] waiting until {wake:%a %H:%M} UTC (pre-open)", flush=True)
        crypto_until(wake)
        return True
    print(f"[live] next open {ts(c['next_open']):%a %H:%M %Z} is past this run's budget: chaining", flush=True)
    crypto_until(deadline - timedelta(seconds=60))
    dispatch_next()
    return False


def main(argv: list[str]) -> None:
    budget = float(argv[argv.index("--budget") + 1]) if "--budget" in argv else 330.0
    t0 = now_utc()
    deadline = t0 + timedelta(minutes=budget)
    chain = not off("LIVE_LOOP") and not off("LIVE_CHAIN")   # chain runs overnight instead of relying on cron
    run("crypto_trader.py")                          # first: the daily rebuilds below can take minutes
    run("picks.py")
    run("backtest.py", "--if-stale", timeout=900)    # ~5 min once a day (40 trending stocks); cached after
    run("small_caps.py", "--if-stale", timeout=900)  # small-company screener, once a day
    keep, close = in_session(clock(), t0)
    if off("LIVE_LOOP") or (not keep and not chain):
        print("[live] outside the session (or LIVE_LOOP=off): one cycle", flush=True)
        cycle(True)
        return
    if not keep:
        print("[live] outside the session: one cycle, then wait for the next pre-open", flush=True)
        cycle(True)
        if not wait_for_session(deadline):
            return
        run("picks.py")                                # the new session's lists (previous close)
        run("backtest.py", "--if-stale", timeout=900)
        run("small_caps.py", "--if-stale", timeout=900)
        keep, close = in_session(clock(), now_utc())
        if not keep:
            dispatch_next()
            return
    close = close.astimezone(timezone.utc)
    stop = min(close + timedelta(minutes=5), deadline)
    print(f"[live] looping until {stop:%H:%M} UTC (close {close:%H:%M} UTC, budget {budget:.0f} min)", flush=True)
    last_data = 0.0
    while True:
        now = now_utc()
        c = clock()
        is_open = bool(c and c.get("is_open"))
        publish = now.timestamp() - last_data >= (DATA_EVERY if is_open else 300) - 5   # measured start to start
        if publish:
            last_data = now.timestamp()
        cycle(publish)
        every = BOT_EVERY if is_open else 300
        if now_utc() + timedelta(seconds=every) >= stop:
            break
        sleep(max(5.0, every - (now_utc() - now).total_seconds()))
    now = now_utc()
    if stop == deadline and now < close:
        dispatch_next()
    else:
        cycle(True)                       # closing snapshot
        if chain:
            dispatch_next()               # the next run waits for the next session
    print("[live] done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
