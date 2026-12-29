"""What the bot does when someone adds it to a group chat, or removes it from one."""

import logging

from aiogram import Bot, Router
from aiogram.enums import ChatMemberStatus
from aiogram.types import ChatMemberUpdated, Message, Update

from kitty_bot.backend import (
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)
from kitty_bot.group_chats import is_group_chat

logger = logging.getLogger(__name__)


def is_addition(message: Message) -> bool:
    """Say if this message tells the chat that someone added the bot.

    The `my_chat_member` update can't say this, because one also arrives for the new chat when a
    chat becomes a supergroup.
    """
    bot = message.bot
    members = message.new_chat_members or []
    return bot is not None and any(member.id == bot.id for member in members)


def is_removal(change: ChatMemberUpdated) -> bool:
    """Say if someone removed the bot from a group chat.

    A person who blocks the bot in the private chat causes the same kind of update. A chat that
    becomes a supergroup causes one too, but only in the new chat, and it says that the bot is in.
    """
    return is_group_chat(change.chat) and change.new_chat_member.status in {
        ChatMemberStatus.LEFT,
        ChatMemberStatus.KICKED,
    }


def added_and_removed_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(welcome_chat, is_addition)
    router.my_chat_member.register(unlink_chat, is_removal)
    return router


async def welcome_chat(message: Message, bot: Bot) -> None:
    """Say how the chat gets a Group.

    The command names the bot, because a plain one may not reach it (ADR 0008).
    """
    await message.answer(
        f"Hi, I'm Kitty. To make a Group for this chat, send /start@{(await bot.me()).username}"
        " here. To use a Group you have, send /group link in our private chat."
    )


async def unlink_chat(
    change: ChatMemberUpdated, event_update: Update, backend: BackendClient
) -> None:
    """Remove the link of a chat that the bot can no longer use.

    The backend tells each User Member privately. The person who removed the bot can be anyone, so
    nothing about them goes to the backend or into a log.
    """
    try:
        await backend.unlink_chat(
            None, str(change.chat.id), idempotency_key=f"tg:upd:{event_update.update_id}"
        )
    # A Channel call never gets the last two. The error handlers for them write to the sender, and
    # here that can be a stranger.
    except (BackendError, ActorNotRegistered, NoticeNotAccepted) as error:
        code = error.code if isinstance(error, BackendError) else None
        # The chat had no Group.
        if code != "chat_not_linked":
            logger.warning(
                "An unlink after a removal failed", exc_info=True, extra={"backend_code": code}
            )
