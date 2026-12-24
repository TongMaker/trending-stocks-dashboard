# Market Pulse — trending-stocks dashboard + Alpaca paper-trading bots

Static dashboard on the HF Space `Tongmaker/trending-stocks-dashboard`, rebuilt by GitHub Actions every ~2 min in
market hours (`live.py` keeps one run alive through the session; bots tick every 60 s). **Paper-only** bots share the Alpaca account: intraday 10% (`INTRADAY_ALLOC`; 5 methods × 2% on the trending
stocks, long/short, `BOT_STRATEGY`) and the best daily model,
turn-of-the-month on SPY, 90% (`SWING_ALLOC` per daily method; default = the rest split evenly).
History, results and decisions: `.claude/PROGRESS.md` (read its "Current state" first — not the whole file).

## Flow (`.github/workflows/update.yml` → `live.py`: start → loop every 60 s / data every 120 s → successor run)
`picks.py` (top-picks lists → picks.json) → `trader.py` (intraday tick → bot.json) → `options_trader.py` (options tick →
options_bot.json) → `swing_trader.py` (daily tick,
methods in `SWING_STRATEGY`, default `tom` → swing_bot.json) →
`backtest.py --if-stale` (once/day → backtest.json) → `fetch_data.py` (market data, picks' stocks, Finnhub
fundamentals cached daily, the JSONs → `render.py` → uploads index.html + data.json to the Space).

