"""Read Bybit's public daily linear futures trade archive."""

import re
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from dgbit_data.cache import CacheManager
from dgbit_data.models import DataSource, Interval, KlineData

ARCHIVE_ROOT = "https://public.bybit.com/trading"


def archive_url(symbol: str, day: date) -> str:
    """Return the archive URL for a supported linear contract."""
    if not re.fullmatch(r"[A-Z0-9]+(?:USDT|USDC|PERP)", symbol):
        raise ValueError("expected a Bybit linear futures symbol, such as BTCUSDT")
    return f"{ARCHIVE_ROOT}/{symbol}/{symbol}{day:%Y-%m-%d}.csv.gz"


def download_archive(symbol: str, day: date) -> pd.DataFrame:
    """Download and validate the trades for one UTC day, preserving file order."""
    url = archive_url(symbol, day)
    with urlopen(url, timeout=30) as response:
        trades = pd.read_csv(response, compression="gzip")
    required = {"timestamp", "symbol", "price", "size"}
    if trades.empty or not required.issubset(trades.columns):
        raise ValueError("archive is missing trades or required columns")
    if not trades["symbol"].eq(symbol).all():
        raise ValueError(f"archive contains a symbol other than {symbol}")

    values = trades[["timestamp", "price", "size"]].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(values.to_numpy(dtype=float)).all():
        raise ValueError("archive contains non-finite timestamps, prices, or sizes")
    if (values[["price", "size"]] <= 0).any().any():
        raise ValueError("archive prices and sizes must be positive")
    timestamp = pd.to_datetime(values["timestamp"], unit="s", utc=True)
    start = pd.Timestamp(day, tz="UTC")
    if not ((timestamp >= start) & (timestamp < start + pd.Timedelta(days=1))).all():
        raise ValueError(f"archive contains trades outside {day} UTC")
    return trades.assign(timestamp=timestamp, price=values["price"], size=values["size"])


def archive_klines(trades: pd.DataFrame, symbol: str, interval: Interval) -> KlineData:
    """Aggregate ordered trade prices and quantities into UTC OHLCV buckets."""
    if interval in (Interval.W1, Interval.MN):
        raise ValueError("a daily archive cannot produce complete weekly or monthly candles")
    frequency = "1D" if interval == Interval.D1 else f"{interval.value}min"
    ordered = trades.sort_values("timestamp", kind="stable")
    ordered = ordered.assign(
        bucket=ordered["timestamp"].dt.floor(frequency),
        quote_value=ordered["price"] * ordered["size"],
    )
    candles = ordered.groupby("bucket").agg(
        open=("price", "first"),
        high=("price", "max"),
        low=("price", "min"),
        close=("price", "last"),
        volume=("size", "sum"),
        turnover=("quote_value", "sum"),
    )
    candles.index.name = "timestamp"
    return KlineData.from_dataframe(
        candles.reset_index(), symbol=symbol, interval=interval, source=DataSource.BACKFILL
    )


def backfill_archive_day(symbol: str, day: date, interval: Interval, cache_dir: Path) -> int:
    """Cache raw trades separately and merge candles through CacheManager."""
    source = archive_url(symbol, day)
    trades = download_archive(symbol, day)
    candles = archive_klines(trades, symbol, interval)
    futures_dir = cache_dir / "futures"
    raw_path = futures_dir / "trades" / symbol / f"{day:%Y-%m-%d}.parquet"
    raw_path.parent.mkdir(parents=True, exist_ok=True)

    # Make the raw day file reusable on retry, without leaving a partial Parquet file.
    table = pa.Table.from_pandas(trades, preserve_index=False)
    metadata = {
        **(table.schema.metadata or {}),
        b"source": source.encode(),
        b"archive_filename": source.rsplit("/", 1)[-1].encode(),
    }
    with NamedTemporaryFile(suffix=".parquet", dir=raw_path.parent, delete=False) as staging:
        temporary = Path(staging.name)
    try:
        pq.write_table(table.replace_schema_metadata(metadata), temporary)
        temporary.replace(raw_path)
    finally:
        temporary.unlink(missing_ok=True)

    CacheManager(str(futures_dir)).save(candles)
    return candles.count
