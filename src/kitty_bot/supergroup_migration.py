"""A group chat that becomes a supergroup gets a new chat id, and its link moves to that id.

Telegram reports it with a message in each of the two chats. The sender can be anyone, or an
anonymous admin, so these messages skip `ALLOWED_USERS`. If the bot dropped one, the next `/start`
in the new chat could make a second Group. The bot sends the backend only the two chat ids, and it
writes nothing in the chat.

A Notification that still goes to the old chat learns of the new one too (see notification_loop.py).
`MigratedChats` remembers those chats, and moves their links.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from aiogram import Router
from aiogram.types import Message, Update

from kitty_bot.backend import (
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)

logger = logging.getLogger(__name__)

# About one lease, so a short outage of the backend changes no order.
_LONGEST_HOLD_UP_SECONDS = 300.0


@dataclass(frozen=True)
class _Move:
    """A move of a link that isn't done yet. Each try sends the same key."""

    idempotency_key: str
    # Before the first try.
    started_at: float


class MigratedChats:
    """The chats whose new id a failed send told, and the moves of their links."""

    def __init__(
        self,
        backend: BackendClient,
        *,
        clock: Callable[[], float],
        new_uuid: Callable[[], UUID],
    ) -> None:
        self._backend = backend
        self._clock = clock
        self._new_uuid = new_uuid
        # By the old id. Telegram never uses an old id again.
        self._new_ids: dict[str, str] = {}
        self._moves: dict[str, _Move] = {}

    def __contains__(self, chat_id: str) -> bool:
        return chat_id in self._new_ids

    def add(self, old_chat_id: str, new_chat_id: str) -> None:
        """Remember that a chat has a new id."""
        self._new_ids[old_chat_id] = new_chat_id

    def holds_up(self, chat_id: str, new_chat_id: str) -> bool:
        """Say if what names one chat must go out before anything newer that names the other.

        That is so if the second id is the new one of the first, until a move has failed for too
        long. The backend may never make it, such as when the new chat has a link of its own.
        """
        if self._new_ids.get(chat_id) != new_chat_id:
            return False
        move = self._moves.get(chat_id)
        return move is None or self._clock() < move.started_at + _LONGEST_HOLD_UP_SECONDS

    async def move_link(self, old_chat_id: str) -> str:
        """Move the link of a chat, and give the new id. After an error, call it again."""
        new_chat_id = self._new_ids[old_chat_id]
        if old_chat_id not in self._moves:
            self._moves[old_chat_id] = _Move(str(self._new_uuid()), self._clock())
        key = self._moves[old_chat_id].idempotency_key
        await move_link(self._backend, old_chat_id, new_chat_id, idempotency_key=key)
        del self._moves[old_chat_id]
        return new_chat_id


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
