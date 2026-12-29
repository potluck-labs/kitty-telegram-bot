"""A Channel call for a chat, after an update that anyone can have caused.

The call names no actor, and nobody hears how it ended.
"""

import logging
from collections.abc import Awaitable, Callable

from aiogram.types import Update

from kitty_bot.backend import ActorNotRegistered, BackendError, NoticeNotAccepted

logger = logging.getLogger(__name__)


async def make_channel_call(
    call: Callable[[str], Awaitable[None]], update: Update, *, failure_message: str
) -> None:
    """Make the call with the idempotency key of the update, and only log a failure.

    A chat with no link is no failure. Most chats that the bot leaves have none, and Telegram
    reports each migration twice.
    """
    try:
        await call(f"tg:upd:{update.update_id}")
    # A Channel call never gets the last two. The error handlers for them write to the sender or in
    # the chat, and here the sender can be a stranger.
    except (BackendError, ActorNotRegistered, NoticeNotAccepted) as error:
        code = error.code if isinstance(error, BackendError) else None
        if code != "chat_not_linked":
            logger.warning(failure_message, exc_info=True, extra={"backend_code": code})
