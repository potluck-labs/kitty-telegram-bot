"""What the tests of edits share: a tap on Edit, the message to copy from, and the reply to it.

The receipt is message 7 of a chat, and shows revision 1.
"""

from collections.abc import Sequence
from typing import Any

from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Update

from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.utf16 import index_of_unit
from tests.harness.backend import (
    BANK,
    CASH,
    REVOLUT,
    FakeBackend,
    Write,
    flat_group,
    untracked_money,
)
from tests.harness.receipts import (
    ANA_BEN_AND_CARA,
    SHORT_ID,
    TRANSACTION_ID,
    receipt_buttons,
    tap_button,
)
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import FakeTime
from tests.harness.updates import BEN, KITTY, TELEGRAM_GROUP, message

EDIT = f"tx:edit:{SHORT_ID}:1"
COPY_THIS = "copy this command, change it, and send it as a reply to this message:"
REPLY_AGAIN = (
    "\n\nTo edit the Transaction, reply to the message with the command again, not to this one."
)
CANT_EDIT_HERE = "This Transaction can't be edited here, because one command can't hold all of it."
CHANGED_SINCE = (
    "This Transaction has changed since you tapped Edit, so your edit wasn't saved."
    " Tap Edit again to change it. This is how it is now:"
)
REPLY_ID = 12
GROUP_KEY = "tg:-1001234567890:12"
PRIVATE_KEY = "tg:5550001:12"
# The ticket names Ana's Username like this.
USERNAMES = {"Ana": "ana", "Ben": "ben", "Cara": "cara"}
UNTRACKED = untracked_money(0)
FROM_BEN = BEN | {"username": "ben"}


def flat(me: str = "Ana", placeholders: Sequence[str] = ()) -> dict[str, object]:
    """Build Flat 3B with the Usernames of the ticket."""
    group = flat_group(me=me, placeholders=placeholders)
    members: Any = group["members"]
    return group | {
        "members": [each | {"username": USERNAMES.get(each["name"])} for each in members]
    }


def answer_directory(
    backend: FakeBackend, group: dict[str, object] | None = None, me: str = "Ana"
) -> None:
    backend.answer_directory(CASH, BANK, REVOLUT, UNTRACKED, more_groups=[group or flat(me)])


async def tap_edit(
    bot: Bot,
    backend: FakeBackend,
    chat: dict[str, Any] = TELEGRAM_GROUP,
    sender: dict[str, Any] = FROM_BEN,
    time: FakeTime | None = None,
    place: dict[str, Any] | None = None,
) -> None:
    """Tap Edit under the receipt, which is message 7 of the chat."""
    await tap_button(EDIT, bot, backend, chat, sender, time=time, place=place)


def asked(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> SendMessage:
    """The message with the command, which is all that the bot sent besides answering the tap."""
    answer, question = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert (answer.callback_query_id, answer.text) == ("99", None)
    assert isinstance(question, SendMessage)
    assert question.chat_id == chat["id"]
    return question


def entity_texts(question: SendMessage) -> list[tuple[str, str]]:
    """The type and the text of each entity."""
    return [
        (
            entity.type,
            question.text[
                index_of_unit(question.text, entity.offset) : index_of_unit(
                    question.text, entity.offset + entity.length
                )
            ],
        )
        for entity in question.entities or []
    ]


def as_message(question: SendMessage, chat: dict[str, Any]) -> dict[str, Any]:
    """Turn what the bot sent into the message that a reply holds."""
    entities = [entity.model_dump(exclude_none=True) for entity in question.entities or []]
    return message(KITTY, chat, question.text) | {"message_id": 11, "entities": entities}


async def reply_to(
    question: dict[str, Any],
    content: str | dict[str, Any],
    bot: Bot,
    backend: FakeBackend,
    chat: dict[str, Any] = TELEGRAM_GROUP,
    sender: dict[str, Any] = FROM_BEN,
    time: FakeTime | None = None,
) -> None:
    """Reply to a message with a text, or with other content such as a photo."""
    fields = {"text": content} if isinstance(content, str) else content
    raw = message(sender, chat) | {"message_id": REPLY_ID}
    del raw["text"]
    raw |= fields | {"reply_to_message": question}
    dispatcher = build_dispatcher(ANA_BEN_AND_CARA, backend, wait=(time or FakeTime()).wait)
    await dispatcher.feed_update(bot, Update.model_validate({"update_id": 1, "message": raw}))


def edit_write(body: dict[str, object], key: str = GROUP_KEY, actor: str = "5550002") -> Write:
    """The one write of an edit of revision 1."""
    return Write(body, key, transaction_id=TRANSACTION_ID, revision=1, actor_id=actor)


def changed_receipt(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> str:
    """The one thing that the bot did: the receipt shows the new revision, with fresh buttons."""
    [change] = telegram.calls
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (chat["id"], 7)
    assert buttons(change) == receipt_buttons(revision=2)
    assert change.text is not None
    return change.text


def answer_of(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> SendMessage:
    """The one thing that the bot did: an answer to the reply. In a group chat it points at it."""
    [answer] = telegram.calls
    assert isinstance(answer, SendMessage)
    assert answer.chat_id == chat["id"]
    if chat["type"] != "private":
        assert answer.reply_parameters is not None
        assert answer.reply_parameters.message_id == REPLY_ID
    return answer
