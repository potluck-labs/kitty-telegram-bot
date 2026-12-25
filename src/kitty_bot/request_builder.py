"""Turns a complete draft into the request that records it. It has one builder for each kind."""

from datetime import datetime

from kitty_bot.channel_api.models import (
    Category,
    ChannelId,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    EqualSplit,
    ExpenseRequest,
    IncomeRequest,
    OriginChatId,
    Split,
    TransactionRequest,
    TransferRequest,
)
from kitty_bot.drafts import ExpenseDraft, IncomeDraft, TransferDraft, required


def build_expense(
    draft: ExpenseDraft,
    *,
    group: DirectoryGroup,
    category: Category,
    payer: DirectoryMember,
    account: DirectoryAccount | None,
    happened_at: datetime,
    chat_id: int,
) -> TransactionRequest:
    """Build the request of an Expense that only the Payer shares.

    Without `account`, the backend uses the Default Account, or Untracked money if there is none.
    """
    return TransactionRequest(
        ExpenseRequest(
            kind="expense",
            amount=required(draft.amount),
            group_id=group.id,
            category_id=category.id,
            payer_member_id=payer.id,
            split=Split(EqualSplit(kind="equal", member_ids=[payer.id])),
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
