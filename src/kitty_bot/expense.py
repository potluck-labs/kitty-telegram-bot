"""The handler of `/expense`."""

from kitty_bot.channel_api.models import DirectoryGroup, DirectoryMember
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import (
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    SplitDraft,
    SplitProblemKind,
    required,
)
from kitty_bot.recording import read_moment, record
from kitty_bot.request_builder import build_expense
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
    typed_account = draft.from_account
    directory = await call.backend.get_directory(call.actor)
    group = choose_group(directory, draft.group, _named_members(draft))
    account = None if typed_account is None else find_open_account(directory, typed_account)
    happened_at = read_moment(call, directory)
    if isinstance(group, DraftProblem):
        # Without a Group there are no Categories and no Members to search.
        return usage_reply(draft, *_problems(group, account, happened_at))
    category = find_category(group, required(draft.category))
    payer = own_member(group) if draft.payer is None else _find_payer(group, draft.payer)
    sharers = group.members if draft.split is None else _find_sharers(group, draft.split)
    if (
        isinstance(category, DraftProblem)
        or isinstance(payer, DraftProblem)
        or isinstance(sharers, DraftProblem)
        or isinstance(account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        return usage_reply(draft, *_problems(category, payer, sharers, account, happened_at))

    request = build_expense(
        draft,
        group=group,
        category=category,
        payer=payer,
        sharers=sharers,
        account=account,
        happened_at=happened_at,
        chat_id=call.message.chat.id,
    )
    replies_by_code = _SPLIT_REPLIES | {
        "category_not_in_group": (
            f"{category.name} is not a Category of {group.name}. Name another one."
        ),
        # Someone left the Group after the bot read the directory.
        "member_not_in_group": (
            f"Someone in this Expense is no longer a Member of {group.name}."
            " Send the command again."
        ),
    }
    # Without `from:`, the backend uses the Default Account, and a new User has none.
    if used := account or default_account(directory):
        typed = typed_account or used.name
        replies_by_code["account_closed"] = usage_reply(draft, closed_account_problem(used, typed))
        replies_by_code["account_is_untracked"] = usage_reply(
            draft, untracked_money_problem(directory, typed)
        )
    return await record(call, request, replies_by_code)


def _named_members(draft: ExpenseDraft) -> list[str]:
    """List each Member that the command names, as typed."""
    payer = [] if draft.payer is None else [draft.payer]
    sharers = [] if draft.split is None else draft.split.members
    return [*payer, *sharers]


def _find_payer(group: DirectoryGroup, name: str) -> DirectoryMember | DraftProblem:
    """Find the Member that `by:` names. Until milestone 4, only the sender can be the Payer."""
    payer = find_member(group, name)
    if isinstance(payer, DraftProblem) or payer.is_me:
        return payer
    return DraftProblem(kind=CommandProblemKind.ANOTHER_MEMBER_PAID, input=name)


def _find_sharers(group: DirectoryGroup, split: SplitDraft) -> list[DirectoryMember] | DraftProblem:
    """Find the Members of the Split in the order typed, or give the first problem."""
    sharers: list[DirectoryMember] = []
    for name in split.members:
        member = find_member(group, name)
        if isinstance(member, DraftProblem):
            return member
        # The parser finds a name typed twice, but `me` and `@ana` can also be one Member.
        if member in sharers:
            return DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input=name)
        sharers.append(member)
    return sharers


def _problems(*found: object) -> list[DraftProblem]:
    return [each for each in found if isinstance(each, DraftProblem)]
