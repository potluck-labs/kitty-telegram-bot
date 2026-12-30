"""Writes what an edit changed in a Transaction, with the old and the new value of each part.

It compares what a recipient can read, so a change that no receipt shows is no change here. Nothing
says which Member the recipient is. So every line about a Member has their name.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from aiogram.utils.formatting import sizeof

from kitty_bot.amounts import format_cents
from kitty_bot.channel_api.models import (
    ExpenseTransaction,
    LoanTransaction,
    SettlementTransaction,
    Transaction,
)
from kitty_bot.receipts import name_balance, shorten_merchant, write_date
from kitty_bot.transactions import own_account
from kitty_bot.utf16 import cut_list

_NONE = "none"


def write_changes(previous: Transaction, current: Transaction, *, most_units: int) -> str:
    """Write one line for each change, or nothing if none is visible.

    Only the list of Shares is cut to keep this within `most_units`.
    """
    old_values = _values(previous)
    lines = [
        f"{label}: was {old}, now {new}"
        for label, new in _values(current).items()
        if (old := old_values.get(label, _NONE)) != new
    ]
    if shares := _share_changes(previous, current):
        # They take the room that the other lines leave, with a line break before them.
        room = most_units - sizeof("\n".join(lines)) - 1
        lines.append(cut_list(shares, _share_lines, room))
    return "\n".join(lines)


def _values(transaction: Transaction) -> dict[str, str]:
    """Give each value that a private receipt shows, without the Shares, by its label."""
    note, account = transaction.root.note, own_account(transaction)
    return {
        "Amount": format_cents(transaction.root.amount.root),
        **_values_of_kind(transaction),
        "Date": write_date(transaction.root.happened_on.root.root),
        # The quotes show where someone's own words end.
        "Note": f'"{note.root}"' if note and note.root else _NONE,
        "Your Account": account.name if account else _NONE,
    }


def _values_of_kind(transaction: Transaction) -> dict[str, str]:
    match transaction.root:
        case ExpenseTransaction(category=category, merchant=merchant, payer=payer):
            return {
                "Category": category.name,
                "Merchant": shorten_merchant(merchant) if merchant else _NONE,
                "Paid by": payer.name,
            }
        case LoanTransaction(lender=lender, borrower=borrower):
            return {"Lent by": lender.name, "Lent to": borrower.name}
        case SettlementTransaction(payer=payer, payee=payee, balance=balance):
            return {
                "Paid by": payer.name,
                "Paid to": payee.name,
                "Against": name_balance(balance),
            }
        case _:
            return {}  # An Income or a Transfer. Only its owner may edit one.


@dataclass(frozen=True, repr=False)
class _ShareChange:
    """The Share of one Member in cents, or `None` where they have none."""

    name: str
    old: int | None
    new: int | None


def _share_changes(previous: Transaction, current: Transaction) -> list[_ShareChange]:
    """Find each Share that changed.

    Those who have no Share any more come first, because the receipt doesn't name them.
    """
    if not isinstance(previous.root, ExpenseTransaction) or not isinstance(
        current.root, ExpenseTransaction
    ):
        return []
    old = {share.member.id.root: share for share in previous.root.shares}
    new = {share.member.id.root: share for share in current.root.shares}
    taken_out = [
        _ShareChange(share.member.name, share.amount.root, None)
        for id_, share in old.items()
        if id_ not in new
    ]
    added = [
        _ShareChange(share.member.name, None, share.amount.root)
        for id_, share in new.items()
        if id_ not in old
    ]
    changed = [
        _ShareChange(share.member.name, old[id_].amount.root, share.amount.root)
        for id_, share in new.items()
        if id_ in old and old[id_].amount != share.amount
    ]
    return [*taken_out, *added, *changed]


def _share_lines(changes: Sequence[_ShareChange]) -> list[str]:
    """Write one line for each pair of amounts, with every Member whose Share changed that way."""
    names_by_change: dict[tuple[int | None, int | None], list[str]] = {}
    for change in changes:
        names_by_change.setdefault((change.old, change.new), []).append(change.name)
    return [
        f"Share of {', '.join(names)}: was {_share(old, len(names))}, now {_share(new, len(names))}"
        for (old, new), names in names_by_change.items()
    ]


def _share(cents: int | None, members: int) -> str:
    if cents is None:
        return _NONE
    return f"{format_cents(cents)}{' each' if members > 1 else ''}"
