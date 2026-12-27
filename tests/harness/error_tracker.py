"""A Sentry transport that sends nothing and keeps what would leave the bot."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import sentry_sdk
from aiogram import Bot, Dispatcher
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from kitty_bot.app import run
from kitty_bot.backend import HttpBackendClient
from kitty_bot.error_tracker import start_error_tracker

EU_DSN = "https://public@o1.ingest.de.sentry.io/2"


class FakeSentry(Transport):
    def __init__(self) -> None:
        super().__init__()
        self._envelopes: list[Envelope] = []
        self.received = asyncio.Event()

    def capture_envelope(self, envelope: Envelope) -> None:
        self._envelopes.append(envelope)
        self.received.set()

    def envelopes(self) -> list[Envelope]:
        """What would go over the network. The SDK holds some data back until a flush."""
        sentry_sdk.flush()
        return self._envelopes

    def events(self) -> list[Any]:
        return [envelope.get_event() for envelope in self.envelopes()]

    def sent(self) -> str:
        return "\n".join(envelope.serialize().decode() for envelope in self.envelopes())


async def run_until_crash(
    bot: Bot, dispatcher: Dispatcher, backend: HttpBackendClient, sentry: FakeSentry
) -> None:
    """Run the bot as in production, with crash reports on, until it has reported one crash.

    The crash comes from an update, so no Notification waits, and a test needs no route for them.
    """
    start_error_tracker(EU_DSN, sentry)
    with patch.object(backend, "lease_notifications", AsyncMock(return_value=[])):
        running = asyncio.create_task(run(bot, dispatcher, backend))
        async with asyncio.timeout(5):
            await sentry.received.wait()
            await dispatcher.stop_polling()
            await running
