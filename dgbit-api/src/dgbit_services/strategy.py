"""
Strategy Service - Pluggable strategy execution via NNG

Provides:
- Strategy registry for dynamic loading
- Signal generation via REQ/REP
- Strategy backtesting interface
- Performance metrics
"""

import asyncio
import json
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Add parent to path
SRC_DIR = Path(__file__).parent.parent.parent
sys.path.insert(0, str(SRC_DIR))

import numpy as np
import pynng
from loguru import logger

from dgbit_core.data.fetcher import BybitDataSource, DataSource
from dgbit_core.nng import DEFAULT_TIMEOUT_MS, request_reply
from dgbit_core.trading.examples import MACrossoverStrategy
from dgbit_core.trading.strategy import BaseStrategy, TradeDirection
from dgbit_core.trading.strategy import strategy_registry as core_registry
from dgbit_services import EventType, Message, ServiceBase, ServiceRegistry, ServiceType
from dgbit_services.events import EventBus


@dataclass
class StrategyConfig:
    """Configuration for a strategy instance."""
    strategy_name: str
    parameters: dict[str, Any] = field(default_factory=dict)
    capital: float = 10000.0
    risk_per_trade: float = 0.02
    max_positions: int = 5


@dataclass
class Signal:
    """Trading signal from a strategy."""
    strategy_name: str
    symbol: str
    direction: str  # "long" or "short"
    confidence: float  # 0.0 to 1.0
    entry_price: float | None = None
    take_profit: float | None = None
    stop_loss: float | None = None
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class StrategyMetrics:
    """Performance metrics for a strategy."""
    strategy_name: str
    total_signals: int = 0
    win_rate: float = 0.0
    avg_return: float = 0.0
    max_drawdown: float = 0.0
    sharpe_ratio: float = 0.0
    profit_factor: float = 0.0
    last_updated: datetime = field(default_factory=datetime.utcnow)


# Retain the public service import while using the core strategy contract.
StrategyInterface = BaseStrategy


class StrategyRegistry:
    """Service view of the core registry, tracking explicitly created instances."""

    def __init__(self) -> None:
        self._instances: dict[str, BaseStrategy] = {}

    def register(self, strategy_class: type[BaseStrategy]) -> type[BaseStrategy]:
        return core_registry.register(strategy_class)

    def get(self, name: str) -> type[BaseStrategy] | None:
        return core_registry.get(name)

    def create(self, name: str, config: StrategyConfig | None = None) -> BaseStrategy:
        if config is None:
            return core_registry.create(name)
        instance = core_registry.create(name, **config.parameters)
        self._instances[f"{name}_{id(instance)}"] = instance
        return instance

    def list_strategies(self) -> list[dict[str, Any]]:
        """List all registered strategies."""
        return [
            {
                "name": name,
                "version": metadata.version,
                "parameters": metadata.parameters,
            }
            for name, metadata in core_registry.list_strategies().items()
        ]

    def list_instances(self) -> list[str]:
        """List active strategy instances."""
        return list(self._instances.keys())


# Global strategy registry
strategy_registry = StrategyRegistry()


