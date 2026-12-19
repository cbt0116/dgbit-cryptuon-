"""
Offline tests for the Bybit V5 adapter.

The pybit session is replaced by a Mock built with ``spec=HTTP`` so that calling a
method pybit's unified_trading.HTTP does not have raises AttributeError, just as it
would against the real library. No network access or API keys are needed.
"""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from pybit.unified_trading import HTTP  # noqa: E402

from dgbit_data.adapters.base import (  # noqa: E402
    ExchangeConfig,
    Interval,
    OrderStatus,
    OrderType,
    PositionSide,
    Side,
)
from dgbit_data.adapters.bybit import BybitAdapter, _decimals, _to_ms  # noqa: E402


def make_adapter(category: str = "spot") -> tuple[BybitAdapter, Mock]:
    adapter = BybitAdapter(config=ExchangeConfig(testnet=True), category=category)
    session = Mock(spec=HTTP)
    adapter._session = session
    return adapter, session


def test_helpers():
    assert _decimals("0.01") == 2
    assert _decimals("0.000001") == 6
    assert _decimals("0.5") == 1
    assert _decimals("1") == 0
    assert _decimals("10") == 0
    assert _decimals(None) == 8
    assert _to_ms(None) is None
    assert _to_ms(1_700_000_000_000) == 1_700_000_000_000
    assert _to_ms(datetime.fromtimestamp(1_700_000_000)) == 1_700_000_000_000


@pytest.mark.parametrize("fails", [False, True], ids=["healthy", "unavailable"])
def test_health_check_uses_server_time(fails):
    adapter, session = make_adapter()
    if fails:
        session.get_server_time.side_effect = RuntimeError("Exchange unavailable")

    assert adapter.health_check() is (not fails)
    session.get_server_time.assert_called_once_with()


def test_get_klines_uses_v5_params_and_sorts_ascending():
    adapter, session = make_adapter()
    # V5 returns newest first
    session.get_kline.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                ["1700000120000", "3", "3", "3", "3", "1", "3"],
                ["1700000060000", "2", "2", "2", "2", "1", "2"],
                ["1700000000000", "1", "1", "1", "1", "1", "1"],
            ]
        },
    }

    start = datetime.fromtimestamp(1_700_000_000)
    result = adapter.get_klines("btcusdt", Interval.M1, start_time=start, end_time=1_700_000_120_000)

    session.get_kline.assert_called_once_with(
        category="spot", symbol="BTCUSDT", interval="1", limit=100,
        start=1_700_000_000_000, end=1_700_000_120_000,
    )
    assert [k.close for k in result.data] == [1.0, 2.0, 3.0]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires time.tzset")
def test_get_klines_keeps_both_new_york_fall_back_hours_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, session = make_adapter()
    # Both candles start at 01:00 local time, an hour apart. V5 returns newest first.
    expected = [datetime(2024, 11, 3, hour, tzinfo=UTC) for hour in (5, 6)]
    session.get_kline.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                [str(int(dt.timestamp() * 1000)), "1", "1", "1", "1", "1", "1"]
                for dt in reversed(expected)
            ]
        },
    }
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "America/New_York")
            time.tzset()
            result = adapter.get_klines("BTCUSDT", Interval.H1)
    finally:
        time.tzset()

    assert [k.timestamp for k in result.data] == expected
    assert all(k.timestamp.tzinfo is UTC for k in result.data)


def test_get_symbols_uses_instruments_info_spot_precision():
    adapter, session = make_adapter()
    session.get_instruments_info.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                {
                    "symbol": "BTCUSDT",
                    "baseCoin": "BTC",
                    "quoteCoin": "USDT",
                    "status": "Trading",
                    "priceFilter": {"tickSize": "0.01"},
                    "lotSizeFilter": {
                        "basePrecision": "0.000001",
                        "minOrderQty": "0.000048",
                        "minOrderAmt": "1",
                    },
                }
            ]
        },
    }

    symbols = adapter.get_symbols()

    session.get_instruments_info.assert_called_once_with(category="spot")
    assert len(symbols) == 1
    s = symbols[0]
    assert s.base == "BTC"
    assert s.precision == 2
    assert s.quantity_precision == 6
    assert s.status == "trading"


