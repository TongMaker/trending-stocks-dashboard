# Market Pulse — trending-stocks dashboard + Alpaca paper-trading bots

Static dashboard on the HF Space `Tongmaker/trending-stocks-dashboard`, fed by one long GitHub Actions run (`live.py`).
**Paper-only** bots share one Alpaca account; each reads back its own tagged orders and never touches the others' positions.

| bot | share (repository variable) | file |
|---|---|---|
| daily: SPY above its 200-day average + month turn + year end (`core`) | 70% (`SWING_ALLOC`; default = what the others leave) | swing_trader.py |
| trending stocks, 5 intraday methods, no trade against the live news — **paused since Dec 24, like the small 5-minute bot** (`INTRADAY_LIVE=on` resumes both) | 10%, in cash (`INTRADAY_ALLOC`, `BOT_STRATEGY`) | trader.py |
| small companies: held for days / 5-minute | 10% (`SMALL_ALLOC`) / 5% (`SMALL_INTRADAY_ALLOC`) | small_swing.py / trader.py |
| options: weekly SPY put spread | 25% of equity as maximum collateral (`OPT_STRATEGY`) | options_trader.py |
| crypto, around the clock | 2% (`CRYPTO_ALLOC`) | crypto_trader.py |

History, results and decisions: `.claude/PROGRESS.md` (read its "Current state" first — not the whole file).

## Flow (`.github/workflows/update.yml` → `live.py`, one loop once a minute, hands over to a new run every 330 min)
crypto_trader every minute, always · stock bots every 60 s in the session, every 5 min in the 90 min before the open, then `account.py` ·
once a day in the background: the newest `data/` from main (monthly weights; at night also before every page update: the evening record), `picks.py`, `backtest.py --if-stale`, `small_caps.py --if-stale` · `fetch_data.py` in the
background every 2 min (10 min while the market is closed): market data + everything in `run/` + `data/` → `render.py` →
index.html + data.json on the Space.

