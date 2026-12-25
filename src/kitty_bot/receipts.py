"""Writes the receipt of a Transaction. It is plain text, so send it without a parse mode."""

from datetime import date

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    IncomeTransaction,
    Transaction,
    TransactionAccount,
    TransferTransaction,
)


def write_receipt(transaction: Transaction) -> str:
    """Write what was recorded, from the answer of the backend and not from the command."""
    match transaction.root:
        case IncomeTransaction() as income:
            lines = _income(income)
        case TransferTransaction() as transfer:
            lines = _transfer(transfer)
        case other:
            raise NotImplementedError(f"no receipt for the kind {other.kind}")
    lines.append(_date(transaction.root.happened_on.root.root))
    note = transaction.root.note
    if note is not None and note.root:
        lines.append(f"Note: {note.root}")
    return "\n".join(lines)


def _income(income: IncomeTransaction) -> list[str]:
    return [f"Income {format_cents(income.amount.root)} into {_account(income.account)}"]


def _transfer(transfer: TransferTransaction) -> list[str]:
    sides = f"from {_account(transfer.from_account)} to {_account(transfer.to_account)}"
    return [f"Transfer {format_cents(transfer.amount.root)} {sides}"]


def _account(account: TransactionAccount) -> str:
    return f"{account.name} (closed)" if account.is_closed else account.name


def _date(day: date) -> str:
    """Show a date as `20 Nov 2026`."""
    return f"{day.day} {day:%b %Y}"
