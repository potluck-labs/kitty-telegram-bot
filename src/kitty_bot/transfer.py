"""The handler of `/transfer`, and what the same command means as an edit of a Transfer."""

from datetime import datetime

from kitty_bot.channel_api.models import Directory, DirectoryAccount, TransferTransaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.drafts import DraftProblem, TransferDraft, required
from kitty_bot.match_key import as_one_word
from kitty_bot.recording import (
    ReadyRequest,
    problems_in,
    read_moment,
    read_new_moment,
    record,
)
from kitty_bot.request_builder import build_transfer
from kitty_bot.resolver import find_open_account, untracked_money_problem

SAME_ACCOUNT = "Both names mean the same Account. A Transfer needs two different ones."


async def record_transfer(call: CommandCall[TransferDraft]) -> str | Reply:
    """Record money that moves between two of the sender's Accounts."""
    directory = await call.backend.get_directory(call.actor)
    ready = _read(call, directory, read_moment(call, directory))
    if isinstance(ready, str):
        return ready
    return await record(call, ready.directory, ready.request, ready.replies_by_code)


async def read_transfer_edit(
    call: CommandCall[TransferDraft], _transfer: TransferTransaction, _member_count: int
) -> ReadyRequest | str:
    """Read the command as an edit of a Transfer, or give the reply that says why not.

    Without `on:` the date stays. The command always names both Accounts, so a Closed one is a
    problem, also if the Transfer has it already.
    """
    directory = await call.backend.get_directory(call.actor)
    return _read(call, directory, read_new_moment(call, directory))


def _read(
    call: CommandCall[TransferDraft],
    directory: Directory,
    happened_at: datetime | DraftProblem | None,
) -> ReadyRequest | str:
    """Build the request, or give the reply that says why not."""
    typed = required(call.draft.from_account)
    from_account = find_open_account(directory, typed)
    to_account = find_open_account(directory, required(call.draft.to_account))
    if (
        isinstance(from_account, DraftProblem)
        or isinstance(to_account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        return call.usage_reply(*problems_in(from_account, to_account, happened_at))
    if from_account.id == to_account.id:
        return SAME_ACCOUNT
    request = build_transfer(call.draft, from_account, to_account, happened_at)
    replies_by_code = {
        "same_account": SAME_ACCOUNT,
        "account_is_untracked": call.usage_reply(untracked_money_problem(directory, typed)),
        "account_closed": _one_is_closed(from_account, to_account),
    }
    return ReadyRequest(directory, request, replies_by_code)


def _one_is_closed(from_account: DirectoryAccount, to_account: DirectoryAccount) -> str:
    """Name both Accounts, because `account_closed` doesn't say which of them is closed."""
    return (
        f"{from_account.name} or {to_account.name} is closed. Send /account to see which one."
        f" Open it again with /account reopen {as_one_word(from_account.name)}"
        f" or /account reopen {as_one_word(to_account.name)}."
    )
