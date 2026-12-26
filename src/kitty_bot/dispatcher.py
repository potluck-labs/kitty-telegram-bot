"""The dispatcher, and the first handler that every update goes through."""

from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Any

from aiogram import BaseMiddleware, Dispatcher
from aiogram.dispatcher.middlewares.user_context import EVENT_FROM_USER_KEY
from aiogram.types import TelegramObject, Update

from kitty_bot.backend import BackendClient
from kitty_bot.commands import names_another_bot
from kitty_bot.edited_commands import edited_commands_router, is_edit_to_answer
from kitty_bot.group_expense import group_expense_router, is_expense_in_group
from kitty_bot.privacy_notice import AgreeToNewNotice, privacy_notice_router
from kitty_bot.private_commands import (
    PRIVATE_CHAT_COMMANDS,
    PrivateCommand,
    private_commands_router,
    read_private_command,
)
from kitty_bot.private_only import is_private_only_in_group, private_only_router
from kitty_bot.sign_up import (
    AgreeToSignUp,
    AgreeToSignUpForCommand,
    is_private_start,
    sign_up_router,
)
from kitty_bot.taps import is_tap_with

BUTTON_DATA = (AgreeToSignUp, AgreeToSignUpForCommand, AgreeToNewNotice)


def bot_acts_on(update: Update, commands: Iterable[PrivateCommand]) -> bool:
    """Say if the bot does something with this update. It drops every other one (ADR 0008).

    A ticket that adds a handler adds its updates here. A command in the private chat needs
    nothing here (see private_commands.py).
    """
    if update.callback_query is not None:
        return any(is_tap_with(data_type, update.callback_query) for data_type in BUTTON_DATA)
    if update.edited_message is not None:
        return is_edit_to_answer(update.edited_message)
    if update.message is None:
        return False
    return (
        is_private_start(update.message)
        or bool(read_private_command(update.message, commands))
        or is_expense_in_group(update.message)
        or is_private_only_in_group(update.message)
    )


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
        sender = data.get(EVENT_FROM_USER_KEY)
        if sender is None or sender.id not in self._allowed_users:
            return None
        if not isinstance(event, Update) or not self._acts_on(event):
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
    commands: Sequence[PrivateCommand] = PRIVATE_CHAT_COMMANDS,
    acts_on: Callable[[Update], bool] | None = None,
) -> Dispatcher:
    """Build the dispatcher.

    Handlers and filters get `backend`, `clock`, and `commands` as arguments with those names.
    Without `acts_on`, the bot drops every update that `bot_acts_on` doesn't let through.
    """
    # aiogram's FSM middleware would read the storage before the first handler runs.
    dispatcher = Dispatcher(disable_fsm=True, backend=backend, clock=clock, commands=commands)
    dispatcher.update.outer_middleware(
        FirstHandler(allowed_users, acts_on or partial(bot_acts_on, commands=commands))
    )
    dispatcher.include_routers(
        sign_up_router(),
        privacy_notice_router(),
        edited_commands_router(),
        private_commands_router(),
        group_expense_router(),
        private_only_router(),
    )
    return dispatcher
