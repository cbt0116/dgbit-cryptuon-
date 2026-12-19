
import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from dgbit_api import main
from dgbit_api.api import routes
from dgbit_api.db import connection
from dgbit_api.db.models import JobType
from dgbit_api.infra.messaging import NNGClient
from dgbit_api.services.job_service import JobService


@pytest.fixture
async def client(monkeypatch):
    """Exercise the real router, middleware and lifespan in the database context."""
    monkeypatch.setattr(connection, "DATABASE_URL", "sqlite://:memory:")
    monkeypatch.setattr(main, "setup_logging", lambda **kwargs: None)
    monkeypatch.setattr(main.settings, "nng_event_address", "inproc://test-api-events")
    transport = ASGITransport(app=main.app, raise_app_exceptions=False)
    async with main.app.router.lifespan_context(main.app):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture
def worker(monkeypatch):
    from unittest.mock import AsyncMock

    dispatch = AsyncMock(spec=NNGClient)
    monkeypatch.setattr(routes, "get_api_client", lambda: dispatch)
    return dispatch


class TestHealthEndpoint:
    async def test_root_and_cors(self, client):
        response = await client.get("/", headers={"Origin": "http://localhost:3000"})
        assert response.status_code == 200
        assert response.json() == {
            "message": f"{main.app.title} is running",
            "version": main.app.version,
        }
        assert response.headers["access-control-allow-origin"] == "*"

    async def test_health_reports_database_stats(self, client):
        response = await client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["stats"]["total"] == 0

    async def test_unhandled_error_hides_internal_details(self, client, monkeypatch):
        async def unavailable():
            raise RuntimeError("Database disconnected")

        monkeypatch.setattr(JobService, "get_stats", unavailable)
        response = await client.get("/api/health")
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error"}


class TestBacktestEndpoint:
    async def test_invalid_limit_never_creates_a_job(self, client, worker):
        response = await client.post("/api/backtests", json={"limit": 0})
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", "limit"]
        worker.send.assert_not_awaited()
        assert await JobService.list_all() == []

    async def test_stored_result_and_job_filters(self, client, worker):
        async def complete(message):
            uuid = message["job_uuid"]
            await JobService.mark_running(uuid)
            await JobService.mark_complete(uuid, {"trades": []})
            return {"job_uuid": uuid}

        worker.send.side_effect = complete
        payload = {
            "symbol": "ETHUSDT",
            "interval": "1h",
            "limit": 100,
            "initial_capital": 2500,
            "transaction_fee": 0.002,
        }
        response = await client.post("/api/backtests", json=payload)
        assert response.status_code == 200
        assert response.json()["status"] == "completed"
        uuid = response.json()["job_id"]
        job = await client.get(f"/api/jobs/{uuid}")
        assert job.status_code == 200
        assert job.json()["result"] == {"trades": []}
        assert job.json()["payload"] == worker.send.call_args.args[0]["payload"]
        assert job.json()["payload"]["interval"] == "60"

        await JobService.create(JobType.DATA_SYNC, {})
        filtered = await client.get("/api/jobs?status=completed&job_type=backtest")
        assert filtered.status_code == 200
        assert filtered.json() == [job.json()]
        assert (await client.post(f"/api/jobs/{uuid}/cancel")).status_code == 400

    async def test_dispatch_failure_leaves_cancellable_job(self, client, worker):
        worker.send.side_effect = TimeoutError("worker unavailable")
        response = await client.post("/api/backtests", json={})
        assert response.status_code == 200
        assert response.json()["status"] == "pending"
        assert "warning" in response.json()
        uuid = response.json()["job_id"]
        assert [job.uuid for job in await JobService.pending_jobs()] == [uuid]

        cancelled = await client.post(f"/api/jobs/{uuid}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json() == {"job_id": uuid, "status": "cancelled"}
        assert (await client.get(f"/api/jobs/{uuid}")).json()["status"] == "cancelled"


class TestJobsEndpoint:
    async def test_job_failure_persists_and_updates_stats(self, client):
        job = await JobService.create(JobType.BACKTEST, {"symbol": "BTCUSDT"})
        await JobService.mark_running(job.uuid)
        assert [item.uuid for item in await JobService.running_jobs()] == [job.uuid]
        await JobService.mark_failed(job.uuid, "No candles")
        saved = await JobService.get_by_id(job.id)
        assert saved.error == "No candles"
        assert saved.started_at is not None and saved.completed_at is not None
        stats = await client.get("/api/jobs/stats")
        assert stats.status_code == 200
        assert stats.json() == {"total": 1, "pending": 0, "running": 0, "completed": 0, "failed": 1}

    async def test_missing_job_returns_404(self, client):
        assert (await client.get("/api/jobs/missing")).status_code == 404
        assert (await client.post("/api/jobs/missing/cancel")).status_code == 404


class TestStrategyEndpointsOnMainApp:
    """Strategy routes on the real app, with the strategy service client mocked."""

    def test_list_strategies(self, monkeypatch):
        from unittest.mock import Mock

        from dgbit_api.api import routes
        from dgbit_api.main import app
        from dgbit_services.strategy import StrategyClient

        strategy_client = Mock(spec=StrategyClient)
        strategy_client.list_strategies.return_value = {"success": True, "data": [{"name": "rsi"}]}
        monkeypatch.setattr(routes, "_strategy_client", strategy_client)

        # No `with` block, so the lifespan (database start-up) does not run.
        response = TestClient(app).get("/api/strategies")

        assert response.status_code == 200
        assert response.json() == {"success": True, "data": [{"name": "rsi"}]}
        strategy_client.list_strategies.assert_called_once_with()
