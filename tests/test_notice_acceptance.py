"""Whole updates from a User who must accept a new version of the privacy notice."""

import json
from typing import Any

import httpx
import pytest
import respx
from aiogram import Bot, Router
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Message, Update

from kitty_bot.backend import BackendClient, BackendError, HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import ACCEPTED_NOTICE, BACKEND_URL, FakeBackend, problem
from tests.harness.contract import check_request
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.updates import ANA, PRIVATE, TELEGRAM_GROUP, message

NOT_ACCEPTED = problem(403, "notice_not_accepted", current_version=4)
OUTDATED = problem(422, "validation_failed", {"version": "notice_version_outdated"})


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    telegram.answer(AnswerCallbackQuery, True)


async def answer_command(message: Message, backend: FakeBackend) -> None:
    """Stand in for a later command, which has its own answer to a failed call."""
    try:
        await backend.get_directory()
    except BackendError:
        await message.answer("The command failed.")


async def send_command(bot: Bot, backend: FakeBackend, chat: dict[str, Any] = PRIVATE) -> None:
    router = Router()
    router.message.register(answer_command)
    dispatcher = build_dispatcher(frozenset({5550001}), backend, acts_on=lambda _: True)
    dispatcher.include_router(router)
    update = {"update_id": 1, "message": message(ANA, chat, "/balance")}
    await dispatcher.feed_update(bot, Update.model_validate(update))


async def tap(
    data: str | None, bot: Bot, backend: BackendClient, sender: dict[str, Any] = ANA
) -> None:
    query = {
        "id": "4382bfdwdsb323b2d9",
        "from": sender,
        "chat_instance": "1",
        "data": data,
        "message": message(None, {"id": sender["id"], "type": "private"}),
    }
    update = Update.model_validate({"update_id": 2, "callback_query": query})
    await build_dispatcher(frozenset({sender["id"]}), backend).feed_update(bot, update)


def sent(telegram: FakeTelegram) -> list[SendMessage]:
    """The messages the bot sent. Each one must go to Ana's private chat."""
    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert {call.chat_id for call in messages} <= {5550001}
    return messages


async def test_a_user_who_must_accept_the_notice_sees_it_agrees_and_is_asked_to_resend(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_directory(NOT_ACCEPTED)
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await send_command(bot, backend)

    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "accept_notice:4")]

    await tap(buttons(notice)[0][1], bot, backend)

    assert backend.calls == ["getDirectory", "getPrivacyNotice", "acceptNotice"]
    [_, reply] = sent(telegram)
    assert reply.text == "Thanks! Please send your command again."
    [answer] = [call for call in telegram.calls if isinstance(call, AnswerCallbackQuery)]
    assert answer.callback_query_id == "4382bfdwdsb323b2d9"


@pytest.mark.parametrize("username", ["ana_berlin", None])
async def test_the_tap_sends_the_accepted_version_for_the_sender(
    username: str | None,
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
) -> None:
    route = respx_mock.post(f"{BACKEND_URL}/v1/me/notice-acceptances").mock(
        return_value=ACCEPTED_NOTICE
    )

    await tap("accept_notice:4", bot, http_backend, ANA | {"username": username})

    request = route.calls.last.request
    check_request("acceptNotice", request)
    assert request.headers["Kitty-Actor"] == "5550001"
    assert request.headers.get("Kitty-Actor-Username") == username
    assert request.headers["Idempotency-Key"] == "tg:cb:4382bfdwdsb323b2d9"
    assert json.loads(request.content) == {"version": 4}
    [reply] = sent(telegram)
    assert reply.text == "Thanks! Please send your command again."


async def test_an_outdated_version_on_the_tap_shows_the_current_notice_with_a_new_button(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_notice_acceptance(OUTDATED)
    backend.answer_privacy_notice(5, "Kitty keeps your name and currency.")

    await tap("accept_notice:4", bot, backend)

    assert backend.calls == ["acceptNotice", "getPrivacyNotice"]
    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name and currency."
    assert buttons(notice) == [("I agree", "accept_notice:5")]


async def test_the_notice_for_a_command_in_a_telegram_group_goes_to_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_directory(NOT_ACCEPTED)
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await send_command(bot, backend, TELEGRAM_GROUP)

    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name."


async def test_a_notice_that_cannot_be_shown_gets_a_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()
    backend.refuse_directory(NOT_ACCEPTED)

    await send_command(bot, backend)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send your command again shortly."
    assert buttons(error) == []


@pytest.mark.parametrize(
    ("answer", "warnings"),
    [
        pytest.param(ACCEPTED_NOTICE, [], id="accepted"),
        pytest.param(
            problem(403, "actor_not_registered"), ["A notice acceptance failed"], id="refused"
        ),
    ],
)
async def test_a_tap_leaves_no_personal_data_in_the_logs(
    answer: httpx.Response,
    warnings: list[str],
    respx_mock: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    respx_mock.post(f"{BACKEND_URL}/v1/me/notice-acceptances").mock(return_value=answer)
    sender = {
        "id": 7391846205,
        "is_bot": False,
        "first_name": "Zephyrine",
        "username": "zeph_quill",
    }

    await tap("accept_notice:4", bot, http_backend, sender)

    assert logs.messages("WARNING") == warnings
    for personal in ("7391846205", "Zephyrine", "zeph_quill"):
        assert personal not in logs.getvalue()


async def test_a_failed_acceptance_gets_a_short_error_and_logs_the_code(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_notice_acceptance(problem(409, "request_in_progress"))

    await tap("accept_notice:4", bot, backend)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send your command again shortly."
    [line] = logs.lines()
    assert line["level"] == "WARNING"
    assert line["backend_code"] == "request_in_progress"
