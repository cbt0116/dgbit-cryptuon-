"""Replay identical breakouts through Backtester and the real SimulatedAdapter.

The adapter fills at a supplied price and uses wall time, so the replay drives
brackets independently and labels fills with candle time. Opposite simulated
fills offset cash but occupy separate side buckets. We compare one-unit returns,
not position accounting or live execution. No slippage is applied. Per-fill
fees can differ from a flat round trip by fee * abs(exit / entry - 1).
"""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import pytest

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import BaseStrategy, TradeDirection
from dgbit_services.execution import (
    ExecutionConfig,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    SimulatedAdapter,
)

FEE = 0.001
SYMBOL = "BTCUSDT"
ABS_TOL = 1e-10


class Breakout(BaseStrategy):
    """Buy a close above the previous high and sell a close below the previous low."""

    def __init__(self):
        super().__init__(take_profit_pct=0.02, stop_loss_pct=0.01)

    def generate_signal(self, data: pd.DataFrame) -> float:
        if len(data) < 2:
            return 0.0
        close = data.close.iat[-1]
        if close > data.high.iat[-2]:
            return 1.0
        if close < data.low.iat[-2]:
            return -1.0
        return 0.0

    def should_enter(self, data: pd.DataFrame) -> tuple[bool, float, TradeDirection]:
        signal = self.generate_signal(data)
        side = TradeDirection.SHORT if signal < 0 else TradeDirection.LONG
        return signal != 0, abs(signal), side


@dataclass
class Fill:
    time: pd.Timestamp
    side: OrderSide
    price: float
    fee: float


async def fill(
    adapter: SimulatedAdapter, time: pd.Timestamp, side: OrderSide, price: float
) -> Fill:
    before = (await adapter.get_balance())["USDT"]
    order = Order("", SYMBOL, side, OrderType.MARKET, quantity=1.0)
    pending = await adapter.create_order(order)
    executed = await adapter.execute_order(pending, price)
    assert executed.status == OrderStatus.FILLED
    assert executed.filled_qty == 1.0
    after = (await adapter.get_balance())["USDT"]
    cash_flow = -executed.avg_price if side == OrderSide.BUY else executed.avg_price
    charged = before + cash_flow - after
    assert charged == pytest.approx(FEE * executed.avg_price, abs=ABS_TOL)
    return Fill(time, executed.side, executed.avg_price, charged)


async def simulated_fills(candles: pd.DataFrame) -> list[Fill]:
    adapter = SimulatedAdapter(ExecutionConfig(exchange="simulated", testnet=True))
    strategy = Breakout()
    fills = []
    bracket = None
    for i, bar in enumerate(candles.itertuples()):
        if bracket is not None:
            side, target, stop = bracket
            long = side == OrderSide.BUY
            hit_stop = bar.low <= stop if long else bar.high >= stop
            hit_target = bar.high >= target if long else bar.low <= target
            if not (hit_stop or hit_target):
                continue
            opposite = OrderSide.SELL if long else OrderSide.BUY
            fills.append(await fill(adapter, bar.timestamp, opposite, stop if hit_stop else target))
            bracket = None

        enter, _, direction = strategy.should_enter(candles.iloc[: i + 1])
        if enter:
            side = OrderSide.BUY if direction == TradeDirection.LONG else OrderSide.SELL
            entry = await fill(adapter, bar.timestamp, side, bar.close)
            bracket = (side, *strategy.calculate_exit_prices(entry.price, direction))
            fills.append(entry)
    assert bracket is None
    return fills


async def test_execution_parity():
    candles = pd.read_csv(
        Path(__file__).parent / "data" / "parity.csv", parse_dates=["timestamp"]
    ).assign(symbol=SYMBOL)
    fills = await simulated_fills(candles)
    engine = Backtester(BacktestConfig(train_split=0, transaction_fee=FEE))
    engine.strategy = Breakout()
    result = engine.run(candles.copy())

    assert len(fills) == len(result.trades) == 8
    assert result.metrics["total_trades"] == len(engine.positions) == 4
    assert [f.side for f in fills[::2]] == [OrderSide.BUY, OrderSide.SELL] * 2
    assert [t.exit_type for t in result.trades[1::2]] == [
        "take_profit",
        "take_profit",
        "stop_loss",
        "stop_loss",
    ]
    for i, position in enumerate(engine.positions):
        entry, exit_ = result.trades[2 * i : 2 * i + 2]
        opened, closed = fills[2 * i : 2 * i + 2]
        assert (entry.action, exit_.action) == ("entry", "exit")
        assert (entry.timestamp, exit_.timestamp) == (opened.time, closed.time)
        assert (entry.price, exit_.price) == pytest.approx(
            (opened.price, closed.price), abs=ABS_TOL
        )
        long = opened.side == OrderSide.BUY
        assert position.side.value == ("long" if long else "short")
        assert closed.side != opened.side
        gross = (closed.price / opened.price - 1) * (1 if long else -1)
        simulated_fee = (opened.fee + closed.fee) / opened.price
        backtest_fee = gross - exit_.pnl_pct / 100
        assert backtest_fee == pytest.approx(simulated_fee, abs=FEE * abs(gross) + ABS_TOL)
