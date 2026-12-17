"""A Bot API session that sends nothing, records every call, and returns canned answers."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any, cast

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetMe, GetUpdates, TelegramMethod
from aiogram.types import BotFullInfo, Update
from pydantic import TypeAdapter


class FakeTelegram(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.polled = asyncio.Event()
        self._answers: dict[type[TelegramMethod[Any]], object] = {}
        self.answer(GetMe, bot_user(can_read_all_group_messages=False))

    def answer(self, method: type[TelegramMethod[Any]], result: object) -> None:
        """Set what one Bot API method returns. It must be what the real method returns."""
        self._answers[method] = TypeAdapter(method.__returning__).validate_python(result)

    async def make_request[T](
        self, bot: Bot, method: TelegramMethod[T], timeout: int | None = None
    ) -> T:
        self.calls.append(method)
        if isinstance(method, GetUpdates):
            return cast(T, await self._long_poll())
        if type(method) not in self._answers:
            raise AssertionError(f"The test sets no answer for {type(method).__name__}")
        return cast(T, self._answers[type(method)])

    async def _long_poll(self) -> list[Update]:
        self.polled.set()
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
