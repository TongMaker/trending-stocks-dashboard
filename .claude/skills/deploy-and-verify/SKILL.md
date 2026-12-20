---
name: deploy-and-verify
description: Publish changes and confirm the live pipeline and Space are healthy — dispatch the update workflow, read the condensed log, spot-check the Space data without downloading it all.
---
# Deploy and verify

Workflow order (`update.yml`, every 10 min in market hours): `picks.py` → `trader.py` → `swing_trader.py` →
`backtest.py --if-stale` → `fetch_data.py` (+ Finnhub fundamentals, cached daily) → Space upload.

1. `python3 -I tests/run.py` → commit → push to `main` (or PR → CI → merge).
2. UI changes: `python3 -I tools/preview.py /tmp/p.html` (fake data incl. picks + fundamentals) and one
   Playwright screenshot; check desktop and 390-px width for horizontal overflow.
3. Rebuild now (also runs the paper bots — a normal tick in market hours, idle when closed):
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/update.yml/dispatches -f ref=main
   sleep 150; python3 -I tools/run_log.py update.yml
   ```
   Healthy lines: `bot status: active|market closed`, `swing bot: trading day|market closed`,
   `fundamentals: key set | 31 symbols | …`, `uploaded N stocks`. `halted` = daily loss limit;
   `key MISSING` = repository secret `FINNHUB_API_KEY` not visible; errors: `--grep 'Error|Traceback'`.
4. Space spot-check (HF MCP): `hf_fs stat …/data.json` (~600 KB), then `cat --offset N --max-bytes 1500`.
   Rough layout: stocks (0–~400 KB) → lists/picks → fundamentals (~430 KB) → bot → backtest → swing_bot.
   Never cat the whole file.
5. Repository variables that change live behaviour without code: `BOT_ENABLED`, `BOT_STRATEGY`,
   `BOT_UNIVERSE`, `SWING_STRATEGY`, `INTRADAY_ALLOC`, `SWING_ALLOC`.
6. Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard
