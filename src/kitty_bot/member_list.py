"""Writes the Members of a Group as one message, for `/group` and `/member`."""

from collections.abc import Callable

from aiogram.utils.formatting import sizeof

from kitty_bot.channel_api.models import DirectoryGroup, DirectoryMember, Group, GroupMember, Id
from kitty_bot.utf16 import MOST_MESSAGE_UNITS, cut

# From the contract, with the Placeholder Members.
MOST_MEMBERS = 50

# With `MOST_MEMBERS`, longer names than this can make a message too long.
_MOST_NAME_UNITS = 40


def fit_names_in_message(write: Callable[[int], str]) -> str:
    """Write a text about a Group as one message. Names are cut only when it would be too long.

    `write` gets how many UTF-16 code units a name can have.
    """
    text = write(MOST_MESSAGE_UNITS)
    return text if sizeof(text) <= MOST_MESSAGE_UNITS else write(_MOST_NAME_UNITS)


def list_members(
    group: Group | DirectoryGroup, most_name_units: int, *, owner_id: Id | None = None
) -> str:
    """List the Members under the name of the Group. Only `/group` knows who the Group owner is."""

    def mark(member: GroupMember | DirectoryMember) -> str:
        if member.id == owner_id:
            return " (Group owner)"
        return " (Placeholder Member)" if member.is_placeholder else ""

    members = [f"{cut(member.name, most_name_units)}{mark(member)}" for member in group.members]
    return "\n".join([cut(group.name, most_name_units), "", *members])
