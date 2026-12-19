"""Tests for strategy registry and factory patterns."""

import pytest

from dgbit_core.backtesting.backtester import BacktestConfig, Backtester
from dgbit_core.trading.examples import (
    BollingerBandStrategy,
    MACrossoverStrategy,
    RSIStrategy,
)
from dgbit_core.trading.position import PositionSide
from dgbit_core.trading.strategy import (
    BaseStrategy,
    SignalType,
    StrategyMetadata,
    TradeDirection,
    WaveletReversalStrategy,
    create_strategy,
    list_available_strategies,
    strategy_registry,
)


class TestStrategyRegistry:
    """Tests for StrategyRegistry."""

    def test_list_strategies(self):
        """Test listing available strategies."""
        strategies = list_available_strategies()

        assert isinstance(strategies, dict)
        assert len(strategies) >= 4  # wavelet, ma_crossover, rsi, bollinger

        # Check metadata structure
        for name, meta in strategies.items():
            assert isinstance(meta, StrategyMetadata)
            assert meta.name == name
            assert meta.description

    def test_create_wavelet_strategy(self):
        """Test creating wavelet reversal strategy."""
        strategy = create_strategy(
            "wavelet_reversal",
            min_signal_threshold=0.8,
            take_profit_pct=0.003,
        )

        assert strategy.name == "wavelet_reversal"
        assert strategy.min_signal_threshold == 0.8
        assert strategy.take_profit_pct == 0.003

    def test_create_ma_strategy(self):
        """Test creating MA crossover strategy."""
        strategy = create_strategy(
            "ma_crossover",
            fast_period=5,
            slow_period=15,
            ma_type="ema",
        )

        assert strategy.name == "ma_crossover"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 15
        assert strategy.ma_type == "ema"

    def test_create_rsi_strategy(self):
        """Test creating RSI strategy."""
        strategy = create_strategy(
            "rsi",
            period=7,
            oversold=25.0,
            overbought=75.0,
        )

        assert strategy.name == "rsi"
        assert strategy.period == 7
        assert strategy.oversold == 25.0
        assert strategy.overbought == 75.0

    def test_create_bollinger_strategy(self):
        """Test creating Bollinger Bands strategy."""
        strategy = create_strategy(
            "bollinger_bands",
            period=30,
            std_dev=2.5,
        )

        assert strategy.name == "bollinger_bands"
        assert strategy.period == 30
        assert strategy.std_dev == 2.5

    def test_create_unknown_strategy_raises(self):
        """Test that creating unknown strategy raises ValueError."""
        with pytest.raises(ValueError) as exc_info:
            create_strategy("unknown_strategy")

        assert "not found" in str(exc_info.value).lower()
        assert "unknown_strategy" in str(exc_info.value)

    def test_get_params_schema(self):
        """Test getting parameters schema for a strategy."""
        schema = strategy_registry.get_params_schema("ma_crossover")

        assert "fast_period" in schema
        assert "slow_period" in schema
        assert schema["fast_period"]["type"] == "int"

    def test_get_unknown_params_schema_raises(self):
        """Test that getting schema for unknown strategy raises ValueError."""
        with pytest.raises(ValueError):
            strategy_registry.get_params_schema("nonexistent")


class TestStrategyMetadata:
    """Tests for StrategyMetadata."""

    def test_wavelet_metadata(self):
        """Test wavelet strategy metadata."""
        meta = WaveletReversalStrategy.metadata

        assert meta.name == "wavelet_reversal"
        assert meta.signal_type == SignalType.REVERSAL
        assert meta.default_direction == TradeDirection.LONG
        assert "min_signal_threshold" in meta.parameters

    def test_ma_metadata(self):
        """Test MA crossover strategy metadata."""
        meta = MACrossoverStrategy.metadata

        assert meta.name == "ma_crossover"
        assert meta.signal_type == SignalType.MOMENTUM
        assert meta.default_direction == TradeDirection.LONG
        assert "fast_period" in meta.parameters

    def test_rsi_metadata(self):
        """Test RSI strategy metadata."""
        meta = RSIStrategy.metadata

        assert meta.name == "rsi"
        assert meta.signal_type == SignalType.MEAN_REVERSION
        assert meta.default_direction == TradeDirection.LONG


