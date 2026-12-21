"""Offline integration of public Bybit archive parsing, aggregation, and caching."""

import gzip
from io import BytesIO

import pyarrow.parquet as pq
import pytest
from click.testing import CliRunner

from dgbit_cli import cli
from dgbit_data import archive
from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval


def test_archive_backfill_uses_utc_and_keeps_raw_trades(tmp_path, monkeypatch):
    url = "https://public.bybit.com/trading/BTCUSDT/BTCUSDT2026-11-01.csv.gz"
    table = gzip.compress(
        b"timestamp,symbol,side,size,price,trdMatchID\n"
        b"1793491209.5,BTCUSDT,Buy,2,103,a\n"
        b"1793491200.25,BTCUSDT,Sell,1,101,b\n"
        b"1793491209.5,BTCUSDT,Sell,0.5,102,c\n"
        b"1793491260.0,BTCUSDT,Buy,3,106,d\n"
    )
    requests = []

    def open_fixture(request, *, timeout):
        assert timeout == 30
        requests.append(request)
        return BytesIO(table)

    monkeypatch.setattr(archive, "urlopen", open_fixture)
    command = [
        "data", "backfill-archive", "--symbol", "btcusdt", "--start", "2026-11-01",
        "--end", "2026-11-01", "--interval", "1", "--cache-dir", str(tmp_path),
    ]
    runner = CliRunner()
    for _ in range(2):
        result = runner.invoke(cli, command)
        assert result.exit_code == 0, result.output
        assert "cached 2" in result.output

    assert requests == [url, url]
    cache = CacheManager(str(tmp_path / "futures"))
    data = cache.get("BTCUSDT", Exchange.BYBIT, Interval.M1)
    assert data is not None
    first, second = data.data
    assert first.timestamp.isoformat() == "2026-11-01T00:00:00+00:00"
    assert second.timestamp.isoformat() == "2026-11-01T00:01:00+00:00"
    assert (first.open, first.high, first.low, first.close, first.volume, first.turnover) == (
        101, 103, 101, 102, 3.5, 358
    )
    assert (second.open, second.close, second.volume) == (106, 106, 3)
    raw = pq.read_table(tmp_path / "futures/trades/BTCUSDT/2026-11-01.parquet")
    assert raw.num_rows == 4
    assert raw.schema.metadata[b"source"].decode() == url
    assert raw.schema.metadata[b"archive_filename"] == b"BTCUSDT2026-11-01.csv.gz"


@pytest.mark.parametrize(
    "csv",
    [
        b"date,price\n2026-11-01,1\n",
        b"timestamp,symbol,price,size\n1793491200,ETHUSDT,1,1\n",
        b"timestamp,symbol,price,size\n1793491199,BTCUSDT,1,1\n",
    ],
)
def test_archive_rejects_wrong_schema_symbol_or_day(csv, monkeypatch):
    from datetime import date

    monkeypatch.setattr(archive, "urlopen", lambda *a, **kw: BytesIO(gzip.compress(csv)))
    with pytest.raises(ValueError):
        archive.download_archive("BTCUSDT", date(2026, 11, 1))
