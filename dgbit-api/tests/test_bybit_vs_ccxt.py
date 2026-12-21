"""Compare the Bybit V5 adapter with ccxt using offline public responses."""

import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import ccxt
import pytest
from pybit.unified_trading import HTTP

from dgbit_data.adapters.base import ExchangeConfig, Interval
from dgbit_data.adapters.bybit import BybitAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "bybit_v5"


def make_adapter(category="spot"):
    adapter = BybitAdapter(config=ExchangeConfig(testnet=True), category=category)
    session = Mock(spec=HTTP)
    adapter._session = session
    return adapter, session


def load_response(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("interval", "wire_interval", "older", "newer"),
    [
        (Interval.M1, "1", 1706745600000, 1706745660000),
        (Interval.D1, "D", 1706745600000, 1706832000000),
        (Interval.W1, "W", 1706486400000, 1707091200000),
        (Interval.MN1, "M", 1706745600000, 1709251200000),
    ],
    ids=["1m", "1D", "1W", "1M"],
)
def test_spot_klines_match_ccxt(interval, wire_interval, older, newer):
    response = {
        "retCode": 0,
        "result": {
            "category": "spot",
            "symbol": "BTCUSDT",
            "list": [
                [str(newer), "104", "108", "103", "106", "2.5", "265"],
                [str(older), "100", "105", "99", "104", "1.5", "153"],
            ],
        },
    }
    compare_klines(response, interval, wire_interval)


def test_inverse_hourly_klines_match_ccxt():
    compare_klines(load_response("kline-inverse-60"), Interval.H1, "60")


def compare_klines(response, interval, wire_interval):
    result = response["result"]
    category = result["category"]
    symbol = result["symbol"]
    adapter, session = make_adapter(category)
    session.get_kline.return_value = response

    candles = adapter.get_klines(symbol, interval, limit=len(result["list"])).data
    session.get_kline.assert_called_once_with(
        category=category, symbol=symbol, interval=wire_interval, limit=len(result["list"])
    )

    exchange = ccxt.bybit()
    market = {"inverse": category == "inverse"}
    expected = sorted(exchange.parse_ohlcv(row, market) for row in result["list"])
    assert [round(candle.timestamp.timestamp() * 1000) for candle in candles] == [
        row[0] for row in expected
    ]
    for candle, row in zip(candles, expected, strict=True):
        actual_ohlcv = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        assert actual_ohlcv == pytest.approx(row[1:])
    turnover_index = 5 if market["inverse"] else 6
    assert [candle.turnover for candle in candles] == pytest.approx(
        [float(row[turnover_index]) for row in reversed(result["list"])]
    )


@pytest.mark.parametrize("category", ["spot", "linear"])
def test_instrument_limits_match_ccxt(category, monkeypatch):
    response = load_response(f"instruments-{category}")
    adapter, session = make_adapter(category)
    session.get_instruments_info.return_value = response
    exchange = ccxt.bybit()
    # ccxt parses instruments in its category-specific fetch methods.
    def instruments_response(request):
        assert request["category"] == category
        if request.get("status") == "PreLaunch":
            return {"retCode": 0, "result": {"list": [], "nextPageCursor": ""}}
        return response

    public_instruments = Mock(side_effect=instruments_response)
    monkeypatch.setattr(exchange, "publicGetV5MarketInstrumentsInfo", public_instruments)
    if category == "spot":
        [market] = exchange.fetch_spot_markets({})
    else:
        [market] = exchange.fetch_future_markets({"category": category})

    [symbol] = adapter.get_symbols()
    session.get_instruments_info.assert_called_once_with(category=category)
    public_instruments.assert_called()
    assert (symbol.symbol, symbol.base, symbol.quote) == (
        market["id"], market["base"], market["quote"]
    )
    # dgbit exposes decimal places. Both recorded step sizes are powers of ten.
    assert Decimal(1).scaleb(-symbol.precision) == Decimal(str(market["precision"]["price"]))
    assert Decimal(1).scaleb(-symbol.quantity_precision) == Decimal(str(market["precision"]["amount"]))
    assert symbol.min_quantity == pytest.approx(market["limits"]["amount"]["min"])
    assert symbol.min_value == pytest.approx(market["limits"]["cost"]["min"])


def test_spot_ticker_matches_ccxt():
    response = load_response("tickers-spot")
    [row] = response["result"]["list"]
    adapter, session = make_adapter()
    session.get_tickers.return_value = response

    [ticker] = adapter.get_tickers(row["symbol"])
    session.get_tickers.assert_called_once_with(category="spot", symbol=row["symbol"])
    expected = ccxt.bybit().parse_ticker({**row, "time": response["time"]})
    assert ticker.symbol == row["symbol"]
    assert round(ticker.timestamp.timestamp() * 1000) == expected["timestamp"]
    assert ticker.price == pytest.approx(expected["last"])
    assert ticker.price_24h == pytest.approx(expected["open"])
    assert ticker.high_24h == pytest.approx(expected["high"])
    assert ticker.low_24h == pytest.approx(expected["low"])
    assert ticker.change_24h == pytest.approx(expected["percentage"])
    assert ticker.volume_24h == pytest.approx(expected["baseVolume"])
