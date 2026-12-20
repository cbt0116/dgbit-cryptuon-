"""Exercise event routing and API worker messages on process-local NNG sockets."""

import asyncio
import json
from unittest.mock import Mock
from uuid import uuid4

import pynng
import pytest

from dgbit_api.infra.messaging import NNGWorker
from dgbit_services import EventBus


async def test_event_bus_delivers_matching_events_over_nng():
    address = f"inproc://events-{uuid4()}"
    publisher = EventBus(address)
    subscriber = EventBus(address)
    received = asyncio.Queue()
    removed = Mock()
    subscriber.subscribe("job.*", received.put_nowait)
    subscriber.subscribe("job.completed", removed)
    subscriber.unsubscribe("job.completed", removed)

    # The first publish binds the socket. PUB can drop messages while SUB connects.
    publisher.publish_sync("service.ready", {})
    task = asyncio.create_task(subscriber.start())
    try:
        async with asyncio.timeout(3):
            while True:
                publisher.publish_sync("trade.entered", {"id": "other"})
                publisher.publish_sync("job.completed", {"job_id": "42"}, source="worker")
                try:
                    event = await asyncio.wait_for(received.get(), timeout=0.25)
                    break
                except TimeoutError:
                    continue
        assert event.event_type == "job.completed"
        assert event.data == {"job_id": "42"}
        assert event.source == "worker"
        removed.assert_not_called()
    finally:
        subscriber.stop()
        publisher.close()
        await asyncio.wait_for(task, timeout=2)


async def test_worker_round_trip_and_shutdown():
    address = f"inproc://worker-{uuid4()}"
    worker = NNGWorker(address)
    request = {"job_uuid": "42", "payload": {"symbol": "ETHUSDT"}}
    reply = {"job_uuid": "42", "metrics": {"total_trades": 3}}
    await worker.start()
    try:
        with pynng.Req0(dial=address, send_timeout=2000, recv_timeout=2000) as client:
            client.send(json.dumps(request).encode())
            assert await asyncio.wait_for(worker.recv(), timeout=2) == request
            await worker.send(reply)
            assert json.loads(client.recv()) == reply
    finally:
        await worker.close()
    with pytest.raises(RuntimeError, match="Worker not started"):
        await worker.recv()
    with pytest.raises(RuntimeError, match="Worker not started"):
        await worker.send(reply)
