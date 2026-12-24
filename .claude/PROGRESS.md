# Progress log

## Current state (2026-12-24, 13:20 ET, after the early close; next session Mon Dec 28)
- **First full day (page of 13:07 ET, recorded in `data/live/`):** equity $100,764.33 (+$362.31 today). Gain since each bot started: options +$547.00 (the open
  put), daily SPY +$158.26 (68 SPY bought at $737.15), small companies multi-day +$58.89 (three closed trades +$46.80, ten holdings), small 5-minute −$6.71, trending −$4.68,
  crypto $0 (no trade yet). Checked at 14:24 ET: every bot's gain recalculated from `fills.csv` equals its report to the cent, and start value $100,015.35 + gains − fees
  gives the account's $100,802.45 to within 3 cents. Both 5-minute bots paused, flat, no trades today. All ten small-company holdings have their 15% stop resting at Alpaca over Christmas.
- **New for Monday (row 56):** the small-company bot ranks from the same list as its test. By the prices of Dec 24 it sells WHK and AII (under $10M traded a day) from 10:35 ET and buys two others.
- **Watch on Monday:** SPY closed at $740.23 against a 200-day average of $737.04, so the market filter turns ON for the first time: the small-company bot buys at full
  instead of half size and the daily bot keeps its SPY past Jan 7. **The options bot still opens nothing:** its old put ties up $72,600 until Jan 22, 2027, its limit is
  ~$25,200 (earlier notes and answers said it would sell spreads as soon as SPY is above its average; wrong). So the open question to the user, pausing new option trades
  (row 49: about nothing earned over 18 years of modelled prices), only matters from Jan 22 on.
- **Account (paper, ~$100k):** six bots (`daily`, `trending_5min`, `small`, `small_5min`, `options`, `crypto`), all stateless (they read back their own tagged orders); trading client is
  hard-wired to Alpaca's PAPER endpoint. Repo is **public** (free Actions minutes).