def test_get_tickers_maps_prev_price():
    adapter, session = make_adapter()
    session.get_tickers.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                {
                    "symbol": "BTCUSDT",
                    "lastPrice": "101",
                    "prevPrice24h": "100",
                    "price24hPcnt": "0.01",
                    "volume24h": "5",
                    "highPrice24h": "102",
                    "lowPrice24h": "99",
                }
            ]
        },
    }

    t = adapter.get_tickers()[0]
    assert t.timestamp.tzinfo is UTC
    assert t.price == 101.0
    assert t.price_24h == 100.0
    assert t.change_24h == pytest.approx(1.0)


def test_get_balance_uses_wallet_balance_minus_locked():
    adapter, session = make_adapter()
    session.get_wallet_balance.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                {
                    "coin": [
                        {"coin": "USDT", "walletBalance": "100", "locked": "40"},
                        {"coin": "BTC", "walletBalance": "0", "locked": "0"},
                    ]
                }
            ]
        },
    }

    assert adapter.get_balance() == {"USDT": 60.0}


def test_spot_market_order_is_sized_in_base_coin():
    adapter, session = make_adapter()
    session.place_order.return_value = {"retCode": 0, "result": {"orderId": "abc"}}

    order = adapter.create_order("BTCUSDT", Side.BUY, OrderType.MARKET, 0.001)

    kwargs = session.place_order.call_args.kwargs
    assert kwargs["orderType"] == "Market"
    assert kwargs["marketUnit"] == "baseCoin"
    assert kwargs["qty"] == "0.001"
    assert order.order_id == "abc"
    assert order.status == OrderStatus.OPEN


def test_stop_order_is_a_triggered_market_order():
    adapter, session = make_adapter()
    session.place_order.return_value = {"retCode": 0, "result": {"orderId": "s1"}}

    adapter.create_order("BTCUSDT", Side.SELL, OrderType.STOP, 0.001, stop_price=90000)

    kwargs = session.place_order.call_args.kwargs
    assert kwargs["orderType"] == "Market"
    assert kwargs["triggerPrice"] == "90000"
    assert kwargs["orderFilter"] == "StopOrder"
    assert "triggerDirection" not in kwargs
    assert "price" not in kwargs


@pytest.mark.parametrize("category", ["linear", "inverse"])
@pytest.mark.parametrize(("side", "direction"), [(Side.BUY, 1), (Side.SELL, 2)])
@pytest.mark.parametrize(("kind", "bybit_type"), [
    (OrderType.STOP, "Market"), (OrderType.STOP_LIMIT, "Limit"),
])
def test_derivative_stops_use_trigger_direction(category, side, direction, kind, bybit_type):
    adapter, session = make_adapter(category)
    session.place_order.return_value = {"retCode": 0, "result": {"orderId": "stop"}}
    symbol = "BTCUSDT" if category == "linear" else "BTCUSD"
    price = 50000 if kind == OrderType.STOP_LIMIT else None

    adapter.create_order(symbol, side, kind, 1, price=price, stop_price=50000)

    kwargs = session.place_order.call_args.kwargs
    assert kwargs["triggerDirection"] == direction
    assert kwargs["triggerPrice"] == "50000"
    assert kwargs["orderType"] == bybit_type
    assert kwargs.get("price") == (str(price) if price is not None else None)
    assert "orderFilter" not in kwargs
    assert "marketUnit" not in kwargs


