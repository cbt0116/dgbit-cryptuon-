"""
Integration tests for the dgbit Services framework.

These tests verify the service bus components work correctly together.
"""

import asyncio
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest
from pybit.unified_trading import HTTP

from dgbit_data.models import Exchange, Interval, ServiceRequest
from dgbit_data.service import DataService
from dgbit_services import (
    DataAPIHelper,
    Event,
    EventBus,
    EventPublisher,
    EventType,
    ExecutionConfig,
    ExecutionService,
    Job,
    JobMessage,
    JobPublisher,
    JobStatus,
    JobStore,
    Message,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    PositionSide,
    ServiceRegistry,
    ServiceType,
    Signal,
    SimulatedAdapter,
    StrategyConfig,
    StrategyRegistry,
    StrategyService,
    Trade,
)


class TestMessageProtocols:
    """Test message serialization/deserialization."""

    def test_message_serialization(self):
        """Test Message to/from bytes."""
        msg = Message(
            command="test_command",
            payload={"key": "value"},
            source="test",
        )
        bytes_data = msg.to_bytes()
        restored = Message.from_bytes(bytes_data)

        assert restored.command == msg.command
        assert restored.payload == msg.payload
        assert restored.source == msg.source
        assert restored.request_id == msg.request_id

    def test_event_serialization(self):
        """Test Event to/from bytes."""
        evt = Event(
            event_type="test.event",
            data={"key": "value"},
            source="test",
        )
        bytes_data = evt.to_bytes()
        restored = Event.from_bytes(bytes_data)

        assert restored.event_type == evt.event_type
        assert restored.data == evt.data
        assert restored.source == evt.source

    def test_job_message_serialization(self):
        """Test JobMessage to/from bytes."""
        job = JobMessage(
            job_id="test-123",
            job_type="backtest",
            payload={"config": {}},
        )
        bytes_data = job.to_bytes()
        restored = JobMessage.from_bytes(bytes_data)

        assert restored.job_id == job.job_id
        assert restored.job_type == job.job_type
        assert restored.payload == job.payload


class TestJobQueue:
    """Test JobQueue functionality."""

    def test_job_store_create_get(self):
        """Test Job creation and retrieval."""
        store = JobStore()
        job = Job(
            job_id="test-001",
            job_type="backtest",
            payload={"symbol": "BTCUSDT"},
        )
        store.create(job)

        retrieved = store.get("test-001")
        assert retrieved is not None
        assert retrieved.job_id == "test-001"
        assert retrieved.job_type == "backtest"

    def test_job_store_list_by_status(self):
        """Test listing jobs by status."""
        store = JobStore()

        # Create jobs with different statuses
        job1 = Job(job_id="j1", job_type="backtest", payload={})
        job1.status = JobStatus.PENDING
        store.create(job1)

        job2 = Job(job_id="j2", job_type="data", payload={})
        job2.status = JobStatus.RUNNING
        store.create(job2)

        pending = store.list_by_status(JobStatus.PENDING)
        assert len(pending) == 1
        assert pending[0].job_id == "j1"

        running = store.list_by_status(JobStatus.RUNNING)
        assert len(running) == 1
        assert running[0].job_id == "j2"

    def test_job_store_update_status(self):
        """Test job status updates."""
        from dataclasses import replace

        store = JobStore()
        job = Job(job_id="test-001", job_type="backtest", payload={})
        store.create(job)

        running = replace(job, status=JobStatus.RUNNING)
        store.update(running)
        assert store.get(job.job_id) == running
        assert store.list_by_status(JobStatus.PENDING) == []
        assert store.list_by_status(JobStatus.RUNNING) == [running]

    def test_queue_exhausts_retry_budget(self):
        from dgbit_services import JobQueue

        queue = JobQueue()
        job = queue.create_job("backtest", {"symbol": "BTCUSDT"}, max_retries=1)
        queue.mark_running(job.job_id, "worker-a")
        retry = queue.mark_failed(job.job_id, "Temporary failure")
        assert retry.status == JobStatus.PENDING
        assert retry.to_job_message().retry_count == 1

        queue.mark_running(job.job_id, "worker-b")
        queue.mark_failed(job.job_id, "Final failure")
        failed = queue.get_job(job.job_id)
        assert failed.status == JobStatus.FAILED
        assert failed.worker_id == "worker-b"
        assert failed.error == "Final failure"
        assert failed.retry_count == 1
        assert queue.cancel(job.job_id) is None


