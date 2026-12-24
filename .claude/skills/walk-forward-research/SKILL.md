---
name: walk-forward-research
description: Improve or re-tune trading methods honestly — pre-declare variants, run research.py in GitHub Actions on real Alpaca data, choose on the in-sample months only, check out-of-sample, then adopt. Use whenever someone asks to improve performance, tune parameters, compare methods, or test the picks lists.
---
# Walk-forward research

The sandbox cannot reach Alpaca; research runs in Actions (`.github/workflows/research.yml`, input `mode`).
Split dates: `strategy.SPLIT` (IS Dec 24 2025 – Aug 20 2026, OOS Aug 21 – Dec 18 2026).

| mode | what | variants live in |
|---|---|---|
| `intraday` | v3 / ORB / MR / LDM on the 10-stock basket (5-min) | `VARIANTS` |
| `swing` | trend / pullback / regime / rotation / TOM / picks (daily, 25 symbols) | `SWING_VARIANTS` |
| `both` | intraday + swing | |
| `picks` | picks lists vs universe/SPY + hit rates; bots limited to picks | `main_picks()` |
| `sip` | stocks-in-play ORB variants, ORB with shorts vs live ORB (40 stocks, 5-min, ~5 min run) | `SIP_VARIANTS` |
| `options` | 13 SPY option strategies (model-priced) 2018–23 vs 2024–26 + model check vs real quotes + calibration | `options.SPECS` |
| `earnings` | earnings-day gap / drift variants on ~105 large caps; event dates via `EARN_IDENT` (volume, gap, news, edgar — edgar needs `SEC_USER_AGENT`) | `earnings.py` |
| `improve` | the 20 methods × 15-min / limit / filters / meta-label ML filter; CHOSEN + TOP5 lines (~16 min) | `IMPROVE_VARIANTS`, `metalabel.py` |
| `bench` | all 20 intraday methods on trending stocks (day picks top 10) and SPY/QQQ/IWM; TOP5 lines (~4 min) | `BENCH` |
| `nm` | noise-area momentum on SPY/QQQ vs live ORB (5-min, ~2 min run) | `NM_VARIANTS` |
| `blend` | best daily model: fixed and trailing-winner mixes of the six daily methods (~1 min) | `blend.RULES` |
| `daily_live`, `crypto_live` | does the live bot rank the same stocks / coins as the test on the same day? Run after every change of a list, a filter or a price source | `research_daily.live_list`, `research_crypto.live_ranking` |
| `daily_listed` | asks Finnhub when every company of the small-company test was first listed; test with and without the older ones (~25 min) | `data/listed.json` |

Everything that starts with `daily_` or `crypto` runs on `ref=claude/fervent-hypatia-3atoo1` (its cache has the history) and only while the stock market is closed.

1. **Declare variants first** (≈5–10 per method, meaningful, no wide sweeps).
2. `python3 -I tests/run.py`; commit; push.
3. Run and read:
   ```bash
   gh api -X POST repos/TongMaker/trending-stocks-dashboard/actions/workflows/research.yml/dispatches \
     -f ref=main -f "inputs[mode]=swing"
   sleep 120; python3 -I tools/run_log.py research.yml --table      # or --grep '^== |BEST'
   ```
   `== <method>: chosen …` and `BEST …` lines (blend: `* ` marks the chosen rule) are the rule-based picks (best IS Sharpe after costs with the
   minimum trades: 30 intraday, 15 trend/pullback, 10 rotation, 5 TOM).
4. **Adopt only the in-sample pick** — never by looking at OOS. Update `IMPROVED` / `SWING_IMPROVED` (+ labels)
   and the comment block above them with IS and OOS numbers; bump `backtest.VERSION`.
5. When results look extreme, inspect gross vs costs (`RESULT` json has `gross_return`, `cost_total`,
   `win_rate`, `sides`) before believing them — e.g. tight stops on 5-min bars are punished by the
   stop-first rule.
6. Tests, push, deploy-and-verify skill, then the progress-log skill.

Before adopting a stock-picking rule, rerun it without its best 1–5 names (`research_smallswing.py --concentration`): one
stock can make the whole OOS result.
**First make sure the test buys what the bot would buy.** Prices alone take a company for new when it changed exchange, ticker or share class: 195 of the
1,196 in the small-company test, which made half of the trained rule's past gain (row 56). IEX volumes are a few percent of the market's: a limit in dollars
means another list on each feed.

Report honestly: small OOS samples (~4 months), quote OOS as the fair test, say when nothing beat the live method.
