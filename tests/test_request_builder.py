"""The request that a complete draft becomes."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from kitty_bot.channel_api.models import (
    BalanceKind,
    Category,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    Id,
    Transaction,
)
from kitty_bot.drafts import (
    ExpenseDraft,
    IncomeDraft,
    LoanDraft,
    SettleDraft,
    SplitDraft,
    SplitKind,
    TransferDraft,
)
from kitty_bot.request_builder import (
    ExpenseParts,
    TwoMemberParts,
    build_expense,
    build_income,
    build_loan,
    build_settlement,
    build_transfer,
    move_to_account,
)
from tests.harness.backend import (
    FLAT_GROUP_ID,
    category,
    flat_member_id,
    loan,
    settlement,
    shared_expense,
)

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
    parts = ExpenseParts(PERSONAL, GROCERIES, ANA, [ANA], account, HAPPENED_AT)

    request = build_expense(draft, parts, 5550001)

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


BENS_ID = "01890a5d-ac96-774b-bcce-b302099a805d"
BEN = DirectoryMember(
    id=Id(UUID(BENS_ID)), name="Ben", username="ben_lisbon", is_me=False, is_placeholder=False
)


# `/expense` refuses a Split with another Member until milestone 4, so no whole update gets here.
@pytest.mark.parametrize(
    ("split", "body"),
    [
        pytest.param(None, {"kind": "equal", "member_ids": [BENS_ID, MEMBER_ID]}, id="no split"),
        pytest.param(
            SplitDraft(kind=SplitKind.EXACT, members=("@ben", "me"), numbers=(1690, 2000)),
            {
                "kind": "exact",
                "shares": [
                    {"member_id": BENS_ID, "amount": 1690},
                    {"member_id": MEMBER_ID, "amount": 2000},
                ],
            },
            id="exact",
        ),
        pytest.param(
            SplitDraft(kind=SplitKind.PERCENT, members=("@ben", "me"), numbers=(40, 60)),
            {
                "kind": "percent",
                "shares": [
                    {"member_id": BENS_ID, "percent": 40},
                    {"member_id": MEMBER_ID, "percent": 60},
                ],
            },
            id="percent",
        ),
    ],
)
def test_each_member_of_a_split_keeps_their_number(
    split: SplitDraft | None, body: dict[str, object]
) -> None:
    draft = ExpenseDraft(amount=3690, category="gro", split=split)
    parts = ExpenseParts(PERSONAL, GROCERIES, ANA, [BEN, ANA], None, HAPPENED_AT)

    request = build_expense(draft, parts, 5550001)

    assert request.model_dump(mode="json", exclude_none=True)["split"] == body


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


@pytest.mark.parametrize(
    ("draft", "lender", "borrower", "account", "body"),
    [
        pytest.param(
            LoanDraft(amount=5000, receiver="@ben", from_account="bank", note="for the deposit"),
            ANA,
            BEN,
            BANK,
            {
                "lender_member_id": MEMBER_ID,
                "borrower_member_id": BENS_ID,
                "account_id": BANK_ID,
                "note": "for the deposit",
            },
            id="the sender lends, with every option",
        ),
        pytest.param(
            LoanDraft(amount=5000, receiver="me", giver="@ben", into_account="cash"),
            BEN,
            ANA,
            CASH,
            {"lender_member_id": BENS_ID, "borrower_member_id": MEMBER_ID, "account_id": CASH_ID},
            id="the sender borrows",
        ),
        pytest.param(
            LoanDraft(amount=5000, receiver="@ben"),
            ANA,
            BEN,
            None,
            {"lender_member_id": MEMBER_ID, "borrower_member_id": BENS_ID},
            id="no option",
        ),
    ],
)
def test_a_loan_draft_becomes_a_request(
    draft: LoanDraft,
    lender: DirectoryMember,
    borrower: DirectoryMember,
    account: DirectoryAccount | None,
    body: dict[str, object],
) -> None:
    parts = TwoMemberParts(PERSONAL, lender, borrower, account, HAPPENED_AT)

    request = build_loan(draft, parts, -1001234567890)

    assert request.model_dump(mode="json", exclude_none=True) == body | {
        "kind": "loan",
        "amount": 5000,
        "group_id": GROUP_ID,
        "happened_at": "2026-11-20T17:30:00Z",
        "origin_chat_id": "-1001234567890",
    }


@pytest.mark.parametrize(
    ("draft", "payer", "payee", "account", "balance", "body"),
    [
        pytest.param(
            SettleDraft(
                amount=2340,
                receiver="@ben",
                balance=BalanceKind.loan,
                from_account="bank",
                note="hi",
            ),
            ANA,
            BEN,
            BANK,
            BalanceKind.loan,
            {
                "payer_member_id": MEMBER_ID,
                "payee_member_id": BENS_ID,
                "balance": "loan",
                "account_id": BANK_ID,
                "note": "hi",
            },
            id="the sender pays, with every option",
        ),
        pytest.param(
            SettleDraft(amount=2340, receiver="me", giver="@ben", into_account="cash"),
            BEN,
            ANA,
            CASH,
            BalanceKind.shared,
            {
                "payer_member_id": BENS_ID,
                "payee_member_id": MEMBER_ID,
                "balance": "shared",
                "account_id": CASH_ID,
            },
            id="the sender receives, and the command has no balance",
        ),
        pytest.param(
            SettleDraft(amount=2340, receiver="@ben"),
            ANA,
            BEN,
            None,
            BalanceKind.loan,
            {"payer_member_id": MEMBER_ID, "payee_member_id": BENS_ID, "balance": "loan"},
            id="no option",
        ),
    ],
)
def test_a_settle_draft_becomes_a_request(
    draft: SettleDraft,
    payer: DirectoryMember,
    payee: DirectoryMember,
    account: DirectoryAccount | None,
    balance: BalanceKind,
    body: dict[str, object],
) -> None:
    parts = TwoMemberParts(PERSONAL, payer, payee, account, HAPPENED_AT)

    request = build_settlement(draft, parts, balance, -1001234567890)

    assert request.model_dump(mode="json", exclude_none=True) == body | {
        "kind": "settlement",
        "amount": 2340,
        "group_id": GROUP_ID,
        "happened_at": "2026-11-20T17:30:00Z",
        "origin_chat_id": "-1001234567890",
    }


ANA_ID, BEN_ID, CARA_ID = (flat_member_id(name) for name in ("Ana", "Ben", "Cara"))
LUNCH = shared_expense("Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", merchant="Lidl")
LUNCH_FIELDS = {
    "kind": "expense",
    "amount": 3000,
    "group_id": FLAT_GROUP_ID,
    "category_id": category("Eating out")["id"],
    "payer_member_id": BEN_ID,
    "merchant": "Lidl",
    "account_id": CASH_ID,
}
EQUAL_SPLIT = {"kind": "equal", "member_ids": [ANA_ID, BEN_ID]}
EXACT_SPLIT = {
    "kind": "exact",
    "shares": [{"member_id": ANA_ID, "amount": 1000}, {"member_id": BEN_ID, "amount": 2000}],
}
PERCENT_SPLIT = {
    "kind": "percent",
    "shares": [
        {"member_id": ANA_ID, "percent": 33.34},
        {"member_id": BEN_ID, "percent": 33.33},
        {"member_id": CARA_ID, "percent": 33.33},
    ],
}


@pytest.mark.parametrize(
    ("item", "body"),
    [
        pytest.param(
            LUNCH | {"split": EQUAL_SPLIT}, LUNCH_FIELDS | {"split": EQUAL_SPLIT}, id="equal Split"
        ),
        pytest.param(
            LUNCH | {"split": EXACT_SPLIT}, LUNCH_FIELDS | {"split": EXACT_SPLIT}, id="exact Split"
        ),
        pytest.param(
            LUNCH | {"split": PERCENT_SPLIT},
            LUNCH_FIELDS | {"split": PERCENT_SPLIT},
            id="percent Split",
        ),
        pytest.param(
            LUNCH | {"split": EQUAL_SPLIT, "note": "with dessert"},
            LUNCH_FIELDS | {"split": EQUAL_SPLIT, "note": "with dessert"},
            id="Expense with a Note",
        ),
        pytest.param(
            loan("Ana", "Ben", note="for the trip"),
            {
                "kind": "loan",
                "amount": 5000,
                "group_id": FLAT_GROUP_ID,
                "lender_member_id": ANA_ID,
                "borrower_member_id": BEN_ID,
                "account_id": CASH_ID,
                "note": "for the trip",
            },
            id="Loan",
        ),
        pytest.param(
            settlement("Ben", "Ana", balance="loan"),
            {
                "kind": "settlement",
                "amount": 5000,
                "group_id": FLAT_GROUP_ID,
                "payer_member_id": BEN_ID,
                "payee_member_id": ANA_ID,
                "balance": "loan",
                "account_id": CASH_ID,
            },
            id="Settlement",
        ),
    ],
)
def test_moving_a_transaction_to_an_account_keeps_every_other_field(
    item: dict[str, object], body: dict[str, object]
) -> None:
    request = move_to_account(Transaction.model_validate(item), Id(UUID(CASH_ID)))

    assert request.model_dump(mode="json", exclude_none=True) == body
