"""The health check that Docker runs in the bot's container."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from aiogram import Bot
from aiogram.methods import GetUpdates
from aiogram.types import Update

from kitty_bot import health
from kitty_bot.app import run
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import ANA, message

HEALTHY, UNHEALTHY = 0, 1


@asynccontextmanager
async def polling(bot: Bot, backend: FakeBackend, until: asyncio.Event) -> AsyncIterator[None]:
    dispatcher = build_dispatcher(frozenset(), backend)
    running = asyncio.create_task(run(bot, dispatcher, backend))
    async with asyncio.timeout(5):
        await until.wait()
        yield
        await dispatcher.stop_polling()
        await running


async def test_the_bot_is_healthy_once_telegram_answers_a_poll(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    telegram.deliver(Update.model_validate({"update_id": 1, "message": message(ANA)}))

    async with polling(bot, backend, until=telegram.idle):
        assert health.main() == HEALTHY


async def test_the_bot_is_unhealthy_until_telegram_answers_a_poll(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    async with polling(bot, backend, until=telegram.idle):
        assert health.main() == UNHEALTHY


async def test_a_poll_that_telegram_refuses_does_not_count(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    telegram.refuse(GetUpdates, "Bad Request: refused")

    async with polling(bot, backend, until=telegram.polled):
        assert health.main() == UNHEALTHY


# One poll can hang for 70 seconds before aiogram gives up and polls again.
@pytest.mark.parametrize(("seconds", "exit_code"), [(75, HEALTHY), (100, UNHEALTHY)])
async def test_the_bot_turns_unhealthy_when_the_polls_stop(
    seconds: int, exit_code: int, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    telegram.deliver(Update.model_validate({"update_id": 1, "message": message(ANA)}))
    async with polling(bot, backend, until=telegram.idle):
        pass

    assert health.main(clock=lambda: time.time() + seconds) == exit_code
