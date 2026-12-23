import json
from datetime import UTC, datetime
from typing import Any

from loguru import logger
from tortoise.expressions import Q
from tortoise.functions import Count
from tortoise.transactions import in_transaction

from dgbit_api.db.models import Job, JobStatus, JobType
from dgbit_api.infra.job_events import notify


async def _transition(
    job_uuid: str, status: JobStatus, allowed: tuple[JobStatus, ...], **values: Any
) -> Job | None:
    """Save and notify only if the database accepted the transition."""
    async with in_transaction() as db:
        changed = await Job.filter(uuid=job_uuid, status__in=allowed).using_db(db).update(
            status=status.value, updated_at=datetime.now(UTC), **values,
        )
        if not changed:
            return None
        job = await Job.get(uuid=job_uuid).using_db(db)
    notify(job)
    return job


class JobService:
    """Async service for managing jobs with TortoiseORM."""

    @staticmethod
    async def create(job_type: JobType, payload: dict[str, Any]) -> Job:
        """Create a new job."""
        import uuid
        job = Job(
            uuid=str(uuid.uuid4()),
            job_type=job_type.value,
            payload=json.dumps(payload),
        )
        await job.save()
        notify(job)
        logger.info(f"Created job {job.uuid} of type {job_type.value}")
        return job

    @staticmethod
    async def get_by_uuid(uuid: str) -> Job | None:
        """Get a job by UUID."""
        return await Job.get_or_none(uuid=uuid)

    @staticmethod
    async def get_by_id(job_id: int) -> Job | None:
        """Get a job by ID."""
        return await Job.get_or_none(id=job_id)

    @staticmethod
    async def list_jobs(
        status: JobStatus | None = None,
        job_type: JobType | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        """List jobs with optional filters."""
        if offset >= 2**63:
            # There can be no matching row beyond the database's signed integer range.
            return []
        query = Q()
        if status:
            query &= Q(status=status.value)
        if job_type:
            query &= Q(job_type=job_type.value)

        return await Job.filter(query).limit(limit).offset(offset).order_by("-created_at", "-id")

    @staticmethod
    async def list_all(limit: int = 100) -> list[Job]:
        """List all jobs."""
        return await Job.all().limit(limit).order_by("-created_at")

    @staticmethod
    async def mark_running(job_uuid: str) -> Job | None:
        """Claim a pending job for execution."""
        return await _transition(
            job_uuid, JobStatus.RUNNING, (JobStatus.PENDING,), started_at=datetime.now(UTC)
        )

    @staticmethod
    async def mark_complete(job_uuid: str, result: dict[str, Any]) -> Job | None:
        """Mark a job as completed with results."""
        return await _transition(
            job_uuid, JobStatus.COMPLETED, (JobStatus.RUNNING,),
            result=json.dumps(result), completed_at=datetime.now(UTC),
        )

    @staticmethod
    async def mark_failed(job_uuid: str, reason: str) -> Job | None:
        """Mark a job as failed with error message."""
        return await _transition(
            job_uuid, JobStatus.FAILED, (JobStatus.RUNNING,),
            error=reason, completed_at=datetime.now(UTC),
        )

    @staticmethod
    async def mark_cancelled(job_uuid: str) -> Job | None:
        """Record cancellation without signalling the running worker."""
        return await _transition(
            job_uuid, JobStatus.CANCELLED, (JobStatus.PENDING, JobStatus.RUNNING)
        )

    @staticmethod
    async def pending_jobs() -> list[Job]:
        """Get all pending jobs."""
        return await Job.filter(status=JobStatus.PENDING.value).order_by("created_at")

    @staticmethod
    async def running_jobs() -> list[Job]:
        """Get all running jobs."""
        return await Job.filter(status=JobStatus.RUNNING.value)

    @staticmethod
    async def get_stats() -> dict[str, int]:
        """Get job statistics."""
        counts = dict(
            await Job.annotate(count=Count("id")).group_by("status").values_list("status", "count")
        )
        stats = {status.value: counts.get(status.value, 0) for status in JobStatus}
        return {"total": sum(counts.values()), **stats}
