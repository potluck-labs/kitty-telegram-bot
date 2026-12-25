"""Turns a complete draft into the request that records it. It has one builder for each kind."""

from datetime import datetime

from kitty_bot.channel_api.models import (
    DirectoryAccount,
    IncomeRequest,
    TransactionRequest,
    TransferRequest,
)
from kitty_bot.drafts import IncomeDraft, TransferDraft, required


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
