"""
Tests for the dgbit CLI.

The exchange adapter is mocked, so these run offline.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from click.testing import CliRunner

SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from dgbit_cli import cli  # noqa: E402
from dgbit_data.adapters.base import (  # noqa: E402
    Exchange,
    Interval,
    Kline,
    KlineData,
    OrderType,
    Side,
    Ticker,
)


def test_data_tickers_builds_exchange_config():
    """`dgbit data tickers` used to fail with NameError: ExchangeConfig."""
    adapter = Mock()
    adapter.get_tickers.return_value = [Ticker(symbol="BTCUSDT", price=100.0, change_24h=1.5)]

    with patch(
        "dgbit_data.adapters.AdapterFactory.create_data_adapter", return_value=adapter
    ) as create:
        result = CliRunner().invoke(cli, ["data", "tickers", "--exchange", "bybit"])

    assert result.exit_code == 0, result.output
    assert "not defined" not in result.output
    assert "BTCUSDT" in result.output
    config = create.call_args.kwargs["config"]
    assert config.testnet is True


def test_util_health_builds_exchange_config():
    with patch(
        "dgbit_data.adapters.AdapterFactory.health_check_all", return_value={"bybit": True}
    ):
        result = CliRunner().invoke(cli, ["util", "health"])

    assert "not defined" not in result.output
    assert "bybit" in result.output


CANDLES = Path(__file__).parent / "data" / "ma.csv"


def test_backtest_csv_reports_metrics_and_trades(tmp_path):
    output = tmp_path / "result.json"
    with patch("dgbit_data.adapters.AdapterFactory.create_data_adapter") as create:
        result = CliRunner().invoke(cli, [
            "backtest", "run", "--strategy", "ma_crossover", "--symbol", "ETHUSDT",
            "--initial-capital", "2500", "--data", str(CANDLES), "--output", str(output),
        ])
    create.assert_not_called()
    assert result.exit_code == 0, result.output
    report = json.loads(output.read_text())
    metrics = report["metrics"]
    assert report["config"]["initial_capital"] == 2500
    assert metrics["total_trades"] > 0
    assert metrics["profit_factor"] is None
    assert report["trades"][0]["symbol"] == "ETHUSDT"
    assert any(t["action"] == "exit" for t in report["trades"])
    assert f"Final Capital: ${metrics['final_capital']:,.2f}" in result.output
    assert f"Total Return: {metrics['total_return']:.2%}" in result.output
    assert "Win Rate: 100.00%" in result.output
    assert f"Total Trades: {metrics['total_trades']}" in result.output
    assert f"Max Drawdown: {metrics['max_drawdown']:.2%}" in result.output


def test_backtest_unknown_strategy_fails_before_fetch():
    with patch("dgbit_data.adapters.AdapterFactory.create_data_adapter") as create:
        result = CliRunner().invoke(cli, ["backtest", "run", "--strategy", "missing"])
    create.assert_not_called()
    assert result.exit_code != 0
    assert "missing" in result.output
    assert "ma_crossover" in result.output
    assert "wavelet_reversal" in result.output


def test_backtest_rejects_incomplete_csv(tmp_path):
    data = tmp_path / "missing.csv"
    data.write_text("timestamp,open,high,low,close\n2025-01-01,1,1,1,1\n")
    result = CliRunner().invoke(cli, ["backtest", "run", "--data", str(data)])
    assert result.exit_code != 0
    assert "Missing required column: volume" in result.output


def test_backtest_defaults_to_bybit_testnet():
    candles = [Kline(datetime(2025, 1, 1, i, tzinfo=UTC), 10, 10, 10, 10, 1) for i in range(10)]
    with patch("dgbit_data.adapters.AdapterFactory.create_data_adapter") as create:
        fetch = create.return_value.get_klines
        fetch.return_value = KlineData("BTCUSDT", Exchange.BYBIT, Interval.M15, candles)
        result = CliRunner().invoke(cli, ["backtest", "run", "--interval", "15m", "--limit", "10"])
    assert result.exit_code == 0, result.output
    assert create.call_args.kwargs["exchange"] is Exchange.BYBIT
    assert create.call_args.kwargs["config"].testnet is True
    fetch.assert_called_once_with(symbol="BTCUSDT", interval=Interval.M15, limit=10)
    assert "Total Trades: 0" in result.output


def test_backtest_does_not_overwrite_input(tmp_path):
    data = tmp_path / "candles.csv"
    data.write_bytes(CANDLES.read_bytes())
    result = CliRunner().invoke(cli, ["backtest", "run", "--data", str(data), "-o", str(data)])
    assert result.exit_code != 0
    assert "output path" in result.output
    assert data.read_bytes() == CANDLES.read_bytes()


def test_strategy_list_shows_registered_strategies():
    result = CliRunner().invoke(cli, ["strategy", "list"])
    assert result.exit_code == 0, result.output
    for name in ("wavelet_reversal", "ma_crossover", "rsi", "bollinger_bands"):
        assert name in result.output


def test_strategy_info_prints_parameters():
    result = CliRunner().invoke(cli, ["strategy", "info", "rsi"])
    assert result.exit_code == 0, result.output
    assert "Strategy: rsi" in result.output
    for param in ("period", "oversold", "overbought"):
        assert f"    {param}:" in result.output


def test_strategy_info_unknown_strategy_exits_nonzero():
    result = CliRunner().invoke(cli, ["strategy", "info", "missing"])
    assert result.exit_code == 1
    assert "Unknown strategy: missing" in result.output
    assert "rsi" in result.output


def test_strategy_signal_reads_csv_without_fetching():
    with patch("dgbit_data.adapters.AdapterFactory.create_data_adapter") as create:
        result = CliRunner().invoke(
            cli, ["strategy", "signal", "rsi", "ETHUSDT", "--data", str(CANDLES)]
        )
    create.assert_not_called()
    assert result.exit_code == 0, result.output
    assert "Signal value:" in result.output
    assert "Should enter:" in result.output
    assert "Direction: long" in result.output


def test_strategy_signal_unknown_strategy_exits_nonzero():
    result = CliRunner().invoke(
        cli, ["strategy", "signal", "missing", "ETHUSDT", "--data", str(CANDLES)]
    )
    assert result.exit_code == 1
    assert "Strategy 'missing' not found" in result.output


def test_trade_order_limit_reaches_adapter():
    adapter = Mock()
    adapter.create_order.return_value.order_id = "abc"
    adapter.create_order.return_value.status.value = "new"
    with patch(
        "dgbit_data.adapters.AdapterFactory.create_execution_adapter", return_value=adapter
    ) as create:
        result = CliRunner().invoke(
            cli, ["trade", "order", "buy", "BTCUSDT", "0.001", "--type", "limit", "--price", "1"]
        )
    assert result.exit_code == 0, result.output
    assert create.call_args.kwargs["config"].testnet is True
    adapter.create_order.assert_called_once_with(
        symbol="BTCUSDT", side=Side.BUY, order_type=OrderType.LIMIT, quantity=0.001, price=1.0
    )
    assert "Order ID: abc" in result.output


def test_trade_order_refuses_stop_orders():
    with patch("dgbit_data.adapters.AdapterFactory.create_execution_adapter") as create:
        result = CliRunner().invoke(
            cli, ["trade", "order", "sell", "BTCUSDT", "0.001", "--type", "stop", "--price", "1"]
        )
    create.assert_not_called()
    assert result.exit_code == 1
    assert "Stop orders are not supported" in result.output


def test_failing_command_exits_nonzero():
    adapter = Mock()
    adapter.get_tickers.side_effect = RuntimeError("exchange unavailable")
    with patch("dgbit_data.adapters.AdapterFactory.create_data_adapter", return_value=adapter):
        result = CliRunner().invoke(cli, ["data", "tickers"])
    assert result.exit_code == 1
    assert "Error: exchange unavailable" in result.output
