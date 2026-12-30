"""What every tap on a button of a Transaction does first, and what it says when it can't go on.

Each tap reads the Transaction for the person who tapped. The Group comes from the Transaction
and never from the chat, so an old receipt works after the chat moves or is unlinked.

Someone who can't go on gets a popup that nobody else sees. The bot then posts nothing and changes
no message. This holds for the sign-up and the privacy notice too, so a tap never reaches the
error handlers that answer a command (see sign_up.py, privacy_notice.py, and group_chats.py).
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from aiogram import Bot
from aiogram.types import CallbackQuery

from kitty_bot.actors import actor_of
from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)
from kitty_bot.channel_api.models import IncomeTransaction, Transaction, TransferTransaction
from kitty_bot.group_chats import is_group_chat
from kitty_bot.receipt_messages import ReceiptMessage, topic_of
from kitty_bot.taps import answer_tap, idempotency_key_of
from kitty_bot.transaction_buttons import AccountButton, TransactionButton
from kitty_bot.transactions import is_deleted

logger = logging.getLogger(__name__)

# Telegram takes at most 200 characters for each popup.
NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)
# The refusal doesn't say which of the two it is.
NOT_FOUND = "This Transaction doesn't exist, or you can't see it."
SIGN_UP_FIRST = (
    "You need to sign up first. Open our private chat and send /start. Then tap the button again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, tap the button again."
)
TAP_FAILED = "Something went wrong on our side. Please tap the button again shortly."
# An edit reply says the same as a popup.
REPLIES_BY_CODE = {"not_permitted": NOT_PERMITTED, "not_found": NOT_FOUND}

# What a tap catches from every call to the backend.
REFUSALS = (BackendError, ActorNotRegistered, NoticeNotAccepted)
type Refusal = BackendError | ActorNotRegistered | NoticeNotAccepted


@dataclass(frozen=True, repr=False)
class Tap:
    """One tap on a button of a Transaction. It holds personal data, so `repr` shows none."""

    query: CallbackQuery
    button: TransactionButton | AccountButton
    message: ReceiptMessage
    backend: BackendClient

    @property
    def actor(self) -> Actor:
        """Name the person who tapped. Someone else can have sent the command."""
        return actor_of(self.query.from_user)

    @property
    def idempotency_key(self) -> str:
        """Make the key that the contract asks for on a button tap."""
        return idempotency_key_of(self.query)

    async def answer(self, popup: str | None = None) -> None:
        """Let the button stop loading, and show a popup if there is one.

        Telegram takes one answer for each tap.
        """
        await answer_tap(self.query, popup)

    async def read_to_change(self, *, even_without_rights: bool = False) -> Transaction | None:
        """Read the Transaction, if this person may change the revision that the message shows.

        Without one, this has answered the tap already, and there is nothing left to do. Someone who
        may not change it gets a popup. With `even_without_rights`, they see a newer revision too.
        """
        try:
            transaction = await self.backend.get_transaction(self.actor, self.button.transaction_id)
        except REFUSALS as refusal:
            await self.refuse(refusal)
            return None
        current = transaction.root
        if self.message.in_group_chat and isinstance(
            current, (IncomeTransaction, TransferTransaction)
        ):
            # No receipt of these kinds is in a group chat, so someone made up the data. Everyone
            # there would read about an Account.
            await self.answer(NOT_FOUND)
            return None
        is_changed = current.revision.root != self.button.revision
        # This comes first, because it is true for everyone who can see the Transaction.
        if is_deleted(transaction):
            await self.answer()
            await self.message.show_deleted(transaction)
        elif not current.can_change.root and not (is_changed and even_without_rights):
            await self.answer(NOT_PERMITTED)
        elif is_changed:
            await self.answer()
            await self.message.show_changed(transaction)
        else:
            return transaction
        return None

    async def refuse(self, refusal: Refusal, popups_by_code: Mapping[str, str] = {}) -> None:
        """Say in a popup why the backend refused, and log a refusal that has no words here.

        `popups_by_code` has what only this button explains. A tap that failed is safe to repeat,
        because the next one reads the Transaction again.
        """
        match refusal:
            case ActorNotRegistered():
                popup = SIGN_UP_FIRST
            case NoticeNotAccepted():
                popup = NEW_NOTICE
            case BackendError() as error:
                known = error.pick_reply({**REPLIES_BY_CODE, **popups_by_code})
                if known is None:
                    logger.warning(
                        "A tap on a button failed",
                        exc_info=error,
                        extra={"backend_code": error.code},
                    )
                popup = known or TAP_FAILED
        await self.answer(popup)


def read_tap(
    query: CallbackQuery,
    callback_data: TransactionButton | AccountButton,
    bot: Bot,
    backend: BackendClient,
    wait: Callable[[float], Awaitable[None]],
) -> dict[str, Tap]:
    """Read a tap into the argument `tap`, after the filter of the button."""
    if query.message is None:
        # Only a message that a bot sent in inline mode has none, and this bot sends no such ones.
        return {}
    chat = query.message.chat
    message = ReceiptMessage(
        bot,
        chat.id,
        query.message.message_id,
        in_group_chat=is_group_chat(chat),
        topic=topic_of(query.message),
        wait=wait,
    )
    return {"tap": Tap(query, callback_data, message, backend)}
