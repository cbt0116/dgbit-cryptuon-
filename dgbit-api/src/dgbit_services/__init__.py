"""
dgbit Services - Core Service Framework

A comprehensive service bus framework using NNG for inter-process communication.

Architecture:
┌────────────────────────────────────────────────────────────────────────┐
│                           Service Bus                                   │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐ │
│  │                    Command Channel (REQ/REP)                     │ │
│  │  - Synchronous request/response                                   │ │
│  │  - Used for: API calls, Worker commands                          │ │
│  └──────────────────────────────────────────────────────────────────┘ │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐ │
│  │                    Event Channel (PUB/SUB)                       │ │
│  │  - Asynchronous event distribution                                │ │
│  │  - Used for: Real-time updates, Logging, Auditing                │ │
│  └──────────────────────────────────────────────────────────────────┘ │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐ │
│  │                    Job Channel (PUSH/PULL)                       │ │
│  │  - Work distribution to workers                                   │ │
│  │  - Used for: Backtest jobs, Data fetches                         │ │
│  └──────────────────────────────────────────────────────────────────┘ │
│                                                                        │
└────────────────────────────────────────────────────────────────────────┘
"""

from dgbit_services.base import (
    Event,
    EventPublisher,
    EventSubscriber,
    EventType,
    JobMessage,
    JobPublisher,
    JobStatus,
    Message,
    ServiceBase,
    ServiceClient,
    ServiceRegistry,
    ServiceType,
)
from dgbit_services.data import DataAPIHelper, DataServiceClient
from dgbit_services.events import EventBus, EventBusService
from dgbit_services.execution import (
    BybitAdapter,
    ExchangeAdapter,
    ExecutionClient,
    ExecutionConfig,
    ExecutionService,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    PositionSide,
    SimulatedAdapter,
    Trade,
)
from dgbit_services.jobs import Job, JobQueue, JobStore, JobWorker
from dgbit_services.strategy import (
    Signal,
    StrategyClient,
    StrategyConfig,
    StrategyInterface,
    StrategyMetrics,
    StrategyRegistry,
    StrategyService,
)

# =============================================================================
# Exports
# =============================================================================

__all__ = [
    # Enums
    "ServiceType",
    "JobStatus",
    "EventType",
    # Messages
    "Message",
    "Event",
    "JobMessage",
    # Service Base
    "ServiceBase",
    "ServiceClient",
    # Event Bus
    "EventPublisher",
    "EventSubscriber",
    "EventBus",
    "EventBusService",
    # Job Queue
    "Job",
    "JobQueue",
    "JobStore",
    "JobWorker",
    "JobPublisher",
    # Registry
    "ServiceRegistry",
    # Data Service
    "DataServiceClient",
    "DataAPIHelper",
    # Execution
    "OrderSide",
    "OrderType",
    "OrderStatus",
    "PositionSide",
    "Order",
    "Position",
    "Trade",
    "ExecutionConfig",
    "ExchangeAdapter",
    "BybitAdapter",
    "SimulatedAdapter",
    "ExecutionService",
    "ExecutionClient",
    # Strategy
    "StrategyConfig",
    "Signal",
    "StrategyMetrics",
    "StrategyInterface",
    "StrategyRegistry",
    "StrategyService",
    "StrategyClient",
]