- **Daily (70%, `SWING_STRATEGY=core`, since Dec 23):** SPY while it closed above its 200-day average, always through
  the month turn (last session's open → open of session 4) and, since Dec 24, the last five sessions of the year. Buys are cut to what
  the account may hold overnight (`regt_buying_power`; the short put uses ~$73k of it). 1994–2026 evidence in `swing.Core`; TOM alone made only
  0.7–5.8% a year. SPY is below its 200-day → next buy: the open of Dec 24 (year end), held through the turn to Jan 7.
- **Intraday (10% = 5 × 2%, `BOT_STRATEGY` default `bbmr,gapgo,st,v3,ema`, variants in `strategy.LIVE_VARIANTS`):**
  trending stocks (Day-trade picks top 10), long/short, brackets. All 5 positive in-sample, ~−2% OOS: no proven edge
  on 5-min IEX data (40+ variants, 20 methods, ML filter tried). Live since Dec 22: 18 closed, 6 won, −$4.68 in total. **Paused since Dec 24 (row 47).**
- **Options (`OPT_STRATEGY` default `bps_20d_7+trend:0.25`; put book retired Dec 23, row 33):** weekly bull put spread
  (several contracts), only while SPY > 200-day average; shared
  collateral check; retired books managed only. Real-price replay 2024-02 → 2026-12: +10.9% (S 0.73, DD −5.9%) and
  +21.3% (S 0.56, DD −17.5%; lost ~17% in Nov–Dec 2026) vs SPY +49.5%. Covered calls were best on real prices but
  need SPY shares (would collide with TOM). Trend filter OFF (last close SPY 728.62 < 200-day 736.41) → no new opens;
  the earlier unfiltered put SPY 2027-01-22 726P ×1 (sold $10.52) is managed to expiry, +$389 unrealized.
- **Small companies (Market tab):** Alpaca listings < 3 y (first listing by Finnhub, `data/listed.json`), ≥ $2, ≥ $10M a day on the full market, ranked once a day
  on completed bars, exactly as in the training (row 56); weights from `data/trained.json`; names under 1% daily range (buyout targets) are left out.
- **Small company paper bots, two books:**
  - Multi-day, `small_swing.py` (`ss-`/`ssx-` tags, 10%, `SMALL_ALLOC`): buy the top 10 (10:35–15:30 ET since Dec 24, row 45; before: from 09:31), keep while in
    the top 30, 15% stop resting at Alpaca (GTC), half-size buys while SPY < 200-day (`SMALL_WEAK` 0.5; 0 = cash, and
    sells what it holds). First trades Dec 23 12:18 ET: MBGL HNGE CHYM MMED CON SUNB VYLR TRAX MFP MICC, ~$4,700, all
    ten stops confirmed; held over Christmas (gap risk).
  - 5-minute, `trader.py small_5min` (`sc-` tags, 5%, `SMALL_INTRADAY_ALLOC`): v3 + orb (row 43)
    on the ten newer companies with the busiest opening (09:36 ET) that the first book does not hold, flat before the close; both 5-minute
    bots skip a stock whose bid-ask gap 16 minutes ago was above 0.3% (`trader.MAX_GAP`). No tested edge. First trades Dec 23 (old methods, all ldm, 15:31–15:40 ET): 5 closed, 1 won, −$6.71.
  - Evidence after costs, IS / OOS: +72.5% / +133.6% (SPY +46.2% / +18.9%), but +13.8% OOS without SNDK. Longer test with delisted
    companies (row 45): 2019–21 +78%, 2022–23 −22%, 2024–26 +81% (SPY +90 / 0 / +55%). On the corrected list (row 56), 2019–23 / 2024–26: trained +16 / +90%,
    fixed +53 / +127%, all newer companies +2 / +15%, SPY +90 / +55%. The ranking beats the average newer company, but **no proven edge over SPY.**
- **Learning (rows 50, 51):** `retrain.yml` trains the small-company and coin KPI weights again at the start of every month on the **last 3 years** and
  commits `data/trained.json`. **The bots always trade the newest trained weights (user decision, Dec 24)**; `FIXED_WEIGHTS` are only the fallback for a missing or
  damaged file, and the old safety check is now just information. Live since Dec 24 11:25 ET. SPY and options keep fixed rules (nothing to weigh; retraining made both
  worse). A failed training shows as "overdue" in the bot's rules on the page and as a failed run.
- **Record and comparison (row 52):** `journal.yml` saves every order, fill, cost, trade, holding, day result and ranking to `data/live/` each evening;
  `livecheck.py` replays the backtest engines on the same days from the close of Dec 24 on (same holdings, same rankings) → panel "Live against the test".
  First measured costs per side: small multi-day 4.4 bps (test charges 30), trending 1.3 (3), small 5-minute 6.1, SPY 0.2 (3); few fills yet.
- **Runner:** `live.py` is one loop, once a minute, around the clock: stock bots every 60 s in the session (5 min pre-open), crypto every
  minute beside them, page every ~2 min (10 min while closed) and the daily lists in the background; hands over every 330 min; cron
  entries are only a backstop. Back 30–40 s after a restart. One report shape for every bot (`common.run_bot`, `run/<bot>.json`; layout of all data: CLAUDE.md).
- **Dashboard (rows 39, 45, 53):** side rail (bottom bar up to 940 px), search (`/` or Ctrl+K), price strip, status bar; three tabs, every one made of the same
  blocks (`block`, `tiles`, `table` in `templates/js/core.js`). **Market** (trending | small companies: list, market map, chart, equal-weight basket, returns by period, KPI ranking) ·
  **Trading** (bot cards as the filter; what happens next, day plan, money in use, market filters, gain and stop distance per position, open and closed trades, options drawn) ·
  **Strategies** (one layout per bot: growth, rules compared, drops, months, later months, live against the test). To add a bot: its name in `common.BOTS` and
  `BOTS`/`BNAME`/colour in core.js, its rules in `trading.js`, its test in `strategies.js`. Before shipping a page change: `tools/check_page.js`
  on the sample page and on the real published data (`tools/live_page.py`).
- **Open items:** earnings-gap test needs exact SEC EDGAR dates — repository variable `SEC_USER_AGENT`
  ("Name contact@email"); paper fills omit regulatory fees/slippage (backtests include them); real-time option data
  needs an OPRA agreement (historical bars only); 1-min SIP data ($99/mo) for a fair intraday test; options and TOM
  together can exceed equity on month-end days (margin); small samples (TOM ~12 trades/yr);
  first real crypto trade still to come;
  after Christmas check the ten stops. Waiting for the user: `SEC_USER_AGENT`, new option trades yes or no.
- **Crypto bot (paper, 24/7), new rule live since Dec 24 (row 44):** 2% of the account (`CRYPTO_ALLOC`; 0 = no new buys). Once a day from
  completed UTC days: buy up to 3 coins that closed above their 20-day high, best KPI score first (calm, no huge jump, volume, near high,
  no recent jump, not stretched), hold 7 days, sell early below the 10-day low (no fixed stop); buys only while Bitcoin is above its
  100-day average — it was below on Dec 24, so the bot waits in cash. Promising, not proven. The order path is checked on the
  real paper account (`research.yml` mode `order_check`: buys ~$12 of BTC with tag `ct-`, sells it, costs ~7 cents).
- **Alpaca request limits:** free plan 200/min for market data and, separately, 200/min per account for trading. Over it: HTTP 429,
  retried by `alpaca_api.call`. Research runs share the data limit with the live bots (row 42). A paid data plan raises only the data limit.

## Timeline
| # | change | result / decision |
|---|---|---|
| 1 | Static Space dashboard, top-10 trending (Yahoo) | HF free tier = static only; Yahoo blocks browsers (CORS/429) |
| 2 | GitHub Actions + Alpaca data → data.json, then full HTML render each run | reliable, fresh data |
| 3 | Penny-stock filter (≥ $5), 1D–1Y horizons, sortable watchlist, detail + compare charts, heatmap | professional UI |
| 4 | v3 VWAP-pullback paper bot (5-min, brackets, risk sizing, time stop, 15:50 flatten) | replaces flawed v1/v2 logic (see below) |
| 5 | ORB and RSI(2) mean reversion; 1-year backtest with full costs | all intraday methods ≈ flat/negative net; costs ≈ 70% of gross |
| 6 | ORB made live default | only method ≥ 0 after costs (+0.3%) |
| 7 | Configurable methods, limit entries, trend/RS/lunch filters, walk-forward research | OOS losses cut: v3 −5.2→−1.1%, ORB −0.7→−0.2%, MR −5.6→−1.4% |
| 8 | Daily swing engine (long/short, borrow fees): trend, pullback, regime | full year +8–12% but OOS negative in the falling market |
| 9 | New candidates: late-day momentum (intraday), ETF momentum rotation, turn-of-the-month | LDM fails; rotation OOS −6.9%; **TOM best in- and out-of-sample** |
| 10 | Two live bots (ORB 50% + TOM 50%), swing bot panel | fixed: daily-loss check used the 50% allocation (would halt) |
| 11 | Repo structure: CLAUDE.md, .claude skills/settings, tests/, tools/, this log | fixed: backtests did not render when no bot data existed |
| 12 | Top-picks lists (day / swing / position), fundamentals panel, picks research | swing list works OOS; day list does not; bots on picks lists do not improve |
| 13 | Swing-picks momentum as a third paper method; accounts split in thirds | added on request; TOM stays the rule-based best daily method |
| 14 | Intraday engine: shorts, stop entries, exposure cap; stocks-in-play 5-min ORB; ORB with shorts | nothing beats live ORB in-sample; see below |
| 15 | Capital re-weighted to the methods that held up: intraday 10%, TOM 45%, swing picks 45% | intraday kept as a small live test |
| 16 | Progress log moved to `.claude/PROGRESS.md`; skills updated (+ progress-log skill) | one place for session memory |
| 17 | Best daily model research (`blend.py`, `research.py --blend`): 10 fixed / trailing-winner mixes of the six daily methods | **TOM alone** best IS and only one positive OOS; daily bot → TOM 90%, picks sleeve dropped |
| 18 | Bots never ran on Dec 21 (cron dropped) → `live.py` market-hours loop, data every 2 min, page polls 60 s | Space updated 18:05:50 → 18:07:41 UTC; ORB only enters 10:00–12:00 ET, TOM next on Dec 31 |
| 19 | Intraday: noise-area momentum (Zarattini et al. 2024) on SPY/QQQ, 10 variants (`research.py --nm`) | all lose in-sample; ORB stays; costs = 60–80% of NM gross |
| 20 | 20-method intraday benchmark (`research.py --bench`) on trending stocks + ETFs; live trader rewritten for several methods, long/short | 2/20 positive IS, 0/20 in both; top 5 live at 2% each as requested |
| 21 | Improvement levers for all 20 (`research.py --improve`): 15-min bars, limit entries, trend/RS filters, meta-label ML filter | losses cut (7/20 positive IS vs 2/20) but 0/20 positive OOS; ML filter AUC 0.58 OOS, mostly skips trades; new IS top 5 live |
| 22 | Earnings-gap research (`research.py --earnings`, ~105 large caps, Finnhub EPS surprises) | volume-located days: intraday gap-and-hold +64/+108 bps (IS/OOS) — but hindsight; gap-located: −8/−24; news-located (144 of 400): −15/+57; needs EDGAR dates (`SEC_USER_AGENT`) |
| 23 | Options: 13 SPY strategies model-priced (BS on VIX, skew calibrated to real quotes), 2018–23 vs 2024–26; options bot + Options tab | ATM covered call best by worst-case IS Sharpe (1.05; OOS 1.34); live = its put-call twin, ATM cash-secured put |
| 24 | Options v2: 44 variants (+trend/VIX filters), real-price replay on Alpaca option bars (Feb 2024 →), several books | covered calls best on real prices (+14.7–24.5%, Sharpe 0.9–1.2) but need shares; live = best share-free: CSP ATM+trend & weekly BPS+trend |
| 25 | Paper-trading tab reconciliation: account change split by bot (`trader.day_breakdown`), chart ends at live equity, owner labels | +$45.70 = +$5.75 intraday closed − $1.03 open + $41.00 options put (Alpaca's 5-min history valued the put differently) |
| 26 | Options tab rebuilt: per-book illustrated cards + strategy explorer (44 strategies, model + real-price results) | verified desktop + 390 px, no overflow; live data shows 3 books (2 active, 1 retired) |
| 27 | Market tab: equal-weight basket chart of the selected list (10 stocks, 1/10 each at the period start, held) vs SPY, member contributions | SPY always fetched as the benchmark |
| 28 | Small companies tab (`small_caps.py`): all Alpaca NYSE/Nasdaq/AMEX stocks listed < 3 y, price ≥ $2, liquid; 10 KPIs → percentiles → weighted score; user-set importance re-ranks live; look-back check (rank 3 months ago → return since) | Dec 22: 5,044 stocks → 861 listed < 3 y → 221 candidates; top NAVN, MBX, MOBI. Look-back (ranked Sep 23): top 20 −13.3% vs all −7.9%, bottom 20 −34.7%, SPY −5.1%; top beat median 35% → score avoids losers, does not pick winners (one window) |
| 29 | Small-company score research (`research_smallcaps.py`, 43 monthly snapshots 2023-06 → 2026-12, top 20, 0.3%/side): KPI ICs + 9 variants; IC-weighted (fit IS) adopted | IS +66.3% (all +35.1%, SPY +46.4%), OOS +37.2% (all +10.8%, SPY +18.0%), DD −11%; winners = calm price, liquidity, near 52-w high, 6-m momentum; big swings and 1-month losers hurt; old default lagged IS |
| 30 | Small-company paper bot: trader.py 2nd instance (`sc-` tags, 10%, top 10 of the screen, same 5 intraday methods) + panel in the Small companies tab | intraday methods untested on small caps (large-cap evidence: no edge) |
| 31 | Small-company bot re-tested: all 20 intraday methods on 5-min bars, on each day's re-ranked top 10 (`research_smallintraday.py`, IS Mar–Sep 2026, OOS Oct–Dec), + optimisation grid on the best 3; bot now runs `SMALL_VARIANTS` (ldm+limit, orb+limit, drive; 5-min only, `BOT_PROFILE=small`) | none positive in both periods; IS/OOS ldm +3.38%/−0.84%, orb +0.09%/−0.31%, drive −0.62%/−0.18%; previous 5 methods lost 1–16% IS on these stocks. Monthly holding of the top 20 is where the small-company edge is |
| 32 | Small-company multi-day test on corrected data (`research_smallswing.py`; next-open fills, 0.3%/side, IS Nov 2023–Jun 2025, OOS Jul 2025–Dec 2026, 36 rules) | **Rows 28–29 were flawed:** free feed starts 2018–2020 so mid-2023 "newer" lists held old companies, and fills were at the ranking close. Clean: old live score top 10 monthly −3.8% OOS. Rule groups (median Sharpe IS/OOS): leave top 20 1.41/1.10, top 40 1.31/1.06, 21 days 1.40/0.57, 10 days 1.24/0.80, 5 days 0.83/0.15, leave top 10 0.56/0.25. Single best IS (21 days, stop 15%) only +19.0% OOS, S 0.59. Live: leave top 20 + stop 15% + trend: IS +47.9% (SPY +47.7%), OOS +52.0% (SPY +17.9%), DD −21% — picked by rule group plus risk filters, not the single IS winner. Only 16 delisted names have prices → still survivorship-biased (Later check, row 37: the OOS gain of this rule family comes from one stock, SNDK) |
| 33 | Capital split: daily CORE replaces TOM (90% → 75%), put book retired, spread book kept, small companies multi-day | modelled 2018-11–2023 / 2024–26 per year: old mix (TOM 90 + put 75 + spread 25) +8.2% / +7.0%, DD −19%; core 75 + spread 25 +9.6% / +10.5%, DD −16%. SPY hold +13.5% / +17.1%, DD −34%. IS (1994–2009) Sharpe favoured pure 200-day (0.65 vs 0.56); core kept because it also contains TOM |
| 34 | Screen drops top-40 names whose Finnhub IPO date is > 3 years old (TEVA ranked 3rd: its feed history starts late) | the historical test (row 32) had no IPO dates, so it still contains a few such names |
| 35 | "Small company bot" tab; 5-minute bot runs again beside the multi-day one (user wants it trading, not only waiting in cash); core 75% → 70% to fund it | fixed on the way: "no target" shorts got a negative take-profit and the rejection aborted the scan of all other symbols; bots read only the last 500 account orders (now `alpaca_api.all_orders` pages) |
| 36 | Half days: 5-minute bots go flat 5 minutes before the exchange's actual close (`trader.last_flatten`) | before, a position on a 13:00 close (Dec 24) would have stayed open overnight without its stop |
| 37 | Small company bot audit (user: start trading now, fix bugs, improve): keep band 20 → 30, half-size buys below the 200-day average instead of cash, names with < 1% daily range left out; tab moved after Paper trading bot | grid of 36 in `smallrefine`; chosen on IS (+72.5%, S 1.63), OOS +133.9% but keep 25 gives +18.3%: `smallconc`: without SNDK alone OOS is +14.0% (SPY +17.9%), and keep 20 falls to −3.9%: no proven edge over SPY, never quote the +133.9% alone. Bugs: report crashed after the first closed trade (missing `r`); 15% stop existed only in the runner (now GTC at Alpaca); ranking used today's unfinished bar |
| 38 | Small company paper bot charts: total gain over time (`small_swing.gain_curve` → `small_curve`, built in fetch_data.py), gain/loss per stock, distance to the stop | curve is rebuilt from price bars each publish (5 min < 3 days, hourly < 45 days, then daily); last point = Alpaca live value |
| 39 | Dashboard unified (user: unify and simplify; both bot tabs trade the same account): 5 tabs → 3. **Market** (trending / small companies), **Trading** (all bots, one layout, bot cards as the filter: `allBots()` → `renderTrade()`), **Strategies** (backtests, `renderStrat()`). One open-positions and one closed-trades table for all bots, gain and stop charts for every bot, secondary detail in `<details class="more">`. Old links (#v=bot, smbot, opt, small) still open the right view. Payload `small_curve` → `curves` {small, intraday, daily}, left out when a report no longer holds all its trades. New test: every element id the script uses exists. Also fixed: first minutes after a restart counted small-company positions as SPY daily (`owner` now falls back to the entry order tag) | deployed |
| 40 | Stop study (`research_stops.py`, modes `stops_small` / `stops_intraday`; choose in-sample, out-of-sample as veto) | **No stop changed.** Small companies (22 rules × 5 holding bands, repeated without the 6 best names; IS / OOS / OOS without best): live 15% +54.0 / +45.3 / −3.2%; IS pick 3×ATR trail +57.3 / +28.3 / +0.8% → vetoed (−13 points OOS, t −0.9). Every trailing stop but ATR×5 cut OOS return; 15% + break-even after +10% was better than live in all four columns (+63.8 / +63.7 / +2.7%) but ranked 3rd in-sample: a candidate only for NEW data. Intraday (15 rules, 5 methods pooled): live +2.35 / −1.99%; IS pick 1.5R trail +2.64 / −2.12% → vetoed; all 15 lose OOS (best: half width −0.39%). The entries, not the stops, are the problem |
| 41 | Dec 23 | **Crypto intraday bot, live on paper around the clock.** Study `research_crypto.py` (run 51444863293): 11 long-only methods × 5/10-minute bars × market/limit entries × 3 trend filters × 6 coin lists = 792 variants, 31 USD coins, fees 0.25% taker / 0.15% maker + measured spread. **0 of 792 profitable after fees in either period**; 77 were positive before fees in both. The pre-declared Sharpe pick (dip 4h, IS −86.7%) was meaningless (a few extreme bars), so the live rule departs from it: range breakout 0.8, 10 min, coin > 20-day average, limit entry, 5 most traded coins: IS −14.5% / OOS −14.4% (before fees +39% / +8%), Bitcoin +68.4% / −45.2%. Live at 2% only because the user asked for it. `crypto_trader.py` (tags `cr-`/`crx-`, resting stop-limit), `crypto_signals.py` shared with the study; `live.py` runs it every minute also at night, weekends and holidays and publishes every 10 minutes then. |
| 42 | Dec 23 | **Strategies tab: small companies and crypto use the trending-stocks layout** (chart, in/out-of-sample table, full numbers, costs, monthly returns, rules). Histories come from one-off exports (`export_backtests.py`, `research.yml` modes `export_small` / `export_crypto`, then `--save <raw job log>` → `data/bt_*.json`, committed, loaded by fetch_data.py); texts in `SMALL_TXT` / `CRYPTO_TXT`. Re-export after changing the live rule. **Run heavy exports one at a time and preferably with the market closed:** they share the Alpaca request limit with the live bots; two at once stalled the page from 22:48 UTC and broke one export. |
| 43 | Dec 24 | **Small companies: trending layout in Market, new companies from day 4, intraday re-tested with real spreads** (user request). Market tab: one view for both markets (`mk()` in dashboard.html; payload `small_market` = stocks + lists + picks, built by `fetch_data.small_market` from `small_caps.json["market"]`); lists Active / Day picks / Hold picks / Newest; KPI weights and full ranking in a fold-out. **The free plan serves full-market (SIP) bars and quotes older than 15 minutes**: used for dollar volume, first trades and spreads. Study `research_smallday.py` (mode `smallday`, run 51467441167; 747 sessions, IS 2024–25, OOS 2026, 8 lists × 20 methods, measured mean half-spreads 6–18 bps + 2 bps): **0 of 205 pairs (≥ 100 trades) net positive in-sample, 10 OOS, 0 both**; 94 positive before costs in both. IS pick ema on "opening" +5.4% / −16.1% → vetoed; st on "active" +0.9% / −19.3% → vetoed. Old live trio on its list: ldm −39 / −16%, orb −7 / −1%, drive −26 / −6%. **Live now:** v3 (one entry a day; −0.1 / −2.1%) + orb (+1.1 / −0.9%, only 90 trades) on "opening" = ten newer companies with the busiest first 5 minutes vs. their own usual, picked at 09:36 ET (`small_opening.json`). Least loss, not an edge; share stays 5%. **Bug fixed:** both 5-minute bots loaded 12 days of bars, so the daily-trend filter (20 sessions) never worked live; now 35 days. `tools/preview.py --reuse` skips the slow fake backtests. |
| 44 | Dec 24 | **Whole-code review + crypto study v2, new crypto rule live** (user request). *Review:* options bot could place a second opening order while the first rested, read only the account's last 500 orders, and opened when the market trend was unknown — fixed, with tests that fail on the old code; `live.py` rewritten as one loop (page and crypto no longer hold up the bots; crypto every minute pre-open too); `common.py` replaces four copies of helpers; atomic reports; "today" of daily/options includes trades closed today; three superseded studies and unused code removed (~550 lines). *Crypto study* (`research_crypto.py`, run 51554473082; hourly bars since 2021 cut into UTC days, taker fee + half-spread per side; train Apr 2021–2024 chooses, 2025–26 vetoes; 1,712 rules): KPIs with a positive rank IC in train, 2025 **and** 2026: calm (.077/.112/.111 at 7 days), no huge jump, volume, near 30-day high; momentum negative or unstable. Only 54 of 1,695 rules made money in 2025–26. Overall pick (top 5 by volume, weekly, coin > 20d + BTC > 50d) **failed**: 2025 −23.8%, 2026 −5.1%. Best breakout rule **passed every veto check**: 20-day high, fitted score, 3 slots, 7 days, BTC > 100d: train +589.6% (DD −56%), 2025 −12.4%, 2026 +42.5%; 2025–26 positive without the best coin (+3%), at costs ×1.5 and with days starting 06/12/18 UTC; beats 98% of random picks; negative without the two best coins (GRT, UNI). BTC held: +58.5 / −6.3 / −46.3%. It ranked 8th in train; the 7 above lost money in 2025–26, so the veto period helped choose it. *Follow-up* (`crypto_refine`, run 51559395417, one change at a time): renewals, resting orders, volatility-sized slots and stops at 15/25/35% **all rejected** (stops: 2025–26 +1.9 / +20.6 / +18.6% vs +24.8%, and worse in train). Fragile neighbours: hold 3 days −37%, open-ended −35%, BTC > 50d −9%, no filter −48%; robust: 10- or 40-day high, score calm / no huge jump. Bot and study share `crypto_signals.py` (test: same picks as the study). Lesson: a new runner needs minutes for the 130 days of hourly bars → download cached per group and kept by actions/cache. |
| 45 | Dec 24 | **Pre-open round: every strategy re-checked on eight years of data, dashboard redesigned** (user request: improve small-company trading, same check for the other bots, live before the open, modern interface). *Data:* `research_daily.py` keeps full-market daily bars of 5,769 symbols incl. 798 delisted ones, 2018 → Dec 23 2026, in the Actions cache (mode `daily_fetch`; other modes `daily_legs`, `daily_small`, `daily_check`, `daily_quotes`, `daily_timing`). All grids declared before the runs; IS 2019–23, OOS 2024–26. *Results:* (1) **Day legs** (buy the open, sell the close): 1 of 76 rules net positive. (2) **Shorts**: positive only because lenders and big jumps were ignored; with lendable names all four fail. (3) **Nights** (buy the close, sell the next open): "new high tug20" (newer companies with strong nights and weak days over 20 sessions, top 10) passes on official prices, +21.6 / +23.0 bps a night, net S 0.61 / 0.66, but the paper account fills at bid/ask: measured cost +7 bps at the close and **+69 bps at the open** (150 picks, 14 sessions) → **not live**. With real money the auctions pay the official price; it could be looked at again then. (4) **Multi-day small-company rule**: 22 variants, none beats the live rule in both IS halves and OOS → unchanged. Ten random newer companies held the same way: median +28 / −39 / +50% → stock picking is not proven. Only calm price and nearness to the 52-week high rank well in all periods. (5) **When to trade** (half the bid-ask gap, 13 sessions): multi-day names 40 bps at 09:31, 32 at 09:35, 15 at 09:45, 11 at 10:00, **6 at 10:35**, 4–5 midday, 2.6 at 15:58; 5-minute names 38 / 39 / 25 / 18 / 12 / 10 / 4. Filling at the close instead of the open failed the declared rule (net S 2024–26 0.82 vs 0.89) → **the multi-day bot now trades from 10:35 ET** and **both 5-minute bots skip gaps above 0.3%**. (6) **SPY daily**: adding the last five sessions of the year passed → live. (7) **Crypto in falling markets with BITI** (same 100-day filter, inverse): 2022–24 −62.5%, 2025 +12.5%, 2026 +54.4%, synthetic 2015–21 −65% → rejected. (8) Order path of the crypto bot checked with a real $12 paper order. *Dashboard:* redesign in templates/dashboard.html (Geist font embedded from `templates/fonts`, SIL OFL), candles from daily open prices (`"o"` in data.json), account chart with the bots beside it, "What happens next", option charts at real pixel width, cards instead of tables on phones; `tools/preview.py` shows every page. *Runner:* a hand-over to the next run never falls on a bell (`hand_over`), the small-company list is loaded first after a restart and the bots run again when it arrives (before, both small-company bots had no list for up to 8 minutes after every hand-over); `tools/rehearsal.py` plays a whole session of all stock bots on one simulated account. |
| 46 | Dec 24 | **Last checks before the open.** *Daily bot:* if its order for the open is rejected, expires or still waits at 09:35 ET, a market order follows (at most three orders a day; before, one failed order meant no trade that day); it now follows Alpaca's clock, so nothing is sent after an early close. *5-minute bots:* `trader.entry_end` ends entries on half days as long before the forced exit as on normal days (12:05 to 12:35 ET today, by method); before, a trade could open at 12:50 and be closed at 12:55. *Page:* tables fit every width (two-line cells; the gain is always visible), long tests show a calendar per year, all live methods are described (`test_render` checks it), a tapped stock opens its chart below the phone header, the crypto report shows up as soon as it exists after a restart (`live.arrived`). Checked against the real published data (`tools/live_page.py`, mode `live_page`): on phones the header had pushed the page past the screen edge as soon as "opens in 2 h 43 min" was shown; the preview now uses texts of realistic length, and `tools/check_page.js` opens all 13 views at ten widths (script errors, broken values, page too wide, cut-off texts). Watch list with company names, day change and part (holding or fast); option chart labels drawn on top of the lines; short company names. |
| 47 | Dec 24 | **Both 5-minute bots paused** (user decision, before the open): no new trades in trending stocks or the small-company fast part; exits still run | no tested edge after costs. Their 15% stays in cash (`SWING_ALLOC` default unchanged at 70%). Repository variable `INTRADAY_LIVE=on` resumes both |
| 48 | Dec 24 | **Monthly re-training of the small-company ranking on a rolling 13-month window** (user idea: Dec 2024 – Dec 2025 predicts Jan 2026, and so on; `research_daily.py` mode `daily_rolling`, run it from the branch `claude/fervent-hypatia-3atoo1`, where the price cache lives). Rule fixed before the run | **Not adopted.** 2019–21 / 2022–23 / 2024–26: monthly +7 / −5 / +81%, live weights +78 / −22 / +81%, SPY +90 / 0 / +55%; without the three best names 2024–26 +25% vs +85%. Ranking quality (rank correlation with the next 21 sessions) 0.083 vs 0.075, difference t 0.8: no real gain. For it: since Jul 2025, unseen by both, +32% (DD −13%) vs +6% (DD −29%), smaller drops in 2022–23. Ridge, boosted trees, 6 / 25 months, all data, quarterly and half-way to live: none passes. The window drops newness and liquidity for calm price + near high. Half-way (+61 / −9 / +104%) is the best candidate, but was seen after the fact: judge it on new months only. Follow-up, two years: a 25-month window re-trained monthly +90 / −14 / +64%; trained once and kept 24 months (mean of four start months) +121 / −20 / +48% with a wide spread in 2024–26 (+30 to +65%), kept 12 months +43 to +71% in 2024–26; none passes, 2024–26 without the best three −1 to +43% (live +85%) |
| 49 | Dec 24 | **Every trainable bot re-trained monthly on all history up to then** (user request; `research_allhistory.py`: modes `daily_allhist` / `crypto_allhist` from the branch, `spy` / `options` anywhere on Yahoo data). Rule fixed before the run: better return and Sharpe, 2 of 3 periods, lead holds in 80% of month resamples and 70% of draws without a random fifth of the names, drop at most 5 points deeper | **Nothing adopted.** Test months 2019–26 etc., live vs all history: *small* +153% S 0.60 DD −44% vs +259% S 0.74 DD −48% (3/3 periods, months 83%) but only **28%** of the name draws won (median +242 vs +175%), top 50 instead of 10 equal (+1.54 vs +1.57% a month): the lead is a few names; training 5 / 10 / 15 sessions later gives +189 / +173 / +209%; recent months counted more: worse (+119 / +85%); SPY +194%. *Crypto 2023–26*: weights +246 vs +298% (1/3 periods; the 2026 results are identical), rule re-chosen too +203%, DD −61%. *Daily SPY 2000–26*: +693 vs +270% (0/3). *Options 2009–26, model prices*: −2 vs −10%. The live rules were developed knowing much of these years, which favours them. **Noticed: the live options rule made nothing in 18 modelled years (2009–14 +22, 2015–20 −40, 2021–26 +34%)**; it was chosen on 2016/18–23 plus real prices since 2024 |
| 50 | Dec 24 | **Automatic monthly training of the KPI weights** (user: the app must keep updating with the newest data). `retrain.py` + `.github/workflows/retrain.yml` (05:23 UTC on days 1–3, repeated on Saturdays; stops when the month is done; ~16 min, almost all of it the full download): downloads all bars, trains the small-company weights (since 2018) and the coin weights (since Apr 2021) on completed outcomes, safety check, commits `data/trained.json`, `data/bt_small.json`, `data/bt_crypto.json` (the commit also counts as activity against GitHub's 60-day switch-off of schedules). `live.fresh_weights` pulls `data/` once a day. *Safety check, declared before its first run but after rows 48–49 were known:* trained weights are used unless median Sharpe over 40 draws without a random fifth of the names is > 0.10 lower, or they are behind in ≥ 80% of resampled months, or the worst drop is > 10 points deeper; only months the fixed weights were not tuned on count. (Row 49 asked them to beat the fixed ones; upkeep of the same method only has to be not worse.) **First result (run 51597614337, data to Dec 23): both keep the fixed weights.** Small: +102% vs +39% over 76 unseen months, but Sharpe in the draws 0.48 vs 0.61 (0.12 lower; limit 0.10). Crypto: +22.1% vs +24.7% since 2025, behind in 95% of resamples although the gap is tiny. Not loosened afterwards. Full history small 2019–23 / 2024–26: trained +77 / +81%, fixed +42 / +81%, SPY +90 / +55%; without GEV +156% in the later part, so single stocks decide. SPY daily and options rules are not retrained (row 49: worse). Also unfrozen: end of the later test period in `strategy.SPLIT` / `options.SPLIT` (= today), `research_daily.END`, crypto and small-company test numbers on the page |
| 51 | Dec 24 | **Trained rankings always live; how much history to learn from** (user: switch right away and for good; newest data predicts best, old data can bias; all history or e.g. 3 years). `research_window.py` (runs 51621554797, 51621558149): 10 memories, age test, choice rule fixed before the run | Small companies, rank correlation with the next month over 95 test months: all history .070, last 12 months .079, 24 .078, **36 .075**, 60 .074, fixed weights .068 (differences 1 se or less). A year of data loses value with age: fresh minus data 1 / 2 / 3 / 4 years old +.012 / +.023 / +.019 / +.023 (se ~.015): weak support for "newest predicts best". Books 2019–26: all +259%, 12 months +71% (**drop −63%**), 24 +187%, **36 +227% (smallest drop, −47%)**, 60 +219%, fixed +153%. Coins (57 months): all .080, 6 months .055, 12 .067, 24 .077, **36 .079**: short memories clearly worse, age makes no difference. *SPY rule picked again each month from the last 1 / 3 / 5 / 10 years* (2000–26): +285 / +306 / +403 / +122%, all history +270%, fixed rule **+693%**; *options* (2009–26, model prices): −51 / −82 / −61 / −55%, all history −10%, fixed −2%: both keep their fixed rules (`research_allhistory.py spy` / `options`). **Decision: 3 years for both, by choice:** the declared rule itself pointed to 12 months (small) and 24 (coins), statistically tied with 36; 12 months had the deepest drop, one length for both is simpler, and the user had named 3 years. First training (data to Dec 23): small calm 3.0, near high 2.55, new .75, trend .44, mom6 .37, liq .24; against the fixed weights on unseen months +85 vs +37%, but behind without random fifths of the names (Sharpe .46 vs .57): still carried by a few stocks. Coins since 2025 +20 vs +25%. Switch at 11:25 ET: sold MFP, TRAX, CHYM (+$46.80), bought WHK, ALH, AII; all ten stops in place |
| 52 | Dec 24 | **Every live movement stored; live compared with the test** (user: real trades should improve the method and show bias). `journal.py` + `journal.yml` (21:43 and 23:17 UTC) → `data/live/`; `livecheck.py` right after it. A test bot that copies the engine shows a gap of exactly 0 (`tests/test_livecheck.py`), so a gap on the account is real | First record: 124 orders since Dec 22. Practice run for Dec 23: small companies live +0.19%, test +0.06% (without costs +0.21%). Found on the way: the SPY order for the open (`opg`) **expired unfilled** at 09:31 and the backup bought 3–4 minutes later at $737.15 (open $736.62, ~$36 worse) → now a plain market order that waits for the bell; Alpaca writes the account number into fee notes → removed before saving (it was on the side branch for a few minutes, never on main); the GitHub test job had been failing for lack of numpy → fixed; trending and options bots read back 400 days like the others. Paper fills do not move the market, so measured costs are a lower limit and are not fed into the tests by themselves. Options: no comparison (no past option quotes on the free plan) |
| 53 | Dec 24 | **General review: bugs, clean code, one data layout, new page** (user request). *Bugs, each with a test:* a partly filled closing order of the options bot counted as fully closed; its expiry-day buy-back came too late on half days; collateral of four-leg books; a small company that leaves the account (buyout, new ticker) kept its place; three different SPY averages (now one, on plain closes: the two versions disagree on 200 of 8,335 days since 1994 with nearly the same result); a list arriving between two looks was missed; gain charts lost old trades; closed gain per method counted only the latest 60 trades; the live check did not know early closes; the page was 939 px wide on 861–939 px screens; the page promised option trades there was no room for, showed yesterday's SPY filter until midnight (now from 20 min after the bell, in the account report), and after the close mixed old bot prices with new account prices (`account.latest_prices`) | *Data:* six bots, one name and one report shape everywhere (`run/`, page, record); the day's gain per bot now adds up to the account's change. *Code:* 54 files, 500 lines fewer. *Page:* 1,700-line template → frame, styles and seven scripts. Checked: 123 tests, a rehearsed session with orders identical to the old code, 14 views at 10 widths on sample and real data |
| 54 | Dec 24 | **How much recent data should a 5-minute algorithm learn from?** (user: "the short term needs shorter data"). `research_memory.py`, declared before the run; 747 sessions Jan 2024 – Dec 22 2026, costs = measured half-spreads + 2 bps. *A: every 5 sessions trade the 3 setups that were best over the last N sessions* | **No pass, both bots stay paused.** Small companies, 208 setups, 2025 / 2026 after costs: N=10 −27% / −30%, 20 −18% / −21%, 60 −7% / −4%, 250 −7% / −1%, all −4% / −7%. Trending, 26 setups: 10 −15% / −16%, 60 −4% / −5%, 250 −2% / −5%, all −6% / −4%. Short memory is the worst: past results rank the next month's setups better the longer the look-back (rank correlation 0.41–0.47 for the last 20 sessions, 0.57–0.66 for sessions 120–250). Setups with a gain in both years: 1 of 208 and 0 of 26 |
| 54b | Dec 24 | *B: a ridge model on 10 intraday facts, trained every day on the last N sessions, picks 3 names at 10–14 h ET and sells at the close* | **No pass at any N:** rank correlation with what followed −0.013 to +0.014, all within 2 standard errors of zero; −17 to −24 bps a trade (small), −7 to −10 (trending). Fresh training data was no better than data 60–500 sessions old. Before costs the best small-company books made +39% / +51% (N=250), at the live-measured 6.1 bps a side about 0: costs decide, and part of the gross gain is prices jumping between bid and ask, which nobody can earn |
| 55 | Dec 24 | **Do two downloads of the full market give the same study?** (`daily_compare`: every daily price since 2018 loaded a second time, both run through the test) | **Yes, exactly:** 5,776 stocks, 9,212,525 closes, opens, lows and volumes, not one differs by over 0.2%; same first trading months, same live-against-test lists, same results (fixed weights +152.8% over 2019–26, all history +258.8%, 36 months +226.9%). Results of different days can be compared; a difference comes from the code or from new days, not from the download |
| 56 | Dec 24 | **The live small-company list is now exactly the list of the training** (row 55 had shown 5 to 7 of 10 in common). *Before:* the bot ranked on IEX prices, with a floor of $200k of IEX volume, a median volume, a 21-day month and rounded scores; training and test on the full market with $10M a day, ties by the alphabet. *Now:* one set of prices, limits and formulas (`small_caps.screen` = `research_daily.panel`; a test compares them, `daily_live` does on real data). *Last difference:* companies older than their prices at Alpaca (Teva, Talen, American Healthcare REIT: new exchange, ticker or share class). The bot dropped them by Finnhub's listing date, training and test took them for new. All 1,196 names ever ranked were looked up (`daily_listed`, run 51657824291): **195 are older**, now in `data/listed.json` for both sides; the monthly training asks for new names. Checked on real prices of Dec 23 (run 51670920769): **139 of 139 candidates, top 10 and top 30 identical, scores equal to two decimals.** | **The test had flattered the trained rule.** 2019–26 after costs, with → without the older companies: trained on 36 months +240% → **+121%** (they had made half of its gain: AHR, DAC, AGNT, GRWG), fixed weights +231% → **+248%**, SPY +194%. On the 76 months the fixed weights were never tuned on: trained +24%, fixed +108%, all newer companies −23%, SPY +99%. *Skill or luck?* (`daily_weights`, rule declared before the run: better = ahead in ≥ 90% of resamples with 10 stocks and two of three other sizes): fixed ahead with 10 / 20 / 30 / 50 stocks in 86 / 58 / 71 / 77% of resamples → **no measurable difference, the user's choice (always trained) stands**; both rank better than chance, neither beats SPY. *Memory study again on the corrected list* (run 51661471735), rank correlation: all history .068, 12 months .076, **24 .076**, 36 .072, 60 .071, fixed .063; fresh data against data 1 / 2 / 3 / 4 years old +.014 / +.028 / +.016 / +.023 (se ~.015). The declared rule again picks 12 months (drop −67%); 36 is now 1.7 standard errors behind 24: kept by choice (the user's 3 years), look again when a year of new months is in. New weights: calm 3.0, near high 2.27, liq .74, new .73, trend .31, mom6 .22 |
| 57 | Dec 24 | **No download may leave anything out.** The forced training showed crypto's fixed rule at +11% since 2025 instead of +25% that morning: Alpaca had refused one request (HTTP 429), the code printed a line and went on without AAVE, and the saved history kept the hole for good. The scan behind the live small-company list had the same weakness: one refused request = 200 companies missing, and the bot sells what is missing (all three live scans so far were complete: 861 newer companies each) | `alpaca_api.patient` for every long download: at most ~140 requests a minute over all threads (the live bots share the limit of 200), refused requests asked again for up to ~5 minutes, then an error. Saved coin histories are continued from each coin's last known price, so holes refill; a failed live scan is repeated after 5, 10 and 15 minutes, meanwhile the bot keeps what it holds. After the refill the copies of `main` and of the study branch are identical to the byte, and the results are back (trained +20.0%, fixed +24.6% since 2025): **one coin of 37 moves that test by 13 points**, so read it with care. New mode `crypto_live`: bot and test rank all 32 coins identically, delisted coins do not interfere. Histories are cached under the hash of their content: a full training now takes 90 seconds, no copies pile up |

## Why the original bots underperformed (AI_trading_bot, AI_trading_bot_2)
- v1: RSI < 35 *and* price > SMA20 > SMA50 rarely coincide; 95% of cash per trade; costless same-bar backtest.
- v2: +0.2% target vs −0.3% stop needs > 60% wins before costs; RSI(5) < 25 *and* 3-bar momentum > 0 rarely
  coincide; buys falling knives at the lower band; stops polled every 10 s; fixed % of cash sizing.

## Research results (in-sample Dec 24 2025 – Aug 20 2026 · out-of-sample Aug 21 – Dec 18 2026)
| category | method (adopted variant) | IS net | OOS net |
|---|---|---|---|
| intraday | ORB (trend + RS filters) — live | +1.10% | −0.19% |
| intraday | v3 (limit + filters + 3R + no lunch) | +1.22% | −1.10% |
| intraday | MR (limit + trend + RSI2<5 + ≥30 bps) | +0.37% | −1.36% |
| intraday | LDM (trend) | +0.60% | −2.91% |
| daily | **TOM SPY — live** | **+7.31%** | **+2.76%** |
| daily | rotation (top 4) | +15.58% | −6.90% |
| daily | trend (SPY regime) | +19.92% | −9.52% |
| daily | pullback (max 5 days) | +13.09% | −4.22% |
| daily | regime (100-day) | +7.96% | −3.81% |
| benchmark | SPY buy & hold | +11.31% | −4.55% |

### Best daily model — research.py --blend (methods traded as live; monthly re-weight, switching charged)
| rule | IS net (Sharpe) | OOS net (Sharpe) |
|---|---|---|
| **tom only — adopted** | **+7.33% (2.15)** | **+2.76% (1.68)** |
| tom 50 + picks 50 (previous live) | +10.05% (1.51) | −0.77% (−0.29) |
| picks only | +12.38% (1.06) | −4.27% (−0.95) |
| equal weight, all six | +11.85% (1.71) | −3.51% (−1.28) |
| best 1 / 2 / 3 by 3-month Sharpe | +1.45% / +11.40% / +11.89% | −3.73% / −0.08% / −2.38% |
| best 2 by 6-month Sharpe | +9.29% (1.28) | −1.48% |
| tom 50 + best other · tom 34 + best 2 others | +4.61% · +9.60% | −0.08% · −2.33% |
Chasing the recent winner does not work here; TOM's edge is small-sample (~12 trades/yr) but the most consistent.

### Options v2 — research_options.py --v2 (robust IS rank on model 2018–23; REAL = Alpaca option bars 2024-02 → 2026-12)
| # | strategy | robust IS Sharpe | REAL return, Sharpe, max DD, win |
|---|---|---|---|
| 1 | covered call ATM 30d + trend | 0.81 | +14.7%, 0.97, −5.5%, 82% |
| 2 | covered call 30Δ 45d managed + trend | 0.81 | +20.6%, 1.18, −4.4%, 49% |
| 4 | covered call 30Δ 45d managed | 0.76 | +24.5%, 0.93, −11.3% |
| 7 | **cash-secured put ATM 30d + trend — live** | 0.62 | +10.9%, 0.73, −5.9%, 79% |
| 9 | cash-secured put ATM 30d (previous live) | 0.50 | +15.0%, 0.80, −8.0% |
| 10 | **weekly bull put spread 20Δ + trend — live** | 0.48 | +21.3%, 0.56, −17.5%, 88% |
| | SPY buy & hold | | +49.5%, 0.96, −19.0% |
Spreads/condors/strangles: negative robust IS Sharpe (model). Calibration moved from 0.98×VIX/skew 0.15 (Dec 21) to
0.80/0.25 (Dec 22): one-day calibrations are unstable, hence the real replay. XSP (Mini-SPX) is tradable on Alpaca but
the same ~$70k per contract and has no price history here.

### Options — research_options.py (SPY, model-priced, 2018-11 → 2023 choose · 2024 → 2026 test)
Model: Black-Scholes, ATM vol = k × VIX, skew 1 − A·m + 0.05·m²; half-spread max($0.01, 1.5%) + $0.02/contract; no
interest on cash. Uncalibrated (k 0.95, A 0.35) priced real quotes 17% high; calibrated to 222 OTM quotes (k 0.98, A 0.15).
| strategy | IS Sharpe uncal. / cal. | OOS return, Sharpe (cal.) |
|---|---|---|
| **covered call ATM 30d** | 1.12 / 1.05 | +28.6%, 1.34 (SPY +53.9%, 1.00) |
| **cash-secured put ATM 30d — live (put-call twin)** | 1.00 / 0.96 | +24.7%, 1.20, max DD −7.6% |
| weekly bull put spread 20Δ | 0.22 / 1.19 | +95.7%, 1.89 — skew-sensitive |
| iron condor 10Δ 30d | −0.01 / 1.05 | +63.2%, 0.74 — skew-sensitive |
| long straddle | −0.53 / −0.96 | −47.1% |
Spreads/condors flip sign with the skew assumption (one day of calibration), so the choice uses each strategy's
worse IS Sharpe of the two models. Real SPY half-spread median 0.6–0.8% of mid (model assumes 1.5%).

### Earnings-gap research — research.py --earnings (105 large caps, 3 bps/side, 10% capital per trade)
| how event days were found | intraday: gap >= 2%, enter 9:35 with the gap, hold to close (IS · OOS bps/trade) | 5-day drift |
|---|---|---|
| highest relative volume after each quarter end (hindsight: full-day volume) | +64 (t 2.7) · +108 (t 2.1) | +73 · +41 |
| largest opening gap in the window (no hindsight, often not the report day) | −8 · −24 | +70 · +36 |
| first earnings headline in Alpaca/Benzinga news (real time; only 144 of 400 found) | −15 · +57 (t 0.9) | +81 · −22 |
The volume rule also picked non-earnings days (index rebalances, option expiries). The apparent edge depends on how
days were chosen, so it is not adopted. Next: exact release times from SEC EDGAR 8-K Item 2.02 filings — needs the
repository variable `SEC_USER_AGENT` ("Name contact@email", SEC policy); the code path is `EARN_IDENT=edgar`.

### Intraday improvement levers — research.py --improve (trending stocks, 3 bps/side)
| method → in-sample choice | IS net base → chosen | OOS net base → chosen |
|---|---|---|
| bbmr → 15-min bars | −8.48% → **+3.92%** | −5.00% → −2.77% |
| st → 15m + limit + trend/RS | −11.59% → **+3.57%** | −10.20% → −2.37% |
| gapgo → base | +2.53% | −0.71% |
| v3 → 15-min | −1.62% → +1.20% | −1.28% → −2.01% |
| ema → 15m + limit + trend/RS | −16.22% → +0.54% | −17.16% → −2.07% |
| kelt / donch → 15m + limit + trend/RS | −35.3% / −28.8% → −7.4% / −9.2% | −16.8% / −17.5% → −5.4% / −3.3% |
| gapfade / drive (OOS positive, IS negative) | −4.26% / −2.50% | +4.36% / +2.74% |
Meta-label ML (HistGradientBoosting, 15 features, trained on Dec–May, threshold on Jun–Aug): threshold 0.55 turned
the 20 methods' Jun–Aug sum from −98.9% to +1.8% mostly by skipping trades (0–22 per method); OOS AUC 0.58.
At 1.5 bps/side the top 5 are still negative OOS (−0.5% to −1.9%). Conclusion: these levers reduce losses; they
do not create a margin on 5-min IEX data for these stocks.

### Intraday benchmark — research.py --bench (20 methods, default settings, 3 bps/side; trending = day picks top 10)
| method | trending IS net (gross) | trending OOS net | ETF (SPY/QQQ/IWM) IS · OOS |
|---|---|---|---|
| **gapgo** gap and go — live | **+2.53% (+3.11%)** | −0.71% | −0.13% · 0.00% (2 trades) |
| **orb** — live | **+0.14% (+0.92%)** | −0.52% | −0.28% · −0.09% |
| **ldm** — live | −0.93% (+3.74%) | −4.64% | +0.62% · −0.01% |
| **v3** — live | −1.62% (−0.46%) | −1.28% | +0.04% · +0.07% |
| **pdh** — live | −2.67% (+1.18%) | −2.48% | −0.37% · −0.16% |
| gapfade / drive | −4.89% / −10.10% | +2.68% / +1.64% | |
| mr / bbmr / rs | −4.0% / −8.5% / −11.8% | −2.0% / −5.0% / −11.2% | |
| st / ema / vwapz / squeeze | −11.6% / −16.2% / −18.1% / −20.6% | −10% to −17% | |
| sip / macd / nm / donch / kelt / vwt | −24% to −39% | −7% to −22% | |
Fast methods are positive gross (ema +7.4%, vwapz +8.0%, st +5.0%) but trade 1,400–3,700 times → costs win.
Market: US stocks/ETFs on Alpaca ($0 commission; FINRA dropped the $25k PDT rule June 2026). Alpaca crypto 0.25%
taker per side is ~8x the equity cost assumption — unsuitable for intraday. ETFs were not better than trending stocks.

### Intraday round 3 — research.py --nm (noise-area momentum, 5-min IEX, 3 bps/side)
| candidate | IS net (gross) | OOS net (gross) | trades IS/OOS |
|---|---|---|---|
| ORB live (basket 10) | **+1.21% (+1.73%)** | −0.19% (+0.03%) | 52 / 20 |
| NM SPY (base) | −11.45% (−2.41%) | −1.30% (+4.15%) | 156 / 91 |
| NM SPY best IS (band ×1.25 / 20-day) | −8.3% / −9.5% | +0.65% / +0.77% | ~115–150 |
| NM QQQ | −3.16% (+5.51%) | +5.95% (+10.58%) | 145 / 74 |
| NM SPY+QQQ | −7.35% (+1.48%) | +2.30% (+7.32%) | 301 / 165 |
No variant positive in-sample → not adopted. QQQ's OOS gain is not a valid reason to adopt (chosen on test data).
Costs at 3 bps per side are conservative for SPY/QQQ; even so SPY was negative before costs in-sample.

### Top-picks lists (top 5 held, all costs) — research.py --picks
| list | IS net | OOS net | picks up over holding period (OOS) |
|---|---|---|---|
| swing (top 5 / top 10) | +12.2% / +12.7% | +5.3% / +4.1% | 60% / 58% vs 50% for all stocks |
| position (top 5 / top 10) | +5.8% / +6.6% | +5.5% / −0.1% | mixed |
| day (top 5 / top 10) | +6.9% / +2.1% | −14.1% / −10.2% | beats the median only 46–47% |
| all 40 stocks / SPY | +7.4% / +11.3% | −3.2% / −4.6% | |
Bots limited to picks: ORB IS +0.1% vs +1.1% on the basket (OOS −0.5% vs −0.2%); v3 and pullback also worse →
the intraday bot keeps its own universe (`BOT_UNIVERSE=picks` exists but is off).

### Intraday round 2 — research.py --sip (40 stocks, 5-min IEX bars)
| candidate | IS gross | IS net | OOS net | note |
|---|---|---|---|---|
| ORB improved, basket 10 (live) | +1.7% | **+1.2%** (Sharpe 1.29) | −0.2% | still best by the rule |
| ORB + shorts, basket 10 / all 40 | +1.6% / +2.9% | +0.4% / −0.5% | −0.3% / −1.1% | shorts add trades, not edge |
| stocks-in-play ORB (9 variants) | −33% … +15% | −3% … −49% | −9% … −32% | 11% win rate at a 10%-ATR stop |
Why SIP fails here: its stop (~0.25% of price) is smaller than a 5-min bar, and the engine assumes the stop hits
first when one bar contains both entry and stop — correct but punishing at this resolution. With a 20%-ATR stop the
gross turns positive (+14.6% IS) and 1,213 trades of costs (~$17.5k) remove it. A fair test needs 1-minute
consolidated (SIP) data.

Re-run: Actions → "Research (walk-forward)" (`mode`: swing | intraday | both), then
`python -I tools/run_log.py research.yml --table`.

## Ideas not yet done
- More history for selection (user preferred 1 year), SIP data ($99/mo) for intraday signals,
  combining TOM with a second daily method on its idle days, volatility-targeted position sizing.
