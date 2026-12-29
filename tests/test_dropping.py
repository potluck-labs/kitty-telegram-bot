"""Whole updates go into the dispatcher. The first handler drops what it must (ADR 0008)."""

import logging
from typing import Any

import pytest
from aiogram import Bot, Router
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

from kitty_bot.backend import BackendClient
from kitty_bot.config import Settings
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.settings import set_settings
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import ANA, BEN, TELEGRAM_GROUP, assert_no_trace, message

TELEGRAM_CHANNEL = {"id": -1009876543210, "type": "channel", "title": "News"}
MEMBER = {"status": "member", "user": ANA}
# One update of each kind the bot could get from a person.
UPDATES_FROM_ANA = [
    pytest.param({"update_id": 1, kind: body}, id=kind)
    for kind, body in {
        "message": message(ANA),
        "edited_message": message(ANA, TELEGRAM_GROUP) | {"edit_date": 1764000001},
        "callback_query": {
            "id": "99",
            "from": ANA,
            "chat_instance": "1",
            "data": "x",
            "message": message(BEN),
        },
        "my_chat_member": {
            "chat": TELEGRAM_GROUP,
            "from": ANA,
            "date": 1764000000,
            "old_chat_member": MEMBER,
            "new_chat_member": MEMBER,
        },
        "inline_query": {"id": "98", "from": ANA, "query": "x", "offset": ""},
    }.items()
]


NO_SENDER = [
    pytest.param(
        {"update_id": 1, "channel_post": message(None, TELEGRAM_CHANNEL)}, id="channel_post"
    ),
    pytest.param({"update_id": 1, "message": message(None, TELEGRAM_GROUP)}, id="message"),
    pytest.param({"update_id": 1}, id="kind unknown to aiogram"),
]


async def act(event: object, bot: Bot, backend: BackendClient) -> None:
    """A handler that does everything a dropped update must not do."""
    logging.getLogger("kitty_bot.probe").info("handled")
    await backend.get_health()
    await bot.send_message(chat_id=1, text="handled")


def acting_router() -> Router:
    router = Router()
    for kind in ("message", "edited_message", "callback_query", "my_chat_member", "inline_query"):
        router.observers[kind].register(act)
    router.channel_post.register(act)
    return router


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


def allowlist(monkeypatch: pytest.MonkeyPatch, allowed_users: str | None) -> frozenset[int]:
    set_settings(monkeypatch, ALLOWED_USERS=allowed_users)
    return Settings().allowed_users


async def feed_to_acting_bot(
    update: dict[str, Any], allowed_users: frozenset[int], bot: Bot, backend: FakeBackend
) -> None:
    """Feed an update to a bot that would act on every update the allowlist lets through."""
    dispatcher = build_dispatcher(allowed_users, backend, acts_on=lambda _: True)
    dispatcher.include_router(acting_router())
    await dispatcher.feed_update(bot, Update.model_validate(update))


@pytest.mark.parametrize("update", UPDATES_FROM_ANA)
async def test_a_sender_on_the_allowlist_gets_through(
    update: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    allowed = allowlist(monkeypatch, " 5550009, 5550001 ,")

    await feed_to_acting_bot(update, allowed, bot, backend)

    assert [type(call) for call in telegram.calls] == [SendMessage]
    assert backend.calls == ["getHealth"]
    assert logs.messages("INFO") == ["handled"]


@pytest.mark.parametrize(
    "allowed_users",
    [
        pytest.param("5550002", id="sender not listed"),
        pytest.param("", id="empty"),
        pytest.param(None, id="missing"),
    ],
)
@pytest.mark.parametrize("update", UPDATES_FROM_ANA)
async def test_a_sender_outside_the_allowlist_leaves_no_trace(
    update: dict[str, Any],
    allowed_users: str | None,
    monkeypatch: pytest.MonkeyPatch,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    allowed = allowlist(monkeypatch, allowed_users)

    await feed_to_acting_bot(update, allowed, bot, backend)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("update", NO_SENDER)
async def test_an_update_with_no_sender_leaves_no_trace(
    update: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await feed_to_acting_bot(update, frozenset({5550001, 5550002}), bot, backend)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("update", UPDATES_FROM_ANA)
async def test_an_update_the_bot_does_not_act_on_leaves_no_trace(
    update: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    # The sender is on the allowlist, and nothing overrides what the bot acts on.
    dispatcher = build_dispatcher(frozenset({5550001}), backend)
    dispatcher.include_router(acting_router())

    await dispatcher.feed_update(bot, Update.model_validate(update))

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize(
    "data",
    [
        *("sign_up:x", "sign_up:3:4", "sign_up", "sign_up_command:x", "accept_notice:x"),
        # test_transaction_buttons.py has every way that this data can be wrong.
        pytest.param("tx:burn:AYkKXayWd0u8zrMCCZqAXQ:1", id="unknown action on a Transaction"),
        pytest.param("tx:delete:AYkKXayWd0u8zrMCCZqAX:1", id="malformed Transaction id"),
        pytest.param("tx:delete:AYkKXayWd0u8zrMCCZqAXQ:0", id="bad revision"),
    ],
)
async def test_a_tap_with_button_data_the_bot_never_made_leaves_no_trace(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    query = {"id": "99", "from": ANA, "chat_instance": "1", "data": data, "message": message(None)}
    dispatcher = build_dispatcher(frozenset({5550001}), backend)
    dispatcher.include_router(acting_router())

    await dispatcher.feed_update(
        bot, Update.model_validate({"update_id": 1, "callback_query": query})
    )

    assert_no_trace(telegram, backend, logs)
