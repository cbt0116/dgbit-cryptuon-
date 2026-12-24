import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

from dgbit_api import main
from dgbit_api.api import routes
from dgbit_api.core.config import Settings
from dgbit_api.db import connection
from dgbit_api.db.models import JobType
from dgbit_api.infra.messaging import NNGClient
from dgbit_api.services.job_service import JobService

TEST_TOKEN = "local-unit-test-bearer-token"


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
        assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
        denied = await client.get("/", headers={"Origin": "https://untrusted.example"})
        assert "access-control-allow-origin" not in denied.headers

    async def test_cors_allows_dashboard_authorization_preflight(self, client):
        headers = {
            "Origin": "http://127.0.0.1:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
        }
        response = await client.options("/api/execution/balance", headers=headers)
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == headers["Origin"]
        response = await client.options(
            "/api/execution/balance", headers={**headers, "Origin": "https://untrusted.example"}
        )
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers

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


@pytest.mark.parametrize("origin", ["*", "https://*.example", "https://example.com/path"])
def test_cors_configuration_rejects_non_origin_values(origin):
    with pytest.raises(ValidationError, match="explicit HTTP"):
        Settings(api_cors_origins=[origin], _env_file=None)


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/orders"), ("GET", "/orders/order-id"), ("POST", "/orders"),
    ("DELETE", "/orders/order-id?symbol=BTCUSDT"), ("GET", "/positions"),
    ("POST", "/positions/close"), ("GET", "/balance"), ("GET", "/ping"),
])
def test_execution_requests_require_token_before_initializing_service(monkeypatch, method, path):
    monkeypatch.setattr(main.settings, "api_access_token", SecretStr(TEST_TOKEN))
    service = MagicMock()
    monkeypatch.setattr(routes, "get_execution_client", service)
    client = TestClient(main.app)
    for headers in ({}, {"Authorization": "Bearer invalid"}):
        response = client.request(method, f"/api/execution{path}", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    service.assert_not_called()


def test_execution_accepts_valid_token_and_fails_closed_without_one(monkeypatch):
    service = MagicMock()
    service.get_balance.return_value = {"success": True, "balance": {}}
    monkeypatch.setattr(routes, "get_execution_client", lambda: service)
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    monkeypatch.setattr(main.settings, "api_access_token", SecretStr(""))
    assert client.get("/api/execution/balance", headers=headers).status_code == 401
    service.get_balance.assert_not_called()
    monkeypatch.setattr(main.settings, "api_access_token", SecretStr(TEST_TOKEN))
    assert client.get("/api/execution/balance", headers=headers).json() == {
        "success": True, "balance": {},
    }
    service.get_balance.assert_called_once_with()


class TestDataSymbolsEndpoint:
    async def test_symbols_forward_exchange_and_filter_status(self, client, monkeypatch):
        from unittest.mock import Mock

        from dgbit_services.data import DataAPIHelper, DataServiceClient

        helper = DataAPIHelper()
        requested = []

        async def get_symbols(exchange):
            requested.append(exchange)
            return {
                "success": True,
                "data": {"symbols": [
                    {"symbol": "BTCUSDT", "status": "trading"},
                    {"symbol": "ETHUSDT", "status": "Trading"},
                    {"symbol": "SOLUSDT", "status": "suspended"},
                    {"symbol": "XRPUSDT"},
                ]},
            }

        mock_client = Mock(spec=DataServiceClient)
        mock_client.get_symbols = get_symbols
        helper._client = mock_client
        monkeypatch.setattr(routes, "get_data_api_helper", lambda: helper)

        response = await client.get("/api/data/symbols?exchange=binance")
        assert response.status_code == 200
        assert response.json() == {
            "exchange": "binance",
            "symbols": ["BTCUSDT", "ETHUSDT"],
            "count": 2,
        }
        assert requested == ["binance"]


@pytest.fixture
def websocket_client(monkeypatch):
    """Exercise the real app, with an isolated database and no external worker."""
    from dgbit_api import main
    from dgbit_api.api import routes
    from dgbit_api.db import connection
    from dgbit_api.infra import job_events

    monkeypatch.setattr(connection, "DATABASE_URL", "sqlite://:memory:")
    monkeypatch.setattr(main, "setup_logging", lambda **kwargs: None)
    monkeypatch.setattr(main.settings, "api_access_token", SecretStr(TEST_TOKEN))
    messages = asyncio.Queue()
    subscriber = MagicMock()
    subscriber.return_value.__enter__.return_value.arecv = messages.get
    monkeypatch.setattr(job_events.pynng, "Sub0", subscriber)
    worker = AsyncMock()
    monkeypatch.setattr(routes, "get_api_client", lambda: worker)
    with TestClient(main.app) as client:
        client.headers["Authorization"] = f"Bearer {TEST_TOKEN}"
        yield client, worker, messages
    assert not job_events._listeners


@pytest.mark.parametrize("endpoint", ["/api/ws/events", "/api/ws/jobs/target", "/api/ws/paper"])
def test_websocket_rejects_cross_origin_and_invalid_first_message(websocket_client, endpoint):
    client, _, _ = websocket_client
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(endpoint, headers={"Origin": "https://untrusted.example"}):
            pytest.fail("untrusted origin received a WebSocket upgrade")
    assert closed.value.code == 1008
    del client.headers["Authorization"]
    with client.websocket_connect(endpoint, headers={"Origin": "http://localhost:3000"}) as stream:
        stream.send_json({"type": "authenticate", "token": "invalid"})
        assert stream.receive() == {"type": "websocket.close", "code": 1008, "reason": ""}


def test_browser_websocket_authenticates_before_receiving_events(websocket_client):
    client, _, _ = websocket_client
    del client.headers["Authorization"]
    with client.websocket_connect("/api/ws/events", headers={"Origin": "http://localhost:3000"}) as stream:
        stream.send_json({"type": "authenticate", "token": TEST_TOKEN})
        assert stream.receive_json() == {"type": "authenticated"}
        stream.send_text("check")
        assert stream.receive_json() == {"type": "ping", "received": "check"}


@pytest.mark.parametrize("failed", [False, True])
def test_websocket_backtest_lifecycle(websocket_client, failed):
    from dgbit_api.services.job_service import JobService

    client, worker, _ = websocket_client

    async def dispatch(message):
        job_id = message["job_uuid"]
        await JobService.mark_running(job_id)
        if failed:
            await JobService.mark_failed(job_id, "No candles")
            return {"error": "No candles"}
        await JobService.mark_complete(job_id, {"trades": []})
        return {"job_uuid": job_id}

    worker.send.side_effect = dispatch
    with client.websocket_connect("/api/ws/events") as stream:
        response = client.post("/api/backtests", json={"strategy": "rsi"})
        assert response.status_code == 200
        job_id = response.json()["job_id"]
        final = "failed" if failed else "completed"
        # The ping also makes a missing event fail an assertion instead of hanging.
        stream.send_text("check")
        for name, status in [("created", "pending"), ("started", "running"), (final, final)]:
            event = stream.receive_json()
            assert event["type"] == f"job.{name}"
            assert event["timestamp"]
            assert event["payload"] == {"job_id": job_id, "job_type": "backtest", "status": status}
        assert stream.receive_json() == {"type": "ping", "received": "check"}
        assert client.get(f"/api/jobs/{job_id}").json()["status"] == final


def test_websocket_subscription_filters_other_jobs_and_disconnects(websocket_client):
    client, worker, _ = websocket_client
    worker.send.side_effect = TimeoutError("Unavailable")
    first = client.post("/api/backtests", json={}).json()["job_id"]
    with client.websocket_connect("/api/ws/events") as all_jobs:
        with client.websocket_connect(f"/api/ws/jobs/{first}") as one_job:
            assert one_job.receive_json()["job_uuid"] == first
            other = client.post("/api/backtests", json={}).json()["job_id"]
            assert client.post(f"/api/jobs/{other}/cancel").status_code == 200
            assert client.post(f"/api/jobs/{first}/cancel").status_code == 200
            all_jobs.send_text("check")
            for job_id, name in [(other, "created"), (other, "cancelled"), (first, "cancelled")]:
                event = all_jobs.receive_json()
                assert (event["payload"]["job_id"], event["type"]) == (job_id, f"job.{name}")
            one_job.send_text("check")
            assert one_job.receive_json() == event
            assert one_job.receive_json() == {"type": "ack", "job_uuid": first}
        assert all_jobs.receive_json()["type"] == "ping"


def test_websocket_keeps_latest_events_when_queue_is_full(websocket_client):
    from dgbit_api.db.models import Job
    from dgbit_api.infra.job_events import notify

    client, _, _ = websocket_client

    async def burst():
        # Fill the queue before the WebSocket writer gets another turn.
        for i in range(65):
            notify(Job(uuid=str(i), job_type="backtest", payload="{}"))

    with client.websocket_connect("/api/ws/events") as stream:
        client.portal.call(burst)
        stream.send_text("check")
        assert [stream.receive_json()["payload"]["job_id"] for _ in range(64)] == [
            str(i) for i in range(1, 65)
        ]
        assert stream.receive_json()["type"] == "ping"


def test_websocket_relays_worker_messages(websocket_client):
    from dgbit_services import Event

    client, _, messages = websocket_client
    payload = {"job_id": "target", "job_type": "backtest", "status": "completed"}

    async def deliver():
        await messages.put(b"invalid")
        await messages.put(Event("trade.entered", payload).to_bytes())
        await messages.put(Event("job.failed", payload).to_bytes())
        await messages.put(Event("job.completed", {**payload, "job_id": "other"}).to_bytes())
        await messages.put(Event("job.completed", {**payload, "result": "private"}).to_bytes())

    with client.websocket_connect("/api/ws/jobs/target") as stream:
        assert stream.receive_json()["type"] == "subscribed"
        client.portal.call(deliver)
        stream.send_text("check")
        event = stream.receive_json()
        assert event["type"] == "job.completed"
        assert event["payload"] == payload
        assert stream.receive_json()["type"] == "ack"


def test_dashboard_service_paths_match_api(websocket_client):
    from dgbit_api.main import app

    services = Path(__file__).resolve().parents[2] / "dgbit-ui" / "src" / "services"
    api = (services / "api.js").read_text(encoding="utf-8")
    base = re.search(r"""baseURL:\s*['"]([^'"]+)""", api)[1]
    paths = app.openapi()["paths"]
    routes = {
        (method, re.sub(r"\{[^}]+\}", "{}", route))
        for route, methods in paths.items() for method in methods
    }
    calls = re.findall(r"""api\.(get|put|post|delete|patch)\(['"`]([^'"`]+)""", api)
    assert calls
    for method, url in calls:
        path = re.sub(r"\$\{[^}]+\}", "{}", base + url)
        assert (method, path) in routes, f"{method.upper()} {path} missing from API"

    client, _, _ = websocket_client
    ws = (services / "websocket.js").read_text(encoding="utf-8")
    endpoint = re.search(r"""connect\(url = ['"]([^'"]+)""", ws)[1]
    with client.websocket_connect(endpoint) as stream:
        stream.send_text("test")
        assert stream.receive_json()["type"] == "ping"
