# Trade record of the live bots (Alpaca paper account)

Saved every evening by `journal.py`, one folder per month. Times are UTC, amounts in US dollars, `bps` = hundredths of a percent.

| file | one row for | worth knowing |
|---|---|---|
| `orders.csv` | every order, also cancelled and rejected ones | `parent`: the order a stop belongs to · `tag`: the bot and reason that sent it |
| `fills.csv` | every execution | `bid`, `ask`: market prices at that moment · `cost_bps`: paid above (sold below) the middle of the two · `open`: the day's opening price, at which the tests trade |
| `trades.csv` | every closed trade | `r`: gain compared with the planned loss · `best_pct`, `worst_pct`: how far it was ahead and behind before it was closed |
| `holdings.csv` | every open position at the end of a day | |
| `days.csv` | every bot and day | `gain` = since the bot started, closed plus open |
| `equity.csv` | account value every 15 minutes of the session | |
| `cash.csv` | fees, dividends and interest | |
| `decisions.jsonl` | every day's rankings with the values and weights behind them | what the bots knew when they decided |
| `quality.jsonl` | every day's small-company list, rated by what the companies had reported to the SEC by the evening before | `out`: the worst third, left out by the ranking that is only followed (`tracked.py`) |
| `qqq.jsonl` | every session of the QQQ rule that is only followed, from Jan 4 2027 (`tracked_qqq.py`), written once | `gain`, `cost`, `hold` (holding QQQ, close to close): shares of the money · `orders`: New York time, −2 to 2 (sold / bought), price of the calculation, bps it would have cost at the real quotes 5 seconds later |
| `qqq.json` | the same rule as the dashboard shows it (Trading → Trending stocks): totals, last trades, drawing of the last session | made again every evening |
| `compare.json` | live results next to the backtest on the same days | made by `livecheck.py`, shown on the dashboard under Strategies and, for the followed ranking (`tracked`), under Trading |

`BTC/USD` orders tagged `ct-` (bot `other`) were a test of the order path, not a trading decision.
