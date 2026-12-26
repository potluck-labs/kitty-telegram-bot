"""Good settings for a test, with the ones it wants to change."""

import pytest

GOOD = {
    "TELEGRAM_BOT_TOKEN": "4200000042:TEST",
    "CHANNEL_API_KEY": "channel-key",
    "BACKEND_URL": "http://backend:3000",
    "ALLOWED_USERS": "5550001",
}


def set_settings(monkeypatch: pytest.MonkeyPatch, **changes: str | None) -> None:
    """Set the environment variables of the bot. A change to `None` leaves one out."""
    # A DSN in the developer's own shell must not reach a test.
    for name, value in ({"SENTRY_DSN": None} | GOOD | changes).items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
