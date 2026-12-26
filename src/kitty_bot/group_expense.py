"""The answer to `/expense` in a group chat, where nothing can be recorded until milestone 4.

The menu of group chats leaves `/expense` out, because it records nothing there yet.
"""

from aiogram import Router
from aiogram.types import Message

from kitty_bot.commands import command_name, is_in_group_chat
from kitty_bot.expense import SHARED_NOT_YET


def is_expense_in_group(message: Message) -> bool:
    """Say if this is `/expense` in a group chat, whatever comes after it."""
    return is_in_group_chat(message) and command_name(message) == "expense"


def group_expense_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(say_that_shared_expenses_wait, is_expense_in_group)
    return router


async def say_that_shared_expenses_wait(message: Message) -> None:
    """Reply to the command, without a request to the backend."""
    await message.reply(SHARED_NOT_YET)
