"""Commands that exist only in the tests, and what the bot makes of the text of a real one."""

from collections.abc import Sequence
from typing import Any

from aiogram import Bot, Router
from aiogram.types import Message, Update, User

from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.command_call import CommandCall
from kitty_bot.command_list import COMMANDS, Action, Chats, Command, read_command
from kitty_bot.command_text import CommandText
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.drafts import CommandDraft, CommandProblemKind, DraftProblem
from kitty_bot.parser import Arguments
from kitty_bot.usage import Usage
from tests.harness.updates import ANA, PRIVATE, message


class PetDraft(CommandDraft):
    name: str | None = None


def parse_pet(text: CommandText, actions: Sequence[str]) -> PetDraft:
    arguments = Arguments(text)
    action = arguments.action(actions)
    name = arguments.rest() if action in {"adopt", "feed"} else None
    return PetDraft(action=action, name=name, problems=arguments.problems())


async def show_pets(_: CommandCall[PetDraft]) -> str:
    return "You have two pets."


async def adopt_pet(call: CommandCall[PetDraft]) -> str:
    return f"{call.draft.name} is yours."


async def feed_pet(call: CommandCall[PetDraft]) -> str:
    if call.draft.name == "nobody":
        return call.usage_reply(
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="nobody")
        )
    return f"{call.draft.name} is full."


async def find_vet(_: CommandCall[PetDraft]) -> str:
    return "The vet is open."


# An action with no `works_in` of its own works where the command does, in the private chat.
PET = Command(
    "pet",
    "See your pets, adopt one, or feed one",
    parse_pet,
    {
        None: Action(show_pets),
        "adopt": Action(adopt_pet, Usage("<name>", "tom")),
        "feed": Action(feed_pet, Usage("<name>", "tom"), works_in=Chats.BOTH),
        "vet": Action(find_vet, works_in=Chats.GROUP),
    },
)


def _read(text: str, mentions: Sequence[str] = ()) -> dict[str, Any]:
    raw = message(ANA, PRIVATE, text, mentions)
    return read_command(Message.model_validate(raw), COMMANDS)


def parse_command(text: str, mentions: Sequence[str] = ()) -> CommandDraft | None:
    """Read the text of one of the bot's commands, or give `None` for any other text.

    Each of `mentions` is a name in the text that is a tap-to-mention.
    """
    draft: CommandDraft | None = _read(text, mentions).get("draft")
    return draft


def usage_reply(text: str, *found_later: DraftProblem) -> str:
    """Give the private chat's reply to one of the bot's commands that has problems."""
    read = _read(text)
    command: Command = read["command"]
    return command.usage_in(read["chat"]).reply(read["draft"], *found_later)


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
