from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from types import ModuleType

from loguru import logger
from tortoise import Tortoise, connections

DATABASE_URL = "sqlite://db/dgbit.db"
DB_MODULES: dict[str, Iterable[str | ModuleType]] = {"models": ["dgbit_api.db.models"]}


async def init_db() -> None:
    """Initialize database connection and generate schemas."""
    logger.info("Initializing database connection...")

    await Tortoise.init(
        db_url=DATABASE_URL,
        modules=DB_MODULES,
    )

    # Generate schemas
    await Tortoise.generate_schemas()
    logger.info("Database initialized and schemas generated")


async def close_db() -> None:
    """Close database connections."""
    logger.info("Closing database connections...")
    await connections.close_all()


@asynccontextmanager
async def get_db() -> AsyncGenerator[Tortoise, None]:
    """Get database connection context."""
    await init_db()
    try:
        yield Tortoise.get_connection("default")
    finally:
        await close_db()
