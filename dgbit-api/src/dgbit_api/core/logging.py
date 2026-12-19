import sys

from loguru import logger


def setup_logging(log_level: str = "INFO", format: str = "json") -> None:
    """Configure structured logging for the application."""

    # Remove default handler
    logger.remove()

    if format == "json":
        # JSON logging for production: one JSON object per line, from loguru itself.
        logger.add(sys.stdout, level=log_level, serialize=True)
    else:
        # Human-readable logging for development
        logger.add(
            sys.stdout,
            format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>",
            level=log_level,
            colorize=True,
        )


def get_logger(name: str = None):
    """Get a configured logger instance."""
    if name:
        return logger.bind(logger=name)
    return logger
