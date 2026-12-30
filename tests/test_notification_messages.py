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
    transaction_edited,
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


# Ben is the recipient. Someone edited each Transaction, and `data` doesn't say who.
@pytest.mark.parametrize(
    ("item", "direction", "text"),
    [
        pytest.param(
            shared_expense(
                "Eating out", {"Ana": 1500, "Cara": 1500}, payer="Ben", paid_from=untracked_money(0)
            ),
            "paid",
            "An edit says that you paid €30.00 for Eating out in Flat 3B."
            " The money came from your Untracked money.",
            id="Expense",
        ),
        pytest.param(
            loan("Ana", "Ben"),
            "received",
            "An edit changed a Loan in Flat 3B. Ana lent you €50.00."
            " The money went to your Untracked money.",
            id="Loan",
        ),
        pytest.param(
            settlement("Ben", "Ana"),
            "paid",
            "An edit changed a Settlement in Flat 3B. You paid Ana €50.00 against the Shared"
            " balance. The money came from your Untracked money.",
            id="Settlement",
        ),
    ],
)
def test_untracked_money_added_by_an_edit_names_nobody_as_its_author(
    item: dict[str, object], direction: str, text: str
) -> None:
    edited = item | {"revision": 2}

    message = message_of(
        untracked_money_added(edited, direction=direction, my_share=None, user=BEN)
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
    assert message.endswith(f"\nNote: {EMOJI * 200}\n\nYour Account {LONGEST_ACCOUNT} is closed.")


def test_transaction_edited_says_what_changed_and_that_the_account_is_closed() -> None:
    previous = shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=REVOLUT)
    current = shared_expense("Groceries", {"Ana": 2000, "Ben": 2000}, paid_from=REVOLUT)

    message = message_of(transaction_edited(previous, current, edited_by="Ben", user=ANA))

    assert message == (
        "Ben edited this Transaction.\n\n"
        "Amount: was €36.90, now €40.00\n"
        "Share of Ana, Ben: was €18.45 each, now €20.00 each\n\n"
        "This is how it is now:\n"
        "Expense €40.00 for Groceries from Revolut (closed)\nGroup: Flat 3B\nPaid by Ana\n"
        "€20.00 each: Ana, Ben\n24 Nov 2025\n\n"
        "Your Account Revolut is closed."
    )


def changes_in(message: str) -> list[str]:
    """The lines that say what changed."""
    start, changes, _ = message.split("\n\n", 2)
    assert start == "Ben edited this Transaction."
    return changes.split("\n")


# Ana is the recipient, and neither side is hers unless the item says so.
HALVES = {"Ana": 1845, "Ben": 1845}
GROCERIES = shared_expense("Groceries", HALVES, merchant="Lidl", note="for the party")
LOAN = loan("Ana", "Ben", own_account=CASH)
SETTLEMENT = settlement("Ana", "Ben", own_account=CASH)


