"""Register a breakout strategy and backtest it on the same hourly CSV."""

from pathlib import Path

import pandas as pd

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import BaseStrategy, StrategyMetadata, strategy_registry

SAMPLE = Path(__file__).resolve().parent / "data" / "btcusdt_1h_sample.csv"


class HourlyBreakout(BaseStrategy):
    metadata = StrategyMetadata(
        name="hourly_breakout",
        description="Enter when the close exceeds the previous 12 hourly highs.",
    )

    def generate_signal(self, data: pd.DataFrame) -> float:
        if len(data) < 13:
            return 0.0
        # Exclude the current candle from the level we want it to break.
        previous_high = data["high"].iloc[-13:-1].max()
        return float(data["close"].iloc[-1] > previous_high)


def main() -> None:
    candles = pd.read_csv(SAMPLE, parse_dates=["timestamp"])
    candles["symbol"] = "BTCUSDT"

    strategy_registry.register(HourlyBreakout)
    backtester = Backtester(BacktestConfig(train_split=0.0))
    backtester.strategy = strategy_registry.create("hourly_breakout")
    result = backtester.run(candles)

    print(f"{backtester.strategy.name} on {len(candles)} hourly BTCUSDT candles")
    print(f"Closed trades: {result.metrics['total_trades']}")
    print(f"Total return: {result.metrics['total_return']:.2%}")


if __name__ == "__main__":
    main()
