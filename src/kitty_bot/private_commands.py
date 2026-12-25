"""The commands that work in the private chat, and the path from a message to their handlers.

A handler gets a CommandCall and returns the text of the reply. This module answers a command
that has problems, and a command whose handler lets a BackendError through. A handler catches
only the refusals that have their own reply, and raises the others again.
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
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
from kitty_bot.drafts import AccountAction, AccountDraft, Draft
from kitty_bot.expense import record_expense
from kitty_bot.income import record_income
from kitty_bot.parser import parse_command
from kitty_bot.privacy_notice import BACKEND_FAILED
from kitty_bot.timezone_command import show_or_set_time_zone
from kitty_bot.transfer import record_transfer
from kitty_bot.usage import usage_reply

logger = logging.getLogger(__name__)

# Each handler takes the draft of its own command, so the type of the draft is open here.
type Handler = Callable[[CommandCall[Any]], Awaitable[str]]


@dataclass(frozen=True)
class PrivateCommand:
    """A command that works in the private chat.

    The menu of the private chat and the reply to `/start` show the description.
    """

    name: str
    description: str
    # The handler of each action that works. `None` is the command without an action, and only
    # `/account` has any others.
    handlers: Mapping[AccountAction | None, Handler]


# A ticket that makes a command or an action work adds it here, and nowhere else. The menu of the
# private chat and the reply to `/start` show this list, in this order, so it must never name a
# command that doesn't work yet.
PRIVATE_CHAT_COMMANDS: tuple[PrivateCommand, ...] = (
    PrivateCommand("expense", "Record money that you spent", {None: record_expense}),
    PrivateCommand(
        "transfer", "Record money moved between two of your Accounts", {None: record_transfer}
    ),
    PrivateCommand(
        "income", "Record money that enters an Account from outside", {None: record_income}
    ),
    PrivateCommand(
        "account",
        "See your Accounts, add one, or change one",
        {
            None: show_accounts,
            AccountAction.NEW: add_account,
            AccountAction.RENAME: rename_account,
            AccountAction.OPENING: change_opening_balance,
            AccountAction.DEFAULT: choose_default_account,
            AccountAction.CLOSE: close_account,
            AccountAction.REOPEN: reopen_account,
            AccountAction.DELETE: delete_account,
        },
    ),
    PrivateCommand("timezone", "See or change your time zone", {None: show_or_set_time_zone}),
)


def list_commands(commands: Iterable[PrivateCommand]) -> str:
    """Name each of these commands, with its description."""
    lines = [f"/{command.name} - {command.description}" for command in commands]
    return "\n".join(["These commands work:", "", *lines])


def read_private_command(message: Message, commands: Iterable[PrivateCommand]) -> dict[str, Any]:
    """Read a command that works in the private chat into arguments for `answer_command`.

    Any other message gives an empty dict, which aiogram takes as "not for this handler".
    """
    if message.chat.type != ChatType.PRIVATE:
        return {}
    draft = parse_command(message.text or "")
    for command in commands:
        if draft is not None and draft.command == command.name:
            return {"draft": draft, "command": command}
    return {}


def private_commands_router() -> Router:
    """Build a new router, because aiogram lets each one join only one dispatcher."""
    router = Router()
    router.message.register(answer_command, read_private_command)
    return router


async def answer_command(
    message: Message,
    draft: Draft,
    command: PrivateCommand,
    event_from_user: User,
    backend: BackendClient,
    clock: Callable[[], datetime],
) -> None:
    """Run the handler of the command, and reply with what it returns."""
    action = draft.action if isinstance(draft, AccountDraft) else None
    handler = command.handlers.get(action)
    if handler is None:
        # The parser knows every action, also the ones that a later ticket makes work.
        await message.answer(f"/{command.name} {action} doesn't work yet.")
        return
    if draft.problems:
        await message.answer(usage_reply(draft, actions=command.handlers))
        return
    call = CommandCall(draft, message, actor_of(event_from_user), clock, backend)
    try:
        reply = await handler(call)
    except BackendError as error:
        logger.warning("A command failed", exc_info=True, extra={"backend_code": error.code})
        reply = BACKEND_FAILED
    await message.answer(reply)