class TestExecutionModels:
    """Test execution service data models."""

    def test_order_creation(self):
        """Test Order model."""
        order = Order(
            order_id="ord-001",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=0.001,
        )

        assert order.order_id == "ord-001"
        assert order.symbol == "BTCUSDT"
        assert order.side == OrderSide.BUY
        assert order.status == OrderStatus.PENDING

    def test_order_to_dict(self):
        """Test Order serialization."""
        order = Order(
            order_id="ord-001",
            symbol="BTCUSDT",
            side=OrderSide.SELL,
            order_type=OrderType.LIMIT,
            quantity=0.01,
            price=50000.0,
        )
        data = order.to_dict()

        assert data["order_id"] == "ord-001"
        assert data["symbol"] == "BTCUSDT"
        assert data["side"] == "sell"
        assert data["price"] == 50000.0

    def test_position_creation(self):
        """Test Position model."""
        pos = Position(
            symbol="BTCUSDT",
            side=PositionSide.LONG,
            quantity=0.1,
            entry_price=45000.0,
        )

        assert pos.side == PositionSide.LONG
        assert pos.unrealized_pnl == 0.0

    def test_trade_creation(self):
        """Test Trade model."""
        trade = Trade(
            trade_id="trd-001",
            order_id="ord-001",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            quantity=0.001,
            price=45000.0,
            fee=45.0,
        )

        assert trade.trade_id == "trd-001"
        assert trade.fee == 45.0


class TestExecutionLimits:
    @pytest.fixture
    def publish(self, monkeypatch):
        publish = Mock()
        monkeypatch.setattr(EventBus, "publish_sync", publish)
        return publish

    @staticmethod
    def order(**overrides):
        return Message(command="create_order", payload={
            "symbol": "ETHUSDT", "side": "buy", "quantity": 0.5, **overrides,
        })

    @pytest.mark.parametrize("config", [
        {}, {"max_order_qty": {"BTCUSDT": 0.001}}, {"max_order_qty": {"ETHUSDT": 0.5}},
    ])
    async def test_market_quantity_reaches_simulator_unchanged(self, publish, config):
        service = ExecutionService(exchange="simulated", testnet=True, **config)
        assert isinstance(service._adapter, SimulatedAdapter)
        reply = await service.handle_command(self.order())
        assert reply["success"] is True
        assert reply["order"]["quantity"] == 0.5
        saved = await service._adapter.get_order(reply["order"]["order_id"], "ETHUSDT")
        assert saved.quantity == 0.5
        publish.assert_called_once()
        assert publish.call_args.args[1]["quantity"] == 0.5

    @pytest.mark.parametrize(("fields", "limit"), [
        ({"quantity": 0.51}, "max_order_qty"),
        ({"symbol": "ethusdt", "side": "sell", "quantity": 0.51}, "max_order_qty"),
        ({"order_type": "limit", "price": 201}, "max_order_notional"),
        ({}, "max_order_notional"),
        ({"order_type": "market", "price": 1}, "max_order_notional"),
        ({"order_type": "stop", "stop_price": 1}, "max_order_notional"),
    ])
    async def test_rejection_before_submission(self, publish, fields, limit):
        service = ExecutionService(
            exchange="simulated", testnet=True,
            max_order_qty={"ETHUSDT": 0.5}, max_order_notional=100,
        )
        request = self.order(**fields)
        reply = await service.handle_command(request)
        assert reply["success"] is False
        assert reply["status"] == reply["order"]["status"] == OrderStatus.REJECTED.value
        assert limit in reply["error"]
        assert reply["order"]["error"] == reply["error"]
        assert reply["order"]["quantity"] == request.payload["quantity"]
        assert service._adapter._orders == {}
        assert (await service.handle_command(Message(command="get_orders")))["count"] == 0
        publish.assert_not_called()

    @pytest.mark.parametrize("price", [0.1, 0.2])
    async def test_notional_below_or_at_decimal_boundary(self, publish, price):
        # A binary float product of 0.1 * 0.2 is slightly greater than 0.02.
        service = ExecutionService(
            exchange="simulated", testnet=True,
            max_order_qty={"ETHUSDT": 0.1}, max_order_notional=0.02,
        )
        reply = await service.handle_command(self.order(order_type="limit", quantity=0.1, price=price))
        assert reply["success"] is True
        assert reply["order"]["quantity"] == 0.1
        assert reply["order"]["price"] == price
        publish.assert_called_once()

    @pytest.mark.parametrize("field", ["quantity", "price"])
    @pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
    async def test_invalid_order_values_cannot_bypass_limits(self, publish, field, value):
        service = ExecutionService(exchange="simulated", testnet=True, max_order_notional=100)
        fields = {"order_type": "limit", "price": 100, field: value}
        reply = await service.handle_command(self.order(**fields))
        assert reply["status"] == OrderStatus.REJECTED.value
        assert field in reply["error"]
        json.dumps(reply, allow_nan=False)
        assert service._adapter._orders == {}
        publish.assert_not_called()

    @pytest.mark.parametrize("limit", [-1, float("nan"), float("inf"), True])
    def test_invalid_configuration(self, limit):
        with pytest.raises(ValueError, match="max_order_qty"):
            ExecutionConfig(testnet=True, max_order_qty={"ETHUSDT": limit})
        with pytest.raises(ValueError, match="max_order_notional"):
            ExecutionConfig(testnet=True, max_order_notional=limit)

    @pytest.mark.parametrize(("config", "limit"), [
        ({"max_order_qty": {"ETHUSDT": 0.5}}, "max_order_qty"),
        ({"max_order_notional": 1000}, "max_order_notional"),
    ])
    async def test_close_checks_all_orders_before_submission(self, publish, monkeypatch, config, limit):
        service = ExecutionService(exchange="simulated", testnet=True, **config)
        positions = [
            Position("ETHUSDT", PositionSide.LONG, 0.1, 200),
            Position("ETHUSDT", PositionSide.SHORT, 0.6, 200),
        ]
        monkeypatch.setattr(service._adapter, "get_positions", AsyncMock(return_value=positions))
        reply = await service.handle_command(Message("close_position", {"symbol": "ETHUSDT"}))
        assert reply["success"] is False
        assert limit in reply["error"]
        assert service._adapter._orders == {}
        publish.assert_not_called()

    async def test_close_within_limit_preserves_quantity(self, publish, monkeypatch):
        service = ExecutionService(
            exchange="simulated", testnet=True, max_order_qty={"ETHUSDT": 0.5},
        )
        position = Position("ETHUSDT", PositionSide.LONG, 0.5, 200)
        monkeypatch.setattr(service._adapter, "get_positions", AsyncMock(return_value=[position]))
        reply = await service.handle_command(Message("close_position", {"symbol": "ETHUSDT"}))
        assert reply["success"] is True
        orders = await service.handle_command(Message("get_orders"))
        assert orders["count"] == 1
        assert orders["orders"][0]["quantity"] == 0.5
        assert orders["orders"][0]["side"] == "sell"

    async def test_adapter_rejection_is_not_reported_as_creation(self, publish, monkeypatch):
        service = ExecutionService(exchange="simulated", testnet=True)

        async def reject(order):
            order.status = OrderStatus.REJECTED
            order.error = "Rejected by simulator"
            return order

        monkeypatch.setattr(service._adapter, "create_order", reject)
        reply = await service.handle_command(self.order())
        assert reply["success"] is False
        assert reply["error"] == "Rejected by simulator"
        assert (await service.handle_command(Message("get_orders")))["count"] == 0
        publish.assert_not_called()

    def test_rest_client_receives_rejection(self, publish, monkeypatch):
        from fastapi.testclient import TestClient

        from dgbit_api.main import app
        from dgbit_services import execution

        service = ExecutionService(exchange="simulated", testnet=True, max_order_notional=99)

        def round_trip(address, message, timeout_ms):
            result = asyncio.run(service.handle_command(Message.from_bytes(message)))
            return json.dumps(result, allow_nan=False).encode()

        monkeypatch.setattr(execution, "request_reply", round_trip)
        response = TestClient(app).post(
            "/api/execution/orders", json=self.order(order_type="limit", price=200).payload,
        )
        assert response.status_code == 200
        assert response.json()["status"] == OrderStatus.REJECTED.value
        assert "max_order_notional" in response.json()["error"]
        publish.assert_not_called()


