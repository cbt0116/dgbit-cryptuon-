"""Offline tests for importing Freqtrade files through the data CLI."""

import pandas as pd
import pytest
from click.testing import CliRunner

from dgbit_cli import cli
from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval, KlineData


@pytest.fixture
def candle_frame():
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-01-01T02:00Z", "2026-01-01T01:00Z"]),
        "open": [100.0, 96.5],
        "high": [105.0, 101.0],
        "low": [99.0, 95.0],
        "close": [102.0, 100.0],
        "volume": [4.25, 5.75],
    })


@pytest.mark.parametrize("extension", ["feather", "parquet", "json", "json.gz"])
def test_freqtrade_import_matches_csv(tmp_path, candle_frame, extension):
    path = tmp_path / f"BTC_USDT-1h.{extension}"
    if extension == "feather":
        candle_frame.to_feather(path)
    elif extension == "parquet":
        candle_frame.to_parquet(path)
    else:
        candle_frame.to_json(path, orient="values", date_unit="ms")

    cache_path = tmp_path / "cache"
    command = ["data", "import-freqtrade", str(path), "--cache-dir", str(cache_path)]
    runner = CliRunner()
    assert runner.invoke(cli, command).exit_code == 0
    assert runner.invoke(cli, command).exit_code == 0

    csv_path = tmp_path / "expected.csv"
    candle_frame.rename(columns={"date": "timestamp"}).to_csv(csv_path, index=False)
    csv = pd.read_csv(csv_path, parse_dates=["timestamp"]).sort_values("timestamp")
    expected = KlineData.from_dataframe(csv.assign(turnover=0), "BTCUSDT", interval=Interval.H1)
    actual = CacheManager(str(cache_path)).get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    assert actual is not None
    assert actual.data == expected.data


def test_freqtrade_import_separates_contracts_and_filters_intervals(tmp_path, candle_frame):
    downloads = tmp_path / "bybit"
    futures = downloads / "futures"
    futures.mkdir(parents=True)
    candle_frame.to_feather(downloads / "BTC_USDT-1h.feather")
    candle_frame.to_feather(downloads / "BTC_USDT-5m.feather")
    candle_frame.assign(volume=50).to_feather(futures / "BTC_USDT_USDT-1h-futures.feather")
    (downloads / "unknown.txt").write_text("unrelated", encoding="utf-8")
    cache = tmp_path / "cache"
    result = CliRunner().invoke(
        cli, ["data", "import-freqtrade", str(downloads), "--timeframe", "1h", "--cache-dir", str(cache)]
    )
    assert result.exit_code == 0, result.output
    assert "Skipping unknown.txt" in result.output
    spot_cache = CacheManager(str(cache))
    future_cache = CacheManager(str(cache / "futures"))
    assert spot_cache.get("BTCUSDT", Exchange.BYBIT, Interval.M5) is None
    spot = spot_cache.get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    derivative = future_cache.get("BTCUSDT", Exchange.BYBIT, Interval.H1)
    assert spot and derivative
    assert [row.volume for row in spot.data] == [5.75, 4.25]
    assert [row.volume for row in derivative.data] == [50, 50]
