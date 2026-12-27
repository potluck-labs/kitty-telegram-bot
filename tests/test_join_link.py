"""Whole updates with `/start <code>`, which a Join link sends, go into the dispatcher."""

import traceback
from collections.abc import Callable
from typing import Any

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, SendMessage
from aiogram.types import Update

from kitty_bot.backend import BackendClient, HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import (
    BACKEND_URL,
    CREATED_USER,
    FLAT_GROUP,
    FakeBackend,
    answer,
    directory,
    joined,
    problem,
)
from tests.harness.contract import check_request
from tests.harness.error_tracker import FakeSentry, run_until_crash
from tests.harness.logs import LogOutput
from tests.harness.private_values import (
    ZELDAS_VALUES,
    assert_holds_no_private_value,
    assert_refused_message_leaks_nothing,
    fail_to_connect,
)
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.updates import BEN, ZELDA, ZELDA_ID, message, tap

JOIN_FAILED = "Something went wrong on our side. Please tap the link again shortly."

pytestmark = pytest.mark.usefixtures("started_bot")

BEN_NOVAK: dict[str, Any] = BEN | {"last_name": "Novak"}


def link_tap(sender: dict[str, Any], code: str = "Zk3_9-qWx") -> Update:
    """Build the update that Telegram sends when someone taps a Join link and then "Start"."""
    raw = message(sender, {"id": sender["id"], "type": "private"}, f"/start {code}")
    return Update.model_validate({"update_id": 1, "message": raw})


async def tap_link(
    bot: Bot,
    backend: BackendClient,
    sender: dict[str, Any] = BEN_NOVAK,
    code: str = "Zk3_9-qWx",
) -> None:
    dispatcher = build_dispatcher(frozenset({sender["id"]}), backend)
    await dispatcher.feed_update(bot, link_tap(sender, code))


async def tap_button(
    bot: Bot,
    telegram: FakeTelegram,
    backend: BackendClient,
    data: str | None,
    sender: dict[str, Any] = BEN_NOVAK,
) -> None:
    telegram.answer(AnswerCallbackQuery, True)
    dispatcher = build_dispatcher(frozenset({sender["id"]}), backend)
    await dispatcher.feed_update(bot, tap(data, sender))


def sent_to_ben(telegram: FakeTelegram) -> list[SendMessage]:
    """The messages the bot sent, all to Ben. It may answer taps, and must do nothing else."""
    calls = [call for call in telegram.calls if not isinstance(call, AnswerCallbackQuery)]
    messages = [call for call in calls if isinstance(call, SendMessage)]
    assert messages == calls
    assert {call.chat_id for call in messages} <= {BEN["id"]}
    return messages


async def test_a_user_who_taps_a_join_link_joins_at_once_and_sees_their_name(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_join("Flat 3B", "Ben N.")
    backend.answer_directory(more_groups=[FLAT_GROUP])

    await tap_link(bot, backend)

    [join] = backend.writes
    assert join.body == {"invite_code": "Zk3_9-qWx", "first_name": "Ben", "last_initial": "N"}
    assert join.idempotency_key == "tg:5550002:7"
    [reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You joined Flat 3B as Ben N. Change your name there with /member rename me <name>."
    )


@pytest.mark.parametrize(
    ("last_name", "last_initial"),
    [
        pytest.param(None, None, id="no last name"),
        pytest.param("🌊 Novak", None, id="an emoji first"),
        pytest.param("3rd", None, id="a digit first"),
        pytest.param("Žižek", "Ž", id="an accent"),
        pytest.param("Жуков", "Ж", id="Cyrillic"),
    ],
)
async def test_the_last_initial_is_one_letter_or_null(
    last_name: str | None, last_initial: str | None, bot: Bot, backend: FakeBackend
) -> None:
    await tap_link(bot, backend, BEN if last_name is None else BEN | {"last_name": last_name})

    [join] = backend.writes
    assert join.body == {
        "invite_code": "Zk3_9-qWx",
        "first_name": "Ben",
        "last_initial": last_initial,
    }


OTHER_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}


