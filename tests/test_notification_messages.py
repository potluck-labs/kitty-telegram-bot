"""The message of a Notification about a Transaction, written from its `data`."""

import pytest
from aiogram.utils.formatting import sizeof

from kitty_bot.channel_api.models import Notification
from kitty_bot.notification_messages import write_message
from tests.harness.backend import (
    CASH,
    REVOLUT,
    loan,
    settlement,
    shared_expense,
    transaction_deleted,
    transaction_recorded,
    untracked_money,
    untracked_money_added,
)

ANA, BEN = "5550001", "5550002"


def message_of(item: dict[str, object]) -> str:
    """The text of the message."""
    message = write_message(Notification.model_validate(item))
    assert message is not None
    return message.text


@pytest.mark.parametrize(
    ("item", "my_share", "text"),
    [
        pytest.param(
            shared_expense(
                "Groceries", {"Ana": 1845, "Ben": 1845}, merchant="Lidl", note="for the party"
            ),
            1845,
            "Ana recorded this Transaction. Your Share is €18.45.\n\n"
            "Expense €36.90 for Groceries at Lidl\nGroup: Flat 3B\nPaid by Ana\n"
            "€18.45 each: Ana, Ben\n24 Nov 2025\nNote: for the party",
            id="equal shares",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ana": 2000, "Ben": 1690}, payer="Cara"),
            1690,
            "Ana recorded this Transaction. Your Share is €16.90.\n\n"
            "Expense €36.90 for Groceries\nGroup: Flat 3B\nPaid by Cara\n"
            "€20.00: Ana\n€16.90: Ben\n24 Nov 2025",
            id="different shares",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ana": 800}),
            None,
            "Ana recorded this Transaction.\n\n"
            "Expense €8.00 for Groceries\nGroup: Flat 3B\nPaid by Ana\n"
            "€8.00: Ana\n24 Nov 2025",
            id="no share",
        ),
    ],
)
def test_transaction_recorded_shows_the_receipt_and_the_share(
    item: dict[str, object], my_share: int | None, text: str
) -> None:
    assert message_of(transaction_recorded(item, my_share=my_share, user=BEN)) == text


# A letter that has two UTF-16 code units, and Telegram counts those.
WIDE = "\N{MATHEMATICAL BOLD SMALL A}"
EMOJI = "\N{MONEY BAG}"
# 50 names of 64 characters.
LONGEST_NAMES = [f"{WIDE * 62}{number:02}" for number in range(50)]
LONGEST_ACCOUNT = f"{WIDE * 63}A"
CLOSED_WITH_LONGEST_NAME = {
    "id": "01890a5d-ac96-774b-bcce-b302099a8071",
    "name": LONGEST_ACCOUNT,
    "is_untracked": False,
    "is_closed": True,
}


def longest_expense() -> dict[str, object]:
    """Build an Expense where every text is as long as it can be, recorded by the first Member."""
    item = shared_expense(
        WIDE * 32,
        {name: 1_900_000_000 + place for place, name in enumerate(LONGEST_NAMES)},
        payer=LONGEST_NAMES[1],
        group_name=WIDE * 64,
        merchant=EMOJI * 2048,
        note=EMOJI * 200,
    )
    return item | {"recorded_by": {"id": item["id"], "name": LONGEST_NAMES[0]}}


def test_the_longest_transaction_recorded_fits_in_one_message() -> None:
    message = message_of(transaction_recorded(longest_expense(), my_share=1_900_000_001, user=BEN))

    # One more Share has 126 code units for the name, and its line has at most 20 others.
    assert 4096 - 146 < sizeof(message) <= 4096
    assert message.startswith(
        f"{LONGEST_NAMES[0]} recorded this Transaction. Your Share is €19,000,000.01.\n\n"
        f"Expense €950,000,012.25 for {WIDE * 32} at {EMOJI * 100}…\n"
        f"Group: {WIDE * 64}\nPaid by {LONGEST_NAMES[1]}\n€19,000,000.00: {LONGEST_NAMES[0]}\n"
    )
    assert message.endswith(f" more\n24 Nov 2025\nNote: {EMOJI * 200}")


