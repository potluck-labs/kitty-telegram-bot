"""The answer in a group chat to a command that works only in the private chat."""

from typing import Any

from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.group_chats import private_chat_button

REPLY = "This command works only in our private chat. Nothing was recorded."


async def point_to_private_chat(call: CommandCall[Any]) -> Reply:
    """Reply with a button to the private chat. The group sees nothing about the sender's money."""
    return Reply(REPLY, await private_chat_button(call.bot, "Open private chat"))
