"""Writes a Transaction as the command that records it, for someone to copy, change, and send.

Anyone in the chat may send the command, so it means the same from everyone. It always names the
Payer or the giver, and the Group, because without them it would mean the sender and maybe another
Group. It has no date, and only a Transfer names Accounts, because it needs both. An edit without
them keeps what was there. A group chat never sees an Account, and no Transfer is in one.
"""

from collections.abc import Callable, Mapping, Sequence
from functools import wraps
from typing import NamedTuple

from kitty_bot.amounts import type_cents
from kitty_bot.channel_api.models import (
    Directory,
    DirectoryAccount,
    DirectoryGroup,
    EqualSplit,
    ExactSplit,
    ExpenseTransaction,
    GroupRef,
    Id,
    IncomeTransaction,
    LoanTransaction,
    Note,
    PercentSplit,
    SettlementTransaction,
    Split,
    TransactionAccount,
    TransferTransaction,
)
from kitty_bot.command_text import CommandText
from kitty_bot.drafts import (
    CommandDraft,
    ExpenseDraft,
    IncomeDraft,
    LoanDraft,
    SettleDraft,
    SplitDraft,
    SplitKind,
    TransferDraft,
)
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.parser import (
    parse_expense,
    parse_income,
    parse_loan,
    parse_settle,
    parse_transfer,
)
from kitty_bot.resolver import find_account, find_category, find_member, own_group


class _CannotWrite(Exception):
    """No command can say this. The message holds no personal data."""


class WrittenCommand(NamedTuple):
    """A command, and how many Members the Group had when the bot wrote it.

    A Transfer and an Income have no Group, so their number is 1, for their owner.
    """

    text: str
    member_count: int


def _none_if_it_cannot[T](
    write: Callable[[T, Directory], WrittenCommand],
) -> Callable[[T, Directory], WrittenCommand | None]:
    """Let a writer give `None` if no command reads back as the same Transaction."""

    @wraps(write)
    def write_or_none(transaction: T, directory: Directory) -> WrittenCommand | None:
        try:
            return write(transaction, directory)
        except _CannotWrite:
            return None

    return write_or_none


@_none_if_it_cannot
def write_expense(expense: ExpenseTransaction, directory: Directory) -> WrittenCommand:
    """Write the command of an Expense. `directory` is that of any Member of the Group."""
    group = _find_group(expense.group, directory)
    category = as_one_word(expense.category.name)
    if find_category(group, category) != expense.category:
        raise _CannotWrite("the Group has no such Category")
    draft = ExpenseDraft(
        amount=expense.amount.root,
        category=category,
        merchant=expense.merchant or None,
        payer=_name_member(expense.payer.id, group),
        split=_draft_split(expense.split, group),
        group=match_key(group.name),
        note=_note_of(expense.note),
    )
    options = {
        "at": draft.merchant,
        "by": draft.payer,
        "split": _write_split(draft.split) if draft.split else None,
        "in": draft.group,
        "note": draft.note,
    }
    fixed = [type_cents(expense.amount.root), category]
    arguments = _write_arguments(draft, parse_expense, fixed, options)
    return WrittenCommand(f"/expense {arguments}", len(group.members))


@_none_if_it_cannot
def write_loan(loan: LoanTransaction, directory: Directory) -> WrittenCommand:
    """Write the command of a Loan. `directory` is that of any Member of the Group."""
    group = _find_group(loan.group, directory)
    borrower = _name_member(loan.borrower.id, group)
    draft = LoanDraft(
        amount=loan.amount.root,
        receiver=borrower,
        giver=_name_member(loan.lender.id, group),
        group=match_key(group.name),
        note=_note_of(loan.note),
    )
    options = {"by": draft.giver, "in": draft.group, "note": draft.note}
    fixed = [type_cents(loan.amount.root), borrower]
    arguments = _write_arguments(draft, parse_loan, fixed, options)
    return WrittenCommand(f"/loan {arguments}", len(group.members))


@_none_if_it_cannot
def write_settlement(settlement: SettlementTransaction, directory: Directory) -> WrittenCommand:
    """Write the command of a Settlement, with the balance that it reduces.

    `directory` is that of any Member of the Group.
    """
    group = _find_group(settlement.group, directory)
    payee, balance = _name_member(settlement.payee.id, group), settlement.balance
    draft = SettleDraft(
        amount=settlement.amount.root,
        receiver=payee,
        balance=balance,
        giver=_name_member(settlement.payer.id, group),
        group=match_key(group.name),
        note=_note_of(settlement.note),
    )
    fixed = [type_cents(settlement.amount.root), payee, balance.value]
    options = {"by": draft.giver, "in": draft.group, "note": draft.note}
    arguments = _write_arguments(draft, parse_settle, fixed, options)
    return WrittenCommand(f"/settle {arguments}", len(group.members))


