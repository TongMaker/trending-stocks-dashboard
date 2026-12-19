---
name: deploy-and-verify
description: Publish changes and confirm the live pipeline and Space are healthy — dispatch the update workflow, read the condensed log, spot-check the Space data without downloading it all.
---
# Deploy and verify

1. `python3 -I tests/run.py` → commit → push to `main` (or PR → merge).
2. Optional UI check offline: `python3 -I tools/preview.py /tmp/p.html`, one Playwright screenshot.
3. Rebuild now (otherwise the next scheduled run does it). This also runs both paper bots — fine when the market
   is closed; during market hours it is a normal tick:
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/update.yml/dispatches -f ref=main
   sleep 120; python3 -I tools/run_log.py update.yml
   ```
   Healthy: `bot status: active|market closed`, `swing bot: trading day|market closed`, `uploaded 10 stocks`.
   `halted` = daily loss limit; `error` = read `--grep 'Error|Traceback'`.
4. Space spot-check (HF MCP): `hf_fs stat hf://spaces/Tongmaker/trending-stocks-dashboard/data.json`, then
   `cat --offset N --max-bytes 1500` around the key you need (`"bot":`, `"swing_bot":`, `"backtest":` are near
   the end). Never cat the whole file.
5. Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard (tab "Paper trading bot").
