"""Tests for dgbit_data service message models."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC_DIR))

from dgbit_data.models import ServiceRequest, ServiceResponse  # noqa: E402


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
