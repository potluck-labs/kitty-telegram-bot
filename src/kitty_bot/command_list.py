"""The commands of the bot, and the path from a message to their handlers.

A handler gets a CommandCall and returns the reply. With `None` the bot sends nothing, because the
chat gets a Notification instead. This module answers a command that has problems, and a command
whose handler lets a BackendError through. A handler catches only the refusals that have their own
reply, and raises the others again.
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import Flag, auto
from typing import Any

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.exceptions import AiogramError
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
from kitty_bot.balances import show_balances
from kitty_bot.command_call import CommandCall, Reply
from kitty_bot.command_text import CommandText
from kitty_bot.commands import command_name, text_after_command
from kitty_bot.drafts import AccountAction, CommandDraft, GroupAction, MemberAction
from kitty_bot.expense import record_expense
from kitty_bot.group_chats import is_in_group_chat
from kitty_bot.groups import (
    invite_to_group,
    make_group,
    make_link_button,
    rename_group,
    show_group,
    unlink_chat,
)
from kitty_bot.income import record_income
from kitty_bot.loan import record_loan
from kitty_bot.members import add_placeholder_member, rename_member, show_members
from kitty_bot.parser import (
    parse_account,
    parse_balance,
    parse_expense,
    parse_group,
    parse_income,
    parse_loan,
    parse_member,
    parse_settle,
    parse_timezone,
    parse_transfer,
)
from kitty_bot.privacy_notice import BACKEND_FAILED
from kitty_bot.private_only import point_to_private_chat
from kitty_bot.settle import record_settlement
from kitty_bot.timezone_command import show_or_set_time_zone
from kitty_bot.transfer import record_transfer
from kitty_bot.usage import CommandUsage, Usage

logger = logging.getLogger(__name__)

# Each handler takes the draft of its own command, so the type of the draft is open here.
type Handler = Callable[[CommandCall[Any]], Awaitable[str | Reply | None]]

GROUP_ONLY = "This command works only in a group chat."


class Chats(Flag):
    """Where a command or an action works."""

    PRIVATE = auto()
    GROUP = auto()
    BOTH = PRIVATE | GROUP


@dataclass(frozen=True)
class Action:
    """One action of a command, such as `/account new`, or the command without an action."""

    handler: Handler
    usage: Usage = field(default_factory=Usage)
    # `None` means where the command works.
    works_in: Chats | None = None


@dataclass(frozen=True)
class Command:
    """A command that works. The menus and the reply to `/start` show the description."""

    name: str
    description: str
    # Reads the text after the command word. It also gets the names of the actions below.
    parse: Callable[[CommandText, Sequence[str]], CommandDraft]
    # Every command has `None`, which is the command without an action.
    actions: Mapping[str | None, Action]
    # Where each action works that doesn't say it itself.
    works_in: Chats = Chats.PRIVATE

    def read(self, text: CommandText) -> CommandDraft:
        """Read the text after the command word."""
        return self.parse(text, [action for action in self.actions if action is not None])

    def actions_in(self, chat: Chats) -> dict[str | None, Action]:
        """Give the actions that work in this kind of chat."""
        return {
            name: action
            for name, action in self.actions.items()
            if chat in (self.works_in if action.works_in is None else action.works_in)
        }

    def works(self, draft: CommandDraft, chat: Chats) -> bool:
        """Say if the action works in this kind of chat.

        One that the command doesn't have gets the usage reply wherever any action works.
        """
        actions = self.actions_in(chat)
        return bool(actions) if draft.has_unknown_action else draft.action in actions

    def usage_in(self, chat: Chats, bot_username: str | None = None) -> CommandUsage:
        """Say how to type the command in this kind of chat. In a group chat, it names the bot."""
        typed = f"/{self.name}@{bot_username}" if bot_username else f"/{self.name}"
        usages = {name: action.usage for name, action in self.actions_in(chat).items()}
        return CommandUsage(typed, usages, hides_accounts=chat is Chats.GROUP)


# A ticket that makes a command or an action work adds it here, and nowhere else. The menus and the
# reply to `/start` show this list, in this order, so it must never name a command that doesn't
# work yet. The first handler drops every other command in a group chat (ADR 0008), except `/start`,
# which start_in_group_chat.py answers.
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
        works_in=Chats.BOTH,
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
        "loan",
        "Record money that you lent or borrowed",
        parse_loan,
        {
            None: Action(
                record_loan,
                Usage(
                    "<amount> <borrower> [by:] [from:] [into:] [in:] [on:] [note:]",
                    "50 @ben note:for the deposit",
                ),
            )
        },
        works_in=Chats.BOTH,
    ),
    Command(
        "settle",
        "Record money that you or another Member paid back",
        parse_settle,
        {
            None: Action(
                record_settlement,
                Usage(
                    "<amount> <payee> [shared|loan] [by:] [from:] [into:] [in:] [on:] [note:]",
                    "23.40 @ana",
                ),
            )
        },
        works_in=Chats.BOTH,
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
        "balance",
        "See who owes whom",
        parse_balance,
        {None: Action(show_balances, Usage("[in:]", "in:flat-3b"))},
        works_in=Chats.BOTH,
    ),
    Command(
        "group",
        "See, make, or change a Group, invite people to it, and link or unlink its chat",
        parse_group,
        {
            None: Action(show_group, Usage("[in:]", "in:flat-3b"), works_in=Chats.BOTH),
            GroupAction.NEW: Action(make_group, Usage("<name>", "Lisbon trip")),
            GroupAction.INVITE: Action(
                invite_to_group, Usage("[in:]", "in:flat-3b"), works_in=Chats.BOTH
            ),
            GroupAction.RENAME: Action(
                rename_group, Usage("<name> [in:]", "Flat 3C"), works_in=Chats.BOTH
            ),
            GroupAction.LINK: Action(make_link_button, Usage("[in:]", "in:flat-3b")),
            GroupAction.UNLINK: Action(
                unlink_chat, Usage("[in:]", "in:flat-3b"), works_in=Chats.BOTH
            ),
        },
    ),
    Command(
        "member",
        "See the Members of a Group, add a Placeholder Member, or rename a Member",
        parse_member,
        {
            None: Action(show_members, Usage("[in:]", "in:flat-3b")),
            MemberAction.ADD: Action(add_placeholder_member, Usage("<name> [in:]", "Dad")),
            MemberAction.RENAME: Action(
                rename_member, Usage("<name> <new name> [in:]", "me Benny")
            ),
        },
        works_in=Chats.BOTH,
    ),
    Command(
        "timezone",
        "See or change your time zone",
        parse_timezone,
        {None: Action(show_or_set_time_zone, Usage("[zone]", "lisbon"))},
    ),
)


def commands_in(chat: Chats, commands: Iterable[Command]) -> list[Command]:
    """List the commands that have something to do in this kind of chat."""
    return [command for command in commands if command.actions_in(chat)]


def list_commands(commands: Iterable[Command]) -> str:
    """Name each command that works in the private chat, with its description."""
    in_private_chat = commands_in(Chats.PRIVATE, commands)
    lines = [f"/{command.name} - {command.description}" for command in in_private_chat]
    return "\n".join(["These commands work:", "", *lines])


def _chat_of(message: Message) -> Chats | None:
    """Say which kind of chat the message is in, or give `None` for a channel."""
    if message.chat.type == ChatType.PRIVATE:
        return Chats.PRIVATE
    return Chats.GROUP if is_in_group_chat(message) else None


def read_command(message: Message, commands: Iterable[Command]) -> dict[str, Any]:
    """Read a command into arguments for `answer_command`.

    Any other message gives an empty dict, which aiogram takes as "not for this handler".
    """
    name = command_name(message)
    chat = _chat_of(message)
    command = next((each for each in commands if each.name == name), None)
    if chat is None or command is None:
        return {}
    return {"draft": command.read(text_after_command(message)), "command": command, "chat": chat}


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
    await send(reply.text, reply_markup=reply.markup)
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
