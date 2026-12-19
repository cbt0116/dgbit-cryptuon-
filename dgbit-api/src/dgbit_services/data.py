"""
Data Service Client - Client for the Data Service

Provides a convenient interface for the API to communicate
with the Data Service via NNG.
"""

import json
import sys
from pathlib import Path

# Add parent to path
SRC_DIR = Path(__file__).parent.parent.parent
sys.path.insert(0, str(SRC_DIR))

from dgbit_core.nng import DEFAULT_TIMEOUT_MS, arequest_reply, request_reply
from dgbit_services import Message


class DataServiceClient:
    """Client for the Data Service."""

    DEFAULT_ADDRESS = "ipc:///tmp/dgbit_data.ipc"

    def __init__(self, address: str = None, timeout_ms: int = DEFAULT_TIMEOUT_MS):
        self.address = address or self.DEFAULT_ADDRESS
        self.timeout_ms = timeout_ms

    def _message(self, command: str, payload: dict = None) -> bytes:
        return Message(command=command, payload=payload or {}, source="data_client").to_bytes()

    def _send(self, command: str, payload: dict = None) -> dict:
        """Send a command and wait for the reply (blocking)."""
        reply = request_reply(self.address, self._message(command, payload), self.timeout_ms)
        return json.loads(reply.decode("utf-8"))

    async def _asend(self, command: str, payload: dict = None) -> dict:
        """Send a command and wait for the reply without blocking the event loop."""
        reply = await arequest_reply(
            self.address, self._message(command, payload), self.timeout_ms
        )
        return json.loads(reply.decode("utf-8"))

    async def get_klines(
        self,
        symbol: str = "BTCUSDT",
        exchange: str = "bybit",
        interval: str = "1",
        start_time: int = None,
        end_time: int = None,
        limit: int = 1000,
        use_cache: bool = True,
        force_refresh: bool = False,
    ) -> dict:
        """Fetch kline data."""
        return await self._asend("GET_KLINES", {
            "symbol": symbol,
            "exchange": exchange,
            "interval": interval,
            "start_time": start_time,
            "end_time": end_time,
            "limit": limit,
            "use_cache": use_cache,
            "force_refresh": force_refresh,
        })

    def get_klines_sync(
        self,
        symbol: str = "BTCUSDT",
        exchange: str = "bybit",
        interval: str = "1",
        start_time: int = None,
        end_time: int = None,
        limit: int = 1000,
        use_cache: bool = True,
        force_refresh: bool = False,
    ) -> dict:
        """Fetch kline data (synchronous wrapper)."""
        import asyncio
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self.get_klines(
                symbol, exchange, interval, start_time, end_time,
                limit, use_cache, force_refresh
            ))
        finally:
            loop.close()

    async def get_symbols(self, exchange: str = "bybit") -> dict:
        """Get available symbols."""
        return await self._asend("GET_SYMBOLS", {"exchange": exchange})

    async def get_tickers(self, exchange: str = "bybit") -> dict:
        """Get market tickers."""
        return await self._asend("GET_TICKERS", {"exchange": exchange})

    async def backfill(
        self,
        symbol: str,
        exchange: str = "bybit",
        interval: str = "1",
        start_time: int = None,
        end_time: int = None,
        replace_existing: bool = False,
    ) -> dict:
        """Trigger data backfill."""
        return await self._asend("BACKFILL", {
            "symbol": symbol,
            "exchange": exchange,
            "interval": interval,
            "start_time": start_time,
            "end_time": end_time,
            "replace_existing": replace_existing,
        })

    async def get_cache_status(self) -> dict:
        """Get cache status."""
        return await self._asend("GET_CACHE_STATUS", {})

    async def clear_cache(self) -> dict:
        """Clear the cache."""
        return await self._asend("CLEAR_CACHE", {})

    async def ping(self) -> dict:
        """Ping the data service."""
        return await self._asend("ping", {})

    def close(self):
        """Kept for compatibility: each request opens and closes its own socket."""


# =============================================================================
# Data API Routes Helper
# =============================================================================

class DataAPIHelper:
    """Helper class for data-related API routes."""

    def __init__(self, client: DataServiceClient = None):
        self._client = client

    @property
    def client(self) -> DataServiceClient:
        if self._client is None:
            self._client = DataServiceClient()
        return self._client

    async def get_market_data(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 100,
    ) -> dict:
        """
        Get market data for a symbol.

        Returns standardized market data suitable for strategies.
        """
        response = await self.client.get_klines(
            symbol=symbol,
            interval=interval,
            limit=limit,
            use_cache=True,
        )

        if response.get("success"):
            records = response.get("data", {}).get("records", [])
            # Convert to pandas-friendly format
            return {
                "symbol": symbol,
                "interval": interval,
                "data": [
                    {
                        "timestamp": r.get("start_time"),
                        "open": r.get("open"),
                        "high": r.get("high"),
                        "low": r.get("low"),
                        "close": r.get("close"),
                        "volume": r.get("volume"),
                        "turnover": r.get("turnover"),
                    }
                    for r in records
                ],
                "count": len(records),
            }

        return {"error": response.get("error", "Failed to fetch data")}

    async def get_available_symbols(self) -> list[str]:
        """Get list of available trading symbols."""
        response = await self.client.get_symbols()
        if response.get("success"):
            symbols = response.get("data", {}).get("symbols", [])
            return [s.get("symbol") for s in symbols if s.get("status") == "Trading"]
        return []

    async def get_cache_info(self) -> dict:
        """Get cache statistics."""
        response = await self.client.get_cache_status()
        if response.get("success"):
            return response.get("data", {})
        return {}


# Global helper instance
_data_api_helper: DataAPIHelper | None = None


def get_data_api_helper() -> DataAPIHelper:
    """Get the global data API helper."""
    global _data_api_helper
    if _data_api_helper is None:
        _data_api_helper = DataAPIHelper()
    return _data_api_helper