@pytest.mark.parametrize(
    ("shares", "direction", "my_share", "text"),
    [
        pytest.param(
            {"Ana": 1500, "Ben": 1500},
            "paid",
            1500,
            "Ana recorded that you paid €30.00 for Eating out at Pizza Hut in Flat 3B."
            " The money came from your Untracked money. Your Share is €15.00.",
            id="paid, equal shares",
        ),
        pytest.param(
            {"Ana": 2000, "Ben": 1000},
            "paid",
            1000,
            "Ana recorded that you paid €30.00 for Eating out at Pizza Hut in Flat 3B."
            " The money came from your Untracked money. Your Share is €10.00.",
            id="paid, different shares",
        ),
        pytest.param(
            {"Ana": 1500, "Cara": 1500},
            "paid",
            None,
            "Ana recorded that you paid €30.00 for Eating out at Pizza Hut in Flat 3B."
            " The money came from your Untracked money.",
            id="paid, no share",
        ),
        pytest.param(
            {"Ana": 1500, "Ben": 1500},
            "received",
            1500,
            "Ana recorded that you received €30.00 for Eating out at Pizza Hut in Flat 3B."
            " The money went to your Untracked money. Your Share is €15.00.",
            id="received, equal shares",
        ),
        pytest.param(
            {"Ana": 1500, "Cara": 1500},
            "received",
            None,
            "Ana recorded that you received €30.00 for Eating out at Pizza Hut in Flat 3B."
            " The money went to your Untracked money.",
            id="received, no share",
        ),
    ],
)
def test_untracked_money_added_says_what_was_recorded_and_the_share(
    shares: dict[str, int], direction: str, my_share: int | None, text: str
) -> None:
    item = shared_expense(
        "Eating out",
        shares,
        payer="Ben",
        paid_from=untracked_money(0),
        merchant="Pizza Hut",
    )

    message = message_of(
        untracked_money_added(item, direction=direction, my_share=my_share, user=BEN)
    )

    assert message == text


def test_the_longest_untracked_money_added_fits_in_one_message() -> None:
    message = message_of(untracked_money_added(longest_expense(), my_share=1_900_000_001, user=BEN))

    assert message == (
        f"{LONGEST_NAMES[0]} recorded that you paid €950,000,012.25 for {WIDE * 32}"
        f" at {EMOJI * 100}… in {WIDE * 64}. The money came from your Untracked money."
        " Your Share is €19,000,000.01."
    )
    assert sizeof(message) <= 4096


# Ana is the recipient. Revolut is closed.
@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            shared_expense(
                "Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=CASH, merchant="Lidl"
            ),
            "Ben deleted this Transaction.\n\n"
            "Expense €36.90 for Groceries at Lidl from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€18.45 each: Ana, Ben\n24 Nov 2025",
            id="expense",
        ),
        pytest.param(
            loan("Ana", "Ben", own_account=CASH, note="for the rent"),
            "Ben deleted this Transaction.\n\n"
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Cash\n24 Nov 2025\n"
            "Note: for the rent",
            id="loan",
        ),
        pytest.param(
            settlement("Ana", "Ben", balance="loan", own_account=REVOLUT),
            "Ben deleted this Transaction.\n\n"
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Loan balance\n"
            "Your Account: Revolut (closed)\n24 Nov 2025\n\n"
            "Your Account Revolut is closed.",
            id="settlement on a Closed Account",
        ),
    ],
)
def test_transaction_deleted_says_who_deleted_it_and_what_it_was(
    item: dict[str, object], text: str
) -> None:
    assert message_of(transaction_deleted(item, deleted_by="Ben", user=ANA)) == text


def test_the_longest_transaction_deleted_fits_in_one_message() -> None:
    closed = longest_expense() | {"my_account": CLOSED_WITH_LONGEST_NAME}

    message = message_of(transaction_deleted(closed, deleted_by=LONGEST_NAMES[1], user=ANA))

    assert 4096 - 146 < sizeof(message) <= 4096
    assert message.startswith(f"{LONGEST_NAMES[1]} deleted this Transaction.\n\nExpense ")
    assert message.endswith(
        f"\nNote: {EMOJI * 200}\n\nYour Account {LONGEST_ACCOUNT} is closed."
    )
