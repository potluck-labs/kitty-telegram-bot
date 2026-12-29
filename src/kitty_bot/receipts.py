"""Writes the receipt of a Transaction. It is plain text, so send it without a parse mode."""

from collections.abc import Sequence
from datetime import date

from aiogram.utils.formatting import sizeof

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    BalanceKind,
    ExpenseTransaction,
    IncomeTransaction,
    LoanTransaction,
    SettlementTransaction,
    Transaction,
    TransactionAccount,
    TransferTransaction,
)
from kitty_bot.channel_api.models import Share2 as Share
from kitty_bot.utf16 import MOST_MESSAGE_UNITS, cut

ADD_ACCOUNTS = "Add your Accounts with /account new."
FROM_UNTRACKED = f"From Untracked money. {ADD_ACCOUNTS}"

# Nothing else limits a Merchant, so a long one would leave no room for the rest of the message.
_MOST_MERCHANT_UNITS = 200

# Every Personal Group has this name, and the backend gives it to no other Group. A Transaction
# doesn't say in another way that its Group is personal.
_PERSONAL_GROUP = "Personal"


def write_receipt(
    transaction: Transaction,
    *,
    for_group_chat: bool = False,
    most_units: int = MOST_MESSAGE_UNITS,
) -> str:
    """Write what was recorded, from the answer of the backend and not from the command.

    The form for a private chat names the reader's own Account. Everyone in a group chat reads the
    other form, so it shows no Account. It leaves out the Group too, because the chat has only one.
    The list of Shares is cut to keep the receipt within `most_units`, so a message with more text
    sets less.
    """
    hints: list[str] = []
    shares: Sequence[Share] = ()
    match transaction.root:
        case ExpenseTransaction() as expense:
            account = None if for_group_chat else _own_account(expense)
            lines = [_expense(expense, account)]
            if expense.group.name != _PERSONAL_GROUP:
                if not for_group_chat:
                    lines.append(f"Group: {expense.group.name}")
                lines.append(f"Paid by {expense.payer.name}")
                shares = expense.shares
            if account and account.is_untracked:
                hints.append(FROM_UNTRACKED)
        case (LoanTransaction() | SettlementTransaction()) as between_two:
            account = None if for_group_chat else _own_account(between_two)
            title, *sides = _between_two(between_two)
            lines = [title]
            if not for_group_chat:
                lines.append(f"Group: {between_two.group.name}")
            lines += sides
            if account:
                # It names no direction, because nothing here says which side the reader is on.
                lines.append(f"Your Account: {_account(account)}")
                if account.is_untracked:
                    hints.append(ADD_ACCOUNTS)
        case IncomeTransaction() as income if not for_group_chat:
            lines = _income(income)
        case TransferTransaction() as transfer if not for_group_chat:
            lines = _transfer(transfer)
        case other:
            raise NotImplementedError(f"no receipt for the kind {other.kind}")
    end = [_date(transaction.root.happened_on.root.root)]
    note = transaction.root.note
    if note is not None and note.root:
        end.append(f"Note: {note.root}")
    end += hints
    if shares:
        # The Shares take the room that everything else leaves, with a line break before them.
        room = most_units - sizeof("\n".join([*lines, *end])) - 1
        lines += _shares(shares, room)
    return "\n".join([*lines, *end])


def _expense(expense: ExpenseTransaction, account: TransactionAccount | None) -> str:
    """Write the first line. Without `account`, it doesn't say where the money came from."""
    line = f"Expense {format_cents(expense.amount.root)} for {spent_on(expense)}"
    if account:
        line += f" from {_account(account)}"
    return line


def spent_on(expense: ExpenseTransaction) -> str:
    """Write the Category, and the Merchant if there is one, such as `Eating out at Pizza Hut`."""
    if not expense.merchant:
        return expense.category.name
    return f"{expense.category.name} at {cut(expense.merchant, _MOST_MERCHANT_UNITS)}"


def _shares(shares: Sequence[Share], most_units: int) -> list[str]:
    """List the Shares in at most this many UTF-16 code units, and say how many more there are."""
    for shown in range(len(shares), 0, -1):
        lines = _share_lines(shares[:shown])
        if left_out := len(shares) - shown:
            lines.append(f"and {left_out} more")
        if sizeof("\n".join(lines)) <= most_units:
            return lines
    return [f"and {len(shares)} more"]


def _share_lines(shares: Sequence[Share]) -> list[str]:
    """Write one line for each amount, with every Member who has a Share of it.

    An equal Split takes one line, or two if it leaves a cent over.
    """
    names_by_cents: dict[int, list[str]] = {}
    for share in shares:
        names_by_cents.setdefault(share.amount.root, []).append(share.member.name)
    return [
        f"{format_cents(cents)}{' each' if len(names) > 1 else ''}: {', '.join(names)}"
        for cents, names in names_by_cents.items()
    ]


def _between_two(transaction: LoanTransaction | SettlementTransaction) -> list[str]:
    """Write the line with the amount, and then those about the two Members."""
    amount = format_cents(transaction.amount.root)
    match transaction:
        case LoanTransaction(lender=lender, borrower=borrower):
            return [f"Loan {amount}", f"Lent by {lender.name} to {borrower.name}"]
        case SettlementTransaction(payer=payer, payee=payee, balance=balance):
            return [
                f"Settlement {amount}",
                f"Paid by {payer.name} to {payee.name}",
                f"Against {name_balance(balance)}",
            ]


def name_balance(balance: BalanceKind) -> str:
    """Name what a Settlement reduces, for a sentence."""
    return "the Loan balance" if balance is BalanceKind.loan else "the Shared balance"


def _own_account(
    transaction: ExpenseTransaction | LoanTransaction | SettlementTransaction,
) -> TransactionAccount | None:
    """Give the reader's Account. They have none if only other Members paid or received money."""
    return transaction.my_account.root if transaction.my_account else None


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
