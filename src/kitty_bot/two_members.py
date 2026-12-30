"""What every command does the same way that records money between two Members, such as `/loan`.

One Member gives the money, and the other one receives it. The sender must be one of the two.
`by:` names the one who gives it. `from:` and `into:` name the sender's own Account, and each works
on one side only.
"""

from datetime import datetime
from typing import NamedTuple

from kitty_bot.channel_api.models import (
    Directory,
    DirectoryAccount,
    DirectoryMember,
    GroupRef,
)
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import CommandProblemKind, DraftProblem, TwoMemberDraft, required
from kitty_bot.group_of_command import (
    GroupToRecordIn,
    find_group_to_edit_in,
    find_group_to_record_in,
    reply_to_group_changed,
)
from kitty_bot.recording import (
    problems_in,
    read_moment,
    read_new_moment,
    replies_about_account,
)
from kitty_bot.request_builder import TwoMemberParts
from kitty_bot.resolver import find_member, find_open_account, own_member

_SAME_MEMBER = DraftProblem(kind=CommandProblemKind.SAME_MEMBER, input="")
_SENDER_ON_NO_SIDE = DraftProblem(kind=CommandProblemKind.SENDER_ON_NO_SIDE, input="")


class TwoMembers(NamedTuple):
    """Everything that the command names, and the sender's directory."""

    directory: Directory
    parts: TwoMemberParts


async def find_two_members(call: CommandCall[TwoMemberDraft]) -> TwoMembers | str:
    """Find everything that the command names, or give the reply that says why not."""
    draft = call.draft
    names = [required(draft.receiver)]
    if draft.giver is not None:
        names.append(draft.giver)
    found = await find_group_to_record_in(call, draft.group, names)
    if isinstance(found, str):
        return found
    return _read(call, found, read_moment(call, found.directory))


async def find_two_members_of_edit(
    call: CommandCall[TwoMemberDraft], own: GroupRef
) -> TwoMembers | str:
    """Do the same for an edit of a Transaction of the Group `own`.

    Without `on:` the date stays, and without `from:` and `into:` the sender keeps their Account.
    The sender must still be one of the two Members.
    """
    found = await find_group_to_edit_in(call, own, call.draft.group)
    if isinstance(found, str):
        return found
    return _read(call, found, read_new_moment(call, found.directory))


def replies_to_refused_edit(
    call: CommandCall[TwoMemberDraft], found: TwoMembers, own: GroupRef
) -> dict[str, str]:
    """Give the replies to what the backend can refuse about an edit, for `ReadyRequest`."""
    moved = reply_to_group_changed(call, own, call.draft.group)
    return replies_to_refusals(call, found) | {"group_changed": moved}


def replies_to_refusals(call: CommandCall[TwoMemberDraft], found: TwoMembers) -> dict[str, str]:
    """Give the replies to what the backend can refuse about the two Members, for `record`."""
    draft, parts = call.draft, found.parts
    typed = draft.from_account or draft.into_account
    return {
        # The bot checks these two itself, so the backend refuses one only if the two disagree.
        "same_member": call.usage_reply(_SAME_MEMBER),
        "not_permitted": call.usage_reply(_SENDER_ON_NO_SIDE),
        # Someone left the Group after the bot read the directory.
        "member_not_in_group": (
            f"Someone in this command is no longer a Member of {parts.group.name}."
            " Send the command again."
        ),
    } | replies_about_account(call, found.directory, parts.account, typed)


def _read(
    call: CommandCall[TwoMemberDraft],
    found: GroupToRecordIn,
    happened_at: datetime | DraftProblem | None,
) -> TwoMembers | str:
    parts = _look_up(call.draft, found, happened_at)
    if isinstance(parts, list):
        return call.usage_reply(*parts)
    return TwoMembers(found.directory, parts)


def _look_up(
    draft: TwoMemberDraft, found: GroupToRecordIn, happened_at: datetime | DraftProblem | None
) -> TwoMemberParts | list[DraftProblem]:
    """Find the two Members and the sender's Account, or give every problem."""
    directory, group = found
    from_account = _find_account(directory, draft.from_account)
    into_account = _find_account(directory, draft.into_account)
    if isinstance(group, DraftProblem):
        return problems_in(group, from_account, into_account, happened_at)
    receiver = find_member(group, required(draft.receiver))
    giver = own_member(group) if draft.giver is None else find_member(group, draft.giver)
    if wrong_sides := _check_sides(giver, receiver):
        # The two Members say which Account the command can name, so a problem with that can wait.
        return problems_in(wrong_sides, happened_at)
    # These also replace a problem of the Account, because another name wouldn't help.
    if draft.from_account is not None and _is_someone_else(giver):
        from_account = DraftProblem(kind=CommandProblemKind.NOT_THE_GIVER, input=draft.from_account)
    if draft.into_account is not None and _is_someone_else(receiver):
        into_account = DraftProblem(
            kind=CommandProblemKind.NOT_THE_RECEIVER, input=draft.into_account
        )
    if (
        isinstance(receiver, DraftProblem)
        or isinstance(giver, DraftProblem)
        or isinstance(from_account, DraftProblem)
        or isinstance(into_account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        return problems_in(receiver, giver, from_account, into_account, happened_at)
    return TwoMemberParts(group, giver, receiver, from_account or into_account, happened_at)


def _find_account(
    directory: Directory, typed: str | None
) -> DirectoryAccount | DraftProblem | None:
    return None if typed is None else find_open_account(directory, typed)


def _check_sides(
    giver: DirectoryMember | DraftProblem, receiver: DirectoryMember | DraftProblem
) -> DraftProblem | None:
    """Give the problem of one Member on both sides, or of a sender on neither."""
    if isinstance(giver, DraftProblem) or isinstance(receiver, DraftProblem):
        return None
    if giver.id == receiver.id:
        return _SAME_MEMBER
    return None if giver.is_me or receiver.is_me else _SENDER_ON_NO_SIDE


def _is_someone_else(member: DirectoryMember | DraftProblem) -> bool:
    return isinstance(member, DirectoryMember) and not member.is_me
