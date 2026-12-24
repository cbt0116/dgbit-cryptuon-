# Backtesting Guide

Learn how to backtest trading strategies with historical data using dgbit's backtesting engine.

## Overview

Backtesting simulates how a strategy would have performed on historical data. This helps you:

- Evaluate strategy performance before risking real capital
- Compare different strategies objectively
- Optimize strategy parameters
- Understand risk characteristics

## Basic Backtesting

### Step 1: Fetch Historical Data

```python
from dgbit_core.data.data_fetcher import BybitDataFetcher

fetcher = BybitDataFetcher(api_key="", api_secret="", testnet=True)
data = fetcher.get_kline_data(
    symbol="BTCUSDT",
    interval="15",    # 15-minute candles
    limit=1000,       # Bybit caps `limit` at 1000 per request
)

print(f"Data range: {data['timestamp'].min()} to {data['timestamp'].max()}")
```

### Step 2: Configure the Backtest

```python
from dgbit_core.backtesting import BacktestConfig

config = BacktestConfig(
    initial_capital=10000.0,    # Starting capital in USDT
    transaction_fee=0.001,      # 0.1% trading fee
    train_split=0.7,            # Use 70% for training, 30% for testing
    report_dir="reports",       # Where to save reports
)
```

### Step 3: Select a Strategy

```python
from dgbit_core.trading.strategy import WaveletReversalStrategy

strategy = WaveletReversalStrategy(
    min_signal_threshold=0.75,
    take_profit_pct=0.02,
    stop_loss_pct=0.01,
)
```

### Step 4: Run the Backtest

```python
from dgbit_core.backtesting import Backtester

backtester = Backtester(config=config, strategy=strategy)
result = backtester.run(data)
```

### Step 5: Analyze Results

```python
# Performance metrics
print(f"Total Trades: {result.metrics['total_trades']}")
print(f"Win Rate: {result.metrics['win_rate']:.2%}")
print(f"Total Return: {result.metrics['total_return']:.2%}")
print(f"Max Drawdown: {result.metrics['max_drawdown']:.2%}")
print(f"Profit Factor: {result.metrics['profit_factor']:.2f}")
print(f"Avg Trade Duration: {result.metrics['avg_duration']:.1f} minutes")

# Trade details
for trade in result.trades[:5]:
    print(f"{trade.timestamp}: {trade.action} @ {trade.price:.2f}")
```

## Entry directions and exit fills

For the three-value `should_enter` result, each entry signal must choose
`TradeDirection.LONG` or `TradeDirection.SHORT`. If your strategy supports both
directions, override `should_enter` to select a side for each entry. Returning
`TradeDirection.BOTH` raises `ValueError` when `should_enter=True` and is allowed
when `should_enter=False`. Legacy two-value results open longs.

Pass a single instrument's candles in strictly increasing timestamp order.
The engine checks existing exits before considering an entry at the signal
candle's close. A new position can first exit on the following candle.
Longs stop on the low and take profit on the high. Shorts stop on the high
and take profit on the low.

When a candle touches both levels, the stop wins by default. To resolve the
order with finer data, pass `bt.run(candles, intrabar=finer)`. The finer frame
needs `timestamp`, `low` and `high` in time order, with the same timezone
convention as the main frame. Use candle opening times for both. The engine
checks evenly spaced sub-bars from the parent open up to the next open. It
uses the previous interval for the last candle. Only matching high and low
extremes and a strictly earlier target hit override the stop. Missing coverage
or another tie leaves the conservative choice in effect.

### Size and costs

`strategy.calculate_position_size(capital, signal_confidence)` returns a budget
in quote currency. By default this is capital times `position_size_pct` times
signal confidence. A zero budget skips the entry. Budgets must be finite and
within available capital. Trades report base units, calculated by dividing
the budget by the entry fill price.

| Fill | Price | Fee rate |
| --- | --- | --- |
| Entry | Signal close with adverse slippage | `taker_fee` |
| Stop | Stop level with adverse slippage | `taker_fee` |
| Target | Limit level | `maker_fee` |

All rates are fractions. Each unspecified fee defaults to `transaction_fee`.
Each fill debits its own price times quantity times rate. Set `slippage` in
`BacktestConfig` to increase market buys and decrease market sells by that
fraction. It defaults to zero. Targets and stops are based on the entry fill.
The engine does not model gap prices, funding, leverage or partial fills.

