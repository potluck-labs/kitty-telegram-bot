"""Whole updates about the bot itself in a chat: someone adds it, removes it, or changes its rights.

The updates are the ones that Telegram sent in a test by hand (issue #68).
"""

from typing import Any

import httpx
import pytest
from aiogram import Bot

from tests.harness.backend import FakeBackend, Write, problem
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import (
    ANA,
    BEN,
    PRIVATE,
    TELEGRAM_GROUP,
    assert_no_trace,
    bot_removed,
    bot_status_changed,
    feed,
)

pytestmark = pytest.mark.usefixtures("started_bot")

BASIC_GROUP = {"id": -4123456789, "type": "group", "title": "Flat 3B"}
# Telegram puts this bot of its own in `from` when an admin stays anonymous.
ANONYMOUS_ADMIN = {
    "id": 1087968824,
    "is_bot": True,
    "first_name": "Group",
    "username": "GroupAnonymousBot",
}
MEMBER = {"status": "member"}
LEFT = {"status": "left"}
KICKED = {"status": "kicked", "until_date": 0}


@pytest.mark.parametrize("chat", [BASIC_GROUP, TELEGRAM_GROUP], ids=["group", "supergroup"])
@pytest.mark.parametrize("new", [LEFT, KICKED], ids=["left", "kicked"])
@pytest.mark.parametrize(
    "sender",
    [
        pytest.param(ANA, id="on the allowlist"),
        pytest.param(BEN, id="outside the allowlist"),
        pytest.param(ANONYMOUS_ADMIN, id="anonymous admin"),
    ],
)
async def test_a_removal_unlinks_the_chat_as_a_channel_call(
    sender: dict[str, Any],
    new: dict[str, Any],
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await feed(bot_status_changed(MEMBER, new, sender, chat), bot, backend)

    assert backend.calls == ["unlinkChat"]
    assert backend.writes == [
        Write(None, "tg:upd:884213", chat_id=str(chat["id"]), is_channel_call=True)
    ]
    assert telegram.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("refusal", "warnings"),
    [
        # Most chats that the bot leaves have no Group, so there is nothing to look into.
        pytest.param(problem(404, "chat_not_linked"), [], id="no link"),
        pytest.param(
            problem(422, "idempotency_key_reused"),
            ["An unlink after a removal failed"],
            id="any other",
        ),
        # The contract gives a Channel call neither of these. The error handlers for them would
        # write to the person who removed the bot.
        pytest.param(
            problem(403, "actor_not_registered"),
            ["An unlink after a removal failed"],
            id="not signed up",
        ),
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4),
            ["An unlink after a removal failed"],
            id="new notice",
        ),
    ],
)
async def test_a_removal_that_the_backend_refuses_sends_nothing_to_telegram(
    refusal: httpx.Response,
    warnings: list[str],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_unlink(refusal)

    await feed(bot_removed(BEN), bot, backend)

    assert backend.calls == ["unlinkChat"]
    assert telegram.calls == []
    assert [line["message"] for line in logs.lines()] == warnings
    assert logs.messages("WARNING") == warnings


ADMINISTRATOR = {"status": "administrator"} | dict.fromkeys(
    (
        "can_be_edited",
        "is_anonymous",
        "can_manage_chat",
        "can_delete_messages",
        "can_manage_video_chats",
        "can_restrict_members",
        "can_promote_members",
        "can_change_info",
        "can_invite_users",
        "can_post_stories",
        "can_edit_stories",
        "can_delete_stories",
        "can_send_welcome_messages",
    ),
    False,
)
CHANNEL = {"id": -1009876543210, "type": "channel", "title": "News"}


@pytest.mark.parametrize(
    ("old", "new", "chat"),
    [
        # The message with `new_chat_members` says the same, and only for a real addition.
        pytest.param(LEFT, MEMBER, TELEGRAM_GROUP, id="added"),
        pytest.param(MEMBER, ADMINISTRATOR, TELEGRAM_GROUP, id="promoted"),
        pytest.param(ADMINISTRATOR, MEMBER, TELEGRAM_GROUP, id="demoted"),
        pytest.param(MEMBER, KICKED, PRIVATE, id="blocked in the private chat"),
        pytest.param(KICKED, MEMBER, PRIVATE, id="unblocked in the private chat"),
        pytest.param(ADMINISTRATOR, LEFT, CHANNEL, id="removed from a channel"),
    ],
)
async def test_any_other_change_of_the_bot_in_a_chat_leaves_no_trace(
    old: dict[str, Any],
    new: dict[str, Any],
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await feed(bot_status_changed(old, new, ANA, chat), bot, backend)

    assert_no_trace(telegram, backend, logs)
