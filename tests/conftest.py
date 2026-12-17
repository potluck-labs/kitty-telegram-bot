import logging
from collections.abc import Iterator

import pytest
from aiogram import Bot

from kitty_bot.logs import configure_logging
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram


@pytest.fixture
async def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def bot(telegram: FakeTelegram) -> Bot:
    return Bot("4200000042:TEST", session=telegram)


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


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
