"""Offline health and candle tests for the ccxt adapters."""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from dgbit_data.adapters import BinanceAdapter, CoinbaseAdapter, OKXAdapter
from dgbit_data.adapters.base import ExchangeConfig, Interval


@pytest.fixture(params=[BinanceAdapter, CoinbaseAdapter, OKXAdapter])
def adapter_client(request):
    adapter = request.param(config=ExchangeConfig(testnet=True))
    client = Mock(spec=['fetch_time', 'fetch_ohlcv'])
    if isinstance(adapter, BinanceAdapter):
        adapter._spot_client = client
    else:
        adapter._client = client
    return adapter, client


@pytest.mark.parametrize('fails', [False, True], ids=['healthy', 'unavailable'])
def test_health_check_uses_server_time(adapter_client, fails):
    adapter, client = adapter_client
    if fails:
        client.fetch_time.side_effect = RuntimeError('Exchange unavailable')

    assert adapter.health_check() is (not fails)
    client.fetch_time.assert_called_once_with()


def test_klines_request_and_conversion(adapter_client):
    adapter, client = adapter_client
    start = 1_700_000_000_000
    end = start + 3_600_000
    client.fetch_ohlcv.return_value = [[start, 100.0, 110.0, 90.0, 105.0, 2.0]]

    result = adapter.get_klines(
        'BTC/USDT', Interval.H1, start_time=start, end_time=end, limit=10,
    )

    if isinstance(adapter, BinanceAdapter):
        client.fetch_ohlcv.assert_called_once_with(
            symbol='BTC/USDT', timeframe='1h',
            params={'limit': 10, 'startTime': start, 'endTime': end},
        )
    elif isinstance(adapter, CoinbaseAdapter):
        client.fetch_ohlcv.assert_called_once_with(
            'BTC-USDT', 3600,
            params={'granularity': 3600, 'limit': 10, 'start': str(start), 'end': str(end)},
        )
    else:
        client.fetch_ohlcv.assert_called_once_with(
            'BTC-USDT', timeframe='1h',
            params={'limit': 10, 'start': str(start), 'end': str(end)},
        )
    assert result.exchange == adapter.exchange
    assert result.interval == Interval.H1
    assert result.count == 1
    candle = result.data[0]
    assert candle.timestamp == datetime.fromtimestamp(start / 1000, tz=UTC)
    assert (candle.open, candle.high, candle.low, candle.close, candle.volume) == (
        100.0, 110.0, 90.0, 105.0, 2.0,
    )


def test_klines_failure_returns_empty_data(adapter_client):
    adapter, client = adapter_client
    client.fetch_ohlcv.side_effect = RuntimeError('Exchange unavailable')

    result = adapter.get_klines('BTC/USDT', Interval.H1)

    assert result.exchange == adapter.exchange
    assert result.interval == Interval.H1
    assert result.data == []
    client.fetch_ohlcv.assert_called_once()
