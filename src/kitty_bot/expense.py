"""The handler of `/expense`."""

from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import CommandProblemKind, DraftProblem, ExpenseDraft, required
from kitty_bot.recording import read_moment, record
from kitty_bot.request_builder import build_expense
from kitty_bot.resolver import (
    choose_group,
    closed_account,
    default_account,
    find_category,
    find_open_account,
    own_member,
    untracked_money,
)
from kitty_bot.usage import usage_reply


async def record_expense(call: CommandCall[ExpenseDraft]) -> str:
    """Record money that the sender spent, for the sender alone."""
    draft = call.draft
    typed_options = {"by:": draft.payer, "split:": draft.split}
    unsupported = [
        DraftProblem(kind=CommandProblemKind.UNSUPPORTED_OPTION, input=option)
        for option, value in typed_options.items()
        if value is not None
    ]
    if unsupported:
        return usage_reply(draft, *unsupported)

    typed_account = draft.from_account
    directory = await call.backend.get_directory(call.actor)
    group = choose_group(directory, draft.group)
    # Without a Group there are no Categories to search, so its problem is the only one of the two.
    category = (
        group if isinstance(group, DraftProblem) else find_category(group, required(draft.category))
    )
    account = None if typed_account is None else find_open_account(directory, typed_account)
    happened_at = read_moment(call, directory)
    if (
        isinstance(group, DraftProblem)
        or isinstance(category, DraftProblem)
        or isinstance(account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        found = [
            each for each in (category, account, happened_at) if isinstance(each, DraftProblem)
        ]
        return usage_reply(draft, *found)

    request = build_expense(
        draft,
        group=group,
        category=category,
        payer=own_member(group),
        account=account,
        happened_at=happened_at,
        chat_id=call.message.chat.id,
    )
    not_in_group = f"{category.name} is not a Category of {group.name}. Name another one."
    refusals = {"category_not_in_group": not_in_group}
    # Without `from:`, the backend uses the Default Account, and a new User has none.
    if used := account or default_account(directory):
        typed = typed_account or used.name
        refusals["account_closed"] = usage_reply(draft, closed_account(used, typed))
        refusals["account_is_untracked"] = usage_reply(draft, untracked_money(directory, typed))
    return await record(call, request, refusals)
