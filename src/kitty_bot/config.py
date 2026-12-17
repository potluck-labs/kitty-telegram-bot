"""The bot's settings, from environment variables or from files in /run/secrets."""

from pathlib import Path
from typing import Annotated

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_SECRETS_DIR = Path("/run/secrets")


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

    @field_validator("allowed_users", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        ids = [part.strip() for part in value.split(",") if part.strip()]
        if not all(part.isascii() and part.isdigit() for part in ids):
            raise ValueError("must be a comma-separated list of Telegram user ids")
        return frozenset(int(part) for part in ids)
