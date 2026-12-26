"""Writes the receipt of a Transaction. It is plain text, so send it without a parse mode."""

from datetime import date

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    ExpenseTransaction,
    IncomeTransaction,
    Transaction,
    TransactionAccount,
    TransferTransaction,
)
from kitty_bot.utf16 import cut

FROM_UNTRACKED = "From Untracked money. Add your Accounts with /account new."

# Telegram refuses a message over 4096 UTF-16 code units, and nothing else limits a Merchant.
_MOST_MERCHANT_UNITS = 200


def write_receipt(transaction: Transaction) -> str:
    """Write what was recorded, from the answer of the backend and not from the command."""
    hints: list[str] = []
    match transaction.root:
        case ExpenseTransaction() as expense:
            lines = _expense(expense)
            if (account := _own_account(expense)) and account.is_untracked:
                hints.append(FROM_UNTRACKED)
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
    return "\n".join([*lines, *hints])


def _expense(expense: ExpenseTransaction) -> list[str]:
    line = f"Expense {format_cents(expense.amount.root)} for {expense.category.name}"
    if expense.merchant:
        line += f" at {cut(expense.merchant, _MOST_MERCHANT_UNITS)}"
    if account := _own_account(expense):
        line += f" from {_account(account)}"
    return [line]


def _own_account(expense: ExpenseTransaction) -> TransactionAccount | None:
    """Give the sender's Account. The sender has none if another Member paid."""
    return expense.my_account.root if expense.my_account else None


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
