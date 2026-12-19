"""Run with python tests/benchmark_backtester.py from dgbit-api. No timing gate."""

import argparse
from time import perf_counter

import numpy as np
import pandas as pd

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import MACrossoverStrategy


def benchmark(count: int, window: int | None) -> None:
    close = 100 + np.sin(np.arange(count) / 10)
    candles = pd.DataFrame(
        {
            "timestamp": pd.date_range("2025-01-01", periods=count, freq="min", tz="UTC"),
            "open": close,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 1,
        }
    )
    engine = Backtester(BacktestConfig(train_split=0, lookback_window=window))
    engine.strategy = MACrossoverStrategy()
    start = perf_counter()
    result = engine.run(candles)
    seconds = perf_counter() - start
    print(
        f"{len(result.equity_curve)} candles, window={window}, "
        f"{result.metrics['total_trades']} trades, {count / seconds:.1f} candles/second"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candles", type=int, default=5000)
    parser.add_argument("--window", type=int, default=60, help="Use 0 for unlimited history")
    args = parser.parse_args()
    benchmark(args.candles, args.window or None)
