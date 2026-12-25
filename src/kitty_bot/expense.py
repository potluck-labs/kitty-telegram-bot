"""The handler of `/expense`."""

from kitty_bot.channel_api.models import Directory, DirectoryGroup, DirectoryMember
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import (
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    SplitDraft,
    SplitProblemKind,
    required,
)
from kitty_bot.recording import problems_in, read_moment, record
from kitty_bot.request_builder import ExpenseParts, build_expense
from kitty_bot.resolver import (
    choose_group,
    closed_account_problem,
    default_account,
    find_category,
    find_member,
    find_open_account,
    own_member,
    untracked_money_problem,
)
from kitty_bot.usage import usage_reply

# The bot checks these three itself, so the backend refuses one only if the two disagree.
_SPLIT_REPLIES = {
    "split_does_not_add_up": (
        "The Split doesn't add up."
        " Amounts must add up to the amount of the Expense, and percentages to 100."
    ),
    "member_listed_twice": "The Split has a Member more than once.",
    "percent_invalid": (
        "A percentage in the Split doesn't work. Type a whole number from 1 to 100, such as 60%."
    ),
}


async def record_expense(call: CommandCall[ExpenseDraft]) -> str:
    """Record money that a Member spent, for the Members who share it."""
    draft = call.draft
    directory = await call.backend.get_directory(call.actor)
    parts = _look_up(call, directory)
    if isinstance(parts, list):
        return usage_reply(draft, *parts)

    category, group = parts.category.name, parts.group.name
    replies_by_code = _SPLIT_REPLIES | {
        "category_not_in_group": f"{category} is not a Category of {group}. Name another one.",
        # Someone left the Group after the bot read the directory.
        "member_not_in_group": (
            f"Someone in this Expense is no longer a Member of {group}. Send the command again."
        ),
    }
    # Without `from:`, the backend uses the Default Account, and a new User has none.
    if used := parts.account or default_account(directory):
        typed = draft.from_account or used.name
        replies_by_code["account_closed"] = usage_reply(draft, closed_account_problem(used, typed))
        replies_by_code["account_is_untracked"] = usage_reply(
            draft, untracked_money_problem(directory, typed)
        )
    request = build_expense(draft, parts, call.message.chat.id)
    return await record(call, request, replies_by_code)


def _look_up(
    call: CommandCall[ExpenseDraft], directory: Directory
) -> ExpenseParts | list[DraftProblem]:
    """Find everything that the command names, or give every problem."""
    draft = call.draft
    typed = draft.from_account
    group = choose_group(directory, draft.group, _typed_members(draft))
    account = None if typed is None else find_open_account(directory, typed)
    happened_at = read_moment(call, directory)
    if isinstance(group, DraftProblem):
        # Without a Group there are no Categories and no Members to search.
        return problems_in(group, account, happened_at)
    category = find_category(group, required(draft.category))
    payer = own_member(group) if draft.payer is None else _find_payer(group, draft.payer)
    split_members = (
        group.members if draft.split is None else _find_split_members(group, draft.split)
    )
    if (
        isinstance(category, DraftProblem)
        or isinstance(payer, DraftProblem)
        or isinstance(split_members, DraftProblem)
        or isinstance(account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        return problems_in(category, payer, split_members, account, happened_at)
    return ExpenseParts(group, category, payer, split_members, account, happened_at)


def _typed_members(draft: ExpenseDraft) -> list[str]:
    """List each Member that the command names, as typed."""
    payer = [] if draft.payer is None else [draft.payer]
    split_members = [] if draft.split is None else draft.split.members
    return [*payer, *split_members]


def _find_payer(group: DirectoryGroup, name: str) -> DirectoryMember | DraftProblem:
    """Find the Member that `by:` names. Until milestone 4, only the sender can be the Payer."""
    payer = find_member(group, name)
    if isinstance(payer, DraftProblem) or payer.is_me:
        return payer
    return DraftProblem(kind=CommandProblemKind.ANOTHER_MEMBER_PAID, input=name)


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
