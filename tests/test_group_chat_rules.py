"""Whole updates that check the rules for every command in a group chat.

`send_command` sends a made-up command, so the rules hold for a command that comes later too.
"""

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Update

from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FLAT_GROUP, FakeBackend, chat_link, problem
from tests.harness.commands import send_command
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons, links
from tests.harness.updates import (
    TELEGRAM_GROUP,
    assert_no_trace,
    message,
    send,
    sent,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

NOT_REGISTERED = problem(403, "actor_not_registered")
NOT_ACCEPTED = problem(403, "notice_not_accepted", current_version=4)
SIGN_UP_FIRST = (
    "You need to sign up before you can use Kitty here. Open our private chat and send /start."
    " Then send your command here again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, send your command here again."
)
REFUSALS = pytest.mark.parametrize(
    ("refusal", "text", "label"),
    [
        pytest.param(NOT_REGISTERED, SIGN_UP_FIRST, "Sign up first", id="not signed up"),
        pytest.param(NOT_ACCEPTED, NEW_NOTICE, "Open private chat", id="new notice"),
    ],
)


def assert_only_opens_the_private_chat(reply: SendMessage, text: str, label: str) -> None:
    assert reply.text == text
    # A button that sends data would have no URL.
    assert links(reply) == [(label, "https://t.me/kitty_test_bot")]


@REFUSALS
async def test_a_command_that_needs_a_tap_on_agree_points_to_the_private_chat(
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_directory(refusal)

    await send_command(bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getDirectory"]
    assert_only_opens_the_private_chat(sent_to_group(telegram), text, label)
    assert logs.getvalue() == ""


def refuse_every_call(backend: FakeBackend, refusal: httpx.Response) -> None:
    backend.answer_chat(refusal)


def refuse_directory_of_linked_chat(backend: FakeBackend, refusal: httpx.Response) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.refuse_directory(refusal)


def refuse_invite_code_of_linked_chat(backend: FakeBackend, refusal: httpx.Response) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.refuse_invite_code(refusal)


@REFUSALS
@pytest.mark.parametrize(
    ("refuse", "calls"),
    [
        (refuse_every_call, ["getChat"]),
        (FakeBackend.refuse_new_group, ["getChat", "createGroup"]),
        (refuse_directory_of_linked_chat, ["getChat", "getDirectory"]),
        (refuse_invite_code_of_linked_chat, ["getChat", "getDirectory", "getInviteCode"]),
    ],
)
async def test_no_path_of_start_in_a_group_chat_shows_the_notice(
    refuse: Callable[[FakeBackend, httpx.Response], None],
    calls: list[str],
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    refuse(backend, refusal)

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == calls
    assert_only_opens_the_private_chat(sent_to_group(telegram), text, label)


@REFUSALS
async def test_a_tap_that_links_a_chat_points_to_the_private_chat(
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.refuse_link(refusal)

    await send("/start@kitty_test_bot Lk7_t-9Zp", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["linkChat"]
    assert_only_opens_the_private_chat(sent_to_group(telegram), text, label)


@REFUSALS
async def test_a_group_that_start_made_is_ready_and_the_next_start_points_to_the_private_chat(
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_chat(problem(404, "chat_not_linked"), refusal)
    backend.refuse_invite_code(refusal)

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "createGroup", "getInviteCode"]
    ready = sent_to_group(telegram)
    assert ready.text == (
        "Flat 3B is ready, but its Join button didn't load."
        " Send /start@kitty_test_bot again to see it."
    )
    assert ready.reply_markup is None

    telegram.calls.clear()
    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls[3:] == ["getChat"]
    assert_only_opens_the_private_chat(sent_to_group(telegram), text, label)


@pytest.mark.parametrize(
    ("refusal", "data"),
    [(NOT_REGISTERED, "sign_up_command:4"), (NOT_ACCEPTED, "accept_notice:4")],
    ids=["not signed up", "new notice"],
)
async def test_the_same_command_in_the_private_chat_shows_the_notice(
    refusal: httpx.Response, data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_directory(refusal)
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await send_command(bot, backend)

    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", data)]


# Telegram puts these in `from` when a message has no person as its sender.
GROUP_ANONYMOUS_BOT = {
    "id": 1087968824,
    "is_bot": True,
    "first_name": "Group",
    "username": "GroupAnonymousBot",
}
CHANNEL_BOT = {
    "id": 136817688,
    "is_bot": True,
    "first_name": "Channel",
    "username": "Channel_Bot",
}
NEWS_CHANNEL = {"id": -1009876543210, "type": "channel", "title": "News"}


@pytest.mark.parametrize("kind", ["message", "edited_message"])
@pytest.mark.parametrize(
    "text",
    [
        "/start@kitty_test_bot",
        "/start@kitty_test_bot Lk7_t-9Zp",
        "/expense@kitty_test_bot 12 lidl",
        "/group@kitty_test_bot",
    ],
)
@pytest.mark.parametrize(
    ("sender", "sender_chat"),
    [
        pytest.param(GROUP_ANONYMOUS_BOT, TELEGRAM_GROUP, id="anonymous admin"),
        pytest.param(CHANNEL_BOT, NEWS_CHANNEL, id="channel"),
    ],
)
async def test_a_command_in_the_name_of_a_chat_leaves_no_trace(
    sender: dict[str, Any],
    sender_chat: dict[str, Any],
    text: str,
    kind: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    raw = message(sender, TELEGRAM_GROUP, text) | {"sender_chat": sender_chat}
    if kind == "edited_message":
        raw["edit_date"] = 1764000001
    # Even with this sender on the allowlist, there is no person to answer.
    dispatcher = build_dispatcher(frozenset({sender["id"]}), backend)

    await dispatcher.feed_update(bot, Update.model_validate({"update_id": 1, kind: raw}))

    assert_no_trace(telegram, backend, logs)
