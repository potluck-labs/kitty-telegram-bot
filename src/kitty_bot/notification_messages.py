"""Writes the message of a Notification from its `data` alone (ADR 0005)."""

from kitty_bot.channel_api.models import (
    Notification,
    NotificationChatLinked,
    NotificationGroupRenamed,
    NotificationMemberJoined,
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
        case _:
            return None
