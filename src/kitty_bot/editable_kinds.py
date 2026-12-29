"""The kinds of Transaction that someone can edit with a command, and how.

A ticket that makes another kind editable adds it here, and nowhere else. The Edit button, the
command to copy, and the reply to it all read this table.
"""

from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from kitty_bot.channel_api.models import Directory, Transaction
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.expense import read_expense_edit
from kitty_bot.recording import ReadyRequest
from kitty_bot.written_commands import WrittenCommand, write_expense


class EditableKind(NamedTuple):
    """How to edit one kind of Transaction. Its functions take only that kind."""

    # The name of the command that records this kind.
    command: str
    # Writes the Transaction as that command, or gives `None` if no command can say it.
    write: Callable[[Any, Directory], WrittenCommand | None]
    # Turns the command into the request, or gives the reply that says why not. The number is that
    # of the Members when the sender got the command.
    read: Callable[[CommandCall[Any], Any, int], Awaitable[ReadyRequest | str | Reply]]


_KINDS = {"expense": EditableKind("expense", write_expense, read_expense_edit)}


def editable_kind_of(transaction: Transaction) -> EditableKind | None:
    """Say how to edit a Transaction, or give `None` if its receipt has no Edit button."""
    return _KINDS.get(transaction.root.kind)
