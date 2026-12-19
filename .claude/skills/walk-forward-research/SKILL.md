---
name: walk-forward-research
description: Improve or re-tune trading methods honestly — pre-declare variants, run research.py in GitHub Actions on real Alpaca data, choose on the in-sample months only, check out-of-sample, then adopt. Use whenever someone asks to improve performance, tune parameters, or compare methods.
---
# Walk-forward research

The sandbox cannot reach Alpaca; research runs in Actions (`.github/workflows/research.yml`).

1. **Declare variants first** in `research.py`: `VARIANTS[...]` (intraday) or `SWING_VARIANTS[...]` (daily).
   Keep ~5–10 meaningful variants per method; no wide sweeps. Split dates: `strategy.SPLIT`.
2. `python3 -I tests/run.py`, commit, push.
3. Dispatch and read:
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/research.yml/dispatches \
     -f ref=main -f "inputs[mode]=swing"        # swing | intraday | both
   sleep 90; python3 -I tools/run_log.py research.yml --table
   ```
   Lines `== <method>: chosen ...` and `BEST intraday|swing ...` are the rule-based picks
   (best in-sample Sharpe after costs with the minimum trade count).
4. **Adopt only the in-sample pick** — never choose by looking at out-of-sample. Update `IMPROVED` /
   `SWING_IMPROVED` (+ `*_LABEL`) and rewrite the comment block above them with IS and OOS numbers.
5. Bump `backtest.VERSION`, run tests, push, then the deploy-and-verify skill.
6. Log the result in `docs/PROGRESS.md` (one short entry) and report honestly, including OOS losses.

Gotchas: one year ≈ 251 sessions; the OOS third is ~4 months — small samples, say so. Full-year numbers include
the in-sample months, so quote the OOS column as the fair test.
