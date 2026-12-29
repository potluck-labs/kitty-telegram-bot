"""Whole updates about a group chat that becomes a supergroup, as issue #68 found them by hand."""

from typing import Any

import pytest
from aiogram import Bot
from aiogram.types import Update

from kitty_bot.backend import ActorNotRegistered, BackendError, NoticeNotAccepted
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend, Write, problem
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import BEN, GROUP_ANONYMOUS_BOT, assert_no_trace, message

pytestmark = pytest.mark.usefixtures("started_bot")

OLD_ID, NEW_ID = -735100200, -1007351002003
OLD_CHAT = {"id": OLD_ID, "type": "group", "title": "Flat 3B"}
NEW_CHAT = {"id": NEW_ID, "type": "supergroup", "title": "Flat 3B"}


def service_message(
    sender: dict[str, Any], chat: dict[str, Any], **fields: object
) -> dict[str, Any]:
    raw = message(sender, chat) | fields
    del raw["text"]
    return raw


# Telegram sends this one first.
FROM_OLD_CHAT = {
    "update_id": 41,
    "message": service_message(
        GROUP_ANONYMOUS_BOT, NEW_CHAT, sender_chat=NEW_CHAT, migrate_from_chat_id=OLD_ID
    ),
}
TO_NEW_CHAT = {
    "update_id": 42,
    "message": service_message(BEN, OLD_CHAT, migrate_to_chat_id=NEW_ID),
}
BOTH_MESSAGES = pytest.mark.parametrize(
    "update",
    [
        pytest.param(FROM_OLD_CHAT, id="in the new chat"),
        pytest.param(TO_NEW_CHAT, id="in the old chat"),
    ],
)


async def feed(update: dict[str, Any], bot: Bot, backend: FakeBackend) -> None:
    """Feed the update to a bot that has only Ana on its allowlist."""
    dispatcher = build_dispatcher(frozenset({5550001}), backend)
    await dispatcher.feed_update(bot, Update.model_validate(update))


@BOTH_MESSAGES
async def test_each_message_about_a_migration_moves_the_link_for_any_sender(
    update: dict[str, Any], bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await feed(update, bot, backend)

    assert backend.calls == ["migrateChat"]
    assert backend.writes == [
        Write({"new_chat_id": str(NEW_ID)}, f"tg:upd:{update['update_id']}", chat_id=str(OLD_ID))
    ]
    assert telegram.calls == []
    assert logs.getvalue() == ""


async def test_the_second_report_of_a_migration_changes_nothing(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await feed(FROM_OLD_CHAT, bot, backend)
    backend.refuse_migration(problem(404, "chat_not_linked"))

    await feed(TO_NEW_CHAT, bot, backend)

    assert backend.calls == ["migrateChat", "migrateChat"]
    assert telegram.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(BackendError("the backend gave no readable answer"), id="no answer"),
        # The contract has neither of these here. Their error handlers would write to the chat.
        pytest.param(ActorNotRegistered(), id="not signed up"),
        pytest.param(NoticeNotAccepted(), id="new notice"),
    ],
)
@BOTH_MESSAGES
async def test_a_move_that_fails_is_logged_and_the_chat_hears_nothing(
    update: dict[str, Any],
    failure: BackendError | ActorNotRegistered | NoticeNotAccepted,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.fail_migrations(failure)

    await feed(update, bot, backend)

    assert backend.calls == ["migrateChat"]
    assert telegram.calls == []
    assert [(line["level"], line["message"]) for line in logs.lines()] == [
        ("WARNING", "A move of a chat link failed")
    ]


async def test_another_service_message_from_a_stranger_leaves_no_trace(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    raw = service_message(BEN, OLD_CHAT, new_chat_title="Flat 3C")

    await feed({"update_id": 40, "message": raw}, bot, backend)

    assert_no_trace(telegram, backend, logs)
