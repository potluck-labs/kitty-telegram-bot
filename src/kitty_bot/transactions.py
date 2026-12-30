"""Reads the fields of a Transaction that the contract wraps in a model that can hold `null`."""

from kitty_bot.channel_api.models import (
    IncomeTransaction,
    Transaction,
    TransactionAccount,
    TransferTransaction,
)


def is_deleted(transaction: Transaction) -> bool:
    """Say if someone deleted the Transaction."""
    deleted_at = transaction.root.deleted_at
    return deleted_at is not None and deleted_at.root is not None


def own_account(transaction: Transaction) -> TransactionAccount | None:
    """Give the Account of the person whom the backend answered.

    They have none if only other Members paid or received money.
    """
    own_side = transaction.root.my_account
    return own_side.root if own_side else None


def has_group(transaction: Transaction) -> bool:
    """Say if the Transaction is in a Group. A Transfer and an Income are their owner's alone."""
    return not isinstance(transaction.root, (IncomeTransaction, TransferTransaction))


def is_on_untracked_money(transaction: Transaction) -> bool:
    """Say if the person whom the backend answered can move their side to one of their Accounts.

    A Transfer can have Untracked money too, but it names both of its Accounts itself.
    """
    account = own_account(transaction)
    return has_group(transaction) and account is not None and account.is_untracked
