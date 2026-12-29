"""The text of a command, in which each tap-to-mention is one name.

Telegram names a person without a username by a `text_mention` entity on plain text, and that name
can have a space, a comma, a colon, or an equals sign in it. So one mark stands in for the whole
name until the parser has cut the text into its parts.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Self

from aiogram.enums import MessageEntityType
from aiogram.types import MessageEntity

from kitty_bot.utf16 import first_units

# Unicode gives these characters no meaning, so to a parser a mark is no space, letter, or digit.
# There are more of them than a message has characters.
_PRIVATE_USE = range(0xE000, 0xF900)


@dataclass(frozen=True, repr=False)
class CommandText:
    """The text after the command word. It holds personal data, so `repr` shows none of it."""

    # Has a mark in the place of each tap-to-mention.
    marked: str
    # The name behind each mark, by the code point of the mark, as `str.translate` wants it.
    _names: Mapping[int, str] = field(default_factory=dict)

    @classmethod
    def of(cls, text: str, entities: Iterable[MessageEntity], start: int) -> Self:
        """Read a text from `start` on. The place of an entity counts from the start of the text."""
        unused = (code for code in _PRIVATE_USE if chr(code) not in text)
        names: dict[int, str] = {}
        marked = ""
        for entity in entities:
            if entity.type != MessageEntityType.TEXT_MENTION:
                continue
            # Telegram counts in UTF-16 code units, and Python in code points.
            first = len(first_units(text, entity.offset))
            end = len(first_units(text, entity.offset + entity.length))
            if first < start:
                continue
            mark = next(unused)
            names[mark] = text[first:end]
            marked += text[start:first] + chr(mark)
            start = end
        return cls(marked + text[start:], names)

    def with_names(self, part: str) -> str:
        """Put the names back into a part of the marked text."""
        return part.translate(self._names)