def test_linear_orders_do_not_set_spot_only_fields():
    adapter, session = make_adapter(category="linear")
    session.place_order.return_value = {"retCode": 0, "result": {"orderId": "l1"}}

    adapter.create_order("BTCUSDT", Side.BUY, OrderType.MARKET, 0.01)

    kwargs = session.place_order.call_args.kwargs
    assert "marketUnit" not in kwargs
    assert "orderFilter" not in kwargs
    assert "triggerDirection" not in kwargs


def test_spot_positions_never_query_derivatives_or_sell_the_wallet():
    adapter, session = make_adapter()

    assert adapter.get_positions("BTCUSDT") == []
    with pytest.raises(NotImplementedError, match="spot"):
        adapter.close_position("BTCUSDT", PositionSide.LONG)

    assert session.mock_calls == []


def test_spot_rejects_reduce_only_instead_of_submitting_a_sale():
    adapter, session = make_adapter()
    order = adapter.create_order("BTCUSDT", Side.SELL, OrderType.MARKET, 0.1, reduce_only=True)
    assert order.status == OrderStatus.REJECTED
    session.place_order.assert_not_called()


@pytest.mark.parametrize(("side", "qty"), [
    (PositionSide.BOTH, None),
    (PositionSide.SHORT, None),
    (PositionSide.LONG, 0),
    (PositionSide.LONG, -1),
    (PositionSide.LONG, 2),
    (PositionSide.LONG, float("nan")),
])
def test_close_requires_a_matching_position_and_valid_size(side, qty):
    adapter, session = make_adapter("linear")
    session.get_positions.return_value = {"retCode": 0, "result": {"list": [
        {"symbol": "BTCUSDT", "side": "Buy", "size": "1"},
    ]}}

    assert adapter.close_position("BTCUSDT", side, qty) == []
    session.place_order.assert_not_called()
    session.get_executions.assert_not_called()


def test_close_uses_matching_hedge_leg_and_only_reports_confirmed_fills():
    adapter, session = make_adapter("linear")
    session.get_positions.return_value = {"retCode": 0, "result": {"list": [
        {"symbol": "BTCUSDT", "side": "Buy", "size": "2", "positionIdx": 1},
        {"symbol": "BTCUSDT", "side": "Sell", "size": "0.5", "positionIdx": 2},
    ]}}
    session.place_order.return_value = {"retCode": 0, "result": {"orderId": "close1"}}
    fill = {
        "orderId": "close1", "symbol": "BTCUSDT", "side": "Buy",
        "execId": "fill1", "execPrice": "51000", "execQty": "0.1",
        "execFee": "2.55", "feeCurrency": "USDT", "execTime": "1700000000000",
    }
    session.get_executions.side_effect = [
        {"retCode": 0, "result": {"list": [fill], "nextPageCursor": "page2"}},
        {"retCode": 0, "result": {"list": [
            fill,
            {**fill, "execId": "fill2", "execQty": "0.2", "execPrice": "50900", "execFee": "5.09"},
            {**fill, "execId": "zero", "execPrice": "0"},
            {**fill, "execId": "other", "orderId": "another-order"},
        ]}},
    ]

    trades = adapter.close_position("btcusdt", PositionSide.SHORT)

    session.get_positions.assert_called_once_with(category="linear", symbol="BTCUSDT")
    request = session.place_order.call_args.kwargs
    assert request["qty"] == "0.5"
    assert request["side"] == "Buy"
    assert request["reduceOnly"] is True
    assert request["positionIdx"] == 2
    session.place_order.assert_called_once()
    assert session.get_executions.call_count == 2
    assert session.get_executions.call_args.kwargs == {
        "category": "linear", "symbol": "BTCUSDT", "orderId": "close1", "cursor": "page2",
    }
    trade, second = trades
    assert (trade.trade_id, trade.order_id, trade.side) == ("fill1", "close1", Side.BUY)
    assert (trade.price, trade.quantity) == (51000, 0.1)
    assert (trade.fee, trade.fee_currency) == (2.55, "USDT")
    assert trade.timestamp == datetime.fromtimestamp(1_700_000_000, UTC)
    assert (second.trade_id, second.price, second.quantity, second.fee) == ("fill2", 50900, 0.2, 5.09)