class TestStrategyModels:
    """Test strategy service data models."""

    def test_strategy_config(self):
        """Test StrategyConfig model."""
        config = StrategyConfig(
            strategy_name="wavelet_reversal",
            parameters={"threshold": 0.7},
            capital=10000.0,
        )

        assert config.strategy_name == "wavelet_reversal"
        assert config.capital == 10000.0

    def test_signal_creation(self):
        """Test Signal model."""
        signal = Signal(
            strategy_name="wavelet_reversal",
            symbol="BTCUSDT",
            direction="long",
            confidence=0.85,
        )

        assert signal.direction == "long"
        assert signal.confidence == 0.85


@pytest.fixture
def strategy_candles():
    prices = list(range(100, 180))
    return pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=len(prices), freq="min"),
        "open": prices, "high": prices, "low": prices, "close": prices, "volume": 10.0,
    })


@pytest.fixture
def strategy_service(monkeypatch, strategy_candles):
    from dgbit_core.data.fetcher import BybitDataSource

    publish = Mock()
    monkeypatch.setattr(EventBus, "publish_sync", publish)
    source = Mock(spec=BybitDataSource)
    source.fetch_klines.return_value = strategy_candles
    service = StrategyService(data_source=source)
    return service, source, publish


class TestStrategyService:
    async def test_lists_core_strategies_without_fetching(self, strategy_service):
        from dgbit_core.trading import RSIStrategy

        service, source, publish = strategy_service
        result = await service.handle_command(Message(command="list_strategies"))
        assert result["success"]
        entries = {item["name"]: item for item in result["strategies"]}
        assert {"wavelet_reversal", "ma_crossover", "rsi", "bollinger_bands"} <= entries.keys()
        assert entries["rsi"]["parameters"] == RSIStrategy.metadata.parameters
        assert entries["rsi"]["version"] == RSIStrategy.metadata.version
        json.dumps(result)
        source.fetch_klines.assert_not_called()
        publish.assert_not_called()

    async def test_create_strategy_forwards_parameters_and_tracks_instance(self, strategy_service):
        service, source, publish = strategy_service
        registry = StrategyRegistry()
        service._strategy_registry = registry
        result = await service.handle_command(Message(
            command="create_strategy", payload={"strategy_name": "rsi", "parameters": {"period": 9}},
        ))
        assert result["success"], result
        assert registry.list_instances() == [result["instance_id"]]
        assert registry._instances[result["instance_id"]].period == 9
        source.fetch_klines.assert_not_called()
        publish.assert_not_called()

    @pytest.mark.parametrize("name", ["wavelet_reversal", "ma_crossover", "rsi", "bollinger_bands"])
    async def test_signal_matches_core_strategy(self, strategy_service, strategy_candles, name):
        from dgbit_core.trading import strategy_registry

        service, source, publish = strategy_service
        expected = strategy_registry.create(name)
        confidence = expected.generate_signal(strategy_candles)
        enter, _, direction = expected.should_enter(strategy_candles)
        response = await service.handle_command(Message(
            command="generate_signal", payload={"strategy_name": name, "symbol": "ETHUSDT"},
        ))

        assert response["success"], response
        signal = response["signal"]
        assert signal["strategy_name"] == name
        assert signal["symbol"] == "ETHUSDT"
        assert signal["confidence"] == pytest.approx(confidence)
        assert signal["direction"] == direction.value
        assert signal["should_enter"] is bool(enter)
        json.dumps(response, allow_nan=False)
        source.fetch_klines.assert_called_once_with(symbol="ETHUSDT", interval="1")
        if enter:
            publish.assert_called_once_with("trade.signal", {
                "strategy": name, "symbol": "ETHUSDT", "direction": direction.value,
                "confidence": signal["confidence"],
            }, source=service.name)
        else:
            publish.assert_not_called()

    async def test_strategy_decides_direction_and_entry(self, strategy_service, monkeypatch):
        from dgbit_core.trading import RSIStrategy, TradeDirection

        service, _, publish = strategy_service
        decide = Mock(side_effect=[
            (False, 0.9, TradeDirection.SHORT),
            (True, 0.8, TradeDirection.SHORT),
        ])
        monkeypatch.setattr(RSIStrategy, "should_enter", decide)
        message = Message(command="generate_signal", payload={"strategy_name": "rsi"})
        hold = await service.handle_command(message)
        assert hold["signal"]["should_enter"] is False
        publish.assert_not_called()
        entry = await service.handle_command(message)
        assert entry["signal"]["direction"] == "short"
        assert entry["signal"]["confidence"] == 0.8
        publish.assert_called_once_with("trade.signal", {
            "strategy": "rsi", "symbol": "BTCUSDT", "direction": "short", "confidence": 0.8,
        }, source=service.name)

    @pytest.mark.parametrize("problem", ["short_history", "missing_close"])
    async def test_incomplete_candles_cannot_trigger_ma_entry(self, strategy_service, problem):
        service, source, publish = strategy_service
        candles = source.fetch_klines.return_value
        if problem == "short_history":
            source.fetch_klines.return_value = candles.iloc[:3]
        else:
            candles.loc[candles.index[-1], "close"] = float("nan")
        response = await service.handle_command(Message(
            command="generate_signal", payload={"strategy_name": "ma_crossover"},
        ))
        assert response["success"] is False
        assert response["error"]
        publish.assert_not_called()

    @pytest.mark.parametrize("failure", ["unknown", "fetch", "empty", "strategy", "nan", "both"])
    async def test_signal_failure_publishes_nothing(self, strategy_service, monkeypatch, failure):
        from dgbit_core.trading import RSIStrategy, TradeDirection

        service, source, publish = strategy_service
        name = "rsi"
        if failure == "unknown":
            name = "not_registered"
        elif failure == "fetch":
            source.fetch_klines.side_effect = RuntimeError("Data unavailable")
        elif failure == "empty":
            source.fetch_klines.return_value = pd.DataFrame()
        elif failure == "strategy":
            monkeypatch.setattr(RSIStrategy, "should_enter", Mock(side_effect=ValueError("No signal")))
        elif failure == "nan":
            monkeypatch.setattr(RSIStrategy, "generate_signal", Mock(return_value=float("nan")))
        elif failure == "both":
            monkeypatch.setattr(RSIStrategy, "should_enter", Mock(return_value=(True, 0.8, TradeDirection.BOTH)))

        result = await service.handle_command(Message(
            command="generate_signal", payload={"strategy_name": name},
        ))
        assert result["success"] is False
        assert result["error"]
        assert "signal" not in result
        if failure == "unknown":
            source.fetch_klines.assert_not_called()
        else:
            source.fetch_klines.assert_called_once()
        publish.assert_not_called()

    async def test_default_source_fetches_public_candles(self, monkeypatch):
        session = Mock(spec=HTTP)
        session.get_kline.return_value = {"result": {"list": [
            [str(1700000000000 + i * 60000), "100", "100", "70", str(100 - i), "1", "100"]
            for i in reversed(range(30))
        ]}}
        http = Mock(return_value=session)
        monkeypatch.setenv("BYBIT_TESTNET", "true")
        monkeypatch.setattr("pybit.unified_trading.HTTP", http)
        publish = Mock()
        monkeypatch.setattr(EventBus, "publish_sync", publish)
        result = await StrategyService().handle_command(Message(
            command="generate_signal", payload={"strategy_name": "rsi"},
        ))
        assert result["success"], result
        assert result["signal"]["confidence"] == 1.0
        http.assert_called_once_with(testnet=True, api_key="", api_secret="")
        session.get_kline.assert_called_once_with(
            category="spot", symbol="BTCUSDT", interval="1", limit=1000,
        )
        publish.assert_called_once()

    def test_rest_signal_round_trip(self, strategy_service, strategy_candles, monkeypatch):
        from fastapi.testclient import TestClient

        from dgbit_api.main import app
        from dgbit_core.trading import strategy_registry
        from dgbit_services import strategy

        service, source, publish = strategy_service

        def round_trip(address, message, timeout_ms):
            result = asyncio.run(service.handle_command(Message.from_bytes(message)))
            return json.dumps(result, allow_nan=False).encode()

        monkeypatch.setattr(strategy, "request_reply", round_trip)
        response = TestClient(app).post("/api/strategies/ma_crossover/signal?symbol=ETHUSDT")
        assert response.status_code == 200
        signal = response.json()["signal"]
        expected = strategy_registry.create("ma_crossover").generate_signal(strategy_candles)
        assert signal["confidence"] == pytest.approx(expected)
        assert signal["should_enter"] is True
        source.fetch_klines.assert_called_once_with(symbol="ETHUSDT", interval="1")
        publish.assert_called_once()


