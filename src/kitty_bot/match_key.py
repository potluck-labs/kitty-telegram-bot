"""Turns a name into the key that the bot and the backend compare names by, or into one word."""

import re
import unicodedata

# The accents of Latin, Greek, and Cyrillic letters. Marks of other scripts change the meaning.
_COMBINING_DIACRITICAL_MARKS = re.compile(r"[\u0300-\u036f]")
_FINAL_SIGMA = "\N{GREEK SMALL LETTER FINAL SIGMA}"
_SIGMA = "\N{GREEK SMALL LETTER SIGMA}"


def match_key(name: str) -> str:
    """Give the match key of a name, by the steps under "Name matching" in the contract.

    Two names match when their keys are equal. An empty key means no letter or digit.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    without_accents = _COMBINING_DIACRITICAL_MARKS.sub("", decomposed)
    # `str.lower()` picks the final sigma by the characters around it, so without this step a
    # hyphen after a sigma would change the key.
    lowered = without_accents.lower().replace(_FINAL_SIGMA, _SIGMA)
    kept = "".join(char for char in lowered if _is_kept_in_key(char))
    return unicodedata.normalize("NFC", kept)


def username_key(username: str) -> str:
    """Give the form that Usernames are compared by, without the `@` and in lower case."""
    return username.removeprefix("@").lower()


def as_one_word(name: str) -> str:
    """Write a name the way a command needs it, such as `credit-card` for "Credit card".

    The word has the same match key as the name.
    """
    # NFKC turns a sign such as `№` into its letters, as the match key does, and keeps accents.
    lowered = unicodedata.normalize("NFKC", name).lower()
    return "-".join("".join(char if _is_kept_in_key(char) else " " for char in lowered).split())


def _is_kept_in_key(char: str) -> bool:
    """Say if a character is a letter, a number, or a mark. A key has no others."""
    return unicodedata.category(char)[0] in "LNM"
