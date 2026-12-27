"""`/start` in a group chat. It makes a Group for the chat, and posts its Join button.

With a Link code, it links the chat to a Group that exists. Telegram sends that command for the
person who taps the button of `/group link` and chooses the chat. The code is a secret. It goes to
the backend, and no log line, exception, or reply holds it.
"""

import logging

from aiogram import Bot, Router
from aiogram.types import Message, User
from pydantic import SecretStr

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
from kitty_bot.joining import is_well_formed
from kitty_bot.privacy_notice import BACKEND_FAILED
from kitty_bot.resolver import own_group

logger = logging.getLogger(__name__)

LINK_FAILED = "Something went wrong on our side. Please tap the button again shortly."
_NEW_BUTTON = "To get a new one, send /group link in our private chat."
LINK_CODE_UNKNOWN = (
    f"This button doesn't work. A newer one replaced it, or the link is wrong. {_NEW_BUTTON}"
)
_REPLIES_TO_LINK_BY_CODE = {
    "link_code_used": f"This button has already been used. {_NEW_BUTTON}",
    "link_code_expired": f"This button worked for 1 hour, and that time is over. {_NEW_BUTTON}",
    "link_code_unknown": LINK_CODE_UNKNOWN,
    "not_permitted": "Only a Member of the Group can link it to a chat.",
    # The refusal doesn't say which Group it is, so the reply doesn't either.
    "group_already_linked": (
        "This Group already has a chat. Send /group unlink in our private chat first."
    ),
}


def is_group_start(message: Message) -> bool:
    """Say if this is `/start` in a group chat, with or without a Link code."""
    return is_in_group_chat(message) and command_name(message) == "start"


def read_link_code(message: Message) -> dict[str, SecretStr]:
    """Read the text after `/start` into the argument `link_code`.

    No text there gives an empty dict, which aiogram takes as "not for this handler".
    """
    link_code = text_after_command(message).strip()
    return {"link_code": SecretStr(link_code)} if link_code else {}


def start_in_group_chat_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    # This one comes first, because `start_in_group_chat` takes every `/start`, and it must not make
    # a Group for a code.
    router.message.register(link_chat, is_group_start, read_link_code)
    router.message.register(start_in_group_chat, is_group_start)
    return router


async def link_chat(
    message: Message, link_code: SecretStr, event_from_user: User, bot: Bot, backend: BackendClient
) -> None:
    """Link the chat to the Group of the Link code, and answer only a refusal.

    The `chat_linked` Notification arrives in this chat, and it is the confirmation.
    """
    if not is_well_formed(link_code):
        await message.reply(LINK_CODE_UNKNOWN)
        return
    actor = actor_of(event_from_user)
    try:
        await backend.link_chat(
            actor,
            link_code=link_code,
            chat_id=str(message.chat.id),
            title=message.chat.title or "",
            idempotency_key=command_key_of(message),
        )
    except BackendError as error:
        await message.reply(await _explain_refused_link(error, message, actor, bot, backend))


async def _explain_refused_link(
    error: BackendError, message: Message, actor: Actor, bot: Bot, backend: BackendClient
) -> str:
    if reply := error.pick_reply(_REPLIES_TO_LINK_BY_CODE):
        return reply
    if error.code == "chat_already_linked":
        try:
            group = await find_linked_group(backend, actor, message.chat.id)
        except BackendError as failed_read:
            error = failed_read
        else:
            if group is not None:
                return (
                    f"This chat already records for {group.name}."
                    f" Send /group@{(await bot.me()).username} unlink here first."
                )
    logger.warning("A link of a chat failed", exc_info=error, extra={"backend_code": error.code})
    return LINK_FAILED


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
    if own_group(await backend.get_directory(actor), group) is None:
        return Reply(NOT_A_MEMBER)
    link = await read_join_link(backend, actor, bot, group.id)
    return Reply(f"To join {group.name}, tap the button.", join_button(link))
