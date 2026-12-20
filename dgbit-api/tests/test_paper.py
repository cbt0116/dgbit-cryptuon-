"""Paper sessions exercise only the local simulated execution adapter."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from click.testing import CliRunner
from pybit.unified_trading import WebSocket

from dgbit_cli import cli
from dgbit_cli.paper import _stream
from dgbit_core.trading import BaseStrategy, TradeDirection
from dgbit_core.trading.paper import PaperTrader
from dgbit_services.base import EventPublisher
from dgbit_services.execution import SimulatedAdapter

DATA = Path(__file__).parent / "data"


class Once(BaseStrategy):
    def __init__(self, side):
        super().__init__(take_profit_pct=0.02, stop_loss_pct=0.01, position_size_pct=0.5)
        self.side = side

    def generate_signal(self, data):
        return float(data.timestamp.iat[-1].minute == 0)

    def should_enter(self, data):
        return self.generate_signal(data) > 0, 1.0, self.side


def bar(minute=0, low=99.5, high=100.5):
    return pd.DataFrame(
        [
            {
                "timestamp": f"2025-01-01T00:{minute:02d}:00Z",
                "low": low,
                "high": high,
                "open": 100,
                "close": 100,
                "volume": 1,
            }
        ]
    )


@pytest.mark.parametrize("side", [TradeDirection.LONG, TradeDirection.SHORT])
@pytest.mark.parametrize("stop", [True, False])
async def test_bracket_fees_and_bounded_history(side, stop):
    events = []
    trader = PaperTrader("BTCUSDT", Once(side), events.append, capital=1000, window=2)
    assert isinstance(trader._adapter, SimulatedAdapter)
    await trader.on_candle(bar(0, 95, 105))
    await trader.on_candle(bar(1))
    await trader.on_candle(bar(1, 95, 105))
    await trader.on_candle(bar(0))
    assert len(events) == 1 and trader.position.is_open
    long = side == TradeDirection.LONG
    await trader.on_candle(bar(2, 95 if stop or not long else 100, 105 if stop or long else 100))
    assert len(trader.history) == 2 and trader.position is None
    assert [e.event_type for e in events] == ["trade.entered", "trade.exited"]
    # Integer candles can supply NumPy scalars. Both fills must cross the JSON bus.
    assert [json.loads(e.to_bytes())["data"]["price"] for e in events] == [
        e.data["price"] for e in events
    ]
    assert events[0].data["quantity"] == 5 and events[0].data["fee"] == 0.5
    assert events[1].data["exit_type"] == ("stop_loss" if stop else "take_profit")
    price = (99 if long else 101) if stop else (102 if long else 98)
    assert events[1].data["price"] == price
    assert events[1].data["fee"] == pytest.approx(price * 0.005)
    assert trader.capital == pytest.approx(999.5 + (-5 if stop else 10) - price * 0.005)


@pytest.mark.parametrize("side,sign", [(TradeDirection.LONG, 1), (TradeDirection.SHORT, -1)])
async def test_market_slippage(side, sign):
    events = []
    trader = PaperTrader("BTCUSDT", Once(side), events.append, capital=1000, slippage=0.01)
    await trader.on_candle(bar())
    await trader.on_candle(bar(1, 90, 110))
    assert events[0].data["price"] == 100 + sign
    assert events[0].data["quantity"] == pytest.approx(500 / (100 + sign))
    assert events[1].data["price"] == pytest.approx((100 + sign) * (1 - sign * 0.01) ** 2)


async def test_bad_inputs():
    with pytest.raises(ValueError, match="slippage"):
        PaperTrader("BTCUSDT", Once(TradeDirection.LONG), Mock(), slippage=float("nan"))
    trader = PaperTrader("BTCUSDT", Once(TradeDirection.BOTH), Mock())
    with pytest.raises(ValueError, match="candle"):
        await trader.on_candle(bar(low=101))
    with pytest.raises(ValueError, match="LONG or SHORT"):
        await trader.on_candle(bar())


def test_cli_replay_publishes_logged_fills(monkeypatch, tmp_path):
    publisher = Mock(spec=EventPublisher)
    monkeypatch.setattr("dgbit_services.base.EventPublisher", Mock(return_value=publisher))
    log = tmp_path / "paper.jsonl"
    result = CliRunner().invoke(
        cli,
        [
            "paper",
            "run",
            "--strategy",
            "ma_crossover",
            "--replay",
            str(DATA / "ma.csv"),
            "--log",
            str(log),
        ],
    )
    assert result.exit_code == 0, result.output
    events = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(events) >= 2
    assert [e["event_type"] for e in events[:2]] == ["trade.entered", "trade.exited"]
    assert all(e["source"] == "paper" for e in events)
    assert events == [call.args[0].model_dump() for call in publisher.publish.call_args_list]
    publisher.close.assert_called_once()


async def test_paper_v5_replay(monkeypatch):
    # This integration check runs once the shared V5 handler in #66 is present.
    stream = pytest.importorskip("dgbit_core.data.stream")
    ws = Mock(spec=WebSocket)
    factory = Mock(return_value=ws)
    monkeypatch.setattr("pybit.unified_trading.WebSocket", factory)
    events = []
    trader = PaperTrader("BTCUSDT", Once(TradeDirection.LONG), events.append)
    frames = []
    stream.stream_spot("BTCUSDT", "1", frames.append, testnet=True)
    callback = ws.kline_stream.call_args.kwargs["callback"]
    for message in json.loads((DATA / "spot_stream.json").read_text()):
        callback(message)
    for frame in frames:
        await trader.on_candle(frame)
    assert [event.data["price"] for event in events] == [100, 102]
    assert events[1].timestamp.minute == 1
    assert len(trader.history) == 4


async def test_testnet_input_closes_socket_even_if_strategy_fails(monkeypatch):
    ws = Mock(spec=WebSocket)

    def subscribe(symbol, interval, enqueue, *, testnet):
        assert (symbol, interval, testnet) == ("BTCUSDT", "15", True)
        enqueue(bar())
        return ws

    monkeypatch.setitem(
        sys.modules, "dgbit_core.data.stream", SimpleNamespace(stream_spot=subscribe)
    )
    trader = PaperTrader("BTCUSDT", Once(TradeDirection.BOTH), Mock())
    with pytest.raises(ValueError, match="LONG or SHORT"):
        await _stream(trader, "15", None)
    ws.exit.assert_called_once_with()
