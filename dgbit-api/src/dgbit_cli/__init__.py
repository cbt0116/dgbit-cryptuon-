"""
dgbit CLI - Unified Command Line Interface

A comprehensive CLI for managing the dgbit trading platform.

Usage:
    dgbit <command> [options] [arguments]

Commands:
    service      Manage services (start, stop, status)
    data         Fetch market data from exchanges
    strategy     Strategy management and backtesting
    trade        Trading operations (orders, positions)
    job          Job management
    backtest     Run backtests
    paper        Simulate trades on confirmed candles
    dashboard    Start web dashboard
    init         Initialize configuration

Examples:
    dgbit service start all
    dgbit data klines BTCUSDT --exchange bybit --interval 1h
    dgbit strategy list
    dgbit backtest run --symbol BTCUSDT --strategy wavelet_reversal
    dgbit trade order buy BTCUSDT 0.001 --price 50000
"""

import asyncio
import json
import sys
from pathlib import Path

import click
from loguru import logger

from dgbit_cli.export_shadowdesk import export_shadowdesk
from dgbit_cli.paper import paper

# =============================================================================
# CLI Groups
# =============================================================================

@click.group()
@click.option(
    "--verbose", "-v",
    is_flag=True,
    help="Enable verbose output"
)
@click.option(
    "--log-level",
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR"]),
    default="INFO",
    help="Set log level"
)
@click.pass_context
def cli(ctx, verbose, log_level):
    """dgbit - Cryptocurrency Trading Platform CLI"""
    # Setup logging
    level = "DEBUG" if verbose else log_level
    logger.remove()
    log_stream = sys.stderr if ctx.invoked_subcommand == "mcp" else sys.stdout
    logger.add(log_stream, level=level, format="{time} | {level} | {message}")

    # Store context
    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose
    ctx.obj["log_level"] = level


cli.add_command(paper)


@cli.command(name="mcp")
@click.option("--cache-dir", type=click.Path(file_okay=False), default="data/cache", show_default=True)
def mcp_cmd(cache_dir):
    """Serve the read-only MCP tools over stdio."""
    from dgbit_core.mcp_server import run_server

    run_server(cache_dir)


# =============================================================================
# Service Commands
# =============================================================================

@cli.group(name="service")
def service_cmd():
    """Manage dgbit services"""
    pass


