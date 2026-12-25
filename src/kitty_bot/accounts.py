"""The actions of `/account`."""

from collections.abc import Iterable, Sequence

from kitty_bot.amounts import format_cents, type_cents
from kitty_bot.backend import BackendError
from kitty_bot.channel_api.models import Account, DirectoryAccount, Id
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import AccountDraft, DraftProblem, NameProblemKind, required
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.resolver import (
    UNTRACKED_KEY,
    closed_account_problem,
    find_account,
    find_open_account,
)
from kitty_bot.usage import usage_reply

NO_ACCOUNTS = "You have no Accounts yet. Add one with /account new <name> [opening balance]."
NAME_RESERVED = "The name untracked is reserved for Untracked money. Choose another name."
NAME_INVALID = "An Account name needs a letter or digit, and at most 64 characters."
UNTRACKED_RESTRICTED = "Untracked money can't be renamed and has no opening balance."
UNTRACKED_NOT_CLOSED = "Untracked money can never be closed."
UNTRACKED_NOT_DELETED = "Untracked money can never be deleted."
UNTRACKED_NOT_DEFAULT = "Untracked money can't be the Default Account."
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
    name = required(call.draft.new_name)
    directory = await call.backend.get_directory(call.actor)
    if reply := _reply_if_unusable(name, directory.accounts):
        return reply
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
        if reply := _reply_to_refusal(name, error):
            return reply
        raise
    default = " It's your Default Account." if created.is_default else ""
    return f"{created.name} opens at {format_cents(created.balance.root)}.{default}"


async def rename_account(call: CommandCall[AccountDraft]) -> str:
    """Give an open or Closed Account a new name."""
    typed_account = required(call.draft.account)
    new_name = required(call.draft.new_name)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_account(directory, typed_account), call.draft, untracked=UNTRACKED_RESTRICTED
    )
    if isinstance(account, str):
        return account
    # The Account can keep its own match key, so that `visa` can become `VISA`.
    others = [other for other in directory.accounts if other.id != account.id]
    if reply := _reply_if_unusable(new_name, others):
        return reply
    try:
        updated = await call.backend.update_account(
            call.actor, account.id, name=new_name, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_RESTRICTED
        if reply := _reply_to_refusal(new_name, error):
            return reply
        raise
    return f"{account.name} is now {updated.name}."


async def change_opening_balance(call: CommandCall[AccountDraft]) -> str:
    """Change the amount that an open Account opens with. The time stays the same."""
    typed_account = required(call.draft.account)
    cents = required(call.draft.opening_balance)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_open_account(directory, typed_account), call.draft, untracked=UNTRACKED_RESTRICTED
    )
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


async def close_account(call: CommandCall[AccountDraft]) -> str:
    """Close an Account at zero. An Account that is closed already stays closed."""
    typed_account = required(call.draft.account)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_account(directory, typed_account), call.draft, untracked=UNTRACKED_NOT_CLOSED
    )
    if isinstance(account, str):
        return account
    try:
        closed = await call.backend.close_account(
            call.actor, account.id, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_NOT_CLOSED
        if error.code == "default_account":
            return _choose_another_default(account.name)
        if error.code == "account_not_empty":
            listed = await call.backend.list_accounts(call.actor)
            if reply := _reply_if_not_empty(account.id, listed):
                return reply
        raise
    return f"{closed.name} is closed."


async def reopen_account(call: CommandCall[AccountDraft]) -> str:
    """Open a Closed Account again. An Account that is open already stays open."""
    typed_account = required(call.draft.account)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_account(directory, typed_account), call.draft, untracked=UNTRACKED_NOT_CLOSED
    )
    if isinstance(account, str):
        return account
    reopened = await call.backend.reopen_account(
        call.actor, account.id, idempotency_key=call.idempotency_key
    )
    return f"{reopened.name} is open again."


async def delete_account(call: CommandCall[AccountDraft]) -> str:
    """Delete an open or Closed Account that has no Transactions. Its name is free again."""
    typed_account = required(call.draft.account)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_account(directory, typed_account), call.draft, untracked=UNTRACKED_NOT_DELETED
    )
    if isinstance(account, str):
        return account
    try:
        await call.backend.delete_account(
            call.actor, account.id, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_NOT_DELETED
        if error.code == "default_account":
            return _choose_another_default(account.name)
        if error.code == "account_has_postings":
            return _has_transactions(account)
        raise
    return f"{account.name} is deleted."


async def choose_default_account(call: CommandCall[AccountDraft]) -> str:
    """Make an open Account the Default Account."""
    typed_account = required(call.draft.account)
    directory = await call.backend.get_directory(call.actor)
    account = _account_or_reply(
        find_open_account(directory, typed_account), call.draft, untracked=UNTRACKED_NOT_DEFAULT
    )
    if isinstance(account, str):
        return account
    try:
        chosen = await call.backend.set_default_account(
            call.actor, account.id, idempotency_key=call.idempotency_key
        )
    except BackendError as error:
        if error.code == "untracked_money_restricted":
            return UNTRACKED_NOT_DEFAULT
        if error.code == "account_closed":
            return usage_reply(call.draft, closed_account_problem(account, typed_account))
        raise
    return f"{chosen.name} is now your Default Account."


def _account_or_reply(
    found: DirectoryAccount | DraftProblem, draft: AccountDraft, *, untracked: str
) -> DirectoryAccount | str:
    """Give the Account to change, or the reply that says why the command can't change it.

    `untracked` is the reply when the command names Untracked money.
    """
    if not isinstance(found, DraftProblem):
        return found
    if found.kind is NameProblemKind.UNTRACKED_MONEY:
        return untracked
    return usage_reply(draft, found)


def _reply_if_not_empty(account_id: Id, accounts: Sequence[Account]) -> str | None:
    """Say what brings an Account to zero, or give `None` if it has reached zero since."""
    account = next((account for account in accounts if account.id == account_id), None)
    default = next((account for account in accounts if account.is_default), None)
    if account is None or default is None or not account.balance.root:
        return None
    if account.is_default:
        return _choose_another_default(account.name)
    cents = account.balance.root
    giver, receiver = (account, default) if cents > 0 else (default, account)
    transfer = (
        f"/transfer {type_cents(abs(cents))} {as_one_word(giver.name)} {as_one_word(receiver.name)}"
    )
    return (
        f"{account.name} holds {format_cents(cents)}, and only an Account at zero can be closed."
        f" Send {transfer} first."
    )


def _has_transactions(account: DirectoryAccount) -> str:
    if account.is_closed:
        return f"{account.name} has Transactions, so it can't be deleted. It is already closed."
    return (
        f"{account.name} has Transactions."
        f" Close it instead with /account close {as_one_word(account.name)}."
    )


def _choose_another_default(name: str) -> str:
    return f"{name} is your Default Account. Choose another with /account default <name> first."


def _reply_if_unusable(name: str, accounts: Iterable[DirectoryAccount]) -> str | None:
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


def _reply_to_refusal(name: str, error: BackendError) -> str | None:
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
