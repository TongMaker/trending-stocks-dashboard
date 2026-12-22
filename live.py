"""Market-hours loop: keeps both paper bots and the dashboard fresh without relying on GitHub's cron.

GitHub drops most `*/10` schedule events (this repo got one scheduled run in its first three days), so one workflow
run stays alive through the session instead of waiting to be woken every 10 minutes:

  start   picks.py and backtest.py --if-stale (both depend on the previous close only)
  loop    trader.py + swing_trader.py every BOT_EVERY seconds (default 60; 300 before the open)
          fetch_data.py (market data -> Space) every DATA_EVERY seconds (default 120)
  stop    5 minutes after the close (final snapshot), or at --budget minutes; if the market is still open then,
          it dispatches the workflow again (GitHub queues it behind this run) so the next run carries on.

Outside the session (more than PRE_OPEN_MIN before the open, or after the close) it runs one cycle and exits —
the old single-tick behaviour. Each step is a separate process, so one failing step never stops the others.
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
STEP_TIMEOUT = 240


def now_utc() -> datetime:          # patched in tests
    return datetime.now(timezone.utc)


def sleep(sec: float) -> None:     # patched in tests
    time.sleep(sec)


def ts(s: str) -> datetime:
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00")))


def run(script: str, *args: str, timeout: int = STEP_TIMEOUT) -> bool:
    t = time.time()
    try:
        r = subprocess.run([sys.executable, script, *args], timeout=timeout)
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
    run("trader.py")
    run("swing_trader.py")
    if publish:
        run("fetch_data.py")


def main(argv: list[str]) -> None:
    budget = float(argv[argv.index("--budget") + 1]) if "--budget" in argv else 330.0
    t0 = now_utc()
    deadline = t0 + timedelta(minutes=budget)
    run("picks.py")
    run("backtest.py", "--if-stale", timeout=900)    # ~5 min once a day (40 trending stocks); cached after
    keep, close = in_session(clock(), t0)
    close = close.astimezone(timezone.utc) if close else None
    if os.environ.get("LIVE_LOOP", "").lower() in ("off", "false", "0", "no") or not keep:
        print("[live] outside the session (or LIVE_LOOP=off): one cycle", flush=True)
        cycle(True)
        return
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
    elif now >= close:
        cycle(True)                       # closing snapshot
    print("[live] done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
