"""How the bot reads a command from the text of a message."""

import re

from aiogram import Bot
from aiogram.enums import ChatType
from aiogram.types import Message

_COMMAND = re.compile(r"/(\w+)(?:@(\w+))?(?!\S)", re.ASCII)


def match_command(text: str) -> re.Match[str] | None:
    """Match the command at the start of a text. Group 1 is its name, and group 2 is the bot's."""
    return _COMMAND.match(text)


def command_name(message: Message) -> str | None:
    """Return `expense` for `/expense 12` and `/expense@some_bot 12`, or None for other text."""
    command = match_command(message.text or "")
    return command[1] if command else None


def is_in_group_chat(message: Message) -> bool:
    """Say if this message is in a group chat of either kind that Telegram has."""
    return message.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}


async def names_another_bot(message: Message, bot: Bot) -> bool:
    """Say if this is a command such as `/expense@other_bot`, which is not for Kitty."""
    command = match_command(message.text or "")
    if command is None or command[2] is None:
        return False
    # The bot learned its usernames at startup, so this calls Telegram only in a test.
    return command[2].lower() not in {name.lower() for name in await bot.usernames()}
