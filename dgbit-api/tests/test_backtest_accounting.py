"""Independent cash-flow and time-order checks for the backtester."""

import json
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import BaseStrategy, TradeDirection

DATA = Path(__file__).parent / "data"


class Scheduled(BaseStrategy):
    """Enter a long at the first close and a short at the fourth close."""

    def generate_signal(self, data):
        return float(len(data) in (1, 4))

    def should_enter(self, data):
        side = TradeDirection.LONG if len(data) == 1 else TradeDirection.SHORT
        return self.generate_signal(data) > 0, 1.0, side


@pytest.fixture
def candles():
    return pd.read_csv(DATA / "backtest_golden.csv", parse_dates=["timestamp"])


def engine(**kwargs):
    bt = Backtester(BacktestConfig(initial_capital=1000, train_split=0, **kwargs))
    bt.strategy = Scheduled(position_size_pct=0.5, take_profit_pct=0.10, stop_loss_pct=0.05)
    return bt


def test_golden_replay(candles):
    # The first 500 USDT buys 5 units. Its 50 gross profit costs 0.50 + 0.275.
    # The short uses half of the resulting 1049.225 and stops on the final bar.
    expected = json.loads((DATA / "backtest_golden.json").read_text())
    actual = engine(maker_fee=0.0005, taker_fee=0.001).run(candles)
    assert actual.open_position is None
    assert [t.timestamp for t in actual.trades] == list(candles.timestamp.iloc[[0, 2, 3, 4]])
    for trade, row in zip(actual.trades, expected["trades"], strict=True):
        for key, value in row.items():
            if isinstance(value, str):
                assert getattr(trade, key) == value
            else:
                assert getattr(trade, key) == pytest.approx(value, abs=1e-10)
    assert [e["capital"] for e in actual.equity_curve] == pytest.approx(expected["equity"])
    assert actual.metrics == pytest.approx(expected["metrics"], abs=1e-10)


@pytest.mark.parametrize(
    ("side", "unrealized"), [(TradeDirection.LONG, -10), (TradeDirection.SHORT, 10)]
)
def test_open_position_is_marked_without_exit_fee(candles, side, unrealized):
    bt = engine()
    bt.strategy.should_enter = Mock(return_value=(True, 1, side))
    result = bt.run(candles.iloc[:2])
    assert result.open_position.is_open
    assert result.open_position.quantity == 5
    assert len(result.trades) == 1
    assert result.metrics["open_positions"] == 1
    assert result.metrics["total_trades"] == 0
    assert result.metrics["total_fees"] == 0.5
    assert result.metrics["unrealized_pnl"] == pytest.approx(unrealized)
    assert result.metrics["final_capital"] == pytest.approx(999.5 + unrealized)
    assert result.metrics["max_drawdown"] == pytest.approx((0.5 - min(0, unrealized)) / 1000)


def test_custom_sizing_uses_confidence_and_entry_fill(candles):
    bt = engine(slippage=0.01, taker_fee=0)
    bt.strategy.should_enter = Mock(return_value=(True, 0.6, TradeDirection.LONG))
    bt.strategy.calculate_position_size = Mock(return_value=202)
    result = bt.run(candles.iloc[:1])
    bt.strategy.calculate_position_size.assert_called_once_with(1000, 0.6)
    assert result.trades[0].price == 101
    assert result.trades[0].quantity == 2
    assert result.metrics["final_capital"] == pytest.approx(998)
    assert result.metrics["total_fees"] == 0


@pytest.mark.parametrize("budget", [-1, 1001, float("nan"), float("inf")])
def test_invalid_position_budget_rejected(candles, budget):
    bt = engine()
    bt.strategy.calculate_position_size = Mock(return_value=budget)
    with pytest.raises(ValueError, match="budget"):
        bt.run(candles)


def test_zero_size_skips_entry(candles):
    bt = engine()
    bt.strategy.position_size_pct = 0
    result = bt.run(candles)
    assert not result.trades
    assert result.metrics["sharpe_ratio"] == result.metrics["sortino_ratio"] == 0
    assert result.metrics["exposure"] == 0


