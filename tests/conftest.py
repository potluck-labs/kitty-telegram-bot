import logging
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import sentry_sdk
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot import health
from kitty_bot.backend import HttpBackendClient, open_http
from kitty_bot.logs import configure_logging
from tests.harness.backend import (
    BACKEND_URL,
    BANK,
    CASH,
    LISBON_GROUP,
    REVOLUT,
    FakeBackend,
    chat_link,
    flat_group,
    untracked_money,
)
from tests.harness.error_tracker import FakeSentry
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, start_up
from tests.harness.time import FakeTime, TimeByHand
from tests.harness.updates import message


@pytest.fixture(autouse=True)
def no_poll_yet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test like a new container, where the bot hasn't polled yet."""
    monkeypatch.setattr(health, "LAST_POLL", tmp_path / "last-poll")


@pytest.fixture
async def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def bot(telegram: FakeTelegram) -> Bot:
    return Bot("4200000042:TEST", session=telegram)


@pytest.fixture
async def started_bot(bot: Bot, telegram: FakeTelegram) -> None:
    """Let the bot learn its username, as in production, and let Telegram accept its messages."""
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    await start_up(bot, telegram)


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def two_groups(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B. The sender is Ana, who shares Lisbon trip with Ben too."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(
        CASH, BANK, REVOLUT, untracked_money(0), more_groups=[flat_group(), LISBON_GROUP]
    )


@pytest.fixture
def time() -> FakeTime:
    return FakeTime()


@pytest.fixture
async def hand_time() -> TimeByHand:
    """Time for a test that says itself when each wait of the bot is over."""
    return TimeByHand()


@pytest.fixture
async def http_backend(time: FakeTime) -> AsyncIterator[HttpBackendClient]:
    """The real client, for the tests that look at the requests."""
    async with open_http(BACKEND_URL, "channel-key") as http:
        yield HttpBackendClient(http, clock=time.clock, wait=time.wait)


@pytest.fixture
def restored_logging() -> Iterator[None]:
    """Put back the logging setup that the test replaces."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    logging.captureWarnings(False)


@pytest.fixture
def logs(restored_logging: None) -> LogOutput:
    """The log output of the bot, set up the way production sets it up."""
    output = LogOutput()
    configure_logging(output)
    return output


@pytest.fixture
def sentry() -> Iterator[FakeSentry]:
    """The place that events go to. The test starts the error tracker itself."""
    yield FakeSentry()
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)
