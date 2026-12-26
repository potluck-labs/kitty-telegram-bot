"""A command that exists only in the tests, for what the bot does with every command."""

from typing import Any

from aiogram import Bot, Router
from aiogram.types import Message, Update, User

from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.updates import ANA, PRIVATE, message


async def answer_command(message: Message, event_from_user: User, backend: BackendClient) -> None:
    """Make a User request, and answer a failed one the way a real command does."""
    try:
        await backend.get_directory(actor_of(event_from_user))
    except BackendError:
        await message.answer("The command failed.")


async def send_command(bot: Bot, backend: BackendClient, chat: dict[str, Any] = PRIVATE) -> None:
    """Send the command from Ana."""
    router = Router()
    router.message.register(answer_command)
    dispatcher = build_dispatcher(frozenset({5550001}), backend, acts_on=lambda _: True)
    dispatcher.include_router(router)
    update = {"update_id": 1, "message": message(ANA, chat, "/balance")}
    await dispatcher.feed_update(bot, Update.model_validate(update))
