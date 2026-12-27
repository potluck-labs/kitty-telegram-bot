"""`/start` in a group chat. It makes a Group for the chat, and posts its Join button."""

import logging

from aiogram import Bot, Router
from aiogram.types import Message, User

from kitty_bot.actors import actor_of
from kitty_bot.backend import Actor, BackendClient, BackendError
from kitty_bot.channel_api.models import (
    ChannelId,
    Chat,
    CreateGroupForChat,
    CreateGroupRequest,
    GroupRef,
)
from kitty_bot.command_call import Reply
from kitty_bot.commands import command_key_of, command_name, text_after_command
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.groups import (
    LIMIT_REACHED,
    NOT_A_MEMBER,
    find_linked_group,
    join_button,
    read_join_link,
    read_new_join_link,
)
from kitty_bot.privacy_notice import BACKEND_FAILED

logger = logging.getLogger(__name__)


def is_group_start(message: Message) -> bool:
    """Say if this is `/start` in a group chat, with nothing after it.

    The bot does nothing with a code there yet, and it must not make a Group for one.
    """
    return (
        is_in_group_chat(message)
        and command_name(message) == "start"
        and not text_after_command(message).strip()
    )


def start_in_group_chat_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(start_in_group_chat, is_group_start)
    return router


async def start_in_group_chat(
    message: Message, event_from_user: User, bot: Bot, backend: BackendClient
) -> None:
    """Post the Join button of the chat's Group. Without a link, make a Group for the chat first."""
    actor = actor_of(event_from_user)
    try:
        group = await find_linked_group(backend, actor, message.chat.id)
        if group is None:
            reply = await _make_group_for_chat(message, actor, bot, backend)
        else:
            reply = await _invite_to(group, actor, bot, backend)
    except BackendError as error:
        # A chat has at most one Group, so sending the command again never makes a second one.
        logger.warning(
            "A /start in a group chat failed", exc_info=True, extra={"backend_code": error.code}
        )
        reply = Reply(BACKEND_FAILED)
    await message.reply(reply.text, reply_markup=reply.markup)


async def _make_group_for_chat(
    message: Message, actor: Actor, bot: Bot, backend: BackendClient
) -> Reply:
    chat = Chat(chat_id=ChannelId(str(message.chat.id)), title=message.chat.title or "")
    request = CreateGroupRequest(CreateGroupForChat(chat=chat))
    try:
        created = await backend.create_group(
            actor, request, idempotency_key=command_key_of(message)
        )
    except BackendError as error:
        if error.code == "limit_reached":
            return Reply(LIMIT_REACHED)
        if error.code == "chat_already_linked":
            # Someone else was faster.
            group = await find_linked_group(backend, actor, message.chat.id)
            if group is not None:
                return await _invite_to(group, actor, bot, backend)
        raise
    bot_username = (await bot.me()).username
    rename = (
        f" To give it a better name, send /group@{bot_username} rename <name>."
        if created.name_from_fallback
        else ""
    )
    link = await read_new_join_link(backend, actor, bot, created.id)
    if link is None:
        return Reply(
            f"{created.name} is ready, but its Join button didn't load."
            f" Send /start@{bot_username} again to see it.{rename}"
        )
    return Reply(f"{created.name} is ready. To join it, tap the button.{rename}", join_button(link))


async def _invite_to(group: GroupRef, actor: Actor, bot: Bot, backend: BackendClient) -> Reply:
    """Give the Join button to a Member. Nobody else can read the Invite code."""
    directory = await backend.get_directory(actor)
    if all(own.id != group.id for own in directory.groups):
        return Reply(NOT_A_MEMBER)
    link = await read_join_link(backend, actor, bot, group.id)
    return Reply(f"To join {group.name}, tap the button.", join_button(link))
