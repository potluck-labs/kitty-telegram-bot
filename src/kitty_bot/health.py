"""Checks that the bot still polls Telegram, for the health check of its container.

Docker runs `main` in a process of its own every few seconds, so this module imports nothing big.
The bot and the check share only a file. Telegram answered the last poll at its modification time.
"""

import tempfile
import time
from collections.abc import Callable
from pathlib import Path

LAST_POLL = Path(tempfile.gettempdir()) / "kitty-bot-last-poll"

# Telegram answers a poll within 10 seconds, even with no update. One that hangs takes 70 seconds
# to fail, and the next one gets the rest.
_MAX_SECONDS_SINCE_LAST_POLL = 90


def record_poll() -> None:
    """Note that Telegram has just answered a poll."""
    LAST_POLL.touch()


def main(clock: Callable[[], float] = time.time) -> int:
    """Return the exit code Docker reads: 0 for healthy, 1 for unhealthy."""
    try:
        last_poll = LAST_POLL.stat().st_mtime
    except FileNotFoundError:
        return 1
    return 0 if clock() - last_poll <= _MAX_SECONDS_SINCE_LAST_POLL else 1
