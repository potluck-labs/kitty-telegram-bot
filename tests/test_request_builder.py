"""The request that a complete draft becomes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from kitty_bot.channel_api.models import DirectoryAccount, Id
from kitty_bot.drafts import IncomeDraft, TransferDraft
from kitty_bot.request_builder import build_income, build_transfer

HAPPENED_AT = datetime(2026, 11, 20, 17, 30, tzinfo=UTC)
BANK_ID = "01890a5d-ac96-774b-bcce-b302099a805b"
BANK = DirectoryAccount(
    id=Id(UUID(BANK_ID)), name="Bank", is_default=False, is_untracked=False, is_closed=False
)
CASH_ID = "01890a5d-ac96-774b-bcce-b302099a805c"
CASH = DirectoryAccount(
    id=Id(UUID(CASH_ID)), name="Cash", is_default=True, is_untracked=False, is_closed=False
)


@pytest.mark.parametrize(
    ("draft", "account", "body"),
    [
        pytest.param(
            IncomeDraft(amount=240_000, account="bank", note="salary november"),
            BANK,
            {
                "kind": "income",
                "amount": 240_000,
                "account_id": BANK_ID,
                "note": "salary november",
                "happened_at": "2026-11-20T17:30:00Z",
            },
            id="every field",
        ),
        pytest.param(
            IncomeDraft(amount=5000),
            None,
            {"kind": "income", "amount": 5000, "happened_at": "2026-11-20T17:30:00Z"},
            id="only an amount",
        ),
    ],
)
def test_an_income_draft_becomes_a_request(
    draft: IncomeDraft, account: DirectoryAccount | None, body: dict[str, object]
) -> None:
    request = build_income(draft, account, HAPPENED_AT)

    assert request.model_dump(mode="json", exclude_none=True) == body


def test_an_income_draft_without_an_amount_is_an_error() -> None:
    """The parser never gives such a draft without a problem, so this takes a bug."""
    with pytest.raises(ValueError, match="required argument"):
        build_income(IncomeDraft(), BANK, HAPPENED_AT)


@pytest.mark.parametrize(
    ("draft", "body"),
    [
        pytest.param(
            TransferDraft(
                amount=20_000, from_account="bank", to_account="cash", note="for the market"
            ),
            {
                "kind": "transfer",
                "amount": 20_000,
                "from_account_id": BANK_ID,
                "to_account_id": CASH_ID,
                "note": "for the market",
                "happened_at": "2026-11-20T17:30:00Z",
            },
            id="with a note",
        ),
        pytest.param(
            TransferDraft(amount=20_000, from_account="bank", to_account="cash"),
            {
                "kind": "transfer",
                "amount": 20_000,
                "from_account_id": BANK_ID,
                "to_account_id": CASH_ID,
                "happened_at": "2026-11-20T17:30:00Z",
            },
            id="without a note",
        ),
    ],
)
def test_a_transfer_draft_becomes_a_request(draft: TransferDraft, body: dict[str, object]) -> None:
    request = build_transfer(draft, BANK, CASH, HAPPENED_AT)

    assert request.model_dump(mode="json", exclude_none=True) == body
