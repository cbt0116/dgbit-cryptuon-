import json
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator
from tortoise import fields, models

from dgbit_core.trading import strategy_registry
from dgbit_data.adapters import BybitAdapter, Interval


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(str, Enum):
    BACKTEST = "backtest"
    DATA_SYNC = "data_sync"
    SIGNAL = "signal"


class Job(models.Model):
    """Job entity for tracking background tasks."""

    id: int = fields.IntField(pk=True, generated=True)
    uuid: str = fields.CharField(max_length=36, unique=True, index=True)
    job_type: str = fields.CharField(max_length=50)
    status: str = fields.CharField(max_length=20, default=JobStatus.PENDING.value)
    payload: str = fields.TextField()  # JSON string
    result: str | None = fields.TextField(null=True)  # JSON string
    error: str | None = fields.TextField(null=True)
    created_at: datetime = fields.DatetimeField(auto_now_add=True)
    updated_at: datetime = fields.DatetimeField(auto_now=True)
    started_at: datetime | None = fields.DatetimeField(null=True)
    completed_at: datetime | None = fields.DatetimeField(null=True)

    class Meta:
        table = "jobs"
        ordering = ["-created_at"]

    def mark_running(self) -> None:
        self.status = JobStatus.RUNNING.value
        self.started_at = datetime.now(UTC)

    def mark_complete(self, result: dict[str, Any]) -> None:
        self.status = JobStatus.COMPLETED.value
        self.result = json.dumps(result)
        self.completed_at = datetime.now(UTC)

    def mark_failed(self, reason: str) -> None:
        self.status = JobStatus.FAILED.value
        self.error = reason
        self.completed_at = datetime.now(UTC)


# Pydantic schemas for API
class JobCreateSchema(BaseModel):
    job_type: JobType
    payload: dict[str, Any]


class JobResponseSchema(BaseModel):
    id: int
    uuid: str
    job_type: str
    status: str
    payload: dict[str, Any]
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None

    class Config:
        from_attributes = True


class BacktestPayloadSchema(BaseModel):
    symbol: str = "BTCUSDT"
    interval: str = "1"
    limit: int = Field(default=1000, gt=0)
    initial_capital: float = Field(default=10000.0, gt=0, allow_inf_nan=False)
    transaction_fee: float = Field(default=0.001, ge=0, allow_inf_nan=False)
    strategy: str = "wavelet_reversal"
    strategy_params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("strategy")
    @classmethod
    def known_strategy(cls, name: str) -> str:
        if strategy_registry.get(name) is None:
            raise ValueError(f"Unknown strategy: {name}")
        return name

    @field_validator("interval")
    @classmethod
    def bybit_interval(cls, value: str) -> str:
        """Accept the dashboard's interval labels alongside native Bybit codes."""
        if value.isdecimal() or value in {"D", "W", "M"}:
            return value
        return BybitAdapter.INTERVAL_MAP[Interval(value)]


class BacktestResponseSchema(BaseModel):
    job_uuid: str
    symbol: str
    metrics: dict[str, Any]
    results: list[dict[str, Any]]
