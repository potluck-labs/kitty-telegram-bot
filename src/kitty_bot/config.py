"""The bot's settings, from environment variables or from files in /run/secrets."""

from pathlib import Path
from typing import Annotated

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sentry_sdk.utils import Dsn

_SECRETS_DIR = Path("/run/secrets")

# Every DSN of Sentry's EU data region has a host that ends like this.
_EU_SENTRY = ".ingest.de.sentry.io"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        secrets_dir=_SECRETS_DIR if _SECRETS_DIR.is_dir() else None,
        hide_input_in_errors=True,
    )

    telegram_bot_token: Annotated[SecretStr, Field(min_length=1)]
    channel_api_key: Annotated[SecretStr, Field(min_length=1)]
    backend_url: AnyHttpUrl
    # Telegram user ids are personal data, so `repr` leaves them out.
    allowed_users: Annotated[frozenset[int], NoDecode, Field(repr=False)] = frozenset()
    # Without it, the bot reports no crashes.
    sentry_dsn: SecretStr | None = None

    @field_validator("allowed_users", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        ids = [part.strip() for part in value.split(",") if part.strip()]
        if not all(part.isascii() and part.isdigit() for part in ids):
            raise ValueError("must be a comma-separated list of Telegram user ids")
        return frozenset(int(part) for part in ids)

    @field_validator("sentry_dsn")
    @classmethod
    def _stays_in_the_eu(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value():
            return None
        dsn = Dsn(value.get_secret_value())
        if dsn.scheme != "https" or not dsn.host.endswith(_EU_SENTRY):
            raise ValueError("must be a DSN of Sentry's EU data region")
        return value
