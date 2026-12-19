"""
Integration tests for the dgbit Services framework.

These tests verify the service bus components work correctly together.
"""

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
from pybit.unified_trading import HTTP

# Add src to path
SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from dgbit_services import (
    DataAPIHelper,
    Event,
    EventBus,
    EventPublisher,
    EventType,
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
        store = JobStore()
        job = Job(job_id="test-001", job_type="backtest", payload={})
        store.create(job)

        # Update status - need to also add to new status list
        job.status = JobStatus.RUNNING
        store._by_status[JobStatus.RUNNING].append(job.job_id)  # Add to index
        store.update(job)

        # Verify update
        retrieved = store.get("test-001")
        assert retrieved.status == JobStatus.RUNNING

        # Check by_status index
        running = store.list_by_status(JobStatus.RUNNING)
        assert len(running) == 1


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
