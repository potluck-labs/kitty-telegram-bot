"""The actions of `/member`."""

from collections.abc import Iterable

from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import DirectoryGroup, DirectoryMember
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import DraftProblem, MemberDraft, required
from kitty_bot.groups import PLACEHOLDER_MARK, find_group_to_manage, fit_names_in_message
from kitty_bot.match_key import match_key
from kitty_bot.resolver import find_member, is_me
from kitty_bot.utf16 import cut

NAME_RESERVED = "The name me and names that start with @ are reserved. Choose another name."
NAME_INVALID = "A Member name needs a letter or digit, and at most 64 characters."
NO_PLACEHOLDERS = "A Personal Group has no Placeholder Members."

# From the contract, with the Placeholder Members.
_MOST_MEMBERS = 50


async def show_members(call: CommandCall[MemberDraft]) -> str:
    """List the Members of a Group, with Placeholder Members marked."""
    group = await find_group_to_manage(call, call.draft.group)
    if isinstance(group, str):
        return group
    return fit_names_in_message(lambda most_name_units: _list_members(group, most_name_units))


async def add_placeholder_member(call: CommandCall[MemberDraft]) -> str:
    """Add a Placeholder Member. The backend tells nobody, so this also replies in a group chat."""
    name = required(call.draft.new_name)
    group = await find_group_to_manage(call, call.draft.group)
    if isinstance(group, str):
        return group
    if group.is_personal:
        return NO_PLACEHOLDERS
    if reply := _reply_if_unusable(name, group, group.members):
        return reply
    if len(group.members) >= _MOST_MEMBERS:
        return _limit_reached(group)
    try:
        added = await call.backend.add_placeholder_member(
            call.actor, group.id, name=name, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        replies_by_code = _name_replies(name, group) | {
            "limit_reached": _limit_reached(group),
            "personal_group_restricted": NO_PLACEHOLDERS,
        }
        if reply := error.pick_reply(replies_by_code):
            return reply
        raise
    return f"{added.name} is now a Placeholder Member of {group.name}."


async def rename_member(call: CommandCall[MemberDraft]) -> str:
    """Give the sender or a Placeholder Member a new name, which counts only in this Group.

    The backend tells nobody, so this also replies in a group chat.
    """
    new_name = required(call.draft.new_name)
    group = await find_group_to_manage(call, call.draft.group)
    if isinstance(group, str):
        return group
    member = find_member(group, required(call.draft.member))
    if isinstance(member, DraftProblem):
        return call.usage_reply(member)
    not_permitted = f"Only {member.name} can rename {member.name}."
    if not (member.is_me or member.is_placeholder):
        return not_permitted
    # The Member can keep their own match key, so that `Ben` can become `BEN`.
    others = [other for other in group.members if other.id != member.id]
    if reply := _reply_if_unusable(new_name, group, others):
        return reply
    try:
        renamed = await call.backend.rename_member(
            call.actor, group.id, member.id, name=new_name, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        # Someone can claim a Placeholder Member after the bot reads the directory.
        replies_by_code = _name_replies(new_name, group) | {"not_permitted": not_permitted}
        if reply := error.pick_reply(replies_by_code):
            return reply
        raise
    if member.is_me:
        return (
            f"You are now {renamed.name} in {group.name}. Your names in other Groups don't change."
        )
    return f"{member.name} is now {renamed.name} in {group.name}."


def _reply_if_unusable(
    name: str, group: DirectoryGroup, others: Iterable[DirectoryMember]
) -> str | None:
    """Say why a new name can't be used, if it is reserved or one of these Members has it."""
    if is_me(name) or name.startswith("@"):
        return NAME_RESERVED
    key = match_key(name)
    taken = next((other for other in others if match_key(other.name) == key), None)
    return _name_taken(taken.name, group) if taken else None


def _name_replies(name: str, group: DirectoryGroup) -> dict[str, str]:
    """Give the reply to each code that refuses a new name."""
    return {
        "name_taken": _name_taken(name, group),
        "name_reserved": NAME_RESERVED,
        "name_invalid": NAME_INVALID,
    }


def _name_taken(name: str, group: DirectoryGroup) -> str:
    return f"{group.name} already has a Member named {name}."


def _limit_reached(group: DirectoryGroup) -> str:
    return (
        f"{group.name} is full. A Group can have at most {_MOST_MEMBERS} Members,"
        " Placeholder Members included."
    )


def _list_members(group: DirectoryGroup, most_name_units: int) -> str:
    members = [
        f"{cut(member.name, most_name_units)}{PLACEHOLDER_MARK if member.is_placeholder else ''}"
        for member in group.members
    ]
    return "\n".join([cut(group.name, most_name_units), "", *members])
