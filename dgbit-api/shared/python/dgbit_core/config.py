"""Shared Bybit environment selection for API, services and direct clients."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class BybitEnvironment(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bybit_testnet: bool = True


def resolve_testnet(testnet: bool | None = None) -> bool:
    """Explicit arguments override settings; otherwise default safely to testnet."""
    return BybitEnvironment().bybit_testnet if testnet is None else testnet
