"""Runs the whole bot, or only its loop, for a test that moves the clock by hand."""

import asyncio
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from itertools import count
from uuid import UUID

from aiogram import Bot
from aiogram.methods import SendMessage

from kitty_bot.app import run
from kitty_bot.backend import BackendClient
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.notification_loop import NotificationLoop
from tests.harness.backend import FakeBackend
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import TimeByHand, let_the_bot_act


class _NoThreads(ThreadPoolExecutor):
    """Runs each call at once, in the thread of the event loop.

    aiogram runs a filter that isn't async in a thread. The bot then needs more turns of the loop on
    some runs than on others, and `let_the_bot_act` gives it a fixed number.
    """

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        future: Future[T] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future


@asynccontextmanager
async def running_bot(
    bot: Bot, backend: BackendClient, hand_time: TimeByHand, allowed_user: int
) -> AsyncIterator[None]:
    """Run the whole bot until it only waits, and stop it after the test as a signal would.

    The leases of the fake backend run on the same clock.
    """
    if isinstance(backend, FakeBackend):
        backend.clock = hand_time.clock
    asyncio.get_running_loop().set_default_executor(_NoThreads())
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


@asynccontextmanager
async def running_loop(
    bot: Bot, backend: FakeBackend, hand_time: TimeByHand
) -> AsyncIterator[NotificationLoop]:
    """Run the loop until it only waits, and stop it after the test."""
    backend.clock = hand_time.clock
    numbers = count(1)
    loop = NotificationLoop(
        bot,
        backend,
        clock=hand_time.clock,
        wait=hand_time.wait,
        new_uuid=lambda: UUID(int=next(numbers)),
    )
    running = asyncio.create_task(loop.run())
    try:
        await let_the_bot_act()
        yield loop
        loop.stop()
        async with asyncio.timeout(5):
            await running
    finally:
        running.cancel()


async def deliver_to_user(
    user: str,
    item: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> dict[str, str]:
    """Let the loop send a Notification to a User, and give the data of each button by its label.

    `user` is the Telegram id. Forget the calls that it took.
    """
    backend.queue_notifications(item)
    async with running_loop(bot, backend, hand_time):
        pass
    [notification] = telegram.calls
    assert isinstance(notification, SendMessage)
    assert notification.chat_id == user
    telegram.calls.clear()
    backend.calls.clear()
    return {label: data for label, data in buttons(notification) if data is not None}
