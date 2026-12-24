"""Edited messages. Editing a command that was already sent changes nothing in Kitty."""

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.types import Message

from kitty_bot.commands import command_name
from kitty_bot.private_only import PRIVATE_ONLY

EDIT_CHANGES_NOTHING = "Editing a sent command changes nothing. Send it again as a new message."


def is_edit_to_answer(edited: Message) -> bool:
    """Say if this is a command, and in a group chat, one that the bot answers there."""
    name = command_name(edited)
    if edited.chat.type == ChatType.PRIVATE:
        return name is not None
    # The bot does nothing with any other command in a group chat, so it is silent about edits too.
    return name in PRIVATE_ONLY


def edited_commands_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    # Polling asks Telegram only for the kinds of update that have a handler.
    router.edited_message.register(say_that_an_edit_changes_nothing, is_edit_to_answer)
    return router


async def say_that_an_edit_changes_nothing(edited: Message) -> None:
    """Reply to the edited command, without a request to the backend."""
    await edited.reply(EDIT_CHANGES_NOTHING)
