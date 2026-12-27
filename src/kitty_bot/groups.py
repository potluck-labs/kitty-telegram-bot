"""The actions of `/group`, and what any command needs to make a Group and invite people to it."""

import logging
from typing import Any

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.formatting import sizeof
from pydantic import SecretStr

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
    DirectoryGroup,
    Group,
    GroupMember,
    GroupRef,
    Id,
)
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import DraftProblem, GroupDraft, required
from kitty_bot.group_chats import is_in_group_chat, private_chat_link
from kitty_bot.resolver import check_linked_group, choose_group_to_manage, own_group
from kitty_bot.utf16 import MOST_MESSAGE_UNITS, cut

logger = logging.getLogger(__name__)

NAME_RESERVED = "The name Personal is reserved for your Personal Group. Choose another name."
NAME_INVALID = "A Group name needs a letter or digit, and at most 64 characters."
PERSONAL_NOT_RENAMED = "A Personal Group can't be renamed."
LIMIT_REACHED = "You can be in at most 50 Groups, so this one wasn't made."
NOT_CONFIRMED = (
    "I couldn't confirm that this Group was made. Check /group before you send it again."
)
NOT_A_MEMBER = "You aren't a Member of this Group. Ask a Member for the Join button."
NO_ONE_CAN_JOIN = "No one can join a Personal Group."
PERSONAL_GROUP_HAS_NO_CHAT = "A Personal Group can't have a chat."
_BUTTON_WORKS_ONCE = "The button works once, for 1 hour."

# With 50 Members, longer names than this can make a message too long.
_MOST_NAME_UNITS = 40


async def show_group(call: CommandCall[GroupDraft]) -> str:
    """Show the Members and the linked chat of a Group."""
    chosen = await find_group_to_manage(call, call.draft.group)
    if isinstance(chosen, str):
        return chosen
    return describe_group(await call.backend.get_group(call.actor, chosen.id))


async def rename_group(call: CommandCall[GroupDraft]) -> str | None:
    """Give a Group a new name. In its own chat, a rename that worked gets no reply.

    The backend tells that chat with a Notification, which is the confirmation.
    """
    chosen = await find_group_to_manage(call, call.draft.group)
    if isinstance(chosen, str):
        return chosen
    try:
        renamed = await call.backend.rename_group(
            call.actor,
            chosen.id,
            name=required(call.draft.new_name),
            idempotency_key=call.idempotency_key,
        )
    except BackendError as error:
        replies_by_code = {
            "name_reserved": NAME_RESERVED,
            "name_invalid": NAME_INVALID,
            "personal_group_restricted": PERSONAL_NOT_RENAMED,
        }
        if reply := error.pick_reply(replies_by_code):
            return reply
        raise
    # The backend tells nobody about a rename that changed nothing.
    if renamed.name == chosen.name:
        return f"This Group already has the name {renamed.name}."
    if is_in_group_chat(call.message):
        return None
    return f"{chosen.name} is now {renamed.name}."


async def find_group_to_manage(call: CommandCall[Any], name: str | None) -> DirectoryGroup | str:
    """Find the Group that `/group` or `/member` is about, or give the reply that says why not.

    `name` is what `in:` names. A group chat manages only the Group that it is linked to. Everyone
    in the chat reads the reply, so it never names another Group of the sender.
    """
    if is_in_group_chat(call.message):
        linked = await find_linked_group(call.backend, call.actor, call.message.chat.id)
        if linked is None:
            return (
                f"This chat has no Group yet. Send /start@{(await call.bot.me()).username} to make"
                " a new one. To use a Group that you have, send /group link in our private chat."
            )
        directory = await call.backend.get_directory(call.actor)
        group = own_group(directory, linked)
        if group is None:
            return NOT_A_MEMBER
        chosen = check_linked_group(directory, group, name)
    else:
        directory = await call.backend.get_directory(call.actor)
        chosen = choose_group_to_manage(directory, name)
    return call.usage_reply(chosen) if isinstance(chosen, DraftProblem) else chosen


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