class TestServiceRegistry:
    """Test ServiceRegistry functionality."""

    def setup_method(self):
        """Reset registry before each test."""
        ServiceRegistry._instance = None

    def test_registry_singleton(self):
        """Test registry is a singleton."""
        registry1 = ServiceRegistry()
        registry2 = ServiceRegistry()
        assert registry1 is registry2

    def test_register_unregister(self):
        """Test service registration."""
        registry = ServiceRegistry()

        mock_service = Mock()
        mock_service.name = "test_service"
        mock_service.service_type = ServiceType.DATA
        mock_service.addresses = {"cmd": "ipc:///tmp/test.ipc"}
        mock_service.health_check = Mock(return_value={"status": "ok"})

        registry.register(mock_service)

        # Verify registration
        info = registry.get("test_service", ServiceType.DATA)
        assert info is not None
        assert info["name"] == "test_service"
        assert info["type"] == "data"

        # Unregister
        registry.unregister("test_service", ServiceType.DATA)
        info = registry.get("test_service", ServiceType.DATA)
        assert info is None

    def test_list_by_type(self):
        """Test listing services by type."""
        registry = ServiceRegistry()

        for i in range(3):
            mock_service = Mock()
            mock_service.name = f"service_{i}"
            mock_service.service_type = ServiceType.DATA
            mock_service.addresses = {}
            mock_service.health_check = Mock(return_value={"status": "ok"})
            registry.register(mock_service)

        services = registry.list_by_type(ServiceType.DATA)
        assert len(services) == 3


