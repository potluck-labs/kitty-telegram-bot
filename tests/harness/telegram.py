"""A Bot API session that sends nothing, records every call, and returns canned answers."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any, cast

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetMe, GetUpdates, SendMessage, SetMyCommands, TelegramMethod
from aiogram.types import BotFullInfo, InlineKeyboardMarkup, Update
from pydantic import TypeAdapter


class FakeTelegram(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.polled = asyncio.Event()
        # Set when a poll has nothing to return, so every poll before it was answered.
        self.idle = asyncio.Event()
        self._answers: dict[type[TelegramMethod[Any]], object] = {}
        self._refusals: dict[type[TelegramMethod[Any]], str] = {}
        self._failures: dict[type[TelegramMethod[Any]], Exception] = {}
        self._updates: list[Update] = []
        self.answer(GetMe, bot_user(can_read_all_group_messages=False))
        self.answer(SetMyCommands, True)

    def answer(self, method: type[TelegramMethod[Any]], result: object) -> None:
        """Set what one Bot API method returns. It must be what the real method returns."""
        self._answers[method] = TypeAdapter(method.__returning__).validate_python(result)

    def refuse(self, method: type[TelegramMethod[Any]], description: str) -> None:
        """Make one Bot API method fail with a 400."""
        self._refusals[method] = description

    def fail(self, method: type[TelegramMethod[Any]], error: Exception) -> None:
        """Make one Bot API method raise what aiogram raises when it gets no usable answer."""
        self._failures[method] = error

    def deliver(self, update: Update) -> None:
        """Give the bot this update the next time it polls."""
        self._updates.append(update)

    async def make_request[T](
        self, bot: Bot, method: TelegramMethod[T], timeout: int | None = None
    ) -> T:
        self.calls.append(method)
        if isinstance(method, GetUpdates):
            self.polled.set()
        if type(method) in self._refusals:
            raise TelegramBadRequest(method, self._refusals[type(method)])
        if type(method) in self._failures:
            raise self._failures[type(method)]
        if isinstance(method, GetUpdates):
            return cast(T, await self._long_poll())
        if type(method) not in self._answers:
            raise AssertionError(f"The test sets no answer for {type(method).__name__}")
        return cast(T, self._answers[type(method)])

    async def _long_poll(self) -> list[Update]:
        if self._updates:
            updates, self._updates = self._updates, []
            return updates
        self.idle.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def close(self) -> None:
        pass

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes]:
        raise AssertionError("The bot downloads no files")
        yield b""


async def start_up(bot: Bot, telegram: FakeTelegram) -> None:
    """Let the bot learn its username, as it does before it polls. Forget the call it took."""
    await bot.me()
    telegram.calls.clear()


def buttons(call: SendMessage) -> list[tuple[str, str | None]]:
    if call.reply_markup is None:
        return []
    assert isinstance(call.reply_markup, InlineKeyboardMarkup)
    return [(b.text, b.callback_data) for row in call.reply_markup.inline_keyboard for b in row]


def links(call: SendMessage) -> list[tuple[str, str | None]]:
    """The buttons of a message that open a URL. `buttons` gives those that send data."""
    if call.reply_markup is None:
        return []
    assert isinstance(call.reply_markup, InlineKeyboardMarkup)
    return [(b.text, b.url) for row in call.reply_markup.inline_keyboard for b in row]


def bot_user(*, can_read_all_group_messages: bool) -> BotFullInfo:
    return BotFullInfo(
        id=4200000042,
        is_bot=True,
        first_name="Kitty test bot",
        username="kitty_test_bot",
        can_join_groups=True,
        can_read_all_group_messages=can_read_all_group_messages,
        supports_guest_queries=False,
        supports_inline_queries=False,
        needs_inline_query_location=False,
        can_connect_to_business=False,
        has_main_web_app=False,
        has_topics_enabled=False,
        allows_users_to_create_topics=False,
        has_topic_sidebar=False,
        can_manage_bots=False,
        supports_join_request_queries=False,
    )
