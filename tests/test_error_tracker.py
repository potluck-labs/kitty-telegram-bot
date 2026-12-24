"""The bot reports crashes to Sentry's EU region, and no personal data goes with them."""

import asyncio
import logging

import pytest
import respx
import sentry_sdk
from aiogram import Bot, Router
from aiogram.types import Message, Update

from kitty_bot import app
from kitty_bot.app import run
from kitty_bot.backend import Actor, HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from tests.harness.backend import BACKEND_URL
from tests.harness.error_tracker import EU_DSN, FakeSentry
from tests.harness.logs import LogOutput
from tests.harness.settings import set_settings
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message

ZELDA_ID = 7345550199
ZELDA = {"id": ZELDA_ID, "is_bot": False, "first_name": "Zeldamina", "username": "zelda_porto"}
ZELDAS_CHAT = {"id": ZELDA_ID, "type": "private", "first_name": "Zeldamina"}


async def crash_in_a_backend_call(message: Message, backend: HttpBackendClient) -> None:
    """Stand in for a handler with a bug. Every frame below it holds personal data."""
    sender = message.from_user
    assert sender is not None
    try:
        await backend.create_user(
            Actor(str(sender.id), sender.username),
            notice_version=1,
            first_name=sender.first_name,
            idempotency_key="tg:msg:7",
        )
    except ValueError as error:
        raise RuntimeError(f"{sender.first_name} sent {message.text}") from error


@respx.mock(base_url=BACKEND_URL)
async def test_a_handler_crash_is_reported_without_personal_data(
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    respx_mock.get("/health").respond(200, headers={"Kitty-API-Version": "1.1.0"})
    respx_mock.post("/v1/users").mock(side_effect=ValueError("@zelda_porto is 7345550199"))
    router = Router()
    router.message.register(crash_in_a_backend_call)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend, acts_on=lambda _: True)
    dispatcher.include_router(router)
    update = {"update_id": 1, "message": message(ZELDA, ZELDAS_CHAT, "4711 truffles")}
    telegram.deliver(Update.model_validate(update))
    start_error_tracker(EU_DSN, sentry)

    running = asyncio.create_task(run(bot, dispatcher, http_backend))
    async with asyncio.timeout(5):
        await sentry.received.wait()
        await dispatcher.stop_polling()
        await running

    [event] = sentry.events()
    # respx adds its own cause to the ValueError.
    *_, cause, crash = event["exception"]["values"]
    assert (cause["type"], crash["type"]) == ("ValueError", "RuntimeError")
    assert crash["stacktrace"]["frames"][-1]["function"] == "crash_in_a_backend_call"
    assert "create_user" in [frame["function"] for frame in cause["stacktrace"]["frames"]]
    assert "user" not in event
    for private in ("7345550199", "zelda_porto", "Zeldamina", "4711 truffles", "channel-key"):
        assert private not in sentry.sent()
    for header in ("Authorization", "Kitty-Actor", "Kitty-Actor-Username"):
        assert header.lower() not in sentry.sent().lower()


def test_a_failed_poll_is_not_reported(sentry: FakeSentry) -> None:
    start_error_tracker(EU_DSN, sentry)

    # aiogram logs this each time that Telegram doesn't answer, and then polls again.
    logging.getLogger("aiogram.dispatcher").error("Failed to fetch updates - %s", "chat 5550001")

    assert sentry.envelopes() == []


def test_a_failure_that_the_bot_handles_is_not_reported(sentry: FakeSentry) -> None:
    start_error_tracker(EU_DSN, sentry)

    try:
        raise RuntimeError("chat 5550001")
    except RuntimeError:
        logging.getLogger("kitty_bot.sign_up").warning("A sign-up failed", exc_info=True)

    assert sentry.envelopes() == []


def test_a_crash_of_the_bot_is_reported_when_a_dsn_is_set(
    monkeypatch: pytest.MonkeyPatch, sentry: FakeSentry, restored_logging: None
) -> None:
    set_settings(monkeypatch, TELEGRAM_BOT_TOKEN="not a token", SENTRY_DSN=EU_DSN)

    assert app.main(sentry) != 0

    [event] = sentry.events()
    assert event["exception"]["values"][-1]["type"] == "TokenValidationError"
    assert sentry_sdk.get_client().options["dsn"] == EU_DSN


@pytest.mark.parametrize("dsn", [None, ""])
def test_nothing_is_reported_without_a_dsn(
    dsn: str | None,
    monkeypatch: pytest.MonkeyPatch,
    sentry: FakeSentry,
    restored_logging: None,
) -> None:
    set_settings(monkeypatch, TELEGRAM_BOT_TOKEN="not a token", SENTRY_DSN=dsn)

    assert app.main(sentry) != 0

    assert sentry.envelopes() == []
