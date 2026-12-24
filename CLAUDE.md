# Market Pulse — trending-stocks dashboard + Alpaca paper-trading bots

Static dashboard on the HF Space `Tongmaker/trending-stocks-dashboard`, fed by one long GitHub Actions run (`live.py`).
**Paper-only** bots share one Alpaca account; each reads back its own tagged orders and never touches the others' positions.

| bot | share (repository variable) | file |
|---|---|---|
| daily: SPY above its 200-day average + month turn + year end (`core`) | 70% (`SWING_ALLOC`; default = what the others leave) | swing_trader.py |
| trending stocks, 5 intraday methods — **paused since Dec 24, like the small 5-minute bot** (`INTRADAY_LIVE=on` resumes both) | 10%, in cash (`INTRADAY_ALLOC`, `BOT_STRATEGY`) | trader.py |
| small companies: held for days / 5-minute | 10% (`SMALL_ALLOC`) / 5% (`SMALL_INTRADAY_ALLOC`), `SMALL_MODE` | small_swing.py / trader.py |
| options: weekly SPY put spread | 25% of equity as maximum collateral (`OPT_STRATEGY`) | options_trader.py |
| crypto, around the clock | 2% (`CRYPTO_ALLOC`) | crypto_trader.py |

History, results and decisions: `.claude/PROGRESS.md` (read its "Current state" first — not the whole file).

## Flow (`.github/workflows/update.yml` → `live.py`, one loop once a minute, hands over to a new run every 330 min)
crypto_trader every minute, always · stock bots every 60 s in the session, every 5 min in the 90 min before the open ·
once a day in the background: the newest `data/` from main (monthly weights; at night also before every page update: the evening record), `picks.py`, `backtest.py --if-stale`, `small_caps.py --if-stale` · `fetch_data.py` in the
background every 2 min (10 min while the market is closed): market data + every bot's JSON report → `render.py` →
index.html + data.json on the Space. Reports are written with `common.write_json` (atomic), because the page is built
while the bots run.

