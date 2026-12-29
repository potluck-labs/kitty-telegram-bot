"""A group chat that becomes a supergroup gets a new chat id, and its link moves to that id.

Telegram reports it with a message in each of the two chats. The sender can be anyone, or an
anonymous admin, so these messages skip `ALLOWED_USERS`. If the bot dropped one, the next `/start`
in the new chat could make a second Group. The bot sends the backend only the two chat ids, and it
writes nothing in the chat.

A Notification that still goes to the old chat learns of the new one too (see notification_loop.py).
"""

import logging

from aiogram import Router
from aiogram.types import Message, Update

from kitty_bot.backend import (
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)

logger = logging.getLogger(__name__)


def is_migration(message: Message) -> bool:
    """Say if Telegram reports here that a group chat became a supergroup."""
    return message.migrate_to_chat_id is not None or message.migrate_from_chat_id is not None


def supergroup_migration_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(follow_migration, is_migration)
    return router


async def follow_migration(message: Message, event_update: Update, backend: BackendClient) -> None:
    """Move the link of the chat, and stay silent about it whatever happens."""
    old_chat_id = message.migrate_from_chat_id or message.chat.id
    new_chat_id = message.migrate_to_chat_id or message.chat.id
    try:
        await move_link(
            backend,
            str(old_chat_id),
            str(new_chat_id),
            idempotency_key=f"tg:upd:{event_update.update_id}",
        )
    # Without the last two here, an error handler would answer them in the chat.
    except (BackendError, NoticeNotAccepted, ActorNotRegistered) as error:
        logger.warning(
            "A move of a chat link failed",
            exc_info=True,
            extra={"backend_code": error.code if isinstance(error, BackendError) else None},
        )


async def move_link(
    backend: BackendClient, old_chat_id: str, new_chat_id: str, *, idempotency_key: str
) -> None:
    """Move the link of a chat to its new id. No link is fine, because Telegram reports twice."""
    try:
        await backend.migrate_chat(
            old_chat_id, new_chat_id=new_chat_id, idempotency_key=idempotency_key
        )
    except BackendError as error:
        if error.code != "chat_not_linked":
            raise
