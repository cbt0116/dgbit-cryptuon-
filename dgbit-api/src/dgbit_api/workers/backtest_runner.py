import asyncio
import math
from typing import Any

from loguru import logger

from dgbit_api.core.config import settings
from dgbit_api.core.logging import setup_logging
from dgbit_api.db.connection import close_db, init_db
from dgbit_api.db.models import BacktestPayloadSchema
from dgbit_api.infra.job_events import publish_worker_events
from dgbit_api.infra.messaging import NNGWorker
from dgbit_api.services.job_service import JobService
from dgbit_core.backtesting.backtester import BacktestConfig, Backtester
from dgbit_core.data.data_fetcher import BybitDataFetcher
from dgbit_core.trading import create_strategy


def run_backtest_job(payload: dict[str, Any], fetcher: BybitDataFetcher) -> dict[str, Any]:
    """Run one independent backtest without accessing the queue or database."""
    request = BacktestPayloadSchema.model_validate(payload)
    config = BacktestConfig(
        initial_capital=request.initial_capital,
        transaction_fee=request.transaction_fee,
    )
    backtester = Backtester(config)
    backtester.strategy = create_strategy(request.strategy, **request.strategy_params)
    data = fetcher.get_kline_data(
        request.symbol, interval=request.interval, limit=request.limit,
    )
    result = backtester.run(data.assign(symbol=request.symbol))

    # A run with wins and no losses has infinite profit factor, invalid in JSON.
    metrics = {
        key: value if math.isfinite(value) else None
        for key, value in result.metrics.items()
    }
    return {
        **request.model_dump(),
        "metrics": metrics,
        "trades": [
            {
                "timestamp": str(t.timestamp),
                "action": t.action,
                "symbol": t.symbol,
                "price": t.price,
                "quantity": t.quantity,
                "fee": t.fee,
                "side": t.side.value,
                "exit_type": t.exit_type,
                "capital": t.capital,
                "pnl": t.pnl,
                "pnl_pct": t.pnl_pct,
            }
            for t in result.trades
        ],
    }


async def _process_job(message: dict[str, Any], fetcher: BybitDataFetcher) -> dict[str, Any]:
    job_uuid = message.get("job_uuid")
    if not job_uuid:
        return {"error": "Missing job_uuid"}

    if await JobService.mark_running(job_uuid):
        try:
            payload = {
                "symbol": settings.default_symbol,
                "interval": settings.default_interval,
                **message.get("payload", {}),
            }
            result = await asyncio.to_thread(run_backtest_job, payload, fetcher)
            response = {"job_uuid": job_uuid, **result}
            if await JobService.mark_complete(job_uuid, response):
                logger.info(f"Backtest {job_uuid} completed successfully")
                return response
        except Exception as exc:
            logger.error("Error processing backtest {}: {}", job_uuid, exc)
            if await JobService.mark_failed(job_uuid, str(exc)):
                return {"error": str(exc)}

    saved = await JobService.get_by_uuid(job_uuid)
    if saved is None:
        return {"error": "Job not found"}
    return {"job_uuid": job_uuid, "status": saved.status}


async def run_backtest_worker() -> None:
    """Run the backtest worker that processes jobs from the queue."""
    logger.info("Initializing backtest worker...")
    logger.info("Bybit environment: {}", "testnet" if settings.bybit_testnet else "mainnet")

    # Initialize database for job status updates
    await init_db()

    fetcher = BybitDataFetcher(testnet=settings.bybit_testnet)

    # Create worker
    worker = NNGWorker(settings.nng_command_address)
    await worker.start()

    logger.info(f"Backtest worker listening on {settings.nng_command_address}")

    try:
        while True:
            try:
                message = await worker.recv()
                response = await _process_job(message, fetcher)
            except Exception as exc:
                logger.error("Error processing worker request: {}", exc)
                response = {"error": str(exc)}
            try:
                await worker.send(response)
            except Exception as exc:
                logger.error("Could not send worker reply: {}", exc)

    except asyncio.CancelledError:
        logger.info("Worker shutdown requested")
    finally:
        await worker.close()
        await close_db()


def main() -> None:
    """Entry point for the ``dgbit-worker`` console script."""
    setup_logging(log_level=settings.log_level)
    try:
        with publish_worker_events(settings.nng_event_address):
            asyncio.run(run_backtest_worker())
    except KeyboardInterrupt:
        logger.info("Worker interrupted by user")


if __name__ == "__main__":
    main()
