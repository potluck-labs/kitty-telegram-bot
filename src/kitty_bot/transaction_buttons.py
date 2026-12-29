"""The buttons under a receipt, and the data that they hold.

Telegram allows 64 bytes, so an id takes 22 characters there. The data holds no name and no amount.
It comes back from the app of the person who taps, so what the bot can't have made doesn't read, and
the first handler drops it.
"""

import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from pydantic import BeforeValidator, PlainSerializer

from kitty_bot.channel_api.models import Id, Transaction
from kitty_bot.editable_kinds import editable_kind_of


def write_short_id(id_: Id) -> str:
    """Write an id in 22 characters: its 16 bytes in URL-safe Base64, without padding."""
    return urlsafe_b64encode(id_.root.bytes).decode().removesuffix("==")


def read_short_id(text: str) -> Id:
    """Read an id that `write_short_id` wrote. Any other text raises a ValueError."""
    id_ = Id(UUID(bytes=urlsafe_b64decode(f"{text}==")))
    # The decoder skips characters that aren't Base64, and bits that the id doesn't use.
    if write_short_id(id_) != text:
        raise ValueError("not a short id")
    return id_


def read_revision(text: str) -> int:
    """Read a revision number as the bot writes it. Any other text raises a ValueError."""
    # `int()` also takes a sign, spaces, underscores, and the digits of other scripts.
    if not re.fullmatch(r"[1-9][0-9]*", text):
        raise ValueError("not a revision number")
    return int(text)


class ButtonAction(StrEnum):
    """What a button does with its Transaction."""

    EDIT = "edit"
    # Asks before anything is deleted.
    DELETE = "delete"
    CONFIRM_DELETE = "yes"
    KEEP = "no"


class TransactionButton(CallbackData, prefix="tx"):
    """The data of every button that does something with a Transaction."""

    action: ButtonAction
    transaction_id: Annotated[
        Id,
        BeforeValidator(lambda value: read_short_id(value) if isinstance(value, str) else value),
        PlainSerializer(write_short_id),
    ]
    # The one that the message with the button shows.
    revision: Annotated[
        int,
        BeforeValidator(lambda value: read_revision(value) if isinstance(value, str) else value),
    ]


def button_row(transaction: Transaction, *labels: tuple[str, ButtonAction]) -> InlineKeyboardMarkup:
    """Build buttons next to each other for the revision of the Transaction that a message shows."""
    row = [
        InlineKeyboardButton(
            text=label,
            callback_data=TransactionButton(
                action=action,
                transaction_id=transaction.root.id,
                revision=transaction.root.revision.root,
            ).pack(),
        )
        for label, action in labels
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def receipt_buttons(transaction: Transaction) -> InlineKeyboardMarkup:
    """Build the buttons under the receipt of a Transaction."""
    delete = ("Delete", ButtonAction.DELETE)
    if editable_kind_of(transaction):
        return button_row(transaction, ("Edit", ButtonAction.EDIT), delete)
    return button_row(transaction, delete)
