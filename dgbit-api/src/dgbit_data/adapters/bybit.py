"""
Bybit Exchange Adapter

Provides unified interface for Bybit trading.
Uses pybit library for comprehensive coverage.

Features:
- Spot trading
- USDT-M futures
- Coin-M futures
- Testnet support

Author: dgbit
Version: 1.0.0
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import TYPE_CHECKING

from loguru import logger

from dgbit_core.config import resolve_testnet

from .base import (
    DataAdapter,
    Exchange,
    ExchangeConfig,
    ExecutionAdapter,
    Interval,
    Kline,
    KlineData,
    Order,
    OrderBook,
    OrderStatus,
    OrderType,
    Position,
    PositionSide,
    Side,
    Symbol,
    Ticker,
    Trade,
    ms_to_utc,
    utc_now,
)

if TYPE_CHECKING:
    from pybit.unified_trading import HTTP


def _to_ms(value: int | float | datetime | None) -> int | None:
    """Convert a datetime or a millisecond timestamp to an int in milliseconds."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return int(value.timestamp() * 1000)
    return int(value)


def _decimals(step: str | None, default: int = 8) -> int:
    """Number of decimal places implied by a step string such as "0.01" or "1"."""
    if not step:
        return default
    try:
        exponent = Decimal(step).normalize().as_tuple().exponent
    except (InvalidOperation, ValueError):
        return default
    return max(0, -int(exponent))


