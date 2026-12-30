"""People, chats, and messages to build updates from, and checks on what the bot did with one."""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Update
from aiogram.utils.formatting import sizeof

from kitty_bot.backend import BackendClient
from kitty_bot.command_list import COMMANDS, Command
from kitty_bot.dispatcher import build_dispatcher, utc_now
from tests.harness.backend import SENT_AT, FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram

ANA = {"id": 5550001, "is_bot": False, "first_name": "Ana", "username": "ana_berlin"}
BEN = {"id": 5550002, "is_bot": False, "first_name": "Ben", "username": "ben_lisbon"}
CARA = {"id": 5550003, "is_bot": False, "first_name": "Cara", "username": "cara_porto"}
# Zelda's values are in no file name, function name, or fixed text, so a leaked one stands out.
ZELDA_ID = 7345550199
ZELDA = {"id": ZELDA_ID, "is_bot": False, "first_name": "Zeldamina", "username": "zelda_porto"}
ZELDAS_CHAT = {"id": ZELDA_ID, "type": "private", "first_name": "Zeldamina"}
PRIVATE = {"id": 5550001, "type": "private", "first_name": "Ana"}
BENS_CHAT = {"id": 5550002, "type": "private", "first_name": "Ben"}
TELEGRAM_GROUP = {"id": -1001234567890, "type": "supergroup", "title": "Flat 3B"}
# This bot, as Telegram names it in an update.
KITTY = {
    "id": 4200000042,
    "is_bot": True,
    "first_name": "Kitty test bot",
    "username": "kitty_test_bot",
}

# Telegram puts this in `from` when the sender is an anonymous admin.
GROUP_ANONYMOUS_BOT = {
    "id": 1087968824,
    "is_bot": True,
    "first_name": "Group",
    "username": "GroupAnonymousBot",
}


# What Telegram adds to a message in a topic of a supergroup.
IN_TOPIC = {"message_thread_id": 31, "is_topic_message": True}
# A reply in a supergroup without topics has a thread too, but the bot can't send to that one.
IN_REPLY_THREAD = {"message_thread_id": 7}

# The person that every tap-to-mention names. Kitty doesn't use the id.
MENTIONED_ID = 5550642


def message(
    sender: dict[str, Any] | None,
    chat: dict[str, Any] = PRIVATE,
    text: str = "37 lidl",
    mentions: Sequence[str] = (),
) -> dict[str, Any]:
    """Build a message. Each of `mentions` is a name in the text that is a tap-to-mention."""
    raw: dict[str, Any] = {
        "message_id": 7,
        "date": int(datetime.fromisoformat(SENT_AT).timestamp()),
        "chat": chat,
        "text": text,
    }
    if mentions:
        raw["entities"] = [_tap_to_mention(name, text) for name in mentions]
    return raw if sender is None else raw | {"from": sender}


def _tap_to_mention(name: str, text: str) -> dict[str, Any]:
    """Build the entity that Telegram puts on the first place of a name in a text."""
    return {
        "type": "text_mention",
        "offset": sizeof(text[: text.index(name)]),
        "length": sizeof(name),
        "user": {"id": MENTIONED_ID, "is_bot": False, "first_name": name},
    }


def tap(
    data: str | None,
    sender: dict[str, Any] = ANA,
    chat: dict[str, Any] | None = None,
    *,
    query_id: str = "4382bfdwdsb323b2d9",
    place: dict[str, Any] | None = None,
) -> Update:
    """Build the update of a tap on a button. Without `chat`, it is in the sender's private chat.

    `place` can be `IN_TOPIC` or `IN_REPLY_THREAD`.
    """
    in_chat = message(None, chat or {"id": sender["id"], "type": "private"})
    query = {
        "id": query_id,
        "from": sender,
        "chat_instance": "1",
        "data": data,
        "message": in_chat | (place or {}),
    }
    return Update.model_validate({"update_id": 1, "callback_query": query})


