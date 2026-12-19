---
name: dgbit-strategy
description: Write a dgbit trading strategy (a BaseStrategy subclass) and backtest it offline on Bybit OHLCV candles with dgbit's Python Backtester. Use when creating or editing a dgbit strategy, choosing its parameters, loading candles for it, or running a dgbit backtest. Backtest-only - never places orders or reads exchange keys.
---

# Write and backtest a dgbit strategy

## Safety first

dgbit can place orders on Bybit. This skill does not.

- Work only with backtests on historical candles. Do not call `dgbit trade ...`, `POST /api/execution/orders`, `create_order`, `close_position`, `RealtimeTrader` or the execution service, on testnet or mainnet, unless the user explicitly asks for that exact action in this conversation. Before any order, even on testnet, show the exchange, testnet or mainnet, symbol, side, type, quantity and price, and wait for the user to confirm.
- Never ask for, read, print, paste or write API keys or secrets. Candles are public: neither `BybitDataFetcher` nor this skill needs a key. If keys are needed for something the user asked for, they belong in the user's environment (`BYBIT_API_KEY`, `BYBIT_API_SECRET`) or `.env`, set by the user; never in a prompt, a file you write, a command line or a commit.
- Live execution remains experimental. The service defaults to simulation and delegates Bybit calls to the shared V5 adapter (#3). Only mocked calls have been verified. `BYBIT_TESTNET` defaults to true (#26). The new `dgbit paper run` command replaces `RealtimeTrader` (#31) with simulated fills on public testnet candles or local CSV data. Only start paper sessions on explicit request. They never authorise exchange orders.
- A backtest result is not a reason to trade. Hand it to the `dgbit-review` skill first.

## The strategy interface

Strategies live in `dgbit_core.trading` (source: `dgbit-api/shared/python/dgbit_core/trading/strategy.py`, examples in `trading/examples.py`). Read those files rather than guessing.

```python
import pandas as pd

from dgbit_core.trading import (
    BaseStrategy, SignalType, StrategyMetadata, TradeDirection, strategy_registry,
)


class Momentum(BaseStrategy):
    metadata = StrategyMetadata(
        name="momentum_20",                 # registry key; must be unique
        description="Enter long after a 20-bar rise",
        signal_type=SignalType.MOMENTUM,
        default_direction=TradeDirection.LONG,
        parameters={"lookback": {"type": "int", "default": 20}},
    )

    def __init__(self, lookback: int = 20, **kwargs):
        super().__init__(**kwargs)         # min_signal_threshold, take_profit_pct, stop_loss_pct
        self.lookback = lookback           # set your own params; BaseStrategy does not

    def generate_signal(self, data: pd.DataFrame) -> float:
        self.validate_market_data(data)    # needs timestamp, open, high, low, close, volume
        if len(data) <= self.lookback:
            return 0.0
        r = data["close"].iloc[-1] / data["close"].iloc[-1 - self.lookback] - 1
        return float(min(1.0, max(0.0, 0.5 + 10 * r)))


strategy_registry.register(Momentum)      # raises ValueError if the name is taken
```

- `generate_signal` sees test rows through the current close, optionally capped by `lookback_window`. It returns a float, usually 0.0 to 1.0. The default `should_enter` requires a signal strictly above `min_signal_threshold`.
- Set `take_profit_pct` and `stop_loss_pct` explicitly. Check both fill fees against the target because they can consume the gross gain.
- Extra keyword arguments that you do not handle land in `self._extra_params`; they are not attributes. Set every parameter in `__init__`.
- Use only `data.iloc[-1]` and earlier rows. Do not use `shift(-n)`, centred rolling windows or anything computed on the whole series outside `generate_signal`.
- Built-in strategies: `wavelet_reversal`, `ma_crossover`, `rsi`, `bollinger_bands`. Importing `dgbit_core.trading` registers them. For all of them a higher signal is a stronger case to enter in `default_direction`; `rsi` and `bollinger_bands` buy oversold markets.
- Return `TradeDirection.LONG` or `TradeDirection.SHORT` for each entry. If the default is `BOTH`, override `should_enter` to choose a side. A `BOTH` entry raises `ValueError`. Since the #22 fix, shorts use the high for stops and the low for targets. Unresolved ties go to the stop.

## Get candles

Columns: `timestamp, open, high, low, close, volume`. Either load a CSV the user provides, or fetch public Bybit **mainnet** spot candles with no key:

```python
from dgbit_core.data.data_fetcher import BybitDataFetcher

df = BybitDataFetcher(testnet=False).get_kline_data("BTCUSDT", interval="60", limit=1000)
```

- Use a Bybit interval string (`"1"`, `"5"`, `"60"`, `"240"`, `"D"`). The fetcher honors an explicit `limit` up to 1000 candles per call. Omitting it uses the legacy `lookback_hours * 60` count with the same cap. Rows come back sorted oldest first with naive UTC timestamps.
- Do not use `dgbit data klines` for research: the CLI builds its adapters with `testnet=True`, and testnet prices are not market prices.
- Save the candles you used (for example `data/BTCUSDT_60.csv`) so the run can be repeated.

## Run the backtest

```python
from dgbit_core.backtesting.backtester import BacktestConfig, Backtester   # works on every release; dgbit_core.backtesting re-exports both after #21
from dgbit_core.trading import create_strategy

bt = Backtester(BacktestConfig(initial_capital=10_000, transaction_fee=0.001, train_split=0.7))
bt.strategy = create_strategy("momentum_20", lookback=20, min_signal_threshold=0.6,
                              take_profit_pct=0.01, stop_loss_pct=0.01)
result = bt.run(df)
print(result.metrics)
```

- Set `bt.strategy` explicitly. Pass `intrabar=finer` to `run` only with aligned lower-timeframe data.
- The initial training fraction defaults to 0.7. `walk_forward_splits` refits on earlier rows before each subsequent test fold. Keep a separate holdout for parameter selection.
- Check the position budget from `calculate_position_size`, which uses `position_size_pct` and confidence by default. Fills record base quantity and the fee for each side. Report `transaction_fee`, any maker or taker overrides and `slippage`.
- Closed-trade metrics include fees. Report `total_return`, `max_drawdown`, `open_positions` and `unrealized_pnl`. Open positions are marked at every close, including the last one. Sharpe and Sortino are per candle.
- `bt.plot_results(df, result)` writes HTML files to `reports/`. Call it only if the user wants charts.

## Iterate honestly

Every parameter set you try is a trial. Decide a small budget (for example 5 variants) before you start, keep a list of every variant and its metrics, and report all of them with the best one. Then follow `dgbit-review` before saying anything about whether the strategy works.
