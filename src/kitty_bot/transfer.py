"""The handler of `/transfer`."""

from kitty_bot.channel_api.models import Directory, DirectoryAccount
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import DraftProblem, NameProblemKind, TransferDraft, required
from kitty_bot.match_key import as_one_word
from kitty_bot.recording import read_moment, record
from kitty_bot.request_builder import build_transfer
from kitty_bot.resolver import find_open_account
from kitty_bot.usage import usage_reply

SAME_ACCOUNT = "Both names mean the same Account. A Transfer needs two different ones."


async def record_transfer(call: CommandCall[TransferDraft]) -> str:
    """Record money that moves between two of the sender's Accounts."""
    typed = required(call.draft.from_account)
    directory = await call.backend.get_directory(call.actor)
    from_account = find_open_account(directory, typed)
    to_account = find_open_account(directory, required(call.draft.to_account))
    happened_at = read_moment(call, directory)
    if (
        isinstance(from_account, DraftProblem)
        or isinstance(to_account, DraftProblem)
        or isinstance(happened_at, DraftProblem)
    ):
        sides_and_moment = (from_account, to_account, happened_at)
        found = [each for each in sides_and_moment if isinstance(each, DraftProblem)]
        return usage_reply(call.draft, *found)
    if from_account.id == to_account.id:
        return SAME_ACCOUNT
    request = build_transfer(call.draft, from_account, to_account, happened_at)
    refusals = {
        "same_account": SAME_ACCOUNT,
        "account_is_untracked": usage_reply(call.draft, _untracked_money(directory, typed)),
        "account_closed": _one_is_closed(from_account, to_account),
    }
    return await record(call, request, refusals)


def _untracked_money(directory: Directory, typed: str) -> DraftProblem:
    """Give the problem that the resolver gives when a command names Untracked money."""
    usable = [each for each in directory.accounts if not each.is_untracked and not each.is_closed]
    return DraftProblem(
        kind=NameProblemKind.UNTRACKED_MONEY,
        input=typed,
        candidates=tuple(account.name for account in usable),
    )


def _one_is_closed(from_account: DirectoryAccount, to_account: DirectoryAccount) -> str:
    """Name both Accounts, because `account_closed` doesn't say which of them is closed."""
    return (
        f"{from_account.name} or {to_account.name} is closed. Send /account to see which one."
        f" Open it again with /account reopen {as_one_word(from_account.name)}"
        f" or /account reopen {as_one_word(to_account.name)}."
    )
