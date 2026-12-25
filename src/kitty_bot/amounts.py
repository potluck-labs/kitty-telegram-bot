"""Reads an amount typed in a command into integer cents, and shows cents to people."""

import re
from dataclasses import dataclass, field
from enum import StrEnum

# With two decimals, this gives the contract's limit of €999,999,999.99.
_MOST_EURO_DIGITS = 9

# One € at either end. A minus may stand before the first one, as in `-€320`.
_EURO_SIGN = re.compile(r"\A([-\N{MINUS SIGN}]?)€|€\Z")
_AMOUNT = re.compile(r"([-\N{MINUS SIGN}]?)([0-9]+)(?:[.,]([0-9]{1,2}))?")
_WITH_THOUSANDS_SEPARATORS = re.compile(
    r"[-\N{MINUS SIGN}]?[1-9][0-9]{0,2}(?:[.,][0-9]{3})+(?:[.,][0-9]{1,2})?"
)


class AmountProblemKind(StrEnum):
    NOT_AN_AMOUNT = "not_an_amount"
    # Three digits after a mark, as in `1,000`. `36.901` has the same form, so it counts too.
    THOUSANDS_SEPARATOR = "thousands_separator"
    TOO_LARGE = "too_large"
    NOT_POSITIVE = "not_positive"


@dataclass(frozen=True)
class AmountProblem:
    """Why the bot can't use an amount. `repr` leaves the input out, so no log line shows it."""

    kind: AmountProblemKind
    input: str = field(repr=False)


def read_transaction_amount(text: str) -> int | AmountProblem:
    """Read the amount of a Transaction, which must be above zero."""
    cents = _read_cents(text)
    if isinstance(cents, int) and cents <= 0:
        return AmountProblem(AmountProblemKind.NOT_POSITIVE, text)
    return cents


def read_opening_balance(text: str) -> int | AmountProblem:
    """Read the opening balance of an Account. It is the only amount that may be zero or below."""
    return _read_cents(text)


def format_cents(cents: int) -> str:
    """Show an amount the way every reply does, such as `€2,400.00`. A minus is the real sign."""
    minus = "\N{MINUS SIGN}" if cents < 0 else ""
    euros, decimals = divmod(abs(cents), 100)
    return f"{minus}€{euros:,}.{decimals:02}"


def type_cents(cents: int) -> str:
    """Write an amount above zero the way a command needs it, such as `40` or `1234.50`."""
    euros, decimals = divmod(cents, 100)
    return f"{euros}.{decimals:02}" if decimals else f"{euros}"


def _read_cents(text: str) -> int | AmountProblem:
    number = _EURO_SIGN.sub(r"\1", text, count=1)
    match = _AMOUNT.fullmatch(number)
    if match is None:
        if _WITH_THOUSANDS_SEPARATORS.fullmatch(number):
            return AmountProblem(AmountProblemKind.THOUSANDS_SEPARATOR, text)
        return AmountProblem(AmountProblemKind.NOT_AN_AMOUNT, text)
    minus, euros, decimals = match.groups(default="")
    if len(euros) > _MOST_EURO_DIGITS:
        return AmountProblem(AmountProblemKind.TOO_LARGE, text)
    cents = int(euros + decimals.ljust(2, "0"))
    return -cents if minus else cents
