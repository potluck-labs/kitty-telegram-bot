"""Polling over real HTTP, against a small Bot API server."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from aiogram import Bot, Router
from aiogram.client.telegram import TelegramAPIServer
from aiogram.types import Message
from aiohttp import web
from aiohttp.test_utils import TestServer

from kitty_bot.app import run
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.telegram import TelegramSession
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import bot_user

ANA = {"id": 5550001, "is_bot": False, "first_name": "Ana"}
BEN = {"id": 5550002, "is_bot": False, "first_name": "Ben"}


def message(update_id: int, sender: dict[str, Any], **extra: Any) -> dict[str, Any]:
    chat = {"id": sender["id"], "type": "private", "first_name": sender["first_name"]}
    body = {"message_id": 1, "date": 1764000000, "chat": chat, "from": sender, "text": "hi"}
    return {"update_id": update_id, "message": body | extra}


class BotApiServer:
    """Sends its updates until the bot confirms them with an offset, as Telegram does."""

    def __init__(self, updates: list[dict[str, Any]]) -> None:
        self.updates = updates
        self.confirmed = asyncio.Event()

    async def handle(self, request: web.Request) -> web.Response:
        if request.path.endswith("/getMe"):
            me = bot_user(can_read_all_group_messages=False)
            return web.json_response({"ok": True, "result": me.model_dump(exclude_none=True)})
        if request.path.endswith("/setMyCommands"):
            return web.json_response({"ok": True, "result": True})
        offset = int((await request.post()).get("offset", 0))  # type: ignore[arg-type]
        waiting = [update for update in self.updates if update["update_id"] >= offset]
        if not waiting:
            self.confirmed.set()
            await asyncio.sleep(0.05)
        return web.json_response({"ok": True, "result": waiting})


@pytest.fixture
async def api() -> AsyncIterator[tuple[BotApiServer, Bot]]:
    api = BotApiServer(
        [
            message(10, BEN, forward_origin={"type": "from_a_newer_bot_api", "date": 1}),
            message(11, ANA),
        ]
    )
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", api.handle)
    async with TestServer(app) as server:
        session = TelegramSession(api=TelegramAPIServer.from_base(str(server.make_url(""))))
        yield api, Bot("4200000042:TEST", session=session)


async def test_an_update_aiogram_cannot_read_is_dropped_and_the_next_one_handled(
    api: tuple[BotApiServer, Bot], backend: FakeBackend, logs: LogOutput
) -> None:
    server, bot = api
    handled: list[int] = []

    async def handle(event: Message) -> None:
        handled.append(event.chat.id)

    router = Router()
    router.message.register(handle)
    dispatcher = build_dispatcher(frozenset({5550001, 5550002}), backend, acts_on=lambda _: True)
    dispatcher.include_router(router)
    running = asyncio.create_task(run(bot, dispatcher, backend))
    try:
        async with asyncio.timeout(3):
            confirmed = asyncio.create_task(server.confirmed.wait())
            await asyncio.wait({running, confirmed}, return_when=asyncio.FIRST_COMPLETED)
            confirmed.cancel()
            if not running.done():
                await dispatcher.stop_polling()
            assert await running == 0
    finally:
        running.cancel()

    assert handled == [5550001]
    assert {line["level"] for line in logs.lines()} == {"INFO"}