class TestEnums:
    """Test enum values."""

    def test_service_type_values(self):
        """Test ServiceType enum values."""
        assert ServiceType.API.value == "api"
        assert ServiceType.DATA.value == "data"
        assert ServiceType.STRATEGY.value == "strategy"

    def test_job_status_values(self):
        """Test JobStatus enum values."""
        assert JobStatus.PENDING.value == "pending"
        assert JobStatus.RUNNING.value == "running"
        assert JobStatus.COMPLETED.value == "completed"

    def test_event_type_values(self):
        """Test EventType enum values."""
        assert EventType.JOB_CREATED.value == "job.created"
        assert EventType.TRADE_SIGNAL.value == "trade.signal"

    def test_order_side_values(self):
        """Test OrderSide enum values."""
        assert OrderSide.BUY.value == "buy"
        assert OrderSide.SELL.value == "sell"

    def test_position_side_values(self):
        """Test PositionSide enum values."""
        assert PositionSide.LONG.value == "long"
        assert PositionSide.SHORT.value == "short"


@pytest.fixture
def klines_service(tmp_path):
    service = DataService(cache_dir=str(tmp_path), testnet=True)
    session = Mock(spec=HTTP)
    service._get_adapter(Exchange.BYBIT)._session = session
    # Bybit returns the newest candle first.
    session.get_kline.return_value = {
        "result": {"list": [
            ["1735693200000", "11", "13", "10", "12", "3", "36"],
            ["1735689600000", "10", "12", "9", "11", "2", "22"],
        ]},
    }
    return service, session


