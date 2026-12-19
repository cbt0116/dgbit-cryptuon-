"""One paper position per session. There is no exchange order path."""

import math
from collections.abc import Callable

import pandas as pd

from dgbit_core.trading.position import Position, PositionSide
from dgbit_core.trading.strategy import BaseStrategy, TradeDirection
from dgbit_services.base import Event, EventType
from dgbit_services.execution import (
    ExecutionConfig,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    SimulatedAdapter,
)


class PaperTrader:
    """Apply a strategy to confirmed candles in order, retaining a bounded history."""

    def __init__(
        self,
        symbol: str,
        strategy: BaseStrategy,
        emit: Callable[[Event], None],
        *,
        capital: float = 10000,
        slippage: float = 0,
        window: int = 1000,
    ):
        if not math.isfinite(capital) or capital <= 0 or not 0 <= slippage < 1:
            raise ValueError("Expected positive finite capital and slippage in [0, 1)")
        if window < 1 or strategy.metadata.requires_training:
            raise ValueError("Use a positive window and a strategy that needs no training")
        self.symbol = symbol
        self.strategy = strategy
        self.capital = capital
        self.slippage = slippage
        self.window = window
        self.emit = emit
        self.history = pd.DataFrame()
        self.position: Position | None = None
        self._adapter = SimulatedAdapter(ExecutionConfig(exchange="simulated", testnet=True))

    async def _fill(self, buy: bool, price: float, quantity: float, limit: bool = False) -> float:
        order = Order(
            "",
            self.symbol,
            OrderSide.BUY if buy else OrderSide.SELL,
            OrderType.LIMIT if limit else OrderType.MARKET,
            quantity,
            price=price,
        )
        pending = await self._adapter.create_order(order)
        fill = await self._adapter.execute_order(pending, price)
        if (
            fill.status != OrderStatus.FILLED
            or fill.filled_qty != quantity
            or fill.avg_price != price
        ):
            raise RuntimeError("Expected an exact simulated fill")
        return fill.metadata["fee"]

    def _record(self, position: Position, fee: float, reason: str | None = None) -> None:
        event_type = EventType.TRADE_ENTERED if position.is_open else EventType.TRADE_EXITED
        self.emit(
            Event(
                event_type=event_type.value,
                source="paper",
                timestamp=self.history.timestamp.iat[-1].to_pydatetime(),
                data={
                    "symbol": self.symbol,
                    "side": position.side.value,
                    "quantity": float(position.quantity),
                    "fee": float(fee),
                    "price": float(
                        position.entry_price if position.is_open else position.exit_price
                    ),
                    "capital": float(self.capital),
                    "exit_type": reason,
                },
            )
        )

    async def on_candle(self, frame: pd.DataFrame) -> None:
        """Process a single completed candle, exits before entries at the close."""
        self.strategy.validate_market_data(frame)
        if len(frame) != 1:
            raise ValueError("Expected a single confirmed candle")
        bar = frame.iloc[0]
        now = pd.to_datetime(bar.timestamp, utc=True)
        if (
            pd.isna(now)
            or not all(math.isfinite(x) and x > 0 for x in (bar.low, bar.close, bar.high))
            or not bar.low <= bar.close <= bar.high
        ):
            raise ValueError("Invalid candle")
        if not self.history.empty and now <= self.history.timestamp.iat[-1]:
            return
        frame = frame.assign(timestamp=now, symbol=self.symbol)
        self.history = pd.concat([self.history, frame], ignore_index=True).tail(self.window)
        if self.position:
            pos = self.position
            long = pos.side == PositionSide.LONG
            stop, target = pos.stop_loss_price, pos.take_profit_price
            stopped = bar.low <= stop if long else bar.high >= stop
            reached = bar.high >= target if long else bar.low <= target
            if not (stopped or reached):
                return
            price = stop * (1 - self.slippage if long else 1 + self.slippage) if stopped else target
            fee = await self._fill(not long, price, pos.quantity, limit=not stopped)
            pos.close(price, now)
            self.capital += pos.return_pct() * pos.entry_price * pos.quantity - fee
            self.position = None
            self._record(pos, fee, "stop_loss" if stopped else "take_profit")

        if self.capital <= 0 or len(self.history) < getattr(self.strategy, "slow_period", 1):
            return
        signal = self.strategy.should_enter(self.history)
        if not signal[0]:
            return
        direction = signal[2] if len(signal) == 3 else TradeDirection.LONG
        if direction not in (TradeDirection.LONG, TradeDirection.SHORT):
            raise ValueError("Paper entries require LONG or SHORT")
        long = direction == TradeDirection.LONG
        budget = float(self.strategy.calculate_position_size(self.capital, signal[1]))
        if not 0 <= budget <= self.capital:
            raise ValueError("Invalid position budget")
        if not budget:
            return
        price = float(bar.close) * (1 + self.slippage if long else 1 - self.slippage)
        target, stop = self.strategy.calculate_exit_prices(price, direction)
        quantity = budget / price
        fee = await self._fill(long, price, quantity)
        self.capital -= fee
        self.position = Position(
            self.symbol, PositionSide(direction.value), price, now, quantity, target, stop
        )
        self._record(self.position, fee)