@service_cmd.command(name="start")
@click.argument("service", type=click.Choice(["all", "event_bus", "data", "job", "strategy", "execution"], case_sensitive=False))
@click.option("--foreground", "-f", is_flag=True, help="Run in foreground")
@click.pass_context
def service_start(ctx, service, foreground):
    """Start a service or all services"""

    if service == "all":
        click.echo("Starting all services...")
        from dgbit_services.orchestrator import ServiceBusOrchestrator
        orchestrator = ServiceBusOrchestrator()
        if foreground:
            asyncio.run(orchestrator.run())
        else:
            click.echo("Run 'dgbit-service-bus' in a separate terminal to start all services")
    else:
        # Map service name to command
        cmd_map = {
            "event_bus": ("dgbit_services.events", "run_event_bus_service"),
            "data": ("dgbit_data.service", "run_service"),
            "job": ("dgbit_services.jobs", "run_job_queue_service"),
            "strategy": ("dgbit_services.strategy", "run_strategy_service"),
            "execution": ("dgbit_services.execution", "run_execution_service"),
        }

        module_name, func_name = cmd_map[service]
        import importlib
        module = importlib.import_module(module_name)
        func = getattr(module, func_name)

        click.echo(f"Starting {service} service...")

        if foreground:
            asyncio.run(func())
        else:
            # Start in background
            import subprocess
            cmd = f"python -c 'from {module_name} import {func_name}; asyncio.run({func_name}())'"
            subprocess.Popen(
                cmd,
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            click.echo(f"{service} service started in background")


@service_cmd.command(name="stop")
@click.argument("service", type=click.Choice(["all", "event_bus", "data", "job", "strategy", "execution"], case_sensitive=False))
@click.pass_context
def service_stop(ctx, service):
    """Stop a service or all services"""
    click.echo(f"Stopping {service} service...")


@service_cmd.command(name="status")
@click.pass_context
def service_status(ctx):
    """Show service status"""
    click.echo("Service Status:")
    click.echo("-" * 40)

    # Check each service
    services = ["event_bus", "data", "job", "strategy", "execution"]
    for svc in services:
        click.echo(f"  {svc}: Checking...")


@service_cmd.command(name="logs")
@click.argument("service", type=click.Choice(["all", "event_bus", "data", "job", "strategy", "execution"], case_sensitive=False))
@click.option("--lines", "-n", default=50, help="Number of lines to show")
@click.pass_context
def service_logs(ctx, service, lines):
    """Show service logs"""
    click.echo(f"Showing last {lines} lines of {service} logs...")


# =============================================================================
# Data Commands
# =============================================================================

@cli.group(name="data")
def data_cmd():
    """Fetch market data from exchanges"""
    pass


@data_cmd.command(name="backfill-archive")
@click.option("--symbol", required=True, help="Bybit linear futures symbol.")
@click.option("--start", required=True, type=click.DateTime(formats=["%Y-%m-%d"]))
@click.option("--end", required=True, type=click.DateTime(formats=["%Y-%m-%d"]))
@click.option("--interval", default="1", show_default=True, help="Candle interval (up to one day).")
@click.option("--cache-dir", type=click.Path(file_okay=False, path_type=Path),
              default="data/cache", show_default=True)
def data_backfill_archive(symbol, start, end, interval, cache_dir):
    """Backfill a range of UTC days from Bybit public linear futures trades."""
    from datetime import timedelta

    from dgbit_data.archive import backfill_archive_day
    from dgbit_data.models import Interval

    try:
        candle_interval = Interval(interval)
        if candle_interval in (Interval.W1, Interval.MN):
            raise ValueError("interval must be one day or shorter")
        day, last_day = start.date(), end.date()
        if day > last_day:
            raise ValueError("start must be on or before end")
        symbol = symbol.upper()
        while day <= last_day:
            count = backfill_archive_day(symbol, day, candle_interval, cache_dir)
            click.echo(f"{day}: cached {count} {candle_interval.value} candles for {symbol}")
            if day == last_day:
                break
            day += timedelta(days=1)
    except (OSError, ValueError) as err:
        raise click.ClickException(str(err)) from err


@data_cmd.command(name="import-freqtrade")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
@click.option("--timeframe", help="Import only this candle interval, e.g. 1h.")
@click.option("--cache-dir", type=click.Path(file_okay=False, path_type=Path),
              default="data/cache", show_default=True)
def data_import_freqtrade(path, timeframe, cache_dir):
    """Import a Freqtrade candle file or Bybit download directory."""
    from dgbit_data.importers.freqtrade import read_freqtrade_candles, save_freqtrade_candles
    from dgbit_data.models import Interval

    try:
        selected = Interval(timeframe) if timeframe is not None else None
    except ValueError as err:
        raise click.BadParameter("unsupported candle interval", param_hint="--timeframe") from err

    files = sorted([*path.iterdir(), *(path / "futures").glob("*")]) if path.is_dir() else [path]
    imported = 0
    for file in files:
        if not file.is_file():
            continue
        try:
            candles, futures = read_freqtrade_candles(file)
        except (OSError, ValueError) as err:
            logger.warning("Skipping {}: {}", file.name, err)
            continue
        if selected is not None and candles.interval != selected:
            continue
        try:
            info = save_freqtrade_candles(candles, futures, cache_dir)
        except (OSError, ValueError) as err:
            raise click.ClickException(f"Could not save {file.name}: {err}") from err
        click.echo(f"Imported {candles.count} candles from {file.name} into {info.file_path}")
        imported += 1

    if not imported:
        raise click.ClickException("No matching Freqtrade candle files were imported.")


@data_cmd.command(name="klines")
@click.argument("symbol", type=str)
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "coinbase", "okx"]), default="bybit")
@click.option("--interval", "-i", type=click.Choice(["1m", "5m", "15m", "30m", "1h", "4h", "1d"]), default="1h")
@click.option("--limit", "-l", type=int, default=100)
@click.option("--output", "-o", type=click.Path(), help="Save to file")
@click.pass_context
def data_klines(ctx, symbol, exchange, interval, limit, output):
    """Fetch kline/candlestick data"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig, Interval

    click.echo(f"Fetching {interval} klines for {symbol} from {exchange}...")

    try:
        adapter = AdapterFactory.create_data_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        interval_map = {
            "1m": Interval.M1, "5m": Interval.M5, "15m": Interval.M15,
            "30m": Interval.M30, "1h": Interval.H1, "4h": Interval.H4, "1d": Interval.D1
        }

        klines = adapter.get_klines(
            symbol=symbol,
            interval=interval_map[interval],
            limit=limit
        )

        click.echo(f"Fetched {klines.count} candles")
        click.echo(f"  Start: {klines.start_time}")
        click.echo(f"  End: {klines.end_time}")

        if output:
            with open(output, "w") as f:
                json.dump(klines.to_dict(), f, indent=2, default=str)
            click.echo(f"Saved to {output}")
        else:
            # Show last 5 candles
            click.echo("\nLatest candles:")
            for k in klines.data[-5:]:
                click.echo(f"  {k.timestamp.strftime('%Y-%m-%d %H:%M')} | O: {k.open:.2f} H: {k.high:.2f} L: {k.low:.2f} C: {k.close:.2f} V: {k.volume:.2f}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@data_cmd.command(name="tickers")
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "coinbase", "okx"]), default="bybit")
@click.option("--symbol", "-s", help="Specific symbol")
@click.pass_context
def data_tickers(ctx, exchange, symbol):
    """Fetch market tickers"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig

    click.echo(f"Fetching tickers from {exchange}...")

    try:
        adapter = AdapterFactory.create_data_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        tickers = adapter.get_tickers(symbol=symbol)

        click.echo(f"Found {len(tickers)} tickers")
        for t in tickers[:10]:
            click.echo(f"  {t.symbol}: ${t.price:,.2f} (24h: {t.change_24h:+.2f}%)")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@data_cmd.command(name="symbols")
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "coinbase", "okx"]), default="bybit")
@click.pass_context
def data_symbols(ctx, exchange):
    """List available trading pairs"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig

    click.echo(f"Fetching symbols from {exchange}...")

    try:
        adapter = AdapterFactory.create_data_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        symbols = adapter.get_symbols()

        click.echo(f"Found {len(symbols)} symbols:")
        for s in symbols[:20]:
            click.echo(f"  {s.symbol}: {s.base}/{s.quote}")
        if len(symbols) > 20:
            click.echo(f"  ... and {len(symbols) - 20} more")

    except Exception as e:
        raise click.ClickException(str(e)) from e


# =============================================================================
# Strategy Commands
# =============================================================================

@cli.group(name="strategy")
def strategy_cmd():
    """Strategy management"""
    pass


@strategy_cmd.command(name="list")
@click.pass_context
def strategy_list(ctx):
    """List available strategies"""
    # Importing the package registers the example strategies.
    from dgbit_core.trading import strategy_registry

    strategies = strategy_registry.list_strategies()

    click.echo("Available Strategies:")
    click.echo("-" * 60)
    for name, metadata in strategies.items():
        click.echo(f"  {name} (v{metadata.version})")


@strategy_cmd.command(name="info")
@click.argument("name", type=str)
@click.pass_context
def strategy_info(ctx, name):
    """Show strategy information"""
    from dgbit_core.trading import strategy_registry

    strategy_class = strategy_registry.get(name)
    if strategy_class is None:
        available = ", ".join(sorted(strategy_registry.list_strategies()))
        raise click.ClickException(f"Unknown strategy: {name}. Available: {available}")
    try:
        metadata = strategy_class.metadata
        click.echo(f"Strategy: {metadata.name}")
        click.echo(f"  Version: {metadata.version}")
        click.echo(f"  Description: {metadata.description}")
        click.echo("  Parameters:")
        for param, info in metadata.parameters.items():
            click.echo(f"    {param}: {info}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@strategy_cmd.command(name="signal")
@click.argument("strategy_name", type=str)
@click.argument("symbol", type=str)
@click.option("--data", "-d", type=click.Path(exists=True), help="CSV data file")
@click.pass_context
def strategy_signal(ctx, strategy_name, symbol, data):
    """Generate a trading signal"""
    import pandas as pd

    from dgbit_core.trading import strategy_registry

    click.echo(f"Generating signal for {strategy_name} on {symbol}...")

    try:
        strategy = strategy_registry.create(strategy_name)

        if data:
            df = pd.read_csv(data)
        else:
            # Fetch from exchange
            from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig, Interval
            adapter = AdapterFactory.create_data_adapter(
                exchange=Exchange.BINANCE,
                config=ExchangeConfig(testnet=True)
            )
            klines = adapter.get_klines(
                symbol=symbol,
                interval=Interval.H1,
                limit=200
            )
            df = pd.DataFrame([{
                "timestamp": k.timestamp,
                "open": k.open,
                "high": k.high,
                "low": k.low,
                "close": k.close,
                "volume": k.volume,
            } for k in klines.data])

        signal_value = strategy.generate_signal(df)

        click.echo(f"Signal value: {signal_value:.4f}")

        should_enter, confidence, direction = strategy.should_enter(df)
        click.echo(f"Should enter: {should_enter}")
        click.echo(f"Confidence: {confidence:.2f}")
        click.echo(f"Direction: {direction.value}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


# =============================================================================
# Backtest Commands
# =============================================================================

@cli.group(name="backtest")
def backtest_cmd():
    """Backtesting commands"""
    pass


backtest_cmd.add_command(export_shadowdesk)


def _backtest_data(data, symbol, interval, limit):
    import numpy as np
    import pandas as pd

    if data is not None:
        df = pd.read_csv(data)
    else:
        from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig, Interval

        adapter = AdapterFactory.create_data_adapter(
            exchange=Exchange.BYBIT, config=ExchangeConfig(testnet=True)
        )
        klines = adapter.get_klines(symbol=symbol, interval=Interval(interval), limit=limit)
        df = pd.DataFrame([k.to_dict() for k in klines.data])

    if df.empty:
        raise ValueError("No candles found")
    prices = ["open", "high", "low", "close", "volume"]
    for column in ["timestamp", *prices]:
        if column not in df:
            raise ValueError(f"Missing required column: {column}")
    df[prices] = df[prices].astype(float)
    if not np.isfinite(df[prices]).all().all():
        raise ValueError("OHLCV values must be finite numbers")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    if df["timestamp"].isna().any():
        raise ValueError("Missing candle timestamp")
    df["symbol"] = symbol
    return df.sort_values("timestamp", ignore_index=True)


@backtest_cmd.command(name="run")
@click.option("--symbol", "-s", default="BTCUSDT", help="Trading pair")
@click.option("--interval", "-i", default="1h", type=click.Choice(["1m", "5m", "15m", "30m", "1h", "4h", "1d"]))
@click.option("--strategy", "-t", default="wavelet_reversal", help="Strategy to use")
@click.option("--initial-capital", "-c", default=10000.0, type=click.FloatRange(min=0, min_open=True))
@click.option("--limit", "-l", default=1000, type=click.IntRange(min=1), help="Bybit candle limit")
@click.option("--data", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Read timestamp,open,high,low,close,volume CSV instead of fetching Bybit candles")
@click.option("--output", "-o", type=click.Path(dir_okay=False), help="Save results JSON")
@click.option("--n-trials", type=click.IntRange(min=1), default=1, show_default=True)
@click.option("--sr-variance", type=click.FloatRange(min=0),
              help="Variance of per-candle Sharpe ratios across tried configurations.")
def backtest_run(symbol, interval, strategy, initial_capital, limit, data, output, n_trials, sr_variance):
    """Run a backtest on local CSV or Bybit testnet candles."""
    import math
    from dataclasses import asdict

    from dgbit_core.backtesting.backtester import BacktestConfig, Backtester
    from dgbit_core.trading import create_strategy

    try:
        if data and output and data.resolve() == Path(output).resolve():
            raise ValueError("Choose an output path different from the input CSV")
        if not math.isfinite(initial_capital):
            raise ValueError("Initial capital must be finite")
        backtester = Backtester(
            BacktestConfig(initial_capital=initial_capital, n_trials=n_trials, sr_variance=sr_variance)
        )
        backtester.strategy = create_strategy(strategy)
        df = _backtest_data(data, symbol, interval, limit)
        result = backtester.run(df)
        metrics = result.metrics
        click.echo(f"Backtest Results: {strategy} on {symbol} ({len(df)} candles)")
        click.echo(f"  Final Capital: ${metrics['final_capital']:,.2f}")
        click.echo(f"  Total Return: {metrics['total_return']:.2%}")
        click.echo(f"  Win Rate: {metrics['win_rate']:.2%}")
        click.echo(f"  Total Trades: {metrics['total_trades']}")
        click.echo(f"  Max Drawdown: {metrics['max_drawdown']:.2%}")
        click.echo(f"  Sharpe Ratio: {metrics['sharpe_ratio']:.4f}")
        click.echo(f"  Probabilistic Sharpe: {metrics['probabilistic_sharpe_ratio']:.2%}")
        click.echo(f"  Deflated Sharpe: {metrics['deflated_sharpe_ratio']:.2%}")

        if output:
            report = asdict(result)
            # A run without losing trades can have an infinite profit factor.
            if not math.isfinite(metrics["profit_factor"]):
                report["metrics"]["profit_factor"] = None
            with click.open_file(output, "w", atomic=True) as f:
                json.dump(report, f, indent=2, default=str, allow_nan=False)
            click.echo(f"Results saved to {output}")
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


# =============================================================================
# Trading Commands
# =============================================================================

@cli.group(name="trade")
def trade_cmd():
    """Trading operations"""
    pass


@trade_cmd.command(name="order")
@click.argument("side", type=click.Choice(["buy", "sell"]))
@click.argument("symbol", type=str)
@click.argument("quantity", type=float)
@click.option("--price", "-p", type=float, help="Limit price")
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "coinbase", "okx"]), default="bybit")
@click.option(
    "--type", "-t", "order_type", type=click.Choice(["market", "limit", "stop"]), default="market"
)
@click.pass_context
def trade_order(ctx, side, symbol, quantity, price, exchange, order_type):
    """Create an order"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig
    from dgbit_data.adapters.base import OrderType as OType
    from dgbit_data.adapters.base import Side as OrderSide

    if order_type == "stop":
        # Stop orders used to go out as LIMIT orders. Refuse them until they are supported.
        raise click.ClickException("Stop orders are not supported yet; use market or limit")

    click.echo(f"Creating {order_type} {side} order...")
    click.echo(f"  Symbol: {symbol}")
    click.echo(f"  Quantity: {quantity}")
    if price:
        click.echo(f"  Price: ${price:,.2f}")

    try:
        adapter = AdapterFactory.create_execution_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        order = adapter.create_order(
            symbol=symbol,
            side=OrderSide.BUY if side == "buy" else OrderSide.SELL,
            order_type=OType.MARKET if order_type == "market" else OType.LIMIT,
            quantity=quantity,
            price=price,
        )

        click.echo("\nOrder created:")
        click.echo(f"  Order ID: {order.order_id}")
        click.echo(f"  Status: {order.status.value}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@trade_cmd.command(name="positions")
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "okx"]), default="bybit")
@click.pass_context
def trade_positions(ctx, exchange):
    """Show open positions"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig

    click.echo(f"Fetching positions from {exchange}...")

    try:
        adapter = AdapterFactory.create_execution_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        positions = adapter.get_positions()

        if positions:
            click.echo("\nOpen Positions:")
            click.echo("-" * 60)
            for pos in positions:
                click.echo(f"  {pos.symbol} ({pos.side.value}):")
                click.echo(f"    Size: {pos.quantity}")
                click.echo(f"    Entry: ${pos.entry_price:,.2f}")
                click.echo(f"    Mark: ${pos.mark_price:,.2f}")
                click.echo(f"    P&L: ${pos.unrealized_pnl:,.2f}")
        else:
            click.echo("No open positions")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@trade_cmd.command(name="balance")
@click.option("--exchange", "-e", type=click.Choice(["bybit", "binance", "coinbase", "okx"]), default="bybit")
@click.pass_context
def trade_balance(ctx, exchange):
    """Show account balance"""
    from dgbit_data.adapters import AdapterFactory, Exchange, ExchangeConfig

    click.echo(f"Fetching balance from {exchange}...")

    try:
        adapter = AdapterFactory.create_execution_adapter(
            exchange=Exchange(exchange),
            config=ExchangeConfig(testnet=True)
        )

        balance = adapter.get_balance()

        click.echo("\nAccount Balance:")
        click.echo("-" * 40)
        for asset, amount in balance.items():
            click.echo(f"  {asset}: {amount:.8f}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


# =============================================================================
# Job Commands
# =============================================================================

@cli.group(name="job")
def job_cmd():
    """Job management"""
    pass


@job_cmd.command(name="list")
@click.option("--status", type=click.Choice(["pending", "running", "completed", "failed"]))
@click.option("--limit", "-l", default=50, type=int)
@click.pass_context
def job_list(ctx, status, limit):
    """List jobs"""
    click.echo("Fetching jobs...")

    try:
        from dgbit_api.db.models import JobStatus
        from dgbit_api.services.job_service import JobService

        status_enum = JobStatus(status) if status else None
        jobs = asyncio.run(JobService.list_jobs(status=status_enum, limit=limit))

        click.echo("\nJobs:")
        click.echo("-" * 80)
        for job in jobs:
            click.echo(f"  {job.uuid} | {job.job_type} | {job.status} | {job.created_at}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


@job_cmd.command(name="status")
@click.argument("job_id", type=str)
@click.pass_context
def job_status(ctx, job_id):
    """Get job status"""
    click.echo(f"Fetching job {job_id}...")

    try:
        from dgbit_api.services.job_service import JobService

        job = asyncio.run(JobService.get_by_uuid(job_id))

        if job:
            click.echo(f"\nJob: {job.uuid}")
            click.echo(f"  Type: {job.job_type}")
            click.echo(f"  Status: {job.status}")
            click.echo(f"  Created: {job.created_at}")
            if job.started_at:
                click.echo(f"  Started: {job.started_at}")
            if job.completed_at:
                click.echo(f"  Completed: {job.completed_at}")
        else:
            click.echo(f"Job not found: {job_id}")

    except Exception as e:
        raise click.ClickException(str(e)) from e


# =============================================================================
# Utility Commands
# =============================================================================

@cli.group(name="util")
def util_cmd():
    """Utility commands"""
    pass


@util_cmd.command(name="health")
@click.pass_context
def util_health(ctx):
    """Check health of all components"""
    click.echo("Health Check:")
    click.echo("-" * 40)

    # Check services
    click.echo("\nExchange Adapters:")
    from dgbit_data.adapters import AdapterFactory, ExchangeConfig

    exchanges = AdapterFactory.health_check_all(ExchangeConfig(testnet=True))
    for exchange, healthy in exchanges.items():
        status = "✓" if healthy else "✗"
        click.echo(f"  [{status}] {exchange}")


@util_cmd.command(name="version")
@click.pass_context
def util_version(ctx):
    """Show version information"""
    from importlib.metadata import PackageNotFoundError, version

    click.echo("dgbit Platform Version Info")
    click.echo("-" * 40)

    packages = [
        "dgbit-api",
        "dgbit-core",
        "dgbit-data",
        "dgbit-services",
    ]

    for pkg in packages:
        try:
            v = version(pkg)
            click.echo(f"  {pkg}: {v}")
        except PackageNotFoundError:
            click.echo(f"  {pkg}: Not installed")


# =============================================================================
# Dashboard Command
# =============================================================================

@cli.command(name="dashboard")
@click.option("--host", "-h", default="0.0.0.0", help="Host to bind")
@click.option("--port", "-p", default=8000, type=int, help="Port to bind")
@click.pass_context
def dashboard_cmd(ctx, host, port):
    """Start the web dashboard"""
    click.echo(f"Starting dashboard at http://{host}:{port}")
    click.echo("Press Ctrl+C to stop")

    import uvicorn

    from dgbit_api.main import app

    uvicorn.run(app, host=host, port=port, reload=False)


# =============================================================================
# Initialize Command
# =============================================================================

@cli.command(name="init")
@click.option("--force", "-f", is_flag=True, help="Force re-initialization")
@click.pass_context
def init_cmd(ctx, force):
    """Initialize dgbit configuration"""
    click.echo("Initializing dgbit...")

    # Create config directory
    config_dir = Path.home() / ".dgbit"
    config_dir.mkdir(exist_ok=True)

    # Create default config
    config_file = config_dir / "config.yaml"

    if config_file.exists() and not force:
        click.echo(f"Config already exists at {config_file}")
        return

    default_config = """
