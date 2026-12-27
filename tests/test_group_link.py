"""Whole updates that link a Group to a group chat: `/group link`, and the tap on its button.

`test_groups.py` has the same button after `/group new`.
"""

from collections.abc import Callable

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Update

from kitty_bot.backend import HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import (
    BACKEND_URL,
    CASH,
    FLAT_GROUP,
    FakeBackend,
    Write,
    answer,
    chat_link,
    linked_chat,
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
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    TELEGRAM_GROUP,
    ZELDA,
    ZELDA_ID,
    assert_points_to_private_chat,
    message,
    send,
    sent,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

LISBON_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}


async def test_group_link_replies_with_a_button_that_works_once(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_link_code("Lk7_t-9Zp", group_id=str(LISBON_GROUP["id"]))

    await send("/group link in:lisbon", bot, backend)

    assert backend.calls == ["getDirectory", "createChatLinkCode"]
    assert backend.writes == [Write(None, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == (
        "To record for Lisbon trip in a group chat, tap the button and choose the chat."
        " The button works once, for 1 hour."
    )
    assert links(reply) == [
        ("Add to a group chat", "https://t.me/kitty_test_bot?startgroup=Lk7_t-9Zp")
    ]
    assert logs.getvalue() == ""


async def test_group_link_asks_a_user_with_several_groups_to_name_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/group link", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        "You are in more than one Group: Flat 3B and Lisbon trip."
        " Name one with in:, such as in:flat-3b.\n\n"
        "Usage: /group link [in:]\nExample: /group link in:flat-3b"
    )


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/group link in:personal",
            problem(409, "personal_group_restricted"),
            "A Personal Group can't have a chat.",
            id="Personal Group",
        ),
        pytest.param(
            "/group link in:lisbon",
            problem(409, "group_already_linked"),
            "Lisbon trip already has a chat. Send /group unlink first.",
            id="Group with a chat",
        ),
    ],
)
async def test_a_group_that_can_not_get_a_chat_gets_no_button(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.refuse_link_code(refusal)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createChatLinkCode"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_group_link_that_fails_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.refuse_link_code(problem(404, "not_found"))

    await send("/group link", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == "Something went wrong on our side. Please send your command again shortly."
    assert logs.messages("WARNING") == ["A command failed"]


@pytest.mark.parametrize("text", ["/group@kitty_test_bot link", "/group link in:lisbon"])
async def test_group_link_in_a_group_chat_points_to_the_private_chat(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    assert_points_to_private_chat(sent_to_group(telegram))


PORTUGAL = TELEGRAM_GROUP | {"title": "Portugal 🇵🇹"}
# What Telegram sends for the sender who chose the chat.
TAP = "/start@kitty_test_bot Lk7_t-9Zp"
LINK_PORTUGAL = Write(
    {"link_code": "Lk7_t-9Zp", "chat_id": "-1001234567890", "title": "Portugal 🇵🇹"},
    "tg:-1001234567890:7",
)
NEW_BUTTON = "To get a new one, send /group link in our private chat."


@pytest.mark.parametrize("kind", ["group", "supergroup"])
async def test_a_tap_links_the_chat_and_leaves_the_message_to_the_notification(
    kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(TAP, bot, backend, PORTUGAL | {"type": kind})

    assert backend.calls == ["linkChat"]
    assert backend.writes == [LINK_PORTUGAL]
    assert telegram.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("refusal", "reply_text"),
    [
        pytest.param(
            problem(409, "link_code_used"),
            f"This button has already been used. {NEW_BUTTON}",
            id="forwarded copy of a used button",
        ),
        pytest.param(
            problem(409, "link_code_expired"),
            f"This button worked for 1 hour, and that time is over. {NEW_BUTTON}",
            id="expired",
        ),
        pytest.param(
            problem(404, "link_code_unknown"),
            "This button doesn't work. A newer one replaced it, or the link is wrong."
            f" {NEW_BUTTON}",
            id="unknown",
        ),
        pytest.param(
            problem(403, "not_permitted"),
            "Only a Member of the Group can link it to a chat.",
            id="not a Member",
        ),
        pytest.param(
            problem(409, "group_already_linked"),
            "This Group already has a chat. Send /group unlink in our private chat first.",
            id="Group with another chat",
        ),
    ],
)
async def test_a_tap_that_the_backend_refuses_says_what_to_do(
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_link(refusal)

    await send(TAP, bot, backend, PORTUGAL)

    assert backend.calls == ["linkChat"]
    assert backend.writes == [LINK_PORTUGAL]
    reply = sent_to_group(telegram)
    assert reply.text == reply_text
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_a_tap_in_a_chat_that_has_a_group_names_that_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_link(problem(409, "chat_already_linked"))
    backend.answer_chat(chat_link("Lisbon trip"))

    await send(TAP, bot, backend, PORTUGAL)

    assert backend.calls == ["linkChat", "getChat"]
    assert backend.writes == [LINK_PORTUGAL]
    assert sent_to_group(telegram).text == (
        "This chat already records for Lisbon trip. Send /group@kitty_test_bot unlink here first."
    )
    assert logs.getvalue() == ""


# The link can go in the moment between the two calls, and then another tap works.
@pytest.mark.parametrize(
    "fail",
    [
        pytest.param(FakeBackend.stop_answering, id="no answer"),
        pytest.param(
            lambda backend: backend.refuse_link(problem(409, "chat_already_linked")),
            id="link that is gone again",
        ),
    ],
)
async def test_a_tap_that_fails_asks_for_another_tap(
    fail: Callable[[FakeBackend], None],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    fail(backend)

    await send(TAP, bot, backend, PORTUGAL)

    assert sent_to_group(telegram).text == (
        "Something went wrong on our side. Please tap the button again shortly."
    )
    assert logs.messages("WARNING") == ["A link of a chat failed"]


# Anyone can type any text after `/start`.
@pytest.mark.parametrize("typed", ["two words", "x" * 33, "código"])
async def test_text_that_can_not_be_a_link_code_never_reaches_the_backend(
    typed: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(f"/start@kitty_test_bot {typed}", bot, backend, PORTUGAL)

    assert backend.calls == []
    assert sent_to_group(telegram).text.startswith("This button doesn't work.")
    assert logs.getvalue() == ""


ZELDAS_GROUP_CHAT = {"id": -1007346660288, "type": "supergroup", "title": "Windmuehle"}
LINK_CODE = "Rv8_geheim-Kupplung"
PRIVATE_VALUES = ZELDAS_VALUES | {
    "Link code": LINK_CODE,
    "Group": "Bootstour",
    "chat": "Windmuehle",
    "id of the chat": "1007346660288",
}
CHATS_URL = f"{BACKEND_URL}/v1/chats"


def zeldas_tap() -> Update:
    raw = message(ZELDA, ZELDAS_GROUP_CHAT, f"/start@kitty_test_bot {LINK_CODE}")
    return Update.model_validate({"update_id": 1, "message": raw})


@pytest.mark.parametrize(
    ("answer_to", "warnings"),
    [
        pytest.param(lambda _: linked_chat("Bootstour"), [], id="linked"),
        pytest.param(lambda _: problem(409, "link_code_used", detail=LINK_CODE), [], id="refused"),
        pytest.param(
            lambda _: problem(422, "idempotency_key_reused", detail=LINK_CODE),
            ["A link of a chat failed"],
            id="refusal without its own reply",
        ),
        pytest.param(
            lambda _: answer(404, {"you_sent": LINK_CODE}),
            ["A link of a chat failed"],
            id="unreadable refusal",
        ),
        pytest.param(fail_to_connect, ["A link of a chat failed"], id="failed call"),
    ],
)
async def test_no_log_line_about_a_tap_holds_a_private_value(
    answer_to: Callable[[httpx.Request], httpx.Response],
    warnings: list[str],
    respx_mock: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    route = respx_mock.post(CHATS_URL).mock(side_effect=answer_to)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, zeldas_tap())

    request = route.calls.last.request
    check_request("linkChat", request)
    assert LINK_CODE in request.content.decode()
    assert logs.messages("WARNING") == warnings
    assert_holds_no_private_value(logs.getvalue(), PRIVATE_VALUES)


async def test_a_crash_after_a_tap_leaves_private_values_out_of_the_logs_and_the_report(
    respx_mock: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
) -> None:
    respx_mock.get(f"{BACKEND_URL}/health").mock(return_value=answer(200))
    respx_mock.post(CHATS_URL).mock(return_value=problem(409, "link_code_used", detail=LINK_CODE))
    telegram.refuse(SendMessage, f"Bad Request: can't answer {LINK_CODE}")
    telegram.deliver(zeldas_tap())
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await run_until_crash(bot, dispatcher, http_backend, sentry)

    assert_refused_message_leaks_nothing(logs, sentry, PRIVATE_VALUES)
