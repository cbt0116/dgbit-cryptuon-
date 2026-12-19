"""Exercise the execution command boundary with a local V5 HTTP double."""

import json
import threading
from unittest.mock import Mock

import pytest
from pybit.unified_trading import HTTP

from dgbit_services.base import Message
from dgbit_services.execution import ExecutionService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def bybit(monkeypatch):
    http = Mock(spec=HTTP)
    constructor = Mock(return_value=http)
    monkeypatch.setattr("pybit.unified_trading.HTTP", constructor)
    events = Mock()
    monkeypatch.setattr("dgbit_services.events.EventBus", Mock(return_value=events))
    return http, constructor, events


async def send(service, command, **payload):
    message = Message(command=command, payload=payload)
    result = await service.handle_command(Message.from_bytes(message.to_bytes()))
    return json.loads(json.dumps(result, allow_nan=False))


async def test_create_refresh_and_cancel(bybit):
    http, constructor, events = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    loop_thread = threading.get_ident()

    def accept(**kwargs):
        assert threading.get_ident() != loop_thread
        return {"retCode": 0, "result": {"orderId": "order1"}}

    http.place_order.side_effect = accept
    created = await send(service, "create_order", symbol="BTCUSDT", side="buy", quantity=0.001)
    assert created["success"] is True
    order = created["order"]
    assert order["order_id"] == "order1"
    assert order["status"] == "open" and order["filled_qty"] == 0
    assert order["stop_price"] is None
    http.place_order.assert_called_once_with(
        category="spot", symbol="BTCUSDT", side="Buy", orderType="Market",
        qty="0.001", timeInForce="GTC", marketUnit="baseCoin",
    )
    events.publish_sync.assert_called_once()

    row = {
        "orderId": "order1", "symbol": "BTCUSDT", "orderStatus": "PartiallyFilled",
        "side": "Buy", "orderType": "Market", "qty": "0.001", "price": "",
        "cumExecQty": "0.0004", "avgPrice": "60400", "createdTime": "1700000000000",
    }
    http.get_open_orders.return_value = {"retCode": 0, "result": {"list": [row]}}
    refreshed = await send(service, "get_order", order_id="order1")
    http.get_open_orders.assert_called_once_with(
        category="spot", symbol="BTCUSDT", orderId="order1"
    )
    assert refreshed["order"]["status"] == "open"
    assert refreshed["order"]["filled_qty"] == 0.0004
    assert refreshed["order"]["avg_price"] == 60400
    assert (await send(service, "get_orders"))["orders"] == [refreshed["order"]]

    for code in (10001, 0):
        http.cancel_order.return_value = {"retCode": code}
        cancelled = await send(service, "cancel_order", order_id="order1", symbol="BTCUSDT")
        assert cancelled["success"] is (code == 0)
        http.cancel_order.assert_called_with(category="spot", symbol="BTCUSDT", orderId="order1")
        # An acknowledgement alone cannot confirm a terminal state.
        assert (await send(service, "get_orders"))["orders"][0]["status"] == "open"

    row["orderStatus"] = "PartiallyFilledCanceled"
    final = await send(service, "get_order", order_id="order1")
    assert final["order"]["status"] == "cancelled"
    assert final["order"]["filled_qty"] == 0.0004
    constructor.assert_called_once()
    assert constructor.call_args.kwargs["testnet"] is True


async def test_limits_reject_before_bybit_and_preserve_accepted_quantity(bybit):
    http, constructor, events = bybit
    service = ExecutionService(
        exchange="bybit", testnet=True, max_order_qty={"BTCUSDT": 0.5}, max_order_notional=100,
    )
    order = {"symbol": "BTCUSDT", "side": "buy", "order_type": "limit"}
    for qty, price, limit in [(0.51, 100, "max_order_qty"), (0.5, 201, "max_order_notional")]:
        reply = await send(service, "create_order", **order, quantity=qty, price=price)
        assert not reply["success"] and limit in reply["error"]
        assert reply["order"]["quantity"] == qty
    constructor.assert_not_called()
    events.publish_sync.assert_not_called()
    assert (await send(service, "get_orders"))["orders"] == []

    http.place_order.return_value = {"retCode": 0, "result": {"orderId": "at-limit"}}
    accepted = await send(service, "create_order", **order, quantity=0.5, price=200)
    assert accepted["success"] and accepted["order"]["quantity"] == 0.5
    http.place_order.assert_called_once()
    assert http.place_order.call_args.kwargs["qty"] == "0.5"


