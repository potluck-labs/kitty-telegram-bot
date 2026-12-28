"""Runs the whole bot, as `main` does, for a test that moves the clock by hand."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram import Bot

from kitty_bot.app import run
from kitty_bot.backend import BackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.time import TimeByHand, let_the_bot_act


@asynccontextmanager
async def running_bot(
    bot: Bot, backend: BackendClient, hand_time: TimeByHand, allowed_user: int
) -> AsyncIterator[None]:
    """Run the whole bot until it only waits, and stop it after the test as a signal would.

    The leases of the fake backend run on the same clock.
    """
    if isinstance(backend, FakeBackend):
        backend.clock = hand_time.clock
    dispatcher = build_dispatcher(frozenset({allowed_user}), backend)
    running = asyncio.create_task(
        run(bot, dispatcher, backend, clock=hand_time.clock, wait=hand_time.wait)
    )
    try:
        await let_the_bot_act()
        yield
        async with asyncio.timeout(5):
            await dispatcher.stop_polling()
            assert await running == 0
    finally:
        running.cancel()
