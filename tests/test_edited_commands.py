"""Whole updates with an edited message go into the dispatcher. Only a command gets a reply."""

from typing import Any

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, start_up
from tests.harness.updates import ANA, PRIVATE, TELEGRAM_GROUP, assert_no_trace, message


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


async def edit(text: str, bot: Bot, backend: FakeBackend, chat: dict[str, Any] = PRIVATE) -> None:
    edited = message(ANA, chat, text) | {"edit_date": 1764000001}
    update = Update.model_validate({"update_id": 1, "edited_message": edited})
    await build_dispatcher(frozenset({5550001}), backend).feed_update(bot, update)


def assert_only_the_reply(
    telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput, chat_id: int
) -> None:
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == chat_id
    assert reply.reply_parameters is not None
    assert reply.reply_parameters.message_id == 7
    assert reply.text == "Editing a sent command changes nothing. Send it again as a new message."
    assert backend.calls == []
    assert logs.getvalue() == ""


async def test_an_edited_command_gets_a_reply_and_no_backend_request(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await edit("/expense 12 groceries", bot, backend)

    assert_only_the_reply(telegram, backend, logs, chat_id=5550001)


@pytest.mark.parametrize("text", ["37 lidl", "see /expense", "/", "/usr/bin", "/expense@"])
async def test_an_edited_message_that_is_not_a_command_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await edit(text, bot, backend)

    assert_no_trace(telegram, backend, logs)


async def test_an_edited_command_that_names_this_bot_gets_the_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await start_up(bot, telegram)

    await edit("/expense@Kitty_Test_Bot 12 groceries", bot, backend)

    assert_only_the_reply(telegram, backend, logs, chat_id=5550001)


@pytest.mark.parametrize("chat", [PRIVATE, TELEGRAM_GROUP], ids=["private", "group"])
async def test_an_edited_command_that_names_another_bot_leaves_no_trace(
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await start_up(bot, telegram)

    await edit("/transfer@other_bot 12", bot, backend, chat)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("kind", ["group", "supergroup"])
@pytest.mark.parametrize(
    "command", ["/expense", "/transfer", "/income", "/account", "/timezone", "/start"]
)
async def test_an_edited_command_that_the_bot_answers_in_a_group_chat_gets_the_reply(
    command: str,
    kind: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await edit(command, bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert_only_the_reply(telegram, backend, logs, chat_id=-1001234567890)


@pytest.mark.parametrize(
    "text", ["/roll 12", "/roll@kitty_test_bot 12", "/roll", "/start x7Kq_2-mPz"]
)
async def test_an_edited_command_that_does_nothing_in_a_group_chat_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await edit(text, bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)