## Compare a replay with backtesting.py

Run the reference tests from the repository root after installing the development
dependencies. The replay runs offline and uses no exchange credentials.

```sh
pip install -e ".[dev]"
pytest dgbit-api/tests/test_backtest_reference.py -v -rx
```

The fixture `dgbit-api/tests/data/btcusdt_1h.csv` contains 2,184 hourly BTCUSDT
spot candles from the [Binance public archive](https://data.binance.vision/?prefix=data/spot/monthly/klines/BTCUSDT/1h/).
It keeps the opening time in UTC and the OHLCV fields from the January, February
and March 2024 files. Both engines use the whole series without a training split.

When flat, each engine goes long when the 8-hour simple moving average of closes
crosses strictly above the 24-hour average and short when it crosses below.
The target is 2% from entry and the stop is 1%. The main replay reserves the
last 48 hours for exits so both accounts finish flat.

| Assumption | How the test compares the engines |
| --- | --- |
| Entry | dgbit fills at the signal close. [backtesting.py](https://kernc.github.io/backtesting.py/doc/backtesting/backtesting.html) normally fills at the next open. The test sets `trade_on_close=True`. |
| Exit | Both check the next candle onward and give the stop priority if both levels are hit. A gap can fill at the open in backtesting.py. dgbit always fills at the level. |
| Costs | Fees and slippage are zero in this replay so differences in fee models cannot change the comparison. |
| Size | dgbit compounds the full balance. The reference uses `FractionalBacktest` with one-satoshi increments. |

Trade counts, directions and timestamps must match exactly. Absolute tolerances
are `1e-7` USDT for fill prices and `1e-8` for return and drawdown as fractions.
The March replay catches the use of a future peak to measure an earlier
drawdown. A separate replay allows entries through March 31 and finishes with
an open position that the reference values at the final close.

With [issue #32](https://github.com/cryptuon/dgbit/issues/32) implemented,
the tests compare equity at every close, drawdown and the return including the
open position. On earlier versions, the drawdown check samples reference
equity at the start and after each exit to match realised capital. Only those
versions expect the marked drawdown and open-position return checks to fail.
An unexpected pass fails the suite.

## Understanding Metrics

### Sharpe confidence

The **probabilistic Sharpe ratio** estimates confidence that the per-candle
Sharpe exceeds zero, accounting for sample length, skewness, and kurtosis.
The **deflated Sharpe ratio** uses a higher hurdle when several configurations
were tried. It estimates the maximum Sharpe expected by chance from the trial
count and the variance of per-candle Sharpe ratios across those trials.

Both values are between zero and one. With one trial (the default), they
coincide. For more than one trial, supply the observed variance across the
configurations you tried on the same candle cadence. Use
`--n-trials` and `--sr-variance` on `dgbit backtest run`, or `n_trials` and
`sr_variance` in the Python backtest configuration or MCP tool. Reports and
JSON include both metrics alongside the raw Sharpe. The confidence metrics
use population moments to match [sigc's reference](https://github.com/esploro-group/sigc/blob/main/crates/sig_runtime/src/rigor.rs).

The model approximates independent observations and independent trials.
Autocorrelated candle returns and correlated parameter searches can make the
scores misleading. They do not estimate future returns.

### Win Rate
Fraction of closed trades with positive profit after both fees.

$$\text{Win Rate} = \frac{\text{Winning Trades}}{\text{Total Trades}}$$

**Good values:** > 50% for trend following, > 55% for mean reversion

### Total Return
Fractional change from initial capital to final marked equity. Every test
candle contributes one equity point after fills. Open positions are valued
at the close without a hypothetical exit fee. The final candle is evaluated.
Inspect `result.open_position`, `open_positions` and `unrealized_pnl` to
distinguish an outstanding position from a closed trade.

$$\text{Total Return} = \frac{\text{Final Capital} - \text{Initial Capital}}{\text{Initial Capital}}$$

### Maximum Drawdown
Largest decline from a preceding peak in marked equity, starting at initial capital.

$$\text{Max Drawdown} = \max\left(\frac{\text{Peak} - \text{Trough}}{\text{Peak}}\right)$$

**Good values:** < 20% for conservative, < 40% for aggressive strategies

### Profit Factor
Sum of profitable closed trades' net PnL divided by the absolute sum of
losing trades' net PnL, in quote currency. A positive numerator with no
losses gives infinity, represented as `null` by the CLI and API.

$$\text{Profit Factor} = \frac{\text{Total Profits}}{\text{Total Losses}}$$

**Good values:** > 1.5 (profitable), > 2.0 (excellent)

### Risk, duration and exposure

- `sharpe_ratio` and `sortino_ratio` use per-candle equity returns and a zero
  hurdle, without annualisation. Sharpe divides the mean by sample standard
  deviation. Sortino divides it by the root mean square of negative returns
  with nonnegative returns set to zero. A zero denominator gives zero.
- `exposure` is the fraction of test candles entered with a position already
  open. An exit candle counts and an initial entry at the close does not.
- `avg_duration`, `avg_long_duration` and `avg_short_duration` are minutes per
  closed trade. `avg_return` averages net returns on entry value.
  `total_fees` includes the entry fee of any outstanding position.

## Simulated execution replay

Run `pytest dgbit-api/tests/test_execution_parity.py -v` from the repository root.
The test feeds the same synthetic hourly candles to two instances of a breakout
strategy. A close above the preceding high opens a long and a close below the
preceding low opens a short. The target is 2% from entry and the stop is 1%.
The fixture covers both directions, a holding period and a candle that touches
both levels.

One path runs `Backtester`. The other evaluates the strategy one candle at a
time and passes market orders to `SimulatedAdapter`. The replay supplies the
signal close or the first eligible exit level, checking stops before targets.
It labels the adapter's fills with candle times because the adapter records
wall time. It checks the sequence, sides and candle times exactly and compares
prices within an absolute tolerance of `1e-10` USDT with zero slippage.

The adapter debits a fee of 0.001 times each fill's value. The test measures
that debit from the simulated cash balance on one unit per fill. A flat
round-trip fee and two fees on the actual fill values can differ by
`0.001 * abs(exit / entry - 1)` as a fraction of entry value. The comparison
allows that difference plus `1e-10` for rounding.

Opposite fills affect cash but the adapter tracks buy and sell positions
separately. The replay does not verify position netting, live exchange orders,
network timing, liquidity or partial fills.

## Advanced Backtesting

### Parameter Optimization

Test different parameter combinations:

```python
from dgbit_core.backtesting import Backtester, BacktestConfig
from dgbit_core.trading.strategy import WaveletReversalStrategy

results = []

# Grid search over parameters
for threshold in [0.6, 0.7, 0.8, 0.9]:
    for tp in [0.015, 0.02, 0.025, 0.03]:
        for sl in [0.005, 0.01, 0.015]:
            strategy = WaveletReversalStrategy(
                min_signal_threshold=threshold,
                take_profit_pct=tp,
                stop_loss_pct=sl,
            )
            
            backtester = Backtester(config=config)
            backtester.strategy = strategy
            result = backtester.run(data)
            
            results.append({
                'threshold': threshold,
                'take_profit': tp,
                'stop_loss': sl,
                'return': result.metrics['total_return'],
                'win_rate': result.metrics['win_rate'],
                'max_drawdown': result.metrics['max_drawdown'],
            })

# Find best parameters
import pandas as pd
df = pd.DataFrame(results)
best = df.loc[df['return'].idxmax()]
print(f"Best parameters: {best}")
```

### Walk-Forward Analysis

Set `walk_forward_splits` to divide the test slice into consecutive folds.
The first training window contains the initial `train_split` fraction. Before
each fold, the engine calls `train` on all earlier rows. Capital, open positions
and signal history carry across folds. Each test candle contributes exactly
once to the combined result. The default of one fold keeps a single split.

```python
bt = Backtester(BacktestConfig(train_split=0.6, walk_forward_splits=4, lookback_window=120))
bt.strategy = WaveletReversalStrategy()
result = bt.run(data)
```

By default, signals see the test history through the current close. A positive
`lookback_window` limits this history to the most recent rows. Choose a window
that covers the strategy's indicators. A shorter history can change signals.
From the repository root, run
`python dgbit-api/tests/benchmark_backtester.py --candles 5000 --window 60`
to measure candles per second on synthetic data. Use `--window 0` to compare
with unlimited history.

### Multi-Asset Backtesting

Test across multiple trading pairs:

```python
symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]
portfolio_results = {}

for symbol in symbols:
    data = fetcher.get_kline_data(symbol, interval="15", limit=1000)
    
    backtester = Backtester(config=config)
    backtester.strategy = WaveletReversalStrategy()
    result = backtester.run(data)
    
    portfolio_results[symbol] = result.metrics

# Compare performance
for symbol, metrics in portfolio_results.items():
    print(f"{symbol}: Return={metrics['total_return']:.2%}, "
          f"Win Rate={metrics['win_rate']:.2%}")
```

## Backtest Reports

`Backtester.run(...)` does **not** write any files. To render the interactive Plotly HTML reports, call `plot_results` after the run:

```python
result = backtester.run(data)
files = backtester.plot_results(data, result)
print(f"Chart:   {files['chart']}")
print(f"Metrics: {files['metrics']}")
```

`plot_results()` writes two HTML files to `config.report_dir` (default `reports`).
The filenames share a timestamp and a unique suffix so you can pair the files from each call.

- A candlestick chart with entry/exit markers and an account balance subplot.
- A standalone Plotly table of `Win Rate`, `Avg Return`, `Total Return`, `Max Drawdown`, `Total Trades`, and `Profit Factor`.

## Via the API

Schedule backtests through the REST API:

```python
import httpx
import time

# Schedule backtest
response = httpx.post(
    "http://localhost:8000/api/backtests",
    json={
        "symbol": "BTCUSDT",
        "interval": "15",
        "limit": 1000,
        "initial_capital": 10000.0,
        "transaction_fee": 0.001,
    }
)
job = response.json()
job_id = job['job_id']

# Poll for completion
while True:
    status = httpx.get(f"http://localhost:8000/api/jobs/{job_id}").json()
    if status['status'] in ['completed', 'failed']:
        break
    time.sleep(1)

# Get results
if status['status'] == 'completed':
    print(f"Results: {status['result']}")
```

## Best Practices

### Avoid Overfitting

- Use out-of-sample testing (train/test split)
- Perform walk-forward analysis
- Don't optimize too many parameters
- Test on multiple market conditions

### Account for Realistic Costs

- Include transaction fees
- Account for slippage (especially for larger orders)
- Consider funding rates for perpetuals

### Validate Data Quality

```python
# Check for missing data
print(f"Missing values: {data.isnull().sum().sum()}")

# Check for gaps
data['time_diff'] = data['timestamp'].diff()
gaps = data[data['time_diff'] > pd.Timedelta(minutes=20)]
print(f"Data gaps: {len(gaps)}")
```

### Document Your Tests

Keep records of:

- Strategy parameters tested
- Data ranges used
- Performance metrics
- Observations and insights

## Replay entry proposals in shadowdesk

`dgbit backtest export-shadowdesk` reads local Bybit candles and writes JSONL
that [shadowdesk](https://github.com/esploro-group/shadowdesk)'s recorded agent
can replay. Provide the quantity in base units and choose a warmup long enough
for your strategy's indicators.

```sh
dgbit backtest export-shadowdesk --pair BTC/USDT --interval 1h --strategy ma_crossover --warmup 20 --quantity 0.01 --output proposals.jsonl
```

The exporter evaluates the strategy using closed candles and timestamps each
entry proposal at the next candle's open. It records strategy parameters and
signal strength. Shadowdesk independently applies its mandate and logs accept
or reject reasons. The export contains entry proposals and does not model
positions, enforce risk limits, or include backtester exits.

With shadowdesk installed separately, run
`python examples/05_shadowdesk_proposals.py` for an offline simulation on
synthetic candles. It writes the proposals, runs the real gate against a sample
mandate and prints accepted and rejected decisions. The example uses no
exchange credentials or connections.

## Next Steps

- [Custom Strategies](custom-strategies.md) - Build your own strategies
- [Live Trading](live-trading.md) - Move from backtest to live
- [Strategy Reference](../reference/strategies-ref.md) - All strategy parameters
