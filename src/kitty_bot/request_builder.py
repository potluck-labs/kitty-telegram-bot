"""Turns a complete draft into the request that records it. It has one builder for each kind."""

from collections.abc import Sequence
from datetime import datetime
from typing import assert_never

from kitty_bot.channel_api.models import (
    Category,
    Cents,
    ChannelId,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    EqualSplit,
    ExactSplit,
    ExpenseRequest,
    IncomeRequest,
    OriginChatId,
    PercentSplit,
    Share,
    Share1,
    Split,
    TransactionRequest,
    TransferRequest,
)
from kitty_bot.drafts import (
    ExpenseDraft,
    IncomeDraft,
    SplitDraft,
    SplitKind,
    TransferDraft,
    required,
)


def build_expense(
    draft: ExpenseDraft,
    *,
    group: DirectoryGroup,
    category: Category,
    payer: DirectoryMember,
    sharers: Sequence[DirectoryMember],
    account: DirectoryAccount | None,
    happened_at: datetime,
    chat_id: int,
) -> TransactionRequest:
    """Build the request of an Expense.

    `sharers` has the Members of the Split in the order typed. If the draft has no Split, it has
    those who share equally. Without `account`, the backend uses the Default Account, or Untracked
    money if there is none.
    """
    return TransactionRequest(
        ExpenseRequest(
            kind="expense",
            amount=required(draft.amount),
            group_id=group.id,
            category_id=category.id,
            payer_member_id=payer.id,
            split=_build_split(draft.split, sharers),
            account_id=account.id if account else None,
            merchant=draft.merchant,
            note=draft.note,
            happened_at=happened_at,
            origin_chat_id=OriginChatId(ChannelId(str(chat_id))),
        )
    )


def build_income(
    draft: IncomeDraft, account: DirectoryAccount | None, happened_at: datetime
) -> TransactionRequest:
    """Build the request of an Income. Without `account`, the backend uses the Default Account."""
    return TransactionRequest(
        IncomeRequest(
            kind="income",
            amount=required(draft.amount),
            account_id=account.id if account else None,
            note=draft.note,
            happened_at=happened_at,
        )
    )


def build_transfer(
    draft: TransferDraft,
    from_account: DirectoryAccount,
    to_account: DirectoryAccount,
    happened_at: datetime,
) -> TransactionRequest:
    """Build the request of a Transfer from one of the sender's Accounts to another."""
    return TransactionRequest(
        TransferRequest(
            kind="transfer",
            amount=required(draft.amount),
            from_account_id=from_account.id,
            to_account_id=to_account.id,
            note=draft.note,
            happened_at=happened_at,
        )
    )


def _build_split(draft: SplitDraft | None, sharers: Sequence[DirectoryMember]) -> Split:
    """Build the Split. Without a draft, the sharers divide the Expense equally."""
    ids = [sharer.id for sharer in sharers]
    if draft is None or draft.kind is SplitKind.EQUAL:
        return Split(EqualSplit(kind="equal", member_ids=ids))
    numbers = zip(ids, draft.numbers, strict=True)
    match draft.kind:
        case SplitKind.EXACT:
            amounts = [Share(member_id=id_, amount=Cents(cents)) for id_, cents in numbers]
            return Split(ExactSplit(kind="exact", shares=amounts))
        case SplitKind.PERCENT:
            percentages = [Share1(member_id=id_, percent=percent) for id_, percent in numbers]
            return Split(PercentSplit(kind="percent", shares=percentages))
        case _:
            assert_never(draft.kind)
