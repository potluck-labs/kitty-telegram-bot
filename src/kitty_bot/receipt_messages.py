"""Changes a message in a chat, such as a receipt, and sends a new one if that fails.

After a group chat became a supergroup, Telegram finds an old message only by the old chat id, and
takes a new message only for the new id. So a message keeps the chat id that it came with.

Telegram asks the bot to wait when it sends too much, mostly in a group chat. The bot then waits and
tries again, but only so often and so long. Each update has its own task, so nothing else waits.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramMigrateToChat, TelegramRetryAfter
from aiogram.types import (
    ForceReply,
    InaccessibleMessage,
    InlineKeyboardMarkup,
    MaybeInaccessibleMessageUnion,
    MessageEntity,
)
from aiogram.utils.formatting import sizeof

from kitty_bot.channel_api.models import Transaction
from kitty_bot.receipts import write_receipt
from kitty_bot.transaction_buttons import receipt_buttons, untracked_money_buttons
from kitty_bot.transactions import is_on_untracked_money
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

logger = logging.getLogger(__name__)

HAS_CHANGED = "This Transaction has changed. This is how it is now:"

# Telegram has no code for this, only the text.
_NOT_MODIFIED = "message is not modified"

# Telegram counts the messages of a minute in a group chat, so a wait is rarely longer than that.
_LONGEST_WAIT_SECONDS = 60
_MOST_TRIES = 3


@dataclass(frozen=True, repr=False)
class Topic:
    """A topic of a chat. Its thread id means nothing in any other chat.

    The chat id is personal data, so `repr` shows none of it.
    """

    chat_id: int
    thread_id: int


def topic_of(message: MaybeInaccessibleMessageUnion) -> Topic | None:
    """Give the topic that a message is in, or `None` if it is in none.

    A reply in a chat without topics can have a thread id too, but Telegram takes no new message for
    that one.
    """
    if (
        isinstance(message, InaccessibleMessage)
        or not message.is_topic_message
        or message.message_thread_id is None
    ):
        return None
    return Topic(message.chat.id, message.message_thread_id)


@dataclass(frozen=True, repr=False)
class ReceiptMessage:
    """A message of the bot that shows a Transaction, and what it can turn into.

    Its chat id is personal data, so `repr` shows none of it.
    """

    bot: Bot
    chat_id: int
    message_id: int
    # Everyone in a group chat reads the message, so it never shows an Account there.
    in_group_chat: bool
    # Where a new message goes. It can be in the supergroup that the chat of this message became.
    topic: Topic | None
    wait: Callable[[float], Awaitable[None]]

    async def show_receipt(self, transaction: Transaction) -> bool:
        """Show the receipt with its buttons, and say if that worked, as `show` does."""
        return await self.show(transaction, self._buttons_of(transaction))

    async def show_deleted(self, transaction: Transaction) -> None:
        """Say that the Transaction is deleted, and what it was."""
        await self.show(transaction, before="Deleted: ")

    async def show_changed(self, transaction: Transaction) -> None:
        """Show the current receipt with fresh buttons, and say that it is a new one."""
        await self.show(transaction, self._buttons_of(transaction), before=f"{HAS_CHANGED}\n\n")

    async def show(
        self,
        transaction: Transaction,
        markup: InlineKeyboardMarkup | None = None,
        *,
        before: str = "",
    ) -> bool:
        """Show the receipt after this text. Without `markup`, the message loses its buttons.

        If Telegram can't change the message any more, this sends a new one. It gives `False` if
        Telegram asks for too long a wait. The message then stays as it was, and a tap on one of its
        buttons shows what the Transaction is by then.
        """
        receipt = write_receipt(
            transaction,
            for_group_chat=self.in_group_chat,
            most_units=MOST_MESSAGE_UNITS - sizeof(before),
        )
        return await self._try_within_limits(partial(self._change, before + receipt, markup))

    async def send_new_message(
        self,
        text: str,
        markup: InlineKeyboardMarkup | ForceReply | None = None,
        entities: list[MessageEntity] | None = None,
    ) -> bool:
        """Send a new message to the chat and the topic. It gives `False` as `show` does."""
        return await self._try_within_limits(partial(self._send, text, markup, entities))

    def _buttons_of(self, transaction: Transaction) -> InlineKeyboardMarkup:
        """Build the buttons of the receipt. Everyone in a group chat would see the Accounts."""
        if not self.in_group_chat and is_on_untracked_money(transaction):
            return untracked_money_buttons(transaction)
        return receipt_buttons(transaction)

    async def _change(self, text: str, markup: InlineKeyboardMarkup | None) -> None:
        try:
            await self.bot.edit_message_text(
                text, chat_id=self.chat_id, message_id=self.message_id, reply_markup=markup
            )
        except (TelegramBadRequest, TelegramMigrateToChat) as error:
            # After a second tap, the message is already what it should be.
            if _NOT_MODIFIED not in error.message:
                await self._send(text, markup)

    async def _send(
        self,
        text: str,
        markup: InlineKeyboardMarkup | ForceReply | None,
        entities: list[MessageEntity] | None = None,
    ) -> None:
        """Send a new message to the chat, or to the supergroup that it became."""

        async def send_to(chat_id: int) -> None:
            topic = self.topic if self.topic and self.topic.chat_id == chat_id else None
            await self.bot.send_message(
                chat_id,
                text,
                message_thread_id=topic.thread_id if topic else None,
                reply_markup=markup,
                entities=entities,
            )

        try:
            await send_to(self.chat_id)
        except TelegramMigrateToChat as error:
            await send_to(error.migrate_to_chat_id)

    async def _try_within_limits(self, attempt: Callable[[], Awaitable[None]]) -> bool:
        """Make the attempt, again after each wait that Telegram asks for. Say if it worked."""
        tries, seconds_left = 1, _LONGEST_WAIT_SECONDS
        while True:
            try:
                await attempt()
            except TelegramRetryAfter as error:
                if tries == _MOST_TRIES or error.retry_after > seconds_left:
                    logger.warning(
                        "Telegram made the bot wait too long to send a message", exc_info=True
                    )
                    return False
                tries += 1
                seconds_left -= error.retry_after
                await self.wait(error.retry_after)
            else:
                return True
