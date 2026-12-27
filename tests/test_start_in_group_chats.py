"""Whole updates with `/start` in a group chat, which makes a Group from the chat."""

import asyncio
import logging
import traceback
from collections.abc import Callable, Iterator

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Update

from kitty_bot.app import run
from kitty_bot.backend import HttpBackendClient
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from tests.harness.backend import (
    BACKEND_URL,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    FakeBackend,
    Write,
    answer,
    chat_link,
    created_group,
    invite_code,
    new_group,
    problem,
)
from tests.harness.contract import check_request
from tests.harness.error_tracker import EU_DSN, FakeSentry
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    TELEGRAM_GROUP,
    ZELDA,
    ZELDA_ID,
    assert_no_trace,
    message,
    send,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

FLAT_CHAT: dict[str, object] = {"chat": {"chat_id": "-1001234567890", "title": "Flat 3B"}}
JOIN_BUTTON = ("Join", "https://t.me/kitty_test_bot?start=x7Kq_2-mPz")


@pytest.mark.parametrize("kind", ["group", "supergroup"])
@pytest.mark.parametrize("text", ["/start@kitty_test_bot", "/start@Kitty_Test_Bot ", "/start"])
async def test_start_in_a_chat_with_no_link_makes_a_group_and_posts_a_join_button(
    text: str, kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert backend.calls == ["getChat", "createGroup", "getInviteCode"]
    assert backend.writes == [Write(FLAT_CHAT, "tg:-1001234567890:7")]
    reply = sent_to_group(telegram)
    assert reply.text == "Flat 3B is ready. To join it, tap the button."
    assert links(reply) == [JOIN_BUTTON]
    assert logs.getvalue() == ""


NOT_LINKED = problem(404, "chat_not_linked")
NOT_A_MEMBER = "You aren't a Member of this Group. Ask a Member for the Join button."


async def test_start_from_a_member_posts_the_same_join_button_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP])

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "getInviteCode"]
    reply = sent_to_group(telegram)
    assert reply.text == "To join Flat 3B, tap the button."
    assert links(reply) == [JOIN_BUTTON]


