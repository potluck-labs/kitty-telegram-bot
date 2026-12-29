"""Reads the fields of a Transaction that the contract wraps in a model that can hold `null`."""

from kitty_bot.channel_api.models import Transaction, TransactionAccount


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
