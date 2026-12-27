"""The Bot API session, and what an answer that aiogram can't read means."""

import json

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import ClientDecodeError
from aiogram.methods import GetUpdates, Response, TelegramMethod
from aiogram.types import Update
from pydantic import ValidationError


class TelegramSession(AiohttpSession):
    """Keeps polling when Telegram sends an update that aiogram can't read.

    aiogram reads a whole batch of updates at once. One update with a value from a newer Bot API
    fails the batch, and aiogram then logs it and asks for the same batch again, for everyone.
    This session cuts such an update down to its id. It then has no sender, so the first handler
    drops it, and polling moves past it.
    """

    def check_response[T](
        self, bot: Bot, method: TelegramMethod[T], status_code: int, content: str
    ) -> Response[T]:
        is_batch = isinstance(method, GetUpdates)
        try:
            return super().check_response(bot, method, status_code, content)
        except ClientDecodeError:
            if not is_batch:
                raise
            readable = _cut_unreadable_updates(content)
            return super().check_response(bot, method, status_code, readable)


def was_accepted(error: ClientDecodeError) -> bool:
    """Say if Telegram did what the call asked, and aiogram only can't read the result."""
    try:
        body = json.loads(error.data)
    except ValueError:
        # This isn't an answer of Telegram, but a page from something in between.
        return False
    return isinstance(body, dict) and body.get("ok") is True


def _cut_unreadable_updates(content: str) -> str:
    try:
        body = json.loads(content)
        body["result"] = [
            update if _is_readable(update) else {"update_id": update["update_id"]}
            for update in body["result"]
        ]
    except ValueError, KeyError, TypeError:
        # This isn't a batch of updates, so aiogram's own error is the right one.
        return content
    return json.dumps(body)


def _is_readable(update: object) -> bool:
    try:
        Update.model_validate(update)
    except ValidationError:
        return False
    return True