def test_backfill_replace_existing_preserves_all_batches(klines_service, monkeypatch):
    service, session = klines_service
    monkeypatch.setattr("dgbit_data.service._BATCH_LIMIT", 1)
    start_ms = 1735689600000
    timestamps = [start_ms + hour * 3600000 for hour in range(3)]

    def get_kline(**kwargs):
        return {"result": {"list": [
            [str(ts), "10", "12", "9", "11", "2", "22"]
            for ts in [start_ms - 3600000, *timestamps]
            if kwargs["start"] <= ts <= kwargs["end"]
        ]}}

    session.get_kline.side_effect = get_kline
    request = {"symbol": "BTCUSDT", "exchange": "bybit", "interval": "60"}
    old_time = datetime.fromtimestamp((start_ms - 3600000) / 1000, tz=UTC)
    seeded = service.handle_backfill({
        **request, "start_time": old_time, "end_time": old_time,
    })
    assert seeded["success"], seeded
    assert seeded["data"]["total_records"] == 1

    expected = [datetime.fromtimestamp(ts / 1000, tz=UTC) for ts in timestamps]
    result = service.handle_backfill({
        **request, "start_time": expected[0], "end_time": expected[-1],
        "replace_existing": True,
    })
    assert result["success"], result
    assert result["data"]["batches"] == result["data"]["total_records"] == 3
    cached = service.cache_manager.get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    assert cached is not None
    assert [candle.timestamp for candle in cached.data] == expected


@pytest.mark.parametrize("has_previous", [False, True])
def test_replacement_backfill_keeps_cache_on_late_fetch_failure(
    klines_service, monkeypatch, tmp_path, has_previous
):
    service, session = klines_service
    monkeypatch.setattr("dgbit_data.service._BATCH_LIMIT", 1)
    start_ms = 1735689600000
    hour = 3600000

    def batch(timestamp):
        return {"result": {"list": [[str(timestamp), "10", "12", "9", "11", "2", "22"]]}}

    def at(timestamp):
        return datetime.fromtimestamp(timestamp / 1000, tz=UTC)

    request = {"symbol": "BTCUSDT", "exchange": "bybit", "interval": "60"}
    key = ("BTCUSDT", Exchange.BYBIT, Interval.H1)
    if has_previous:
        session.get_kline.return_value = batch(start_ms - hour)
        old_time = at(start_ms - hour)
        seeded = service.handle_backfill({
            **request, "start_time": old_time, "end_time": old_time,
        })
        assert seeded["success"], seeded

    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}
    replacement = {
        **request, "start_time": at(start_ms), "end_time": at(start_ms + hour),
        "replace_existing": True,
    }
    session.get_kline.reset_mock()
    session.get_kline.side_effect = [batch(start_ms), RuntimeError("Later batch unavailable")]
    failed = service.handle_backfill(replacement)
    assert not failed["success"]
    assert session.get_kline.call_count == 2
    assert {file.name: file.read_bytes() for file in tmp_path.iterdir()} == before
    assert service.cache_manager.get_status().total_files == int(has_previous)
    saved = service.cache_manager.get(*key)
    if has_previous:
        assert [candle.timestamp for candle in saved.data] == [old_time]
    else:
        assert saved is None

    session.get_kline.side_effect = [batch(start_ms), batch(start_ms + hour)]
    retry = service.handle_backfill(replacement)
    assert retry["success"], retry
    assert retry["data"]["total_records"] == retry["data"]["batches"] == 2
    expected = [at(start_ms), at(start_ms + hour)]
    saved = service.cache_manager.get(*key)
    assert [candle.timestamp for candle in saved.data] == expected
    info = service.cache_manager.get_info(*key)
    assert (info.start_time, info.end_time, info.record_count) == (*expected, 2)
    assert len(list(tmp_path.iterdir())) == 2


