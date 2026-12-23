"""CacheManager tests (#25). Offline: everything is written under tmp_path."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval, KlineBase, KlineData

START = datetime(2026, 1, 1, tzinfo=UTC)


def _klines(first_hour: int, count: int) -> KlineData:
    """Hourly candles starting ``first_hour`` hours after START."""
    candles = [
        KlineBase(
            timestamp=START + timedelta(hours=first_hour + i),
            open=100.0 + i,
            high=101.0 + i,
            low=99.0 + i,
            close=100.5 + i,
            volume=10.0,
            turnover=1000.0,
        )
        for i in range(count)
    ]
    return KlineData(
        symbol="BTCUSDT",
        exchange=Exchange.BYBIT,
        interval=Interval.H1,
        start_time=candles[0].timestamp,
        end_time=candles[-1].timestamp,
        count=count,
        data=candles,
    )


def test_metadata_describes_the_merged_file(tmp_path):
    cache = CacheManager(cache_dir=str(tmp_path))
    cache.save(_klines(0, 10))  # hours 0..9
    info = cache.save(_klines(5, 10))  # hours 5..14, overlaps 5..9

    expected_end = START + timedelta(hours=14)
    assert info.start_time == START
    assert info.end_time == expected_end
    assert info.record_count == 15

    stored = cache.get_info("BTCUSDT", Exchange.BYBIT, Interval.H1)
    assert stored.start_time == START
    assert stored.end_time == expected_end
    assert stored.record_count == 15

    meta = json.loads(next(tmp_path.glob("*.meta.json")).read_text())
    assert meta["record_count"] == 15
    assert datetime.fromisoformat(meta["start_time"]) == START
    assert datetime.fromisoformat(meta["end_time"]) == expected_end

    data = cache.get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    assert data.count == 15


def test_status_reports_the_parquet_file_size(tmp_path):
    cache = CacheManager(cache_dir=str(tmp_path))
    cache.save(_klines(0, 10))
    parquet = next(tmp_path.glob("*.parquet"))

    status = cache.get_status()

    assert status.total_files == 1
    assert status.total_size_bytes == parquet.stat().st_size > 0
    assert status.symbol_details[0].file_path == str(parquet)
    assert status.symbol_details[0].file_size_bytes > 0


def test_get_info_points_at_the_parquet_file(tmp_path):
    cache = CacheManager(cache_dir=str(tmp_path))
    saved = cache.save(_klines(0, 3))

    info = cache.get_info("BTCUSDT", Exchange.BYBIT, Interval.H1)

    assert info.file_path == saved.file_path
    assert Path(info.file_path).suffix == ".parquet"
    assert Path(info.file_path).exists()


def test_first_write_sorts_and_deduplicates_candles(tmp_path):
    """The first save must store candles in ascending timestamp order with
    repeated timestamps keeping the last supplied candle, so that
    get(limit=1) returns the newest candle (#118)."""
    cache = CacheManager(cache_dir=str(tmp_path))
    base = _klines(0, 3)  # hours 0, 1, 2
    later = base.data[2].model_copy(update={"close": 999.0})
    candles = [base.data[2], base.data[0], later, base.data[1]]
    data = KlineData(
        symbol="BTCUSDT",
        exchange=Exchange.BYBIT,
        interval=Interval.H1,
        start_time=base.data[0].timestamp,
        end_time=base.data[2].timestamp,
        count=len(candles),
        data=candles,
    )

    info = cache.save(data)

    assert info.record_count == 3
    stored = pd.read_parquet(next(tmp_path.glob("*.parquet")))
    assert stored["timestamp"].is_monotonic_increasing
    hour2 = stored[stored["timestamp"] == START + timedelta(hours=2)]
    assert len(hour2) == 1
    assert hour2.iloc[0]["close"] == 999.0

    newest = cache.get("BTCUSDT", Exchange.BYBIT, Interval.H1, limit=1)
    assert newest.count == 1
    assert newest.data[0].timestamp == START + timedelta(hours=2)
    assert newest.data[0].close == 999.0
