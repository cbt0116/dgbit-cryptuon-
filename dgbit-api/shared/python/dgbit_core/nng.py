"""
Request/reply over NNG for the service clients.

The data, strategy and execution services answer on ``pynng.Rep0`` sockets. Their clients send
one request and wait for one reply. This module is the one place that does that, with send and
receive timeouts, so a client either gets the reply bytes or a :class:`ServiceTimeout` that names
the address and the timeout.

``request_reply`` blocks. Async callers (the FastAPI routes) use ``arequest_reply``, which runs
the blocking call in a worker thread so the event loop keeps serving other requests.
"""

from __future__ import annotations

import asyncio

import pynng

DEFAULT_TIMEOUT_MS = 30_000


class ServiceTimeout(TimeoutError):
    """No reply arrived from a service within the timeout."""


def request_reply(address: str, data: bytes, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> bytes:
    """Send ``data`` to the ``Rep0`` socket at ``address`` and return its reply.

    A new ``Req0`` socket is opened for each request and closed afterwards, so a request that
    timed out leaves nothing behind for the next one. Raises :class:`ServiceTimeout` if the
    request cannot be sent or no reply arrives within ``timeout_ms`` (for example when nothing
    is listening at ``address``).
    """
    with pynng.Req0(send_timeout=timeout_ms, recv_timeout=timeout_ms) as sock:
        sock.dial(address, block=False)
        try:
            sock.send(data)
            return sock.recv()
        except pynng.Timeout as exc:
            raise ServiceTimeout(
                f"no reply from {address} within {timeout_ms} ms; is the service running?"
            ) from exc


async def arequest_reply(address: str, data: bytes, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> bytes:
    """Async variant of :func:`request_reply` that does not block the event loop."""
    return await asyncio.to_thread(request_reply, address, data, timeout_ms)