async def test_a_user_with_several_groups_is_told_to_name_the_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_join("Flat 3B", "Ben")
    backend.answer_directory(more_groups=[OTHER_GROUP, FLAT_GROUP])

    await tap_link(bot, backend)

    [reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You joined Flat 3B as Ben."
        " Change your name there with /member rename me <name> in:flat-3b."
    )


async def test_a_user_with_two_groups_of_the_same_name_is_told_to_rename_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_join("Flat", "Ben", warnings=["same_group_name"])
    backend.answer_directory(
        more_groups=[OTHER_GROUP | {"name": "Flat"}, FLAT_GROUP | {"name": "Flat"}]
    )

    await tap_link(bot, backend)

    [reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You joined Flat as Ben. Change your name there with /member rename me <name> in:flat."
        " You now have two Groups named Flat, so in:flat matches both."
        " Rename one with /group rename."
    )


@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(None, id="no answer"),
        pytest.param(problem(403, "notice_not_accepted", current_version=4), id="new notice"),
    ],
)
async def test_a_join_that_works_is_confirmed_even_if_the_directory_cannot_be_read(
    refusal: httpx.Response | None, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    if refusal is None:
        backend.stop_answering()
    else:
        backend.refuse_directory(refusal)
    backend.answer_join("Flat 3B", "Ben")

    await tap_link(bot, backend)

    # `in:` works with one Group too.
    [reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You joined Flat 3B as Ben."
        " Change your name there with /member rename me <name> in:flat-3b."
    )


@pytest.mark.parametrize(
    ("refusal", "reply"),
    [
        pytest.param(
            problem(409, "already_member"), "You are already in this Group.", id="already a Member"
        ),
        pytest.param(
            problem(404, "invite_code_unknown"),
            "This link doesn't work. Ask a Member of the Group for a new one.",
            id="unknown code",
        ),
        pytest.param(
            problem(409, "limit_reached", limit="group_members"),
            "This Group is full. A Group can have at most 50 Members.",
            id="full Group",
        ),
        pytest.param(
            problem(409, "limit_reached", limit="user_groups"),
            "You can be in at most 50 Groups, so you didn't join this one.",
            id="too many Groups",
        ),
        pytest.param(problem(409, "request_in_progress"), JOIN_FAILED, id="no reply of its own"),
    ],
)
async def test_a_refused_join_says_why(
    refusal: httpx.Response, reply: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_join(refusal)

    await tap_link(bot, backend)

    assert backend.calls == ["joinGroup"]
    [message] = sent_to_ben(telegram)
    assert message.text == reply


NOT_ACCEPTED = problem(403, "notice_not_accepted", current_version=4)


async def test_a_user_who_must_accept_a_new_notice_agrees_and_is_asked_to_tap_the_link_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_join(NOT_ACCEPTED)
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await tap_link(bot, backend)

    [notice] = sent_to_ben(telegram)
    assert notice.text == "Kitty keeps your name."
    [(label, data)] = buttons(notice)
    assert label == "I agree"

    await tap_button(bot, telegram, backend, data)

    assert backend.calls == ["joinGroup", "getPrivacyNotice", "acceptNotice"]
    [_, reply] = sent_to_ben(telegram)
    assert reply.text == "Thanks! Please tap the link again."


async def test_an_outdated_notice_after_a_link_still_asks_to_tap_the_link_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_notice_acceptance(
        problem(422, "validation_failed", {"version": "notice_version_outdated"})
    )
    backend.answer_privacy_notice(5, "Kitty keeps your name.")

    await tap_button(bot, telegram, backend, "accept_notice_link:4")

    [notice] = sent_to_ben(telegram)
    assert buttons(notice) == [("I agree", "accept_notice_link:5")]


async def test_a_failed_acceptance_after_a_link_asks_to_tap_the_link_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()

    await tap_button(bot, telegram, backend, "accept_notice_link:4")

    [error] = sent_to_ben(telegram)
    assert error.text == JOIN_FAILED


async def test_a_notice_after_a_link_that_cannot_be_shown_gets_a_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()
    backend.refuse_join(NOT_ACCEPTED)

    await tap_link(bot, backend)

    [error] = sent_to_ben(telegram)
    assert error.text == JOIN_FAILED
    assert buttons(error) == []


NOT_REGISTERED = problem(403, "actor_not_registered")


async def test_a_new_person_signs_up_and_joins_with_one_tap(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_join(NOT_REGISTERED)
    backend.answer_privacy_notice(3, "Kitty keeps your name.")

    await tap_link(bot, backend)

    assert backend.calls == ["joinGroup", "getPrivacyNotice"]
    [notice] = sent_to_ben(telegram)
    assert notice.text == "Kitty keeps your name."
    [(label, data)] = buttons(notice)
    assert (label, data) == ("I agree", "agree_join:3:Zk3_9-qWx")

    backend.answer_join("Flat 3B", "Ben N.")
    backend.answer_directory(more_groups=[FLAT_GROUP])
    await tap_button(bot, telegram, backend, data)

    assert backend.calls[2:] == ["createUser", "joinGroup", "getDirectory"]
    [_, sign_up, join] = backend.writes
    assert sign_up.body == {"notice_version": 3, "first_name": "Ben"}
    assert sign_up.idempotency_key == "tg:cb:4382bfdwdsb323b2d9"
    assert join.body == {"invite_code": "Zk3_9-qWx", "first_name": "Ben", "last_initial": "N"}
    assert join.idempotency_key == "tg:cb:4382bfdwdsb323b2d9:join"
    [_, reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You're signed up. Welcome to Kitty!"
        " You joined Flat 3B as Ben N. Change your name there with /member rename me <name>."
    )


async def test_a_person_who_signed_up_some_other_way_since_the_notice_still_joins(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(problem(409, "already_registered"))
    backend.answer_join("Flat 3B", "Ben")
    backend.answer_directory(more_groups=[FLAT_GROUP])

    await tap_button(bot, telegram, backend, "agree_join:3:Zk3_9-qWx")

    assert [write.idempotency_key for write in backend.writes] == [
        "tg:cb:4382bfdwdsb323b2d9",
        "tg:cb:4382bfdwdsb323b2d9:join",
    ]
    [reply] = sent_to_ben(telegram)
    assert reply.text == (
        "You joined Flat 3B as Ben. Change your name there with /member rename me <name>."
    )


async def test_an_outdated_notice_shows_the_current_one_with_the_same_invite_code(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(
        problem(422, "validation_failed", {"notice_version": "notice_version_outdated"})
    )
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await tap_button(bot, telegram, backend, "agree_join:3:Zk3_9-qWx")

    assert backend.calls == ["createUser", "getPrivacyNotice"]
    [notice] = sent_to_ben(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "agree_join:4:Zk3_9-qWx")]


async def test_a_failed_sign_up_does_not_try_to_join(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_sign_up(problem(409, "request_in_progress"))

    await tap_button(bot, telegram, backend, "agree_join:3:Zk3_9-qWx")

    assert backend.calls == ["createUser"]
    [error] = sent_to_ben(telegram)
    assert error.text == JOIN_FAILED


@pytest.mark.parametrize(
    ("refusal", "problem_reply"),
    [
        pytest.param(
            problem(404, "invite_code_unknown"),
            "This link doesn't work. Ask a Member of the Group for a new one.",
            id="unknown code",
        ),
        pytest.param(
            problem(409, "limit_reached", limit="group_members"),
            "This Group is full. A Group can have at most 50 Members.",
            id="full Group",
        ),
        pytest.param(problem(409, "request_in_progress"), JOIN_FAILED, id="no reply of its own"),
    ],
)
async def test_a_join_that_fails_after_the_sign_up_says_both(
    refusal: httpx.Response,
    problem_reply: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.refuse_join(refusal)

    await tap_button(bot, telegram, backend, "agree_join:3:Zk3_9-qWx")

    assert backend.calls == ["createUser", "joinGroup"]
    [reply] = sent_to_ben(telegram)
    assert reply.text == f"You're signed up. Welcome to Kitty! {problem_reply}"


@pytest.mark.parametrize(
    ("refuse_sign_up", "before"),
    [
        pytest.param(False, ["You're signed up. Welcome to Kitty!"], id="new User"),
        pytest.param(True, [], id="already a User"),
    ],
)
async def test_a_join_after_the_sign_up_that_needs_a_newer_notice_shows_it(
    refuse_sign_up: bool,
    before: list[str],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    if refuse_sign_up:
        backend.refuse_sign_up(problem(409, "already_registered"))
    backend.refuse_join(NOT_ACCEPTED)
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await tap_button(bot, telegram, backend, "agree_join:3:Zk3_9-qWx")

    *others, notice = sent_to_ben(telegram)
    assert [other.text for other in others] == before
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "accept_notice_link:4")]


LONGEST_CODE = "Zk3_9-qWxZk3_9-qWxZk3_9-qWxZk3_9"


async def test_the_longest_invite_code_fits_the_button_with_a_large_notice_version(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    assert len(LONGEST_CODE) == 32
    backend.refuse_join(NOT_REGISTERED)
    backend.answer_privacy_notice(2**63 - 1, "Kitty keeps your name.")

    await tap_link(bot, backend, code=LONGEST_CODE)

    [notice] = sent_to_ben(telegram)
    [(_, data)] = buttons(notice)
    assert data is not None
    assert data == f"agree_join:9223372036854775807:{LONGEST_CODE}"
    assert len(data.encode()) <= 64


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{LONGEST_CODE}x", id="too long"),
        pytest.param("Zk3:9", id="a colon"),
        pytest.param("Zk3 9", id="a space"),
        pytest.param("Žk3", id="a letter that is not ASCII"),
    ],
)
async def test_text_that_cannot_be_an_invite_code_is_a_link_that_does_not_work(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_join(NOT_REGISTERED)

    await tap_link(bot, backend, code=text)

    assert backend.calls == []
    [reply] = sent_to_ben(telegram)
    assert reply.text == "This link doesn't work. Ask a Member of the Group for a new one."
    assert buttons(reply) == []


ZELDA_QUILL = ZELDA | {"last_name": "Quillfeather"}
PRIVATE_VALUES = ZELDAS_VALUES | {
    "Invite code": "Zk3_9-qWx",
    "last name": "Quillfeather",
    "Group": "Windmuehle",
}


@pytest.fixture
def join_route(respx_mock: respx.MockRouter) -> respx.Route:
    """The route of `joinGroup` in the HTTP API. The test sets its answer."""
    respx_mock.get(f"{BACKEND_URL}/v1/me/directory").mock(return_value=directory())
    return respx_mock.post(f"{BACKEND_URL}/v1/memberships")


@pytest.mark.respx(assert_all_called=False)
@pytest.mark.parametrize(
    ("answer_to", "warnings"),
    [
        pytest.param(lambda _: joined("Windmuehle", "Zeldamina Q."), [], id="joined"),
        pytest.param(
            lambda _: problem(404, "invite_code_unknown", detail="no: Zk3_9-qWx"),
            [],
            id="refusal with its own reply",
        ),
        pytest.param(
            lambda _: problem(422, "idempotency_key_reused", detail="no: Zk3_9-qWx"),
            ["A join failed"],
            id="refusal without its own reply",
        ),
        pytest.param(fail_to_connect, ["A join failed"], id="failed call"),
        pytest.param(
            lambda _: answer(201, {"you_sent": "Zk3_9-qWx"}),
            ["A join failed"],
            id="unreadable answer",
        ),
    ],
)
async def test_no_log_line_about_a_join_holds_the_invite_code_or_personal_data(
    answer_to: Callable[[httpx.Request], httpx.Response],
    warnings: list[str],
    join_route: respx.Route,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    join_route.mock(side_effect=answer_to)

    await tap_link(bot, http_backend, ZELDA_QUILL)

    request = join_route.calls.last.request
    check_request("joinGroup", request)
    assert b"Zk3_9-qWx" in request.content
    assert logs.messages("WARNING") == warnings
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


async def test_the_exception_of_a_refused_join_does_not_hold_the_invite_code(
    join_route: respx.Route,
    bot: Bot,
    http_backend: HttpBackendClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    refusal = problem(422, "idempotency_key_reused", detail="no: Zk3_9-qWx")
    join_route.mock(return_value=refusal)

    await tap_link(bot, http_backend, ZELDA_QUILL)

    # The bot's own log lines leave out the text of an exception, and this looks at that text too.
    [record] = [record for record in caplog.records if record.name.startswith("kitty_bot")]
    assert record.exc_info
    text = "".join(traceback.format_exception(record.exc_info[1]))
    assert "the backend answered 422" in text
    assert_holds_no_private_value(text, PRIVATE_VALUES)
    assert_holds_no_private_value(caplog.text, PRIVATE_VALUES)


async def test_a_crash_after_a_join_leaves_the_invite_code_out_of_the_logs_and_the_report(
    join_route: respx.Route,
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=answer(200))
    join_route.mock(return_value=joined("Windmuehle", "Zeldamina Q."))
    telegram.refuse(SendMessage, "Bad Request: can't answer /start Zk3_9-qWx")
    telegram.deliver(link_tap(ZELDA_QUILL))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, PRIVATE_VALUES)


AGREE_AND_JOIN = "agree_join:3:Zk3_9-qWx"


@pytest.fixture
def sign_up_route(respx_mock: respx.MockRouter) -> respx.Route:
    """The route of `createUser` in the HTTP API. It signs the sender up, unless a test says not."""
    return respx_mock.post(f"{BACKEND_URL}/v1/users").mock(return_value=CREATED_USER)


@pytest.mark.respx(assert_all_called=False)
@pytest.mark.parametrize(
    ("sign_up", "join", "warnings"),
    [
        pytest.param(
            lambda _: CREATED_USER,
            lambda _: joined("Windmuehle", "Zeldamina Q."),
            [],
            id="signed up and joined",
        ),
        pytest.param(
            lambda _: CREATED_USER,
            lambda _: problem(422, "idempotency_key_reused", detail="no: Zk3_9-qWx"),
            ["A join failed"],
            id="refused join",
        ),
        pytest.param(
            lambda _: CREATED_USER, fail_to_connect, ["A join failed"], id="failed call to join"
        ),
        pytest.param(fail_to_connect, fail_to_connect, ["A sign-up failed"], id="failed sign-up"),
    ],
)
async def test_no_log_line_about_a_tap_that_joins_holds_the_invite_code_or_personal_data(
    sign_up: Callable[[httpx.Request], httpx.Response],
    join: Callable[[httpx.Request], httpx.Response],
    warnings: list[str],
    sign_up_route: respx.Route,
    join_route: respx.Route,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    sign_up_route.mock(side_effect=sign_up)
    join_route.mock(side_effect=join)

    await tap_button(bot, telegram, http_backend, AGREE_AND_JOIN, ZELDA_QUILL)

    check_request("createUser", sign_up_route.calls.last.request)
    if join_route.called:
        check_request("joinGroup", join_route.calls.last.request)
    assert logs.messages("WARNING") == warnings
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


async def test_a_crash_after_a_tap_that_joins_leaves_the_invite_code_out_of_the_report(
    sign_up_route: respx.Route,
    join_route: respx.Route,
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=answer(200))
    join_route.mock(return_value=joined("Windmuehle", "Zeldamina Q."))
    telegram.answer(AnswerCallbackQuery, True)
    telegram.refuse(SendMessage, "Bad Request: can't answer the tap on agree_join:3:Zk3_9-qWx")
    telegram.deliver(tap(AGREE_AND_JOIN, ZELDA_QUILL))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, PRIVATE_VALUES)


@pytest.mark.respx(assert_all_called=False)
async def test_a_notice_that_telegram_refuses_leaves_the_button_data_out_of_the_report(
    join_route: respx.Route,
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=answer(200))
    respx_mock.get(f"{BACKEND_URL}/v1/privacy-notice").mock(
        return_value=answer(200, {"version": 3, "markdown": "Kitty keeps your name."})
    )
    join_route.mock(return_value=NOT_REGISTERED)
    telegram.refuse(SendMessage, "Bad Request: BUTTON_DATA_INVALID agree_join:3:Zk3_9-qWx")
    telegram.deliver(link_tap(ZELDA_QUILL))
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, PRIVATE_VALUES)
