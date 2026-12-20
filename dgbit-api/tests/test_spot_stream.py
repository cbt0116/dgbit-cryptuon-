"""Offline V5 replay. The fixture contains synthetic snapshots and a duplicate."""

import json
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest
from pybit.unified_trading import HTTP, WebSocket

from dgbit_core.data.data_fetcher import BybitDataFetcher
from dgbit_core.data.fetcher import BybitDataSource, DataFetcher, DataFetcherConfig


@pytest.fixture
def socket(monkeypatch):
    monkeypatch.setattr("pybit.unified_trading.HTTP", Mock(return_value=Mock(spec=HTTP)))
    factory = Mock(return_value=Mock(spec=WebSocket))
    monkeypatch.setattr("pybit.unified_trading.WebSocket", factory)
    return factory


@pytest.mark.parametrize("client", [BybitDataFetcher, BybitDataSource, DataFetcher])
def test_confirmed_candles(socket, client):
    received = []
    if client is BybitDataFetcher:
        ws = client(testnet=True).stream_klines("BTCUSDT", received.append)
    elif client is BybitDataSource:
        ws = client(testnet=True).stream_klines("BTCUSDT", "1", received.append)
    else:
        ws = client(DataFetcherConfig(testnet=True)).stream_klines("BTCUSDT", "1", received.append)
    socket.assert_called_once_with(testnet=True, channel_type="spot")
    assert ws is socket.return_value
    args = ws.kline_stream.call_args.kwargs
    assert (args["symbol"], args["interval"]) == ("BTCUSDT", "1")
    messages = json.loads((Path(__file__).parent / "data/spot_stream.json").read_text())
    for message in messages:
        args["callback"](message)
    assert len(received) == 4
    frame = pd.concat(received, ignore_index=True)
    assert list(frame.timestamp) == list(pd.date_range("2025-01-01", periods=4, freq="min"))
    assert list(frame.close) == [100, 100, 99, 100]
    assert frame.iloc[1, 1:].tolist() == [100, 103, 99.5, 100, 4.5, 450]


def test_invalid_rows_do_not_hide_later_closes(socket):
    received = []
    ws = BybitDataSource(testnet=False).stream_klines("ETHUSDT", "60", received.append)
    socket.assert_called_once_with(testnet=False, channel_type="spot")
    args = ws.kline_stream.call_args.kwargs
    assert args["interval"] == "60"
    valid = {
        "start": 1000,
        "confirm": True,
        "open": 2,
        "high": 3,
        "low": 1,
        "close": 2,
        "volume": 1,
        "turnover": 2,
    }
    args["callback"]({"data": {}})
    args["callback"](
        {
            "data": [
                None,
                {"confirm": True},
                dict(valid, close="nan"),
                dict(valid, confirm="false"),
                valid,
            ]
        }
    )
    assert len(received) == 1 and received[0].close.iat[0] == 2


def test_failed_subscription_closes_socket(socket):
    socket.return_value.kline_stream.side_effect = ValueError("invalid symbol")
    with pytest.raises(ValueError, match="invalid symbol"):
        BybitDataFetcher(testnet=True).stream_klines("INVALID", Mock())
    socket.return_value.exit.assert_called_once_with()
