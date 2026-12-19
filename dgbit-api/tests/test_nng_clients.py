"""Request/reply tests for the NNG service clients (issue #16).

Each test starts a small Rep0 server on an in-process (inproc://) address in a
background thread, so no service, network or exchange is involved.
"""

import asyncio
import itertools
import json
import threading
import time

import pynng
import pytest

from dgbit_api.db.models import Job
from dgbit_api.infra import job_events
from dgbit_api.infra.messaging import NNGClient
from dgbit_core.data.fetcher import DataServiceDataSource
from dgbit_core.nng import ServiceTimeout, arequest_reply, request_reply
from dgbit_data.client import DataServiceClient as DataLayerClient
from dgbit_services import Event
from dgbit_services.data import DataServiceClient
from dgbit_services.execution import ExecutionClient
from dgbit_services.strategy import StrategyClient

_ids = itertools.count()


def _address() -> str:
    return f"inproc://dgbit-test-{next(_ids)}"


class FakeService:
    """Answers each request with the command it received."""

    def __init__(self, address: str, data: object = None, requests: int = 1):
        self.address = address
        self.data = data
        self.requests = requests
        self.seen: list[dict] = []
        self._sock = pynng.Rep0(listen=address, recv_timeout=5000)
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self) -> None:
        for _ in range(self.requests):
            try:
                request = json.loads(self._sock.recv().decode("utf-8"))
            except (pynng.Timeout, pynng.Closed):
                return
            self.seen.append(request)
            reply = {"success": True, "command": request.get("command"), "data": self.data}
            self._sock.send(json.dumps(reply).encode("utf-8"))

    def __enter__(self) -> "FakeService":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._thread.join(timeout=5)
        self._sock.close()


def test_request_reply_returns_reply_bytes():
    address = _address()
    with FakeService(address) as service:
        reply = request_reply(address, json.dumps({"command": "ping"}).encode(), 2000)
    assert json.loads(reply)["command"] == "ping"
    assert service.seen == [{"command": "ping"}]


async def test_backtest_dispatch_keeps_concurrent_replies_separate():
    address = _address()
    client = NNGClient(address, timeout_ms=2000)
    with FakeService(address, requests=2):
        replies = await asyncio.gather(*(client.send({"command": job}) for job in ("a", "b")))
    assert [reply["command"] for reply in replies] == ["a", "b"]


async def test_worker_publishes_job_status_over_nng():
    address = _address()
    with job_events.publish_worker_events(address):
        with pynng.Sub0(dial=address, topics=b"", recv_timeout=50) as subscriber:
            job = Job(uuid="abc", job_type="backtest", payload="{}")
            job.mark_complete({"trades": []})
            # PUB drops messages until the subscription is established.
            async with asyncio.timeout(2):
                while True:
                    job_events.notify(job)
                    try:
                        event = Event.from_bytes(await subscriber.arecv())
                        break
                    except pynng.Timeout:
                        continue
            assert event.event_type == "job.completed"
            assert event.data == {"job_id": "abc", "job_type": "backtest", "status": "completed"}


@pytest.mark.anyio
async def test_arequest_reply_awaits_the_reply():
    address = _address()
    with FakeService(address):
        reply = await arequest_reply(address, json.dumps({"command": "ping"}).encode(), 2000)
    assert json.loads(reply)["command"] == "ping"


def test_no_listener_times_out_quickly():
    start = time.monotonic()
    with pytest.raises(ServiceTimeout, match="no reply from"):
        request_reply(_address(), b"{}", timeout_ms=200)
    assert time.monotonic() - start < 2


def test_strategy_client_round_trip():
    address = _address()
    with FakeService(address, data=[{"name": "rsi"}]):
        response = StrategyClient(address=address, timeout_ms=2000).list_strategies()
    assert response["command"] == "list_strategies"
    assert response["data"] == [{"name": "rsi"}]


def test_execution_client_round_trip():
    address = _address()
    with FakeService(address, data={"USDT": 100.0}):
        response = ExecutionClient(address=address, timeout_ms=2000).get_balance()
    assert response["command"] == "get_balance"
    assert response["data"] == {"USDT": 100.0}


@pytest.mark.anyio
async def test_service_data_client_round_trip():
    address = _address()
    with FakeService(address, data={"symbols": ["BTCUSDT"]}):
        response = await DataServiceClient(address=address, timeout_ms=2000).get_symbols()
    assert response["command"] == "GET_SYMBOLS"
    assert response["data"] == {"symbols": ["BTCUSDT"]}


def test_data_layer_client_round_trip():
    address = _address()
    with FakeService(address, data={"symbols": [{"symbol": "BTCUSDT"}]}) as service:
        symbols = DataLayerClient(address=address, timeout_ms=2000).get_symbols()
    assert symbols == [{"symbol": "BTCUSDT"}]
    assert service.seen[0]["command"] == "GET_SYMBOLS"


def test_data_source_round_trip():
    address = _address()
    with FakeService(address) as service:
        response = DataServiceDataSource(address=address, timeout_ms=2000)._send_request("PING")
    assert response["command"] == "PING"
    assert service.seen[0]["command"] == "PING"


@pytest.mark.parametrize(
    "client",
    [
        lambda a: StrategyClient(address=a, timeout_ms=200).list_strategies(),
        lambda a: ExecutionClient(address=a, timeout_ms=200).get_balance(),
        lambda a: DataLayerClient(address=a, timeout_ms=200).get_symbols(),
        lambda a: DataServiceDataSource(address=a, timeout_ms=200)._send_request("PING"),
    ],
    ids=["strategy", "execution", "data-layer", "data-source"],
)
def test_clients_time_out_without_a_service(client):
    start = time.monotonic()
    with pytest.raises(ServiceTimeout):
        client(_address())
    assert time.monotonic() - start < 2
