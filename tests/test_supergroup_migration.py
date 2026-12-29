"""Whole updates about a group chat that becomes a supergroup, as issue #68 found them by hand."""

import pytest
from aiogram import Bot
from aiogram.types import Update

from kitty_bot.backend import ActorNotRegistered, BackendError, NoticeNotAccepted
from tests.harness.backend import FakeBackend, Write, problem
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import BEN, GROUP_ANONYMOUS_BOT, assert_no_trace, feed, service_message

pytestmark = pytest.mark.usefixtures("started_bot")

OLD_ID, NEW_ID = -735100200, -1007351002003
OLD_CHAT = {"id": OLD_ID, "type": "group", "title": "Flat 3B"}
NEW_CHAT = {"id": NEW_ID, "type": "supergroup", "title": "Flat 3B"}


# Telegram sends this one first.
FROM_OLD_CHAT = service_message(
    {"sender_chat": NEW_CHAT, "migrate_from_chat_id": OLD_ID},
    GROUP_ANONYMOUS_BOT,
    NEW_CHAT,
    update_id=41,
)
# Ben isn't on the allowlist.
TO_NEW_CHAT = service_message({"migrate_to_chat_id": NEW_ID}, BEN, OLD_CHAT, update_id=42)
BOTH_MESSAGES = pytest.mark.parametrize(
    "update",
    [
        pytest.param(FROM_OLD_CHAT, id="in the new chat"),
        pytest.param(TO_NEW_CHAT, id="in the old chat"),
    ],
)


@BOTH_MESSAGES
async def test_each_message_about_a_migration_moves_the_link_for_any_sender(
    update: Update, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await feed(update, bot, backend)

    assert backend.calls == ["migrateChat"]
    assert backend.writes == [
        Write(
            {"new_chat_id": str(NEW_ID)},
            f"tg:upd:{update.update_id}",
            chat_id=str(OLD_ID),
            is_channel_call=True,
        )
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
    update: Update,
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
    await feed(service_message({"new_chat_title": "Flat 3C"}, BEN, OLD_CHAT), bot, backend)

    assert_no_trace(telegram, backend, logs)
