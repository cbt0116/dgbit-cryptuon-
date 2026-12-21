"""Exercise the paper WebSocket without Bybit, a worker or a database."""

import asyncio
import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from pydantic import SecretStr

from dgbit_api.api import paper
from dgbit_api.core.config import settings
from dgbit_api.main import app


def message(**kwargs):
    fields = {
        "event_type": "trade.entered",
        "source": "paper",
        "timestamp": "2025-02-01T12:00:00Z",
        "data": {
            "symbol": "BTCUSDT",
            "side": "long",
            "price": 100.0,
            "quantity": 2,
            "capital": 999.8,
            "fee": 0.2,
            "exit_type": None,
            "extra": "private",
        },
        "extra": "private",
    }
    fields.update(kwargs)
    return json.dumps(fields).encode()


def test_paper_socket_filters_and_closes(monkeypatch):
    monkeypatch.setattr(settings, "api_access_token", SecretStr("unit-test-token"))
    data = json.loads(message())["data"]
    exit_data = dict(data, exit_type="stop_loss", price=99)
    frames = iter(
        [
            b"bad json",
            message(source="worker"),
            message(event_type="job.created"),
            message(data=dict(data, quantity=0)),
            message(data=dict(data, capital=float("inf"))),
            message(event_type="trade.exited"),
            message(data=exit_data),
            message(),
            message(event_type="trade.exited", data=exit_data),
        ]
    )

    async def receive():
        raw = next(frames, None)
        if raw is not None:
            return raw
        await asyncio.sleep(3)
        raise AssertionError("Expected client shutdown")

    factory = MagicMock()
    socket = factory.return_value
    socket.__enter__.return_value.arecv = receive
    monkeypatch.setattr(paper.pynng, "Sub0", factory)
    with TestClient(app).websocket_connect(
        "/api/ws/paper", headers={"Authorization": "Bearer unit-test-token"}
    ) as client:
        client.send_text("untrusted input")
        opened = client.receive_json()
        closed = client.receive_json()
        assert opened["source"] == "paper" and opened["event_type"] == "trade.entered"
        assert closed["event_type"] == "trade.exited"
        assert closed["data"]["exit_type"] == "stop_loss"
        assert "private" not in json.dumps([opened, closed])
    assert factory.call_args.kwargs["dial"] == "tcp://127.0.0.1:15631"
    socket.__exit__.assert_called_once()


def test_quiet_disconnect(monkeypatch):
    monkeypatch.setattr(settings, "api_access_token", SecretStr("unit-test-token"))
    factory = MagicMock()
    factory.return_value.__enter__.return_value.arecv = asyncio.Event().wait
    monkeypatch.setattr(paper.pynng, "Sub0", factory)
    with TestClient(app).websocket_connect(
        "/api/ws/paper", headers={"Authorization": "Bearer unit-test-token"}
    ):
        pass
    factory.return_value.__exit__.assert_called_once()
