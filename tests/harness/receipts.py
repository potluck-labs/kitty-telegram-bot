"""The buttons of a receipt, a tap on one, and a chat that became a supergroup."""

from typing import Any
from uuid import UUID

from aiogram import Bot
from aiogram.exceptions import TelegramMigrateToChat
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from kitty_bot.backend import BackendClient
from kitty_bot.channel_api.models import Id
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.transaction_buttons import write_short_id
from tests.harness.backend import FakeBackend, chat_link
from tests.harness.telegram import FakeTelegram
from tests.harness.time import FakeTime
from tests.harness.updates import ANA, PRIVATE, tap

# The id of each Transaction in `harness/backend.py`, and how a button writes it.
TRANSACTION_ID = "01890a5d-ac96-774b-bcce-b302099a805d"
SHORT_ID = "AYkKXayWd0u8zrMCCZqAXQ"
ANA_BEN_AND_CARA = frozenset({5550001, 5550002, 5550003})

# A group chat that became a supergroup, as issue #87 found it by hand.
OLD_CHAT = {"id": -735100200, "type": "group", "title": "Flat 3B"}
NEW_CHAT = {"id": -1007351002003, "type": "supergroup", "title": "Flat 3B"}

# What a popup says to someone whose tap can't go on.
NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)
NOT_FOUND = "This Transaction doesn't exist, or you can't see it."
SIGN_UP = (
    "You need to sign up first. Open our private chat and send /start. Then tap the button again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, tap the button again."
)
TAP_FAILED = "Something went wrong on our side. Please tap the button again shortly."


def upgraded() -> TelegramMigrateToChat:
    """The refusal of a call with the id of `OLD_CHAT`. The method doesn't matter."""
    return TelegramMigrateToChat(
        SendMessage(chat_id=1, text="x"),
        "Bad Request: group chat was upgraded to a supergroup chat",
        migrate_to_chat_id=-1007351002003,
    )


def link_flat_chat(backend: FakeBackend, telegram: FakeTelegram) -> None:
    """Link the chat to Flat 3B, and let Telegram take answers to taps and changes of messages."""
    telegram.answer(EditMessageText, True)
    telegram.answer(AnswerCallbackQuery, True)
    backend.answer_chat(chat_link("Flat 3B"))


def receipt_buttons(revision: int = 1) -> list[tuple[str, str | None]]:
    """The buttons of a receipt."""
    return [
        ("Edit", f"tx:edit:{SHORT_ID}:{revision}"),
        ("Delete", f"tx:delete:{SHORT_ID}:{revision}"),
    ]


def short_id_of(item: dict[str, object]) -> str:
    """How a button writes the id of an Account. `account()` makes the item."""
    return write_short_id(Id(UUID(str(item["id"]))))


async def tap_button(
    data: str,
    bot: Bot,
    backend: BackendClient,
    chat: dict[str, Any] = PRIVATE,
    sender: dict[str, Any] = ANA,
    *,
    time: FakeTime | None = None,
    place: dict[str, Any] | None = None,
) -> None:
    """Tap a button of message 7 of this chat. Ana, Ben, and Cara are on the allowlist."""
    wait = (time or FakeTime()).wait
    dispatcher = build_dispatcher(ANA_BEN_AND_CARA, backend, wait=wait)
    await dispatcher.feed_update(bot, tap(data, sender, chat, query_id="99", place=place))


def changed_message(telegram: FakeTelegram, chat: dict[str, Any] = PRIVATE) -> EditMessageText:
    """The one thing that the bot did besides answering the tap: a change of message 7.

    Forget the calls that it took.
    """
    answer, change = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert (answer.callback_query_id, answer.text) == ("99", None)
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (chat["id"], 7)
    telegram.calls.clear()
    return change


def popup(telegram: FakeTelegram) -> str:
    """The text of the one thing that the bot did: a popup that only the person who tapped sees."""
    [answer] = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.callback_query_id == "99"
    assert answer.show_alert is True
    assert answer.text is not None
    # Telegram takes no longer one.
    assert len(answer.text) <= 200
    return answer.text
