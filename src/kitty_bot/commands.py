"""The commands that work, in one list for every place that names them."""

from aiogram.types import BotCommand

# A ticket that makes a command work in the private chat adds it here. The reply to `/start`
# shows this list, so it must never name a command that doesn't work yet.
PRIVATE_CHAT_COMMANDS: tuple[BotCommand, ...] = ()


def list_commands() -> str:
    """Name each command that works in the private chat, with its description."""
    if not PRIVATE_CHAT_COMMANDS:
        return "No commands work yet."
    lines = [f"/{command.command} - {command.description}" for command in PRIVATE_CHAT_COMMANDS]
    return "\n".join(["These commands work:", "", *lines])
