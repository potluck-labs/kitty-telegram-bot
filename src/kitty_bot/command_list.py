"""The commands of the bot, and the path from a message to their handlers.

A handler gets a CommandCall and returns the text of the reply. This module answers a command
that has problems, and a command whose handler lets a BackendError through. A handler catches
only the refusals that have their own reply, and raises the others again.
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.types import Message, User

from kitty_bot.accounts import (
    add_account,
    change_opening_balance,
    choose_default_account,
    close_account,
    delete_account,
    rename_account,
    reopen_account,
    show_accounts,
)
from kitty_bot.actors import actor_of
from kitty_bot.backend import BackendClient, BackendError
from kitty_bot.command_call import CommandCall
from kitty_bot.commands import match_command
from kitty_bot.drafts import AccountAction, CommandDraft
from kitty_bot.expense import record_expense
from kitty_bot.income import record_income
from kitty_bot.parser import (
    parse_account,
    parse_expense,
    parse_income,
    parse_timezone,
    parse_transfer,
)
from kitty_bot.privacy_notice import BACKEND_FAILED
from kitty_bot.timezone_command import show_or_set_time_zone
from kitty_bot.transfer import record_transfer
from kitty_bot.usage import CommandUsage, Usage

logger = logging.getLogger(__name__)

# Each handler takes the draft of its own command, so the type of the draft is open here.
type Handler = Callable[[CommandCall[Any]], Awaitable[str]]


@dataclass(frozen=True)
class Action:
    """One action of a command, such as `/account new`, or the command without an action."""

    handler: Handler
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True)
class Command:
    """A command that works. The menu and the reply to `/start` show the description."""

    name: str
    description: str
    # Reads the text after the command word. It also gets the names of the actions below.
    parse: Callable[[str, Sequence[str]], CommandDraft]
    # Every command has `None`, which is the command without an action.
    actions: Mapping[str | None, Action]

    def read(self, text: str) -> CommandDraft:
        """Read the text after the command word."""
        return self.parse(text, [action for action in self.actions if action is not None])

    def usage(self) -> CommandUsage:
        """Say how to type the command."""
        usages = {name: action.usage for name, action in self.actions.items()}
        return CommandUsage(f"/{self.name}", usages)


# A ticket that makes a command or an action work adds it here, and nowhere else. The menu of the
# private chat and the reply to `/start` show this list, in this order, so it must never name a
# command that doesn't work yet.
COMMANDS: tuple[Command, ...] = (
    Command(
        "expense",
        "Record money that you spent",
        parse_expense,
        {
            None: Action(
                record_expense,
                Usage(
                    "<amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]",
                    "36.90 eating-out at:Pizza Hut on:20.11 18:30",
                ),
            )
        },
    ),
    Command(
        "transfer",
        "Record money moved between two of your Accounts",
        parse_transfer,
        {
            None: Action(
                record_transfer,
                Usage(
                    "<amount> <from-account> <to-account> [on:] [note:]",
                    "200 bank cash note:for the market",
                ),
            )
        },
    ),
    Command(
        "income",
        "Record money that enters an Account from outside",
        parse_income,
        {
            None: Action(
                record_income,
                Usage("<amount> [account] [on:] [note:]", "2400 bank note:salary november"),
            )
        },
    ),
    Command(
        "account",
        "See your Accounts, add one, or change one",
        parse_account,
        {
            None: Action(show_accounts),
            AccountAction.NEW: Action(add_account, Usage("<name> [opening balance]", "bank 150")),
            AccountAction.RENAME: Action(
                rename_account, Usage("<name> <new name>", "visa Credit card")
            ),
            AccountAction.OPENING: Action(
                change_opening_balance, Usage("<name> <amount>", "cash 40")
            ),
            AccountAction.DEFAULT: Action(choose_default_account, Usage("<name>", "cash")),
            AccountAction.CLOSE: Action(close_account, Usage("<name>", "revolut")),
            AccountAction.REOPEN: Action(reopen_account, Usage("<name>", "revolut")),
            AccountAction.DELETE: Action(delete_account, Usage("<name>", "credit-card")),
        },
    ),
    Command(
        "timezone",
        "See or change your time zone",
        parse_timezone,
        {None: Action(show_or_set_time_zone, Usage("[zone]", "lisbon"))},
    ),
)


def list_commands(commands: Iterable[Command]) -> str:
    """Name each of these commands, with its description."""
    lines = [f"/{command.name} - {command.description}" for command in commands]
    return "\n".join(["These commands work:", "", *lines])


def read_command(message: Message, commands: Iterable[Command]) -> dict[str, Any]:
    """Read a command into arguments for `answer_command`.

    Any other message gives an empty dict, which aiogram takes as "not for this handler".
    """
    text = message.text or ""
    typed = match_command(text)
    if message.chat.type != ChatType.PRIVATE or typed is None:
        return {}
    for command in commands:
        if typed[1] == command.name:
            return {"draft": command.read(text[typed.end() :]), "command": command}
    return {}


def commands_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(answer_command, read_command)
    return router


async def answer_command(
    message: Message,
    draft: CommandDraft,
    command: Command,
    event_from_user: User,
    backend: BackendClient,
    clock: Callable[[], datetime],
) -> None:
    """Run the handler of the command, and reply with what it returns."""
    actor = actor_of(event_from_user)
    call = CommandCall(draft, message, actor, clock, backend, command.usage())
    if draft.problems:
        await message.answer(call.usage_reply())
        return
    try:
        reply = await command.actions[draft.action].handler(call)
    except BackendError as error:
        logger.warning("A command failed", exc_info=True, extra={"backend_code": error.code})
        reply = BACKEND_FAILED
    await message.answer(reply)
