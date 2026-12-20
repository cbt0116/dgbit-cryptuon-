"""Public Bybit V5 spot candles shared by the direct data fetchers."""

import math
from collections.abc import Callable

import pandas as pd
from loguru import logger


def stream_spot(
    symbol: str, interval: str, callback: Callable[[pd.DataFrame], None], *, testnet: bool
):
    """Send each closed candle once, using the same UTC timestamps as historical data."""
    from pybit.unified_trading import WebSocket

    last_start = -1

    def handle_kline(message: dict) -> None:
        nonlocal last_start
        rows = message.get("data")
        if not isinstance(rows, list):
            return
        candles = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("confirm") is not True:
                continue
            try:
                start = int(row["start"])
                if start <= last_start:
                    continue
                values = {
                    name: float(row[name])
                    for name in ("open", "high", "low", "close", "volume", "turnover")
                }
                if not all(math.isfinite(x) for x in values.values()):
                    raise ValueError("Non-finite candle")
                candles[start] = {"timestamp": pd.to_datetime(start, unit="ms"), **values}
            except (KeyError, TypeError, ValueError, OverflowError):
                logger.warning("Ignoring invalid confirmed candle for {}", symbol)

        for start in sorted(candles):
            callback(pd.DataFrame([candles[start]]))
            last_start = start

    ws = WebSocket(testnet=testnet, channel_type="spot")
    try:
        ws.kline_stream(symbol=symbol, interval=interval, callback=handle_kline)
    except Exception:
        ws.exit()
        raise
    return ws
