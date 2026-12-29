"""The buttons under a receipt, and the data that they hold.

Telegram allows 64 bytes, so an id takes 22 characters there. The data holds no name and no amount.
It comes back from the app of the person who taps, so what the bot can't have made doesn't read, and
the first handler drops it.
"""

import re
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from pydantic import BeforeValidator, PlainSerializer

from kitty_bot.channel_api.models import DirectoryAccount, Id, Transaction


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


def read_hex_revision(text: str) -> int:
    """Read a revision number in the hexadecimal form of `AccountButton`, or raise a ValueError."""
    if not re.fullmatch(r"[1-9a-f][0-9a-f]*", text):
        raise ValueError("not a revision number")
    return int(text, 16)


type ShortId = Annotated[
    Id,
    BeforeValidator(lambda value: read_short_id(value) if isinstance(value, str) else value),
    PlainSerializer(write_short_id),
]


class ButtonAction(StrEnum):
    """What a button does with its Transaction."""

    EDIT = "edit"
    # Asks before anything is deleted.
    DELETE = "delete"
    CONFIRM_DELETE = "yes"
    KEEP = "no"
    PICK_ACCOUNT = "pick"


class TransactionButton(CallbackData, prefix="tx"):
    """The data of every button that does something with a Transaction, except pick an Account."""

    action: ButtonAction
    transaction_id: ShortId
    # The one that the message with the button shows.
    revision: Annotated[
        int,
        BeforeValidator(lambda value: read_revision(value) if isinstance(value, str) else value),
    ]


class AccountButton(CallbackData, prefix="a"):
    """The data of a button that moves the User's side of a Transaction to one of their Accounts.

    Two ids leave 17 bytes for the prefix and the revision, so the prefix is one letter and the
    revision is hexadecimal. The largest number of a 64-bit column then gives exactly 64 bytes.
    """

    transaction_id: ShortId
    account_id: ShortId
    # The one that the message with the button shows.
    revision: Annotated[
        int,
        BeforeValidator(
            lambda value: read_hex_revision(value) if isinstance(value, str) else value
        ),
        PlainSerializer(lambda revision: f"{revision:x}"),
    ]


def button_row(transaction: Transaction, *labels: tuple[str, ButtonAction]) -> InlineKeyboardMarkup:
    """Build buttons next to each other for the revision of the Transaction that a message shows."""
    return InlineKeyboardMarkup(inline_keyboard=[_row(transaction, *labels)])


def _row(transaction: Transaction, *labels: tuple[str, ButtonAction]) -> list[InlineKeyboardButton]:
    return [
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


_EDIT_AND_DELETE = (("Edit", ButtonAction.EDIT), ("Delete", ButtonAction.DELETE))


def receipt_buttons(transaction: Transaction) -> InlineKeyboardMarkup:
    """Build the buttons under the receipt of a Transaction."""
    return button_row(transaction, *_EDIT_AND_DELETE)


def untracked_money_buttons(transaction: Transaction) -> InlineKeyboardMarkup:
    """Build the buttons of a Transaction whose reader is on Untracked money.

    Pick an Account has its own row, because a phone would cut its label in a row of three.
    """
    rows = [
        _row(transaction, ("Pick an Account", ButtonAction.PICK_ACCOUNT)),
        _row(transaction, *_EDIT_AND_DELETE),
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def account_buttons(
    transaction: Transaction, accounts: Iterable[DirectoryAccount]
) -> InlineKeyboardMarkup:
    """Build one row for each Account that the reader can move their side to."""
    rows = [
        [
            InlineKeyboardButton(
                text=account.name,
                callback_data=AccountButton(
                    transaction_id=transaction.root.id,
                    account_id=account.id,
                    revision=transaction.root.revision.root,
                ).pack(),
            )
        ]
        for account in accounts
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)