@_none_if_it_cannot
def write_transfer(transfer: TransferTransaction, directory: Directory) -> WrittenCommand:
    """Write the command of a Transfer. `directory` is that of its owner."""
    from_account = _name_account(transfer.from_account, directory)
    to_account = _name_account(transfer.to_account, directory)
    draft = TransferDraft(
        amount=transfer.amount.root,
        from_account=from_account,
        to_account=to_account,
        note=_note_of(transfer.note),
    )
    fixed = [type_cents(transfer.amount.root), from_account, to_account]
    arguments = _write_arguments(draft, parse_transfer, fixed, {"note": draft.note})
    return WrittenCommand(f"/transfer {arguments}", 1)


@_none_if_it_cannot
def write_income(income: IncomeTransaction, _: Directory) -> WrittenCommand:
    """Write the command of an Income. It leaves the Account out."""
    draft = IncomeDraft(amount=income.amount.root, note=_note_of(income.note))
    fixed = [type_cents(income.amount.root)]
    arguments = _write_arguments(draft, parse_income, fixed, {"note": draft.note})
    return WrittenCommand(f"/income {arguments}", 1)


def _write_arguments[D: CommandDraft](
    draft: D,
    parse: Callable[[CommandText, Sequence[str]], D],
    fixed: Sequence[str],
    options: Mapping[str, str | None],
) -> str:
    """Write what comes after the command word, and check that it reads back as the draft.

    A Note runs to the end of the line, so it must be the last of the options.
    """
    named = [f"{key}:{value}" for key, value in options.items() if value]
    arguments = " ".join([*fixed, *named])
    # People type a Merchant and a Note, and another Channel can take more than a command does. So
    # the bot reads the command itself first. A line break or a word such as `note:` changes it.
    if parse(CommandText(arguments), ()) != draft:
        raise _CannotWrite("the command reads back as something else")
    return arguments


def _note_of(note: Note | None) -> str | None:
    return (note and note.root) or None


def _find_group(own: GroupRef, directory: Directory) -> DirectoryGroup:
    group = own_group(directory, own)
    if group is None:
        raise _CannotWrite("the Group is not in the directory")
    return group


def _name_account(account: TransactionAccount, directory: Directory) -> str:
    """Name an Account in one word that finds it, also a Closed one."""
    word = as_one_word(account.name)
    found = find_account(directory, word)
    if not isinstance(found, DirectoryAccount) or found.id != account.id:
        raise _CannotWrite("no name finds the Account alone")
    return word


def _name_member(member_id: Id, group: DirectoryGroup) -> str:
    """Name a Member so that a command finds them and nobody else."""
    member = next((each for each in group.members if each.id == member_id), None)
    if member is None:
        raise _CannotWrite("a Former Member can't be named")
    word = as_one_word(member.name)
    # One Member's Username can be another one's name. A Username has no hyphen, and the match key
    # ignores it, so the last form fits no Username.
    names = [f"@{member.username}"] if member.username else []
    for name in (*names, word, f"{word}-"):
        if find_member(group, name) == member:
            return name
    raise _CannotWrite("no name finds the Member alone")


def _draft_split(split: Split, group: DirectoryGroup) -> SplitDraft | None:
    """Give what `split:` must say. Without it, the current Members share equally."""
    match split.root:
        case EqualSplit(member_ids=ids):
            if len(ids) == len(group.members) and all(each.id in ids for each in group.members):
                return None
            return SplitDraft(
                kind=SplitKind.EQUAL, members=tuple(_name_member(id_, group) for id_ in ids)
            )
        case ExactSplit(shares=amounts):
            return SplitDraft(
                kind=SplitKind.EXACT,
                members=tuple(_name_member(share.member_id, group) for share in amounts),
                numbers=tuple(share.amount.root for share in amounts),
            )
        case PercentSplit(shares=percentages):
            # Another Channel can record 33.34%, but a command takes only whole percentages.
            if not all(share.percent.is_integer() for share in percentages):
                raise _CannotWrite("a percentage has decimals")
            return SplitDraft(
                kind=SplitKind.PERCENT,
                members=tuple(_name_member(share.member_id, group) for share in percentages),
                numbers=tuple(int(share.percent) for share in percentages),
            )


def _write_split(split: SplitDraft) -> str:
    match split.kind:
        case SplitKind.EQUAL:
            return ",".join(split.members)
        case SplitKind.EXACT:
            numbers = [type_cents(cents) for cents in split.numbers]
        case SplitKind.PERCENT:
            numbers = [f"{percent}%" for percent in split.numbers]
    pairs = zip(split.members, numbers, strict=True)
    return ",".join(f"{member}={number}" for member, number in pairs)
