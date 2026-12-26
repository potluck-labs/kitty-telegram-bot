"""The commands that work only in the private chat, and the answer to them in a group chat."""

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from kitty_bot.commands import command_name

PRIVATE_ONLY = frozenset({"transfer", "income", "account", "timezone"})
REPLY = "This command works only in our private chat. Nothing was recorded."


def is_private_only_in_group(message: Message) -> bool:
    """Say if this is a command in a group chat that works only in the private chat."""
    in_group = message.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}
    return in_group and command_name(message) in PRIVATE_ONLY


def private_only_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(point_to_private_chat, is_private_only_in_group)
    return router


async def point_to_private_chat(message: Message, bot: Bot) -> None:
    """Reply with a button to the private chat. The group sees nothing about the sender's money."""
    username = (await bot.me()).username
    button = InlineKeyboardButton(text="Open private chat", url=f"https://t.me/{username}")
    await message.reply(REPLY, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))
