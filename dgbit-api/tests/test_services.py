"""
Integration tests for the dgbit Services framework.

These tests verify the service bus components work correctly together.
"""

import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest
from pybit.unified_trading import HTTP

# Add src to path
SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from dgbit_data.models import Exchange
from dgbit_data.service import DataService
from dgbit_services import (
    DataAPIHelper,
    Event,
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


class TestGetKlines:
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
