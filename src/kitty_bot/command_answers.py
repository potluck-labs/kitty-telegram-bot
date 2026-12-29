"""The path from a command to the answer that the bot sends.

It answers a command that has problems, and one whose handler lets a BackendError through. An edit
reply is a command too, and `edit_reply.py` sends its answer with the functions here.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from aiogram import Bot, Router
from aiogram.exceptions import AiogramError
from aiogram.types import Message, User

from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.command_list import Chats, Command, Handler, read_command
from kitty_bot.drafts import CommandDraft
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.privacy_notice import BACKEND_FAILED
from kitty_bot.private_only import point_to_private_chat
from kitty_bot.transaction_buttons import receipt_buttons
from kitty_bot.usage import CommandUsage

logger = logging.getLogger(__name__)

GROUP_ONLY = "This command works only in a group chat."


def commands_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(answer_command, read_command)
    return router


async def answer_command(
    message: Message,
    draft: CommandDraft,
    command: Command,
    chat: Chats,
    bot: Bot,
    event_from_user: User,
    backend: BackendClient,
    clock: Callable[[], datetime],
) -> None:
    """Reply with what the handler of the action returns, or say why it doesn't run."""
    call = await build_call(message, draft, command, chat, bot, event_from_user, backend, clock)
    await send_reply(call, await _reply_to(call, command, chat))


async def build_call(
    message: Message,
    draft: CommandDraft,
    command: Command,
    chat: Chats,
    bot: Bot,
    sender: User,
    backend: BackendClient,
    clock: Callable[[], datetime],
) -> CommandCall[Any]:
    """Build what the handler of a command gets."""
    usage = await usage_of(command, chat, bot)
    return CommandCall(draft, message, actor_of(sender), clock, backend, bot, usage)


async def usage_of(command: Command, chat: Chats, bot: Bot) -> CommandUsage:
    """Say how to type a command in this kind of chat, with the name of the bot in a group chat."""
    # The bot learned its username at startup, so this calls Telegram only in a test.
    return command.usage_in(chat, (await bot.me()).username if chat is Chats.GROUP else None)


async def send_reply(call: CommandCall[Any], reply: str | Reply | None) -> None:
    """Send what a handler returned."""
    if reply is None:
        return
    if isinstance(reply, str):
        reply = Reply(reply)
    message = call.message
    # Several people can write in a group chat, so there the answer points at the command.
    send = message.reply if is_in_group_chat(message) else message.answer
    markup = receipt_buttons(reply.receipt_of) if reply.receipt_of else reply.markup
    await send(reply.text, reply_markup=markup)
    if reply.private_text is not None:
        await send_privately(call, reply.private_text)


async def send_privately(call: CommandCall[Any], text: str) -> None:
    """Send the private part of a reply. The chat has the rest already, so a failure is only logged.

    Telegram refuses the message to someone who blocked the bot.
    """
    try:
        # A private chat has the same id as the person.
        await call.bot.send_message(int(call.actor.channel_user_id), text)
    except AiogramError:
        logger.warning("The bot couldn't send the private part of a reply", exc_info=True)


async def _reply_to(call: CommandCall[Any], command: Command, chat: Chats) -> str | Reply | None:
    if command.works(call.draft, chat):
        if call.draft.problems:
            return call.usage_reply()
        handler = command.actions[call.draft.action].handler
    elif chat is Chats.GROUP:
        # This comes before the problems of the draft. They don't matter in this chat.
        handler = point_to_private_chat
    else:
        return GROUP_ONLY
    return await run_handler(handler, call)


async def run_handler(handler: Handler, call: CommandCall[Any]) -> str | Reply | None:
    """Give the reply of the handler, or a general one if it lets a BackendError through."""
    try:
        return await handler(call)
    except BackendError as error:
        logger.warning("A command failed", exc_info=True, extra={"backend_code": error.code})
        return BACKEND_FAILED
