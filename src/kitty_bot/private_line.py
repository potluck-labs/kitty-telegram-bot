"""Writes the private message to someone who recorded a Transaction in a group chat.

The receipt in the chat never shows an Account, so this line says which one the sender used.
"""

from kitty_bot.channel_api.models import (
    Directory,
    LoanTransaction,
    MemberRef,
    SettlementTransaction,
    Transaction,
)
from kitty_bot.receipts import ADD_ACCOUNTS
from kitty_bot.resolver import default_account, own_member


def write_private_line(transaction: Transaction, directory: Directory) -> str | None:
    """Name the sender's own Account, or give `None` if the sender is on no side of the money.

    `directory` is the sender's, because a Transaction doesn't say which Account is the default.
    """
    own_side = transaction.root.my_account
    account = own_side.root if own_side else None
    if account is None:
        return None
    verb = "Received into" if _came_in(transaction, directory) else "Paid from"
    if account.is_untracked:
        return f"{verb} Untracked money. {ADD_ACCOUNTS}"
    default = default_account(directory)
    mark = " (default)" if default and default.id == account.id else ""
    return f"{verb} your {account.name}{mark}"


def _came_in(transaction: Transaction, directory: Directory) -> bool:
    """Say if the sender received the money. The Transaction doesn't say who the sender is."""
    match transaction.root:
        case LoanTransaction(borrower=receiver) | SettlementTransaction(payee=receiver):
            return _is_sender(receiver, directory)
        case _:
            return False


def _is_sender(member: MemberRef, directory: Directory) -> bool:
    return any(own_member(group).id == member.id for group in directory.groups)
