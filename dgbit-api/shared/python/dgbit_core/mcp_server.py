"""Read-only stdio tools for the local strategy registry and Bybit cache."""

import argparse
import math
from dataclasses import asdict
from typing import TYPE_CHECKING, Annotated, Any

import pandas as pd
from pydantic import AwareDatetime, Field

from dgbit_core.backtesting import BacktestConfig, Backtester
from dgbit_core.trading import strategy_registry
from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval

if TYPE_CHECKING:
    from mcp.server import MCPServer

MAX_CANDLES = 10_000
BACKFILL_HINT = (
    "Incomplete local Bybit data. Run DataServiceClient.backfill() separately for "
    "this symbol, interval and UTC range, then check cache_status."
)


def create_server(cache_dir: str = "data/cache") -> "MCPServer":
    """Keep the SDK optional for library users and the regular CLI."""
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    server = MCPServer("dgbit", instructions="Read local data and run offline backtests only.")
    read_only = ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )
    cache = CacheManager(cache_dir, create=False)

    def resolve(name: str):
        if strategy_registry.get(name) is None:
            raise ToolError("Unknown strategy. Call list_strategies for available names.")
        return strategy_registry.create(name)

    @server.tool(annotations=read_only)
    def list_strategies() -> dict[str, str]:
        """List registered strategy names and descriptions."""
        return {
            name: meta.description for name, meta in strategy_registry.list_strategies().items()
        }

    @server.tool(annotations=read_only)
    def describe_strategy(name: str) -> dict[str, Any]:
        """Show a registered strategy's metadata, parameters and defaults."""
        strategy = resolve(name)
        return {"metadata": asdict(strategy.metadata), "defaults": strategy.get_config()}

    @server.tool(annotations=read_only)
    def cache_status() -> dict[str, Any]:
        """List local cache coverage by exchange, symbol and interval."""
        return cache.get_status().model_dump(
            mode="json", exclude={"cache_dir": True, "symbol_details": {"__all__": {"file_path"}}}
        )

    @server.tool(annotations=read_only)
    def run_backtest(
        strategy: str,
        symbol: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")],
        interval: str,
        start: AwareDatetime,
        end: AwareDatetime,
        initial_capital: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 10000,
        fee: Annotated[float, Field(ge=0, lt=1, allow_inf_nan=False)] = 0.001,
        n_trials: Annotated[int, Field(ge=1, description="Number of configurations tried")] = 1,
        sr_variance: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None,
    ) -> dict[str, Any]:
        """Replay cached Bybit candles between inclusive, timezone-aware candle opens."""
        selected = resolve(strategy)
        try:
            code = Interval(interval)
        except ValueError as exc:
            raise ToolError(
                "Unsupported interval. Check cache_status for available intervals."
            ) from exc
        if end <= start:
            raise ToolError("end must be later than start.")
        try:
            config = BacktestConfig(
                train_split=0, initial_capital=initial_capital, transaction_fee=fee,
                n_trials=n_trials, sr_variance=sr_variance,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        symbol = symbol.upper()
        data = cache.get(symbol, Exchange.BYBIT, code, start, end, limit=MAX_CANDLES + 1)
        if data is not None and data.count > MAX_CANDLES:
            raise ToolError(f"Request at most {MAX_CANDLES} candles.")
        if data is None or data.start_time != start or data.end_time != end:
            raise ToolError(BACKFILL_HINT)
        frame = data.to_dataframe()
        freq = {"D": "D", "W": "7D", "M": "MS"}.get(code.value, f"{code.value}min")
        expected = pd.date_range(
            pd.Timestamp(start).tz_convert("UTC"), periods=data.count, freq=freq
        )
        if not pd.DatetimeIndex(frame.timestamp).equals(expected):
            raise ToolError(BACKFILL_HINT)

        engine = Backtester(config)
        engine.strategy = selected
        result = engine.run(frame.assign(symbol=symbol))
        exits = [t for t in result.trades if t.action == "exit"]
        return {
            "strategy": strategy,
            "symbol": symbol,
            "interval": code.value,
            "candles": data.count,
            "trades": {
                "entries": sum(t.action == "entry" for t in result.trades),
                "exits": len(exits),
                "take_profit": sum(t.exit_type == "take_profit" for t in exits),
                "stop_loss": sum(t.exit_type == "stop_loss" for t in exits),
            },
            "metrics": {
                key: value if math.isfinite(value) else None
                for key, value in result.metrics.items()
            },
        }

    return server


def run_server(cache_dir: str) -> None:
    """Serve the local tools over stdio from either installed entry point."""
    try:
        server = create_server(cache_dir)
    except ModuleNotFoundError as exc:
        if exc.name != "mcp":
            raise
        raise SystemExit("Install the optional server with pip install 'dgbit[mcp]'") from exc
    server.run(transport="stdio")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", default="data/cache", help="Local market data cache")
    args = parser.parse_args()
    run_server(args.cache_dir)


if __name__ == "__main__":
    main()
