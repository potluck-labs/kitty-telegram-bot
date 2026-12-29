"""Whole updates with `/expense` in a group chat, where every Expense would be a shared one."""

import pytest
from aiogram import Bot

from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import BEN, TELEGRAM_GROUP, assert_no_trace, send, sent_to_group

pytestmark = pytest.mark.usefixtures("started_bot")


@pytest.mark.parametrize("kind", ["group", "supergroup"])
@pytest.mark.parametrize(
    "text",
    [
        "/expense@kitty_test_bot 36.90 groceries",
        "/expense 36.90 groceries",
        "/expense 8 groceries split:me",
        "/expense",
    ],
)
async def test_an_expense_in_a_group_chat_gets_a_reply_and_no_backend_request(
    text: str, kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP | {"type": kind})

    reply = sent_to_group(telegram)
    assert reply.text == "Kitty can't record shared Expenses yet."
    assert reply.reply_markup is None
    assert backend.calls == []
    assert logs.getvalue() == ""


async def test_an_expense_for_another_bot_in_a_group_chat_leaves_no_trace(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send("/expense@other_bot 36.90 groceries", bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/expense 12 groceries", "/expense@kitty_test_bot 12 groceries"])
async def test_an_expense_in_a_group_chat_from_outside_the_allowlist_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, sender=BEN)

    assert_no_trace(telegram, backend, logs)
