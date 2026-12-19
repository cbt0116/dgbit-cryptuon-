# Built-in Strategies Reference

Reference for the four strategies that register themselves with `strategy_registry` on import.

`WaveletReversalStrategy` is defined in `dgbit_core.trading.strategy`. The other three live in `dgbit_core.trading.examples` and are re-exported by `dgbit_core.trading`. Registration happens at module import time, so a single `import dgbit_core.trading` is enough to populate the registry with all four entries.

## Wavelet Reversal Strategy

- Registry name: `wavelet_reversal`
- Class: `WaveletReversalStrategy`
- `metadata.signal_type`: `SignalType.REVERSAL`
- `metadata.default_direction`: `TradeDirection.LONG`

### Constructor

```python
WaveletReversalStrategy(
    min_signal_threshold: float = 0.75,
    take_profit_pct: float = 0.002,
    stop_loss_pct: float = 0.005,
    **kwargs,
)
```

### Signal logic

`generate_signal(data)` calls `PricePredictor().predict(data)`. The first
eligible candle is the 60th, regardless of the candle interval. Only the
latest 60 closes count. Flat windows and windows with non-finite closes
score zero.

1. Normalise the closes and decompose them with the `db1` (Haar) wavelet
   at level 3. This gives eight approximation coefficients.
2. Compare the first and last of the five most recent approximation
   coefficients. The last must be lower by more than `1e-12` on the
   normalised scale so rounding alone cannot trigger an entry.
3. For each detail band, take the mean absolute value of its last five
   coefficients. PyWavelets returns the bands from coarsest to finest
   (`cD3`, `cD2`, `cD1`). The finest band (`cD1`) must account for more
   than half the sum of those three means. Otherwise the score is zero.
4. Multiply that share by 1.5 and cap the score at 1. The default strategy
   signals a long entry when the score exceeds 0.75.

Before [#71](https://github.com/cryptuon/dgbit/issues/71), the predictor
required ten approximation coefficients, so the default signal was always
zero. Earlier versions also used the coarsest detail band. Record the
revision when comparing backtests across this change.

`train()` is a no-op.

## MA Crossover Strategy

- Registry name: `ma_crossover`
- Class: `MACrossoverStrategy`
- `metadata.signal_type`: `SignalType.MOMENTUM`

### Constructor

```python
MACrossoverStrategy(
    fast_period: int = 10,
    slow_period: int = 20,
    ma_type: str = "sma",   # "sma", "ema", or "wma"
    **kwargs,
)
```

`metadata.parameters` declares ranges `fast_period: [2, 100]` and `slow_period: [5, 200]`.

### Signal logic

1. Compute fast and slow moving averages using `ma_type`.
2. Normalise the relative gap: `diff = (fast - slow) / slow`.
3. Map to `[0, 1]` with `signal = clamp(0.5 + diff * 10, 0.0, 1.0)`.

`train()` is a no-op.

## RSI Strategy

- Registry name: `rsi`
- Class: `RSIStrategy`
- `metadata.signal_type`: `SignalType.MEAN_REVERSION`

### Constructor

```python
RSIStrategy(
    period: int = 14,
    oversold: float = 30.0,
    overbought: float = 70.0,
    **kwargs,
)
```

### Signal logic

1. Compute RSI over `period` bars.
2. If `rsi <= oversold` return `1.0`; if `rsi >= overbought` return `0.0`; otherwise linearly interpolate between them (`(overbought - rsi) / (overbought - oversold)`).

So higher values mean "oversold / buy candidate", the same convention as the other built-in strategies: a higher signal is a stronger case to enter in `default_direction` (`LONG`).

## Bollinger Bands Strategy

- Registry name: `bollinger_bands`
- Class: `BollingerBandStrategy`
- `metadata.signal_type`: `SignalType.BREAKOUT`
- `metadata.default_direction`: `TradeDirection.LONG`

### Constructor

```python
BollingerBandStrategy(
    period: int = 20,
    std_dev: float = 2.0,
    **kwargs,
)
```

The keyword is `std_dev`, not `num_std`. There is **no** `mode` parameter; the strategy reports the close's relative position within the bands.

### Signal logic

1. Compute the `period`-SMA (middle band) and rolling standard deviation.
2. Upper band = middle + `std_dev * std`, lower band = middle - `std_dev * std`.
3. Position = clamp(`(close - lower) / (upper - lower)`, 0.0, 1.0); signal = `1.0 - position`, so the lower band (oversold) gives `1.0` and the upper band gives `0.0`. Equal upper/lower bands return `0.5`.

The strategy opens a long position when the signal exceeds `min_signal_threshold`.

## Registry helpers

```python
from dgbit_core.trading.strategy import (
    strategy_registry,
    create_strategy,
    list_available_strategies,
)

# All four built-ins after `import dgbit_core.trading`
names = list(list_available_strategies().keys())

strategy = create_strategy("ma_crossover", fast_period=8, slow_period=21)
schema = strategy_registry.get_params_schema("rsi")
```

`strategy_registry.register(cls)` raises `ValueError` if the metadata name is already taken.

## Combining strategies

There is no built-in composite strategy. Compose manually by calling `generate_signal` on each instance and combining the results. All built-in strategies use the same convention: a higher signal is a stronger case to enter in the strategy's `default_direction`.
