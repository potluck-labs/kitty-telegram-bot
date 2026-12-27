"""Cuts a text to a length that Telegram allows. Telegram counts in UTF-16 code units."""

# The longest text of one message.
MOST_MESSAGE_UNITS = 4096


def first_units(text: str, units: int) -> str:
    """Give the start of a text, at most this long."""
    # `ignore` drops half an emoji at the end.
    return text.encode("utf-16-le")[: units * 2].decode("utf-16-le", "ignore")


def cut(text: str, units: int) -> str:
    """Give a text that is short enough as it is. Cut a longer one, and end it with an ellipsis."""
    start = first_units(text, units)
    return text if start == text else f"{start}…"
