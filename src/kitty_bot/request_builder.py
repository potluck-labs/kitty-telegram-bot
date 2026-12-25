"""Turns a complete draft into the request that records it. It has one builder for each kind."""

from datetime import datetime

from kitty_bot.channel_api.models import DirectoryAccount, IncomeRequest, TransactionRequest
from kitty_bot.drafts import IncomeDraft, required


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