async def invite_to_group(call: CommandCall[GroupDraft]) -> str | Reply:
    """Post the Join button of a Group, or show its Join link as text in the private chat."""
    chosen = await find_group_to_manage(call, call.draft.group)
    if isinstance(chosen, str):
        return chosen
    try:
        link = await read_join_link(call.backend, call.actor, call.bot, chosen.id)
    except BackendError as error:
        if reply := error.pick_reply({"personal_group_restricted": NO_ONE_CAN_JOIN}):
            return reply
        raise
    if is_in_group_chat(call.message):
        return Reply(f"To join {chosen.name}, tap the button.", join_button(link))
    return f"Share this link to invite people to {chosen.name}: {link}"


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


async def make_link_button(call: CommandCall[GroupDraft]) -> str | Reply:
    """Give a button that links a Group to the group chat that the sender chooses."""
    group = await find_group_to_manage(call, call.draft.group)
    if isinstance(group, str):
        return group
    try:
        code = await call.backend.create_chat_link_code(
            call.actor, group.id, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        replies_by_code = {
            "personal_group_restricted": PERSONAL_GROUP_HAS_NO_CHAT,
            "group_already_linked": f"{group.name} already has a chat. Send /group unlink first.",
        }
        if reply := error.pick_reply(replies_by_code):
            return reply
        raise
    return Reply(
        f"To record for {group.name} in a group chat, tap the button and choose the chat."
        f" {_BUTTON_WORKS_ONCE}",
        await _link_button(call.bot, code),
    )


async def _link_button(bot: Bot, link_code: SecretStr) -> InlineKeyboardMarkup:
    """Build the button that opens the list of group chats, and sends the Link code to one.

    The code links any chat to the Group, so it must never reach a log.
    """
    link = f"{await private_chat_link(bot)}?startgroup={link_code.get_secret_value()}"
    button = InlineKeyboardButton(text="Add to a group chat", url=link)
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


async def find_linked_group(backend: BackendClient, actor: Actor, chat_id: int) -> GroupRef | None:
    """Find the Group that a group chat is linked to. The sender may not be a Member of it."""
    try:
        return (await backend.get_chat(actor, str(chat_id))).group
    except BackendError as error:
        if error.code == "chat_not_linked":
            return None
        raise


async def make_group(call: CommandCall[GroupDraft]) -> str | Reply:
    """Make a Group with only the sender in it.

    The reply has the link that invites others, and the button that links the Group to a chat.
    """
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
    text = (
        f"{created.name} is ready, but its Join link didn't load. Send /group invite to see it."
        if link is None
        else f"{created.name} is ready. Share this link to invite people: {link}"
    )
    button = await _make_link_button_of_new_group(call, created.id)
    if button is None:
        return f"{text}\n\nTo record in a group chat, send /group link."
    return Reply(
        f"{text}\n\nTo record in a group chat, tap the button and choose the chat."
        f" {_BUTTON_WORKS_ONCE}",
        button,
    )


async def _make_link_button_of_new_group(
    call: CommandCall[GroupDraft], group_id: Id
) -> InlineKeyboardMarkup | None:
    """Make the button for a Group that was just made, or give `None` if that fails.

    The Group is there either way, so this catches the same refusals as `read_new_join_link`.
    """
    try:
        code = await call.backend.create_chat_link_code(
            call.actor,
            group_id,
            # The backend refuses one key for two different requests.
            idempotency_key=f"{call.idempotency_key}:link",
        )
    except (BackendError, ActorNotRegistered, NoticeNotAccepted) as error:
        logger.warning(
            "The Link code of a new Group didn't load",
            exc_info=True,
            extra={"backend_code": error.code if isinstance(error, BackendError) else None},
        )
        return None
    return await _link_button(call.bot, code)
