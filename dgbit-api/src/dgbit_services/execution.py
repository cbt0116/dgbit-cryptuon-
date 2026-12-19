"""
Execution Service - Trade execution via NNG

Provides:
- Order management (create, cancel, modify)
- Position tracking
- Trade execution with multiple exchange support
- Risk management integration
"""

import asyncio
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

import pynng
from loguru import logger

from dgbit_core.config import resolve_testnet
from dgbit_core.nng import DEFAULT_TIMEOUT_MS, request_reply
from dgbit_data import adapters
from dgbit_services.base import EventType, Message, ServiceBase, ServiceRegistry, ServiceType


class OrderSide(str, Enum):
    """Order side."""
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    """Order type."""
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class OrderStatus(str, Enum):
    """Order status."""
    PENDING = "pending"
    OPEN = "open"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class PositionSide(str, Enum):
    """Position side."""
    LONG = "long"
    SHORT = "short"
    BOTH = "both"


@dataclass
class Order:
    """Trading order."""
    order_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: float | None = None
    stop_price: float | None = None
    status: OrderStatus = OrderStatus.PENDING
    filled_qty: float = 0.0
    avg_price: float | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    executed_at: datetime | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "order_type": self.order_type.value,
            "quantity": self.quantity,
            "price": self.price,
            "stop_price": self.stop_price,
            "status": self.status.value,
            "filled_qty": self.filled_qty,
            "avg_price": self.avg_price,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            **({"error": self.error} if self.error else {}),
        }


@dataclass
class Position:
    """Trading position."""
    symbol: str
    side: PositionSide
    quantity: float
    entry_price: float
    mark_price: float | None = None
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    leverage: float = 1.0
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    position_idx: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side.value,
            "quantity": self.quantity,
            "entry_price": self.entry_price,
            "mark_price": self.mark_price,
            "unrealized_pnl": self.unrealized_pnl,
            "realized_pnl": self.realized_pnl,
            "leverage": self.leverage,
        }


