"""How the bot reads a command from the text of a message."""

import re

from aiogram import Bot
from aiogram.types import Message

from kitty_bot.command_text import CommandText

_COMMAND = re.compile(r"/(\w+)(?:@(\w+))?(?!\S)", re.ASCII)


def _match_command(message: Message) -> re.Match[str] | None:
    """Match the command that a message starts with. Its groups are its name and the bot's name."""
    return _COMMAND.match(message.text or "")


def command_name(message: Message) -> str | None:
    """Return `expense` for `/expense 12` and `/expense@some_bot 12`, or None for other text."""
    command = _match_command(message)
    return command[1] if command else None


def text_after_command(message: Message) -> str:
    """Return ` 12 lidl` for `/expense 12 lidl`, and an empty text if there is no command.

    The white space stays, because a line break after the command word matters to a parser.
    """
    command = _match_command(message)
    return command.string[command.end() :] if command else ""


def command_text_of(message: Message) -> CommandText:
    """Give the same text as `text_after_command`, in which each tap-to-mention is one name."""
    command = _match_command(message)
    if command is None:
        return CommandText("")
    return CommandText.of(command.string, message.entities or (), command.end())


def command_key_of(message: Message) -> str:
    """Make the key that the contract asks for on a command."""
    return f"tg:{message.chat.id}:{message.message_id}"


async def names_another_bot(message: Message, bot: Bot) -> bool:
    """Say if this is a command such as `/expense@other_bot`, which is not for Kitty."""
    command = _match_command(message)
    if command is None or command[2] is None:
        return False
    # The bot learned its usernames at startup, so this calls Telegram only in a test.
    return command[2].lower() not in {name.lower() for name in await bot.usernames()}
