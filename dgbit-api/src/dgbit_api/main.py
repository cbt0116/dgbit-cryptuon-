from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from loguru import logger
from tortoise.contrib.fastapi import RegisterTortoise

from dgbit_api.api.paper import router as paper_router
from dgbit_api.api.routes import router
from dgbit_api.core.config import settings
from dgbit_api.core.logging import setup_logging
from dgbit_api.db import connection
from dgbit_api.infra.job_events import receive_worker_events


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan manager for startup/shutdown."""
    # Startup
    setup_logging(
        log_level=settings.log_level,
        format="json" if settings.environment == "production" else "pretty"
    )
    logger.info(f"Starting {settings.app_name} in {settings.environment} mode")
    logger.info("Bybit environment: {}", "testnet" if settings.bybit_testnet else "mainnet")

    # The lifespan and requests run in separate tasks. RegisterTortoise makes
    # the database context available to both and closes it on shutdown.
    async with (
        RegisterTortoise(
            app, db_url=connection.DATABASE_URL, modules=connection.DB_MODULES, generate_schemas=True,
        ),
        receive_worker_events(settings.nng_event_address),
    ):
        yield


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.api_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler for unhandled errors."""
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


app.include_router(router)
app.include_router(paper_router, prefix=settings.api_prefix)


@app.get("/", tags=["system"], summary="Root ping")
async def root() -> dict:
    return {"message": f"{settings.app_name} is running", "version": "0.2.0"}


def run(argv: list[str] | None = None) -> None:
    """Entry point for the ``dgbit-api`` console script."""
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(prog="dgbit-api", description="Start the dgbit REST API")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind (default: 8000)")
    args = parser.parse_args(argv)
    uvicorn.run(app, host=args.host, port=args.port)