class TestGetKlines:
    def test_data_client_reads_and_clears_cached_candles(self, klines_service, monkeypatch):
        from dgbit_data import client
        from dgbit_data.models import DataSource, Interval

        service, session = klines_service
        # Keep both sides of the wire format and replace only the NNG transport.
        monkeypatch.setattr(
            client, "request_reply", lambda address, data, timeout: service.handle_message(data)
        )
        data = client.DataServiceClient()
        request = {
            "symbol": "BTCUSDT",
            "interval": "1h",
            "limit": 2,
            "start_time": datetime(2025, 1, 1, tzinfo=UTC),
            "end_time": datetime(2025, 1, 1, 1, tzinfo=UTC),
        }
        live = data.get_klines(**request)
        cached = data.get_klines(**request)
        assert live.source == DataSource.LIVE
        assert cached.source == DataSource.CACHE
        assert cached.data == live.data
        assert cached.interval == Interval.H1
        assert cached.start_time == request["start_time"]
        assert cached.end_time == request["end_time"]
        session.get_kline.assert_called_once()

        assert data.get_cache_status()["total_files"] == 1
        assert data.clear_cache() > 0
        assert data.get_cache_status()["total_files"] == 0

    def test_hourly_klines_round_trip_through_parquet(self, klines_service, tmp_path):
        service, session = klines_service
        payload = {"symbol": "BTCUSDT", "interval": "60"}
        result = service.handle_get_klines(payload)

        assert result["success"], result
        data = result["data"]
        assert data["exchange"] == "bybit"
        assert data["interval"] == "60"
        assert data["source"] == "live"
        assert data["count"] == 2
        assert [r["close"] for r in data["records"]] == [11.0, 12.0]
        assert datetime.fromisoformat(data["start_time"]) == datetime(2025, 1, 1, tzinfo=UTC)
        assert data["end_time"] == data["records"][-1]["timestamp"]
        assert (tmp_path / "bybit_BTCUSDT_60.parquet").is_file()

        cached = service.handle_get_klines(payload)
        assert cached == {"success": True, "data": {**data, "source": "cache"}}
        session.get_kline.assert_called_once_with(
            category="spot", symbol="BTCUSDT", interval="60", limit=1000,
        )

    @pytest.mark.parametrize(("alias", "code"), [
        ("1m", "1"), ("5m", "5"), ("15m", "15"), ("30m", "30"), ("1h", "60"),
        ("4h", "240"), ("1d", "D"), ("1w", "W"), ("1M", "M"),
    ])
    def test_interval_aliases_share_cache_with_native_codes(self, klines_service, alias, code):
        service, session = klines_service
        session.get_kline.return_value["result"]["list"].pop()
        payload = {"symbol": "BTCUSDT", "limit": 1}
        live = service.handle_get_klines({**payload, "interval": alias})
        assert live["success"], live
        assert live["data"]["interval"] == code
        assert live["data"]["count"] == 1
        cached = service.handle_get_klines({**payload, "interval": code})
        assert cached["data"]["source"] == "cache"
        assert cached["data"]["records"] == live["data"]["records"]
        session.get_kline.assert_called_once()
        assert session.get_kline.call_args.kwargs["interval"] == code

    def test_rejects_invalid_interval_before_fetching(self, klines_service):
        service, session = klines_service
        result = service.handle_get_klines({"symbol": "BTCUSDT", "interval": "3h"})
        assert not result["success"]
        assert "interval" in result["error"]
        session.get_kline.assert_not_called()

    def test_empty_response_does_not_write_cache(self, klines_service, tmp_path):
        service, session = klines_service
        session.get_kline.return_value = {"result": {"list": []}}
        result = service.handle_get_klines({"symbol": "BTCUSDT", "interval": "60"})
        assert not result["success"]
        assert "No candles" in result["error"]
        assert not list(tmp_path.glob("*.parquet"))

    def test_klines_cache_controls(self, klines_service, tmp_path):
        service, session = klines_service
        payload = {"symbol": "BTCUSDT", "interval": "60", "limit": 2}
        uncached = service.handle_get_klines({**payload, "use_cache": False})
        assert uncached["success"], uncached
        assert not list(tmp_path.glob("*.parquet"))
        assert service.handle_get_klines(payload)["success"]
        session.get_kline.return_value["result"]["list"][0][4] = "13"
        refreshed = service.handle_get_klines({**payload, "force_refresh": True})
        assert refreshed["data"]["source"] == "live"
        cached = service.handle_get_klines(payload)
        assert cached["data"]["records"][-1]["close"] == 13.0
        assert session.get_kline.call_count == 3

    def test_short_cache_does_not_satisfy_larger_request(self, klines_service):
        service, session = klines_service
        rows = session.get_kline.return_value["result"]["list"]
        session.get_kline.side_effect = [
            {"result": {"list": rows[:1]}},
            {"result": {"list": rows}},
        ]
        payload = {"symbol": "BTCUSDT", "interval": "60"}
        first = service.handle_get_klines({**payload, "limit": 1})
        assert first["data"]["count"] == 1
        larger = service.handle_get_klines({**payload, "limit": 2})
        assert larger["data"]["count"] == 2
        assert session.get_kline.call_count == 2

    def test_time_bounds_use_utc_for_both_adapter_and_cache(self, klines_service):
        service, session = klines_service
        payload = {
            "symbol": "BTCUSDT", "interval": "1h",
            "start_time": "2025-01-01T00:00:00",
            "end_time": "2025-01-01T09:00:00+08:00",
        }
        assert service.handle_get_klines(payload)["success"]
        cached = service.handle_get_klines(payload)
        assert cached["data"]["source"] == "cache"
        assert cached["data"]["count"] == 2
        session.get_kline.assert_called_once_with(
            category="spot", symbol="BTCUSDT", interval="60", limit=1000,
            start=1735689600000, end=1735693200000,
        )

    def test_rest_klines_through_service(self, klines_service, monkeypatch):
        from fastapi.testclient import TestClient

        from dgbit_api.main import app
        from dgbit_services import data

        service, session = klines_service

        # Keep both ends of the NNG protocol, replacing only the transport.
        async def round_trip(address, message, timeout_ms):
            return service.handle_message(message)

        monkeypatch.setattr(data, "arequest_reply", round_trip)
        client = TestClient(app)
        response = client.get("/api/data/klines?interval=1h")
        assert response.status_code == 200
        result = response.json()
        assert result["success"], result
        assert result["data"]["interval"] == "60"
        assert result["data"]["records"][0]["turnover"] == 22.0
        assert client.get("/api/data/klines").json()["data"]["source"] == "cache"
        assert client.get("/api/data/klines?interval=3h").status_code == 422
        session.get_kline.assert_called_once_with(
            category="spot", symbol="BTCUSDT", interval="60", limit=100,
        )


