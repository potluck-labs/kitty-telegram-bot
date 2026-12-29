"""Reads `split:` into the Members it names and their numbers. It never looks up a name."""

import re
from collections.abc import Callable

from kitty_bot.amounts import AmountProblem, read_transaction_amount
from kitty_bot.drafts import DraftProblem, SplitDraft, SplitKind, SplitProblemKind
from kitty_bot.match_key import username_key

# A whole number from 1 to 100.
_PERCENT = re.compile(r"(100|[1-9][0-9]?)%")


def read_split(
    marked: str, amount: int | None, with_names: Callable[[str], str]
) -> SplitDraft | list[DraftProblem]:
    """Read one of the three forms: `@ana,@ben`, `@ana=20,@ben=16.90`, or `@ana=60%,@ben=40%`.

    `amount` is that of the Expense, which exact amounts must add up to. Without it, nothing
    checks their sum.

    `marked` has a mark for each tap-to-mention, and `with_names` puts the names back into a part.
    """
    text = with_names(marked)
    parts = [part.partition("=") for part in _split_at_commas(marked)]
    members = tuple(with_names(name.strip()) for name, _, _ in parts)
    typed_numbers = [with_names(number.strip()) for _, equals, number in parts if equals]
    if not all(members) or not all(typed_numbers) or len(typed_numbers) not in (0, len(members)):
        return [DraftProblem(kind=SplitProblemKind.UNCLEAR, input=text)]
    percentages = [number for number in typed_numbers if number.endswith("%")]
    if percentages and len(percentages) < len(typed_numbers):
        return [DraftProblem(kind=SplitProblemKind.MIXED, input=text)]

    problems = _listed_twice(members)
    numbers: list[int] = []
    for typed in typed_numbers:
        number = _read_percent(typed) if percentages else _read_amount(typed)
        if isinstance(number, DraftProblem):
            problems.append(number)
        else:
            numbers.append(number)
    if problems:
        return problems

    if not numbers:
        return SplitDraft(kind=SplitKind.EQUAL, members=members)
    total = 100 if percentages else amount
    if total is not None and sum(numbers) != total:
        return [DraftProblem(kind=SplitProblemKind.DOES_NOT_ADD_UP, input=text)]
    kind = SplitKind.PERCENT if percentages else SplitKind.EXACT
    return SplitDraft(kind=kind, members=members, numbers=tuple(numbers))


def _split_at_commas(text: str) -> list[str]:
    """Give the part of each Member. A comma inside a number, as in `@ben=16,90`, splits nothing."""
    parts: list[str] = []
    for part in text.split(","):
        if parts and "=" in parts[-1] and "=" not in part and part[:1].isdecimal():
            parts[-1] += f",{part}"
        else:
            parts.append(part)
    return parts


def _listed_twice(members: tuple[str, ...]) -> list[DraftProblem]:
    """Find the names typed twice. Two different names can still mean one Member."""
    seen: set[str] = set()
    problems: list[DraftProblem] = []
    for name in members:
        key = username_key(name)
        if key in seen:
            problems.append(DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input=name))
        seen.add(key)
    return problems


def _read_amount(typed: str) -> int | DraftProblem:
    cents = read_transaction_amount(typed)
    return DraftProblem.of(cents) if isinstance(cents, AmountProblem) else cents


def _read_percent(typed: str) -> int | DraftProblem:
    match = _PERCENT.fullmatch(typed)
    if match is None:
        return DraftProblem(kind=SplitProblemKind.INVALID_PERCENT, input=typed)
    return int(match[1])