## Files
| file | what | key symbols |
|---|---|---|
| strategy.py | intraday 5-min methods (20 + legacy v2), costs, engine | `Costs`, `add_indicators`/`add_extra`, `Method`, `Rule` (benchmark base), `BENCH_NEW`, `IMPROVED`, `make`, `simulate`, `metrics` |
| swing.py | daily methods (long/short), engine | `Trend` `Pullback` `Regime` `Rotation` `TurnOfMonth` `PicksMomentum`, `SWING_IMPROVED`, `add_ranks`, `simulate` |
| picks.py | day/swing/position pick scores (prev close only), list backtest + hit rates | `UNIVERSE`, `PERIODS`, `rank`, `evaluate`, `annotate_ranks`, `allowed_by_day` |
| fundamentals.py | Finnhub P/E, margins, growth, analysts (needs `FINNHUB_API_KEY`) | `get`, `KPIS` |
| trader.py (2nd instance) | small-company paper bot: `BOT_TAG=sc`, `BOT_UNIVERSE=smallcaps` (screen top 10), `SMALL_INTRADAY_ALLOC` (0.05), `SMALL_STRATEGY` | run by `live.py` (`SMALL_BOT` env) → small_intraday.json |
| trader.py / swing_trader.py | live paper ticks (stateless, read own tagged orders); trader runs several methods, long/short, bracket orders | tags `mp3-<m>-`/`mp3x-<why>-<m>-` and `sw-`/`swx-`; `trader.DEFAULT` |
| research.py | walk-forward variant selection (runs in Actions) | `VARIANTS`, `SWING_VARIANTS`, `main_blend` |
| options.py | SPY option strategies: Black-Scholes on VIX + skew (calibrated to real quotes), `SPECS`, daily simulator | `SPECS`, `simulate`, `calibrate`, `SPLIT` (2018–23 / 2024–26) |
| options_trader.py | options paper bot: several books (`OPT_STRATEGY` "key:weight,…"), trend/VIX gate, shared collateral check, mleg orders | tags `op-<key>-`/`opx-<why>-<key>-` ("+" → "."); `OPT_ALLOC` |
| small_swing.py | small-company paper bot: daily re-ranked top 10 held for days (`ss-` tags) → small_swing.json | `TOP`, `KEEP`, `STOP`, `SMALL_ALLOC`, `SMALL_WEAK` |
| crypto_trader.py | crypto paper bot, every minute 24/7 (`cr-` tags, resting stop-limit) → crypto_bot.json | `RULE`, `CRYPTO_ALLOC` |
| crypto_signals.py / research_crypto.py | crypto signals and coin lists shared by bot and study / the study (mode `crypto`) | methods, fees |
| export_backtests.py | test histories for the Strategies tab → data/bt_small.json, data/bt_crypto.json (committed) | `small`, `crypto`, `--save` |
| research_smallswing.py | multi-day small-company test on corrected data (`research.yml` modes `smallswing`, `smallrefine` = filter/keep grid, `smallconc` = rerun without the best names) | `RULES`, `STOPS` |
| research_smallday.py | intraday trading of newer companies: 8 daily lists × 20 methods, measured spreads, SIP volumes (`research.yml` modes `smallday`, `smallday_probe`; ~35 min) | `RULES`, `GRID`, `START`, `IS_END` |
| research_smallintraday.py | intraday methods (5-min only) on the daily small-company top 10 + optimisation grid (`research.yml` mode `smallintraday`) | `OPT_GRID`, `START`, `IS_END` |
| research_smallcaps.py | small-company score research: 43 monthly snapshots, KPI ICs, score variants, IS/OOS (`research.yml` mode `smallcaps`) | `VARIANTS` |
| research_stops.py | stop rules for the small-company and intraday bots (row 40) | `small_policies`, `INTRA`, `with_stop` |
| small_caps.py | Market → Small companies: daily scan of Alpaca's listed stocks, newer than 3 y, 10 KPIs as percentiles, weighted score, 3-month look-back check | `KPIS`, `DEFAULT_WEIGHTS`, `screen`, `run` |
| options_real.py | real-price replay pricer (Alpaca historical SPY option bars, Feb 2024 →) | `RealPricer` |
| research_options.py | options research + model check vs real quotes (`research.yml` mode `options`) | `run_all`, `model_check` |
| earnings.py | earnings-day research: event dates (volume / gap / news / SEC EDGAR), intraday + drift rules, summary | `LARGE_CAPS`, `find_events`, `intraday_trades`, `drift_trades` |
| metalabel.py | meta-label ML filter (features at the signal bar, HistGradientBoosting, `Vetoed` wrapper) — research only | `features`, `fit`, `Vetoed` |
| blend.py | best daily model: fixed / trailing-performance mixes of the daily methods | `RULES`, `blend`, `weights` |
| backtest.py | daily full-cost backtest for the dashboard | `VERSION` (bump when rules/format change) |
| alpaca_api.py | stdlib REST client; trading hard-wired to the PAPER endpoint | `trade`, `bars` |
| templates/dashboard.html | whole UI (~1330 lines; tabs Market / Trading / Strategies) — grep, don't read | `allBots`, `renderTrade`, `renderStrat`, `renderBT`, `renderOptions`, `renderSmall`, `renderLists`, `renderFund`, `renderWhy`, `METHOD_INFO`, `lineChart` |
| tests/ | offline suite + in-memory broker | `python -I tests/run.py` |
| live.py | market-hours loop: bots every `BOT_EVERY` s, dashboard every `DATA_EVERY` s, dispatches its successor | `LIVE_LOOP=off` |
| tools/ | `run_log.py` (condensed Actions logs), `preview.py` (offline UI preview) | |

## Rules
- Paper trading only. Never put keys in code, commits, logs or chat; they live in repo secrets.
- This sandbox cannot reach Alpaca: test with `tests/` mocks; run research/backtests via Actions.
- After every meaningful change update `.claude/PROGRESS.md` (`.claude/skills/progress-log`).
- Change rules only through walk-forward (`.claude/skills/walk-forward-research`): choose on in-sample, report
  out-of-sample, record both in the comment above `IMPROVED` / `SWING_IMPROVED`, bump `backtest.VERSION`.
- Run `python -I tests/run.py` before every push. Generated JSON/HTML is gitignored — never commit it.

## Token savers
- Never read data.json / index.html / *.json outputs (denied in `.claude/settings.json`). For the live Space use
  HF `hf_fs stat` then `cat --offset/--max-bytes` on the part you need.
- Actions logs: `python -I tools/run_log.py [workflow.yml|run_id] [--table] [--grep RE]` instead of raw zips.
- UI work: `python -I tools/preview.py` + one Playwright screenshot, not repeated full-page reads.
- `gh api`: dispatch/runs/logs work; `actions/secrets` is blocked from this sandbox.
