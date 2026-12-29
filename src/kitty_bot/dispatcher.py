"""The dispatcher, and the first handler that every update goes through."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Any

from aiogram import BaseMiddleware, Dispatcher
from aiogram.dispatcher.middlewares.user_context import EVENT_FROM_USER_KEY
from aiogram.types import TelegramObject, Update

from kitty_bot.added_and_removed import added_and_removed_router, is_addition, is_removal
from kitty_bot.backend import BackendClient
from kitty_bot.command_answers import commands_router
from kitty_bot.command_list import COMMANDS, Command, read_command
from kitty_bot.commands import names_another_bot
from kitty_bot.delete_button import delete_button_router
from kitty_bot.edit_button import edit_button_router
from kitty_bot.edit_reply import edit_reply_router, needs_hint
from kitty_bot.edited_commands import edited_commands_router, is_edit_to_answer
from kitty_bot.group_chats import group_chats_router, is_in_the_name_of_a_chat
from kitty_bot.joining import AgreeToNewNoticeForLink
from kitty_bot.pick_account_button import pick_account_button_router
from kitty_bot.privacy_notice import AgreeToNewNotice, privacy_notice_router
from kitty_bot.sign_up import (
    AgreeToSignUp,
    AgreeToSignUpForCommand,
    AgreeToSignUpForLink,
    is_private_start,
    sign_up_router,
)
from kitty_bot.start_in_group_chat import is_group_start, start_in_group_chat_router
from kitty_bot.supergroup_migration import is_migration, supergroup_migration_router
from kitty_bot.taps import is_tap_with
from kitty_bot.transaction_buttons import AccountButton, TransactionButton

BUTTON_DATA = (
    AgreeToSignUp,
    AgreeToSignUpForCommand,
    AgreeToSignUpForLink,
    AgreeToNewNotice,
    AgreeToNewNoticeForLink,
    TransactionButton,
    AccountButton,
)


def bot_acts_on(update: Update, commands: Iterable[Command]) -> bool:
    """Say if the bot does something with this update. It drops every other one (ADR 0008).

    A ticket that adds a handler adds its updates here, or in `skips_allowed_users` if the bot acts
    on them whoever caused them. A command needs nothing here (see command_list.py).
    """
    # These come first, because an anonymous admin sends some of them in the name of the chat.
    if skips_allowed_users(update):
        return True
    if update.callback_query is not None:
        return any(is_tap_with(data_type, update.callback_query) for data_type in BUTTON_DATA)
    message = update.message or update.edited_message
    if message is not None and is_in_the_name_of_a_chat(message):
        return False
    if update.edited_message is not None:
        return is_edit_to_answer(update.edited_message, commands)
    if update.message is None:
        return False
    return (
        is_private_start(update.message)
        or is_group_start(update.message)
        or is_addition(update.message)
        or needs_hint(update.message, commands)
        or bool(read_command(update.message, commands))
    )


def skips_allowed_users(update: Update) -> bool:
    """Say if the bot acts on this update whoever caused it, also outside `ALLOWED_USERS`.

    A ticket that needs this adds its updates here, and `bot_acts_on` lets them through too. The bot
    must act on them for the chat, and never for the person.
    """
    # Anyone can remove the bot, and the link of the chat no longer works then.
    if update.my_chat_member is not None:
        return is_removal(update.my_chat_member)
    # Anyone can turn a group chat into a supergroup, and the link must follow it.
    return update.message is not None and is_migration(update.message)


class FirstHandler(BaseMiddleware):
    """Drops an update without a trace: no Bot API call, no backend request, no log line."""

    def __init__(self, allowed_users: frozenset[int], acts_on: Callable[[Update], bool]) -> None:
        self._allowed_users = allowed_users
        self._acts_on = acts_on

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Update):
            return None
        sender = data.get(EVENT_FROM_USER_KEY)
        is_allowed = sender is not None and sender.id in self._allowed_users
        if not (is_allowed or skips_allowed_users(event)) or not self._acts_on(event):
            return None
        message = event.message or event.edited_message
        if message is not None and await names_another_bot(message, data["bot"]):
            return None
        return await handler(event, data)


def utc_now() -> datetime:
    return datetime.now(UTC)


def build_dispatcher(
    allowed_users: frozenset[int],
    backend: BackendClient,
    *,
    clock: Callable[[], datetime] = utc_now,
    wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
    commands: Sequence[Command] = COMMANDS,
    acts_on: Callable[[Update], bool] | None = None,
) -> Dispatcher:
    """Build the dispatcher.

    Handlers and filters get `backend`, `clock`, `wait`, and `commands` as arguments with those
    names.
    Without `acts_on`, the bot drops every update that `bot_acts_on` doesn't let through.
    """
    # aiogram's FSM middleware would read the storage before the first handler runs.
    dispatcher = Dispatcher(
        disable_fsm=True, backend=backend, clock=clock, wait=wait, commands=commands
    )
    dispatcher.update.outer_middleware(
        FirstHandler(allowed_users, acts_on or partial(bot_acts_on, commands=commands))
    )
    dispatcher.include_routers(
        # Its error handlers come first, because the others would show the privacy notice.
        group_chats_router(),
        supergroup_migration_router(),
        sign_up_router(),
        start_in_group_chat_router(),
        added_and_removed_router(),
        privacy_notice_router(),
        delete_button_router(),
        edit_button_router(),
        pick_account_button_router(),
        edited_commands_router(),
        # A reply that edits is a command too, so it comes before the commands that record.
        edit_reply_router(),
        commands_router(),
    )
    return dispatcher
