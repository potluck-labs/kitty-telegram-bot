"""What the bot makes of an amount typed in a command, and how it shows an amount."""

import pytest

from kitty_bot.amounts import (
    AmountProblem,
    AmountProblemKind,
    format_cents,
    read_opening_balance,
    read_transaction_amount,
)


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("36.90", 3690),
        ("36,90", 3690),
        ("36.9", 3690),
        ("36", 3600),
        ("€36.90", 3690),
        ("36.90€", 3690),
        ("0.05", 5),
        ("999999999.99", 99_999_999_999),
    ],
)
def test_a_transaction_amount_becomes_integer_cents(text: str, cents: int) -> None:
    amount = read_transaction_amount(text)

    assert amount == cents
    assert type(amount) is int


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("1,000", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("1.000", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("€1,000", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("1.000,50", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("1,000,000", AmountProblemKind.THOUSANDS_SEPARATOR),
        # Nobody can tell this from 36901 with a separator.
        ("36.901", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("0.500", AmountProblemKind.NOT_AN_AMOUNT),
        ("1234.567", AmountProblemKind.NOT_AN_AMOUNT),
        ("abc", AmountProblemKind.NOT_AN_AMOUNT),
        ("", AmountProblemKind.NOT_AN_AMOUNT),
        ("€", AmountProblemKind.NOT_AN_AMOUNT),
        ("36.", AmountProblemKind.NOT_AN_AMOUNT),
        (".50", AmountProblemKind.NOT_AN_AMOUNT),
        ("€36€", AmountProblemKind.NOT_AN_AMOUNT),
        ("36€90", AmountProblemKind.NOT_AN_AMOUNT),
        ("36\n", AmountProblemKind.NOT_AN_AMOUNT),
        ("٣٦", AmountProblemKind.NOT_AN_AMOUNT),
        ("1234567890", AmountProblemKind.TOO_LARGE),
        ("1234567890.50", AmountProblemKind.TOO_LARGE),
        ("0", AmountProblemKind.NOT_POSITIVE),
        ("0.00", AmountProblemKind.NOT_POSITIVE),
        ("-5", AmountProblemKind.NOT_POSITIVE),
        ("\N{MINUS SIGN}5", AmountProblemKind.NOT_POSITIVE),
    ],
)
def test_a_wrong_transaction_amount_is_a_problem_with_its_input(
    text: str, kind: AmountProblemKind
) -> None:
    assert read_transaction_amount(text) == AmountProblem(kind, text)


@pytest.mark.parametrize(
    ("text", "cents"),
    [
        ("150", 15000),
        ("0", 0),
        ("-320", -32000),
        ("\N{MINUS SIGN}320", -32000),
        ("-0,05", -5),
        ("-€320", -32000),
        ("€-320", -32000),
        ("\N{MINUS SIGN}320.00€", -32000),
        ("-999999999.99", -99_999_999_999),
    ],
)
def test_an_opening_balance_may_be_zero_or_below(text: str, cents: int) -> None:
    amount = read_opening_balance(text)

    assert amount == cents
    assert type(amount) is int


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("-1,000", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("-€1.000", AmountProblemKind.THOUSANDS_SEPARATOR),
        ("-1234567890", AmountProblemKind.TOO_LARGE),
        ("--320", AmountProblemKind.NOT_AN_AMOUNT),
        ("320-", AmountProblemKind.NOT_AN_AMOUNT),
        ("-", AmountProblemKind.NOT_AN_AMOUNT),
    ],
)
def test_a_wrong_opening_balance_is_a_problem_with_its_input(
    text: str, kind: AmountProblemKind
) -> None:
    assert read_opening_balance(text) == AmountProblem(kind, text)


def test_the_repr_of_a_problem_leaves_out_what_was_typed() -> None:
    assert "1,000" not in repr(read_transaction_amount("1,000"))


@pytest.mark.parametrize(
    ("cents", "shown"),
    [
        (3690, "€36.90"),
        (240_000, "€2,400.00"),
        (-32_000, "\N{MINUS SIGN}€320.00"),
        (0, "€0.00"),
        (5, "€0.05"),
        (-450, "\N{MINUS SIGN}€4.50"),
        (99_999_999_999, "€999,999,999.99"),
        # A balance has no limit, and a float would round this one.
        (900_719_925_474_099_301, "€9,007,199,254,740,993.01"),
    ],
)
def test_an_amount_is_shown_in_euros(cents: int, shown: str) -> None:
    assert format_cents(cents) == shown
