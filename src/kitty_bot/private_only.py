"""The answer in a group chat to a command that works only in the private chat."""

from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from kitty_bot.command_call import CommandCall, Reply

REPLY = "This command works only in our private chat. Nothing was recorded."


async def point_to_private_chat(call: CommandCall[Any]) -> Reply:
    """Reply with a button to the private chat. The group sees nothing about the sender's money."""
    username = (await call.bot.me()).username
    button = InlineKeyboardButton(text="Open private chat", url=f"https://t.me/{username}")
    return Reply(REPLY, InlineKeyboardMarkup(inline_keyboard=[[button]]))
