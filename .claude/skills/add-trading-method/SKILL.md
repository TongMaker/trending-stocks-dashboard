---
name: add-trading-method
description: Checklist for adding a new intraday or daily trading method end to end (strategy class, indicators, research variants, backtest, dashboard text, tests, optional live use).
---
# Add a trading method

Intraday (5-min) → `strategy.py`; daily → `swing.py`.

1. **Class**
   - Intraday: subclass `Method`; set `key`, `name`, `short`, `DEFAULTS` (any key is a tunable `cfg`);
     implement `setup(b, spy_bar) -> (ok, reason)` and `levels(entry, b) -> (stop, target)`; override
     `default_params()` / `window_end()` / `exit_signal()` if needed. Shared filters come from `COMMON`.
   - Daily: subclass `Swing`; implement `signal(b, spy) -> ("long"|"short", score) | None` and
     `exit(b, pos) -> reason | None`; override `universe()` if not the default list.
2. **Indicators** in `add_indicators` / `add_daily_indicators` using only data up to that bar (the look-ahead
   test must keep passing). Cross-sectional features: see `add_ranks`.
3. **Register**: `METHODS` (+ `LIVE_METHODS` if it may trade live) or `SWING`.
4. **Research**: add variants (walk-forward-research skill). Adopt via `IMPROVED` / `SWING_IMPROVED`.
5. **Backtest**: add the key to the loop in `backtest.run` or `backtest.run_swing`; bump `VERSION`.
   Charts have 5 colour slots + SPY — keep ≤ 5 methods per section.
6. **Dashboard**: one-line description in `METHOD_INFO` (template; grep `METHOD_INFO`).
7. **Tests**: the engine tests iterate over all registered methods automatically; add a rule-specific test.
8. **Live** (optional): intraday via `BOT_STRATEGY`, daily via `SWING_STRATEGY` repo variables; client order
   id tags must keep their prefixes (`mp3-`/`sw-`) so the bots can find their own trades.
