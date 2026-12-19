# Market Pulse — trending-stocks dashboard + Alpaca paper-trading bots

Static dashboard on the HF Space `Tongmaker/trending-stocks-dashboard`, rebuilt by GitHub Actions every 10 min in
market hours. Two **paper-only** bots share the Alpaca account 50/50: intraday ORB and daily turn-of-the-month.
History, results and decisions: `docs/PROGRESS.md` (read its "Current state" first — not the whole file).

## Flow (`.github/workflows/update.yml`)
`trader.py` (intraday tick → bot.json) → `swing_trader.py` (daily tick → swing_bot.json) →
`backtest.py --if-stale` (once/day → backtest.json) → `fetch_data.py` (market data + the JSONs → `render.py` →
uploads index.html + data.json to the Space).

## Files
| file | what | key symbols |
|---|---|---|
| strategy.py | intraday 5-min methods, costs, engine | `Costs`, `add_indicators`, `Method`, `V3` `ORB` `MeanReversion` `LateMomentum` `LegacyV2`, `IMPROVED`, `make`, `simulate`, `metrics` |
| swing.py | daily methods (long/short), engine | `Trend` `Pullback` `Regime` `Rotation` `TurnOfMonth`, `SWING_IMPROVED`, `add_ranks`, `simulate` |
| trader.py / swing_trader.py | live paper ticks (stateless, read own tagged orders) | tags `mp3-`/`mp3x-` and `sw-`/`swx-` |
| research.py | walk-forward variant selection (runs in Actions) | `VARIANTS`, `SWING_VARIANTS` |
| backtest.py | daily full-cost backtest for the dashboard | `VERSION` (bump when rules/format change) |
| alpaca_api.py | stdlib REST client; trading hard-wired to the PAPER endpoint | `trade`, `bars` |
| templates/dashboard.html | whole UI (~870 lines) — grep, don't read | `renderBT`, `renderBot`, `renderSwingBot`, `METHOD_INFO`, `lineChart` |
| tests/ | offline suite + in-memory broker | `python -I tests/run.py` |
| tools/ | `run_log.py` (condensed Actions logs), `preview.py` (offline UI preview) | |

## Rules
- Paper trading only. Never put keys in code, commits, logs or chat; they live in repo secrets.
- This sandbox cannot reach Alpaca: test with `tests/` mocks; run research/backtests via Actions.
- Change rules only through walk-forward (`.claude/skills/walk-forward-research`): choose on in-sample, report
  out-of-sample, record both in the comment above `IMPROVED` / `SWING_IMPROVED`, bump `backtest.VERSION`.
- Run `python -I tests/run.py` before every push. Generated JSON/HTML is gitignored — never commit it.

## Token savers
- Never read data.json / index.html / *.json outputs (denied in `.claude/settings.json`). For the live Space use
  HF `hf_fs stat` then `cat --offset/--max-bytes` on the part you need.
- Actions logs: `python -I tools/run_log.py [workflow.yml|run_id] [--table] [--grep RE]` instead of raw zips.
- UI work: `python -I tools/preview.py` + one Playwright screenshot, not repeated full-page reads.
- `gh api`: dispatch/runs/logs work; `actions/secrets` is blocked from this sandbox.
