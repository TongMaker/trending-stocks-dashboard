# Progress log

## Current state (2026-12-19)
- **Live (paper, 50/50 of the account):** intraday **ORB** with trend + relative-strength filters
  (`BOT_STRATEGY=orb`), and daily **turn-of-the-month on SPY** (`SWING_STRATEGY=tom`; buy at the open of a
  month's last session, sell at the open of session 4). First TOM trade due Dec 31, 2026 → sell Jan 7, 2027.
- **Dashboard:** Market tab (top-10 most active ≥ $5, 1D–1Y) and Paper-trading tab (both bots, intraday and
  daily backtests with original vs improved rules and the walk-forward check).
- **Evidence (1 year, all costs):** TOM +10.3% net, max DD −2.5%, out-of-sample +2.8% while SPY −4.6%.
  Intraday ORB +0.9%, out-of-sample −0.2%. No intraday method is reliably profitable after costs.
- **Open items:** only ~12 TOM trades/year → small sample; IEX-only data; GitHub cron can run late.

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

Re-run: Actions → "Research (walk-forward)" (`mode`: swing | intraday | both), then
`python -I tools/run_log.py research.yml --table`.

## Ideas not yet done
- More history for selection (user preferred 1 year), SIP data ($99/mo) for intraday signals,
  combining TOM with a second daily method on its idle days, volatility-targeted position sizing.
