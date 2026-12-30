"""How someone edits each kind of Transaction with a command.

The command to copy and the reply to it both read this table.
"""

from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from kitty_bot.channel_api.models import Directory, Transaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.expense import read_expense_edit
from kitty_bot.income import read_income_edit
from kitty_bot.loan import read_loan_edit
from kitty_bot.recording import ReadyRequest
from kitty_bot.settle import read_settlement_edit
from kitty_bot.transfer import read_transfer_edit
from kitty_bot.written_commands import (
    WrittenCommand,
    write_expense,
    write_income,
    write_loan,
    write_settlement,
    write_transfer,
)


class EditableKind(NamedTuple):
    """How to edit one kind of Transaction. Its functions take only that kind."""

    # The name of the command that records this kind.
    command: str
    # Writes the Transaction as that command, or gives `None` if no command can say it.
    write: Callable[[Any, Directory], WrittenCommand | None]
    # Turns the command into the request, or gives the reply that says why not. The number is that
    # of the Members when the sender got the command. Only an Expense uses it.
    read: Callable[[CommandCall[Any], Any, int], Awaitable[ReadyRequest | str | Reply]]


_KINDS = {
    "expense": EditableKind("expense", write_expense, read_expense_edit),
    "transfer": EditableKind("transfer", write_transfer, read_transfer_edit),
    "income": EditableKind("income", write_income, read_income_edit),
    "loan": EditableKind("loan", write_loan, read_loan_edit),
    "settlement": EditableKind("settle", write_settlement, read_settlement_edit),
}
# The names of the commands that record a Transaction.
RECORDING_COMMANDS = frozenset(kind.command for kind in _KINDS.values())


def editable_kind_of(transaction: Transaction) -> EditableKind:
    """Say how to edit a Transaction."""
    return _KINDS[transaction.root.kind]
