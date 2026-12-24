"""Whole updates with a command in a group chat, where the bot shows nobody's Accounts."""

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update

from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, start_up
from tests.harness.updates import ANA, BEN, TELEGRAM_GROUP, assert_no_trace, message

BASIC_GROUP = {"id": -4001234567, "type": "group", "title": "Trip"}


@pytest.fixture(autouse=True)
async def started_bot(bot: Bot, telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    await start_up(bot, telegram)


async def send(
    text: str,
    bot: Bot,
    backend: FakeBackend,
    *,
    chat: dict[str, object] = TELEGRAM_GROUP,
    sender: dict[str, object] = ANA,
) -> None:
    """Send a message to a bot with only Ana on the allowlist."""
    update = Update.model_validate({"update_id": 1, "message": message(sender, chat, text)})
    await build_dispatcher(frozenset({5550001}), backend).feed_update(bot, update)


@pytest.mark.parametrize("chat", [TELEGRAM_GROUP, BASIC_GROUP], ids=["supergroup", "group"])
@pytest.mark.parametrize(
    "text",
    [
        "/transfer 50 bank cash",
        "/income 2000 bank note:salary",
        "/account",
        "/timezone Europe/Lisbon",
        "/account@kitty_test_bot",
        "/transfer@Kitty_Test_Bot 50 bank cash",
    ],
)
async def test_a_private_only_command_in_a_group_chat_gets_a_button_to_the_private_chat(
    text: str,
    chat: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    await send(text, bot, backend, chat=chat)

    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == chat["id"]
    assert reply.reply_parameters is not None
    assert reply.reply_parameters.message_id == 7
    assert reply.text == "This command works only in our private chat. Nothing was recorded."
    assert reply.reply_markup == InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Open private chat", url="https://t.me/kitty_test_bot")]
        ]
    )
    assert backend.calls == []


@pytest.mark.parametrize(
    "text",
    [
        "/account@other_bot",
        "/expense 12 groceries",
        "/expense@kitty_test_bot 12 groceries",
        "/accounts",
        "our /account",
    ],
)
async def test_a_message_with_no_answer_in_a_group_chat_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/account", "/account@kitty_test_bot", "/expense 12 groceries"])
async def test_a_command_in_a_group_chat_from_outside_the_allowlist_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, sender=BEN)

    assert_no_trace(telegram, backend, logs)
