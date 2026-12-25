"""
Cache manager for storing and retrieving market data.

Uses Parquet format for efficient columnar storage and fast queries.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

import pandas as pd
from loguru import logger

from dgbit_data.models import (
    CacheInfo,
    CacheStatus,
    Exchange,
    GetKlinesRequest,
    Interval,
    KlineData,
)


def _query_window(request: GetKlinesRequest) -> dict[str, object]:
    return request.model_dump(mode="json", include={"start_time", "end_time", "limit"})


class CacheManager:
    """Manages market data cache using Parquet files."""

    def __init__(self, cache_dir: str = "data/cache", *, create: bool = True):
        """
        Initialize cache manager.

        Args:
            cache_dir: Directory for cache files
            create: Set to False for readers that must leave a missing directory alone.
        """
        self.cache_dir = Path(cache_dir)
        if create:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._metadata_file = self.cache_dir / "cache_metadata.json"

    def _get_cache_path(
        self,
        symbol: str,
        exchange: Exchange,
        interval: Interval,
    ) -> Path:
        """Get cache file path for a symbol."""
        # Normalize symbol (e.g., BTCUSDT -> BTC_USDT)
        normalized = symbol.upper().replace("-", "_")
        return self.cache_dir / f"{exchange.value}_{normalized}_{interval.value}.parquet"

    def _get_metadata_path(self, cache_path: Path) -> Path:
        """Get metadata file path for a cache file."""
        return cache_path.with_suffix(".meta.json")

    @contextmanager
    def stage_replacement(
        self, symbol: str, exchange: Exchange, interval: Interval
    ) -> Iterator["CacheManager"]:
        """Publish a replacement only after all writes to the staged cache succeed."""
        with TemporaryDirectory(dir=self.cache_dir, prefix=".backfill-") as directory:
            staged = CacheManager(directory)
            yield staged

            source = staged._get_cache_path(symbol, exchange, interval)
            if not source.exists():
                return
            destination = self._get_cache_path(symbol, exchange, interval)
            metadata = self._get_metadata_path(destination)
            previous_metadata = staged.cache_dir / "previous.meta.json"
            if metadata.exists():
                copy2(metadata, previous_metadata)

            # The service serializes cache writes. Move the metadata first so
            # a failed final rename leaves the original Parquet file in place.
            staged._get_metadata_path(source).replace(metadata)
            try:
                source.replace(destination)
            except OSError:
                if previous_metadata.exists():
                    previous_metadata.replace(metadata)
                else:
                    metadata.unlink()
                raise

    def save(self, kline_data: KlineData, *, request: GetKlinesRequest | None = None) -> CacheInfo:
        """
        Save kline data to cache.

        Args:
            kline_data: KlineData to cache
            request: Original query if this is a live GET_KLINES result

        Returns:
            CacheInfo about the saved data
        """
        cache_path = self._get_cache_path(
            kline_data.symbol,
            kline_data.exchange,
            kline_data.interval,
        )

        # Convert to DataFrame
        df = kline_data.to_dataframe()

        # Add metadata columns for efficient querying
        df = df.copy()
        df["_symbol"] = kline_data.symbol
        df["_exchange"] = kline_data.exchange.value
        df["_interval"] = kline_data.interval.value

        # Save to Parquet, merging with what is already cached
        if cache_path.exists():
            existing = pd.read_parquet(cache_path)
            # Combine and remove duplicates based on timestamp
            combined = pd.concat([existing, df], ignore_index=True)
        else:
            combined = df
        # Sort and deduplicate on every write, including the first: get()
        # satisfies a limit from the tail of the file, so an unsorted first
        # batch could return older candles instead of the newest ones (#118).
        combined = combined.drop_duplicates(subset=["timestamp"], keep="last")
        combined = combined.sort_values("timestamp")
        combined.to_parquet(cache_path, index=False)

        # Metadata describes the whole file, not only this batch
        if combined.empty:
            start_time, end_time = kline_data.start_time, kline_data.end_time
        else:
            timestamps = pd.to_datetime(combined["timestamp"], utc=True)
            start_time = timestamps.min().to_pydatetime()
            end_time = timestamps.max().to_pydatetime()
        record_count = len(combined)

        meta_path = self._get_metadata_path(cache_path)
        file_size = cache_path.stat().st_size
        last_updated = datetime.now(UTC)
        metadata: dict[str, object] = {
            "symbol": kline_data.symbol,
            "exchange": kline_data.exchange.value,
            "interval": kline_data.interval.value,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "record_count": record_count,
            "file_size": file_size,
            "last_updated": last_updated.isoformat(),
        }
        if request is not None and kline_data.count < request.limit:
            metadata["short_query"] = _query_window(request)
        with open(meta_path, "w") as f:
            json.dump(metadata, f, indent=2)

        logger.info(f"Cached {len(df)} records for {kline_data.symbol} at {cache_path}")

        return CacheInfo(
            symbol=kline_data.symbol,
            exchange=kline_data.exchange,
            interval=kline_data.interval,
            start_time=start_time,
            end_time=end_time,
            record_count=record_count,
            file_path=str(cache_path),
            file_size_bytes=file_size,
            last_updated=last_updated,
            is_complete=False,
        )

    def get_for_request(self, request: GetKlinesRequest) -> KlineData | None:
        """Reuse a short exchange response only for the same query window."""
        cached = self.get(**request.model_dump(exclude={"use_cache", "force_refresh"}))
        if cached is None or cached.count == request.limit:
            return cached

        # A small fetch or a backfill may cover only part of a larger request.
        path = self._get_cache_path(request.symbol, request.exchange, request.interval)
        try:
            with open(self._get_metadata_path(path)) as f:
                metadata = json.load(f)
        except (OSError, ValueError):
            return None
        return cached if metadata.get("short_query") == _query_window(request) else None

    def get(
        self,
        symbol: str,
        exchange: Exchange,
        interval: Interval,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 10000,
    ) -> KlineData | None:
        """
        Retrieve kline data from cache.

        Bounds are inclusive. Naive datetimes are treated as UTC; aware
        datetimes are converted to UTC before filtering.

        Args:
            symbol: Trading pair symbol
            exchange: Exchange name
            interval: Kline interval
            start_time: Start of time range (optional)
            end_time: End of time range (optional)
            limit: Maximum records to return

        Returns:
            KlineData if found, None otherwise
        """
        cache_path = self._get_cache_path(symbol, exchange, interval)

        if not cache_path.exists():
            logger.debug(f"Cache miss for {symbol} @ {exchange.value}/{interval.value}")
            return None

        try:
            df = pd.read_parquet(cache_path)

            # Filter by time range
            if start_time is not None:
                df = df[df["timestamp"] >= pd.to_datetime(start_time, utc=True)]
            if end_time is not None:
                df = df[df["timestamp"] <= pd.to_datetime(end_time, utc=True)]

            # Apply limit
            if len(df) > limit:
                df = df.tail(limit)

            if df.empty:
                return None

            # Remove metadata columns for output
            for col in ["_symbol", "_exchange", "_interval"]:
                if col in df.columns:
                    df = df.drop(columns=[col])

            kline_data = KlineData.from_dataframe(
                df,
                symbol=symbol,
                exchange=exchange,
                interval=interval,
                source=__import__("dgbit_data.models", fromlist=["DataSource"]).DataSource.CACHE,
            )

            logger.debug(f"Cache hit: {len(kline_data.data)} records for {symbol}")
            return kline_data

        except Exception as e:
            logger.error(f"Error reading cache: {e}")
            return None

    def get_info(
        self,
        symbol: str,
        exchange: Exchange,
        interval: Interval,
    ) -> CacheInfo | None:
        """Get cache info for a symbol."""
        cache_path = self._get_cache_path(symbol, exchange, interval)
        meta_path = self._get_metadata_path(cache_path)

        if not meta_path.exists():
            return None

        try:
            with open(meta_path) as f:
                meta = json.load(f)

            return CacheInfo(
                symbol=meta["symbol"],
                exchange=Exchange(meta["exchange"]),
                interval=Interval(meta["interval"]),
                start_time=datetime.fromisoformat(meta["start_time"]),
                end_time=datetime.fromisoformat(meta["end_time"]),
                record_count=meta["record_count"],
                file_path=str(cache_path),
                file_size_bytes=meta["file_size"],
                last_updated=datetime.fromisoformat(meta["last_updated"]),
                is_complete=False,
            )
        except Exception as e:
            logger.error(f"Error reading cache info: {e}")
            return None

    def get_status(self) -> CacheStatus:
        """Get overall cache status."""
        symbols = {}
        total_size = 0
        total_files = 0
        oldest = None
        newest = None

        for meta_path in self.cache_dir.glob("*.meta.json"):
            try:
                with open(meta_path) as f:
                    meta = json.load(f)

                file_path = self._get_cache_path(
                    meta["symbol"],
                    Exchange(meta["exchange"]),
                    Interval(meta["interval"]),
                )
                file_size = file_path.stat().st_size if file_path.exists() else 0

                total_size += file_size
                total_files += 1

                start = datetime.fromisoformat(meta["start_time"])
                end = datetime.fromisoformat(meta["end_time"])

                if oldest is None or start < oldest:
                    oldest = start
                if newest is None or end > newest:
                    newest = end

                key = f"{meta['exchange']}_{meta['symbol']}_{meta['interval']}"
                symbols[key] = CacheInfo(
                    symbol=meta["symbol"],
                    exchange=Exchange(meta["exchange"]),
                    interval=Interval(meta["interval"]),
                    start_time=start,
                    end_time=end,
                    record_count=meta["record_count"],
                    file_path=str(file_path),
                    file_size_bytes=file_size,
                    last_updated=datetime.fromisoformat(meta["last_updated"]),
                    is_complete=False,
                )

            except Exception as e:
                logger.warning(f"Error reading {meta_path}: {e}")

        return CacheStatus(
            cache_dir=str(self.cache_dir),
            total_symbols=len(symbols),
            total_files=total_files,
            total_size_bytes=total_size,
            oldest_data=oldest,
            newest_data=newest,
            symbol_details=list(symbols.values()),
        )

    def delete(
        self,
        symbol: str,
        exchange: Exchange,
        interval: Interval,
    ) -> bool:
        """Delete cached data for a symbol."""
        cache_path = self._get_cache_path(symbol, exchange, interval)
        meta_path = self._get_metadata_path(cache_path)

        deleted = False
        if cache_path.exists():
            cache_path.unlink()
            deleted = True
        if meta_path.exists():
            meta_path.unlink()
            deleted = True

        if deleted:
            logger.info(f"Deleted cache for {symbol} @ {exchange.value}/{interval.value}")

        return deleted

    def clear_all(self) -> int:
        """Clear all cached data. Returns number of files deleted."""
        count = 0
        for path in self.cache_dir.glob("*.parquet"):
            path.unlink()
            count += 1
        for path in self.cache_dir.glob("*.meta.json"):
            path.unlink()
            count += 1

        logger.info(f"Cleared {count} cache files")
        return count