async def test_start_from_a_user_who_is_not_a_member_gets_no_join_button(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    reply = sent_to_group(telegram)
    assert reply.text == NOT_A_MEMBER
    assert reply.reply_markup is None


@pytest.mark.parametrize(
    ("is_member", "text", "expected_links"),
    [(True, "To join Flat 3B, tap the button.", [JOIN_BUTTON]), (False, NOT_A_MEMBER, [])],
    ids=["a Member", "not a Member"],
)
async def test_start_goes_on_with_the_group_that_someone_else_made_a_moment_before(
    is_member: bool,
    text: str,
    expected_links: list[tuple[str, str]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_chat(NOT_LINKED, chat_link("Flat 3B"))
    backend.refuse_new_group(problem(409, "chat_already_linked"))
    backend.answer_directory(more_groups=[FLAT_GROUP] if is_member else [])

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls[:4] == ["getChat", "createGroup", "getChat", "getDirectory"]
    reply = sent_to_group(telegram)
    assert reply.text == text
    assert links(reply) == expected_links
    assert logs.getvalue() == ""


async def test_a_title_that_gives_no_name_asks_for_a_rename(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_new_group(new_group("Group chat"), name_from_fallback=True)

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP | {"title": "🏠🏠"})

    [create] = backend.writes
    assert create.body == {"chat": {"chat_id": "-1001234567890", "title": "🏠🏠"}}
    reply = sent_to_group(telegram)
    assert reply.text == (
        "Group chat is ready. To join it, tap the button."
        " To give it a better name, send /group@kitty_test_bot rename <name>."
    )
    assert links(reply) == [JOIN_BUTTON]


async def test_start_from_a_user_with_too_many_groups_says_that_no_group_was_made(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_new_group(problem(409, "limit_reached", limit="user_groups"))

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "createGroup"]
    reply = sent_to_group(telegram)
    assert reply.text == "You can be in at most 50 Groups, so this one wasn't made."
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_a_new_group_without_its_invite_code_is_ready_all_the_same(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_invite_code(problem(404, "not_found"))

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    reply = sent_to_group(telegram)
    assert reply.text == (
        "Flat 3B is ready, but its Join button didn't load."
        " Send /start@kitty_test_bot again to see it."
    )
    assert reply.reply_markup is None
    assert logs.messages("WARNING") == ["The Invite code of a new Group didn't load"]
    assert '"backend_code": "not_found"' in logs.getvalue()


# A chat has at most one Group, so it is safe to send the command again.
async def test_start_that_the_backend_fails_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.stop_answering()

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    reply = sent_to_group(telegram)
    assert reply.text == "Something went wrong on our side. Please send your command again shortly."
    assert logs.messages("WARNING") == ["A /start in a group chat failed"]


async def test_a_link_that_is_gone_again_after_the_refusal_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_new_group(problem(409, "chat_already_linked"))

    await send("/start@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "createGroup", "getChat"]
    assert sent_to_group(telegram).text.startswith("Something went wrong on our side.")


# Someone can send a code to a chat with a `startgroup` link or by hand.
@pytest.mark.parametrize("code", ["x7Kq_2-mPz", "\nx7Kq_2-mPz", "two words"])
async def test_start_with_a_code_in_a_group_chat_leaves_no_trace(
    code: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(f"/start@kitty_test_bot {code}", bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/start@other_bot", "our /start", "/starts"])
async def test_a_message_that_is_not_start_for_this_bot_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)


# These values are in no file name, function name, or fixed text, so a leaked one stands out.
ZELDAS_GROUP_CHAT = {"id": -1007346660288, "type": "supergroup", "title": "Windmuehle"}
INVITE_CODE = "Qz4_geheim-Einladung"
PRIVATE_VALUES = (
    INVITE_CODE,
    "Windmuehle",
    "1007346660288",
    "7345550199",
    "zelda_porto",
    "Zeldamina",
)
GROUPS_PATH = "/v1/groups"
INVITE_CODE_PATH = f"/v1/groups/{FLAT_GROUP_ID}/invite-code"


def assert_holds_no_private_value(output: str) -> None:
    found = [value for value in PRIVATE_VALUES if value.casefold() in output.casefold()]
    assert not found, f"The output holds {found}"


@pytest.fixture
def backend_api() -> Iterator[respx.MockRouter]:
    """The HTTP API of a backend where Zelda's chat has no link yet, and every call works."""
    with respx.mock(base_url=BACKEND_URL, assert_all_called=False) as router:
        router.get("/health").mock(return_value=answer(200))
        router.get("/v1/chats/-1007346660288").mock(return_value=NOT_LINKED)
        router.post(GROUPS_PATH).mock(return_value=created_group(new_group("Windmuehle")))
        router.get(INVITE_CODE_PATH).mock(return_value=invite_code(INVITE_CODE))
        yield router


def zeldas_start() -> Update:
    raw = message(ZELDA, ZELDAS_GROUP_CHAT, "/start@kitty_test_bot")
    return Update.model_validate({"update_id": 1, "message": raw})


async def test_start_in_a_group_chat_sends_requests_that_the_contract_allows(
    backend_api: respx.MockRouter, bot: Bot, telegram: FakeTelegram, http_backend: HttpBackendClient
) -> None:
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, zeldas_start())

    get_chat, create, get_code = [call.request for call in backend_api.calls]
    check_request("getChat", get_chat)
    check_request("createGroup", create)
    check_request("getInviteCode", get_code)
    assert create.headers["Idempotency-Key"] == "tg:-1007346660288:7"
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    assert links(reply) == [("Join", f"https://t.me/kitty_test_bot?start={INVITE_CODE}")]


def fail_to_connect(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"no connection for {request.url} {request.content!r}")


START_FAILED = ["A /start in a group chat failed"]
CODE_FAILED = ["The Invite code of a new Group didn't load"]
REUSED_KEY = problem(422, "idempotency_key_reused", detail="no: Windmuehle -1007346660288")


@pytest.mark.parametrize(
    ("method", "path", "answer_to", "warnings"),
    [
        pytest.param("POST", GROUPS_PATH, None, [], id="made"),
        pytest.param("POST", GROUPS_PATH, lambda _: REUSED_KEY, START_FAILED, id="refused Group"),
        pytest.param("POST", GROUPS_PATH, fail_to_connect, START_FAILED, id="failed call"),
        pytest.param(
            "POST",
            GROUPS_PATH,
            lambda _: answer(201, {"name": "Windmuehle"}),
            START_FAILED,
            id="unreadable Group",
        ),
        pytest.param(
            "GET", INVITE_CODE_PATH, fail_to_connect, CODE_FAILED, id="failed read of the code"
        ),
        pytest.param(
            "GET",
            INVITE_CODE_PATH,
            lambda _: answer(200, {"code": f"{INVITE_CODE}!"}),
            CODE_FAILED,
            id="a code outside the contract",
        ),
    ],
)
async def test_no_log_line_about_start_in_a_group_chat_holds_a_private_value(
    method: str,
    path: str,
    answer_to: Callable[[httpx.Request], httpx.Response] | None,
    warnings: list[str],
    backend_api: respx.MockRouter,
    bot: Bot,
    http_backend: HttpBackendClient,
    logs: LogOutput,
) -> None:
    if answer_to is not None:
        backend_api.request(method, path).mock(side_effect=answer_to)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)

    await dispatcher.feed_update(bot, zeldas_start())

    assert logs.messages("WARNING") == warnings
    assert_holds_no_private_value(logs.getvalue())


async def test_a_crash_leaves_the_invite_code_out_of_the_logs_the_report_and_the_exception(
    backend_api: respx.MockRouter,
    bot: Bot,
    telegram: FakeTelegram,
    http_backend: HttpBackendClient,
    sentry: FakeSentry,
    logs: LogOutput,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The exception holds the call that failed, and the button of that call holds the code.
    telegram.refuse(SendMessage, "Bad Request: not enough rights to send text messages")
    telegram.deliver(zeldas_start())
    start_error_tracker(EU_DSN, sentry)
    dispatcher = build_dispatcher(frozenset({ZELDA_ID}), http_backend)
    logging.getLogger().addHandler(caplog.handler)

    running = asyncio.create_task(run(bot, dispatcher, http_backend))
    async with asyncio.timeout(5):
        await sentry.received.wait()
        await dispatcher.stop_polling()
        await running

    [refused] = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert INVITE_CODE in repr(refused)
    [crash] = [line for line in logs.lines() if line["level"] == "ERROR"]
    assert crash["exception"][0]["type"] == "TelegramBadRequest"
    assert_holds_no_private_value(logs.getvalue())
    assert_holds_no_private_value(sentry.sent())
    [record] = [record for record in caplog.records if record.levelname == "ERROR"]
    assert record.exc_info
    text = "".join(traceback.format_exception(record.exc_info[1]))
    assert "not enough rights" in text
    assert INVITE_CODE not in text
