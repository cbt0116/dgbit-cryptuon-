from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest

from dgbit_core.backtesting.backtester import BacktestConfig, Backtester, BacktestResult
from dgbit_core.trading.position import PositionSide
from dgbit_core.trading.strategy import BaseStrategy, TradeDirection, WaveletReversalStrategy


@pytest.fixture
def exit_backtester():
    backtester = Backtester(BacktestConfig(train_split=0.0, transaction_fee=0.0))
    strategy = Mock(spec=BaseStrategy)
    strategy.calculate_position_size.side_effect = lambda capital, signal: capital * signal
    strategy.should_enter.return_value = (True, 1.0, TradeDirection.SHORT)
    strategy.calculate_exit_prices.side_effect = WaveletReversalStrategy(
        take_profit_pct=0.1, stop_loss_pct=0.05,
    ).calculate_exit_prices
    backtester.strategy = strategy
    return backtester


def exit_candles(high=101.0, low=99.0):
    """Entry candle, exit-check candle, and an unused final candle."""
    return pd.DataFrame({
        'timestamp': pd.date_range('2024-01-01', periods=3, freq='1min'),
        'open': [100.0] * 3,
        'high': [100.0, high, 100.0],
        'low': [100.0, low, 100.0],
        'close': [100.0] * 3,
        'volume': [1.0] * 3,
    })


class TestPositionExits:
    @pytest.mark.parametrize(
        ('direction', 'high', 'low', 'exit_type', 'exit_price', 'pnl_pct'),
        [
            (TradeDirection.SHORT, 105.0, 99.0, 'stop_loss', 105.0, -5.0),
            (TradeDirection.SHORT, 101.0, 90.0, 'take_profit', 90.0, 10.0),
            (TradeDirection.SHORT, 105.0, 90.0, 'stop_loss', 105.0, -5.0),
            (TradeDirection.LONG, 101.0, 95.0, 'stop_loss', 95.0, -5.0),
            (TradeDirection.LONG, 111.0, 99.0, 'take_profit', 110.0, 10.0),
            (TradeDirection.LONG, 111.0, 95.0, 'stop_loss', 95.0, -5.0),
        ],
    )
    def test_exit_records_direction_and_pnl(
        self, exit_backtester, direction, high, low, exit_type, exit_price, pnl_pct,
    ):
        exit_backtester.strategy.should_enter.return_value = (True, 1.0, direction)

        result = exit_backtester.run(exit_candles(high, low))

        exits = [trade for trade in result.trades if trade.action == 'exit']
        assert len(exits) == 1
        assert exit_backtester.positions[0].side == PositionSide(direction.value)
        assert exits[0].exit_type == exit_type
        assert exits[0].price == pytest.approx(exit_price)
        assert exits[0].pnl_pct == pytest.approx(pnl_pct)
        assert result.metrics['final_capital'] == pytest.approx(10000 * (1 + pnl_pct / 100))

    @pytest.mark.parametrize('direction', [TradeDirection.LONG, TradeDirection.SHORT])
    def test_position_stays_open_between_exit_levels(self, exit_backtester, direction):
        exit_backtester.strategy.should_enter.return_value = (True, 1.0, direction)

        result = exit_backtester.run(exit_candles())

        assert [trade.action for trade in result.trades] == ['entry']
        assert exit_backtester.positions[0].is_open

    def test_both_entry_requires_explicit_direction(self, exit_backtester):
        exit_backtester.strategy.should_enter.return_value = (True, 1.0, TradeDirection.BOTH)

        with pytest.raises(ValueError, match='BOTH.*LONG or SHORT'):
            exit_backtester.run(exit_candles())

        assert exit_backtester.positions == []

    def test_both_without_entry_is_allowed(self, exit_backtester):
        exit_backtester.strategy.should_enter.return_value = (False, 0.0, TradeDirection.BOTH)

        assert exit_backtester.run(exit_candles()).trades == []

    def test_legacy_two_tuple_entry_remains_long(self, exit_backtester):
        exit_backtester.strategy.should_enter.return_value = (True, 1.0)

        exit_backtester.run(exit_candles())

        assert exit_backtester.positions[0].side == PositionSide.LONG