async def test_notification_failure_preserves_accepted_order(bybit):
    http, _, events = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    http.place_order.return_value = {"retCode": 0, "result": {"orderId": "accepted"}}
    events.publish_sync.side_effect = RuntimeError("event bus unavailable")
    result = await send(service, "create_order", symbol="BTCUSDT", side="buy", quantity=0.001)
    assert result["success"] and result["order"]["order_id"] == "accepted"
    assert (await send(service, "get_orders"))["orders"] == [result["order"]]
    http.place_order.assert_called_once()


async def test_missing_limit_price_is_rejected_before_contacting_bybit(bybit):
    _, constructor, events = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    reply = await send(
        service, "create_order", symbol="BTCUSDT", side="buy", quantity=0.001, order_type="limit"
    )
    assert not reply["success"] and reply["order"]["status"] == "rejected"
    constructor.assert_not_called()
    events.publish_sync.assert_not_called()


@pytest.mark.parametrize("failure", ["setup", "transport", "exchange", "missing_id"])
async def test_rejections_are_reported_without_cache_or_event(bybit, failure):
    http, constructor, events = bybit
    if failure == "setup":
        constructor.side_effect = RuntimeError("private diagnostic")
    elif failure == "transport":
        http.place_order.side_effect = RuntimeError("private diagnostic")
    elif failure == "exchange":
        http.place_order.return_value = {"retCode": 10001, "retMsg": "invalid order"}
    else:
        http.place_order.return_value = {"retCode": 0, "result": {"orderId": ""}}

    service = ExecutionService(exchange="bybit", testnet=True)
    reply = await send(service, "create_order", symbol="BTCUSDT", side="sell", quantity=0.001)
    assert reply["success"] is False
    assert reply["status"] == reply["order"]["status"] == "rejected"
    assert reply["error"] and reply["error"] == reply["order"]["error"]
    assert "private diagnostic" not in str(reply)
    assert (await send(service, "get_orders"))["orders"] == []
    events.publish_sync.assert_not_called()


async def test_limit_and_failed_refresh_do_not_report_a_stale_order(bybit):
    http, _, _ = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    http.place_order.return_value = {"retCode": 0, "result": {"orderId": "limit1"}}
    reply = await send(
        service, "create_order", symbol="ETHUSDT", side="sell",
        order_type="limit", quantity=0.001, price=3000,
    )
    assert reply["success"]
    http.place_order.assert_called_once_with(
        category="spot", symbol="ETHUSDT", side="Sell", orderType="Limit",
        qty="0.001", price="3000.0", timeInForce="GTC",
    )
    http.get_open_orders.return_value = {"retCode": 0, "result": {"list": []}}
    assert not (await send(service, "get_order", order_id="limit1"))["success"]
    assert not (await send(service, "get_order", order_id="unknown"))["success"]
    assert http.get_open_orders.call_count == 1


async def test_spot_wallet_and_no_derivative_positions(bybit):
    http, _, _ = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    http.get_wallet_balance.return_value = {
        "retCode": 0,
        "result": {"list": [{"coin": [{"coin": "USDT", "walletBalance": "70", "locked": "10"}]}]},
    }
    assert (await send(service, "get_balance"))["balance"] == {"USDT": 60.0}
    http.get_wallet_balance.assert_called_once_with(accountType="UNIFIED")
    assert (await send(service, "get_positions"))["positions"] == []
    assert not (await send(service, "close_position", symbol="BTCUSDT"))["success"]
    http.get_positions.assert_not_called()
    http.place_order.assert_not_called()


