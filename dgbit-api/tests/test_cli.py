"""
Tests for the dgbit CLI.

The exchange adapter is mocked, so these run offline.
"""

import sys
from pathlib import Path
from unittest.mock import Mock, patch

from click.testing import CliRunner

SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from dgbit_cli import cli  # noqa: E402
from dgbit_data.adapters.base import Ticker  # noqa: E402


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
