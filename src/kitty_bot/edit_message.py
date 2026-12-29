"""The message that the Edit button sends: a command to copy, and a reference on the last line.

The bot stores nothing between the tap and the reply. The reference says which revision a reply
edits, how many Members the Group had, and which message has the receipt.
"""

import re
from dataclasses import dataclass

from aiogram.enums import MessageEntityType
from aiogram.types import ForceReply, Message, User
from aiogram.utils.formatting import Code, Text, TextMention, sizeof

from kitty_bot.channel_api.models import Id
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.receipt_messages import ReceiptMessage
from kitty_bot.transaction_buttons import read_revision, read_short_id, write_short_id
from kitty_bot.utf16 import MOST_MESSAGE_UNITS

# No Telegram id has more than 16 digits.
_REFERENCE = re.compile(
    r"Reference: ([^:]+):([0-9]{1,19}):([1-9][0-9]{0,8}):(-?[1-9][0-9]{0,15}):([1-9][0-9]{0,15})"
)


@dataclass(frozen=True, repr=False)
class EditReference:
    """What a reply edits. The chat id is personal data, so `repr` shows none of it."""

    transaction_id: Id
    # The one that the command was written from.
    revision: int
    # How many Members the Group had then. A command without `split:` means all of them.
    member_count: int
    # The receipt. After a group chat became a supergroup, only its old chat id finds an old one.
    chat_id: int
    message_id: int

    def write(self) -> str:
        """Write the last line of the message."""
        numbers = f"{self.revision}:{self.member_count}:{self.chat_id}:{self.message_id}"
        return f"Reference: {write_short_id(self.transaction_id)}:{numbers}"


def read_reference(message: Message) -> EditReference | None:
    """Read the reference from the message that this one replies to.

    It counts only in a message that this bot sent, and only on the last line. A Merchant or a Note
    above it can look like one. The last line of a receipt can be a Note too, so the message must
    also have a command to copy, and no receipt has one.
    """
    asked = message.reply_to_message
    if asked is None or asked.from_user is None or message.bot is None:
        return None
    if asked.from_user.id != message.bot.id:
        return None
    if not any(entity.type == MessageEntityType.CODE for entity in asked.entities or ()):
        return None
    match = _REFERENCE.fullmatch((asked.text or "").rpartition("\n")[2])
    if match is None:
        return None
    try:
        reference = EditReference(
            read_short_id(match[1]),
            read_revision(match[2]),
            int(match[3]),
            int(match[4]),
            int(match[5]),
        )
    except ValueError:
        return None
    # A group chat can have a new id by now, but its receipt was never in a private chat.
    in_same_kind = (
        reference.chat_id < 0 if is_in_group_chat(message) else reference.chat_id == message.chat.id
    )
    return reference if in_same_kind else None


async def send_command_to_copy(
    receipt: ReceiptMessage, person: User, command: str, reference: EditReference
) -> None:
    """Send the message to the chat of the receipt, and open a reply box for this person only.

    Telegram opens a selective box for the people that the text mentions. A Username inside the
    command mentions nobody, because the command is a `code` entity.
    """
    text, entities = _message(person, command, reference).render()
    await receipt.send_new_message(text, ForceReply(selective=True), entities)


def fits(person: User, command: str, reference: EditReference) -> bool:
    """Say if the message is short enough for Telegram."""
    text, _ = _message(person, command, reference).render()
    return sizeof(text) <= MOST_MESSAGE_UNITS


def _message(person: User, command: str, reference: EditReference) -> Text:
    mention = (
        f"@{person.username}" if person.username else TextMention(person.first_name, user=person)
    )
    return Text(
        mention,
        ", copy this command, change it, and send it as a reply to this message:\n\n",
        Code(command),
        f"\n\n{reference.write()}",
    )
