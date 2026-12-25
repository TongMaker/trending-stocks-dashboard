# Trending Stocks Dashboard

Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard

A scheduled GitHub Action (`.github/workflows/update.yml`) runs `fetch_data.py`, which
1. gets the most active US stocks by volume from Alpaca's screener API,
2. pulls ~1 year of daily bars (full market) plus the last 5 sessions of 15-minute bars (IEX) from Alpaca,
3. renders a fresh, self-contained `index.html` (data baked in) from `templates/` via `render.py`,
   and uploads it with `data.json` to the Hugging Face Space in one commit.

## Dashboard features
- Time horizons: 1D, 5D (intraday 15-min), 1M, 3M, 6M, YTD, 1Y (keys 1–7)
- Sortable watchlist with per-horizon return, sparkline, volume and 52-week range
- Detail chart with crosshair tooltip, volume pane, baseline, and period stats (high/low, volatility, avg volume)
- Relative-performance chart for up to 3 stocks, and a returns heatmap across all horizons
- Dark/light theme, shareable URL state (`#h=3M&s=NVDA&c=NVDA,AAPL`), auto-refresh from `data.json`

Render locally: `python render.py data.json index.html`.

## Paper-trading bot (v3 short-term strategy)
Each workflow run also executes one tick of `trader.py` on the **Alpaca paper account** (the trading endpoint is
hard-coded to paper — it cannot place live orders), and `backtest.py` once a day. Results appear in the
dashboard's **Paper trading bot** tab: equity, realized P&L, win rate, R-multiples, open positions with their
stop/target, closed trades, the latest scan, and a backtest of v3 against the legacy v2 scalper.

Strategy (see `strategy.py` for the full rules): long-only VWAP trend pullback on 5-minute bars — SPY and the
stock above VWAP, EMA9 > EMA21, pullback to EMA21/VWAP, bullish resumption bar, RSI 45–70, volume ≥ average.
Bracket order with stop under the pullback (0.75–1.5 ATR) and 2R target; 0.5% equity risk per trade, ≤4
positions; entries 10:00–15:00 ET, 60-min time stop, flat by 15:50 ET, halt after −2% on the day.
Only positions opened by the bot (client order ids `mp3-…`) are ever managed.

Methods (`strategy.py`): `v3` VWAP trend pullback, `orb` 30-min opening-range breakout, `mr` RSI(2) mean
reversion in an uptrend, plus `v2` (your legacy scalper rules) and SPY buy & hold as benchmarks. Choose the live
method with repository variable `BOT_STRATEGY` (`orb` default, `v3` or `mr`).

Backtest (`backtest.py`, once a day): every method over the last 12 months of 5-minute bars on a fixed basket,
with full costs on every fill — 2 bps slippage + 1 bps half-spread on market/stop fills, SEC Section 31 fee and
FINRA TAF on sells, $0 commission — reported gross and net, with drawdown, Sharpe and monthly returns.

Two paper bots share the account — intraday 10% (`INTRADAY_ALLOC`), daily 90% (`SWING_ALLOC`, per daily method;
default: the rest split evenly): the **intraday bot** (`trader.py`, ORB by default) and the **daily swing bot**
(`swing_trader.py`) running the best daily model, turn-of-the-month on SPY (`SWING_STRATEGY`, comma-separated:
`tom`, `picks`, `trend`, `pullback`, `regime`, `rotation`; `research.py --blend` compares mixes of them). The market tab's **Top picks** lists
(`picks.py`) rank 40 liquid large caps per trading period; **fundamentals** come from Finnhub (add a free
`FINNHUB_API_KEY` repository secret). The swing bot decides once a day from the previous close and submits
market-on-open orders before 09:28 ET. `research.py` (Actions → Research) re-runs the walk-forward selection.

Pause new entries: set repository variable `BOT_ENABLED` to `false` (Settings → Secrets and variables →
Actions → Variables). Exits and the dashboard keep running.

## Required repository secrets
- `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` – keys from your Alpaca account (paper keys work)
- `HF_TOKEN` – Hugging Face token with write access to the Space

Notes: finished days show full-market prices and volumes; today's running prices come from the IEX exchange (the free plan has the full market
15 minutes late), so they can differ slightly from the consolidated tape.
Not financial advice.

## Repository layout
```
CLAUDE.md                 project map + rules for Claude Code sessions (short on purpose)
.claude/settings.json     allowed routine commands; blocks reading large generated files
.claude/skills/           run-tests · walk-forward-research · add-trading-method · deploy-and-verify · progress-log
.claude/PROGRESS.md       every change, result and decision so far
strategy.py  swing.py     intraday / daily methods, costs and engines
picks.py  fundamentals.py  top-picks scoring / Finnhub company fundamentals
trader.py  swing_trader.py  live paper bots (one tick per workflow run)
research.py  backtest.py  walk-forward selection / daily dashboard backtest
fetch_data.py  render.py  templates/                 market data + page build
alpaca_api.py             REST client (trading hard-wired to the paper endpoint)
guide/                    how-it-works.html: the whole app explained, interactive, one file (open it in a browser)
tests/                    offline test suite (`python -I tests/run.py`), CI in .github/workflows/tests.yml
tools/                    run_log.py (condensed Actions logs) · preview.py (offline UI preview)
```