class StrategyService(ServiceBase):
    """
    Strategy execution service via NNG.

    Provides:
    - Signal generation
    - Strategy management
    - Performance tracking
    """

    def __init__(
        self,
        name: str = "strategy_service",
        address: str = "ipc:///tmp/dgbit_strategy.ipc",
        data_source: DataSource | None = None,
    ):
        super().__init__(
            name=name,
            service_type=ServiceType.STRATEGY,
            addresses={"cmd": address}
        )

        self._address = address
        self._socket = None
        self._running = False
        self._strategy_registry = strategy_registry
        self._metrics: dict[str, StrategyMetrics] = {}
        self._data_source = data_source
        self._event_bus = EventBus()

    def _evaluate(self, strategy_name: str, symbol: str) -> tuple[bool, Signal]:
        """Fetch public candles and ask the registered strategy for one decision."""
        strategy = self._strategy_registry.create(strategy_name)
        if self._data_source is None:
            self._data_source = BybitDataSource()
        candles = self._data_source.fetch_klines(symbol=symbol, interval="1")
        if candles is None or candles.empty:
            raise ValueError(f"No candles available for {symbol}")
        values = candles[["open", "high", "low", "close", "volume"]]
        if not np.isfinite(values.to_numpy()).all() or (candles["close"] <= 0).any():
            raise ValueError(f"Invalid candle data for {symbol}")
        # A missing rolling average can otherwise be clamped to a confidence of 1.
        if isinstance(strategy, MACrossoverStrategy):
            required = max(strategy.fast_period, strategy.slow_period)
            if len(candles) < required:
                raise ValueError(f"{strategy_name} needs at least {required} candles")

        should_enter, value, direction = strategy.should_enter(candles)
        if not isinstance(should_enter, (bool, np.bool_)):
            raise ValueError("Strategy must return a boolean entry decision")
        confidence = float(value)
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("Strategy confidence must be between 0 and 1")
        direction = TradeDirection(direction)
        if should_enter and direction == TradeDirection.BOTH:
            raise ValueError("Strategy must choose long or short for an entry")

        return bool(should_enter), Signal(
            strategy_name=strategy_name,
            symbol=symbol,
            direction=direction.value,
            confidence=confidence,
            timestamp=datetime.now(UTC),
        )

    async def start(self):
        """Start the strategy service."""
        self._socket = pynng.Rep0(listen=self._address)
        logger.info(f"Strategy service listening on {self._address}")

        # Register in service registry
        registry = ServiceRegistry()
        registry.register(self)

        # Publish startup event
        self._event_bus.publish_sync(EventType.SERVICE_STARTED.value, {
            "service": self.name,
            "address": self._address,
        }, source=self.name)

        self._running = True

        # Main loop
        while self._running:
            try:
                def _recv():
                    return self._socket.recv()

                loop = asyncio.get_event_loop()
                message_data = await loop.run_in_executor(None, _recv)
                message = Message.from_bytes(message_data)

                result = await self.handle_command(message)

                self._socket.send(json.dumps(result).encode("utf-8"))

            except pynng.Timeout:
                await asyncio.sleep(0.01)
            except Exception as e:
                logger.error(f"Strategy service error: {e}")

    async def stop(self):
        """Stop the strategy service."""
        self._running = False

        if self._socket:
            self._socket.close()
            self._socket = None

        self._event_bus.close()
        logger.info("Strategy service stopped")

    async def handle_command(self, message: Message) -> dict[str, Any]:
        """Handle strategy commands."""
        command = message.command
        payload = message.payload

        if command == "list_strategies":
            return {
                "success": True,
                "strategies": self._strategy_registry.list_strategies(),
            }

        elif command == "create_strategy":
            try:
                config = StrategyConfig(
                    strategy_name=payload["strategy_name"],
                    parameters=payload.get("parameters") or {},
                    capital=payload.get("capital", 10000.0),
                )
                instance = self._strategy_registry.create(config.strategy_name, config)
                return {
                    "success": True,
                    "instance_id": f"{config.strategy_name}_{id(instance)}",
                }
            except Exception as e:
                return {"success": False, "error": str(e)}

        elif command == "generate_signal":
            try:
                should_enter, signal = await asyncio.to_thread(
                    self._evaluate, payload["strategy_name"], payload.get("symbol", "BTCUSDT"),
                )

                if should_enter:
                    self._event_bus.publish_sync(EventType.TRADE_SIGNAL.value, {
                        "strategy": signal.strategy_name,
                        "symbol": signal.symbol,
                        "direction": signal.direction,
                        "confidence": signal.confidence,
                    }, source=self.name)

                return {
                    "success": True,
                    "signal": {
                        "strategy_name": signal.strategy_name,
                        "symbol": signal.symbol,
                        "should_enter": should_enter,
                        "direction": signal.direction,
                        "confidence": signal.confidence,
                        "timestamp": signal.timestamp.isoformat(),
                    }
                }

            except Exception as e:
                logger.error(f"Signal generation error: {e}")
                return {"success": False, "error": str(e)}

        elif command == "get_metrics":
            strategy_name = payload.get("strategy_name")
            if strategy_name:
                metrics = self._metrics.get(strategy_name)
                if metrics:
                    return {"success": True, "metrics": metrics.__dict__}
                return {"success": False, "error": "Metrics not found"}
            else:
                return {
                    "success": True,
                    "metrics": {
                        name: m.__dict__
                        for name, m in self._metrics.items()
                    }
                }

        elif command == "ping":
            return {"status": "ok", "strategies": len(self._strategy_registry.list_strategies())}

        else:
            return {"error": f"Unknown command: {command}"}


# =============================================================================
# Strategy Client
# =============================================================================

class StrategyClient:
    """Client for the Strategy Service."""

    def __init__(
        self,
        address: str = "ipc:///tmp/dgbit_strategy.ipc",
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ):
        self.address = address
        self.timeout_ms = timeout_ms

    def _send(self, command: str, payload: dict = None) -> dict:
        """Send a command and wait for the reply (blocking)."""
        message = Message(command=command, payload=payload or {}, source="strategy_client")
        reply = request_reply(self.address, message.to_bytes(), self.timeout_ms)
        return json.loads(reply.decode("utf-8"))

    def list_strategies(self) -> list[dict]:
        """List available strategies."""
        return self._send("list_strategies")

    def create_strategy(self, name: str, parameters: dict = None) -> dict:
        """Create a strategy instance."""
        return self._send("create_strategy", {
            "strategy_name": name,
            "parameters": parameters,
        })

    def generate_signal(self, strategy_name: str, symbol: str) -> dict:
        """Generate a trading signal."""
        return self._send("generate_signal", {
            "strategy_name": strategy_name,
            "symbol": symbol,
        })

    def get_metrics(self, strategy_name: str = None) -> dict:
        """Get strategy metrics."""
        return self._send("get_metrics", {"strategy_name": strategy_name})

    def close(self):
        """Close the client. Each request opens its own socket, so there is nothing to release."""


# =============================================================================
# Run as Service
# =============================================================================

async def run_strategy_service():
    """Run the strategy service as a standalone process."""
    import argparse

    parser = argparse.ArgumentParser(description="dgbit Strategy Service")
    parser.add_argument("--address", default="ipc:///tmp/dgbit_strategy.ipc")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    # Setup logging
    logger.remove()
    logger.add(sys.stdout, level=args.log_level)

    # Create and run service
    service = StrategyService(address=args.address)

    try:
        await service.start()
    except KeyboardInterrupt:
        await service.stop()


if __name__ == "__main__":
    asyncio.run(run_strategy_service())
