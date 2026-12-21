"""Import locally downloaded Freqtrade OHLCV files into the dgbit cache."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.api.types import is_numeric_dtype

from dgbit_data.cache import CacheManager
from dgbit_data.models import DataSource, Interval, KlineData

_COLUMNS = ["date", "open", "high", "low", "close", "volume"]
_FILENAME = re.compile(
    r"(?P<base>[A-Za-z0-9]+)_(?P<quote>[A-Za-z0-9]+)(?:_(?P<settle>[A-Za-z0-9]+))?"
    r"-(?P<timeframe>\d+[A-Za-z]+)(?P<futures>-futures)?"
    r"(?P<extension>\.feather|\.parquet|\.json(?:\.gz)?)$"
)


def read_freqtrade_candles(path: Path) -> tuple[KlineData, bool]:
    """Read spot or linear futures candles and return whether they are futures."""
    match = _FILENAME.fullmatch(path.name)
    if match is None:
        raise ValueError("expected a Freqtrade spot or futures OHLCV filename")
    base, quote, settle, timeframe, futures_suffix, extension = match.groups()
    futures = futures_suffix is not None
    if (futures and (settle is None or settle.upper() != quote.upper())) or (
        not futures and settle is not None
    ):
        raise ValueError("expected a spot pair or a quote-settled futures pair")
    interval = Interval(timeframe)

    if extension == ".feather":
        frame = pd.read_feather(path)
    elif extension == ".parquet":
        frame = pd.read_parquet(path)
    else:
        frame = pd.read_json(path, orient="values", convert_dates=False)
        if len(frame.columns) == len(_COLUMNS):
            frame.columns = _COLUMNS

    if frame.empty or not set(_COLUMNS).issubset(frame.columns):
        raise ValueError("expected nonempty date and OHLCV columns")
    dates = frame["date"]
    if is_numeric_dtype(dates):
        timestamps = pd.to_datetime(dates, unit="ms", utc=True)
    else:
        timestamps = pd.to_datetime(dates, utc=True)
    prices_and_volume = frame[_COLUMNS[1:]].apply(pd.to_numeric, errors="raise")
    if timestamps.isna().any() or not np.isfinite(prices_and_volume.to_numpy(dtype=float)).all():
        raise ValueError("found missing or non-finite candle values")
    candles = prices_and_volume.assign(timestamp=timestamps, turnover=0.0)
    candles = candles.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    result = KlineData.from_dataframe(
        candles, symbol=f"{base}{quote}".upper(), interval=interval, source=DataSource.BACKFILL
    )
    return result, futures


def save_freqtrade_candles(candles: KlineData, futures: bool, cache_dir: Path):
    """Keep spot and futures separate because the cache key has no market type."""
    destination = cache_dir / "futures" if futures else cache_dir
    return CacheManager(str(destination)).save(candles)
