"""Changes a message in a chat, such as a receipt, and sends a new one if that fails.

After a group chat became a supergroup, Telegram finds an old message only by the old chat id, and
takes a new message only for the new id. So a message keeps the chat id that it came with.
"""

from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramMigrateToChat
from aiogram.types import ForceReply, InlineKeyboardMarkup, MessageEntity
from aiogram.utils.formatting import sizeof

from kitty_bot.channel_api.models import Transaction
from kitty_bot.receipts import write_receipt
from kitty_bot.transaction_buttons import receipt_buttons
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

HAS_CHANGED = "This Transaction has changed. This is how it is now:"

# Telegram has no code for this, only the text.
_NOT_MODIFIED = "message is not modified"


async def send_to_chat(
    bot: Bot,
    chat_id: int,
    text: str,
    markup: InlineKeyboardMarkup | ForceReply | None = None,
    entities: list[MessageEntity] | None = None,
) -> None:
    """Send a new message to a chat, or to the supergroup that it became."""
    try:
        await bot.send_message(chat_id, text, reply_markup=markup, entities=entities)
    except TelegramMigrateToChat as error:
        new_chat_id = error.migrate_to_chat_id
        await bot.send_message(new_chat_id, text, reply_markup=markup, entities=entities)


async def change_message(
    bot: Bot, chat_id: int, message_id: int, text: str, markup: InlineKeyboardMarkup | None = None
) -> None:
    """Change a message, or send a new one if Telegram can't change it any more.

    Without `markup`, the message loses its buttons.
    """
    try:
        await bot.edit_message_text(
            text, chat_id=chat_id, message_id=message_id, reply_markup=markup
        )
    except (TelegramBadRequest, TelegramMigrateToChat) as error:
        # After a second tap, the message is already what it should be.
        if _NOT_MODIFIED not in error.message:
            await send_to_chat(bot, chat_id, text, markup)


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

    async def show_receipt(self, transaction: Transaction) -> None:
        """Show the receipt with its buttons."""
        await self.show(transaction, receipt_buttons(transaction))

    async def show_deleted(self, transaction: Transaction) -> None:
        """Say that the Transaction is deleted, and what it was."""
        await self.show(transaction, before="Deleted: ")

    async def show_changed(self, transaction: Transaction) -> None:
        """Show the current receipt with fresh buttons, and say that it is a new one."""
        await self.show(transaction, receipt_buttons(transaction), before=f"{HAS_CHANGED}\n\n")

    async def show(
        self,
        transaction: Transaction,
        markup: InlineKeyboardMarkup | None = None,
        *,
        before: str = "",
    ) -> None:
        """Show the receipt after this text. Without `markup`, the message loses its buttons."""
        receipt = write_receipt(
            transaction,
            for_group_chat=self.in_group_chat,
            most_units=MOST_MESSAGE_UNITS - sizeof(before),
        )
        await change_message(self.bot, self.chat_id, self.message_id, before + receipt, markup)
