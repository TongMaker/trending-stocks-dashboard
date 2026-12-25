---
name: deploy-and-verify
description: Publish changes and confirm the live pipeline and Space are healthy — dispatch the update workflow, read the condensed log, spot-check the Space data without downloading it all.
---
# Deploy and verify

Workflow (`update.yml` → `live.py`): one loop, once a minute. `crypto_trader.py` every time, day and night; the stock bots
every 60 s in the session (every 5 min in the 90 min before the open); `picks.py`, `backtest.py --if-stale`, `small_caps.py --if-stale`
once a day and `fetch_data.py` (→ Space) in the background. After a restart the page returns after ~2 min, unless the crypto
bot has to download its 130 days of hourly prices first (a few minutes; cached group by group, only on a new runner).

1. `python3 -I tests/run.py` → commit → `git pull --ff-only origin main` (the evening journal and the monthly training commit there on their own) →
   push to `main` (or PR → CI → merge). Changes to docs, studies, `journal.py`, `livecheck.py` or `retrain.py` need no restart.
2. UI changes: `python3 -I tools/preview.py /tmp/p.html` (fake data incl. picks + fundamentals) and one
   Playwright screenshot per changed view. `node tools/check_page.js /tmp/p.html` opens all 14 views at 10 widths, every folded section open (script errors,
   broken values, page or table wider than its place, cut-off texts). The same with the real data: dispatch `research.yml` with
   `inputs[mode]=live_page`, then `python3 tools/live_page.py /tmp/live.html` and check that file too.
   Views by link: `#v=market&m=trend|small`, `#v=trade&b=all|<bot>`, `#v=strat&r=<bot>`; the bots' names are in CLAUDE.md (older link names still work).
3. Rebuild now (also runs the paper bots — a normal tick in market hours, idle when closed):
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/update.yml/dispatches -f ref=main
   sleep 150; python3 -I tools/run_log.py update.yml
   ```
   Healthy lines, one per bot and round: `[trending_5min] paused | …`, `[small] active | 10 open | 0 actions`, `[crypto] active | …` (day and night), then
   `[account] $…`; `options backtest: 44 strategies, real replays N`,
   `fundamentals: key set | 31 symbols | …`, `uploaded N stocks`. `halted` = daily loss limit;
   `key MISSING` = repository secret `FINNHUB_API_KEY` not visible; errors: `--grep 'Error|Traceback'`.
4. Page data spot-check: `python3 tools/live_page.py OUT.html` (step 2; that run also visits the Space and clicks the Guide button, its last line must be `live page ok`) or HF MCP `hf_fs stat …/data.json` (~1.7 MB), then `cat --offset N --max-bytes 1500`.
   Order: account → bots → curves → market (trend, small; the largest part, 1 MB) → small_caps → fundamentals → tests → training → compare.
   Never cat the whole file.
   To ship code mid-session, cancel the in-progress `update.yml` run (not a queued one) and dispatch a new one — the
   bots are stateless, so a restart is safe. A dispatched run in market hours stays up (loop) until the close or its 330-min budget, then dispatches the next:
   read it while it runs with `gh api repos/TongMaker/trending-stocks-dashboard/actions/runs/<id>/jobs` (logs come
   only when it ends) or just check the Space's `updated` time. `[live] …` lines summarise each step.
   A run lasts 330 minutes. On a half day (close 13:00 ET) one run covers the whole session if it starts between 07:36 and 07:58 ET: it must
   end more than 5 minutes after the close (`live.hand_over`), and the daily bot sends its orders from 08:00 ET. On a normal day (6.5 h) one
   hand-over during the session cannot be avoided.
5. Repository variables that change live behaviour without code: `BOT_ENABLED`, `BOT_STRATEGY`,
   `SWING_STRATEGY`, `INTRADAY_ALLOC`, `SWING_ALLOC`, `LIVE_LOOP` (off = one cycle per run),
   `OPT_STRATEGY`, `OPT_ALLOC` (options bot), `CRYPTO_ALLOC` (default 0.02; 0 = no new buys), `NIGHT_DATA` (s, default 600; needs adding to `update.yml` first), `BOT_EVERY` (s, default 60), `DATA_EVERY` (s, default 120), `LIVE_CHAIN` (off = no overnight chain; cron only).
   One `update.yml` run is normally in progress at any time (the chain); a second one waits in the queue.
6. Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard

**Evening record:** `gh api "repos/TongMaker/trending-stocks-dashboard/actions/workflows/journal.yml/runs?per_page=2"` must show a success after 21:43 UTC and a commit
"Trade journal <date>"; by hand: dispatch `journal.yml` after the close (a trading day is taken from the page between the close + 4 min and 18:30 ET, later
runs still find that page). `data/live/compare.json` → panel "Live against the test" on the Strategies tab, next page update at night.

Research and training runs share Alpaca's request limit with the live bots: one at a time, stock market closed. If the page's
`updated` time stalls, look for HTTP 429 in the log.

Timing notes: bumping `backtest.VERSION` makes the next run recalculate the daily tests before its first page: the page stands still for ~7 to 15 minutes (bots run on).
Check changes to the option test first with mode `options_strikes` (~5 minutes, real prices): `no contract` should be 0. Bumping `small_caps.VERSION` makes the next run rebuild the screen (~5 minutes, in the background): the two small-company
bots have no list until it arrives, everything else keeps running (positions keep their stops at Alpaca).
The same happens when `data/trained.json` brings other weights: list and test results are rebuilt first, so the page stands still for ~10 minutes after that restart. Run `tools/preview.py` alone, not beside the
tests, and check that it printed "wrote" before trusting a screenshot.