class TestBacktester:
    """Tests for Backtester class."""

    def test_backtester_creation(self, sample_backtest_config):
        """Test backtester can be created with config."""
        backtester = Backtester(config=sample_backtest_config)

        assert backtester.config.initial_capital == 10000.0
        assert backtester.config.transaction_fee == 0.001
        assert backtester.capital == 10000.0

    def test_backtester_default_config(self):
        """Test backtester uses sensible defaults."""
        backtester = Backtester()

        assert backtester.config.initial_capital == 10000.0
        assert backtester.config.transaction_fee == 0.001
        assert backtester.config.train_split == 0.7

    @pytest.mark.parametrize(
        ("equity", "expected"),
        [([100, 80, 120, 110], 0.2), ([100, 110, 120, 130], 0.0)],
        ids=["drawdown-before-later-peak", "monotonically-rising"],
    )
    def test_max_drawdown_uses_running_peak(self, sample_position, equity, expected):
        backtester = Backtester(BacktestConfig(initial_capital=equity[0]))
        sample_position.close(sample_position.entry_price, sample_position.entry_time)
        backtester.positions = [sample_position]
        backtester.equity_curve = [{'capital': capital, 'unrealized_pnl': 0.0} for capital in equity]

        assert backtester._calculate_metrics()['max_drawdown'] == pytest.approx(expected)

    def test_run_returns_result(self, sample_market_data, sample_backtest_config):
        """Test run method returns a BacktestResult."""
        backtester = Backtester(config=sample_backtest_config)

        result = backtester.run(sample_market_data)

        assert isinstance(result, BacktestResult)
        assert isinstance(result.trades, list)
        assert isinstance(result.equity_curve, list)
        assert isinstance(result.metrics, dict)

    def test_plot_results_preserves_reports_written_in_the_same_second(
        self, sample_market_data, sample_backtest_config, tmp_path, monkeypatch
    ):
        timestamp = pd.Timestamp("2026-01-01T12:00:00")
        monkeypatch.setattr(pd.Timestamp, "now", lambda: timestamp)
        backtester = Backtester(config=sample_backtest_config)
        result = backtester.run(sample_market_data)

        first = backtester.plot_results(sample_market_data, result, output_dir=str(tmp_path))
        second = backtester.plot_results(sample_market_data, result, output_dir=str(tmp_path))

        paths = {Path(path) for report in (first, second) for path in report.values()}
        assert len(paths) == 4
        assert paths == set(tmp_path.glob("*.html"))
        for report in (first, second):
            assert set(report) == {"chart", "metrics"}
            suffix = Path(report["chart"]).stem.removeprefix("backtest_results_")
            assert suffix.startswith("20260101_120000_")
            assert Path(report["metrics"]).stem == f"performance_metrics_{suffix}"

    def test_run_validates_columns(self, sample_backtest_config):
        """Test run validates required data columns."""
        backtester = Backtester(config=sample_backtest_config)

        # Missing required columns
        bad_data = __import__('pandas').DataFrame({'timestamp': [], 'close': []})

        with pytest.raises(ValueError, match="Missing required column"):
            backtester.run(bad_data)

    def test_metrics_contain_required_keys(self, sample_market_data, sample_backtest_config):
        """Test metrics contain all required keys."""
        backtester = Backtester(config=sample_backtest_config)

        result = backtester.run(sample_market_data)

        required_keys = [
            'total_trades', 'win_rate', 'avg_return', 'avg_duration',
            'final_capital', 'total_return', 'max_drawdown', 'profit_factor'
        ]

        for key in required_keys:
            assert key in result.metrics, f"Missing key: {key}"

    def test_final_capital_is_number(self, sample_market_data, sample_backtest_config):
        """Test final_capital is a valid number."""
        backtester = Backtester(config=sample_backtest_config)

        result = backtester.run(sample_market_data)

        assert isinstance(result.metrics['final_capital'], (int, float))
        assert result.metrics['final_capital'] > 0

    def test_win_rate_in_valid_range(self, sample_market_data, sample_backtest_config):
        """Test win_rate is between 0 and 1."""
        backtester = Backtester(config=sample_backtest_config)

        result = backtester.run(sample_market_data)

        assert 0.0 <= result.metrics['win_rate'] <= 1.0

    def test_equity_curve_has_timestamps(self, sample_market_data, sample_backtest_config):
        """Test equity curve contains timestamps and capital values."""
        backtester = Backtester(config=sample_backtest_config)

        result = backtester.run(sample_market_data)

        if len(result.equity_curve) > 0:
            first = result.equity_curve[0]
            assert 'timestamp' in first
            assert 'capital' in first

    def test_no_trades_possible_with_low_data(self, sample_backtest_config):
        """Test backtest with very little data."""
        import pandas as pd

        backtester = Backtester(config=sample_backtest_config)

        # Very small dataset
        small_data = pd.DataFrame({
            'timestamp': pd.date_range('2024-01-01', periods=50, freq='1min'),
            'open': [50000 + i * 10 for i in range(50)],
            'high': [50000 + i * 10 + 50 for i in range(50)],
            'low': [50000 + i * 10 - 50 for i in range(50)],
            'close': [50000 + i * 10 for i in range(50)],
            'volume': [1000] * 50,
        })

        result = backtester.run(small_data)

        # Should complete without error
        assert isinstance(result, BacktestResult)
        assert 'total_trades' in result.metrics


class TestBacktestConfig:
    """Tests for BacktestConfig."""

    def test_config_creation(self):
        """Test config can be created."""
        config = BacktestConfig(
            initial_capital=50000.0,
            transaction_fee=0.002,
            train_split=0.8,
        )

        assert config.initial_capital == 50000.0
        assert config.transaction_fee == 0.002
        assert config.train_split == 0.8

    def test_config_defaults(self):
        """Test config has sensible defaults."""
        config = BacktestConfig()

        assert config.initial_capital == 10000.0
        assert config.transaction_fee == 0.001
        assert config.train_split == 0.7
        assert config.report_dir == "reports"