## Files
| file | what | key symbols |
|---|---|---|
| strategy.py | intraday 5-min methods (20 + legacy v2), costs, engine | `Costs`, `add_indicators`/`add_extra`, `Method`, `Rule` (benchmark base), `BENCH_NEW`, `IMPROVED`, `make`, `simulate`, `metrics` |
| swing.py | daily methods (long/short), engine | `Trend` `Pullback` `Regime` `Rotation` `TurnOfMonth` `PicksMomentum`, `SWING_IMPROVED`, `add_ranks`, `simulate` |
| picks.py | day/swing/position pick scores (prev close only), list backtest + hit rates | `UNIVERSE`, `PERIODS`, `rank`, `evaluate`, `annotate_ranks`, `allowed_by_day` |
| fundamentals.py | Finnhub P/E, margins, growth, analysts (needs `FINNHUB_API_KEY`) | `get`, `KPIS` |
| trader.py (2nd instance) | small-company paper bot: `BOT_TAG=sc`, `BOT_UNIVERSE=smallcaps` (screen top 10), `SMALL_INTRADAY_ALLOC` (0.05), `SMALL_STRATEGY` | run by `live.py` (`SMALL_BOT` env) → small_intraday.json |
| trader.py / swing_trader.py | live paper ticks; trader runs several methods, long/short, bracket orders, no entry when bid and ask are > 0.3% apart (`MAX_GAP`), half days end earlier (`last_flatten`, `entry_end`); swing decides once a day and sends a market order that waits for the open (no `opg`: the paper account let one expire), another follows if that one is rejected or expires | tags `mp3-<m>-`/`mp3x-<why>-<m>-` and `sw-`/`swx-`; `trader.DEFAULT` |
| research.py | walk-forward variant selection (runs in Actions) | `VARIANTS`, `SWING_VARIANTS`, `main_blend` |
| options.py | SPY option strategies: Black-Scholes on VIX + skew (calibrated to real quotes), `SPECS`, daily simulator | `SPECS`, `simulate`, `calibrate`, `SPLIT` (2018–23 / 2024–26) |
| options_trader.py | options paper bot: several books (`OPT_STRATEGY` "key:weight,…"), trend/VIX gate, shared collateral check, mleg orders | tags `op-<key>-`/`opx-<why>-<key>-` ("+" → "."); `OPT_ALLOC` |
| small_swing.py | small-company paper bot: daily re-ranked top 10 held for days, trades from 10:35 ET (`ss-` tags) → small_swing.json | `TOP`, `KEEP`, `STOP`, `FROM`, `SMALL_ALLOC`, `SMALL_WEAK` |
| crypto_trader.py | crypto paper bot, every minute 24/7 (`cr-`/`crx-` tags, no fixed stop while `RULE["stop"]` is 0), one decision per UTC day → crypto_bot.json (KPI ranking) | `RULE`, `WEIGHTS` (from data/trained.json), `FIXED_WEIGHTS` (fallback), `CRYPTO_ALLOC` |
| crypto_signals.py / research_crypto.py | coin KPIs, scores, filters and rules shared by bot and study / the study (modes `crypto`, `crypto_refine`) | `KPIS`, `rule`, `build`, `BASE` |
| retrain.py | **monthly training** (`retrain.yml`, first days of the month): learns the KPI weights of the small-company and coin rankings again from the last 3 years (`MEMORY`) and commits `data/trained.json` + test histories. The bots always trade the newest usable weights; the comparison with the fixed ones is information only. Dry run: `research.yml` mode `daily_crypto_retrain` | `Small`, `Coins`, `MEMORY`, `compare`, `live_lists` |
| journal.py | **permanent record of the live bots** (`journal.yml`, evenings, commits `data/live/<month>/`): orders, fills with bid/ask and cost, cash, closed trades with their best and worst moment, holdings, day results, rankings used (columns: `data/live/README.md`). Catches up missed days; never writes the account number | `load(name)`, `decisions()`, `private`, `quote` |
| livecheck.py | **live against the test**: runs the backtest engines on the live days with the recorded rankings → `data/live/compare.json` → panel on the Strategies tab. Practice run: `research.yml` mode `livecheck` | `START`, `small_test`, `daily_test`, `crypto_test`, `live_line` |
| research_window.py / research_memory.py | how much history to learn from: rankings (`daily_window`, `crypto_window`) / 5-minute trading (`intraday_memory`) | `MEMORY` |
| export_backtests.py | helpers for the test histories of the Strategies tab (data/bt_small.json, data/bt_crypto.json, written by retrain.py) | `pack`, `packed`, `crypto_histories` |
| research_daily.py | full-market daily bars since 2018 incl. delisted names (Actions cache): day/night legs, long small-company test, real quoted costs, time of day (`research.yml` modes `daily_*`, row 45) | `panel`, `book` (also starts from given holdings, `pos0`), `quotes`, `timing`, `compare` (two downloads) |
| research_smallswing.py | multi-day small-company test on corrected data (`research.yml` modes `smallswing`, `smallrefine` = filter/keep grid, `smallconc` = rerun without the best names) | `RULES`, `STOPS` |
| research_smallday.py | intraday trading of newer companies: 8 daily lists × 20 methods, measured spreads, SIP volumes (`research.yml` modes `smallday`, `smallday_probe`; ~35 min) | `RULES`, `GRID`, `START`, `IS_END` |
| research_stops.py | stop rules for the small-company and intraday bots (row 40) | `small_policies`, `INTRA`, `with_stop` |
| small_caps.py | Market → Small companies: daily scan of Alpaca's listed stocks, newer than 3 y, 10 KPIs as percentiles, weighted score, 3-month look-back check | `KPIS`, `DEFAULT_WEIGHTS` (from data/trained.json), `FIXED_WEIGHTS` (fallback), `screen`, `run` |
| options_real.py | real-price replay pricer (Alpaca historical SPY option bars, Feb 2024 →) | `RealPricer` |
| research_options.py | options research + model check vs real quotes (`research.yml` mode `options`) | `run_all`, `model_check` |
| earnings.py | earnings-day research: event dates (volume / gap / news / SEC EDGAR), intraday + drift rules, summary | `LARGE_CAPS`, `find_events`, `intraday_trades`, `drift_trades` |
| metalabel.py | meta-label ML filter (features at the signal bar, HistGradientBoosting, `Vetoed` wrapper) — research only | `features`, `fit`, `Vetoed` |
| blend.py | best daily model: fixed / trailing-performance mixes of the daily methods | `RULES`, `blend`, `weights` |
| backtest.py | daily full-cost backtest for the dashboard | `VERSION` (bump when rules/format change) |
| alpaca_api.py | stdlib REST client; trading hard-wired to the PAPER endpoint | `trade`, `bars` |
| templates/dashboard.html | whole UI (~1600 lines; tabs Market / Trading / Strategies; font embedded by render.py) — grep, don't read | `allBots`, `botHow`, `nextSteps`, `palItems`, `renderTrade`, `renderStrat`, `renderBT`, `renderOptions`, `renderSmall`, `renderLists`, `renderFund`, `renderWhy`, `METHOD_INFO`, `lineChart` |
| tests/ | offline suite + in-memory broker | `python -I tests/run.py` |
| live.py | the runner: phases open / pre / closed, background jobs, hand-over | `BOTS`, `PAGE`, `LIVE_LOOP=off` |
| common.py | helpers every bot shares: `ts`, `f`, `Actions` (log), `trade_stats`, `read_json`, `write_json`, `trained` (weights of the last training or the fixed ones), `LIVE` | |
| tools/ | `run_log.py` (condensed Actions logs), `preview.py` (offline UI preview), `live_page.py` (the same with the real published data, via mode `live_page`), `check_page.js` (all views at 10 widths), `order_check.py` (mode `order_check`: a $12 Bitcoin round trip on the paper account), `rehearsal.py` (a whole simulated session of all stock bots sharing one account) | |

## Rules
- Paper trading only. Never put keys in code, commits, logs or chat; they live in repo secrets.
- This sandbox cannot reach Alpaca: test with `tests/` mocks; run research/backtests via Actions.
- After every meaningful change update `.claude/PROGRESS.md` (`.claude/skills/progress-log`).
- Change rules only through walk-forward (`.claude/skills/walk-forward-research`): choose on in-sample, report
  out-of-sample, record both in the comment above `IMPROVED` / `SWING_IMPROVED`, bump `backtest.VERSION`.
- Run `python -I tests/run.py` before every push. Generated JSON/HTML is gitignored — never commit it (exception: `data/`, written by the monthly training and the evening journal).
- Those jobs commit to `main` on their own: `git pull --ff-only origin main` before every push.

## Token savers
- Never read data.json / index.html / *.json outputs (denied in `.claude/settings.json`). For the live Space use
  HF `hf_fs stat` then `cat --offset/--max-bytes` on the part you need.
- Actions logs: `python -I tools/run_log.py [workflow.yml|run_id] [--table] [--grep RE]` instead of raw zips.
- UI work: `python -I tools/preview.py` + one Playwright screenshot, not repeated full-page reads.
- `gh api`: dispatch/runs/logs work; `actions/secrets` is blocked from this sandbox.
