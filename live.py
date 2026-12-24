"""Keeps every bot and the dashboard running around the clock from one GitHub Actions run.

GitHub drops most cron events, so a run stays alive for --budget minutes and then dispatches its successor (queued
behind it by the workflow's concurrency group); the cron entries only restart a broken chain. One loop, once a minute:

  always      crypto_trader.py (crypto never closes)
  stock bots  every BOT_EVERY s while the market is open, every 5 min in the 90 min before the open (the daily bot
              sends its orders for the open then), otherwise only trader.py every NIGHT_DATA s (it reports the account);
              one full round at the start and one after the close
  page        fetch_data.py every DATA_EVERY s (open) / 5 min (pre-open) / NIGHT_DATA s (closed), in the background so
              the bots never wait for it
  once a day  picks.py, then backtest.py and small_caps.py in the background: at the start and before each open

Each step is its own process: a failing step never stops the others. LIVE_LOOP=off runs one round and exits.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import timedelta

import alpaca_api as A
from common import now_utc, ts

BOT_EVERY = int(os.environ.get("BOT_EVERY") or 60)
DATA_EVERY = int(os.environ.get("DATA_EVERY") or 120)
NIGHT_DATA = int(os.environ.get("NIGHT_DATA") or 600)
PRE_OPEN_MIN, PRE_EVERY, STEP_TIMEOUT = 90, 300, 240
BOTS = {"open": 0, "pre": PRE_EVERY, "closed": NIGHT_DATA}          # seconds between stock-bot rounds, per phase
PAGE = {"open": DATA_EVERY, "pre": PRE_EVERY, "closed": NIGHT_DATA}
SMALL_BOT = {"BOT_TAG": "sc", "BOT_OUT": "small_intraday.json", "BOT_UNIVERSE": "smallcaps", "MIN_PRICE": "2", "BOT_PROFILE": "small",
             "INTRADAY_ALLOC": os.environ.get("SMALL_INTRADAY_ALLOC") or "0.05",
             "BOT_STRATEGY": os.environ.get("SMALL_STRATEGY") or ""}      # small-company paper bot (trader.py again)
sleep = time.sleep                                                 # patched in tests
_jobs: dict[str, threading.Thread] = {}


def run(script: str, *args: str, timeout: int = STEP_TIMEOUT, env: dict | None = None) -> bool:
    t = time.time()
    try:
        ok = subprocess.run([sys.executable, script, *args], timeout=timeout, env={**os.environ, **env} if env else None).returncode == 0
    except subprocess.TimeoutExpired:
        ok = False
        print(f"[live] {script} timed out after {timeout}s", flush=True)
    print(f"[live] {script} {'ok' if ok else 'FAILED'} in {time.time() - t:.0f}s", flush=True)
    return ok


def busy(name: str) -> bool:
    return name in _jobs and _jobs[name].is_alive()


def background(name: str, fn) -> None:
    _jobs[name] = threading.Thread(target=fn, daemon=True)
    _jobs[name].start()


def clock() -> dict | None:
    try:
        return A.trade("GET", "/v2/clock")
    except Exception as e:
        print("[live] clock unavailable:", e, flush=True)
        return None


def phase_of(c: dict, now) -> str:
    return "open" if c.get("is_open") else "pre" if ts(c["next_open"]) - now <= timedelta(minutes=PRE_OPEN_MIN) else "closed"


def dispatch_next() -> None:
    repo, ref = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_REF_NAME") or "main"
    if not (repo and os.environ.get("GH_TOKEN")):
        print("[live] no GH_TOKEN/GITHUB_REPOSITORY: not dispatching a successor", flush=True)
        return
    r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{repo}/actions/workflows/update.yml/dispatches",
                        "-f", f"ref={ref}"], capture_output=True, text=True)
    print("[live] dispatched the next run" if r.returncode == 0 else f"[live] dispatch failed: {r.stderr[:200]}",
          flush=True)


def daily_lists() -> None:
    """Rebuilt only when stale (each keeps the day it was built for): ~5 min each once a day, a second otherwise."""
    run("picks.py")                                                # quick, and the bots trade its list: not in the background

    def slow():
        run("backtest.py", "--if-stale", timeout=900)
        run("small_caps.py", "--if-stale", timeout=900)
    background("lists", slow)


def crypto() -> None:
    """Beside the stock bots: its first download on a new machine takes minutes, and they must not wait for it."""
    if not busy("crypto"):
        background("crypto", lambda: run("crypto_trader.py"))


def stock_bots() -> None:
    run("trader.py")
    mode = (os.environ.get("SMALL_MODE") or "both").strip().lower()       # small companies: both | swing | intraday
    if mode != "intraday":
        run("small_swing.py")
    if mode != "swing":
        run("trader.py", env=SMALL_BOT)                            # 5-minute bars, flat every evening
    run("swing_trader.py")
    run("options_trader.py")


def main(argv: list[str]) -> None:
    budget = float(argv[argv.index("--budget") + 1]) if "--budget" in argv else 330.0
    deadline = now_utc() + timedelta(minutes=budget)
    crypto()
    daily_lists()
    if os.environ.get("LIVE_LOOP", "").lower() in ("off", "false", "0", "no"):
        for t in _jobs.values():
            t.join()
        stock_bots()
        run("fetch_data.py")
        return
    prev = last_bots = last_page = None
    due = lambda last, every: last is None or (now - last).total_seconds() >= every - 5
    while True:
        now, c = now_utc(), clock()
        phase = phase_of(c, now) if c else prev or "closed"          # no answer: carry on as before
        if prev:                                                     # both were just started
            crypto()
            if prev == "closed" != phase:
                daily_lists()                                        # the coming session's lists
        turned = prev is None or (prev == "open" and phase == "closed")            # start, or the bell just rang
        if turned or due(last_bots, BOTS[phase]):
            last_bots = now
            if phase == "closed" and not turned:
                run("trader.py")
            else:
                stock_bots()
        ready = os.path.exists("small_caps.json") or not busy("lists")            # a fresh run has no test results yet
        if (turned or due(last_page, PAGE[phase])) and ready and not busy("page"):
            last_page = now
            background("page", lambda: run("fetch_data.py"))
        prev = phase
        if now_utc() + timedelta(seconds=BOT_EVERY) >= deadline:
            break
        sleep(max(1.0, BOT_EVERY - (now_utc() - now).total_seconds()))
    for t in _jobs.values():
        t.join(STEP_TIMEOUT)
    dispatch_next()
    print("[live] done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
