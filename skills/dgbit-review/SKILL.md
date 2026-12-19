---
name: dgbit-review
description: Review a dgbit backtest result for the backtester's known biases, data problems and selection bias before anyone trusts it. Use when asked whether a dgbit backtest, win rate, return or strategy claim is credible, before presenting your own dgbit results, and before any talk of trading a strategy.
---

# Review a dgbit backtest result

dgbit's `Backtester` (`dgbit-api/shared/python/dgbit_core/backtesting/backtester.py`) is simple and has known modelling problems, collected in issue #32. A number from it is a first look, not evidence. Check these in order and say which you could not check.

## 1. Did it run on the code you think it did?

- Identify paper sessions by `source=paper` in the JSONL log. Report them separately. Paper cash excludes open PnL and simulated fills do not establish live execution quality.
- On `main` before PR #37, the first exit raises `TypeError` in `Position.return_pct`. If a result exists anyway, ask how: a hand-patched backtester, or a run with zero exits (`total_trades == 0`)?
- Was `bt.strategy` set? `Backtester()` defaults to `WaveletReversalStrategy` whatever the caller meant. Check `type(bt.strategy).__name__` and `bt.strategy.get_config()`.
- For REST or dashboard jobs, compare the saved result's strategy, parameters, interval, limit, starting capital and fee with the intended inputs. Workers before the #27 fix ignored these settings. Treat those older runs as wavelet backtests on one-minute candles with default capital and fees.

## 2. Is the metric what it says?

- `win_rate`, `avg_return` and `profit_factor` are computed on returns **before fees**. Only `total_return` and `final_capital` include fees. A profit factor above 1 with a negative `total_return` is common; quote `total_return`.
- `win_rate` and `total_return` are fractions, not percentages.
- `max_drawdown` is measured against the running equity peak. Versions before the #24 fix used the run's highest equity and could overstate it. The equity curve holds realised capital only, so losses inside an open trade never show up.
- There is no Sharpe ratio, Sortino ratio or exposure. Do not report one unless you computed it yourself, and say how.
- Metrics cover only the test slice: the rows after `train_split` (default the last 30%). The last candle is never evaluated and a position still open at the end is dropped.

## 3. What does the simulation assume?

- Every entry uses 100% of capital; `position_size_pct` is ignored.
- Entry fills at the signal candle's close. Exits fill exactly at the take-profit or stop-loss price. Since the #22 fix, a candle touching both levels exits at stop-loss for either side. Earlier versions assumed take-profit first for longs.
- Fees are a flat `transaction_fee` per side (default 0.1%). No slippage, maker/taker split or funding on perpetuals.
- With default `take_profit_pct=0.002` and the default fee, a take-profit exit nets about 0%.
- Check the version before trusting short results. Before #22, the backtester could record a short take-profit even when the price never reached the target. Shorts now use the candle high for stops and the low for targets. Entries with `TradeDirection.BOTH` raise `ValueError`.

## 4. What was the data?

- Source and venue: a CSV (whose?), `BybitDataFetcher(testnet=False)` (Bybit mainnet spot, public, no keys), or the CLI/adapters with `testnet=True` (testnet prices are not market prices; reject those for research). After the #26 fix, fetchers default to `BYBIT_TESTNET` (true when unset); verify the resolved environment rather than assuming mainnet.
- Symbol, interval, first and last timestamp, row count, and how many rows were in the test slice. `BybitDataFetcher` returns at most 1000 candles per call, so a "long" backtest on 1-minute data covers under a day.
- Gaps or duplicated timestamps, and whether the period is one regime (one trend) only.

## 5. Was the search counted?

- How many strategies and parameter sets were tried before this one? The best of many is biased upward. Ask for the full list; if there is none, say the result is one draw from an unknown search.
- Were parameters tuned on the same slice that is reported? With one fixed split there is no untouched holdout unless the user kept one aside.
- For a fair comparison, give the buy-and-hold return over the same test slice.

## Write the review

```text
Strategy:    <name and get_config()>, set on bt.strategy: yes/no
Code:        dgbit <commit or version>; exit bug (#37) fixed: yes/no/patched by hand
Data:        <source>, <symbol> <interval>, <first> to <last>, <rows> rows, test slice <rows>
Result:      total_return <x> after fees (buy and hold <y>), <n> trades, max_drawdown <z> (running peak, realised capital only; verify #24 fix)
Not in it:   slippage, sizing, funding, open-position losses, Sharpe
Search:      <k> variants tried / unknown
Verdict:     <one line; "not evidence of an edge" unless the checks above hold up>
```

Never recommend live trading from a backtest review. If the user wants to trade, point them to Bybit testnet first and to the safety rules in the `dgbit-strategy` skill.
