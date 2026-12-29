"""Reports crashes to Sentry in the EU, without personal data.

A crash is an exception that reaches an ERROR log line. aiogram logs one for a handler that
throws, asyncio for a task, `main` for the whole bot, and the Notification loop for a bug that it
survives.

A failed poll isn't one. aiogram logs it without its exception and polls again, so an outage of
Telegram sends no events, and neither does a bot token that Telegram no longer accepts.
"""

import logging
from typing import Any

import sentry_sdk
from sentry_sdk.integrations.atexit import AtexitIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport
from sentry_sdk.types import Event, Hint

_EVENT_FIELDS = (
    "event_id",
    "timestamp",
    "platform",
    "level",
    "logger",
    "environment",
    "release",
    "sdk",
)
_MECHANISM_FIELDS = (
    "type",
    "handled",
    "source",
    "exception_id",
    "parent_id",
    "is_exception_group",
)
_FRAME_FIELDS = ("filename", "module", "function", "lineno", "in_app")


def start_error_tracker(dsn: str, transport: Transport | None = None) -> None:
    """Report every crash from now on. The events that wait at exit get 2 seconds to leave."""
    sentry_sdk.init(
        dsn=dsn,
        transport=transport,
        before_send=_without_personal_data,
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [],
            "url_query_params": {"mode": "off"},
            "stack_frame_variables": False,
            "frame_context_lines": 0,
        },
        # The default integrations record HTTP requests, and the URL of a Bot API call holds the
        # bot token.
        default_integrations=False,
        integrations=[
            # Sentry's own logs and breadcrumbs stay off. Logs would skip `before_send`.
            LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None),
            # The default callback writes to stderr, and the bot's output is JSON lines.
            AtexitIntegration(callback=lambda pending, timeout: None),
        ],
    )


def _without_personal_data(event: Event, _: Hint) -> Event | None:
    """Build a new event that says only what crashed and where. Drop an event with no exception.

    The rule is the one for logs (see logs.py). Exception messages, local variables, and log
    arguments can hold a Telegram id, a name, a whole update, or a backend request. Copying the
    safe fields also leaves out any field that a later SDK version adds.
    """
    exceptions = (event.get("exception") or {}).get("values")
    if not exceptions:
        return None
    safe: Any = _pick(event, _EVENT_FIELDS)
    safe["exception"] = {"values": [_describe(exception) for exception in exceptions]}
    return safe  # type: ignore[no-any-return]


def _describe(exception: dict[str, Any]) -> dict[str, Any]:
    frames = (exception.get("stacktrace") or {}).get("frames") or []
    return {
        "type": exception["type"],
        "module": exception["module"],
        "mechanism": _pick(exception["mechanism"], _MECHANISM_FIELDS),
        "stacktrace": {"frames": [_pick(frame, _FRAME_FIELDS) for frame in frames]},
    }


def _pick(fields: Any, names: tuple[str, ...]) -> dict[str, Any]:
    return {name: fields[name] for name in names if name in fields}
