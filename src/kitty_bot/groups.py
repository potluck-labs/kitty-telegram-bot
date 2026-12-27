"""The actions of `/group`, and what any command needs to make a Group and invite people to it."""

import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.formatting import sizeof

from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)
from kitty_bot.channel_api.models import (
    CreateGroupByName,
    CreateGroupRequest,
    Group,
    GroupMember,
    GroupRef,
    Id,
)
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import DraftProblem, GroupDraft, required
from kitty_bot.group_chats import private_chat_link
from kitty_bot.resolver import choose_group_to_manage
from kitty_bot.utf16 import MOST_MESSAGE_UNITS, cut

logger = logging.getLogger(__name__)

NAME_RESERVED = "The name Personal is reserved for your Personal Group. Choose another name."
NAME_INVALID = "A Group name needs a letter or digit, and at most 64 characters."
LIMIT_REACHED = "You can be in at most 50 Groups, so this one wasn't made."
NOT_CONFIRMED = (
    "I couldn't confirm that this Group was made. Check /group before you send it again."
)
NOT_A_MEMBER = "You aren't a Member of this Group. Ask a Member for the Join button."

# With 50 Members, longer names than this can make a message too long.
_MOST_NAME_UNITS = 40


async def show_group(call: CommandCall[GroupDraft]) -> str:
    """Show the Members and the linked chat of a Group."""
    directory = await call.backend.get_directory(call.actor)
    chosen = choose_group_to_manage(directory, call.draft.group)
    if isinstance(chosen, DraftProblem):
        return call.usage_reply(chosen)
    return describe_group(await call.backend.get_group(call.actor, chosen.id))


def describe_group(group: Group) -> str:
    """Write a Group as one message. Names are cut only when it would be too long."""
    text = _describe(group, MOST_MESSAGE_UNITS)
    if sizeof(text) <= MOST_MESSAGE_UNITS:
        return text
    return _describe(group, _MOST_NAME_UNITS)


def _describe(group: Group, most_name_units: int) -> str:
    def mark(member: GroupMember) -> str:
        if member.id == group.owner_member_id:
            return " (Group owner)"
        return " (Placeholder Member)" if member.is_placeholder else ""

    members = [f"{cut(member.name, most_name_units)}{mark(member)}" for member in group.members]
    chat = (
        f"Linked chat: {cut(group.chat.title, most_name_units)}"
        if group.chat
        else "This Group has no linked chat."
    )
    return "\n".join([cut(group.name, most_name_units), "", *members, "", chat])


async def read_join_link(backend: BackendClient, actor: Actor, bot: Bot, group_id: Id) -> str:
    """Read the Invite code of a Group, and give the link that opens the private chat with it.

    The link lets anyone in, so it must never reach a log.
    """
    code = await backend.get_invite_code(actor, group_id)
    return await private_chat_link(bot, code.get_secret_value())


async def read_new_join_link(
    backend: BackendClient, actor: Actor, bot: Bot, group_id: Id
) -> str | None:
    """Read the Join link of a Group that was just made, or give `None` if it doesn't load.

    The Group is there either way, so the reply must say so. That is why this also catches the
    refusals that ask for the privacy notice. The next command of the sender gets the notice.
    """
    try:
        return await read_join_link(backend, actor, bot, group_id)
    except (BackendError, ActorNotRegistered, NoticeNotAccepted) as error:
        code = error.code if isinstance(error, BackendError) else None
        logger.warning(
            "The Invite code of a new Group didn't load",
            exc_info=True,
            extra={"backend_code": code},
        )
        return None


def join_button(link: str) -> InlineKeyboardMarkup:
    """Build the Join button of a Group, which a group chat gets instead of the link as text."""
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Join", url=link)]])


async def find_linked_group(backend: BackendClient, actor: Actor, chat_id: int) -> GroupRef | None:
    """Find the Group that a group chat is linked to. The sender may not be a Member of it."""
    try:
        return (await backend.get_chat(actor, str(chat_id))).group
    except BackendError as error:
        if error.code == "chat_not_linked":
            return None
        raise


async def make_group(call: CommandCall[GroupDraft]) -> str:
    """Make a Group with only the sender in it, and give the link that invites others."""
    request = CreateGroupRequest(CreateGroupByName(name=required(call.draft.new_name)))
    try:
        created = await call.backend.create_group(
            call.actor, request, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        # Group names are not unique, so a command that the sender sends again can make a second
        # Group.
        if error.is_unconfirmed:
            logger.warning("A command failed", exc_info=True, extra={"backend_code": error.code})
            return NOT_CONFIRMED
        replies_by_code = {
            "name_reserved": NAME_RESERVED,
            "name_invalid": NAME_INVALID,
            "limit_reached": LIMIT_REACHED,
        }
        if reply := error.pick_reply(replies_by_code):
            return reply
        raise
    link = await read_new_join_link(call.backend, call.actor, call.bot, created.id)
    if link is None:
        return (
            f"{created.name} is ready, but its Join link didn't load. Send /group invite to see it."
        )
    return f"{created.name} is ready. Share this link to invite people: {link}"
