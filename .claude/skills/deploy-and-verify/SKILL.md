---
name: deploy-and-verify
description: Publish changes and confirm the live pipeline and Space are healthy — dispatch the update workflow, read the condensed log, spot-check the Space data without downloading it all.
---
# Deploy and verify

Workflow (`update.yml` → `live.py`): one loop, once a minute. `crypto_trader.py` every time, day and night; the stock bots
every 60 s in the session (every 5 min in the 90 min before the open); `picks.py`, `backtest.py --if-stale`, `small_caps.py --if-stale`
once a day and `fetch_data.py` (→ Space) in the background. After a restart the page returns after ~2 min, unless the crypto
bot has to download its 130 days of hourly prices first (a few minutes; cached group by group, only on a new runner).

1. `python3 -I tests/run.py` → commit → push to `main` (or PR → CI → merge).
2. UI changes: `python3 -I tools/preview.py /tmp/p.html` (fake data incl. picks + fundamentals) and one
   Playwright screenshot per changed view. `node tools/check_page.js /tmp/p.html` opens all 13 views at 10 widths (script errors,
   broken values, page wider than the screen, cut-off texts). The same with the real data: dispatch `research.yml` with
   `inputs[mode]=live_page`, then `python3 tools/live_page.py /tmp/live.html` and check that file too.
   Views by link: `#v=market&m=trend|small`, `#v=trade&b=all|intraday|small|daily|options|crypto`, `#v=strat&r=intraday|small|daily|options|crypto`.
3. Rebuild now (also runs the paper bots — a normal tick in market hours, idle when closed):
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/update.yml/dispatches -f ref=main
   sleep 150; python3 -I tools/run_log.py update.yml
   ```
   Healthy lines: `bot status: active|market closed`, `swing bot: trading day|market closed`,
   `crypto bot: active | filter: on|off | new highs: … | open: N | actions: N` (day and night),
   `options bot: trading day|market closed | books: N`, `options backtest: 44 strategies, real replays N`,
   `fundamentals: key set | 31 symbols | …`, `uploaded N stocks`. `halted` = daily loss limit;
   `key MISSING` = repository secret `FINNHUB_API_KEY` not visible; errors: `--grep 'Error|Traceback'`.
4. Space spot-check (HF MCP): `hf_fs stat …/data.json` (~970 KB), then `cat --offset N --max-bytes 1500`.
   Rough layout: stocks (0–~400 KB) → lists/picks → fundamentals (~430 KB) → bot (~455 KB) → backtest
   (intraday, picks, swing, options with real replays) → swing_bot → options_bot → small_caps →
   small_swing → small_intraday (~868 KB) → crypto_bot (~878 KB) → bt_small → bt_crypto → curves (the end). Bot positions of the Trading tab come from `bot` (~450 KB);
   `small_intraday.positions` is that bot's own view (labels others "other", bracket stops show as null).
   Never cat the whole file.
   To ship code mid-session, cancel the in-progress `update.yml` run (not a queued one) and dispatch a new one — the
   bots are stateless, so a restart is safe. A dispatched run in market hours stays up (loop) until the close or its 330-min budget, then dispatches the next:
   read it while it runs with `gh api repos/TongMaker/trending-stocks-dashboard/actions/runs/<id>/jobs` (logs come
   only when it ends) or just check the Space's `updated` time. `[live] …` lines summarise each step.
5. Repository variables that change live behaviour without code: `BOT_ENABLED`, `BOT_STRATEGY`,
   `BOT_UNIVERSE`, `SWING_STRATEGY`, `INTRADAY_ALLOC`, `SWING_ALLOC`, `LIVE_LOOP` (off = one cycle per run),
   `OPT_STRATEGY`, `OPT_ALLOC` (options bot), `CRYPTO_ALLOC` (default 0.02; 0 = no new buys), `NIGHT_DATA` (s, default 600; needs adding to `update.yml` first), `BOT_EVERY` (s, default 60), `DATA_EVERY` (s, default 120), `LIVE_CHAIN` (off = no overnight chain; cron only).
   One `update.yml` run is normally in progress at any time (the chain); a second one waits in the queue.
6. Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard

Research and export runs share Alpaca's request limit with the live bots: one at a time, stock market closed. If the page's
`updated` time stalls, look for HTTP 429 in the log.

Timing notes: bumping `small_caps.VERSION` makes the next run rebuild the screen first, so bots and page pause ~7 minutes
(positions keep their stops at Alpaca); change `RESEARCH` text without a bump. Run `tools/preview.py` alone, not beside the
tests, and check that it printed "wrote" before trusting a screenshot.