@dataclass
class Trade:
    """Executed trade."""
    trade_id: str
    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    price: float
    fee: float = 0.0
    fee_currency: str = "USDT"
    timestamp: datetime = field(default_factory=datetime.utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "quantity": self.quantity,
            "price": self.price,
            "fee": self.fee,
            "fee_currency": self.fee_currency,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class ExecutionConfig:
    """Configuration for execution service."""
    exchange: str = "bybit"
    api_key: str | None = None
    api_secret: str | None = None
    category: str = field(default="spot", kw_only=True)
    testnet: bool = field(default_factory=resolve_testnet)
    # Retained for constructor compatibility. Only explicit order limits apply.
    default_quantity: float = 0.001
    max_leverage: float = 10.0
    risk_per_trade: float = 0.02
    max_order_qty: dict[str, float] = field(default_factory=dict)
    max_order_notional: float | None = None

    def __post_init__(self) -> None:
        limits = {}
        for symbol, limit in self.max_order_qty.items():
            key = symbol.strip().upper()
            if not key or key in limits:
                raise ValueError(f"Empty or duplicate max_order_qty symbol: {symbol!r}")
            if isinstance(limit, bool) or not math.isfinite(limit) or limit < 0:
                raise ValueError(f"max_order_qty for {key} must be finite and nonnegative")
            limits[key] = limit
        self.max_order_qty = limits
        cap = self.max_order_notional
        if cap is not None and (isinstance(cap, bool) or not math.isfinite(cap) or cap < 0):
            raise ValueError("max_order_notional must be finite and nonnegative")

    def order_limit_error(self, order: Order) -> str | None:
        """Check the requested base quantity and quote notional before submission."""
        for name, value in (
            ("quantity", order.quantity), ("price", order.price), ("stop_price", order.stop_price),
        ):
            if value is not None and (not math.isfinite(value) or value <= 0):
                return f"{name} must be positive and finite"

        symbol = order.symbol.strip().upper()
        limit = self.max_order_qty.get(symbol)
        if limit is not None and order.quantity > limit:
            return f"{symbol} quantity {order.quantity} exceeds max_order_qty {limit}"

        cap = self.max_order_notional
        if cap is not None:
            # Market and stop-market orders have no enforceable order price.
            if order.order_type not in (OrderType.LIMIT, OrderType.STOP_LIMIT) or order.price is None:
                return "max_order_notional requires a limit or stop-limit order with a price"
            # Decimal inputs exactly at the cap must not fail due to float multiplication.
            notional = Decimal(str(order.quantity)) * Decimal(str(order.price))
            if notional > Decimal(str(cap)):
                return f"{symbol} notional {notional} exceeds max_order_notional {cap}"
        return None


class ExchangeAdapter:
    """Abstract adapter for exchange operations."""

    @property
    def name(self) -> str:
        raise NotImplementedError

    async def create_order(self, order: Order) -> Order:
        raise NotImplementedError

    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        raise NotImplementedError

    async def get_order(self, order_id: str, symbol: str) -> Order | None:
        raise NotImplementedError

    async def get_positions(self, symbol: str = None) -> list[Position]:
        raise NotImplementedError

    async def get_balance(self) -> dict[str, float]:
        raise NotImplementedError


class BybitAdapter(ExchangeAdapter):
    """Map the async execution service to the shared synchronous V5 adapter."""

    def __init__(self, config: ExecutionConfig):
        self.config = config
        self._adapter: adapters.ExecutionAdapter | None = None

    @property
    def name(self) -> str:
        return "bybit"

    def _get_adapter(self) -> adapters.ExecutionAdapter:
        # The factory is local. The adapter creates its HTTP session on first use.
        if self._adapter is None:
            self._adapter = adapters.AdapterFactory.create_execution_adapter(
                adapters.Exchange.BYBIT,
                config=adapters.ExchangeConfig(
                    api_key=self.config.api_key or "",
                    api_secret=self.config.api_secret or "",
                    testnet=self.config.testnet,
                ),
                category=self.config.category,
            )
        return self._adapter

    @staticmethod
    def _map_order(result: adapters.Order) -> Order:
        return Order(
            order_id=result.order_id,
            symbol=result.symbol,
            side=OrderSide(result.side.value),
            order_type=OrderType(result.order_type.value),
            quantity=result.quantity,
            price=result.price,
            status=OrderStatus(result.status.value),
            filled_qty=result.filled_qty,
            avg_price=result.avg_price,
            created_at=result.created_at,
            updated_at=result.updated_at,
            error="Bybit rejected the order" if result.status == adapters.OrderStatus.REJECTED else None,
        )

    async def create_order(self, order: Order) -> Order:
        try:
            if order.order_type not in (OrderType.MARKET, OrderType.LIMIT):
                raise ValueError("Unsupported order type")
            if not math.isfinite(order.quantity) or order.quantity <= 0:
                raise ValueError("Invalid order quantity")
            if order.order_type == OrderType.LIMIT and (
                order.price is None or not math.isfinite(order.price) or order.price <= 0
            ):
                raise ValueError("Invalid limit price")
            options: dict[str, Any] = {}
            if order.metadata.get("reduce_only"):
                options = {"reduce_only": True, "position_idx": order.metadata.get("position_idx")}
            result = await asyncio.to_thread(
                self._get_adapter().create_order,
                symbol=order.symbol,
                side=adapters.Side(order.side.value),
                order_type=adapters.OrderType(order.order_type.value),
                quantity=order.quantity,
                price=order.price,
                **options,
            )
            if result.status == adapters.OrderStatus.REJECTED or not result.order_id:
                order.error = "Bybit did not confirm the order. Check its status before retrying."
            else:
                return self._map_order(result)
        except Exception as exc:
            # pybit exceptions can include request details. Keep them off the bus.
            logger.error("Bybit order submission failed: {}", type(exc).__name__)
            order.error = "Bybit order submission failed"

        order.status = OrderStatus.REJECTED
        return order

    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        try:
            return await asyncio.to_thread(self._get_adapter().cancel_order, order_id, symbol)
        except Exception as exc:
            logger.error("Bybit cancellation failed: {}", type(exc).__name__)
            return False

    async def get_order(self, order_id: str, symbol: str) -> Order | None:
        try:
            result = await asyncio.to_thread(self._get_adapter().get_order, order_id, symbol)
            if result and result.order_id == order_id and result.symbol.upper() == symbol.upper():
                return self._map_order(result)
        except Exception as exc:
            logger.error("Bybit order lookup failed: {}", type(exc).__name__)
        return None

    async def get_positions(self, symbol: str | None = None) -> list[Position]:
        try:
            positions = await asyncio.to_thread(self._get_adapter().get_positions, symbol)
            return [
                Position(
                    symbol=pos.symbol,
                    side=PositionSide(pos.side.value),
                    quantity=pos.quantity,
                    entry_price=pos.entry_price,
                    mark_price=pos.mark_price,
                    unrealized_pnl=pos.unrealized_pnl,
                    leverage=pos.leverage,
                    position_idx=pos.position_idx,
                )
                for pos in positions
                if not symbol or pos.symbol.upper() == symbol.upper()
            ]
        except Exception as exc:
            logger.error("Bybit position lookup failed: {}", type(exc).__name__)
            return []

    async def get_balance(self) -> dict[str, float]:
        try:
            return await asyncio.to_thread(self._get_adapter().get_balance)
        except Exception as exc:
            logger.error("Bybit balance lookup failed: {}", type(exc).__name__)
            return {}


class SimulatedAdapter(ExchangeAdapter):
    """Simulated exchange adapter for backtesting."""

    def __init__(self, config: ExecutionConfig):
        self.config = config
        self._orders: dict[str, Order] = {}
        self._positions: dict[str, Position] = {}
        self._trades: list[Trade] = []
        self._balance: dict[str, float] = {"USDT": 100000.0}
        self._order_counter = 0

    @property
    def name(self) -> str:
        return "simulated"

    async def create_order(self, order: Order) -> Order:
        """Simulate order creation."""
        self._order_counter += 1
        order.order_id = f"sim_{self._order_counter}"
        order.status = OrderStatus.OPEN
        self._orders[order.order_id] = order
        logger.info(f"[SIMULATED] Created order {order.order_id}")
        return order

    async def cancel_order(self, order_id: str, symbol: str) -> bool:
        """Simulate order cancellation."""
        if order_id in self._orders:
            self._orders[order_id].status = OrderStatus.CANCELLED
            logger.info(f"[SIMULATED] Cancelled order {order_id}")
            return True
        return False

    async def get_order(self, order_id: str, symbol: str) -> Order | None:
        """Get simulated order."""
        return self._orders.get(order_id)

    async def get_positions(self, symbol: str = None) -> list[Position]:
        """Get simulated positions."""
        positions = list(self._positions.values())
        if symbol:
            positions = [p for p in positions if p.symbol == symbol]
        return positions

    async def get_balance(self) -> dict[str, float]:
        """Get simulated balance."""
        return self._balance.copy()

    async def execute_order(self, order: Order, current_price: float) -> Order:
        """Simulate order execution at current price."""
        if order.status != OrderStatus.OPEN:
            return order

        # Fill the order
        order.status = OrderStatus.FILLED
        order.filled_qty = order.quantity
        order.avg_price = current_price
        order.executed_at = datetime.utcnow()

        # Update position
        pos_key = f"{order.symbol}_{order.side.value}"
        if order.side == OrderSide.BUY:
            if pos_key in self._positions:
                pos = self._positions[pos_key]
                avg_price = (pos.entry_price * pos.quantity + current_price * order.quantity) / (pos.quantity + order.quantity)
                pos.quantity += order.quantity
                pos.entry_price = avg_price
            else:
                self._positions[pos_key] = Position(
                    symbol=order.symbol,
                    side=PositionSide.LONG,
                    quantity=order.quantity,
                    entry_price=current_price,
                )
        else:
            if pos_key in self._positions:
                pos = self._positions[pos_key]
                avg_price = (pos.entry_price * pos.quantity + current_price * order.quantity) / (pos.quantity + order.quantity)
                pos.quantity += order.quantity
                pos.entry_price = avg_price
            else:
                self._positions[pos_key] = Position(
                    symbol=order.symbol,
                    side=PositionSide.SHORT,
                    quantity=order.quantity,
                    entry_price=current_price,
                )

        # Record trade
        trade = Trade(
            trade_id=f"trade_{order.order_id}",
            order_id=order.order_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=current_price,
            fee=order.quantity * current_price * 0.001,  # 0.1% fee
        )
        self._trades.append(trade)
        order.metadata["fee"] = trade.fee

        # Update balance
        cost = order.quantity * current_price
        if order.side == OrderSide.BUY:
            self._balance["USDT"] -= cost + trade.fee
        else:
            self._balance["USDT"] += cost - trade.fee

        logger.info(f"[SIMULATED] Executed order {order.order_id} at {current_price}")
        return order


class ExecutionService(ServiceBase):
    """
    Trade execution service via NNG.

    Provides:
    - Order management
    - Position tracking
    - Multi-exchange support via adapters
    - Risk management
    """

    def __init__(
        self,
        name: str = "execution_service",
        address: str = "ipc:///tmp/dgbit_execution.ipc",
        exchange: str = "simulated",
        **kwargs
    ):
        super().__init__(
            name=name,
            service_type=ServiceType.EXECUTION,
            addresses={"cmd": address}
        )

        self._address = address
        self._socket = None
        self._running = False
        self._config = ExecutionConfig(exchange=exchange, **kwargs)
        logger.info("Bybit execution environment: {}", "testnet" if self._config.testnet else "mainnet")
        self._adapter = self._create_adapter()
        self._orders: dict[str, Order] = {}
        self._trades: list[Trade] = []
        self._subscribers: list[str] = []

    def _create_adapter(self) -> ExchangeAdapter:
        """Create exchange adapter."""
        if self._config.exchange == "bybit":
            if self._config.category not in ("spot", "linear"):
                raise ValueError("Bybit execution requires spot or linear")
            return BybitAdapter(self._config)
        return SimulatedAdapter(self._config)

    def _get_socket(self):
        """Get or create REP socket."""
        if self._socket is None:
            self._socket = pynng.Rep0(listen=self._address)
            logger.info(f"Execution service listening on {self._address}")
        return self._socket

    async def start(self):
        """Start the execution service."""
        self._get_socket()

        # Register in service registry
        registry = ServiceRegistry()
        registry.register(self)

        # Publish startup event
        from dgbit_services.events import EventBus
        bus = EventBus()
        bus.publish_sync(EventType.SERVICE_STARTED.value, {
            "service": self.name,
            "address": self._address,
            "exchange": self._config.exchange,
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
                logger.error(f"Execution service error: {e}")

    async def stop(self):
        """Stop the execution service."""
        self._running = False

        if self._socket:
            self._socket.close()
            self._socket = None

        logger.info("Execution service stopped")

    async def handle_command(self, message: Message) -> dict[str, Any]:
        """Handle execution commands."""
        command = message.command
        payload = message.payload

        if command == "create_order":
            return await self._create_order(payload)

        elif command == "cancel_order":
            return await self._cancel_order(payload)

        elif command == "get_order":
            return await self._get_order(payload)

        elif command == "get_orders":
            return self._get_orders(payload)

        elif command == "get_positions":
            return await self._get_positions(payload)

        elif command == "get_balance":
            return await self._get_balance()

        elif command == "get_trades":
            return self._get_trades(payload)

        elif command == "close_position":
            return await self._close_position(payload)

        elif command == "ping":
            return {"status": "ok", "exchange": self._config.exchange}

        else:
            return {"error": f"Unknown command: {command}"}

    @staticmethod
    def _rejection(order: Order, reason: str) -> dict[str, Any]:
        order.status = OrderStatus.REJECTED
        order.error = reason
        logger.warning("Rejected {} order: {}", order.symbol, reason)
        details = order.to_dict()
        # A rejected NaN or infinity cannot be echoed in a JSON response.
        for key in ("quantity", "price", "stop_price"):
            if details[key] is not None and not math.isfinite(details[key]):
                details[key] = None
        return {
            "success": False,
            "status": order.status.value,
            "error": reason,
            "order": details,
        }

    async def _create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a new order."""
        try:
            order = Order(
                order_id="",  # Will be set by adapter
                symbol=payload["symbol"],
                side=OrderSide(payload["side"]),
                order_type=OrderType(payload.get("order_type", "market")),
                quantity=float(payload["quantity"]),
                price=float(payload["price"]) if payload.get("price") is not None else None,
                stop_price=float(payload["stop_price"]) if payload.get("stop_price") is not None else None,
            )

            if error := self._config.order_limit_error(order):
                return self._rejection(order, error)

            order = await self._adapter.create_order(order)
            if order.status == OrderStatus.REJECTED:
                return self._rejection(order, order.error or "Order rejected by adapter")

            self._orders[order.order_id] = order

            # A notification failure must not turn an accepted order into a failed request.
            try:
                from dgbit_services.events import EventBus
                bus = EventBus()
                bus.publish_sync(EventType.TRADE_SIGNAL.value, {
                    "type": "order_created",
                    "order_id": order.order_id,
                    "symbol": order.symbol,
                    "side": order.side.value,
                    "quantity": order.quantity,
                }, source=self.name)
            except Exception as exc:
                logger.error("Order event publication failed: {}", type(exc).__name__)

            return {"success": True, "order": order.to_dict()}

        except Exception as e:
            logger.error(f"Create order error: {e}")
            return {"success": False, "error": str(e)}

    async def _cancel_order(self, payload: dict) -> dict[str, Any]:
        """Cancel an order."""
        try:
            order_id = payload["order_id"]
            symbol = payload["symbol"]

            success = await self._adapter.cancel_order(order_id, symbol)

            # V5 acknowledges a cancellation asynchronously. Refresh via get_order.
            return {"success": success, "order_id": order_id}

        except Exception as e:
            logger.error(f"Cancel order error: {e}")
            return {"success": False, "error": str(e)}

    async def _get_order(self, payload: dict) -> dict[str, Any]:
        """Use the cached symbol to refresh a single order from the adapter."""
        try:
            order_id = payload["order_id"]
            cached = self._orders.get(order_id)
            symbol = cached.symbol if cached else payload.get("symbol")
            if not order_id or not symbol:
                return {"success": False, "error": "Order not found"}
            order = await self._adapter.get_order(order_id, symbol)
            if order is None:
                return {"success": False, "error": "Order status unavailable"}
            if cached:
                order.stop_price = cached.stop_price
            self._orders[order_id] = order
            return {"success": True, "order": order.to_dict()}

        except Exception as e:
            logger.error(f"Get order error: {e}")
            return {"success": False, "error": str(e)}

    def _get_orders(self, payload: dict) -> dict[str, Any]:
        """Get all orders."""
        try:
            symbol = payload.get("symbol")
            status = payload.get("status")

            orders = list(self._orders.values())
            if symbol:
                orders = [o for o in orders if o.symbol == symbol]
            if status:
                orders = [o for o in orders if o.status.value == status]

            return {
                "success": True,
                "orders": [o.to_dict() for o in orders],
                "count": len(orders),
            }

        except Exception as e:
            logger.error(f"Get orders error: {e}")
            return {"success": False, "error": str(e)}

    async def _get_positions(self, payload: dict) -> dict[str, Any]:
        """Get positions."""
        try:
            positions = await self._adapter.get_positions(payload.get("symbol"))
            return {
                "success": True,
                "positions": [p.to_dict() for p in positions],
            }

        except Exception as e:
            logger.error(f"Get positions error: {e}")
            return {"success": False, "error": str(e)}

    async def _get_balance(self) -> dict[str, Any]:
        """Get account balance."""
        try:
            balance = await self._adapter.get_balance()
            return {"success": True, "balance": balance}

        except Exception as e:
            logger.error(f"Get balance error: {e}")
            return {"success": False, "error": str(e)}

    def _get_trades(self, payload: dict) -> dict[str, Any]:
        """Get trades."""
        try:
            symbol = payload.get("symbol")
            trades = self._trades
            if symbol:
                trades = [t for t in trades if t.symbol == symbol]

            return {
                "success": True,
                "trades": [t.to_dict() for t in trades],
            }

        except Exception as e:
            logger.error(f"Get trades error: {e}")
            return {"success": False, "error": str(e)}

    async def _close_position(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Close a position."""
        try:
            symbol = payload["symbol"]
            side = PositionSide(payload.get("side", "both"))
            if self._config.exchange == "bybit" and self._config.category == "spot":
                return {"success": False, "error": "Spot balances are not derivative positions"}

            positions = await self._adapter.get_positions(symbol)
            # Check every closing order before submitting any part of the request.
            orders = []
            for pos in positions:
                if side == PositionSide.BOTH or pos.side == side:
                    # Create closing order
                    order = Order(
                        order_id="",
                        symbol=symbol,
                        metadata={"reduce_only": True, "position_idx": pos.position_idx},
                        side=OrderSide.SELL if pos.side == PositionSide.LONG else OrderSide.BUY,
                        order_type=OrderType.MARKET,
                        quantity=pos.quantity,
                    )
                    if error := self._config.order_limit_error(order):
                        return self._rejection(order, error)
                    orders.append(order)

            if self._config.exchange == "bybit" and not orders:
                return {"success": False, "error": "No matching position available"}

            for order in orders:
                order = await self._adapter.create_order(order)
                if order.status == OrderStatus.REJECTED:
                    return self._rejection(order, order.error or "Order rejected by adapter")
                self._orders[order.order_id] = order

            return {"success": True, "message": "Position close requested"}

        except Exception as e:
            logger.error(f"Close position error: {e}")
            return {"success": False, "error": str(e)}


# =============================================================================
# Execution Client
# =============================================================================

class ExecutionClient:
    """Client for the Execution Service."""

    def __init__(
        self,
        address: str = "ipc:///tmp/dgbit_execution.ipc",
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ):
        self.address = address
        self.timeout_ms = timeout_ms

    def _send(self, command: str, payload: dict = None) -> dict:
        """Send a command and wait for the reply (blocking)."""
        message = Message(command=command, payload=payload or {}, source="execution_client")
        reply = request_reply(self.address, message.to_bytes(), self.timeout_ms)
        return json.loads(reply.decode("utf-8"))

    def create_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "market",
        price: float = None,
    ) -> dict:
        """Create an order."""
        return self._send("create_order", {
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "order_type": order_type,
            "price": price,
        })

    def cancel_order(self, order_id: str, symbol: str) -> dict:
        """Cancel an order."""
        return self._send("cancel_order", {
            "order_id": order_id,
            "symbol": symbol,
        })

    def get_order(self, order_id: str, symbol: str | None = None) -> dict:
        """Get order status. Supply a symbol for orders outside the service cache."""
        payload = {"order_id": order_id}
        if symbol:
            payload["symbol"] = symbol
        return self._send("get_order", payload)

    def get_orders(self, symbol: str = None, status: str = None) -> dict:
        """Get all orders."""
        return self._send("get_orders", {"symbol": symbol, "status": status})

    def get_positions(self, symbol: str = None) -> dict:
        """Get positions."""
        return self._send("get_positions", {"symbol": symbol})

    def get_balance(self) -> dict:
        """Get account balance."""
        return self._send("get_balance")

    def close_position(self, symbol: str, side: str = "both") -> dict:
        """Close a position."""
        return self._send("close_position", {"symbol": symbol, "side": side})

    def close(self):
        """Close the client. Each request opens its own socket, so there is nothing to release."""


# =============================================================================
# Run as Service
# =============================================================================

async def run_execution_service():
    """Run the execution service as a standalone process."""
    import argparse

    parser = argparse.ArgumentParser(description="dgbit Execution Service")
    parser.add_argument("--address", default="ipc:///tmp/dgbit_execution.ipc")
    parser.add_argument("--exchange", default="simulated")
    parser.add_argument("--category", choices=("spot", "linear"), default="spot")
    environment = parser.add_mutually_exclusive_group()
    environment.add_argument("--testnet", dest="testnet", action="store_true")
    environment.add_argument("--mainnet", dest="testnet", action="store_false")
    parser.set_defaults(testnet=None)
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    # Setup logging
    logger.remove()
    logger.add(sys.stdout, level=args.log_level)

    # Create and run service
    service = ExecutionService(
        address=args.address,
        exchange=args.exchange,
        category=args.category,
        testnet=resolve_testnet(args.testnet),
    )

    try:
        await service.start()
    except KeyboardInterrupt:
        await service.stop()


if __name__ == "__main__":
    asyncio.run(run_execution_service())