@pytest.mark.parametrize(
    ("previous", "current", "changes"),
    [
        pytest.param(
            GROCERIES,
            shared_expense("Eating out", HALVES, merchant="Lidl", note="for the party"),
            ["Category: was Groceries, now Eating out"],
            id="category",
        ),
        pytest.param(
            GROCERIES,
            GROCERIES | {"merchant": "Rewe"},
            ["Merchant: was Lidl, now Rewe"],
            id="merchant",
        ),
        pytest.param(
            GROCERIES,
            GROCERIES | {"merchant": None},
            ["Merchant: was Lidl, now none"],
            id="merchant taken away",
        ),
        pytest.param(
            GROCERIES,
            GROCERIES | {"note": "for Cara"},
            ['Note: was "for the party", now "for Cara"'],
            id="note",
        ),
        pytest.param(
            GROCERIES | {"note": None},
            GROCERIES,
            ['Note: was none, now "for the party"'],
            id="new note",
        ),
        pytest.param(
            GROCERIES,
            GROCERIES | {"happened_on": "2025-11-20"},
            ["Date: was 24 Nov 2025, now 20 Nov 2025"],
            id="date",
        ),
        pytest.param(
            shared_expense("Groceries", HALVES, paid_from=CASH),
            shared_expense("Groceries", HALVES, payer="Ben"),
            ["Paid by: was Ana, now Ben", "Your Account: was Cash, now none"],
            id="payer",
        ),
        pytest.param(
            GROCERIES,
            shared_expense(
                "Groceries", {"Ana": 1000, "Ben": 2690}, merchant="Lidl", note="for the party"
            ),
            ["Share of Ana: was €18.45, now €10.00", "Share of Ben: was €18.45, now €26.90"],
            id="split",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ben": 1230, "Ana": 1230, "Cara": 1230}),
            shared_expense("Groceries", {"Ben": 1845, "Dan": 1845}),
            [
                "Share of Ana, Cara: was €12.30 each, now none",
                "Share of Dan: was none, now €18.45",
                "Share of Ben: was €12.30, now €18.45",
            ],
            id="recipient taken out of the Split",
        ),
        pytest.param(
            GROCERIES,
            shared_expense("Eating out", {"Ana": 2000, "Ben": 2000}, note="for the party"),
            [
                "Amount: was €36.90, now €40.00",
                "Category: was Groceries, now Eating out",
                "Merchant: was Lidl, now none",
                "Share of Ana, Ben: was €18.45 each, now €20.00 each",
            ],
            id="several changes at once",
        ),
        pytest.param(
            LOAN,
            LOAN | {"amount": 4000},
            ["Amount: was €50.00, now €40.00"],
            id="amount of a Loan",
        ),
        pytest.param(
            LOAN,
            loan("Ana", "Cara", own_account=CASH),
            ["Lent to: was Ben, now Cara"],
            id="borrower",
        ),
        pytest.param(
            LOAN,
            loan("Cara", "Ben") | {"my_account": None},
            ["Lent by: was Ana, now Cara", "Your Account: was Cash, now none"],
            id="lender",
        ),
        pytest.param(
            SETTLEMENT,
            settlement("Ana", "Ben", balance="loan", own_account=CASH),
            ["Against: was the Shared balance, now the Loan balance"],
            id="balance",
        ),
        pytest.param(
            SETTLEMENT,
            settlement("Ana", "Cara", own_account=CASH),
            ["Paid to: was Ben, now Cara"],
            id="payee",
        ),
        pytest.param(
            SETTLEMENT,
            settlement("Cara", "Ben") | {"my_account": None},
            ["Paid by: was Ana, now Cara", "Your Account: was Cash, now none"],
            id="payer of a Settlement",
        ),
    ],
)
def test_transaction_edited_says_each_change_with_the_old_and_the_new_value(
    previous: dict[str, object], current: dict[str, object], changes: list[str]
) -> None:
    message = message_of(transaction_edited(previous, current, edited_by="Ben", user=ANA))

    assert changes_in(message) == changes


def test_transaction_edited_says_that_a_closed_account_that_no_longer_pays_is_closed() -> None:
    """The money came back to Revolut, so its balance isn't zero any more."""
    previous = shared_expense("Groceries", HALVES, paid_from=REVOLUT)
    current = shared_expense("Groceries", HALVES, payer="Ben")

    message = message_of(transaction_edited(previous, current, edited_by="Ben", user=ANA))

    assert changes_in(message) == [
        "Paid by: was Ana, now Ben",
        "Your Account: was Revolut, now none",
    ]
    assert message.endswith("\n24 Nov 2025\n\nYour Account Revolut is closed.")


@pytest.mark.parametrize(
    "current",
    [
        pytest.param(GROCERIES, id="only an Account of someone else"),
        pytest.param(
            GROCERIES | {"happened_at": "2025-11-24T09:00:00Z"}, id="another time on the same day"
        ),
        pytest.param(GROCERIES | {"can_change": False}, id="rights"),
    ],
)
def test_transaction_edited_says_that_nothing_visible_changed(current: dict[str, object]) -> None:
    message = message_of(transaction_edited(GROCERIES, current, edited_by="Ben", user=ANA))

    assert message == (
        "Ben edited this Transaction. Nothing that you can see has changed.\n\n"
        "Expense €36.90 for Groceries at Lidl\nGroup: Flat 3B\nPaid by Ana\n"
        "€18.45 each: Ana, Ben\n24 Nov 2025\nNote: for the party"
    )


