from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from dgbit_core.config import BybitEnvironment


class Settings(BybitEnvironment):
    """Runtime configuration loaded from environment variables and .env files."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    app_name: str = "dgbit-api"
    api_prefix: str = "/api"
    environment: str = "development"
    log_level: str = "INFO"
    api_access_token: SecretStr = SecretStr("")
    api_cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Messaging / worker configuration
    nng_command_address: str = "ipc:///tmp/dgbit_commands.ipc"
    nng_event_address: str = "ipc:///tmp/dgbit_events.ipc"

    # Data defaults
    default_symbol: str = "BTCUSDT"
    default_interval: str = "1"
    bybit_api_key: str = ""
    bybit_api_secret: str = ""

    @field_validator("api_cors_origins")
    @classmethod
    def require_explicit_origins(cls, origins: list[str]) -> list[str]:
        for value in origins:
            origin = urlsplit(value)
            if (
                origin.scheme not in {"http", "https"}
                or not origin.hostname
                or origin.username is not None
                or "*" in value
                or value != f"{origin.scheme}://{origin.netloc}"
            ):
                raise ValueError("API_CORS_ORIGINS must contain explicit HTTP(S) origins")
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
