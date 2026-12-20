import asyncio
import json
from typing import Any

import pynng
from loguru import logger

from dgbit_core.nng import arequest_reply


class NNGClient:
    """Async NNG request-reply client for API to worker communication."""

    def __init__(self, address: str, timeout_ms: int = 30000):
        self.address = address
        self.timeout_ms = timeout_ms

    async def connect(self) -> None:
        """Kept for compatibility. Each request opens its own socket."""

    async def send(self, message: dict[str, Any]) -> dict[str, Any]:
        """Send a message and wait for response."""
        # Concurrent jobs must not share a Req0 socket or consume each other's replies.
        data = json.dumps(message).encode("utf-8")
        reply = json.loads(await arequest_reply(self.address, data, self.timeout_ms))
        if not isinstance(reply, dict):
            raise ValueError("Expected a JSON object from the worker")
        return reply

    async def close(self) -> None:
        """Kept for compatibility. The request socket is already closed."""


class NNGWorker:
    """NNG reply socket for worker-side communication."""

    def __init__(self, address: str):
        self.address = address
        self._socket: pynng.Rep0 | None = None

    async def start(self) -> None:
        """Start listening for messages."""
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self._sync_listen)

    def _sync_listen(self) -> None:
        self._socket = pynng.Rep0(listen=self.address)
        logger.info(f"NNG worker listening on {self.address}")

    async def recv(self) -> dict[str, Any]:
        """Receive a message."""
        if self._socket is None:
            raise RuntimeError("Worker not started")

        loop = asyncio.get_event_loop()

        def _recv():
            message = self._socket.recv()
            return json.loads(message.decode("utf-8"))

        return await loop.run_in_executor(None, _recv)

    async def send(self, response: dict[str, Any]) -> None:
        """Send a response."""
        if self._socket is None:
            raise RuntimeError("Worker not started")

        loop = asyncio.get_event_loop()
        data = json.dumps(response).encode("utf-8")

        def _send():
            self._socket.send(data)

        await loop.run_in_executor(None, _send)

    async def close(self) -> None:
        """Close the socket."""
        if self._socket:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, self._socket.close)
            self._socket = None


# Global client instance
_api_client: NNGClient | None = None


def get_api_client() -> NNGClient:
    """Get the global API client."""
    global _api_client
    if _api_client is None:
        from dgbit_api.core.config import settings
        _api_client = NNGClient(settings.nng_command_address)
    return _api_client
