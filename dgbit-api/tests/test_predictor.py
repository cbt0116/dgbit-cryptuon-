import numpy as np
import pandas as pd
import pytest


class TestPricePredictor:
    """Tests for PricePredictor class."""

    def test_predictor_creation(self):
        """Test predictor can be created."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()

        assert predictor.wavelet == 'db1'
        assert predictor.level == 3
        assert predictor.window_size == 60

    def test_predict_returns_zero_for_short_data(self):
        """Test predict returns 0 for insufficient data."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()

        # Data shorter than window_size
        short_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=30, freq='1min'),
            'close': np.random.randn(30) * 100 + 50000,
        })

        result = predictor.predict(short_data)

        assert result == 0.0

    def test_predict_returns_value_for_sufficient_data(self, sample_market_data):
        """Test predict returns a value for sufficient data."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()
        result = predictor.predict(sample_market_data)

        assert 0.0 <= result <= 1.0

    def test_default_strategy_can_enter_on_first_complete_window(self):
        from dgbit_core.models.predictor import PricePredictor
        from dgbit_core.trading.strategy import TradeDirection, WaveletReversalStrategy

        # A downward trend with a strong alternating (finest-band) component.
        close = 200 - np.arange(60) + np.tile([5.0, -5.0], 30)
        candles = pd.DataFrame({
            "timestamp": pd.date_range("2024-01-01", periods=60, freq="min", tz="UTC"),
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 1.0,
        })
        strategy = WaveletReversalStrategy()
        assert strategy.generate_signal(candles.iloc[:-1]) == 0.0
        enter, score, direction = strategy.should_enter(candles)
        assert enter and direction == TradeDirection.LONG
        assert 0.75 < score < 1.0

        history = pd.DataFrame({"close": np.r_[np.full(540, 1000.0), close]})
        assert PricePredictor().predict(history) == pytest.approx(score)

    def test_only_dominant_finest_detail_during_a_decline_triggers(self):
        from dgbit_core.models.predictor import PricePredictor

        detect = PricePredictor().detect_trend_change
        falling = np.arange(5.0, 0.0, -1)
        band = np.ones(5)
        details = [band, band, 3 * band]  # cD3, cD2, cD1
        assert detect(falling, details) == pytest.approx(0.9)
        assert detect(falling, details[::-1]) == 0.0
        assert detect(falling, [band, band, 2 * band]) == 0.0
        assert detect(falling[::-1], details) == 0.0
        assert detect(falling[:-1], details) == 0.0
        assert detect(falling, []) == 0.0
        assert detect(falling, [band, band, band[:-1]]) == 0.0
        assert detect(falling, [np.zeros(5)] * 3) == 0.0

    def test_roundoff_in_a_flat_trend_does_not_trigger(self):
        from dgbit_core.models.predictor import PricePredictor

        # The first and last coefficients are equal to floating-point precision.
        trend = np.array([1.0, 1.2, 0.8, 1.0, np.nextafter(1.0, 0.0)])
        details = [np.zeros(5), np.zeros(5), np.ones(5)]
        assert PricePredictor().detect_trend_change(trend, details) == 0.0

    @pytest.mark.parametrize("last_close", [100.0, np.nan, np.inf])
    def test_flat_or_nonfinite_window_is_quiet(self, last_close):
        from dgbit_core.models.predictor import PricePredictor

        data = pd.DataFrame({"close": [100.0] * 59 + [last_close]})
        with np.errstate(divide="raise", invalid="raise"):
            assert PricePredictor().predict(data) == 0.0

    def test_decompose_signal(self):
        """Test wavelet decomposition."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()

        # Create simple test signal
        test_signal = np.sin(np.linspace(0, 10, 100))

        approximation, details = predictor.decompose_signal(test_signal)

        assert isinstance(approximation, np.ndarray)
        assert isinstance(details, list)
        assert len(details) == predictor.level

    def test_train_does_nothing(self, sample_market_data):
        """Test train method exists but does nothing for wavelet-based predictor."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()

        # Should not raise
        predictor.train(sample_market_data)

    def test_detect_trend_change_with_insufficient_data(self):
        """Test trend change detection with insufficient data."""
        from dgbit_core.models.predictor import PricePredictor

        predictor = PricePredictor()

        # Very short arrays
        short_approx = np.array([1, 2, 3])
        short_details = [np.array([1, 2])]

        result = predictor.detect_trend_change(short_approx, short_details)

        assert result == 0.0
