"""Whole updates with a command in a group chat, where the bot shows nobody's Accounts."""

import pytest
from aiogram import Bot

from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import (
    BEN,
    TELEGRAM_GROUP,
    assert_no_trace,
    assert_points_to_private_chat,
    send,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

BASIC_GROUP = {"id": -4001234567, "type": "group", "title": "Trip"}


@pytest.mark.parametrize("chat", [TELEGRAM_GROUP, BASIC_GROUP], ids=["supergroup", "group"])
@pytest.mark.parametrize(
    "text",
    [
        "/transfer 50 bank cash",
        "/income 2000 bank note:salary",
        "/account",
        "/timezone Europe/Lisbon",
        "/group new Trip",
        "/group@kitty_test_bot new",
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
    await send(text, bot, backend, chat)

    assert_points_to_private_chat(sent_to_group(telegram, chat))
    assert backend.calls == []


@pytest.mark.parametrize(
    "text",
    [
        "/account@other_bot",
        "/accounts",
        "our /account",
    ],
)
async def test_a_message_with_no_answer_in_a_group_chat_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/account", "/account@kitty_test_bot", "/expense 12 groceries"])
async def test_a_command_in_a_group_chat_from_outside_the_allowlist_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, sender=BEN)

    assert_no_trace(telegram, backend, logs)
