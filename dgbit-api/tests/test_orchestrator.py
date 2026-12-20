"""Check dependency ordering with local coroutines in place of external services."""

import asyncio
import sys
from functools import partial
from types import SimpleNamespace

from dgbit_services.orchestrator import ServiceBusOrchestrator, ServiceConfig


async def test_dependencies_start_first_and_stop_last(monkeypatch):
    events = []

    async def serve(name):
        events.append(("start", name))
        try:
            await asyncio.Event().wait()
        finally:
            events.append(("stop", name))

    module = SimpleNamespace(data=partial(serve, "data"), strategy=partial(serve, "strategy"))
    monkeypatch.setitem(sys.modules, "local_services", module)
    orchestrator = ServiceBusOrchestrator(
        [
            ServiceConfig(
                "strategy", "local_services", "strategy", "inproc://s", depends_on=["data"]
            ),
            ServiceConfig("data", "local_services", "data", "inproc://d"),
        ]
    )
    try:
        await asyncio.wait_for(orchestrator.start_all(), timeout=5)
    finally:
        await orchestrator.stop_all()

    assert events == [
        ("start", "data"),
        ("start", "strategy"),
        ("stop", "strategy"),
        ("stop", "data"),
    ]
