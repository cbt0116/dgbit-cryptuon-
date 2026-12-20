import pandas as pd
from loguru import logger

from dgbit_core.config import resolve_testnet
from dgbit_core.data.stream import stream_spot


class BybitDataFetcher:
    def __init__(self, api_key: str = "", api_secret: str = "", testnet: bool | None = None):
        from pybit.unified_trading import HTTP

        self.testnet = resolve_testnet(testnet)
        logger.info("Bybit data environment: {}", "testnet" if self.testnet else "mainnet")
        # Public market data (klines, tickers) needs no API key.
        self.session = HTTP(
            testnet=self.testnet,
            api_key=api_key,
            api_secret=api_secret
        )

    def get_kline_data(
        self,
        symbol: str,
        interval: str = "1",    # 1 minute
        lookback_hours: int = 24,  # Get 24 hours of minute data
        limit: int | None = None
    ) -> pd.DataFrame:
        """Fetch up to 1000 candles, retaining the legacy lookback when limit is omitted."""
        if limit is None:
            limit = lookback_hours * 60
        if limit < 1:
            raise ValueError("Candle limit must be positive")

        response = self.session.get_kline(
            category="spot",
            symbol=symbol,
            interval=interval,
            limit=min(limit, 1000)
        )

        df = pd.DataFrame(response["result"]["list"])
        df.columns = ["timestamp", "open", "high", "low", "close", "volume", "turnover"]
        df = df.astype(float)
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")

        # Add momentum indicators
        df['price_change'] = df['close'].pct_change()
        df['volume_change'] = df['volume'].pct_change()

        # Add rolling statistics for last 10 minutes
        df['rolling_volatility'] = df['price_change'].rolling(10).std()
        df['rolling_volume'] = df['volume'].rolling(10).mean()

        return df.sort_values("timestamp")

    def stream_klines(self, symbol: str, callback):
        """Stream confirmed one-minute candles. Call exit() on the returned socket to stop."""
        return stream_spot(symbol, "1", callback, testnet=self.testnet)

    def get_volatile_pairs(self, min_volume: float = 1000000) -> list[str]:
        """
        Find volatile pairs with sufficient volume
        """
        tickers = self.session.get_tickers(category="spot")
        pairs = []

        for ticker in tickers["result"]["list"]:
            low_price_24h = float(ticker["lowPrice24h"])
            high_price_24h = float(ticker["highPrice24h"])
            turnover_24h = float(ticker["turnover24h"])

            # Lets look at the low and high price 24h and the turnover 24h
            if turnover_24h > min_volume and (high_price_24h - low_price_24h)/low_price_24h > 0.05:
                pairs.append(ticker["symbol"])
        print(pairs)

        return pairs
