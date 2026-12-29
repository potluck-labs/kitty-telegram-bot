"""The receipt of a Transaction that the backend recorded."""

import pytest
from aiogram.utils.formatting import sizeof

from kitty_bot.channel_api.models import Transaction
from kitty_bot.receipts import write_receipt
from tests.harness.backend import (
    account,
    expense,
    income,
    loan,
    settlement,
    shared_expense,
    transfer,
    untracked_money,
)

BANK = account("Bank", 0)
CASH = account("Cash", 0)
REVOLUT = account("Revolut", 0, is_closed=True)


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            income(BANK, amount=240_000, note="salary november"),
            "Income €2,400.00 into Bank\n24 Nov 2025\nNote: salary november",
            id="with a note",
        ),
        pytest.param(
            income(BANK, amount=5000, happened_at="2026-03-02T11:00:00Z"),
            "Income €50.00 into Bank\n2 Mar 2026",
            id="without a note",
        ),
        pytest.param(
            income(REVOLUT, amount=5000),
            "Income €50.00 into Revolut (closed)\n24 Nov 2025",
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
            "Expense €36.90 for Eating out at Pizza Hut from Bank\n24 Nov 2025\nNote: with Ben",
            id="every field",
        ),
        pytest.param(
            expense("Groceries", BANK, amount=1200),
            "Expense €12.00 for Groceries from Bank\n24 Nov 2025",
            id="no merchant and no note",
        ),
        pytest.param(
            expense("Groceries", REVOLUT, amount=1200),
            "Expense €12.00 for Groceries from Revolut (closed)\n24 Nov 2025",
            id="closed account",
        ),
        pytest.param(
            expense("Groceries", untracked_money(0), amount=1200, note="milk"),
            "Expense €12.00 for Groceries from Untracked money\n24 Nov 2025\nNote: milk\n"
            "From Untracked money. Add your Accounts with /account new.",
            id="untracked money",
        ),
        pytest.param(
            expense("Groceries", None, amount=1200),
            "Expense €12.00 for Groceries\n24 Nov 2025",
            id="no account of the sender",
        ),
    ],
)
def test_the_receipt_of_an_expense(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text


def test_equal_shares_take_one_line() -> None:
    item = shared_expense(
        "Groceries",
        {"Ana": 1230, "Ben": 1230, "Cara": 1230},
        paid_from=BANK,
        merchant="Lidl",
        note="for the party",
    )

    assert write_receipt(Transaction.model_validate(item)) == (
        "Expense €36.90 for Groceries at Lidl from Bank\n"
        "Group: Flat 3B\n"
        "Paid by Ana\n"
        "€12.30 each: Ana, Ben, Cara\n"
        "24 Nov 2025\n"
        "Note: for the party"
    )


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            shared_expense("Groceries", {"Ana": 2000, "Ben": 1690}, paid_from=BANK),
            "Expense €36.90 for Groceries from Bank\nGroup: Flat 3B\nPaid by Ana\n"
            "€20.00: Ana\n€16.90: Ben\n24 Nov 2025",
            id="different shares",
        ),
        pytest.param(
            shared_expense("Rent", {"Ana": 333, "Ben": 334, "Cara": 333}, paid_from=BANK),
            "Expense €10.00 for Rent from Bank\nGroup: Flat 3B\nPaid by Ana\n"
            "€3.33 each: Ana, Cara\n€3.34: Ben\n24 Nov 2025",
            id="a leftover cent",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ben": 400, "Cara": 400}, paid_from=BANK),
            "Expense €8.00 for Groceries from Bank\nGroup: Flat 3B\nPaid by Ana\n"
            "€4.00 each: Ben, Cara\n24 Nov 2025",
            id="a payer with no share",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ana": 800}, paid_from=BANK),
            "Expense €8.00 for Groceries from Bank\nGroup: Flat 3B\nPaid by Ana\n"
            "€8.00: Ana\n24 Nov 2025",
            id="one share",
        ),
        pytest.param(
            shared_expense("Groceries", {"Ana": 400, "Ben": 400}, payer="Ben"),
            "Expense €8.00 for Groceries\nGroup: Flat 3B\nPaid by Ben\n"
            "€4.00 each: Ana, Ben\n24 Nov 2025",
            id="another payer, whose account stays out",
        ),
        pytest.param(
            shared_expense(
                "Groceries", {"Ana": 400, "Ben": 400}, paid_from=untracked_money(0), note="milk"
            ),
            "Expense €8.00 for Groceries from Untracked money\nGroup: Flat 3B\nPaid by Ana\n"
            "€4.00 each: Ana, Ben\n24 Nov 2025\nNote: milk\n"
            "From Untracked money. Add your Accounts with /account new.",
            id="untracked money",
        ),
    ],
)
def test_the_receipt_of_an_expense_in_a_group(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text


def test_the_receipt_for_a_group_chat_shows_no_account_and_no_group() -> None:
    shares = {"Ana": 1230, "Ben": 1230, "Cara": 1230}
    item = shared_expense(
        "Groceries", shares, paid_from=BANK, merchant="Lidl", note="for the party"
    )

    assert write_receipt(Transaction.model_validate(item), for_group_chat=True) == (
        "Expense €36.90 for Groceries at Lidl\n"
        "Paid by Ana\n"
        "€12.30 each: Ana, Ben, Cara\n"
        "24 Nov 2025\n"
        "Note: for the party"
    )


@pytest.mark.parametrize(
    ("item", "private", "in_group_chat"),
    [
        pytest.param(
            loan("Ana", "Ben", own_account=BANK, note="for the deposit"),
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Bank\n24 Nov 2025\n"
            "Note: for the deposit",
            "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025\nNote: for the deposit",
            id="the reader lent, with a note",
        ),
        pytest.param(
            loan("Ana", "Ben", amount=123_450, recorded_by="Ben", own_account=REVOLUT),
            "Loan €1,234.50\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Revolut (closed)\n"
            "24 Nov 2025",
            "Loan €1,234.50\nLent by Ana to Ben\n24 Nov 2025",
            id="the reader borrowed, into an account that is closed now",
        ),
        pytest.param(
            loan("Ana", "Ben", own_account=untracked_money(0), note="for the deposit"),
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Untracked money\n"
            "24 Nov 2025\nNote: for the deposit\nAdd your Accounts with /account new.",
            "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025\nNote: for the deposit",
            id="untracked money",
        ),
        pytest.param(
            loan("Ana", "Ben") | {"my_account": None},
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\n24 Nov 2025",
            "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025",
            id="another member reads it",
        ),
    ],
)
def test_the_receipt_of_a_loan(item: dict[str, object], private: str, in_group_chat: str) -> None:
    transaction = Transaction.model_validate(item)

    assert write_receipt(transaction) == private
    assert write_receipt(transaction, for_group_chat=True) == in_group_chat


@pytest.mark.parametrize(
    ("item", "private", "in_group_chat"),
    [
        pytest.param(
            settlement("Ana", "Ben", amount=2340, own_account=BANK, note="for the party"),
            "Settlement €23.40\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Shared balance\n"
            "Your Account: Bank\n24 Nov 2025\nNote: for the party",
            "Settlement €23.40\nPaid by Ana to Ben\nAgainst the Shared balance\n24 Nov 2025\n"
            "Note: for the party",
            id="against the shared balance, with a note",
        ),
        pytest.param(
            settlement("Ana", "Ben", balance="loan", recorded_by="Ben", own_account=REVOLUT),
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Loan balance\n"
            "Your Account: Revolut (closed)\n24 Nov 2025",
            "Settlement €50.00\nPaid by Ana to Ben\nAgainst the Loan balance\n24 Nov 2025",
            id="against the loan balance, with an account that is closed now",
        ),
        pytest.param(
            settlement("Ana", "Ben"),
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Shared balance\n"
            "Your Account: Untracked money\n24 Nov 2025\nAdd your Accounts with /account new.",
            "Settlement €50.00\nPaid by Ana to Ben\nAgainst the Shared balance\n24 Nov 2025",
            id="untracked money",
        ),
        pytest.param(
            settlement("Ana", "Ben") | {"my_account": None},
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Shared balance\n"
            "24 Nov 2025",
            "Settlement €50.00\nPaid by Ana to Ben\nAgainst the Shared balance\n24 Nov 2025",
            id="another member reads it",
        ),
    ],
)
def test_the_receipt_of_a_settlement(
    item: dict[str, object], private: str, in_group_chat: str
) -> None:
    transaction = Transaction.model_validate(item)

    assert write_receipt(transaction) == private
    assert write_receipt(transaction, for_group_chat=True) == in_group_chat


@pytest.mark.parametrize("item", [income(BANK), transfer(BANK, CASH)], ids=["income", "transfer"])
def test_a_kind_that_is_all_about_accounts_has_no_receipt_for_a_group_chat(
    item: dict[str, object],
) -> None:
    with pytest.raises(NotImplementedError):
        write_receipt(Transaction.model_validate(item), for_group_chat=True)


def test_a_merchant_of_200_characters_is_not_shortened() -> None:
    merchant = "x" * 200

    receipt = write_receipt(Transaction.model_validate(expense("Rent", BANK, merchant=merchant)))

    assert receipt == f"Expense €50.00 for Rent at {merchant} from Bank\n24 Nov 2025"


def test_the_longest_receipt_fits_in_one_message() -> None:
    """Telegram counts UTF-16 code units, and an emoji has two."""
    emoji = "\N{MONEY BAG}"
    item = expense(
        emoji * 32,
        account(emoji * 64, 0, is_closed=True),
        amount=99_999_999_999,
        # The longest that a message has room for.
        merchant=emoji * 2048,
        note=emoji * 200,
    )

    receipt = write_receipt(Transaction.model_validate(item))

    assert sizeof(receipt) <= 4096
    assert receipt == (
        f"Expense €999,999,999.99 for {emoji * 32} at {emoji * 100}… from {emoji * 64} (closed)\n"
        f"24 Nov 2025\nNote: {emoji * 200}"
    )


# A letter that has two UTF-16 code units. A name needs a letter or a digit.
WIDE = "\N{MATHEMATICAL BOLD SMALL A}"
# 50 names of 64 characters.
LONGEST_NAMES = [f"{WIDE * 62}{number:02}" for number in range(50)]


@pytest.mark.parametrize(
    "shares",
    [
        pytest.param(dict.fromkeys(LONGEST_NAMES, 1_999_999_999), id="equal shares"),
        pytest.param(
            {name: 1_900_000_000 + place for place, name in enumerate(LONGEST_NAMES)},
            id="different shares",
        ),
    ],
)
def test_a_long_list_of_shares_is_cut_so_that_the_receipt_fits_in_one_message(
    shares: dict[str, int],
) -> None:
    note = "\N{MONEY BAG}" * 200
    item = shared_expense(
        WIDE * 32,
        shares,
        payer=LONGEST_NAMES[0],
        paid_from=untracked_money(0) | {"name": WIDE * 64},
        group_name=WIDE * 64,
        merchant="\N{MONEY BAG}" * 2048,
        note=note,
    )

    receipt = write_receipt(Transaction.model_validate(item))

    # One more name has 126 code units, and its line has at most 20 others.
    assert 4096 - 146 < sizeof(receipt) <= 4096
    before, _, after = receipt.partition("\nand ")
    listed = before.partition(f"\nPaid by {LONGEST_NAMES[0]}\n")[2]
    shown = [name for name in LONGEST_NAMES if name in listed]
    assert shown == LONGEST_NAMES[: len(shown)]
    assert after == (
        f"{50 - len(shown)} more\n24 Nov 2025\nNote: {note}\n"
        "From Untracked money. Add your Accounts with /account new."
    )


def test_fifty_short_names_are_all_in_the_receipt() -> None:
    names = [f"Member {number}" for number in range(50)]
    item = shared_expense("Groceries", dict.fromkeys(names, 100), payer="Member 0")

    receipt = write_receipt(Transaction.model_validate(item))

    assert f"\n€1.00 each: {', '.join(names)}\n24 Nov 2025" in receipt


@pytest.mark.parametrize(
    ("item", "text"),
    [
        pytest.param(
            transfer(BANK, CASH, amount=20_000, note="for the market"),
            "Transfer €200.00 from Bank to Cash\n24 Nov 2025\nNote: for the market",
            id="with a note",
        ),
        pytest.param(
            transfer(CASH, BANK, amount=123_450, happened_at="2026-03-02T11:00:00Z"),
            "Transfer €1,234.50 from Cash to Bank\n2 Mar 2026",
            id="without a note",
        ),
        pytest.param(
            transfer(REVOLUT, CASH, amount=5000),
            "Transfer €50.00 from Revolut (closed) to Cash\n24 Nov 2025",
            id="from a closed account",
        ),
        pytest.param(
            transfer(BANK, REVOLUT, amount=5000),
            "Transfer €50.00 from Bank to Revolut (closed)\n24 Nov 2025",
            id="to a closed account",
        ),
    ],
)
def test_the_receipt_of_a_transfer(item: dict[str, object], text: str) -> None:
    assert write_receipt(Transaction.model_validate(item)) == text
