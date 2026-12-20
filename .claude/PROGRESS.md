# Progress log

## Current state (2026-12-20)
- **Live (paper):** 10% intraday **ORB** with trend + relative-strength filters (`BOT_STRATEGY=orb`),
  45% daily **turn-of-the-month on SPY** (buy at the open of a month's last session, sell at the open of session 4;
  first trade Dec 31, 2026 → Jan 7, 2027) and 45% daily **swing-picks momentum** (top 10 of the Swing list,
  weekly). `SWING_STRATEGY=tom,picks`, `INTRADAY_ALLOC=0.10`, `SWING_ALLOC=0.45` (per daily method).
- **Dashboard:** Market tab (Active / Day / Swing / Position lists, 1D–1Y, pick scores + "why", Finnhub
  fundamentals) and Paper-trading tab (intraday bot, daily bot, intraday + daily backtests, walk-forward checks).
- **Evidence (1 year, all costs):** TOM +10.3% net, max DD −2.5%, OOS +2.8% (SPY −4.6%). Swing picks +9.7%,
  OOS +4–5%. Intraday ORB +0.9%, OOS −0.2%; no intraday method beats costs reliably on 5-min IEX data.
- **Open items:** small samples (TOM ~12 trades/yr); IEX-only data (a fair test of tight-stop intraday methods
  needs 1-min SIP data); GitHub cron can run late.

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
