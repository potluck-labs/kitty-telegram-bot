"""Finds the Group that a command such as `/group` is about, and the Group of a group chat."""

from typing import Any, NamedTuple

from kitty_bot.backend import Actor, BackendClient, BackendError
from kitty_bot.channel_api.models import Directory, DirectoryGroup, GroupRef
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import DraftProblem
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.resolver import check_linked_group, choose_group_to_manage, own_group

NOT_A_MEMBER = "You aren't a Member of this Group. Ask a Member for the Join button."


class GroupOfChat(NamedTuple):
    """The Group that a group chat is linked to, in the directory of the sender."""

    directory: Directory
    group: DirectoryGroup


async def find_group_to_manage(call: CommandCall[Any], name: str | None) -> DirectoryGroup | str:
    """Find the Group that the command is about, or give the reply that says why not.

    `name` is what `in:` names. A group chat manages only the Group that it is linked to. Everyone
    in the chat reads the reply, so it never names another Group of the sender.
    """
    if is_in_group_chat(call.message):
        found = await find_group_of_chat(call)
        if isinstance(found, str):
            return found
        chosen = check_linked_group(found.directory, found.group, name)
    else:
        directory = await call.backend.get_directory(call.actor)
        chosen = choose_group_to_manage(directory, name)
    return call.usage_reply(chosen) if isinstance(chosen, DraftProblem) else chosen


async def find_group_of_chat(call: CommandCall[Any]) -> GroupOfChat | str:
    """Find the Group that the group chat of a command is linked to, or give the reply without one.

    It doesn't look at `in:`. `check_linked_group` does that.
    """
    linked = await find_linked_group(call.backend, call.actor, call.message.chat.id)
    if linked is None:
        return (
            f"This chat has no Group yet. Send /start@{(await call.bot.me()).username} to make"
            " a new one. To use a Group that you have, send /group link in our private chat."
        )
    directory = await call.backend.get_directory(call.actor)
    group = own_group(directory, linked)
    return NOT_A_MEMBER if group is None else GroupOfChat(directory, group)


async def find_linked_group(backend: BackendClient, actor: Actor, chat_id: int) -> GroupRef | None:
    """Find the Group that a group chat is linked to. The sender may not be a Member of it."""
    try:
        return (await backend.get_chat(actor, str(chat_id))).group
    except BackendError as error:
        if error.code == "chat_not_linked":
            return None
        raise