# dgbit Configuration
# Generated by dgbit init

# API Settings
api:
  host: "0.0.0.0"
  port: 8000
  debug: false

# Database
database:
  url: "sqlite://data/dgbit.db"

# Exchanges
exchanges:
  bybit:
    enabled: true
    testnet: true
    api_key: ""
    api_secret: ""
  binance:
    enabled: true
    testnet: true
    api_key: ""
    api_secret: ""

# Logging
logging:
  level: "INFO"
  format: "json"
"""

    with open(config_file, "w") as f:
        f.write(default_config)

    click.echo(f"Config created at {config_file}")
    click.echo("\nEdit the config file to add your API keys.")


@cli.command(name="frontend")
@click.option("--port", "-p", default=3000, help="Port to run on")
@click.pass_context
def frontend_cmd(ctx, port):
    """Start the frontend development server"""
    click.echo(f"Starting frontend at http://localhost:{port}")
    click.echo("Press Ctrl+C to stop")

    import os
    import subprocess

    # Look for dgbit-ui in sibling directory
    current_dir = Path(__file__).parent.parent.parent
    frontend_dir = current_dir.parent / "dgbit-ui"

    if not frontend_dir.exists():
        click.echo(f"Error: dgbit-ui not found at {frontend_dir}")
        return

    env = os.environ.copy()
    env['PORT'] = str(port)

    subprocess.run(['npm', 'run', 'dev'], cwd=str(frontend_dir), env=env, check=True)


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    """Main entry point for the CLI."""
    cli(obj={})


def run_frontend():
    """Run the frontend development server."""
    import os
    import subprocess

    frontend_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'frontend')
    subprocess.run(['npm', 'run', 'dev'], cwd=frontend_dir, check=True)


if __name__ == "__main__":
    main()
