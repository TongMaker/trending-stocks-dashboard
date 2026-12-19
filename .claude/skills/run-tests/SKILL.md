---
name: run-tests
description: Run and extend the offline test suite for strategies, engines, both live traders and the page template. Use before every push and whenever strategy.py, swing.py, trader.py, swing_trader.py, render.py or the template change.
---
# Run tests

```bash
python3 -I tests/run.py            # all (~5 s, no network, no keys)
python3 -I tests/run.py -k swing   # subset by name
python3 -m pytest tests -q         # same tests under pytest
```

What is covered
- `test_engine.py` — RSI vs Wilder reference; every intraday method (original + improved): costs reconcile
  (gross − costs = net, equity = capital + Σ pnl), no overnight holds, entry windows (ORB ≤ 12:05, LDM 15:30);
  limit entries cheaper than market; no look-ahead.
- `test_swing.py` — daily engine cost reconciliation incl. shorts/borrow; shorts profit on a falling series;
  TOM buys the month's last session and sells on day 4; rotation holds ≤ top-K.
- `test_traders.py` — intraday bot vs in-memory broker (entry, no duplicate, time stop, 15:50 flatten, never
  touches unmanaged positions, stale limit cancel); swing bot over 3 months with holidays (once per day,
  Jan 1 holiday → sells Jan 7).
- `test_render.py` — single `__DATA__` placeholder; `</script>` escaping.

Adding a test: use `tests/helpers.py` — `intraday_rows`, `daily_rows`, `sessions`, and `Broker` (set
`broker.now`, wrap calls in `patched(broker)` from `test_traders.py` so `alpaca_api.call`, `time.sleep`,
`time.time` are restored). Traders write their JSON to the CWD: `os.chdir(tempfile.mkdtemp())` first.
