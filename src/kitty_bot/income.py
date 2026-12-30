"""The handler of `/income`, and what the same command means as an edit of an Income."""

from datetime import datetime

from kitty_bot.channel_api.models import Directory, DirectoryAccount, IncomeTransaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import DraftProblem, IncomeDraft, NameProblemKind
from kitty_bot.recording import (
    ReadyRequest,
    problems_in,
    read_moment,
    read_new_moment,
    record,
)
from kitty_bot.request_builder import build_income
from kitty_bot.resolver import closed_account_problem, default_account, find_open_account

NO_ACCOUNT = "Make an Account first with /account new."
NOT_INTO_UNTRACKED = "Income can't go into Untracked money."


async def record_income(call: CommandCall[IncomeDraft]) -> str | Reply:
    """Record money that enters an Account from outside."""
    directory = await call.backend.get_directory(call.actor)
    account = _find_typed_account(call, directory) or default_account(directory)
    if account is None:
        return NO_ACCOUNT
    ready = _read(call, directory, account, read_moment(call, directory))
    if isinstance(ready, str):
        return ready
    return await record(call, ready.directory, ready.request, ready.replies_by_code)


async def read_income_edit(
    call: CommandCall[IncomeDraft], _income: IncomeTransaction, _member_count: int
) -> ReadyRequest | str:
    """Read the command as an edit of an Income, or give the reply that says why not.

    Without `on:` the date stays. Without an Account, the Income keeps the one that it has, also a
    Closed one.
    """
    directory = await call.backend.get_directory(call.actor)
    account = _find_typed_account(call, directory)
    return _read(call, directory, account, read_new_moment(call, directory))


def _find_typed_account(
    call: CommandCall[IncomeDraft], directory: Directory
) -> DirectoryAccount | DraftProblem | None:
    typed = call.draft.account
    return None if typed is None else find_open_account(directory, typed)


def _read(
    call: CommandCall[IncomeDraft],
    directory: Directory,
    account: DirectoryAccount | DraftProblem | None,
    happened_at: datetime | DraftProblem | None,
) -> ReadyRequest | str:
    """Build the request, or give the reply that says why not.

    `account` is the one that the Income goes into, or `None` if it stays where it is.
    """
    if isinstance(account, DraftProblem) and account.kind is NameProblemKind.UNTRACKED_MONEY:
        return NOT_INTO_UNTRACKED
    if isinstance(account, DraftProblem) or isinstance(happened_at, DraftProblem):
        return call.usage_reply(*problems_in(account, happened_at))
    typed = call.draft.account
    # The backend picks the Default Account itself, so the request names only a typed one.
    request = build_income(call.draft, None if typed is None else account, happened_at)
    replies_by_code = {"no_account": NO_ACCOUNT, "account_is_untracked": NOT_INTO_UNTRACKED}
    if account is not None:
        closed = closed_account_problem(account, typed or account.name)
        replies_by_code["account_closed"] = call.usage_reply(closed)
    return ReadyRequest(directory, request, replies_by_code)
