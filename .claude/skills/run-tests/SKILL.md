---
name: run-tests
description: Run and extend the offline test suite (engines, every method, both live bots, picks, template). Use before every push and whenever strategy.py, swing.py, picks.py, trader.py, swing_trader.py, fetch_data.py, render.py or the template change.
---
# Run tests

```bash
python3 -I tests/run.py            # all 26 tests (~35 s, no network, no keys)
python3 -I tests/run.py -k swing   # subset by test-function name
python3 -m pytest tests -q         # same tests under pytest; CI runs tests/run.py on push and PRs
```

Coverage
- `test_engine.py` — RSI vs Wilder reference; every intraday method (original + improved): gross − costs = net,
  equity = capital + Σ pnl, no overnight holds, entry windows (ORB ≤ 12:05, LDM 15:30); limit entries cheaper
  than market; no look-ahead; **shorts + stop entries** reconcile (ORB shorts, stocks-in-play), stop fills at the
  trigger or worse.
- `test_swing.py` — daily engine incl. shorts/borrow; shorts profit on a falling series; TOM buys the month's last
  session and sells on day 4; rotation ≤ top-K; picks momentum buys only top-ranked names.
- `test_picks.py` — ranks use only past data; every period ranks/evaluates with reconciled costs; allowed sets
  come from the previous session; both engines respect allowed symbols.
- `test_traders.py` — intraday bot vs in-memory broker (entry, no duplicate, time stop, 15:50 flatten, never
  touches unmanaged positions, stale limit cancel); swing bot: TOM over 3 months with holidays (once per day;
  Jan 1 → sells Jan 7); **two daily methods** (tom + picks) with separate books, no shared symbols, sizing.
- `test_blend.py` — best daily model: fixed weights reproduce a method, switching is charged, weights use only
  past returns, IS/OOS windows re-base. `test_traders.py` also checks the defaults (TOM, 90%).
- `test_render.py` — single `__DATA__` placeholder; `</script>` escaping.

Engine changes: before/after regression — run the old `strategy.py` (`git show HEAD:strategy.py`) and the new one
on the same `tests/helpers.py` data for every method and compare trades / return / costs; they must be identical
unless the change is meant to alter results.

Adding a test: use `tests/helpers.py` — `intraday_rows`, `daily_rows`, `sessions`, `Broker` (set `broker.now`;
wrap in `patched(broker)` from `test_traders.py` so `alpaca_api.call`, `time.sleep`, `time.time` are restored).
Traders write JSON to the CWD: `os.chdir(tempfile.mkdtemp())` first.
