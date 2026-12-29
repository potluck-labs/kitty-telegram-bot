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


SEND_AGAIN = "Editing a sent command changes nothing. Send it again as a new message."
TAP_EDIT = (
    "Editing a sent command changes nothing. To change what it recorded, tap Edit under the"
    " receipt. If it recorded nothing, send it again as a new message."
)


def assert_only_the_reply(
    telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput, chat_id: int, text: str
) -> None:
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == chat_id
    assert reply.reply_parameters is not None
    assert reply.reply_parameters.message_id == 7
    assert reply.text == text
    assert backend.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    "chat",
    [PRIVATE, TELEGRAM_GROUP | {"type": "group"}, TELEGRAM_GROUP],
    ids=["private", "group", "supergroup"],
)
@pytest.mark.parametrize(
    "command",
    [
        "/expense 12 groceries",
        "/transfer 200 bank cash",
        "/income 2400",
        "/loan 50 @ben",
        "/settle 23.40 @ana",
        # Its first try may have recorded something, whatever the text says now.
        "/expense",
    ],
)
async def test_an_edited_command_that_records_points_to_the_edit_button(
    command: str,
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await edit(command, bot, backend, chat)

    assert_only_the_reply(telegram, backend, logs, chat["id"], TAP_EDIT)


@pytest.mark.parametrize("command", ["/account new bank", "/balance", "/start", "/unknown"])
async def test_any_other_edited_command_gets_a_reply_in_the_private_chat(
    command: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await edit(command, bot, backend)

    assert_only_the_reply(telegram, backend, logs, 5550001, SEND_AGAIN)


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

    assert_only_the_reply(telegram, backend, logs, 5550001, TAP_EDIT)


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
    "command",
    ["/balance", "/account", "/timezone", "/start", "/start x7Kq_2-mPz"],
)
async def test_any_other_edited_command_that_the_bot_answers_in_a_group_chat_gets_a_reply(
    command: str,
    kind: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await edit(command, bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert_only_the_reply(telegram, backend, logs, -1001234567890, SEND_AGAIN)


@pytest.mark.parametrize("text", ["/roll 12", "/roll@kitty_test_bot 12", "/roll"])
async def test_an_edited_command_that_does_nothing_in_a_group_chat_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await edit(text, bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)