def test_the_longest_transaction_edited_fits_in_one_message() -> None:
    previous = longest_expense() | {"my_account": CLOSED_WITH_LONGEST_NAME}
    other_letter = "\N{MATHEMATICAL BOLD SMALL B}"
    other_emoji = "\N{PARTY POPPER}"
    # Every value changes, and each is as long as it can be. The first Member loses the Share.
    current = shared_expense(
        other_letter * 32,
        {name: 1_800_000_000 + place for place, name in enumerate(LONGEST_NAMES) if place},
        payer=LONGEST_NAMES[2],
        paid_from=REVOLUT,
        group_name=WIDE * 64,
        merchant=other_emoji * 2048,
        note=other_emoji * 200,
    ) | {
        "happened_on": "2025-11-20",
        "my_account": CLOSED_WITH_LONGEST_NAME
        | {"id": "01890a5d-ac96-774b-bcce-b302099a8072", "name": f"{WIDE * 63}B"},
    }

    message = message_of(
        transaction_edited(previous, current, edited_by=LONGEST_NAMES[1], user=ANA)
    )

    assert sizeof(message) <= 4096
    assert message.startswith(
        f"{LONGEST_NAMES[1]} edited this Transaction.\n\n"
        "Amount: was €950,000,012.25, now €882,000,012.25\n"
    )
    assert (
        f"\nShare of {LONGEST_NAMES[0]}: was €19,000,000.00, now none\n"
        f"Share of {LONGEST_NAMES[1]}: was €19,000,000.01, now €18,000,000.01\nand 48 more\n"
    ) in message
    assert "\nand 49 more\n20 Nov 2025\n" in message
    assert message.endswith(
        f"\n\nYour Account {WIDE * 63}B is closed.\n\nYour Account {LONGEST_ACCOUNT} is closed."
    )


def test_a_new_amount_with_the_longest_names_fits_in_one_message() -> None:
    previous = longest_expense() | {"merchant": None, "note": None}
    current = shared_expense(
        WIDE * 32,
        {name: 1_800_000_000 + place for place, name in enumerate(LONGEST_NAMES)},
        payer=LONGEST_NAMES[1],
        group_name=WIDE * 64,
    )

    message = message_of(transaction_edited(previous, current, edited_by="Ben", user=ANA))

    # One more Share has 126 code units for the name, and its line has at most 50 others.
    assert 4096 - 176 < sizeof(message) <= 4096
    assert changes_in(message)[:2] == [
        "Amount: was €950,000,012.25, now €900,000,012.25",
        f"Share of {LONGEST_NAMES[0]}: was €19,000,000.00, now €18,000,000.00",
    ]
    assert message.endswith(" more\n24 Nov 2025")


PLAIN_NAMES = [f"{'x' * 62}{number:02}" for number in range(50)]
OTHER_TEXTS = {"merchant": "m" * 200, "note": "n" * 200}


@pytest.mark.parametrize(
    ("before", "after", "other_texts"),
    [
        pytest.param(PLAIN_NAMES, PLAIN_NAMES[40:], {}, id="long names"),
        pytest.param(PLAIN_NAMES[:34], PLAIN_NAMES[32:34], OTHER_TEXTS, id="other changes too"),
        pytest.param(LONGEST_NAMES[:22], LONGEST_NAMES[20:22], {}, id="longest names"),
        pytest.param(
            LONGEST_NAMES[:19], LONGEST_NAMES[17:19], OTHER_TEXTS, id="longest names, other changes"
        ),
        # The changed Shares of the last 13 don't all fit, and the receipt has the new ones anyway.
        pytest.param(PLAIN_NAMES, PLAIN_NAMES[37:], {}, id="new Shares for many others"),
    ],
)
def test_transaction_edited_names_everyone_who_lost_their_share_if_the_message_has_room(
    before: list[str], after: list[str], other_texts: dict[str, object]
) -> None:
    previous = shared_expense("Groceries", dict.fromkeys(before, 1000), payer="Ana")
    current = shared_expense("Groceries", dict.fromkeys(after, 1500), payer="Ana") | other_texts

    message = message_of(transaction_edited(previous, current, edited_by="Ben", user=BEN))

    taken_out = [name for name in before if name not in after]
    assert f"\nShare of {', '.join(taken_out)}: was €10.00 each, now none\n" in message
    assert f"\n€15.00 each: {', '.join(after)}\n24 Nov 2025" in message
    assert sizeof(message) <= 4096
