"""Tests for dgbit_data service message models."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from dgbit_data.models import ServiceRequest, ServiceResponse


def test_service_messages_default_to_utc() -> None:
    request = ServiceRequest(command="GET_KLINES")
    response = ServiceResponse.ok(request.command, request.request_id)
    assert request.timestamp.tzinfo is UTC
    assert response.timestamp.tzinfo is UTC


def test_service_response_fail_keeps_error_field():
    """`error` used to be both a field and a classmethod, so the field was lost."""
    r = ServiceResponse.fail(command="GET_KLINES", request_id="r1", error="boom")
    assert r.success is False
    assert r.error == "boom"
    assert "error" in ServiceResponse.model_fields


def test_service_response_ok():
    r = ServiceResponse.ok(command="GET_KLINES", request_id="r1", data={"n": 1})
    assert r.success is True
    assert r.error is None
    assert r.data == {"n": 1}


def test_unknown_command_returns_failure():
    from dgbit_data.service import DataService

    service = DataService.__new__(DataService)  # skip socket/cache setup
    request = ServiceRequest(command="NOPE", request_id="r2", payload={})
    response = service.handle_command(request)
    assert response.success is False
    assert "Unknown command" in response.error


def test_kline_data_from_dataframe_round_trip():
    """from_dataframe indexed itertuples() rows by column name and raised TypeError."""
    import pandas as pd

    from dgbit_data.models import KlineData

    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime([1_700_000_000_000, 1_700_000_060_000], unit="ms"),
            "open": [1.0, 2.0],
            "high": [1.5, 2.5],
            "low": [0.5, 1.5],
            "close": [1.2, 2.2],
            "volume": [10.0, 20.0],
            "turnover": [12.0, 44.0],
        }
    )

    kd = KlineData.from_dataframe(df, symbol="BTCUSDT")

    assert kd.count == 2
    assert [k.close for k in kd.data] == [1.2, 2.2]
    assert kd.start_time < kd.end_time


@st.composite
def hourly_candles(draw):
    """Generate nonempty series with valid candle bounds and distinct UTC opens."""
    from dgbit_data.models import DataSource, Exchange, Interval, KlineBase, KlineData

    start = datetime(2024, 1, 1, tzinfo=UTC)
    price = st.floats(min_value=0.0001, max_value=1_000_000)
    volume = st.floats(min_value=0, max_value=1_000_000)
    rows = draw(st.lists(st.tuples(price, price, price, price, volume), min_size=1, max_size=24))
    candles = [
        KlineBase(
            timestamp=start + timedelta(hours=i),
            open=opening,
            high=max(opening, closing, high),
            low=min(opening, closing, low),
            close=closing,
            volume=amount,
            turnover=amount * closing,
        )
        for i, (opening, closing, high, low, amount) in enumerate(rows)
    ]
    return KlineData(
        symbol="ETHUSDT",
        exchange=draw(st.sampled_from(Exchange)),
        interval=Interval.H1,
        source=draw(st.sampled_from(DataSource)),
        start_time=start,
        end_time=candles[-1].timestamp,
        count=len(candles),
        data=candles,
    )


@given(candles=hourly_candles())
def test_kline_data_survives_dataframe_round_trip(candles):
    from dgbit_data.models import KlineData

    restored = KlineData.from_dataframe(
        candles.to_dataframe(),
        symbol=candles.symbol,
        exchange=candles.exchange,
        interval=candles.interval,
        source=candles.source,
    )
    assert restored == candles


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2024, 11, 3, 5), datetime(2024, 11, 3, 6)),
        (
            datetime.fromisoformat("2024-11-03T01:00:00-04:00"),
            datetime.fromisoformat("2024-11-03T01:00:00-05:00"),
        ),
    ],
    ids=["naive-utc", "new-york-fall-back"],
)
def test_cache_filters_utc_candles(tmp_path: Path, start: datetime, end: datetime) -> None:
    import pandas as pd

    from dgbit_data.cache import CacheManager
    from dgbit_data.models import DataSource, Interval, KlineData

    times = pd.date_range("2024-11-03 04:00", periods=4, freq="h", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": times,
            "open": 1.0,
            "high": 1.5,
            "low": 0.5,
            "close": 1.2,
            "volume": 10.0,
            "turnover": 12.0,
        }
    )
    candles = KlineData.from_dataframe(df, symbol="BTCUSDT", interval=Interval.H1)
    cache = CacheManager(str(tmp_path))
    cache.save(candles)

    hit = cache.get(candles.symbol, candles.exchange, candles.interval, start, end)

    assert hit is not None
    assert hit.source == DataSource.CACHE
    assert [k.timestamp for k in hit.data] == list(times[1:3])


def _backfill_batch(symbol, interval, start_time, end_time, limit):
    """Return an adapter record at the start of each requested window."""
    from dgbit_data.adapters import Exchange, Kline, KlineData
    from dgbit_data.adapters.base import ms_to_utc

    return KlineData(
        symbol=symbol, exchange=Exchange.BYBIT, interval=interval,
        data=[Kline(ms_to_utc(start_time), 1, 2, 1, 2, 10)],
    )


@pytest.mark.parametrize("interval", ["W", "M"])
def test_calendar_backfill_uses_one_batch(interval: str) -> None:
    from unittest.mock import Mock

    from dgbit_data.adapters import Interval as AdapterInterval
    from dgbit_data.service import DataService

    service = DataService.__new__(DataService)
    adapter = Mock()
    adapter.get_klines.side_effect = _backfill_batch
    service.adapters = {"bybit": adapter}
    service.cache_manager = Mock()
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = datetime(2025, 3, 1, tzinfo=UTC)

    result = service.handle_backfill({
        "symbol": "BTCUSDT", "interval": interval, "start_time": start, "end_time": end,
    })

    assert result["success"], result
    assert result["data"]["batches"] == 1
    adapter.get_klines.assert_called_once_with(
        symbol="BTCUSDT", interval=AdapterInterval.W1 if interval == "W" else AdapterInterval.MN1,
        start_time=int(start.timestamp() * 1000), end_time=int(end.timestamp() * 1000), limit=1000,
    )
    assert service.cache_manager.save.call_args.args[0].interval.value == interval


def test_backfill_window_respects_calendar_and_inclusive_end(monkeypatch: pytest.MonkeyPatch) -> None:
    from dgbit_data import service
    from dgbit_data.models import Interval

    monkeypatch.setattr(service, "_BATCH_LIMIT", 2)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = datetime(2025, 4, 1, tzinfo=UTC)
    assert service._backfill_end(start, end, Interval.MN) == datetime(
        2025, 2, 28, 23, 59, 59, 999000, tzinfo=UTC,
    )
    assert service._backfill_end(start, end, Interval.W1) == datetime(
        2025, 1, 14, 23, 59, 59, 999000, tzinfo=UTC,
    )
    with pytest.raises(ValueError, match="Unsupported"):
        service._backfill_end(start, end, "bogus")


def test_backfill_resumes_at_next_month_without_erasing_first_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from dgbit_data import service
    from dgbit_data.cache import CacheManager
    from dgbit_data.models import Exchange, Interval

    monkeypatch.setattr(service, "_BATCH_LIMIT", 2)
    data_service = service.DataService.__new__(service.DataService)
    adapter = Mock()
    adapter.get_klines.side_effect = _backfill_batch
    data_service.adapters = {"bybit": adapter}
    data_service.cache_manager = CacheManager(str(tmp_path))
    result = data_service.handle_backfill({
        "symbol": "BTCUSDT", "interval": "M", "replace_existing": True,
        "start_time": "2025-01-01T00:00:00Z", "end_time": "2025-04-01T00:00:00Z",
    })

    assert result["success"], result
    assert result["data"]["batches"] == 2
    march = datetime(2025, 3, 1, tzinfo=UTC)
    assert adapter.get_klines.call_args_list[1].kwargs["start_time"] == int(march.timestamp() * 1000)
    cached = data_service.cache_manager.get("BTCUSDT", Exchange.BYBIT, Interval.MN)
    assert cached is not None
    assert [candle.timestamp for candle in cached.data] == [
        datetime(2025, 1, 1, tzinfo=UTC), march,
    ]
