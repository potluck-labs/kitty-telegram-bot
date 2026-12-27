"""The loop that pulls Notifications, sends them, and acks them. No Telegram update starts it."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    ClientDecodeError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
    TelegramUnauthorizedError,
)
from aiogram.methods import GetUpdates, SendMessage
from aiogram.types import Update

from kitty_bot.app import run
from kitty_bot.backend import BackendError
from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.error_tracker import start_error_tracker
from kitty_bot.notification_loop import NotificationLoop
from tests.harness.backend import CHAT_ID, FakeBackend, member_joined, notification
from tests.harness.error_tracker import EU_DSN, FakeSentry
from tests.harness.logs import LogOutput
from tests.harness.private_values import ZELDAS_VALUES, assert_holds_no_private_value
from tests.harness.telegram import FakeTelegram
from tests.harness.time import TimeByHand, let_the_bot_act
from tests.harness.updates import ANA as ANA_ON_TELEGRAM
from tests.harness.updates import message

ANA, BEN, CARA = "5550001", "5550002", "5550003"
ZELDA = ZELDAS_VALUES["Telegram id"]

GENERIC = "Something happened in Kitty that I can't show you yet."

# What aiogram raises for each answer of Telegram. The message and the method hold personal data.
TO_ZELDA = SendMessage(chat_id=ZELDA, text="Zeldamina joined Windmuehle")
BLOCKED = TelegramForbiddenError(TO_ZELDA, "Forbidden: bot was blocked by the user")
NEVER_OPENED = TelegramForbiddenError(
    TO_ZELDA, "Forbidden: bot can't initiate conversation with a user"
)
CHAT_GONE = TelegramBadRequest(TO_ZELDA, "Bad Request: chat not found")
SERVER_ERROR = TelegramServerError(TO_ZELDA, "Internal Server Error for Zeldamina")
NO_ANSWER = TelegramNetworkError(TO_ZELDA, "Request timeout error for Zeldamina")
PROXY_PAGE = ClientDecodeError("Failed to decode object", ValueError("no JSON"), "<html>")
TOO_FAST = TelegramRetryAfter(TO_ZELDA, "Too Many Requests: retry after 5", retry_after=5)
MIGRATED = TelegramMigrateToChat(TO_ZELDA, "Bad Request: upgraded", migrate_to_chat_id=-100735)
WRONG_TOKEN = TelegramUnauthorizedError(TO_ZELDA, "Unauthorized")

pytestmark = pytest.mark.usefixtures("started_bot")


@asynccontextmanager
async def running_loop(
    bot: Bot, backend: FakeBackend, hand_time: TimeByHand
) -> AsyncIterator[NotificationLoop]:
    """Run the loop until it only waits, and stop it after the test."""
    loop = NotificationLoop(bot, backend, clock=hand_time.clock, wait=hand_time.wait)
    running = asyncio.create_task(loop.run())
    try:
        await let_the_bot_act()
        yield loop
        loop.stop()
        async with asyncio.timeout(5):
            await running
    finally:
        running.cancel()


def sent(telegram: FakeTelegram) -> list[tuple[object, str]]:
    """The chat and the text of each message, in order. The bot must do nothing else."""
    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert messages == telegram.calls
    return [(call.chat_id, call.text) for call in messages]


async def test_member_joined_goes_to_a_user_and_to_a_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined("Ben", "Flat 3B", user=ANA)
    to_chat = member_joined("Cara", "Lisbon trip", chat=CHAT_ID)
    backend.queue_notifications(to_ana, to_chat)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B"), (CHAT_ID, "Cara joined Lisbon trip")]
    assert backend.acks == [(to_ana["id"], "delivered"), (to_chat["id"], "delivered")]


async def test_an_empty_pull_waits_2_seconds_before_the_next_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    async with running_loop(bot, backend, hand_time):
        assert backend.calls == ["leaseNotifications"]
        assert hand_time.waits == [2]
        backend.queue_notifications(member_joined(user=ANA))

        await hand_time.move(1.9)
        assert backend.calls == ["leaseNotifications"]

        await hand_time.move(0.1)
        assert backend.calls == ["leaseNotifications", "leaseNotifications", "ackNotifications"]
        assert len(sent(telegram)) == 1


async def test_a_full_pull_is_followed_by_another_at_once(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(*(member_joined(user=ANA) for _ in range(50)))
    backend.queue_notifications(member_joined("Cara", user=ANA))

    async with running_loop(bot, backend, hand_time):
        assert backend.calls == ["leaseNotifications", "ackNotifications"] * 2
        assert hand_time.now == 0
        assert hand_time.waits == [2]

    assert len(sent(telegram)) == 51


async def test_one_recipient_gets_their_notifications_in_order(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(
        member_joined("Ben", user=ANA),
        member_joined("Dora", user=CARA),
        member_joined("Emil", user=ANA),
        member_joined("Finn", user=ANA),
    )
    # Emil's message waits for Ben's, which Telegram takes only the second time.
    telegram.fail_sends(ANA, SERVER_ERROR)

    async with running_loop(bot, backend, hand_time):
        assert sent(telegram) == [(ANA, "Ben joined Flat 3B"), (CARA, "Dora joined Flat 3B")]
        await hand_time.move(1)

    assert [text for chat, text in sent(telegram) if chat == ANA] == [
        "Ben joined Flat 3B",
        "Ben joined Flat 3B",
        "Emil joined Flat 3B",
        "Finn joined Flat 3B",
    ]


@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(BLOCKED, id="bot blocked"),
        pytest.param(NEVER_OPENED, id="private chat never opened"),
        pytest.param(CHAT_GONE, id="chat gone"),
    ],
)
async def test_a_recipient_whom_telegram_refuses_is_unreachable_and_holds_up_no_one(
    refusal: Exception,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    to_zelda, to_ana, to_ben = (
        member_joined("Zeldamina", user=ZELDA),
        member_joined(user=ANA),
        member_joined(user=BEN),
    )
    backend.queue_notifications(to_zelda, to_ana, to_ben)
    telegram.fail_sends(ZELDA, refusal)

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == [2]

    assert sorted(backend.acks) == sorted(
        [
            (to_zelda["id"], "unreachable"),
            (to_ana["id"], "delivered"),
            (to_ben["id"], "delivered"),
        ]
    )
    assert backend.calls.count("ackNotifications") == 1
    assert len(sent(telegram)) == 3
    assert logs.messages("ERROR") == []
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(SERVER_ERROR, id="server error"),
        pytest.param(NO_ANSWER, id="no answer"),
        pytest.param(PROXY_PAGE, id="unreadable answer"),
        pytest.param(TOO_FAST, id="too fast"),
    ],
)
async def test_a_message_that_telegram_does_not_take_now_is_sent_again(
    error: Exception, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    telegram.fail_sends(ANA, error, error)

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == [1]
        await hand_time.move(1)
        assert hand_time.waits == [2]
        assert backend.acks == []
        await hand_time.move(2)
        assert backend.acks == [(to_ana["id"], "delivered")]

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B")] * 3


async def test_a_message_that_keeps_failing_is_not_acked_and_the_loop_goes_on(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    to_ben = member_joined(user=BEN)
    backend.queue_notifications(
        member_joined("Zeldamina", user=ZELDA), member_joined("Emil", user=ZELDA), to_ben
    )
    telegram.fail_sends(ZELDA, *[SERVER_ERROR] * 100)

    async with running_loop(bot, backend, hand_time):
        for _ in range(30):
            await hand_time.move(1)
        # The backend hands both out again when their leases run out. Emil's keeps its place.
        assert backend.acks == [(to_ben["id"], "delivered")]
        later = member_joined(user=ANA)
        backend.queue_notifications(later)
        await hand_time.move(2)

    assert backend.acks == [(to_ben["id"], "delivered"), (later["id"], "delivered")]
    assert (ZELDA, "Emil joined Flat 3B") not in sent(telegram)
    assert len(logs.messages("WARNING")) == 1
    assert logs.messages("ERROR") == []
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(MIGRATED, id="the chat has a new id"),
        pytest.param(WRONG_TOKEN, id="wrong bot token"),
    ],
)
async def test_a_failure_that_says_nothing_about_the_recipient_is_not_acked(
    error: Exception, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, error)

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == [2]

    assert len(sent(telegram)) == 1
    assert backend.acks == []


async def test_a_failed_pull_is_logged_and_the_next_one_works(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.fail_pulls(BackendError("the backend gave no readable answer"))

    async with running_loop(bot, backend, hand_time):
        assert sent(telegram) == []
        assert len(logs.messages("WARNING")) == 1
        await hand_time.move(2)

    assert backend.acks == [(to_ana["id"], "delivered")]
    # An outage of the backend is no crash of the bot, so it sends no crash report.
    assert logs.messages("ERROR") == []


async def test_a_bug_in_the_loop_is_reported_without_personal_data_and_the_loop_goes_on(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
    sentry: FakeSentry,
) -> None:
    start_error_tracker(EU_DSN, sentry)
    to_zelda, to_ana = member_joined("Zeldamina", user=ZELDA), member_joined(user=ANA)
    backend.queue_notifications(to_zelda, to_ana)
    backend.fail_pulls(KeyError("Zeldamina"))
    telegram.fail_sends(ZELDA, KeyError("Zeldamina"))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)

    assert backend.acks == [(to_ana["id"], "delivered")]
    assert len(logs.messages("ERROR")) == 2
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)
    crashes = [event["exception"]["values"][-1]["type"] for event in sentry.events()]
    assert crashes == ["KeyError", "KeyError"]
    assert_holds_no_private_value(sentry.sent(), ZELDAS_VALUES)


async def test_acks_that_fail_go_out_before_the_next_pull(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.fail_acks(BackendError("the backend gave no readable answer"))

    async with running_loop(bot, backend, hand_time):
        assert backend.acks == []
        await hand_time.move(2)
        assert backend.acks == [(to_ana["id"], "delivered")]
        assert backend.calls == [
            "leaseNotifications",
            "ackNotifications",
            "ackNotifications",
            "leaseNotifications",
        ]

    assert len(sent(telegram)) == 1


async def test_an_unknown_type_gets_a_generic_message_an_ack_and_a_warning_without_its_data(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    unknown = notification("moon_landed", {"by": "Zeldamina"}, user=ZELDA)
    backend.queue_notifications(unknown, is_in_contract=False)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(ZELDA, GENERIC)]
    assert backend.acks == [(unknown["id"], "delivered")]
    [warning] = [line for line in logs.lines() if line["level"] == "WARNING"]
    assert warning["notification_type"] == "moon_landed"
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


async def test_a_type_of_the_contract_that_the_bot_cannot_write_yet_gets_the_generic_message(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    warned = notification("inactivity_warning", {"erasure_on": "2027-06-01"}, user=ANA)
    backend.queue_notifications(warned)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(ANA, GENERIC)]
    assert backend.acks == [(warned["id"], "delivered")]
    assert len(logs.messages("WARNING")) == 1


async def test_shutdown_finishes_the_current_send_acks_it_and_pulls_no_more(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, second = member_joined("Ben", user=ANA), member_joined("Cara", user=ANA)
    backend.queue_notifications(first, second)
    telegram.hold_messages()

    async with running_loop(bot, backend, hand_time) as loop:
        loop.stop()
        await let_the_bot_act()
        assert backend.acks == []
        telegram.take_messages()

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B")]
    assert backend.acks == [(first["id"], "delivered")]
    assert backend.calls == ["leaseNotifications", "ackNotifications"]


async def test_shutdown_does_not_wait_to_send_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ben = member_joined(user=BEN)
    backend.queue_notifications(member_joined(user=ANA), to_ben)
    telegram.fail_sends(ANA, SERVER_ERROR)

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == [1]

    assert len(sent(telegram)) == 2
    assert backend.acks == [(to_ben["id"], "delivered")]


async def test_shutdown_tries_acks_that_failed_once_more(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.fail_acks(BackendError("the backend gave no readable answer"))

    async with running_loop(bot, backend, hand_time):
        assert backend.acks == []

    assert backend.acks == [(to_ana["id"], "delivered")]
    assert backend.calls.count("leaseNotifications") == 1


async def test_shutdown_does_not_wait_for_a_pull(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.hold_pulls()

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == []

    assert backend.calls == ["leaseNotifications"]


@asynccontextmanager
async def running_bot(bot: Bot, backend: FakeBackend, hand_time: TimeByHand) -> AsyncIterator[None]:
    """Run the whole bot until it only waits, and stop it after the test as a signal would."""
    dispatcher = build_dispatcher(frozenset({int(ANA)}), backend)
    running = asyncio.create_task(
        run(bot, dispatcher, backend, clock=hand_time.clock, wait=hand_time.wait)
    )
    try:
        await let_the_bot_act()
        yield
        async with asyncio.timeout(5):
            await dispatcher.stop_polling()
            assert await running == 0
    finally:
        running.cancel()


async def test_an_error_in_the_loop_does_not_stop_polling(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    backend.fail_pulls(KeyError("a bug"), BackendError("no answer"))
    start = {"update_id": 1, "message": message(ANA_ON_TELEGRAM, text="/start")}

    async with running_bot(bot, backend, hand_time):
        await hand_time.move(2)
        assert (len(logs.messages("ERROR")), len(logs.messages("WARNING"))) == (1, 1)
        polls = [call for call in telegram.calls if isinstance(call, GetUpdates)]
        assert len(polls) == 1
        telegram.deliver(Update.model_validate(start))
        await let_the_bot_act()

        replies = [call for call in telegram.calls if isinstance(call, SendMessage)]
        assert [reply.chat_id for reply in replies] == [int(ANA)]


async def test_the_bot_acks_what_it_sent_before_it_stops(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    telegram.hold_messages()

    async with running_bot(bot, backend, hand_time):
        assert backend.acks == []
        asyncio.get_running_loop().call_soon(telegram.take_messages)

    assert backend.acks == [(to_ana["id"], "delivered")]
