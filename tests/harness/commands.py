"""Commands that exist only in the tests, for what the bot does with every command."""

from collections.abc import Sequence
from typing import Any, cast

from aiogram import Bot, Router
from aiogram.types import Message, Update, User

from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.command_call import CommandCall
from kitty_bot.command_list import COMMANDS, Action, Command
from kitty_bot.commands import match_command
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.drafts import CommandDraft, Draft
from kitty_bot.parser import Arguments
from kitty_bot.usage import Usage
from tests.harness.updates import ANA, PRIVATE, message


class PetDraft(CommandDraft):
    name: str | None = None


def parse_pet(text: str, actions: Sequence[str]) -> PetDraft:
    arguments = Arguments(text)
    action = arguments.action(actions)
    name = None if action is None else arguments.rest()
    return PetDraft(action=action, name=name, problems=arguments.problems())


async def show_pets(_: CommandCall[PetDraft]) -> str:
    return "You have two pets."


async def adopt_pet(call: CommandCall[PetDraft]) -> str:
    return f"{call.draft.name} is yours."


async def feed_pet(call: CommandCall[PetDraft]) -> str:
    return f"{call.draft.name} is full."


PET = Command(
    "pet",
    "See your pets, adopt one, or feed one",
    parse_pet,
    {
        None: Action(show_pets),
        "adopt": Action(adopt_pet, Usage("<name>", "tom")),
        "feed": Action(feed_pet, Usage("<name>", "tom")),
    },
)


def parse_command(text: str) -> Draft | None:
    """Read the text of one of the bot's commands, or give `None` for any other text."""
    typed = match_command(text)
    for command in COMMANDS:
        if typed is not None and typed[1] == command.name:
            return cast(Draft, command.read(text[typed.end() :]))
    return None


def usage_reply(draft: Draft) -> str:
    """Give the private chat's reply to a command that has problems."""
    [command] = [command for command in COMMANDS if command.name == draft.command]
    return command.usage().reply(draft)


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
