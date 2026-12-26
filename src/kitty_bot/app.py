"""Starts the bot: settings, startup checks, then long polling (ADR 0006)."""

import asyncio
import logging
import sys
import time

from aiogram import Bot, Dispatcher
from aiogram.client.session.middlewares.base import NextRequestMiddlewareType
from aiogram.methods import GetUpdates, Response, TelegramMethod
from pydantic import ValidationError
from sentry_sdk.transport import Transport

from kitty_bot.backend import ApiVersion, BackendClient, BackendError, HttpBackendClient, open_http
from kitty_bot.channel_api import CONTRACT_VERSION
from kitty_bot.config import Settings
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from kitty_bot.health import record_poll
from kitty_bot.logs import configure_logging
from kitty_bot.telegram import TelegramSession

logger = logging.getLogger(__name__)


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


async def run(bot: Bot, dispatcher: Dispatcher, backend: BackendClient) -> int:
    """Check Telegram and the backend, then poll until a signal stops the bot."""
    try:
        if (await bot.me()).can_read_all_group_messages:
            logger.error(
                "The bot can read all group messages, so it won't start."
                " Turn privacy mode on in BotFather (ADR 0008)."
            )
            return 1
        await _check_backend(backend)
        bot.session.middleware(_record_answered_polls)
        logger.info("The bot starts polling", extra={"contract_version": CONTRACT_VERSION})
        await dispatcher.start_polling(bot, close_bot_session=False)
        return 0
    finally:
        await bot.session.close()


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