async def test_query_with_symbol_after_restart_checks_identity(bybit):
    http, _, _ = bybit
    service = ExecutionService(exchange="bybit", testnet=True)
    row = {
        "orderId": "other", "orderStatus": "Filled", "orderType": "Limit",
        "symbol": "BTCUSDT", "side": "Sell", "qty": "0.001", "cumExecQty": "0.001",
    }
    http.get_open_orders.return_value = {"retCode": 0, "result": {"list": [row]}}
    result = await send(service, "get_order", order_id="external", symbol="BTCUSDT")
    assert not result["success"] and (await send(service, "get_orders"))["count"] == 0
    row["orderId"] = "external"
    result = await send(service, "get_order", order_id="external", symbol="BTCUSDT")
    assert result["order"]["status"] == "filled"
    assert result["order"]["filled_qty"] == 0.001


async def test_setup_error_uses_empty_lookup_contracts(bybit):
    _, constructor, _ = bybit
    constructor.side_effect = RuntimeError("private diagnostic")
    service = ExecutionService(exchange="bybit", testnet=True, category="linear")
    assert (await send(service, "get_balance"))["balance"] == {}
    assert (await send(service, "get_positions"))["positions"] == []
    for command in ("cancel_order", "get_order"):
        reply = await send(service, command, order_id="missing", symbol="BTCUSDT")
        assert reply["success"] is False
        assert "private diagnostic" not in str(reply)


async def test_checks_both_hedge_legs_before_submitting_a_close(bybit):
    http, _, _ = bybit
    service = ExecutionService(
        exchange="bybit", testnet=True, category="linear", max_order_qty={"BTCUSDT": 2},
    )
    http.get_positions.return_value = {"retCode": 0, "result": {"list": [
        {"symbol": "BTCUSDT", "side": "Buy", "size": "1", "positionIdx": 1},
        {"symbol": "BTCUSDT", "side": "Sell", "size": "3", "positionIdx": 2},
    ]}}
    rejected = await send(service, "close_position", symbol="BTCUSDT")
    assert not rejected["success"] and "max_order_qty" in rejected["error"]
    http.place_order.assert_not_called()
    assert (await send(service, "get_orders"))["orders"] == []

    http.place_order.return_value = {"retCode": 0, "result": {"orderId": "long-close"}}
    closed = await send(service, "close_position", symbol="BTCUSDT", side="long")
    assert closed["success"]
    http.place_order.assert_called_once_with(
        category="linear", symbol="BTCUSDT", side="Sell", orderType="Market",
        qty="1.0", timeInForce="GTC", reduceOnly=True, positionIdx=1,
    )


@pytest.mark.parametrize("position_idx", [0, 2])
async def test_linear_positions_and_reduce_only_close(bybit, position_idx):
    http, _, _ = bybit
    service = ExecutionService(exchange="bybit", testnet=True, category="linear")
    row = {
        "symbol": "BTCUSDT", "side": "Sell", "positionIdx": position_idx, "size": "0.001",
        "avgPrice": "60000", "markPrice": "59000", "unrealisedPnl": "1", "leverage": "2",
    }
    http.get_positions.return_value = {"retCode": 0, "result": {"list": [row]}}
    result = await send(service, "get_positions", symbol="BTCUSDT")
    http.get_positions.assert_called_once_with(category="linear", symbol="BTCUSDT")
    assert result["positions"] == [{
        "symbol": "BTCUSDT", "side": "short", "quantity": 0.001, "entry_price": 60000,
        "mark_price": 59000, "unrealized_pnl": 1, "realized_pnl": 0, "leverage": 2,
    }]
    missing = await send(service, "close_position", symbol="BTCUSDT", side="long")
    assert not missing["success"]
    http.place_order.assert_not_called()
    http.place_order.return_value = {"retCode": 0, "result": {"orderId": "close1"}}
    closed = await send(service, "close_position", symbol="BTCUSDT", side="short")
    assert closed["success"]
    http.place_order.assert_called_once_with(
        category="linear", symbol="BTCUSDT", side="Buy", orderType="Market",
        qty="0.001", timeInForce="GTC", reduceOnly=True, positionIdx=position_idx,
    )
    await send(service, "get_positions")
    http.get_positions.assert_called_with(category="linear", settleCoin="USDT")
    http.place_order.return_value = {"retCode": 10001}
    rejected = await send(service, "close_position", symbol="BTCUSDT", side="short")
    assert not rejected["success"] and rejected["order"]["status"] == "rejected"
    assert (await send(service, "get_orders"))["count"] == 1
