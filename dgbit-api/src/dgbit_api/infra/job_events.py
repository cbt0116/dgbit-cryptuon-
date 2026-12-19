"""Live job status notifications between the API, worker and WebSocket clients."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import UTC, datetime

import pynng
from loguru import logger
from pydantic import BaseModel

from dgbit_api.db.models import Job, JobStatus, JobType
from dgbit_services import Event, EventPublisher, EventType

_EVENT_TYPES = {
    JobStatus.PENDING: EventType.JOB_CREATED,
    JobStatus.RUNNING: EventType.JOB_STARTED,
    JobStatus.COMPLETED: EventType.JOB_COMPLETED,
    JobStatus.FAILED: EventType.JOB_FAILED,
    JobStatus.CANCELLED: EventType.JOB_CANCELLED,
}


class JobUpdate(BaseModel):
    """Only expose identifiers and status. Results stay on the job endpoint."""

    job_id: str
    job_type: JobType
    status: JobStatus

    def event(self) -> Event:
        return Event(
            event_type=_EVENT_TYPES[self.status].value,
            data=self.model_dump(mode="json"),
            timestamp=datetime.now(UTC),
            source="JobService",
        )


_listeners: set[Callable[[Event], None]] = set()


@contextmanager
def subscribe(listener: Callable[[Event], None]) -> Iterator[None]:
    _listeners.add(listener)
    try:
        yield
    finally:
        _listeners.discard(listener)


def _dispatch(event: Event) -> None:
    for listener in tuple(_listeners):
        try:
            listener(event)
        except Exception as exc:
            # A notification failure must not change a saved job's outcome.
            logger.warning("Could not deliver {}: {}", event.event_type, exc)


def notify(job: Job) -> None:
    try:
        update = JobUpdate(job_id=job.uuid, job_type=JobType(job.job_type), status=JobStatus(job.status))
    except ValueError:
        logger.warning("Skipping invalid status notification for job {}", job.uuid)
        return
    _dispatch(update.event())


@contextmanager
def publish_worker_events(address: str) -> Iterator[None]:
    """Bind before the worker accepts its first request."""
    publisher = EventPublisher(address)
    try:
        publisher.connect()
    except pynng.NNGException as exc:
        logger.warning("Worker job events unavailable: {}", exc)
        yield
        return
    try:
        with subscribe(publisher.publish):
            yield
    finally:
        publisher.close()


async def _relay(socket: pynng.Sub0) -> None:
    while True:
        message = await socket.arecv()
        try:
            raw = json.loads(message)
            if raw["event_type"] not in _EVENT_TYPES.values():
                continue
            # Rebuild from the allowlisted fields, never forward arbitrary bus data.
            event = JobUpdate.model_validate(raw["data"]).event()
            if event.event_type == raw["event_type"]:
                _dispatch(event)
        except (KeyError, TypeError, ValueError):
            logger.warning("Ignoring invalid worker job event")


@asynccontextmanager
async def receive_worker_events(address: str) -> AsyncIterator[None]:
    """One subscriber per API process. The worker can start after the API."""
    try:
        subscriber = pynng.Sub0(dial=address, block_on_dial=False, topics=b"")
    except pynng.NNGException as exc:
        logger.warning("Worker job events unavailable: {}", exc)
        yield
        return
    with subscriber as socket:
        task = asyncio.create_task(_relay(socket))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
