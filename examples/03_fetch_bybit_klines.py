"""Fetch public hourly spot candles from Bybit testnet without credentials."""

from pathlib import Path

import pandas as pd
from pybit.exceptions import FailedRequestError, InvalidRequestError
from requests.exceptions import RequestException

from dgbit_core.data.data_fetcher import BybitDataFetcher

OUTPUT = Path("reports/btcusdt_1h.csv")
COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


def main() -> None:
    fetcher = BybitDataFetcher(testnet=True)
    # Request one extra candle because the latest hour may still be trading.
    cutoff = pd.Timestamp.now(tz="UTC").floor("h")
    try:
        candles = fetcher.get_kline_data("BTCUSDT", interval="60", limit=337)
    except (FailedRequestError, InvalidRequestError, RequestException) as exc:
        raise SystemExit(f"Bybit testnet request failed: {exc}") from exc

    candles["timestamp"] = pd.to_datetime(candles["timestamp"], utc=True)
    closed = candles.loc[candles["timestamp"] < cutoff, COLUMNS].tail(336)
    if closed.empty:
        raise SystemExit("Bybit returned no closed hourly candles.")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    closed.to_csv(OUTPUT, index=False, date_format="%Y-%m-%dT%H:%M:%SZ")
    print(f"Saved {len(closed)} hourly BTCUSDT candles to {OUTPUT}")


if __name__ == "__main__":
    main()
