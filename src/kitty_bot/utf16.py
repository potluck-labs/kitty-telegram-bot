"""Measures a text the way Telegram does, in UTF-16 code units.

It cuts a text to a length that Telegram allows, and finds the place that an entity gives.
"""

from bisect import bisect_right
from collections.abc import Callable, Sequence

from aiogram.utils.formatting import sizeof

# The longest text of one message.
MOST_MESSAGE_UNITS = 4096


def first_units(text: str, units: int) -> str:
    """Give the start of a text, at most this long."""
    # `ignore` drops half an emoji at the end.
    return text.encode("utf-16-le")[: units * 2].decode("utf-16-le", "ignore")


def index_of_unit(text: str, unit: int) -> int:
    """Turn a place in a text that Telegram gives into the index of a Python string."""
    return len(first_units(text, unit))


def cut(text: str, units: int) -> str:
    """Give a text that is short enough as it is. Cut a longer one, and end it with an ellipsis."""
    start = first_units(text, units)
    return text if start == text else f"{start}…"


def cut_list[T](items: Sequence[T], write: Callable[[Sequence[T]], list[str]], units: int) -> str:
    """Write a list in at most this many units, and say how many items it leaves out.

    `write` gives the lines of the first items. More items must never make them shorter.
    """

    def first(shown: int) -> str:
        left_out = len(items) - shown
        return "\n".join([*write(items[:shown]), *([f"and {left_out} more"] if left_out else [])])

    everything = first(len(items))
    if sizeof(everything) <= units:
        return everything
    # A Group of 50 can have thousands of balances, so this doesn't try every length.
    return first(bisect_right(range(1, len(items)), units, key=lambda n: sizeof(first(n))))
