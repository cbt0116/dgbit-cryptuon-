"""Write cached dgbit strategy entry signals as offline shadowdesk proposals."""

import json
import math
import re
from pathlib import Path
from typing import TextIO

import click

from dgbit_core.trading import BaseStrategy, TradeDirection, create_strategy
from dgbit_data.cache import CacheManager
from dgbit_data.models import Exchange, Interval, KlineData


def write_proposals(
    data: KlineData,
    strategy: BaseStrategy,
    pair: str,
    quantity: float,
    output: TextIO,
    *,
    warmup: int = 1,
) -> int:
    """Replay entry signals and timestamp proposals at the next bar open."""
    if not re.fullmatch(r"[A-Z0-9]+/[A-Z0-9]+", pair) or pair.replace("/", "") != data.symbol:
        raise ValueError("pair must match the cached symbol in BASE/QUOTE format")
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("quantity must be finite and positive")
    if data.count < 2:
        raise ValueError("at least two cached candles are required")
    if not 1 <= warmup < data.count:
        raise ValueError("warmup must leave at least one candle for a decision")

    candles = data.to_dataframe().sort_values("timestamp", ignore_index=True).assign(symbol=data.symbol)
    if candles["timestamp"].duplicated().any():
        raise ValueError("cached candles must have unique timestamps")
    parameters = strategy.get_config()
    count = 0
    for index in range(warmup, len(candles)):
        should_enter, signal, direction = strategy.should_enter(candles.iloc[:index])
        if not should_enter:
            continue
        if direction not in (TradeDirection.LONG, TradeDirection.SHORT) or not math.isfinite(signal):
            raise ValueError("entry signal must have a finite value and a long or short direction")
        side = "buy" if direction == TradeDirection.LONG else "sell"
        proposal = {
            "ts": candles.at[index, "timestamp"].isoformat(),
            "agent_id": f"dgbit:{strategy.name}",
            "orders": [{
                "symbol": pair, "side": side, "quantity": quantity, "order_type": "market",
            }],
            "rationale": f"{strategy.name} entry signal on a closed candle",
            "evidence": {
                "strategy": strategy.name,
                "parameters": parameters,
                "signal": float(signal),
                "candle_open": candles.at[index - 1, "timestamp"].isoformat(),
                "interval": data.interval.value,
            },
        }
        output.write(json.dumps(proposal, allow_nan=False) + "\n")
        count += 1
    return count


@click.command(name="export-shadowdesk")
@click.option("--pair", required=True, help="Bybit spot pair in BASE/QUOTE format, e.g. BTC/USDT.")
@click.option("--interval", default="1h", show_default=True)
@click.option("--strategy", default="ma_crossover", show_default=True)
@click.option("--quantity", required=True, type=click.FloatRange(min=0, min_open=True))
@click.option("--limit", default=1000, type=click.IntRange(min=2), show_default=True)
@click.option("--warmup", default=1, type=click.IntRange(min=1), show_default=True,
              help="Closed candles required before evaluating the first signal.")
@click.option("--cache-dir", type=click.Path(file_okay=False), default="data/cache", show_default=True)
@click.option("--output", required=True, type=click.Path(dir_okay=False, path_type=Path))
def export_shadowdesk(pair, interval, strategy, quantity, limit, warmup, cache_dir, output):
    """Export proposals from cached candles for offline shadowdesk simulation."""
    pair = pair.upper()
    if not re.fullmatch(r"[A-Z0-9]+/[A-Z0-9]+", pair):
        raise click.BadParameter("use BASE/QUOTE format, e.g. BTC/USDT", param_hint="--pair")
    try:
        code = Interval(interval)
        cache = CacheManager(cache_dir, create=False)
        data = cache.get(pair.replace("/", ""), Exchange.BYBIT, code, limit=limit)
        if data is None:
            raise ValueError("no matching Bybit candles in the local cache")
        if output.exists():
            raise ValueError("choose a new proposal output path")
        selected = create_strategy(strategy)
        with click.open_file(output, "w", encoding="utf-8", atomic=True) as stream:
            count = write_proposals(data, selected, pair, quantity, stream, warmup=warmup)
        click.echo(f"Wrote {count} proposals to {output}")
    except (KeyError, OSError, ValueError) as err:
        raise click.ClickException(str(err)) from err
