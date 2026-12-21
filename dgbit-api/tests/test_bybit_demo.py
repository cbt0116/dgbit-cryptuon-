"""Exercise the Bybit demo path without an exchange connection."""

from datetime import UTC, datetime
from unittest.mock import Mock

import click
import pytest
from click.testing import CliRunner
from pybit.unified_trading import HTTP

from dgbit_cli import cli
from dgbit_cli.paper_demo import DemoSpotComparison, demo_adapter
from dgbit_data.adapters.base import ExchangeConfig
from dgbit_data.adapters.bybit import BybitAdapter
from dgbit_services.base import Event, EventType


@pytest.fixture
def demo_client(monkeypatch):
    session = Mock(spec=HTTP)
    session.endpoint = "https://api-demo.bybit.com"
    client = Mock(return_value=session)
    monkeypatch.setattr("pybit.unified_trading.HTTP", client)
    return client, session


def mock_order(event_type, side="long"):
    return Event(
        event_type.value, {"symbol": "BTCUSDT", "side": side, "quantity": 0.102, "price": 1000},
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_demo_config_refuses_testnet_or_wrong_sdk_host(demo_client):
    factory, session = demo_client
    config = ExchangeConfig(api_key="unit-key", api_secret="unit-secret", demo=True)
    with pytest.raises(ValueError, match="testnet=False"):
        BybitAdapter(config)
    factory.assert_not_called()

    config.testnet = False
    session.endpoint = "https://api.bybit.com"
    adapter = BybitAdapter(config)
    with pytest.raises(RuntimeError, match="demo-only endpoint"):
        adapter._get_session()
    with pytest.raises(RuntimeError, match="demo-only endpoint"):
        adapter._get_session()
    assert adapter._session is None
    session.place_order.assert_not_called()


def test_demo_config_rejects_conflicting_keys_and_requires_acknowledgement(monkeypatch, demo_client):
    factory, _ = demo_client
    monkeypatch.setenv("BYBIT_DEMO", "false")
    command = ["paper", "run", "--demo", "--minutes", "1", "--no-events"]
    result = CliRunner().invoke(cli, command)
    assert result.exit_code == 2
    assert "BYBIT_DEMO=true" in result.output

    monkeypatch.setenv("BYBIT_DEMO", "true")
    monkeypatch.setenv("BYBIT_TESTNET", "false")
    monkeypatch.setenv("BYBIT_API_KEY", "mock-live-key")
    with pytest.raises(click.UsageError, match="general Bybit credentials"):
        demo_adapter()
    factory.assert_not_called()


def test_demo_sell_uses_only_position_acquired_by_this_run(monkeypatch, demo_client):
    factory, session = demo_client
    session.get_instruments_info.return_value = {
        "retCode": 0,
        "result": {"list": [{
            "symbol": "BTCUSDT", "baseCoin": "BTC", "lotSizeFilter": {"basePrecision": "0.001"}
        }]},
    }
    session.place_order.side_effect = [
        {"retCode": 0, "result": {"orderId": "demo-buy"}},
        {"retCode": 0, "result": {"orderId": "demo-sell"}},
    ]
    session.get_open_orders.side_effect = [
        {"retCode": 0, "result": {"list": [{
            "orderId": "demo-buy", "orderStatus": "PartiallyFilledCanceled",
            "cumExecQty": "0.08", "cumFeeDetail": {"BTC": "0.0004"}, "avgPrice": "1001",
        }]}},
        {"retCode": 0, "result": {"list": [{
            "orderId": "demo-sell", "orderStatus": "Filled", "cumExecQty": "0.079",
            "cumFeeDetail": {"USDT": "0.001"}, "avgPrice": "1002",
        }]}},
    ]
    confirmation = Mock()
    monkeypatch.setattr("click.confirm", confirmation)
    adapter = BybitAdapter(ExchangeConfig(
        api_key="unit-key", api_secret="unit-secret", testnet=False, demo=True,
    ))
    comparison = DemoSpotComparison(adapter, "BTCUSDT")
    log = []
    comparison.submit(mock_order(EventType.TRADE_ENTERED), log.append)
    comparison.submit(mock_order(EventType.TRADE_EXITED), log.append)
    factory.assert_called_once_with(
        api_key="unit-key", api_secret="unit-secret", testnet=False, demo=True, max_retries=1
    )
    assert confirmation.call_count == 2
    buy, sell = (call.kwargs for call in session.place_order.call_args_list)
    assert (buy["side"], buy["qty"], sell["side"], sell["qty"]) == ("Buy", "0.102", "Sell", "0.079")
    assert buy["orderLinkId"] != sell["orderLinkId"]
    assert buy["isLeverage"] == sell["isLeverage"] == 0
    assert buy["marketUnit"] == sell["marketUnit"] == "baseCoin"
    assert log[2]["status"] == "PartiallyFilledCanceled"
    assert log[-1]["remaining_base"] == "0.0006"


def test_declined_demo_order_never_submits(monkeypatch, demo_client):
    _, session = demo_client
    session.get_instruments_info.return_value = {
        "retCode": 0,
        "result": {"list": [{
            "symbol": "BTCUSDT", "baseCoin": "BTC", "lotSizeFilter": {"basePrecision": "0.001"}
        }]},
    }
    monkeypatch.setattr("click.confirm", Mock(side_effect=click.Abort))
    comparison = DemoSpotComparison(BybitAdapter(ExchangeConfig(
        api_key="unit-key", api_secret="unit-secret", testnet=False, demo=True,
    )), "BTCUSDT")
    with pytest.raises(click.Abort):
        comparison.submit(mock_order(EventType.TRADE_ENTERED), Mock())
    session.place_order.assert_not_called()
