"""The request that a complete draft becomes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from kitty_bot.channel_api.models import (
    Category,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    Id,
)
from kitty_bot.drafts import ExpenseDraft, IncomeDraft
from kitty_bot.request_builder import build_expense, build_income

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


GROUP_ID = "01890a5d-ac96-774b-bcce-b302099a8058"
MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8059"
CATEGORY_ID = "01890a5d-ac96-774b-bcce-b302099a805a"
ANA = DirectoryMember(
    id=Id(UUID(MEMBER_ID)), name="Ana", username="ana_berlin", is_me=True, is_placeholder=False
)
GROCERIES = Category(id=Id(UUID(CATEGORY_ID)), name="Groceries")
PERSONAL = DirectoryGroup(
    id=Id(UUID(GROUP_ID)),
    name="Personal",
    is_personal=True,
    has_chat=False,
    members=[ANA],
    categories=[GROCERIES],
)


@pytest.mark.parametrize(
    ("draft", "account", "optional_fields"),
    [
        pytest.param(
            ExpenseDraft(amount=3690, category="gro", merchant="Lidl", note="milk"),
            BANK,
            {"account_id": BANK_ID, "merchant": "Lidl", "note": "milk"},
            id="every field",
        ),
        pytest.param(ExpenseDraft(amount=3690, category="gro"), None, {}, id="no option"),
    ],
)
def test_an_expense_draft_becomes_a_request(
    draft: ExpenseDraft, account: DirectoryAccount | None, optional_fields: dict[str, object]
) -> None:
    request = build_expense(
        draft,
        group=PERSONAL,
        category=GROCERIES,
        payer=ANA,
        account=account,
        happened_at=HAPPENED_AT,
        chat_id=5550001,
    )

    assert request.model_dump(mode="json", exclude_none=True) == optional_fields | {
        "kind": "expense",
        "amount": 3690,
        "group_id": GROUP_ID,
        "category_id": CATEGORY_ID,
        "payer_member_id": MEMBER_ID,
        "split": {"kind": "equal", "member_ids": [MEMBER_ID]},
        "happened_at": "2026-11-20T17:30:00Z",
        "origin_chat_id": "5550001",
    }
