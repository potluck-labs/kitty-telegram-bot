"""What the handler of a command gets."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, Message

from kitty_bot.backend import Actor, BackendClient
from kitty_bot.commands import command_key_of
from kitty_bot.drafts import CommandDraft, DraftProblem
from kitty_bot.usage import CommandUsage


@dataclass(frozen=True)
class Reply:
    """A reply with buttons. A handler whose reply is only text returns a `str`."""

    text: str
    markup: InlineKeyboardMarkup | None = None


@dataclass(frozen=True, repr=False)
class CommandCall[D: CommandDraft]:
    """One command that a person sent.

    Its draft has no problems, except in the `group_fallback` of a command (see command_list.py).

    It holds personal data, so `repr` shows none of it.
    """

    draft: D
    message: Message
    actor: Actor
    # Gives the time now, in UTC.
    clock: Callable[[], datetime]
    backend: BackendClient
    bot: Bot
    # For the kind of chat that the command came from.
    usage: CommandUsage

    @property
    def idempotency_key(self) -> str:
        """Make the key that the contract asks for on a command."""
        return command_key_of(self.message)

    def usage_reply(self, *problems: DraftProblem) -> str:
        """Say what is wrong with the command, and how to type it.

        `problems` are the ones that the handler found.
        """
        return self.usage.reply(self.draft, *problems)