@pytest.fixture
def symbols_tickers_service(tmp_path):
    from dgbit_data.adapters.base import Symbol, Ticker

    service = DataService(cache_dir=str(tmp_path), testnet=True)
    adapter = Mock()
    adapter.get_symbols.return_value = [
        Symbol(symbol="BTCUSDT", base="BTC", quote="USDT"),
        Symbol(symbol="ETHUSDT", base="ETH", quote="USDT", status="suspended"),
    ]
    adapter.get_tickers.return_value = [
        Ticker(symbol="BTCUSDT", price=100.0, timestamp=datetime(2025, 1, 1, tzinfo=UTC)),
    ]
    service.adapters[Exchange.BYBIT] = adapter
    return service, adapter


class TestSymbolsAndTickers:
    """GET_SYMBOLS and GET_TICKERS must serialize adapter dataclasses over JSON."""

    @staticmethod
    def request(command, payload=None):
        return ServiceRequest(command=command, payload=payload or {}).model_dump_json().encode()

    def test_symbols_round_trip_through_service(self, symbols_tickers_service):
        service, adapter = symbols_tickers_service
        reply = json.loads(service.handle_message(
            self.request("GET_SYMBOLS", {"exchange": "bybit"}),
        ))
        assert reply["success"] is True
        assert reply["data"]["exchange"] == "bybit"
        assert reply["data"]["count"] == 2
        assert [s["symbol"] for s in reply["data"]["symbols"]] == ["BTCUSDT", "ETHUSDT"]
        assert reply["data"]["symbols"][0]["status"] == "trading"
        assert reply["data"]["symbols"][0]["precision"] == 8
        adapter.get_symbols.assert_called_once_with()

    def test_tickers_round_trip_through_service(self, symbols_tickers_service):
        service, adapter = symbols_tickers_service
        reply = json.loads(service.handle_message(
            self.request("GET_TICKERS", {"exchange": "bybit"}),
        ))
        assert reply["success"] is True
        assert reply["data"]["exchange"] == "bybit"
        assert reply["data"]["count"] == 1
        ticker = reply["data"]["tickers"][0]
        assert ticker["symbol"] == "BTCUSDT"
        assert ticker["price"] == 100.0
        assert datetime.fromisoformat(ticker["timestamp"]) == datetime(2025, 1, 1, tzinfo=UTC)
        adapter.get_tickers.assert_called_once_with()

    def test_empty_symbols_and_tickers_succeed(self, symbols_tickers_service):
        service, adapter = symbols_tickers_service
        adapter.get_symbols.return_value = []
        adapter.get_tickers.return_value = []
        for command, field in [("GET_SYMBOLS", "symbols"), ("GET_TICKERS", "tickers")]:
            reply = json.loads(service.handle_message(self.request(command)))
            assert reply["success"] is True
            assert reply["data"]["exchange"] == "bybit"
            assert reply["data"]["count"] == 0
            assert reply["data"][field] == []


class TestDataAPIHelper:
    """Test DataAPIHelper functionality."""

    def test_helper_creation(self):
        """Test helper creation."""
        helper = DataAPIHelper()
        assert helper._client is None

    def test_helper_with_client(self):
        """Test helper with custom client."""
        mock_client = Mock()
        helper = DataAPIHelper(client=mock_client)
        assert helper._client is mock_client


class TestEventPublisher:
    """Test EventPublisher functionality."""

    def test_publisher_creation(self):
        """Test publisher creation."""
        publisher = EventPublisher(address="ipc:///tmp/test_evt.ipc")
        assert publisher.address == "ipc:///tmp/test_evt.ipc"
        assert publisher._socket is None


class TestJobPublisher:
    """Test JobPublisher functionality."""

    def test_publisher_creation(self):
        """Test job publisher creation."""
        publisher = JobPublisher(address="ipc:///tmp/test_queue.ipc")
        assert publisher.address == "ipc:///tmp/test_queue.ipc"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
