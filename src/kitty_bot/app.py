"""Starts the bot: settings, startup checks, then long polling (ADR 0006) and Notifications."""

import asyncio
import logging
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from aiogram import Bot, Dispatcher
from aiogram.client.session.middlewares.base import NextRequestMiddlewareType
from aiogram.exceptions import AiogramError
from aiogram.methods import GetUpdates, Response, TelegramMethod
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats
from pydantic import ValidationError
from sentry_sdk.transport import Transport

from kitty_bot.backend import ApiVersion, BackendClient, BackendError, HttpBackendClient, open_http
from kitty_bot.channel_api import CONTRACT_VERSION
from kitty_bot.command_list import Chats, Command, commands_in
from kitty_bot.config import Settings
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from kitty_bot.health import record_poll
from kitty_bot.logs import configure_logging
from kitty_bot.notification_loop import NotificationLoop
from kitty_bot.telegram import TelegramSession

logger = logging.getLogger(__name__)

# aiogram waits 60 seconds by default, and the health check of the container needs a poll sooner.
_MENU_TIMEOUT_SECONDS = 10


def main(transport: Transport | None = None) -> int:
    """Run the bot until it stops, and return the exit code of the process.

    A test passes a `transport` to receive the crash reports. Without it, they go to the DSN.
    """
    configure_logging(sys.stdout)
    try:
        settings = Settings()
    except ValidationError as error:
        names = sorted({str(problem["loc"][0]).upper() for problem in error.errors()})
        logger.critical("These settings are missing or wrong", extra={"settings": names})
        return 1
    if settings.sentry_dsn is not None:
        start_error_tracker(settings.sentry_dsn.get_secret_value(), transport)
    try:
        return asyncio.run(_run_with(settings))
    except Exception:
        logger.critical("The bot crashed", exc_info=True)
        return 1


async def _run_with(settings: Settings) -> int:
    bot = Bot(settings.telegram_bot_token.get_secret_value(), session=TelegramSession())
    async with open_http(
        str(settings.backend_url), settings.channel_api_key.get_secret_value()
    ) as http:
        backend = HttpBackendClient(http, clock=time.monotonic, wait=asyncio.sleep)
        return await run(bot, build_dispatcher(settings.allowed_users, backend), backend)


async def run(
    bot: Bot,
    dispatcher: Dispatcher,
    backend: BackendClient,
    *,
    clock: Callable[[], float] = time.monotonic,
    wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
    new_uuid: Callable[[], UUID] = uuid4,
) -> int:
    """Check Telegram and the backend, and set the menus. Then poll until a signal stops the bot.

    Next to polling, the bot delivers Notifications. `clock`, `wait`, and `new_uuid` are for that
    loop.
    """
    try:
        if (await bot.me()).can_read_all_group_messages:
            logger.error(
                "The bot can read all group messages, so it won't start."
                " Turn privacy mode on in BotFather (ADR 0008)."
            )
            return 1
        await _check_backend(backend)
        # The reply to `/start` reads the same list.
        await _set_menus(bot, dispatcher["commands"])
        bot.session.middleware(_record_answered_polls)
        logger.info("The bot starts polling", extra={"contract_version": CONTRACT_VERSION})
        # aiogram returns from polling when a signal stops it, and leaves the session open.
        notifications = NotificationLoop(bot, backend, clock=clock, wait=wait, new_uuid=new_uuid)
        async with _delivering(notifications):
            await dispatcher.start_polling(bot, close_bot_session=False)
        return 0
    finally:
        await bot.session.close()


@asynccontextmanager
async def _delivering(notifications: NotificationLoop) -> AsyncIterator[None]:
    """Run the loop inside this context. At the end, wait until it has acked what it sent."""
    running = asyncio.create_task(notifications.run())
    try:
        yield
    finally:
        notifications.stop()
        await running


async def _record_answered_polls[T](
    make_request: NextRequestMiddlewareType[T], bot: Bot, method: TelegramMethod[T]
) -> Response[T]:
    response = await make_request(bot, method)
    if isinstance(method, GetUpdates):
        record_poll()
    return response


async def _check_backend(backend: BackendClient) -> None:
    """Warn about a backend that is down or older than the bot's contract. Never stop the bot."""
    try:
        health = await backend.get_health()
    except BackendError:
        logger.warning("The backend gave no usable answer to GET /health", exc_info=True)
        return
    if not health.ok:
        logger.warning("The backend can't reach its database")
    if health.api_version < ApiVersion.parse(CONTRACT_VERSION):
        logger.warning(
            "The bot's contract is newer than the backend's",
            extra={
                "contract_version": CONTRACT_VERSION,
                "backend_version": str(health.api_version),
            },
        )


async def _set_menus(bot: Bot, commands: Sequence[Command]) -> None:
    """Set the commands that Telegram suggests in private chats and in group chats.

    Every command works without a menu, so a failure never stops the bot. The next start tries
    again.
    """
    try:
        for chat, scope in (
            (Chats.PRIVATE, BotCommandScopeAllPrivateChats()),
            (Chats.GROUP, BotCommandScopeAllGroupChats()),
        ):
            menu = [
                BotCommand(command=command.name, description=command.description)
                for command in commands_in(chat, commands)
            ]
            await bot.set_my_commands(menu, scope, request_timeout=_MENU_TIMEOUT_SECONDS)
    except AiogramError:
        logger.warning("The bot couldn't set the command menus", exc_info=True)
