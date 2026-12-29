"""The handler of `/income`."""

from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import DraftProblem, IncomeDraft, NameProblemKind
from kitty_bot.recording import problems_in, read_moment, record
from kitty_bot.request_builder import build_income
from kitty_bot.resolver import closed_account_problem, default_account, find_open_account

NO_ACCOUNT = "Make an Account first with /account new."
NOT_INTO_UNTRACKED = "Income can't go into Untracked money."


async def record_income(call: CommandCall[IncomeDraft]) -> str | Reply:
    """Record money that enters an Account from outside."""
    typed = call.draft.account
    directory = await call.backend.get_directory(call.actor)
    account = default_account(directory) if typed is None else find_open_account(directory, typed)
    if account is None:
        return NO_ACCOUNT
    if isinstance(account, DraftProblem) and account.kind is NameProblemKind.UNTRACKED_MONEY:
        return NOT_INTO_UNTRACKED
    happened_at = read_moment(call, directory)
    if isinstance(account, DraftProblem) or isinstance(happened_at, DraftProblem):
        return call.usage_reply(*problems_in(account, happened_at))
    # The backend picks the Default Account itself, so the request names only a typed one.
    request = build_income(call.draft, None if typed is None else account, happened_at)
    replies_by_code = {
        "no_account": NO_ACCOUNT,
        "account_is_untracked": NOT_INTO_UNTRACKED,
        "account_closed": call.usage_reply(closed_account_problem(account, typed or account.name)),
    }
    return await record(call, directory, request, replies_by_code)
