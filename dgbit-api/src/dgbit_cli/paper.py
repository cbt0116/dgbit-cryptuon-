"""Paper trading has no live execution switch or API credentials."""

import asyncio
from pathlib import Path

import click


@click.group()
def paper():
    """Simulate fills locally without exchange orders."""


async def _stream(trader, interval: str, minutes: int | None):
    try:
        from dgbit_core.data.stream import stream_spot
    except ModuleNotFoundError as exc:
        if exc.name != "dgbit_core.data.stream":
            raise
        raise click.ClickException(
            "Live input requires the confirmed candle handler (#66)."
        ) from exc

    loop = asyncio.get_running_loop()
    candles = asyncio.Queue()

    def enqueue(frame):
        loop.call_soon_threadsafe(candles.put_nowait, frame)

    socket = stream_spot(trader.symbol, interval, enqueue, testnet=True)
    deadline = loop.time() + minutes * 60 if minutes else None
    try:
        while deadline is None or loop.time() < deadline:
            timeout = min(15, deadline - loop.time()) if deadline else 15
            try:
                frame = await asyncio.wait_for(candles.get(), timeout=timeout)
            except TimeoutError:
                if not socket.is_connected():
                    raise click.ClickException("Public testnet stream disconnected") from None
                continue
            await trader.on_candle(frame)
    finally:
        socket.exit()


@paper.command()
@click.option("--symbol", default="BTCUSDT", show_default=True)
@click.option(
    "--interval", type=click.Choice("1 3 5 15 30 60 120 240 360 720 D W M".split()), default="1"
)
@click.option("--strategy", default="ma_crossover", show_default=True)
@click.option("--capital", type=float, default=10000)
@click.option("--slippage", type=float, default=0.0, help="Adverse market fill fraction.")
@click.option(
    "--minutes", type=click.IntRange(min=1), help="Stop a testnet session after this many minutes."
)
@click.option(
    "--replay",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Replay a local OHLCV CSV offline.",
)
@click.option(
    "--log",
    type=click.Path(dir_okay=False, path_type=Path),
    default="reports/paper.jsonl",
    show_default=True,
)
@click.option(
    "--events/--no-events",
    default=True,
    help="Publish simulated fills on the local paper event bus.",
)
def run(symbol, interval, strategy, capital, slippage, minutes, replay, log, events):
    """Read confirmed public testnet spot candles or a CSV. All fills are simulated."""
    import pandas as pd

    from dgbit_core.trading import strategy_registry
    from dgbit_core.trading.paper import PaperTrader
    from dgbit_services.base import EventPublisher

    symbol = symbol.upper()
    if not symbol.isascii() or not symbol.isalnum() or len(symbol) > 40:
        raise click.BadParameter("Expected a spot symbol such as BTCUSDT", param_hint="--symbol")
    if replay and (minutes or replay.resolve() == log.resolve()):
        raise click.UsageError("Replay needs a separate log and cannot use --minutes")
    publisher = EventPublisher("tcp://127.0.0.1:15631") if events else None

    def emit(event):
        output.write(event.to_bytes().decode() + "\n")
        output.flush()
        if publisher:
            publisher.publish(event)

    async def session():
        if replay:
            for chunk in pd.read_csv(replay, chunksize=1000):
                for i in range(len(chunk)):
                    await trader.on_candle(chunk.iloc[[i]])
        else:
            await _stream(trader, interval, minutes)

    try:
        trader = PaperTrader(
            symbol, strategy_registry.create(strategy), emit, capital=capital, slippage=slippage
        )
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as output:
            if publisher:
                publisher.connect()
            click.echo(
                f"Paper simulation for {symbol} using {replay or 'public testnet data'}. Logging to {log}"
            )
            asyncio.run(session())
            if trader.history.empty:
                raise click.ClickException("No confirmed candles received")
            click.echo(
                f"Last candle {trader.history.timestamp.iat[-1]}. Open position {bool(trader.position)}"
            )
    except click.ClickException:
        raise
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        if publisher:
            publisher.close()
