"""Whole updates that link a Group to a group chat: `/group link`, and the tap on its button.

`test_groups.py` has the same button after `/group new`.
"""

import httpx
import pytest
from aiogram import Bot

from tests.harness.backend import (
    CASH,
    FLAT_GROUP,
    FakeBackend,
    Write,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    TELEGRAM_GROUP,
    assert_points_to_private_chat,
    send,
    sent,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

LISBON_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}


async def test_group_link_replies_with_a_button_that_works_once(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_link_code("Lk7_t-9Zp", group_id=str(LISBON_GROUP["id"]))

    await send("/group link in:lisbon", bot, backend)

    assert backend.calls == ["getDirectory", "createChatLinkCode"]
    assert backend.writes == [Write(None, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == (
        "To record for Lisbon trip in a group chat, tap the button and choose the chat."
        " The button works once, for 1 hour."
    )
    assert links(reply) == [
        ("Add to a group chat", "https://t.me/kitty_test_bot?startgroup=Lk7_t-9Zp")
    ]
    assert logs.getvalue() == ""


async def test_group_link_asks_a_user_with_several_groups_to_name_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/group link", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        "You are in more than one Group: Flat 3B and Lisbon trip."
        " Name one with in:, such as in:flat-3b.\n\n"
        "Usage: /group link [in:]\nExample: /group link in:flat-3b"
    )


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/group link in:personal",
            problem(409, "personal_group_restricted"),
            "A Personal Group can't have a chat.",
            id="Personal Group",
        ),
        pytest.param(
            "/group link in:lisbon",
            problem(409, "group_already_linked"),
            "Lisbon trip already has a chat. Send /group unlink first.",
            id="Group with a chat",
        ),
    ],
)
async def test_a_group_that_can_not_get_a_chat_gets_no_button(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.refuse_link_code(refusal)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createChatLinkCode"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_group_link_that_fails_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.refuse_link_code(problem(404, "not_found"))

    await send("/group link", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == "Something went wrong on our side. Please send your command again shortly."
    assert logs.messages("WARNING") == ["A command failed"]


@pytest.mark.parametrize("text", ["/group@kitty_test_bot link", "/group link in:lisbon"])
async def test_group_link_in_a_group_chat_points_to_the_private_chat(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    assert_points_to_private_chat(sent_to_group(telegram))
