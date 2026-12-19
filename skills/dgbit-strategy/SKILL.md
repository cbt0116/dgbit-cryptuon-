---
name: dgbit-strategy
description: Write a dgbit trading strategy (a BaseStrategy subclass) and backtest it offline on Bybit OHLCV candles with dgbit's Python Backtester. Use when creating or editing a dgbit strategy, choosing its parameters, loading candles for it, or running a dgbit backtest. Backtest-only - never places orders or reads exchange keys.
---

# Write and backtest a dgbit strategy

## Safety first

dgbit can place orders on Bybit. This skill does not.

- Work only with backtests on historical candles. Do not call `dgbit trade ...`, `POST /api/execution/orders`, `create_order`, `close_position`, `RealtimeTrader` or the execution service, on testnet or mainnet, unless the user explicitly asks for that exact action in this conversation. Before any order, even on testnet, show the exchange, testnet or mainnet, symbol, side, type, quantity and price, and wait for the user to confirm.
- Never ask for, read, print, paste or write API keys or secrets. Candles are public: neither `BybitDataFetcher` nor this skill needs a key. If keys are needed for something the user asked for, they belong in the user's environment (`BYBIT_API_KEY`, `BYBIT_API_SECRET`) or `.env`, set by the user; never in a prompt, a file you write, a command line or a commit.
- Live execution remains experimental because the execution service still uses pre-V5 methods (#3). `BYBIT_TESTNET` defaults to true (#26). The new `dgbit paper run` command replaces `RealtimeTrader` (#31) with simulated fills on public testnet candles or local CSV data. Only start paper sessions on explicit request. They never authorise exchange orders.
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

- `generate_signal` gets every candle up to and including the current one and returns a float, usually 0.0 to 1.0. `should_enter` enters when the signal is strictly above `min_signal_threshold` (default 0.5; 0.75 for `wavelet_reversal`).
- Exits are fixed take-profit and stop-loss percentages from the entry price: `take_profit_pct` (default 0.002) and `stop_loss_pct` (default 0.005). The default take-profit equals the default round-trip fee (2 x 0.1%), so with defaults a take-profit exit nets about 0%. Set both explicitly.
- Extra keyword arguments that you do not handle land in `self._extra_params`; they are not attributes. Set every parameter in `__init__`.
- Use only `data.iloc[-1]` and earlier rows. Do not use `shift(-n)`, centred rolling windows or anything computed on the whole series outside `generate_signal`.
- Built-in strategies: `wavelet_reversal`, `ma_crossover`, `rsi`, `bollinger_bands`. Importing `dgbit_core.trading` registers them. For all of them a higher signal is a stronger case to enter in `default_direction`; `rsi` and `bollinger_bands` buy oversold markets.
- Return `TradeDirection.LONG` or `TradeDirection.SHORT` for each entry. If the default is `BOTH`, override `should_enter` to choose a side. A `BOTH` entry raises `ValueError`. Since the #22 fix, shorts use the high for stops and the low for targets. If a candle touches both levels, stop-loss takes precedence for either side.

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
print(result.metrics)   # dict; there is no Sharpe ratio
```

- `Backtester` always starts with `WaveletReversalStrategy`. Assign `bt.strategy` yourself; `run()` takes only the data.
- `train_split` (default 0.7) gives the first 70% to `strategy.train()` and simulates only on the last 30%. Metrics cover that 30%.
- `result.metrics` keys: `total_trades`, `win_rate` (0 to 1), `avg_return` (per trade, before fees), `avg_duration` (minutes), `final_capital`, `total_return` (fraction, after fees), `max_drawdown` (fraction), `profit_factor` (before fees), `wins`, `losses`. `result.trades` lists entries and exits.
- `bt.plot_results(df, result)` writes HTML files to `reports/`. Call it only if the user wants charts.
- Known bug on `main`: the first exit raises `TypeError: unsupported operand type(s) for -: 'NoneType' and 'float'` in `Position.return_pct`, because the position is scored before it is closed. Open PR #37 fixes it. If you hit it, tell the user; do not patch the backtester silently to get a number.

## Iterate honestly

Every parameter set you try is a trial. Decide a small budget (for example 5 variants) before you start, keep a list of every variant and its metrics, and report all of them with the best one. Then follow `dgbit-review` before saying anything about whether the strategy works.
