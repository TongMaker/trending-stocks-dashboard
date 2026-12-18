# Trending Stocks Dashboard

Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard

A scheduled GitHub Action (`.github/workflows/update.yml`) runs `fetch_data.py`, which
1. gets the most active US stocks by volume from Alpaca's screener API,
2. pulls ~1 year of daily bars plus the last 5 sessions of 15-minute bars (free IEX feed) from Alpaca,
3. renders a fresh, self-contained `index.html` (data baked in) from `templates/dashboard.html` via `render.py`,
   and uploads it with `data.json` to the Hugging Face Space in one commit.

## Dashboard features
- Time horizons: 1D, 5D (intraday 15-min), 1M, 3M, 6M, YTD, 1Y (keys 1–7)
- Sortable watchlist with per-horizon return, sparkline, volume and 52-week range
- Detail chart with crosshair tooltip, volume pane, baseline, and period stats (high/low, volatility, avg volume)
- Relative-performance chart for up to 3 stocks, and a returns heatmap across all horizons
- Dark/light theme, shareable URL state (`#h=3M&s=NVDA&c=NVDA,AAPL`), auto-refresh from `data.json`

Render locally: `python render.py data.json index.html`.

## Required repository secrets
- `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` – keys from your Alpaca account (paper keys work)
- `HF_TOKEN` – Hugging Face token with write access to the Space

Notes: the free IEX feed covers IEX-traded volume only, so prices can differ slightly from the consolidated tape.
Not financial advice.
