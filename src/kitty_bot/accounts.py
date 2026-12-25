"""The actions of `/account`."""

from collections.abc import Iterable

from kitty_bot.amounts import format_cents
from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import Account, DirectoryAccount
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import AccountDraft, DraftProblem, NameProblemKind
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.resolver import UNTRACKED_KEY, find_account, find_open_account
from kitty_bot.usage import usage_reply

NO_ACCOUNTS = "You have no Accounts yet. Add one with /account new <name> [opening balance]."
NAME_RESERVED = "The name untracked is reserved for Untracked money. Choose another name."
NAME_INVALID = "An Account name needs a letter or digit, and at most 64 characters."
UNTRACKED_RESTRICTED = "Untracked money can't be renamed and has no opening balance."
LIMIT_REACHED = "You can have at most 20 Accounts, so this one wasn't added."


async def show_accounts(call: CommandCall[AccountDraft]) -> str:
    """List the sender's Accounts with their balances. One line names the Closed ones at zero."""
    listed = await call.backend.list_accounts(call.actor)
    accounts = [account for account in listed if not account.is_untracked]
    untracked = [account for account in listed if account.is_untracked]
    still_open = [account for account in accounts if account.closed_at is None]
    closed = [account for account in accounts if account.closed_at is not None]
    closed_at_zero = [account.name for account in closed if not account.balance.root]

    lines = [] if accounts else [NO_ACCOUNTS]
    lines += [_line(account) for account in still_open]
    lines += [_line(account) for account in closed + untracked if account.balance.root]
    if closed_at_zero:
        lines.append(f"Closed: {', '.join(closed_at_zero)}")
    return "\n".join(lines)


async def add_account(call: CommandCall[AccountDraft]) -> str:
    """Add an Account. The first one becomes the Default Account."""
    # The parser gives a problem when the name is missing.
    name = call.draft.new_name or ""
    directory = await call.backend.get_directory(call.actor)
    if problem := _name_problem(name, directory.accounts):
        return problem
    try:
        created = await call.backend.create_account(
            call.actor,
            name=name,
            opening_balance=call.draft.opening_balance or 0,
            idempotency_key=call.idempotency_key,
        )
    except BackendError as error:
        if error.code == "limit_reached":
            return LIMIT_REACHED
        if refusal := _name_refusal(name, error):
            return refusal
        raise
    default = " It's your Default Account." if created.is_default else ""
    return f"{created.name} opens at {format_cents(created.balance.root)}.{default}"


async def rename_account(call: CommandCall[AccountDraft]) -> str:
    """Give an open or Closed Account a new name."""
    # The parser gives a problem when either name is missing.
    new_name = call.draft.new_name or ""
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(find_account(directory, call.draft.account or ""), call.draft)
    if isinstance(account, str):
        return account
    # The Account can keep its own match key, so that `visa` can become `VISA`.
    others = [other for other in directory.accounts if other.id != account.id]
    if problem := _name_problem(new_name, others):
        return problem
    try:
        updated = await call.backend.update_account(
            call.actor, account.id, name=new_name, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_RESTRICTED
        if refusal := _name_refusal(new_name, error):
            return refusal
        raise
    return f"{account.name} is now {updated.name}."


async def change_opening_balance(call: CommandCall[AccountDraft]) -> str:
    """Change the amount that an open Account opens with. The time stays the same."""
    # The parser gives a problem when the amount is missing.
    cents = call.draft.opening_balance or 0
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(find_open_account(directory, call.draft.account or ""), call.draft)
    if isinstance(account, str):
        return account
    try:
        updated = await call.backend.update_account(
            call.actor, account.id, opening_balance=cents, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_RESTRICTED
        raise
    return f"{updated.name} now opens at {format_cents(cents)}."


def _account_or_reply(
    found: DirectoryAccount | DraftProblem, draft: AccountDraft
) -> DirectoryAccount | str:
    """Give the Account to change, or the reply that says why the command can't change it."""
    if not isinstance(found, DraftProblem):
        return found
    if found.kind is NameProblemKind.UNTRACKED_MONEY:
        return UNTRACKED_RESTRICTED
    return usage_reply(draft, found)


def _name_problem(name: str, accounts: Iterable[DirectoryAccount]) -> str | None:
    """Say why a new name can't be used, if it is reserved or one of these Accounts has it."""
    key = match_key(name)
    if key == UNTRACKED_KEY:
        return NAME_RESERVED
    for account in accounts:
        if key != match_key(account.name):
            continue
        if account.is_closed:
            return (
                f"You already have an Account named {account.name}, and it is closed."
                f" Open it again with /account reopen {as_one_word(account.name)}."
            )
        return _name_taken(account.name)
    return None


def _name_refusal(name: str, error: BackendError) -> str | None:
    """Say why the backend refused a new name, or give `None` if the name isn't the reason."""
    if error.code == "name_taken":
        return _name_taken(name)
    if "name_reserved" in error.field_codes:
        return NAME_RESERVED
    if "name_invalid" in error.field_codes:
        return NAME_INVALID
    return None


def _name_taken(name: str) -> str:
    return f"You already have an Account named {name}."


def _line(account: Account) -> str:
    mark = " (default)" if account.is_default else " (closed)" if account.closed_at else ""
    return f"{account.name} {format_cents(account.balance.root)}{mark}"
