"""Run a moving-average backtest and write two standalone Plotly reports."""

from pathlib import Path

import pandas as pd

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import MACrossoverStrategy

SAMPLE = Path(__file__).resolve().parent / "data" / "btcusdt_1h_sample.csv"


def main() -> None:
    candles = pd.read_csv(SAMPLE, parse_dates=["timestamp"])
    candles["symbol"] = "BTCUSDT"

    # This strategy needs no training, so use the full sample for simulation.
    backtester = Backtester(BacktestConfig(train_split=0.0))
    backtester.strategy = MACrossoverStrategy(fast_period=10, slow_period=20, ma_type="ema")
    result = backtester.run(candles)

    print(f"{backtester.strategy.name} on {len(candles)} hourly BTCUSDT candles")
    print(f"Closed trades: {result.metrics['total_trades']}")
    print(f"Total return: {result.metrics['total_return']:.2%}")
    print(f"Max drawdown: {result.metrics['max_drawdown']:.2%}")
    for name, path in backtester.plot_results(candles, result, output_dir="reports").items():
        print(f"{name}: {path}")


if __name__ == "__main__":
    main()