class BybitAdapter(DataAdapter, ExecutionAdapter):
    """
    Bybit exchange adapter using pybit.

    Supports:
    - Spot trading
    - USDT-M perpetual futures
    - Inverse perpetual futures
    - Testnet

    Example:
        ```python
        config = ExchangeConfig(
            api_key="your_api_key",
            api_secret="your_api_secret",
            testnet=True
        )
        adapter = BybitAdapter(config)
        klines = adapter.get_klines("BTCUSDT", Interval.H1)
        ```
    """

    # Mapping of interval strings to Bybit values
    INTERVAL_MAP = {
        Interval.M1: "1",
        Interval.M5: "5",
        Interval.M15: "15",
        Interval.M30: "30",
        Interval.H1: "60",
        Interval.H4: "240",
        Interval.D1: "D",
        Interval.W1: "W",
        Interval.MN1: "M",
    }

    def __init__(
        self,
        config: ExchangeConfig = None,
        category: str = "spot",  # spot, linear, inverse
    ):
        """
        Initialize Bybit adapter.

        Args:
            config: Exchange configuration
            category: Market category (spot, linear, inverse)
        """
        self.config = config or ExchangeConfig(testnet=resolve_testnet())
        if self.config.demo and not self.config.validate():
            raise ValueError("Bybit demo requires demo credentials and testnet=False")
        self.category = category
        self._session = None

    @property
    def name(self) -> str:
        """Return exchange name."""
        return "bybit"

    @property
    def exchange(self) -> Exchange:
        """Return exchange enum."""
        return Exchange.BYBIT

    def _get_session(self) -> "HTTP":
        """
        Get or create pybit session.

        Returns:
            pybit HTTP session
        """
        try:
            from pybit.unified_trading import HTTP
        except ImportError:
            raise ImportError(
                "pybit is required for Bybit adapter. "
                "Install with: pip install pybit"
            ) from None

        if self._session is not None:
            return self._session

        environment = "demo" if self.config.demo else "testnet" if self.config.testnet else "mainnet"
        logger.info("Bybit adapter environment: {}", environment)
        options = {"demo": True, "max_retries": 1} if self.config.demo else {}
        session = HTTP(
            testnet=self.config.testnet,
            api_key=self.config.api_key,
            api_secret=self.config.api_secret,
            **options,
        )
        if self.config.demo and session.endpoint != "https://api-demo.bybit.com":
            raise RuntimeError("Bybit SDK did not select the demo-only endpoint")
        self._session = session

        return self._session

    def health_check(self) -> bool:
        """Check if exchange connection is healthy."""
        try:
            session = self._get_session()
            # Try to fetch server time
            session.get_server_time()
            return True
        except Exception as e:
            logger.error(f"Bybit health check failed: {e}")
            return False

    # ==================== Data Methods ====================

    def get_klines(
        self,
        symbol: str,
        interval: Interval,
        start_time: int | None = None,
        end_time: int | None = None,
        limit: int = 100,
    ) -> KlineData:
        """
        Fetch kline/candlestick data.

        Args:
            symbol: Trading pair (e.g., "BTCUSDT")
            interval: Time interval
            start_time: Start time in milliseconds
            end_time: End time in milliseconds
            limit: Maximum number of candles (max 1000 for Bybit)

        Returns:
            KlineData object
        """
        try:
            bybit_interval = self.INTERVAL_MAP[interval]
        except KeyError as exc:
            raise ValueError(f"Unsupported Bybit interval: {interval!r}") from exc

        session = self._get_session()

        try:
            params = {
                "category": self.category,
                "symbol": symbol.upper(),
                "interval": bybit_interval,
                "limit": min(limit, 1000),
            }

            # V5 /v5/market/kline takes `start` / `end` in milliseconds.
            start_ms = _to_ms(start_time)
            end_ms = _to_ms(end_time)
            if start_ms:
                params["start"] = start_ms
            if end_ms:
                params["end"] = end_ms

            response = session.get_kline(**params)

            if "result" not in response or "list" not in response["result"]:
                return KlineData(
                    symbol=symbol,
                    exchange=Exchange.BYBIT,
                    interval=interval,
                    data=[],
                )

            # V5 returns candles newest first; callers expect oldest first.
            raw_data = sorted(response["result"]["list"], key=lambda k: int(k[0]))

            # Parse klines
            klines = []
            for k in raw_data:
                klines.append(Kline(
                    timestamp=ms_to_utc(int(k[0])),
                    open=float(k[1]),
                    high=float(k[2]),
                    low=float(k[3]),
                    close=float(k[4]),
                    volume=float(k[5]),
                    turnover=float(k[6]) if len(k) > 6 else 0.0,
                ))

            return KlineData(
                symbol=symbol,
                exchange=Exchange.BYBIT,
                interval=interval,
                data=klines,
                source="bybit",
            )

        except Exception as e:
            logger.error(f"Failed to fetch klines from Bybit: {e}")
            return KlineData(
                symbol=symbol,
                exchange=Exchange.BYBIT,
                interval=interval,
                data=[],
            )

    def get_symbols(self) -> list[Symbol]:
        """
        Fetch available trading pairs.

        Returns:
            List of Symbol objects
        """
        session = self._get_session()

        try:
            response = session.get_instruments_info(category=self.category)

            symbols = []
            for s in response.get("result", {}).get("list", []):
                # Parse base/quote from symbol
                symbol = s.get("symbol", "")
                quote = s.get("quoteCoin", "")

                # Determine base from symbol
                if symbol.endswith(quote):
                    base = symbol[:-len(quote)]
                else:
                    base = symbol

                # Get filter values
                price_filter = s.get("priceFilter", {})
                lot_size = s.get("lotSizeFilter", {})

                # Spot instruments expose basePrecision; linear/inverse expose qtyStep.
                qty_step = lot_size.get("qtyStep") or lot_size.get("basePrecision")

                symbols.append(Symbol(
                    symbol=symbol,
                    base=s.get("baseCoin") or base,
                    quote=quote,
                    precision=_decimals(price_filter.get("tickSize")),
                    quantity_precision=_decimals(qty_step),
                    min_quantity=float(lot_size.get("minOrderQty", "0")),
                    min_value=float(lot_size.get("minOrderAmt", "0")),
                    status="trading" if s.get("status", "") == "Trading" else "suspended",
                    maker_fee=0.001,  # Bybit maker fee
                    taker_fee=0.001,  # Bybit taker fee
                ))

            return symbols

        except Exception as e:
            logger.error(f"Failed to fetch symbols from Bybit: {e}")
            return []

    def get_tickers(self, symbol: str | None = None) -> list[Ticker]:
        """
        Fetch market tickers.

        Args:
            symbol: Optional symbol filter

        Returns:
            List of Ticker objects
        """
        session = self._get_session()

        try:
            params = {"category": self.category}
            if symbol:
                params["symbol"] = symbol.upper()

            response = session.get_tickers(**params)

            tickers = []
            for t in response.get("result", {}).get("list", []):
                tickers.append(Ticker(
                    symbol=t.get("symbol", ""),
                    price=float(t.get("lastPrice", 0)),
                    price_24h=float(t.get("prevPrice24h", 0) or 0),
                    volume_24h=float(t.get("volume24h", 0)),
                    change_24h=float(t.get("price24hPcnt", 0)) * 100,
                    high_24h=float(t.get("highPrice24h", 0)),
                    low_24h=float(t.get("lowPrice24h", 0)),
                    timestamp=ms_to_utc(int(t["time"])) if t.get("time") else utc_now(),
                ))

            return tickers

        except Exception as e:
            logger.error(f"Failed to fetch tickers from Bybit: {e}")
            return []

    def _parse_ticker(self, ticker: dict) -> Ticker:
        """Parse Bybit ticker response."""
        return Ticker(
            symbol=ticker.get("symbol", ""),
            price=float(ticker.get("lastPrice", 0)),
            price_24h=float(ticker.get("prevPrice24h", 0) or 0),
            volume_24h=float(ticker.get("volume24h", 0)),
            change_24h=float(ticker.get("price24hPcnt", 0)) * 100,
            high_24h=float(ticker.get("highPrice24h", 0)),
            low_24h=float(ticker.get("lowPrice24h", 0)),
            timestamp=ms_to_utc(int(ticker["time"])) if ticker.get("time") else utc_now(),
        )

    def get_order_book(
        self,
        symbol: str,
        depth: int = 100,
    ) -> OrderBook:
        """
        Fetch order book.

        Args:
            symbol: Trading pair
            depth: Order book depth

        Returns:
            OrderBook object
        """
        session = self._get_session()

        try:
            response = session.get_orderbook(
                category=self.category,
                symbol=symbol.upper(),
                limit=depth,
            )

            orderbook = response.get("result", {})
            return OrderBook(
                symbol=symbol.upper(),
                bids=[[float(b[0]), float(b[1])] for b in orderbook.get("b", [])],
                asks=[[float(a[0]), float(a[1])] for a in orderbook.get("a", [])],
                timestamp=ms_to_utc(int(orderbook["ts"])) if orderbook.get("ts") else utc_now(),
            )

        except Exception as e:
            logger.error(f"Failed to fetch order book from Bybit: {e}")
            return OrderBook(symbol=symbol, bids=[], asks=[])

    def get_balance(self) -> dict[str, float]:
        """
        Fetch account balance.

        Returns:
            Dictionary of asset -> available balance
        """
        session = self._get_session()

        try:
            response = session.get_wallet_balance(accountType="UNIFIED")

            # The V5 unified wallet has no "available" field. Approximate the
            # spendable amount as walletBalance minus funds locked in open orders.
            accounts = response.get("result", {}).get("list") or [{}]
            balance = {}
            for coin in accounts[0].get("coin", []):
                currency = coin.get("coin", "")
                wallet = float(coin.get("walletBalance") or 0)
                locked = float(coin.get("locked") or 0)
                available = max(wallet - locked, 0.0)
                if available > 0:
                    balance[currency] = available

            return balance

        except Exception as e:
            logger.error(f"Failed to fetch balance from Bybit: {e}")
            return {}

    # ==================== Execution Methods ====================

    def create_order(
        self,
        symbol: str,
        side: Side,
        order_type: OrderType,
        quantity: float,
        price: float | None = None,
        stop_price: float | None = None,
        time_in_force: str = "GTC",
        *,
        reduce_only: bool = False,
        position_idx: int | None = None,
    ) -> Order:
        """
        Create a new order.

        Args:
            symbol: Trading pair
            side: Order side (buy/sell)
            order_type: Order type
            quantity: Order quantity
            price: Limit price
            stop_price: Stop price. Derivative buy stops trigger on a rise,
                sell stops on a fall.
            time_in_force: Time in force (GTC, IOC, FOK)
            reduce_only: Restrict a derivative order to reducing a position.
            position_idx: Bybit position index for one-way or hedge mode.

        Returns:
            Order object with order ID
        """
        session = self._get_session()

        try:
            # Build order params
            order_type_map = {
                OrderType.MARKET: "Market",
                OrderType.LIMIT: "Limit",
                OrderType.STOP: "Market",
                OrderType.STOP_LIMIT: "Limit",
            }

            params: dict[str, str | int | bool] = {
                "category": self.category,
                "symbol": symbol.upper(),
                "side": "Buy" if side == Side.BUY else "Sell",
                "orderType": order_type_map.get(order_type, "Limit"),
                "qty": str(quantity),
                "timeInForce": time_in_force,
            }

            if order_type in [OrderType.LIMIT, OrderType.STOP_LIMIT]:
                params["price"] = str(price)

            if order_type in [OrderType.STOP, OrderType.STOP_LIMIT]:
                # STOP triggers a market order, STOP_LIMIT a limit order.
                params["triggerPrice"] = str(stop_price)
                if self.category == "spot":
                    params["orderFilter"] = "StopOrder"
                elif self.category in ("linear", "inverse"):
                    params["triggerDirection"] = 1 if side == Side.BUY else 2

            if self.category == "spot" and (reduce_only or position_idx is not None):
                raise ValueError("Spot orders cannot target a derivative position")
            if reduce_only:
                params["reduceOnly"] = True
            if position_idx is not None:
                params["positionIdx"] = position_idx

            if self.category == "spot" and params["orderType"] == "Market":
                # Spot market orders are sized in quote currency by default;
                # dgbit quantities are always in the base asset.
                params["marketUnit"] = "baseCoin"

            response = session.place_order(**params)

            if response.get("retCode") == 0:
                order_id = response["result"]["orderId"]
                return Order(
                    order_id=order_id,
                    symbol=symbol,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    price=price,
                    status=OrderStatus.OPEN,
                )
            else:
                logger.error(f"Bybit order failed: {response.get('retMsg')}")
                return Order(
                    order_id="",
                    symbol=symbol,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    price=price,
                    status=OrderStatus.REJECTED,
                )

        except Exception as e:
            logger.error(f"Failed to create order on Bybit: {e}")
            return Order(
                order_id="",
                symbol=symbol,
                side=side,
                order_type=order_type,
                quantity=quantity,
                price=price,
                status=OrderStatus.REJECTED,
            )

    def cancel_order(
        self,
        order_id: str,
        symbol: str,
    ) -> bool:
        """
        Cancel an order.

        Args:
            order_id: Order ID
            symbol: Trading pair

        Returns:
            True if successful
        """
        session = self._get_session()

        try:
            response = session.cancel_order(
                category=self.category,
                symbol=symbol.upper(),
                orderId=order_id,
            )
            return response.get("retCode", -1) == 0

        except Exception as e:
            logger.error(f"Failed to cancel order on Bybit: {e}")
            return False

    def get_order(
        self,
        order_id: str,
        symbol: str,
    ) -> Order | None:
        """
        Get order status.

        Args:
            order_id: Order ID
            symbol: Trading pair

        Returns:
            Order object or None
        """
        session = self._get_session()

        try:
            # /v5/order/realtime returns open and recently closed orders when
            # queried by orderId (openOnly is ignored in that case).
            response = session.get_open_orders(
                category=self.category,
                symbol=symbol.upper(),
                orderId=order_id,
            )

            if response.get("retCode") != 0:
                return None

            orders = response.get("result", {}).get("list", [])
            if not orders:
                return None
            order_data = orders[0]

            # Map status
            status_map = {
                "Created": OrderStatus.PENDING,
                "New": OrderStatus.OPEN,
                "PartiallyFilled": OrderStatus.OPEN,
                "Filled": OrderStatus.FILLED,
                "Cancelled": OrderStatus.CANCELLED,
                "Rejected": OrderStatus.REJECTED,
            }

            side_map = {"Buy": Side.BUY, "Sell": Side.SELL}
            type_map = {"Market": OrderType.MARKET, "Limit": OrderType.LIMIT}

            return Order(
                order_id=order_data.get("orderId", ""),
                symbol=order_data.get("symbol", ""),
                side=side_map.get(order_data.get("side", "Buy"), Side.BUY),
                order_type=type_map.get(order_data.get("orderType", "Limit"), OrderType.LIMIT),
                quantity=float(order_data.get("qty", 0)),
                price=float(order_data.get("price", 0)) if order_data.get("price") else None,
                filled_qty=float(order_data.get("cumExecQty", 0)),
                avg_price=float(order_data.get("avgPrice", 0)) if order_data.get("avgPrice") else None,
                status=status_map.get(order_data.get("orderStatus", ""), OrderStatus.PENDING),
                created_at=ms_to_utc(int(order_data["createdTime"])) if order_data.get("createdTime") else utc_now(),
            )

        except Exception as e:
            logger.error(f"Failed to get order from Bybit: {e}")
            return None

    def get_open_orders(
        self,
        symbol: str | None = None,
    ) -> list[Order]:
        """
        Get all open orders.

        Args:
            symbol: Optional symbol filter

        Returns:
            List of open Order objects
        """
        session = self._get_session()

        try:
            params = {
                "category": self.category,
                "openOnly": 0,  # 0 = open orders only
            }
            if symbol:
                params["symbol"] = symbol.upper()

            response = session.get_open_orders(**params)

            if response.get("retCode") != 0:
                return []

            status_map = {
                "Created": OrderStatus.PENDING,
                "Untriggered": OrderStatus.PENDING,
                "New": OrderStatus.OPEN,
                "PartiallyFilled": OrderStatus.OPEN,
            }

            side_map = {"Buy": Side.BUY, "Sell": Side.SELL}
            type_map = {"Market": OrderType.MARKET, "Limit": OrderType.LIMIT}

            return [
                Order(
                    order_id=o.get("orderId", ""),
                    symbol=o.get("symbol", ""),
                    side=side_map.get(o.get("side", "Buy"), Side.BUY),
                    order_type=type_map.get(o.get("orderType", "Limit"), OrderType.LIMIT),
                    quantity=float(o.get("qty", 0)),
                    price=float(o.get("price", 0)) if o.get("price") else None,
                    status=status_map.get(o.get("orderStatus", ""), OrderStatus.PENDING),
                    created_at=ms_to_utc(int(o["createdTime"])) if o.get("createdTime") else utc_now(),
                )
                for o in response["result"]["list"]
            ]

        except Exception as e:
            logger.error(f"Failed to get open orders from Bybit: {e}")
            return []

    def get_positions(self, symbol: str | None = None) -> list[Position]:
        """
        Get derivative positions. Spot returns an empty list without a request.
        Use get_balance() for spot holdings.

        Args:
            symbol: Optional symbol filter

        Returns:
            List of Position objects
        """
        if self.category == "spot":
            return []

        session = self._get_session()

        try:
            params = {"category": self.category}
            if symbol:
                params["symbol"] = symbol.upper()

            response = session.get_positions(**params)

            if response.get("retCode") != 0:
                return []

            positions = []
            for pos in response["result"]["list"]:
                size = float(pos.get("size", 0))
                if size == 0:
                    continue

                side = PositionSide.LONG if pos.get("side", "") == "Buy" else PositionSide.SHORT

                positions.append(Position(
                    symbol=pos.get("symbol", ""),
                    side=side,
                    quantity=size,
                    entry_price=float(pos.get("avgPrice", 0)),
                    mark_price=float(pos.get("markPrice", 0)),
                    unrealized_pnl=float(pos.get("unrealisedPnl", 0)),
                    leverage=float(pos.get("leverage", 1)),
                ))

            return positions

        except Exception as e:
            logger.error(f"Failed to get positions from Bybit: {e}")
            return []

    def close_position(
        self,
        symbol: str,
        side: PositionSide,
        quantity: float | None = None,
    ) -> list[Trade]:
        """
        Submit a reduce-only market order for the requested derivative position.

        Spot has wallet balances, so this method raises NotImplementedError
        without querying positions or selling assets.

        Args:
            symbol: Trading pair
            side: Position side to close
            quantity: Quantity to close (None = all)

        Returns:
            Fills visible in execution history at lookup time. Bybit accepts
            orders asynchronously, so an empty list can also mean a pending
            fill. Check order status before retrying.
        """
        if self.category == "spot":
            raise NotImplementedError("Bybit spot balances cannot be closed as positions")

        if side not in (PositionSide.LONG, PositionSide.SHORT):
            logger.error("Closing a Bybit position requires a long or short side")
            return []

        session = self._get_session()
        symbol = symbol.upper()

        try:
            response = session.get_positions(category=self.category, symbol=symbol)
            if response.get("retCode") != 0:
                logger.error("Bybit position lookup failed: {}", response.get("retMsg"))
                return []

            # In hedge mode both legs can be present in either order.
            position_side = "Buy" if side == PositionSide.LONG else "Sell"
            position = next(
                (p for p in response["result"]["list"]
                 if p["symbol"] == symbol and p["side"] == position_side),
                None,
            )
            if position is None:
                return []

            size = float(position["size"])
            if quantity is None:
                quantity = size
            if not isfinite(size) or not 0 < quantity <= size:
                logger.error("Invalid close quantity {} for position size {}", quantity, size)
                return []

            order = self.create_order(
                symbol=symbol,
                side=Side.SELL if side == PositionSide.LONG else Side.BUY,
                order_type=OrderType.MARKET,
                quantity=quantity,
                reduce_only=True,
                position_idx=position.get("positionIdx"),
            )
        except Exception as e:
            logger.error(f"Failed to close position on Bybit: {e}")
            return []

        if not order.order_id or order.status == OrderStatus.REJECTED:
            return []
        logger.info("Bybit accepted close order {} for {}", order.order_id, symbol)
        return self._get_close_fills(session, order)

    def _get_close_fills(self, session: "HTTP", order: Order) -> list[Trade]:
        """Read the executions already recorded for one accepted close order."""
        params = {"category": self.category, "symbol": order.symbol, "orderId": order.order_id}
        trades: dict[str, Trade] = {}
        seen_cursors = set()
        while True:
            try:
                response = session.get_executions(**params)
                if response.get("retCode") != 0:
                    raise ValueError(response.get("retMsg"))
                result = response["result"]
                fills = result["list"]
            except Exception as e:
                logger.error("Could not read fills for accepted Bybit order {}: {}", order.order_id, e)
                break

            for fill in fills:
                if fill.get("orderId") != order.order_id:
                    continue
                try:
                    price = float(fill["execPrice"])
                    qty = float(fill["execQty"])
                    fee = float(fill["execFee"])
                    if not all(map(isfinite, (price, qty, fee))) or price <= 0 or qty <= 0:
                        raise ValueError("Invalid execution price, quantity or fee")
                    trades[fill["execId"]] = Trade(
                        trade_id=fill["execId"],
                        order_id=order.order_id,
                        symbol=order.symbol,
                        side=order.side,
                        quantity=qty,
                        price=price,
                        fee=fee,
                        fee_currency=fill.get("feeCurrency") or "",
                        timestamp=ms_to_utc(int(fill["execTime"])),
                    )
                except (KeyError, TypeError, ValueError, OverflowError, OSError) as e:
                    logger.warning("Skipping invalid Bybit fill for {}: {}", order.order_id, e)

            cursor = result.get("nextPageCursor")
            if not fills or not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        return list(trades.values())

    def set_leverage(self, symbol: str, leverage: int) -> bool:
        """
        Set position leverage.

        Args:
            symbol: Trading pair
            leverage: Leverage multiplier

        Returns:
            True if successful
        """
        session = self._get_session()

        try:
            response = session.set_leverage(
                category=self.category,
                symbol=symbol.upper(),
                buyLeverage=str(leverage),
                sellLeverage=str(leverage),
            )
            return response.get("retCode", -1) == 0

        except Exception as e:
            logger.error(f"Failed to set leverage on Bybit: {e}")
            return False


# Aliases for backwards compatibility
BybitDataAdapter = BybitAdapter
BybitExecutionAdapter = BybitAdapter
