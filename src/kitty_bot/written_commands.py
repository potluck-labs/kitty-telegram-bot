"""Writes a Transaction as the command that records it, for someone to copy, change, and send.

Anyone in the chat may send the command, so it means the same from everyone. It always names the
Payer and the Group, because without them it would mean the sender and maybe another Group. It has
no Account and no date. An edit without them keeps both, and a group chat never sees an Account.
"""

from typing import NamedTuple

from kitty_bot.amounts import type_cents
from kitty_bot.channel_api.models import (
    Directory,
    DirectoryGroup,
    EqualSplit,
    ExactSplit,
    ExpenseTransaction,
    Id,
    PercentSplit,
    Split,
    Transaction,
)
from kitty_bot.command_text import CommandText
from kitty_bot.drafts import ExpenseDraft, SplitDraft, SplitKind
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.parser import parse_expense
from kitty_bot.resolver import find_category, find_member, own_group


class _CannotWrite(Exception):
    """No command can say this. The message holds no personal data."""


class WrittenCommand(NamedTuple):
    """A command, and how many Members the Group had when the bot wrote it."""

    text: str
    member_count: int


def write_command(transaction: Transaction, directory: Directory) -> WrittenCommand | None:
    """Write the command, or give `None` if no command reads back as the same Transaction.

    `directory` is that of any Member of the Group.
    """
    try:
        match transaction.root:
            case ExpenseTransaction() as expense:
                return _write_expense(expense, directory)
            case _:
                return None
    except _CannotWrite:
        return None


def _write_expense(expense: ExpenseTransaction, directory: Directory) -> WrittenCommand:
    group = own_group(directory, expense.group)
    if group is None:
        raise _CannotWrite("the Group is not in the directory")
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
        note=(expense.note and expense.note.root) or None,
    )
    options = {
        "at": draft.merchant,
        "by": draft.payer,
        "split": draft.split and _write_split(draft.split),
        "in": draft.group,
        # A Note runs to the end of the line, so it comes last.
        "note": draft.note,
    }
    fixed = f"{type_cents(expense.amount.root)} {category}"
    arguments = " ".join([fixed, *(f"{key}:{value}" for key, value in options.items() if value)])
    # People type a Merchant and a Note, and another Channel can take more than a command does. So
    # the bot reads the command itself first. A line break or a word such as `note:` changes it.
    if parse_expense(CommandText(arguments), ()) != draft:
        raise _CannotWrite("the command reads back as something else")
    return WrittenCommand(f"/expense {arguments}", len(group.members))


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
