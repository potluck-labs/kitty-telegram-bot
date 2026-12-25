"""What the handler of a private chat command gets."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from aiogram.types import Message

from kitty_bot.backend import Actor, BackendClient
from kitty_bot.drafts import Draft


@dataclass(frozen=True, repr=False)
class CommandCall[D: Draft]:
    """One command that a person sent. Its draft has no problems.

    It holds personal data, so `repr` shows none of it.
    """

    draft: D
    message: Message
    actor: Actor
    # Gives the time now, in UTC.
    clock: Callable[[], datetime]
    backend: BackendClient

    @property
    def idempotency_key(self) -> str:
        """Make the key that the contract asks for on a command."""
        return f"tg:{self.message.chat.id}:{self.message.message_id}"
