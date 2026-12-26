"""Whole updates with a tap on "I agree" go into the dispatcher, and the sender is signed up."""

import json
from typing import Any

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Message

from kitty_bot.backend import BackendClient, HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import BACKEND_URL, CREATED_USER, FakeBackend, problem
from tests.harness.commands import send_command
from tests.harness.contract import check_request, check_response
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import FakeTime
from tests.harness.updates import ANA, message, tap


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    telegram.answer(AnswerCallbackQuery, True)


@pytest.fixture
def sign_up_route(respx_mock: respx.MockRouter) -> respx.Route:
    check_response("createUser", CREATED_USER)
    return respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=CREATED_USER)


async def tap_agree(
    bot: Bot,
    backend: BackendClient,
    sender: dict[str, Any] = ANA,
    data: str | None = "sign_up:3",
) -> None:
    """Tap the button of a notice with version 3. By default, it came from `/start`."""
    await build_dispatcher(frozenset({sender["id"]}), backend).feed_update(bot, tap(data, sender))


def replies(telegram: FakeTelegram) -> list[SendMessage]:
    """The messages to Ana. The bot must also answer the tap, once, and do nothing else."""
    [answer] = [call for call in telegram.calls if isinstance(call, AnswerCallbackQuery)]
    assert answer.callback_query_id == "4382bfdwdsb323b2d9"
    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert len(messages) + 1 == len(telegram.calls)
    assert {call.chat_id for call in messages} == {5550001}
    return messages


async def test_a_tap_on_i_agree_signs_the_sender_up_and_welcomes_them(
    sign_up_route: respx.Route, bot: Bot, telegram: FakeTelegram, http_backend: HttpBackendClient
) -> None:
    await tap_agree(bot, http_backend)

    request = sign_up_route.calls.last.request
    check_request("createUser", request)
    assert request.headers["Authorization"] == "Bearer channel-key"
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers["Kitty-Actor-Username"] == "ana_berlin"
    assert request.headers["Idempotency-Key"] == "tg:cb:4382bfdwdsb323b2d9"
    assert json.loads(request.content) == {"notice_version": 3, "first_name": "Ana"}
    [welcome] = replies(telegram)
    assert welcome.text == "You're signed up. Welcome to Kitty!"


async def test_a_sender_with_no_username_signs_up_without_one(
    sign_up_route: respx.Route, bot: Bot, http_backend: HttpBackendClient
) -> None:
    await tap_agree(bot, http_backend, {k: v for k, v in ANA.items() if k != "username"})

    request = sign_up_route.calls.last.request
    check_request("createUser", request)
    assert "Kitty-Actor-Username" not in request.headers


async def test_a_command_from_an_unknown_person_signs_them_up_and_asks_them_to_resend_it(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_directory(problem(403, "actor_not_registered"))
    backend.answer_privacy_notice(3, "Kitty keeps your name.")

    await send_command(bot, backend)

    [notice] = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert notice.chat_id == 5550001
    assert notice.text == "Kitty keeps your name."
    [(label, data)] = buttons(notice)
    assert (label, data) == ("I agree", "sign_up_command:3")

    await tap_agree(bot, backend, data=data)

    assert backend.calls == ["getDirectory", "getPrivacyNotice", "createUser"]
    [_, welcome] = replies(telegram)
    assert welcome.text == (
        "You're signed up. Welcome to Kitty! Your command wasn't recorded, so please send it again."
    )


async def test_an_outdated_notice_from_a_command_still_asks_to_resend_the_command(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(
        problem(422, "validation_failed", {"notice_version": "notice_version_outdated"})
    )
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await tap_agree(bot, backend, data="sign_up_command:3")

    [notice] = replies(telegram)
    assert buttons(notice) == [("I agree", "sign_up_command:4")]


async def test_a_failed_sign_up_from_a_command_asks_for_the_command_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()

    await tap_agree(bot, backend, data="sign_up_command:3")

    [error] = replies(telegram)
    assert error.text == "Something went wrong on our side. Please send your command again shortly."


async def test_a_notice_for_a_command_that_cannot_be_shown_gets_a_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()
    backend.refuse_directory(problem(403, "actor_not_registered"))

    await send_command(bot, backend)

    [error] = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert error.text == "Something went wrong on our side. Please send your command again shortly."
    assert buttons(error) == []


async def test_a_sender_who_already_signed_up_is_told_so(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(problem(409, "already_registered"))

    await tap_agree(bot, backend)

    assert backend.calls == ["createUser"]
    [reply] = replies(telegram)
    assert reply.text == "You're already signed up."


async def test_an_outdated_notice_shows_the_current_one_with_a_new_button(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(
        problem(422, "validation_failed", {"notice_version": "notice_version_outdated"})
    )
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await tap_agree(bot, backend)

    assert backend.calls == ["createUser", "getPrivacyNotice"]
    [notice] = replies(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "sign_up:4")]


async def test_a_failed_sign_up_gets_a_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()

    await tap_agree(bot, backend)

    [error] = replies(telegram)
    assert error.text == "Something went wrong on our side. Please send /start again shortly."


async def test_a_backend_that_stays_down_for_30_seconds_gets_a_short_error(
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    time: FakeTime,
) -> None:
    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(side_effect=httpx.ConnectError("refused"))

    await tap_agree(bot, http_backend)

    assert 28 <= time.now <= 30
    [error] = replies(telegram)
    assert error.text == "Something went wrong on our side. Please send /start again shortly."


async def test_a_backend_that_is_back_after_25_seconds_still_signs_the_sender_up(
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    time: FakeTime,
) -> None:
    def deploy(request: httpx.Request) -> httpx.Response:
        if time.now < 25:
            raise httpx.ConnectError("refused", request=request)
        return CREATED_USER

    respx_mock.post(f"{BACKEND_URL}/v1/users").mock(side_effect=deploy)

    await tap_agree(bot, http_backend)

    [welcome] = replies(telegram)
    assert welcome.text == "You're signed up. Welcome to Kitty!"


async def test_a_refusal_the_bot_has_no_reply_for_gets_a_short_error_and_logs_the_code(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_sign_up(problem(409, "request_in_progress"))

    await tap_agree(bot, backend)

    [error] = replies(telegram)
    assert error.text == "Something went wrong on our side. Please send /start again shortly."
    [line] = logs.lines()
    assert line["level"] == "WARNING"
    assert line["backend_code"] == "request_in_progress"


async def test_a_tap_too_old_to_answer_still_signs_the_sender_up(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    telegram.refuse(
        AnswerCallbackQuery,
        "Bad Request: query is too old and response timeout expired or query ID is invalid",
    )

    await tap_agree(bot, backend)

    assert backend.calls == ["createUser"]
    [welcome] = replies(telegram)
    assert welcome.text == "You're signed up. Welcome to Kitty!"


@pytest.mark.parametrize(
    ("answer", "warnings"),
    [
        pytest.param(CREATED_USER, [], id="signed up"),
        pytest.param(httpx.Response(502), ["A sign-up failed"], id="failed"),
    ],
)
async def test_a_whole_sign_up_leaves_no_personal_data_in_the_logs(
    answer: httpx.Response,
    warnings: list[str],
    respx_mock: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    route = respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=answer)
    sender = {
        "id": 7391846205,
        "is_bot": False,
        "first_name": "Zephyrine",
        "username": "zeph_quill",
    }

    await tap_agree(bot, http_backend, sender)

    assert route.called
    assert logs.messages("WARNING") == warnings
    for personal in ("7391846205", "Zephyrine", "zeph_quill"):
        assert personal not in logs.getvalue()
