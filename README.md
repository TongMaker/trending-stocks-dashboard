# Trending Stocks Dashboard

Live page: https://huggingface.co/spaces/Tongmaker/trending-stocks-dashboard

A scheduled GitHub Action (`.github/workflows/update.yml`) runs `fetch_data.py`, which
1. gets the most active US stocks by volume from Alpaca's screener API,
2. pulls their daily bars (free IEX feed) from Alpaca's market data API,
3. renders a fresh, self-contained `index.html` (data baked in) from `templates/dashboard.html` via `render.py`,
   and uploads it with `data.json` to the Hugging Face Space in one commit.

Render locally: `python render.py data.json index.html`.

## Required repository secrets
- `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` – keys from your Alpaca account (paper keys work)
- `HF_TOKEN` – Hugging Face token with write access to the Space

Notes: the free IEX feed covers IEX-traded volume only, so prices can differ slightly from the consolidated tape.
Not financial advice.