class TestStrategyInterface:
    """Tests for strategy interface compliance."""

    def test_all_strategies_have_validate_method(self, sample_market_data):
        """Test all strategies can validate market data."""
        strategies = [
            create_strategy("wavelet_reversal"),
            create_strategy("ma_crossover"),
            create_strategy("rsi"),
            create_strategy("bollinger_bands"),
        ]

        for strategy in strategies:
            # Should not raise
            result = strategy.validate_market_data(sample_market_data)
            assert result is True

    def test_all_strategies_have_get_config(self):
        """Test all strategies return config."""
        strategies = [
            create_strategy("wavelet_reversal"),
            create_strategy("ma_crossover"),
            create_strategy("rsi"),
            create_strategy("bollinger_bands"),
        ]

        for strategy in strategies:
            config = strategy.get_config()
            assert isinstance(config, dict)
            assert "name" in config
            assert config["name"] == strategy.name

    def test_all_strategies_have_should_enter(self, sample_market_data):
        """Test all strategies implement should_enter."""
        strategies = [
            create_strategy("wavelet_reversal"),
            create_strategy("ma_crossover"),
            create_strategy("rsi"),
            create_strategy("bollinger_bands"),
        ]

        for strategy in strategies:
            result = strategy.should_enter(sample_market_data)
            # Handle both old (2-tuple) and new (3-tuple) interface
            if len(result) == 2:
                should_enter, signal = result
                direction = TradeDirection.LONG
            else:
                should_enter, signal, direction = result
            # Use bool() to convert numpy bool to Python bool
            should_enter_bool = bool(should_enter)
            assert isinstance(should_enter_bool, bool)
            assert isinstance(signal, (int, float))
            assert 0.0 <= signal <= 1.0
            assert direction in [TradeDirection.LONG, TradeDirection.SHORT, TradeDirection.BOTH]


class TestCustomStrategy:
    """Example of how to create and register a custom strategy."""

    def test_custom_strategy_registration(self):
        """Test creating and registering a custom strategy."""

        class CustomMomentumStrategy(BaseStrategy):
            metadata = StrategyMetadata(
                name="custom_momentum",
                description="A custom momentum strategy",
                author="Test",
                version="0.1.0",
                signal_type=SignalType.MOMENTUM,
            )

            def __init__(self, momentum_period: int = 5, **kwargs):
                super().__init__(**kwargs)
                self.momentum_period = momentum_period

            def generate_signal(self, data):
                self.validate_market_data(data)
                close = data['close']
                momentum = close.pct_change(periods=self.momentum_period)
                return float(momentum.iloc[-1] + 1) / 2  # Normalize to 0-1

        # Register the strategy
        strategy_registry.register(CustomMomentumStrategy)

        try:
            # Create an instance
            strategy = create_strategy(
                "custom_momentum",
                momentum_period=10,
                min_signal_threshold=0.6,
            )

            assert strategy.name == "custom_momentum"
            assert strategy.momentum_period == 10
        finally:
            # Clean up: remove the custom strategy
            strategy_registry._registry.pop("custom_momentum", None)
            strategy_registry._metadata.pop("custom_momentum", None)


def _closes_frame(closes):
    """OHLCV frame whose close column is ``closes``."""
    import pandas as pd

    n = len(closes)
    return pd.DataFrame({
        "timestamp": pd.date_range("2024-01-01", periods=n, freq="min"),
        "open": closes,
        "high": [c + 0.5 for c in closes],
        "low": [c - 0.5 for c in closes],
        "close": closes,
        "volume": [1000.0] * n,
    })


def _choppy(n):
    """n closes alternating between 100 and 101."""
    return [100.0 + (i % 2) for i in range(n)]


class TestSignalDirection:
    """Mean-reversion strategies buy oversold markets, not overbought ones (#23)."""

    def test_rsi_enters_long_when_oversold(self):
        closes = _choppy(15) + [100.0 - i for i in range(1, 16)]
        should_enter, signal, direction = RSIStrategy().should_enter(_closes_frame(closes))
        assert bool(should_enter) is True
        assert signal == 1.0
        assert direction == TradeDirection.LONG

    def test_rsi_does_not_enter_when_overbought(self):
        closes = _choppy(15) + [101.0 + i for i in range(1, 16)]
        should_enter, signal, _ = RSIStrategy().should_enter(_closes_frame(closes))
        assert bool(should_enter) is False
        assert signal == 0.0

    def test_bollinger_enters_at_lower_band(self):
        closes = _choppy(30) + [95.0]
        strategy = BollingerBandStrategy()
        should_enter, signal, direction = strategy.should_enter(_closes_frame(closes))
        assert bool(should_enter) is True
        assert signal == 1.0
        assert direction == TradeDirection.LONG

    def test_bollinger_backtest_opens_long_at_lower_band(self):
        candles = _closes_frame([100.0] * 20 + [95.0, 100.0, 100.0])
        backtester = Backtester(BacktestConfig(train_split=0.0))
        backtester.strategy = BollingerBandStrategy()

        result = backtester.run(candles)

        assert [trade.action for trade in result.trades] == ["entry", "exit"]
        assert backtester.positions[0].side == PositionSide.LONG
        assert result.trades[0].price == 95.0
        assert result.trades[1].exit_type == "take_profit"

    def test_bollinger_does_not_enter_at_upper_band(self):
        closes = _choppy(30) + [106.0]
        should_enter, signal, _ = BollingerBandStrategy().should_enter(_closes_frame(closes))
        assert bool(should_enter) is False
        assert signal == 0.0
