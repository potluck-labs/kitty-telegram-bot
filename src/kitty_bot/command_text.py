"""The text of a command, in which each tap-to-mention is one name.

Telegram names a person without a username by a `text_mention` entity on plain text, and that name
can have a space, a comma, a colon, or an equals sign in it. So one mark stands in for the whole
name until the parser has cut the text into its parts.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Self

from aiogram.enums import MessageEntityType
from aiogram.types import MessageEntity

from kitty_bot.utf16 import index_of_unit

# Unicode gives these characters no meaning, so to a parser a mark is no space, letter, or digit.
# There are more of them than a message has characters.
_PRIVATE_USE = range(0xE000, 0xF900)


@dataclass(frozen=True, repr=False)
class CommandText:
    """The text after the command word, or a part of it.

    It holds personal data, so `repr` shows none of it.
    """

    # Has a mark in the place of each tap-to-mention.
    marked: str
    # The name behind each mark, by the code point of the mark, as `str.translate` wants it.
    _names: Mapping[int, str] = field(default_factory=dict)

    @classmethod
    def after(cls, start: int, text: str, entities: Iterable[MessageEntity]) -> Self:
        """Read a text from `start` on. The place of an entity counts from the start of the text."""
        unused = (code for code in _PRIVATE_USE if chr(code) not in text)
        mentions = [each for each in entities if each.type == MessageEntityType.TEXT_MENTION]
        names: dict[int, str] = {}
        marked = ""
        done = start
        for mention in sorted(mentions, key=lambda each: each.offset):
            first = index_of_unit(text, mention.offset)
            end = index_of_unit(text, mention.offset + mention.length)
            # An app can also put a mention on the command word, and that one names nobody.
            if first < done:
                continue
            mark = next(unused)
            names[mark] = text[first:end]
            marked += text[done:first] + chr(mark)
            done = end
        return cls(marked + text[done:], names)

    @property
    def typed(self) -> str:
        """The text as the person sent it."""
        return self.with_names(self.marked)

    def with_names(self, part: str) -> str:
        """Put the names back into a part of the marked text."""
        return part.translate(self._names)

    def part(self, marked: str) -> Self:
        """Make a text of a part of the marked text, for a reader that cuts it further."""
        return replace(self, marked=marked)
