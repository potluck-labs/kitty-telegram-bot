"""The receipt of a Transaction that the backend recorded."""

import pytest

from kitty_bot.channel_api.models import Transaction
from kitty_bot.receipts import write_receipt
from tests.harness.backend import account, expense, income, transfer, untracked_money

BANK = account("Bank", 0)
CASH = account("Cash", 0)
REVOLUT = account("Revolut", 0, is_closed=True)


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            income(BANK, amount=240_000, happened_on="2026-11-20", note="salary november"),
            "Income €2,400.00 into Bank\n20 Nov 2026\nNote: salary november",
            id="with a note",
        ),
        pytest.param(
            income(BANK, amount=5000, happened_on="2026-03-02"),
            "Income €50.00 into Bank\n2 Mar 2026",
            id="without a note",
        ),
        pytest.param(
            income(REVOLUT, amount=5000, happened_on="2026-11-20"),
            "Income €50.00 into Revolut (closed)\n20 Nov 2026",
            id="closed account",
        ),
    ],
)
def test_the_receipt_of_an_income(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            expense("Eating out", BANK, amount=3690, merchant="Pizza Hut", note="with Ben"),
            "Expense €36.90 for Eating out at Pizza Hut from Bank\n20 Nov 2026\nNote: with Ben",
            id="every field",
        ),
        pytest.param(
            expense("Groceries", BANK, amount=1200),
            "Expense €12.00 for Groceries from Bank\n20 Nov 2026",
            id="no merchant and no note",
        ),
        pytest.param(
            expense("Groceries", REVOLUT, amount=1200),
            "Expense €12.00 for Groceries from Revolut (closed)\n20 Nov 2026",
            id="closed account",
        ),
        pytest.param(
            expense("Groceries", untracked_money(0), amount=1200, note="milk"),
            "Expense €12.00 for Groceries from Untracked money\n20 Nov 2026\nNote: milk\n"
            "From Untracked money. Add your Accounts with /account new.",
            id="untracked money",
        ),
        pytest.param(
            expense("Groceries", None, amount=1200),
            "Expense €12.00 for Groceries\n20 Nov 2026",
            id="no account of the sender",
        ),
    ],
)
def test_the_receipt_of_an_expense(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            transfer(BANK, CASH, amount=20_000, happened_on="2026-11-20", note="for the market"),
            "Transfer €200.00 from Bank to Cash\n20 Nov 2026\nNote: for the market",
            id="with a note",
        ),
        pytest.param(
            transfer(CASH, BANK, amount=123_450, happened_on="2026-03-02"),
            "Transfer €1,234.50 from Cash to Bank\n2 Mar 2026",
            id="without a note",
        ),
        pytest.param(
            transfer(REVOLUT, CASH, amount=5000, happened_on="2026-11-20"),
            "Transfer €50.00 from Revolut (closed) to Cash\n20 Nov 2026",
            id="from a closed account",
        ),
        pytest.param(
            transfer(BANK, REVOLUT, amount=5000, happened_on="2026-11-20"),
            "Transfer €50.00 from Bank to Revolut (closed)\n20 Nov 2026",
            id="to a closed account",
        ),
    ],
)
def test_the_receipt_of_a_transfer(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text