@pytest.mark.parametrize("status", ["pending", "rejected", "lookup_error"])
def test_close_never_fabricates_trades_from_order_acknowledgements(status):
    adapter, session = make_adapter("inverse")
    session.get_positions.return_value = {"retCode": 0, "result": {"list": [
        {"symbol": "BTCUSD", "side": "Buy", "size": "10", "positionIdx": 0},
    ]}}
    session.place_order.return_value = (
        {"retCode": 10001, "retMsg": "Rejected"} if status == "rejected"
        else {"retCode": 0, "result": {"orderId": "pending"}}
    )
    session.get_executions.return_value = {"retCode": 0, "result": {"list": []}}
    if status == "lookup_error":
        session.get_executions.side_effect = TimeoutError("Unavailable")

    assert adapter.close_position("BTCUSD", PositionSide.LONG, quantity=3) == []
    request = session.place_order.call_args.kwargs
    assert request["side"] == "Sell"
    assert request["qty"] == "3"
    assert request["reduceOnly"] is True
    session.place_order.assert_called_once()
    if status == "rejected":
        session.get_executions.assert_not_called()
    else:
        session.get_executions.assert_called_once()


def test_get_order_and_open_orders_use_realtime_endpoint():
    adapter, session = make_adapter()
    session.get_open_orders.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                {
                    "orderId": "abc",
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "orderType": "Limit",
                    "qty": "0.01",
                    "price": "50000",
                    "cumExecQty": "0.005",
                    "avgPrice": "50000",
                    "orderStatus": "PartiallyFilled",
                    "createdTime": "1700000000000",
                }
            ]
        },
    }

    order = adapter.get_order("abc", "BTCUSDT")
    assert order is not None
    assert order.order_id == "abc"
    assert order.status == OrderStatus.OPEN
    assert session.get_open_orders.call_args.kwargs["orderId"] == "abc"

    open_orders = adapter.get_open_orders("BTCUSDT")
    assert len(open_orders) == 1
    assert open_orders[0].status == OrderStatus.OPEN
    assert session.get_open_orders.call_args.kwargs["openOnly"] == 0


def test_get_order_returns_none_when_not_found():
    adapter, session = make_adapter()
    session.get_open_orders.return_value = {"retCode": 0, "result": {"list": []}}
    assert adapter.get_order("missing", "BTCUSDT") is None


def test_bybit_data_fetcher_works_without_keys(monkeypatch):
    """The README quick start calls BybitDataFetcher() with no arguments."""
    import dgbit_core.data.data_fetcher as data_fetcher

    session = Mock(spec=HTTP)
    session.get_kline.return_value = {
        "retCode": 0,
        "result": {
            "list": [
                ["1700000060000", "2", "2", "2", "2", "1", "2"],
                ["1700000000000", "1", "1", "1", "1", "1", "1"],
            ]
        },
    }
    monkeypatch.setattr("pybit.unified_trading.HTTP", Mock(return_value=session))

    df = data_fetcher.BybitDataFetcher().get_kline_data("BTCUSDT", interval="15")

    assert list(df["close"]) == [1.0, 2.0]


@pytest.mark.parametrize(("interval", "code"), [(Interval.W1, "W"), (Interval.MN1, "M")])
def test_get_klines_calendar_interval(interval: Interval, code: str) -> None:
    adapter, session = make_adapter()
    session.get_kline.return_value = {"result": {"list": []}}

    adapter.get_klines("BTCUSDT", interval)

    session.get_kline.assert_called_once()
    assert session.get_kline.call_args.kwargs["interval"] == code


def test_get_klines_rejects_unsupported_interval() -> None:
    adapter, session = make_adapter()
    with pytest.raises(ValueError, match="Unsupported"):
        adapter.get_klines("BTCUSDT", "bogus")
    session.get_kline.assert_not_called()
