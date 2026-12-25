"""The request that a complete draft becomes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from kitty_bot.channel_api.models import DirectoryAccount, Id
from kitty_bot.drafts import IncomeDraft
from kitty_bot.request_builder import build_income

HAPPENED_AT = datetime(2026, 11, 20, 17, 30, tzinfo=UTC)
BANK_ID = "01890a5d-ac96-774b-bcce-b302099a805b"
BANK = DirectoryAccount(
    id=Id(UUID(BANK_ID)), name="Bank", is_default=False, is_untracked=False, is_closed=False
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
