"""The handler of `/expense`, and what the same command means as an edit of an Expense."""

from dataclasses import replace
from datetime import datetime

from kitty_bot.channel_api.models import DirectoryGroup, DirectoryMember, ExpenseTransaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import (
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    NameProblemKind,
    SplitDraft,
    SplitProblemKind,
    required,
)
from kitty_bot.group_of_command import (
    GroupToRecordIn,
    find_group_to_edit_in,
    find_group_to_record_in,
)
from kitty_bot.recording import (
    ReadyRequest,
    problems_in,
    read_moment,
    read_new_moment,
    record,
    replies_about_account,
)
from kitty_bot.request_builder import ExpenseParts, build_expense
from kitty_bot.resolver import (
    find_category,
    find_member,
    find_open_account,
    own_member,
)
from kitty_bot.usage import HOW_A_SPLIT_ADDS_UP, HOW_TO_TYPE_A_PERCENTAGE

MEMBERS_CHANGED = (
    "The Members of the Group have changed since you tapped Edit, so your edit wasn't saved."
    " Tap Edit again to get the right command."
)
# The bot checks these three itself, so the backend refuses one only if the two disagree.
_SPLIT_REPLIES = {
    "split_does_not_add_up": f"The Split doesn't add up. {HOW_A_SPLIT_ADDS_UP}",
    "member_listed_twice": "The Split has a Member more than once.",
    "percent_invalid": f"A percentage in the Split doesn't work. {HOW_TO_TYPE_A_PERCENTAGE}",
}


async def record_expense(call: CommandCall[ExpenseDraft]) -> str | Reply:
    """Record money that a Member spent, for the Members who share it."""
    found = await find_group_to_record_in(call, call.draft.group, _typed_names(call.draft))
    if isinstance(found, str):
        return found
    ready = _read(call, found, read_moment(call, found.directory))
    if isinstance(ready, str):
        return ready
    return await record(call, ready.directory, ready.request, ready.replies_by_code)


async def read_expense_edit(
    call: CommandCall[ExpenseDraft], expense: ExpenseTransaction, member_count: int
) -> ReadyRequest | str | Reply:
    """Read the command as an edit of this Expense, or give the reply that says why not.

    Without `on:` the date stays, and without `from:` the Payer keeps their Account. Without
    `split:` every Member shares, so the Group must still have `member_count` Members, as when the
    sender got the command. Someone who joined since would get a Share by accident.
    """
    found = await find_group_to_edit_in(call, expense.group, call.draft.group)
    if isinstance(found, str):
        return found
    group = found.group
    everyone_shares = call.draft.split is None
    if everyone_shares and isinstance(group, DirectoryGroup) and len(group.members) != member_count:
        return Reply(MEMBERS_CHANGED)
    ready = _read(call, found, read_new_moment(call, found.directory))
    if isinstance(ready, str):
        return ready
    # The bot checks this itself, so the backend refuses it only if the two disagree.
    own = expense.group.name
    moved = DraftProblem(
        kind=NameProblemKind.NOT_THE_SAME_GROUP, input=call.draft.group or own, candidates=(own,)
    )
    replies = {**ready.replies_by_code, "group_changed": call.usage_reply(moved)}
    return replace(ready, replies_by_code=replies)


def _read(
    call: CommandCall[ExpenseDraft],
    found: GroupToRecordIn,
    happened_at: datetime | DraftProblem | None,
) -> ReadyRequest | str:
    """Build the request, or give the reply that says why not."""
    draft, directory = call.draft, found.directory
    parts = _look_up(call, found, happened_at)
    if isinstance(parts, list):
        return call.usage_reply(*parts)

    category, group = parts.category.name, parts.group.name
    replies_by_code = _SPLIT_REPLIES | {
        "category_not_in_group": f"{category} is not a Category of {group}. Name another one.",
        # Someone left the Group after the bot read the directory.
        "member_not_in_group": (
            f"Someone in this Expense is no longer a Member of {group}. Send the command again."
        ),
    }
    if draft.from_account is not None:
        # The bot checks this too, so the backend says it only if the two disagree on who paid.
        not_the_payer = _not_the_payer(draft.from_account)
        replies_by_code["sender_has_no_side"] = call.usage_reply(not_the_payer)
    replies_by_code |= replies_about_account(call, directory, parts.account, draft.from_account)
    request = build_expense(draft, parts, call.message.chat.id)
    return ReadyRequest(directory, request, replies_by_code)


def _look_up(
    call: CommandCall[ExpenseDraft],
    found: GroupToRecordIn,
    happened_at: datetime | DraftProblem | None,
) -> ExpenseParts | list[DraftProblem]:
    """Find everything that the command names, or give every problem."""
    draft = call.draft
    directory, group = found
    typed = draft.from_account
    account = None if typed is None else find_open_account(directory, typed)
    if isinstance(group, DraftProblem):
        # Without a Group there are no Categories and no Members to search.
        return problems_in(group, account, happened_at)
    category = find_category(group, required(draft.category))
    payer = own_member(group) if draft.payer is None else find_member(group, draft.payer)
    split_members = (
        group.members if draft.split is None else _find_split_members(group, draft.split)
    )
    if typed is not None and isinstance(payer, DirectoryMember) and not payer.is_me:
        # This also replaces a problem of the Account, because another name wouldn't help.
        account = _not_the_payer(typed)
    if (
        isinstance(category, DraftProblem)
        or isinstance(payer, DraftProblem)
        or isinstance(split_members, DraftProblem)
        or isinstance(account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        return problems_in(category, payer, split_members, account, happened_at)
    return ExpenseParts(group, category, payer, split_members, account, happened_at)


def _not_the_payer(typed: str) -> DraftProblem:
    """Give the problem of a `from:` when another Member paid."""
    return DraftProblem(kind=CommandProblemKind.NOT_THE_PAYER, input=typed)


def _typed_names(draft: ExpenseDraft) -> list[str]:
    """List each Member that the command names, as typed."""
    payer = [] if draft.payer is None else [draft.payer]
    in_split = [] if draft.split is None else draft.split.members
    return [*payer, *in_split]


def _find_split_members(
    group: DirectoryGroup, split: SplitDraft
) -> list[DirectoryMember] | DraftProblem:
    """Find the Members of the Split in the order typed, or give the first problem."""
    found: list[DirectoryMember] = []
    for name in split.members:
        member = find_member(group, name)
        if isinstance(member, DraftProblem):
            return member
        # The parser finds a name typed twice, but `me` and `@ana` can also be one Member.
        if member in found:
            return DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input=name)
        found.append(member)
    return found
