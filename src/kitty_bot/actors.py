"""Names the sender of an update to the backend."""

from aiogram.types import User

from kitty_bot.backend import Actor


def actor_of(sender: User) -> Actor:
    """Name the sender, for a User request. A handler gets them as `event_from_user`."""
    return Actor(channel_user_id=str(sender.id), username=sender.username)