## Prices: one source per purpose
- **Finished days: always the full market** (`A.bars(..., **A.full_market())`, SIP; the free plan has it 15 minutes late): rankings, training, SPY filter, picks,
  daily tests, comparison, Market tab. **The running session: IEX**, the only feed without a delay (today's price, 5- and 15-minute bars).
- What the bots rank by and what the training learns from must be the same numbers: `small_caps.screen` = `research_daily.panel` + `score_of`
  (`tests/test_small_caps.py` compares them; on real data: `research.yml` mode `daily_live`, for coins `crypto_live`). Change both or neither.
- **Complete or an error.** Every long download uses `long=True` (`alpaca_api.patient`: ~140 requests a minute, refused ones asked again, then it fails). Never catch an
  error inside a data load and go on: a stock or coin that is missing changes every rank, and the bot sells what is not on its list.

## Data: three places, one name per bot
Names, everywhere the same (`common.BOTS`): `trending_5min` · `small_5min` · `small` · `daily` · `options` · `crypto`. "other" = orders no bot placed.
- **`run/<name>.json`** — what the running machine knows now; never committed. Written only through `common.run_bot` / `write_run` (atomic: the page is built
  while the bots run). Every bot's report has one shape: `bot, as_of, enabled, alloc, status (active | market closed | in cash | halted | paused | error),
  positions, trades (latest 60, newest first), stats, by_method, pending, actions` + the bot's own details. Rows come from `common.position` / `common.trip`.
  A failed round keeps the last good report with `status: error`. Also there: `account`, `picks`, `backtest`, `small_caps`, caches.
- **page data** (`fetch_data.collect`, `DATA` in the scripts, data.json on the Space): `code, updated, feed, source · account · bots{name} · curves{name} ·
  market{trend, small}{stocks, lists, picks} · small_caps · fundamentals · tests{trending_5min, daily, options, picks, small, crypto} · training · compare · qqq_rule`.
- **`data/`** — the permanent record, committed by the evening journal and the monthly training (columns: `data/live/README.md`): `trained.json` (weights), `bt_*.json`
  (test histories), `listed.json` (companies first listed long before their first price at Alpaca: never "new", live or in tests), `live/` (orders, fills, trades, decisions).

## Files
| file | what | key symbols |
|---|---|---|
| strategy.py | intraday 5-min methods (20 + legacy v2), costs, engine | `Costs`, `add_indicators`/`add_extra`, `Method`, `Rule` (benchmark base), `BENCH_NEW`, `IMPROVED`, `make`, `simulate`, `metrics` |
| swing.py | daily methods (long/short), engine | `Trend` `Pullback` `Regime` `Rotation` `TurnOfMonth` `PicksMomentum`, `SWING_IMPROVED`, `add_ranks`, `simulate` |
| picks.py | day/swing/position pick scores (prev close only), list backtest + hit rates | `UNIVERSE`, `PERIODS`, `rank`, `evaluate`, `annotate_ranks`, `allowed_by_day` |
| fundamentals.py | Finnhub P/E, margins, growth, analysts (needs `FINNHUB_API_KEY`) | `get`, `KPIS` |
| trader.py | both 5-minute bots (`python trader.py trending_5min` / `small_5min`): several methods, long/short, bracket orders, no entry when bid and ask are > 0.3% apart (`MAX_GAP`), half days end earlier (`last_flatten`, `entry_end`) | `setup`, `LIVE_ENTRIES`, tags `mp3-<m>-`/`mp3x-<why>-<m>-`, `sc-`/`scx-` |
| swing_trader.py | daily SPY bot: decides once a day and sends a market order that waits for the open (no `opg`: the paper account let one expire); another follows if that one is rejected or expires | tags `sw-<m>-`/`swx-<why>-<m>-` |
| research.py | walk-forward variant selection (runs in Actions) | `VARIANTS`, `SWING_VARIANTS`, `main_blend` |
| options.py | SPY option strategies: Black-Scholes on VIX + skew (calibrated to real quotes), `SPECS`, daily simulator | `SPECS`, `simulate`, `calibrate`, `SPLIT` (2018–23 / 2024–26) |
| options_trader.py | options paper bot: several books (`OPT_STRATEGY` "key:weight,…"), trend/VIX gate, shared collateral check, mleg orders | tags `op-<key>-`/`opx-<why>-<key>-` ("+" → "."); `OPT_ALLOC` |
| small_swing.py | small-company paper bot: daily re-ranked top 10 held for days, trades from 10:35 ET (`ss-` tags) | `TOP`, `KEEP`, `STOP`, `FROM`, `SMALL_ALLOC`, `SMALL_WEAK` |
| crypto_trader.py | crypto paper bot, every minute 24/7 (`cr-`/`crx-` tags, no fixed stop while `RULE["stop"]` is 0), one decision per UTC day; reports the KPI ranking | `RULE`, `WEIGHTS` (from data/trained.json), `FIXED_WEIGHTS` (fallback), `CRYPTO_ALLOC` |
| crypto_signals.py / research_crypto.py | coin KPIs, scores, filters and rules shared by bot and study / the study (modes `crypto`, `crypto_refine`; `crypto_live` = today's live ranking next to the test's) | `KPIS`, `rule`, `build`, `BASE` |
| retrain.py | **monthly training** (`retrain.yml`, first days of the month): learns the KPI weights of the small-company and coin rankings again from the last 3 years (`MEMORY`) and commits `data/trained.json` + test histories. The bots always trade the newest usable weights; the comparison with the fixed ones is information only. Dry run: `research.yml` mode `daily_crypto_retrain` | `Small`, `Coins`, `MEMORY`, `compare`, `live_lists` |
| journal.py | **permanent record of the live bots** (`journal.yml`, evenings, commits `data/live/<month>/`): orders, fills with bid/ask and cost, cash, closed trades with their best and worst moment, holdings, day results, rankings used (columns: `data/live/README.md`). Catches up missed days; never writes the account number | `load(name)`, `decisions()`, `private`, `quote` |
| livecheck.py | **live against the test**: runs the backtest engines on the live days with the recorded rankings → `data/live/compare.json` → panel on the Strategies tab. Practice run: `research.yml` mode `livecheck` | `START`, `small_test`, `daily_test`, `crypto_test`, `live_line` |
| tracked.py | **a ranking that is only followed, no orders**: rates every recorded small-company list by company quality (SEC filings known the evening before; `journal.yml`, needs the secret `SEC_USER_AGENT`) → `data/live/<month>/quality.jsonl`; `livecheck.follow` runs the engine with and without the worst third → blocks on the Trading tab. Judged after `UNTIL` by the rule in its docstring. `research.yml` mode `small_quality_live` checks it against the study | `ratings`, `collect`, `rated`, `UNTIL` |
| tracked_qqq.py | **a rule that is only followed, no orders** (block trending): the noise area on QQQ through the study's own functions, one line per finished session (`journal.yml`) → `data/live/<month>/qqq.jsonl` + `qqq.json` → blocks on Trading → Trending stocks. Counted from Jan 4 2027, judged after `UNTIL` by the rule in its docstring. `research.yml` mode `math_noise_live` checks it against the study | `calculate`, `record`, `page`, `START`, `UNTIL`, `DROP` |
| research_window.py / research_memory.py | how much history to learn from: rankings (`daily_window`, `crypto_window`) / 5-minute trading (`intraday_memory`) | `MEMORY` |
| research_step.py | research: training window moved every day / week / month, for every window length (modes `daily_step`, `crypto_step`; 5-minute methods: `intraday_memory`) | `verdict` |
| news.py / research_news.py | **news as a factor of the trending block** (Finnhub, one year back): collect → clean (`kind`) → tone → weight (`weigh`) → fade (`News`) → relative to the other stocks (`relative`). **Live since Dec 26, only while `INTRADAY_LIVE=on`:** live.py runs `news.py` in the background → `run/news.json`; trader.py opens no trade against the news (`against`) and none when it is older than 30 min / the study: events, learned model, top-10 list, signals, the rule in the engine, live = study (modes `trending_news_fetch`, ~50 min, then `trending_news`, `_filter`, `_live`) | `H`, `LIMIT`, `STALE`, `NAMES`, `ECHO`, `OPINION` |
| export_backtests.py | helpers for the test histories of the Strategies tab (data/bt_small.json, data/bt_crypto.json, written by retrain.py) | `pack`, `packed`, `crypto_histories` |
| research_daily.py | full-market daily bars since 2018 incl. delisted names (Actions cache): day/night legs, long small-company test, real quoted costs, time of day (`research.yml` modes `daily_*`, row 45) | `panel`, `book` (also starts from given holdings, `pos0`), `quotes`, `timing`, `compare` (two downloads), `live_list`, `listed` |
| research_smallswing.py | multi-day small-company test on corrected data (`research.yml` modes `smallswing`, `smallrefine` = filter/keep grid, `smallconc` = rerun without the best names) | `RULES`, `STOPS` |
| research_smallday.py | intraday trading of newer companies: 8 daily lists × 20 methods, measured spreads, SIP volumes (`research.yml` modes `smallday`, `smallday_probe`; ~35 min) | `RULES`, `GRID`, `START`, `IS_END` |
| research_cheap.py | cheaper trading for the small-company 5-minute methods: 36 ways to place orders × 208 setups, each stock's own measured price gap, check at real quotes (`cheap_fetch` ~70 min once, then `cheap_run`); its `book` equals `strategy.simulate` when nothing is changed (tests/test_cheap.py) | `ORDERS`, `CAPS`, `TURNS` |
| research_quality.py | do the companies' own numbers (SEC filings, each from its filing date) improve the multi-day small-company ranking, and are 20 stocks better than 10? (`small_quality_fetch` once, then `small_quality`) | `PARTS`, `snapshot`, `raw_parts`, `quality` |
| research_trending.py | trending stocks held for days or weeks (`daily_trending`; `daily_trending_inside` = how well each signal ranks): 480 setups on the most traded stocks since 2018, every month the best of the months before trade the next one; the same search on random rankings as a yardstick | `signals`, `library`, `search`, `learned` |
| intraday_data.py | 5-minute bars of the full market since 2018 for three groups with monthly lists made without hindsight (100 most traded, 100 newer, 40 funds) and the measured gap between bid and ask (`math_fetch`, almost 3 hours once, Actions cache `us_5min.npz`; never publish the bars) | `sessions`, `utc`, `slots`, `gaps` |
| research_math.py | **mathematics and quantum models inside one day** (`math_signals`, `math_learn`, `math_funds`; input `group` = fund / trend / small): 40 signals, monthly search, learning, simulated quantum circuit, index funds; pass rule in the docstring | `Market`, `Group`, `signals`, `judge` |
| research_today.py | yardstick for the row above (`math_today`): today's methods of both 5-minute bots on the same nine years, lists and costs | `lists`, `year` |
| research_noise.py | the one published rule that stood out in research_math.py (noise area on the Nasdaq fund QQQ), tested on years no study had read (`math_noise`): 2016-17, chance, dearer and later orders, real quotes, IEX prices; pass rule in the docstring | `fetch`, `as_group`, `quoted` |
| research_play.py | opening breakouts in the "stocks in play" of the whole market (`math_play_fetch` ~60 min once, then `math_play`): 1-minute bars since 2018, order prices measured on 500 real breakouts | `trade`, `trades`, `daily` |
| research_stops.py | stop rules for the small-company and intraday bots (row 40) | `small_policies`, `INTRA`, `with_stop` |
| small_caps.py | Market → Small companies: daily scan of Alpaca's listed stocks, newer than 3 y, 10 KPIs as percentiles, weighted score, 3-month look-back check | `KPIS`, `DEFAULT_WEIGHTS` (from data/trained.json), `FIXED_WEIGHTS` (fallback), `screen`, `run` |
| options_real.py | real-price replay pricer (Alpaca historical SPY option bars, Feb 2024 →); strikes by the market's own delta, as the live bot takes them | `RealPricer`, `implied_delta` |
| research_options.py | options research + model check vs real quotes (`research.yml` mode `options`; `options_strikes` = same rule, four ways to choose the strike) | `run_all`, `model_check`, `main_strikes` |
| earnings.py | earnings-day research: event dates (volume / gap / news / SEC EDGAR), intraday + drift rules, summary | `LARGE_CAPS`, `find_events`, `intraday_trades`, `drift_trades` |
| metalabel.py | meta-label ML filter (features at the signal bar, HistGradientBoosting, `Vetoed` wrapper) — research only | `features`, `fit`, `Vetoed` |
| blend.py | best daily model: fixed / trailing-performance mixes of the daily methods | `RULES`, `blend`, `weights` |
| backtest.py | daily full-cost backtest for the dashboard | `VERSION` (bump when rules/format change) |
| alpaca_api.py | stdlib REST client; trading hard-wired to the PAPER endpoint | `trade`, `bars`, `full_market` |
| templates/ + render.py | the page, joined into one self-contained index.html: `dashboard.html` (frame), `page.css`, `js/` = `core` (helpers, `block`, `tiles`, `table`, number formats), `charts` (`lineChart`, `barChart`, …), `market`, `trading`, `options`, `strategies`, `app` (views, links, search, refresh) | every view returns blocks from `block({title, sub, w, tools, note}, …)`; one render path: `update()` |
| tests/ | offline suite + in-memory broker | `python -I tests/run.py` |
| live.py | the runner: phases open / pre / closed, background jobs, hand-over | `STOCK_BOTS`, `BOTS`, `PAGE`, `LIVE_LOOP=off` |
| fetch_data.py | builds the page data and uploads the page | `collect` |
| account.py / curves.py | the account report (day's gain per bot, so that the parts add up to the account) / each bot's gain over time, from price bars or the record | `today_by_bot`, `latest_prices` (after the close the page takes prices from the account), `all_curves` |
| common.py | what every bot shares: names, clock, `position`, `trip`, `long_book` (orders → holdings and trades), `run_bot` (the frame of a report), `closings`, `spy_trend` (the one market filter), `Actions` (log), `trade_stats`, `read_run`/`write_run`, `published` (last page data), `trained` (weights of the last training or the fixed ones) | `BOTS`, `ET` |
| guide/ | the interactive explanation: `how-it-works.html` is built from `page.html`, `page.css`, `js/`, `data.json` by `build.py`; `data.py` / `examples.py` / `export.py` collect the data; `fetch_data.py` puts it online beside the page (Guide button); **`check.py` after every change** (page formulas = bot code, all controls at six widths) | |
| tools/ | `run_log.py` (condensed Actions logs), `preview.py` (offline UI preview), `live_page.py` (the same with the real published data, via mode `live_page`, which also runs `live_click.js`: visits the Space and clicks the Guide button), `check_page.js` (all views at 10 widths), `order_check.py` (mode `order_check`: a $12 Bitcoin round trip on the paper account), `rehearsal.py` (a whole simulated session of all stock bots sharing one account) | |

## Rules
- **One block at a time** (the user's rule, Dec 26 2026): blocks = trending · small companies · daily SPY · options · crypto · dashboard. When the user names a block, read and change only
  that block. Trending = `picks.py`, `trader.py` + `strategy.py` (shared with the small 5-minute bot: keep that bot's behaviour unchanged), `news.py`, `research_news.py`, `metalabel.py`, `tracked_qqq.py`, the intraday studies, its part of the page and its tests.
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
