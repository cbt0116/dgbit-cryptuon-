"""Offline backtest request and worker tests."""

import asyncio
import json
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pybit.unified_trading import HTTP

from dgbit_api.api import routes
from dgbit_api.db import connection
from dgbit_api.db.models import JobType
from dgbit_api.infra.job_events import subscribe
from dgbit_api.main import app
from dgbit_api.services.job_service import JobService
from dgbit_api.workers import backtest_runner as worker
from dgbit_core.data.data_fetcher import BybitDataFetcher
from dgbit_core.trading import RSIStrategy, WaveletReversalStrategy


@pytest.fixture
def fetcher():
    source = Mock(spec=BybitDataFetcher)
    # Falling closes give RSI an entry. The next high reaches the target.
    prices = [float(100 - i) for i in range(20)]
    source.get_kline_data.return_value = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=20, freq="h"),
        "open": prices, "high": 110.0, "low": prices, "close": prices, "volume": 10.0,
    })
    return source


def test_backtest_jobs_apply_settings_independently(fetcher, monkeypatch):
    strategies = []
    run = worker.Backtester.run

    def record_strategy(self, data):
        strategies.append(self.strategy)
        return run(self, data)

    monkeypatch.setattr(worker.Backtester, "run", record_strategy)
    payload = {
        "symbol": "ETHUSDT", "interval": "60", "limit": 20,
        "strategy": "rsi", "strategy_params": {
            "period": 2, "take_profit_pct": 0.05, "stop_loss_pct": 0.1,
        },
        "initial_capital": 2500, "transaction_fee": 0.01,
    }
    result = worker.run_backtest_job(payload, fetcher)
    fetcher.get_kline_data.assert_called_once_with("ETHUSDT", interval="60", limit=20)
    assert isinstance(strategies[0], RSIStrategy)
    assert strategies[0].period == 2
    assert result["initial_capital"] == 2500
    assert result["trades"][0]["symbol"] == "ETHUSDT"
    assert result["trades"][0]["capital"] == 2475  # entry fee debited immediately
    assert result["trades"][0]["fee"] == 25
    assert result["trades"][0]["side"] == "long"
    assert result["trades"][1]["exit_type"] == "take_profit"
    assert result["trades"][1]["pnl_pct"] == pytest.approx(2.95)  # exit costs 1% of 105%
    assert result["metrics"]["profit_factor"] is None
    json.dumps(result, allow_nan=False)

    default = worker.run_backtest_job({"symbol": "BTCUSDT"}, fetcher)
    assert isinstance(strategies[1], WaveletReversalStrategy)
    assert default["metrics"]["final_capital"] == 10000
    assert default["trades"] == []
    assert "symbol" not in fetcher.get_kline_data.return_value


@pytest.mark.parametrize(("kwargs", "expected"), [
    ({"limit": 31}, 31),
    ({"limit": 1500}, 1000),
    ({"lookback_hours": 2}, 120),
    ({"lookback_hours": 2, "limit": 180}, 180),
])
def test_public_backtest_fetcher_respects_limit(monkeypatch, kwargs, expected):
    session = Mock(spec=HTTP)
    session.get_kline.return_value = {"result": {"list": [
        ["1700000000000", "1", "1", "1", "1", "1", "1"],
    ]}}
    monkeypatch.setattr("pybit.unified_trading.HTTP", Mock(return_value=session))
    BybitDataFetcher(testnet=True).get_kline_data("BTCUSDT", interval="15", **kwargs)
    session.get_kline.assert_called_once_with(
        category="spot", symbol="BTCUSDT", interval="15", limit=expected,
    )


