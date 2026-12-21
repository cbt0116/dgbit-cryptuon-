"""Compare one UTC day of archive candles with the public Bybit V5 REST feed."""

import argparse
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import pandas as pd

from dgbit_data.adapters.base import ExchangeConfig
from dgbit_data.adapters.bybit import BybitAdapter
from dgbit_data.archive import archive_klines, download_archive
from dgbit_data.models import Interval


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("symbol", help="Bybit linear futures symbol, such as BTCUSDT")
    parser.add_argument("day", type=date.fromisoformat, help="Archive day in UTC (YYYY-MM-DD)")
    parser.add_argument("--interval", type=Interval, default=Interval.H1)
    args = parser.parse_args()

    symbol = args.symbol.upper()
    cached = archive_klines(download_archive(symbol, args.day), symbol, args.interval)
    # The historical archive is mainnet data. Only the public market API is used.
    adapter = BybitAdapter(config=ExchangeConfig(testnet=False), category="linear")
    start = datetime.combine(args.day, time.min, tzinfo=UTC)
    half_day = timedelta(hours=12)
    rows = []
    for window_start in (start, start + half_day):
        candles = adapter.get_klines(
            symbol, args.interval.to_adapter(), window_start,
            window_start + half_day - timedelta(milliseconds=1), limit=1000,
        )
        rows.extend(row.to_dict() for row in candles.data)
    if not rows:
        raise SystemExit("Bybit REST returned no candles. Check public market API access.")

    actual = cached.to_dataframe().set_index("timestamp")
    expected = pd.DataFrame(rows).set_index("timestamp")
    pd.testing.assert_index_equal(actual.index, expected.index)
    columns = ["open", "high", "low", "close", "volume", "turnover"]
    np.testing.assert_allclose(actual[columns], expected[columns], rtol=1e-6, atol=1e-8)
    print(f"Matched {len(actual)} {args.interval.value}-interval candles for {symbol} on {args.day}.")


if __name__ == "__main__":
    main()
