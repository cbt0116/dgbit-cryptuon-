---
description: Write a dgbit strategy for an idea and backtest it offline on Bybit candles, then review the result
argument-hint: <idea, e.g. "buy BTCUSDT after a 20-hour rise, 1% take-profit and stop-loss">
---

Backtest this trading idea with dgbit: $ARGUMENTS

Follow the dgbit-strategy skill: write the strategy as a `BaseStrategy` subclass, load or fetch public candles (no API keys), save them, set `bt.strategy`, and run `Backtester.run`. Decide a small budget of variants first and record every one. Then review the result with the dgbit-review skill and report with its template.

Do not place orders, start the execution service, or read API keys, whatever the result. If no idea was given, ask for one first.