@pytest.mark.parametrize(("field", "value"), [
    ("strategy", "not_registered"), ("initial_capital", 0), ("transaction_fee", -0.1), ("limit", 0),
])
def test_invalid_backtest_rejected_before_dispatch(monkeypatch, field, value):
    create = AsyncMock()
    monkeypatch.setattr(routes.JobService, "create", create)
    monkeypatch.setattr(routes, "get_api_client", AsyncMock)
    response = TestClient(app).post("/api/backtests", json={field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    create.assert_not_awaited()


@pytest.mark.parametrize("failed", [False, True])
def test_backtest_dispatch_preserves_worker_status(monkeypatch, failed):
    jobs = Mock(
        create=AsyncMock(return_value=SimpleNamespace(uuid="job1", status="pending")),
        get_by_uuid=AsyncMock(return_value=SimpleNamespace(
            uuid="job1", status="failed" if failed else "completed",
            error="No candles" if failed else None,
        )),
        mark_running=AsyncMock(),
    )
    reply = {"error": "No candles"} if failed else {"job_uuid": "job1", "metrics": {}, "trades": []}
    client = AsyncMock()
    client.send.return_value = reply
    monkeypatch.setattr(routes, "JobService", jobs)
    monkeypatch.setattr(routes, "get_api_client", lambda: client)
    payload = {
        "symbol": "ETHUSDT", "interval": "1h", "limit": 150,
        "initial_capital": 5000, "transaction_fee": 0.0,
        "strategy": "rsi", "strategy_params": {"period": 8},
    }
    response = TestClient(app).post("/api/backtests", json=payload)
    assert response.status_code == 200
    expected = {**payload, "interval": "60"}
    assert jobs.create.await_args.args[1] == expected
    client.send.assert_awaited_once_with({"job_uuid": "job1", "payload": expected})
    assert response.json()["status"] == ("failed" if failed else "completed")
    jobs.mark_running.assert_not_awaited()


async def test_worker_completes_backtest_without_keys(monkeypatch, fetcher):
    settings = SimpleNamespace(
        bybit_testnet=True, bybit_api_key="", bybit_api_secret="", nng_command_address="inproc://test",
        default_symbol="BTCUSDT", default_interval="1",
    )
    socket = AsyncMock()
    socket.recv.side_effect = [
        {"job_uuid": "job1", "payload": {"symbol": "ETHUSDT", "interval": "15", "limit": 20}},
        asyncio.CancelledError,
    ]
    jobs = AsyncMock()
    constructor = Mock(return_value=fetcher)
    monkeypatch.setattr(worker, "settings", settings)
    monkeypatch.setattr(worker, "init_db", AsyncMock())
    monkeypatch.setattr(worker, "close_db", AsyncMock())
    monkeypatch.setattr(worker, "NNGWorker", Mock(return_value=socket))
    monkeypatch.setattr(worker, "JobService", jobs)
    monkeypatch.setattr(worker, "BybitDataFetcher", constructor)
    await worker.run_backtest_worker()
    constructor.assert_called_once_with(testnet=True)
    fetcher.get_kline_data.assert_called_once_with("ETHUSDT", interval="15", limit=20)
    jobs.mark_running.assert_awaited_once_with("job1")
    jobs.mark_failed.assert_not_awaited()
    response = socket.send.await_args.args[0]
    assert response["job_uuid"] == "job1"
    jobs.mark_complete.assert_awaited_once_with("job1", response)


@pytest.mark.parametrize("outcome", ["before_pickup", "late_success", "late_failure"])
async def test_worker_preserves_cancellation(monkeypatch, fetcher, outcome):
    monkeypatch.setattr(connection, "DATABASE_URL", "sqlite://:memory:")
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    resume = Event()

    def calculate(payload, source):
        loop.call_soon_threadsafe(started.set)
        if not resume.wait(timeout=10):
            raise AssertionError("Test did not release calculation")
        if outcome == "late_failure":
            raise RuntimeError("Late failure")
        return {"metrics": {}, "trades": []}

    run = Mock(side_effect=calculate)
    monkeypatch.setattr(worker, "run_backtest_job", run)
    events = []
    async with connection.get_db():
        job = await JobService.create(JobType.BACKTEST, {})
        message = {"job_uuid": job.uuid, "payload": {}}
        with subscribe(events.append):
            if outcome == "before_pickup":
                assert await JobService.mark_cancelled(job.uuid)
                response = await worker._process_job(message, fetcher)
                run.assert_not_called()
            else:
                running = asyncio.create_task(worker._process_job(message, fetcher))
                try:
                    await asyncio.wait_for(started.wait(), timeout=5)
                    assert await JobService.mark_cancelled(job.uuid)
                finally:
                    resume.set()
                    response = await asyncio.wait_for(running, timeout=5)
                run.assert_called_once()

        saved = await JobService.get_by_uuid(job.uuid)
        assert saved.status == "cancelled"
        assert saved.result is saved.error is saved.completed_at is None
        assert response == {"job_uuid": job.uuid, "status": "cancelled"}
        expected = [] if outcome == "before_pickup" else ["job.started"]
        assert [event.event_type for event in events] == [*expected, "job.cancelled"]