def test_walk_forward_carries_a_position_across_refits(candles):
    bt = Backtester(
        BacktestConfig(
            initial_capital=1000, train_split=0.2, walk_forward_splits=2, transaction_fee=0
        )
    )
    bt.strategy = Scheduled(take_profit_pct=0.5, stop_loss_pct=0.5, position_size_pct=0.5)
    bt.strategy.should_enter = Mock(return_value=(True, 0.5, TradeDirection.LONG))
    bt.strategy.train = Mock()
    result = bt.run(candles)
    assert bt.strategy.train.call_count == 2
    assert len(result.trades) == 1
    assert result.open_position.quantity == pytest.approx(250 / 98)
    assert result.metrics["final_capital"] == pytest.approx(1000 + (104 - 98) * 250 / 98)


def test_rejects_empty_folds_and_unordered_data(candles):
    bt = Backtester(BacktestConfig(train_split=0.6, walk_forward_splits=3))
    with pytest.raises(ValueError, match="nonempty"):
        bt.run(candles)
    with pytest.raises(ValueError, match="increasing"):
        engine().run(candles.iloc[::-1])
    with pytest.raises(ValueError, match="increasing"):
        engine().run(candles, intrabar=candles.iloc[::-1])


@pytest.mark.parametrize(
    ("side", "entry", "exit_price"),
    [
        (TradeDirection.LONG, 101, 101 * 0.95 * 0.99),
        (TradeDirection.SHORT, 99, 99 * 1.05 * 1.01),
    ],
)
def test_adverse_taker_slippage_and_stop_fee(candles, side, entry, exit_price):
    bt = engine(slippage=0.01, maker_fee=0, taker_fee=0.002)
    bt.strategy.should_enter = Mock(side_effect=[(True, 1, side), (False, 0, side)])
    candles.loc[1, ["low", "high"]] = [90, 115]
    opened, closed = bt.run(candles.iloc[:2]).trades
    assert opened.price == entry
    assert closed.exit_type == "stop_loss"
    assert closed.price == pytest.approx(exit_price)
    assert closed.fee == pytest.approx(closed.quantity * exit_price * 0.002)


@pytest.mark.parametrize(
    ("side", "highs", "lows"),
    [
        (TradeDirection.LONG, [112, 103], [98, 88]),
        (TradeDirection.SHORT, [102, 112], [88, 98]),
    ],
)
def test_only_complete_finer_bars_can_resolve_a_tie(candles, side, highs, lows):
    candles.loc[1, ["low", "high"]] = [88, 112]
    finer = pd.DataFrame(
        {
            "timestamp": pd.date_range(candles.timestamp.iat[1], periods=2, freq="30min"),
            "low": lows,
            "high": highs,
        }
    )
    bt = engine()
    bt.strategy.should_enter = Mock(return_value=(True, 1, side))
    assert bt.run(candles.iloc[:2], intrabar=finer).trades[1].exit_type == "take_profit"
    assert bt.run(candles.iloc[:2], intrabar=finer.iloc[:1]).trades[1].exit_type == "stop_loss"
    finer.loc[0, ["low", "high"]] = [88, 112]
    assert bt.run(candles.iloc[:2], intrabar=finer).trades[1].exit_type == "stop_loss"


def test_expanding_walk_forward_never_trains_on_the_next_bar(candles):
    bt = Backtester(BacktestConfig(train_split=0.2, walk_forward_splits=2, lookback_window=2))
    bt.strategy = Scheduled()
    bt.strategy.train = Mock()
    bt.strategy.should_enter = Mock(return_value=(False, 0))
    result = bt.run(candles)
    assert [list(call.args[0].index) for call in bt.strategy.train.call_args_list] == [
        [0],
        [0, 1, 2],
    ]
    assert [list(call.args[0].index) for call in bt.strategy.should_enter.call_args_list] == [
        [1],
        [1, 2],
        [2, 3],
        [3, 4],
    ]
    assert [e["timestamp"] for e in result.equity_curve] == list(candles.timestamp[1:])


@pytest.mark.parametrize(
    "invalid",
    [
        {"walk_forward_splits": 0},
        {"lookback_window": -1},
        {"slippage": 1},
        {"maker_fee": -0.1},
        {"taker_fee": float("nan")},
        {"transaction_fee": 1},
        {"initial_capital": 0},
        {"train_split": 1},
    ],
)
def test_invalid_config(invalid):
    with pytest.raises(ValueError):
        BacktestConfig(**invalid)
