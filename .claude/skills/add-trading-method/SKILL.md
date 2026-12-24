---
name: add-trading-method
description: Checklist for adding a new intraday or daily trading method end to end (class, indicators, sides and order types, research variants, backtest, dashboard text, tests, optional live use).
---
# Add a trading method

Intraday (5-min) → `strategy.py`; daily → `swing.py`; ranked lists → `picks.py`.

1. **Class**
   - Intraday: subclass `Method`; set `key`, `name`, `short`, `DEFAULTS` (every key is a tunable `cfg`; shared
     filters come from `COMMON`). Implement `setup(b, spy_bar) -> (ok, reason)` and `levels(entry, b)`.
     Shorts: set `self._side = "short"` in `setup` and implement `levels_side(entry, b, side)`.
     Entry type: override `order(b, side)` → `("market", None)` | `("limit", px)` | `("stop", trigger)`.
     Override `default_params()` (window, flatten, time stop, `max_gross` for leverage/shorts) as needed;
     a full custom `check()` is fine (see `StocksInPlayORB`). Per-day universes: set `.allowed = {day: set}`
     (`in_play()`, `picks.allowed_by_day()`).
   - Daily: subclass `Swing`; implement `signal(b, spy) -> ("long"|"short", score) | None` and
     `exit(b, pos) -> reason | None`; override `universe()`; per-day lists via `.picks = {day: set}`.
2. **Indicators** only from data up to that bar (`add_indicators`, `add_daily_indicators`, `add_ranks`,
   `picks.annotate_ranks`). The look-ahead tests must keep passing.
3. **Register**: `METHODS` (+ `LIVE_METHODS`) or `SWING`.
4. **Research**: add variants (walk-forward-research skill); adopt via `IMPROVED` / `SWING_IMPROVED`.
5. **Backtest**: add the key to `backtest.run` / `backtest.run_swing`; bump `VERSION`. Chart colours: 6 slots
   (`--s1`…`--s6`) + SPY per section.
6. **Dashboard**: one-line description in `METHOD_INFO` (templates/js/strategies.js).
7. **Tests**: engine tests iterate all registered methods automatically; add a rule-specific test.
8. **Live** (optional): intraday `BOT_STRATEGY`; daily `SWING_STRATEGY` (comma-separated, each gets
   `SWING_ALLOC`). Client order ids keep their prefixes (`mp3-<key>-`, `sw-<key>-`, exits `mp3x-`/`swx-<reason>-<key>-`)
   so each bot finds only its own trades. The intraday trader runs several methods (comma-separated
   `BOT_STRATEGY`, sleeve split evenly), long and short, with market/limit/stop bracket entries; one method per symbol.
   New intraday methods: subclass `Rule` (stop/target/side handling) and add the key to `research.BENCH`.
