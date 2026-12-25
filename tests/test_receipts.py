"""The receipt of a Transaction that the backend recorded."""

import pytest

from kitty_bot.channel_api.models import Transaction
from kitty_bot.receipts import write_receipt
from tests.harness.backend import account, income

BANK = account("Bank", 0)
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
