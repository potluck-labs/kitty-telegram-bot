"""The commands that work, and how the bot reads a command from the text of a message."""

import re

from aiogram import Bot
from aiogram.types import BotCommand, Message

# A ticket that makes a command work in the private chat adds it here. The reply to `/start`
# shows this list, so it must never name a command that doesn't work yet.
PRIVATE_CHAT_COMMANDS: tuple[BotCommand, ...] = ()

_COMMAND = re.compile(r"/(\w+)(?:@(\w+))?(?!\S)", re.ASCII)


def list_commands() -> str:
    """Name each command that works in the private chat, with its description."""
    if not PRIVATE_CHAT_COMMANDS:
        return "No commands work yet."
    lines = [f"/{command.command} - {command.description}" for command in PRIVATE_CHAT_COMMANDS]
    return "\n".join(["These commands work:", "", *lines])


def match_command(text: str) -> re.Match[str] | None:
    """Match the command at the start of a text. Group 1 is its name, and group 2 is the bot's."""
    return _COMMAND.match(text)


def command_name(message: Message) -> str | None:
    """Return `expense` for `/expense 12` and `/expense@some_bot 12`, or None for other text."""
    command = match_command(message.text or "")
    return command[1] if command else None


async def names_another_bot(message: Message, bot: Bot) -> bool:
    """Say if this is a command such as `/expense@other_bot`, which is not for Kitty."""
    command = match_command(message.text or "")
    if command is None or command[2] is None:
        return False
    # The bot learned its usernames at startup, so this calls Telegram only in a test.
    return command[2].lower() not in {name.lower() for name in await bot.usernames()}
