"""Writes the message of a Notification from its `data` alone (ADR 0005)."""

from kitty_bot.channel_api.models import (
    Notification,
    NotificationChatLinked,
    NotificationChatUnlinked,
    NotificationGroupRenamed,
    NotificationMemberJoined,
    Reason,
)

GENERIC_MESSAGE = "Something happened in Kitty that I can't show you yet."


def write_message(content: Notification) -> str | None:
    """Give the message, or `None` for a type that has no message here yet."""
    match content.root:
        case NotificationMemberJoined(data=data):
            return f"{data.member.name} joined {data.group.name}"
        case NotificationGroupRenamed(data=data):
            return f"{data.renamed_by.name} renamed {data.old_name} to {data.new_name}."
        case NotificationChatLinked(data=data):
            return f"{data.linked_by.name} linked this chat to {data.group.name}."
        case NotificationChatUnlinked(data=data) if data.reason is Reason.last_member_left:
            return (
                f"The last User left {data.group.name}, so the Group has ended."
                " This chat is no longer linked to it."
            )
        case NotificationChatUnlinked(data=data) if data.unlinked_by is not None:
            return (
                f"{data.unlinked_by.name} unlinked this chat from {data.group.name}."
                " The Group and its Transactions stay."
            )
        case NotificationChatUnlinked(data=data):
            # Someone removed the bot from the chat. `/start` there would make a second Group, so
            # the message names `/group link`.
            return (
                f"Kitty was removed from the chat {data.chat_title}, so it no longer records for"
                f" {data.group.name}. The Group stays."
                " To link it to a chat again, send /group link."
            )
        case _:
            return None
