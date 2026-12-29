"""Edited messages. Editing a command that was already sent changes nothing in Kitty."""

from collections.abc import Iterable

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.types import Message

from kitty_bot.command_list import Command, read_command
from kitty_bot.commands import command_name
from kitty_bot.editable_kinds import RECORDING_COMMANDS
from kitty_bot.start_in_group_chat import is_group_start

EDIT_CHANGES_NOTHING = "Editing a sent command changes nothing. Send it again as a new message."
# A command with a problem has no receipt, and the bot doesn't know if this one had any.
TAP_EDIT_INSTEAD = (
    "Editing a sent command changes nothing. To change what it recorded, tap Edit under the"
    " receipt. If it recorded nothing, send it again as a new message."
)


def is_edit_to_answer(edited: Message, commands: Iterable[Command]) -> bool:
    """Say if this is a command, and in a group chat, one that the bot answers there."""
    if edited.chat.type == ChatType.PRIVATE:
        return command_name(edited) is not None
    # The bot does nothing with any other command in a group chat, so it is silent about edits too.
    return is_group_start(edited) or bool(read_command(edited, commands))


def edited_commands_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    # Polling asks Telegram only for the kinds of update that have a handler.
    router.edited_message.register(say_that_an_edit_changes_nothing, is_edit_to_answer)
    return router


async def say_that_an_edit_changes_nothing(edited: Message) -> None:
    """Reply to the edited command, without a request to the backend."""
    records = command_name(edited) in RECORDING_COMMANDS
    await edited.reply(TAP_EDIT_INSTEAD if records else EDIT_CHANGES_NOTHING)
