"""Whole updates with `/timezone` in the private chat."""

import json
from datetime import UTC, datetime

import pytest
import respx
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot.backend import HttpBackendClient
from tests.harness.backend import (
    BACKEND_URL,
    CHANGED_TIME_ZONE,
    DIRECTORY,
    FakeBackend,
    problem,
)
from tests.harness.contract import check_request, check_response
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


@pytest.mark.parametrize(
    ("now", "local_time"),
    [
        (datetime(2026, 11, 20, 14, 5, tzinfo=UTC), "15:05"),
        # Summer time.
        (datetime(2026, 7, 20, 14, 5, tzinfo=UTC), "16:05"),
    ],
)
async def test_timezone_shows_the_time_zone_of_the_sender_and_the_time_there_now(
    now: datetime,
    local_time: str,
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
) -> None:
    check_response("getDirectory", DIRECTORY)
    route = respx_mock.get(f"{BACKEND_URL}/v1/me/directory").mock(return_value=DIRECTORY)

    await send("/timezone", bot, http_backend, clock=lambda: now)

    [call] = route.calls
    check_request("getDirectory", call.request)
    assert call.request.headers["Kitty-Actor"] == "5550001"
    [reply] = sent(telegram)
    assert reply.text == f"Your time zone is Europe/Berlin. The time there is now {local_time}."


async def test_timezone_with_a_city_changes_the_time_zone(
    respx_mock: respx.MockRouter, bot: Bot, telegram: FakeTelegram, http_backend: HttpBackendClient
) -> None:
    check_response("setTimeZone", CHANGED_TIME_ZONE)
    route = respx_mock.put(f"{BACKEND_URL}/v1/me/time-zone").mock(return_value=CHANGED_TIME_ZONE)

    await send("/timezone lisbon", bot, http_backend)

    [call] = route.calls
    check_request("setTimeZone", call.request)
    assert call.request.headers["Kitty-Actor"] == "5550001"
    assert call.request.headers["Idempotency-Key"] == "tg:5550001:7"
    assert json.loads(call.request.content) == {"time_zone": "Europe/Lisbon"}
    [reply] = sent(telegram)
    assert reply.text == (
        "Your time zone is now Europe/Lisbon. Only Transactions recorded from now on use it."
        " Earlier Transaction dates don't change."
    )


@pytest.mark.parametrize(
    ("text", "explanation"),
    [
        (
            "/timezone +01:00",
            "UTC offsets don't follow summer time. Send a city, such as /timezone lisbon.",
        ),
        (
            "/timezone san",
            '"san" could be America/Argentina/San_Juan, America/Argentina/San_Luis,'
            " America/Santa_Isabel, America/Santarem, America/Santiago, America/Santo_Domingo,"
            " or Europe/San_Marino.",
        ),
    ],
)
async def test_timezone_with_a_name_that_means_no_single_zone_changes_nothing(
    text: str, explanation: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (f"{explanation}\n\nUsage: /timezone [zone]\nExample: /timezone lisbon")


async def test_a_time_zone_that_the_backend_does_not_know_gets_a_reply_that_asks_for_a_city(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_time_zone(problem(422, "validation_failed", {"time_zone": "time_zone_unknown"}))

    await send("/timezone Asia/Calcutta", bot, backend)

    assert backend.calls == ["setTimeZone"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Kitty can't use the time zone Asia/Calcutta. Send another city, such as /timezone lisbon."
    )


async def test_a_change_that_the_backend_refuses_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_time_zone(problem(422, "idempotency_key_reused"))

    await send("/timezone lisbon", bot, backend)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send your command again shortly."