def bot_status_changed(
    old: dict[str, Any],
    new: dict[str, Any],
    sender: dict[str, Any] = ANA,
    chat: dict[str, Any] = TELEGRAM_GROUP,
) -> Update:
    """Build the update about the place of the bot in a chat, such as `{"status": "left"}`."""
    change = {
        "chat": chat,
        "from": sender,
        "date": int(datetime.fromisoformat(SENT_AT).timestamp()),
        "old_chat_member": old | {"user": KITTY},
        "new_chat_member": new | {"user": KITTY},
    }
    return Update.model_validate({"update_id": 884213, "my_chat_member": change})


def bot_removed(sender: dict[str, Any] = ANA, chat: dict[str, Any] = TELEGRAM_GROUP) -> Update:
    """Build the update that Telegram sends when someone removes the bot from a group chat."""
    return bot_status_changed({"status": "member"}, {"status": "left"}, sender, chat)


def service_message(
    content: dict[str, Any],
    sender: dict[str, Any] = ANA,
    chat: dict[str, Any] = TELEGRAM_GROUP,
    *,
    update_id: int = 884214,
) -> Update:
    """Build the update of a message that Telegram itself posts about a chat, with no text."""
    raw = message(sender, chat) | content
    del raw["text"]
    return Update.model_validate({"update_id": update_id, "message": raw})


def bot_added(sender: dict[str, Any] = ANA, chat: dict[str, Any] = TELEGRAM_GROUP) -> Update:
    """Build the message that Telegram posts when someone adds the bot to a group chat."""
    return service_message({"new_chat_members": [KITTY]}, sender, chat)


async def feed(update: Update, bot: Bot, backend: BackendClient) -> None:
    """Feed an update to a bot that has only Ana on its allowlist."""
    await build_dispatcher(frozenset({5550001}), backend).feed_update(bot, update)


async def send(
    text: str,
    bot: Bot,
    backend: BackendClient,
    chat: dict[str, Any] = PRIVATE,
    sender: dict[str, Any] = ANA,
    clock: Callable[[], datetime] = utc_now,
    commands: Sequence[Command] = COMMANDS,
    sent_at: datetime | None = None,
    allowed_users: frozenset[int] = frozenset({5550001}),
    mentions: Sequence[str] = (),
) -> None:
    """Send a message to a bot that has Ana on its allowlist. `message()` has its send time."""
    raw = message(sender, chat, text, mentions)
    if sent_at is not None:
        raw["date"] = int(sent_at.timestamp())
    update = Update.model_validate({"update_id": 1, "message": raw})
    dispatcher = build_dispatcher(allowed_users, backend, clock=clock, commands=commands)
    await dispatcher.feed_update(bot, update)


def sent(telegram: FakeTelegram) -> list[SendMessage]:
    """The messages the bot sent, all to Ana. It may answer taps, and must do nothing else."""
    calls = [call for call in telegram.calls if not isinstance(call, AnswerCallbackQuery)]
    messages = [call for call in calls if isinstance(call, SendMessage)]
    assert messages == calls
    assert {call.chat_id for call in messages} <= {5550001}
    return messages


def sent_to_group(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> SendMessage:
    """The one thing the bot did: a reply to the message in this group chat."""
    [reply] = telegram.calls
    return _as_reply_in(chat, reply)


def sent_to_group_and_sender(
    telegram: FakeTelegram, sender: dict[str, Any] = ANA
) -> tuple[SendMessage, SendMessage]:
    """The two things the bot did: a reply in the group chat, and then a private message."""
    reply, private = telegram.calls
    assert isinstance(private, SendMessage)
    assert private.chat_id == sender["id"]
    return _as_reply_in(TELEGRAM_GROUP, reply), private


def _as_reply_in(chat: dict[str, Any], call: object) -> SendMessage:
    assert isinstance(call, SendMessage)
    assert call.chat_id == chat["id"]
    assert call.reply_parameters is not None
    assert call.reply_parameters.message_id == 7
    return call


def assert_points_to_private_chat(reply: SendMessage) -> None:
    assert reply.text == "This command works only in our private chat. Nothing was recorded."
    assert reply.reply_markup == InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Open private chat", url="https://t.me/kitty_test_bot")]
        ]
    )


def assert_no_trace(telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput) -> None:
    assert telegram.calls == []
    assert backend.calls == []
    assert logs.getvalue() == ""
