"""The loop that pulls Notifications, sends them, and acks them. No Telegram update starts it."""

import asyncio
from uuid import UUID

import pytest
from aiogram import Bot
from aiogram.exceptions import (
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

from kitty_bot.backend import BackendError, failure
from kitty_bot.error_tracker import start_error_tracker
from tests.harness.backend import (
    BENS_FLAT_MEMBER_ID,
    CASH,
    CHAT_ID,
    FLAT_GROUP_ID,
    LEASE_SECONDS,
    FakeBackend,
    Write,
    category,
    chat_linked,
    chat_unlinked,
    group_renamed,
    loan,
    member_joined,
    notification,
    problem,
    settlement,
    shared_expense,
    transaction_deleted,
    transaction_edited,
    transaction_recorded,
    untracked_money,
    untracked_money_added,
)
from tests.harness.error_tracker import EU_DSN, FakeSentry
from tests.harness.logs import LogOutput
from tests.harness.private_values import ZELDAS_VALUES, assert_holds_no_private_value
from tests.harness.receipts import SHORT_ID, receipt_buttons
from tests.harness.running import running_bot, running_loop
from tests.harness.telegram import FakeTelegram, buttons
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
NEW_CHAT_ID = "-1007351002003"
MIGRATED = TelegramMigrateToChat(
    TO_ZELDA,
    "Bad Request: group chat was upgraded to a supergroup chat",
    migrate_to_chat_id=int(NEW_CHAT_ID),
)
WRONG_TOKEN = TelegramUnauthorizedError(TO_ZELDA, "Unauthorized")


def no_answers(calls: int) -> list[BackendError]:
    """What the client raises when the backend doesn't answer, for this many calls."""
    return [BackendError("the backend gave no readable answer") for _ in range(calls)]


def too_fast(seconds: int) -> TelegramRetryAfter:
    """What aiogram raises when Telegram asks the bot to wait this long."""
    return TelegramRetryAfter(TO_ZELDA, "Too Many Requests for Zeldamina", retry_after=seconds)


pytestmark = pytest.mark.usefixtures("started_bot")


async def let_pass(hand_time: TimeByHand, seconds: int) -> None:
    """Let this much time pass in steps of 2 seconds, so the loop gets each of its turns."""
    for _ in range(seconds // 2):
        await hand_time.move(2)


def renewal_keys(backend: FakeBackend) -> list[int]:
    """Say for each renewal which UUID of the generator was its key. The first one is 1."""
    return [UUID(write.idempotency_key).int for write in backend.writes]


def sent(telegram: FakeTelegram) -> list[tuple[object, str]]:
    """The chat and the text of each message, in order. The bot must do nothing else."""
    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert messages == telegram.calls
    return [(call.chat_id, call.text) for call in messages]


def buttons_of_messages(telegram: FakeTelegram) -> list[list[tuple[str, str | None]]]:
    """The buttons of each message, in order."""
    return [buttons(call) for call in telegram.calls if isinstance(call, SendMessage)]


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


async def test_group_renamed_goes_to_a_user_and_to_a_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ben = group_renamed("Flat 3B", "Flat 3C", user=BEN)
    to_chat = group_renamed("Trip", "Lisbon trip", chat=CHAT_ID)
    backend.queue_notifications(to_ben, to_chat)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (BEN, "Ana renamed Flat 3B to Flat 3C."),
        (CHAT_ID, "Ana renamed Trip to Lisbon trip."),
    ]
    assert backend.acks == [(to_ben["id"], "delivered"), (to_chat["id"], "delivered")]


async def test_chat_linked_goes_to_the_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    linked = chat_linked("Ana", "Lisbon trip", chat_title="Portugal 🇵🇹", chat=CHAT_ID)
    backend.queue_notifications(linked)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(CHAT_ID, "Ana linked this chat to Lisbon trip.")]
    assert backend.acks == [(linked["id"], "delivered")]


async def test_an_unlink_by_a_member_goes_to_the_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    unlinked = chat_unlinked("Flat 3B", unlinked_by="Ana", chat=CHAT_ID)
    backend.queue_notifications(unlinked)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            CHAT_ID,
            "Ana unlinked this chat from Flat 3B. The Group and its Transactions stay.",
        )
    ]
    assert backend.acks == [(unlinked["id"], "delivered")]


async def test_a_removal_of_the_bot_from_the_chat_goes_to_each_user_member(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana, to_ben = (
        chat_unlinked("Flat 3B", chat_title="Flatmates 🏠", unlinked_by=None, user=user)
        for user in (ANA, BEN)
    )
    backend.queue_notifications(to_ana, to_ben)

    async with running_loop(bot, backend, hand_time):
        pass

    # `/start` in the chat would make a second Group, so the message must not name it.
    text = (
        "Kitty was removed from the chat Flatmates 🏠, so it no longer records for Flat 3B."
        " The Group stays. To link it to a chat again, send /group link."
    )
    assert sent(telegram) == [(ANA, text), (BEN, text)]
    assert backend.acks == [(to_ana["id"], "delivered"), (to_ben["id"], "delivered")]


# The contract doesn't say who `unlinked_by` is when the Group ends.
@pytest.mark.parametrize("unlinked_by", ["Ana", None])
async def test_the_end_of_a_group_goes_to_its_chat(
    unlinked_by: str | None,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    ended = chat_unlinked(
        "Flat 3B", unlinked_by=unlinked_by, reason="last_member_left", chat=CHAT_ID
    )
    backend.queue_notifications(ended)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            CHAT_ID,
            "The last User left Flat 3B, so the Group has ended."
            " This chat is no longer linked to it.",
        )
    ]
    assert backend.acks == [(ended["id"], "delivered")]


async def test_transaction_recorded_goes_to_each_other_party(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    item = shared_expense("Groceries", {"Ana": 1230, "Ben": 1230, "Cara": 1230}, merchant="Lidl")
    to_ben, to_cara = (transaction_recorded(item, my_share=1230, user=user) for user in (BEN, CARA))
    backend.queue_notifications(to_ben, to_cara)

    async with running_loop(bot, backend, hand_time):
        pass

    text = (
        "Ana recorded this Transaction. Your Share is €12.30.\n\n"
        "Expense €36.90 for Groceries at Lidl\n"
        "Group: Flat 3B\n"
        "Paid by Ana\n"
        "€12.30 each: Ana, Ben, Cara\n"
        "24 Nov 2025"
    )
    assert sent(telegram) == [(BEN, text), (CARA, text)]
    assert buttons_of_messages(telegram) == [receipt_buttons(), receipt_buttons()]
    assert backend.acks == [(to_ben["id"], "delivered"), (to_cara["id"], "delivered")]


async def test_untracked_money_added_goes_to_the_payer(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    item = shared_expense(
        "Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", paid_from=untracked_money(0)
    )
    to_ben = untracked_money_added(item, my_share=1500, user=BEN)
    backend.queue_notifications(to_ben)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            BEN,
            "Ana recorded that you paid €30.00 for Eating out in Flat 3B."
            " The money came from your Untracked money. Your Share is €15.00.",
        )
    ]
    assert buttons_of_messages(telegram) == [
        [("Pick an Account", f"tx:pick:{SHORT_ID}:1"), *receipt_buttons()]
    ]
    assert backend.acks == [(to_ben["id"], "delivered")]


async def test_transaction_edited_shows_the_changes_and_has_the_buttons_of_the_new_revision(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    previous = shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=CASH)
    current = shared_expense("Groceries", {"Ana": 2000, "Ben": 2000}, paid_from=CASH)
    to_ana = transaction_edited(previous, current, edited_by="Ben", user=ANA)
    backend.queue_notifications(to_ana)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            ANA,
            "Ben edited this Transaction.\n\n"
            "Amount: was €36.90, now €40.00\n"
            "Share of Ana, Ben: was €18.45 each, now €20.00 each\n\n"
            "This is how it is now:\n"
            "Expense €40.00 for Groceries from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€20.00 each: Ana, Ben\n24 Nov 2025",
        )
    ]
    assert buttons_of_messages(telegram) == [receipt_buttons(revision=2)]
    assert backend.acks == [(to_ana["id"], "delivered")]


async def test_transaction_deleted_says_what_it_was_and_has_no_buttons(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    # The contract doesn't say what `can_change` is now, and here it is still `true`.
    to_ben = transaction_deleted(
        shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}), deleted_by="Ana", user=BEN
    )
    backend.queue_notifications(to_ben)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            BEN,
            "Ana deleted this Transaction.\n\n"
            "Expense €36.90 for Groceries\nGroup: Flat 3B\nPaid by Ana\n"
            "€18.45 each: Ana, Ben\n24 Nov 2025",
        )
    ]
    assert buttons_of_messages(telegram) == [[]]
    assert backend.acks == [(to_ben["id"], "delivered")]


CANNOT_CHANGE = shared_expense("Groceries", {"Ana": 1230, "Ben": 1230}) | {"can_change": False}


@pytest.mark.parametrize(
    ("item", "start"),
    [
        pytest.param(
            transaction_recorded(CANNOT_CHANGE, my_share=1230, user=BEN),
            "Ana recorded this Transaction.",
            id="recorded",
        ),
        pytest.param(
            untracked_money_added(CANNOT_CHANGE, my_share=1230, user=BEN),
            "Ana recorded that you paid",
            id="Untracked money",
        ),
        # The edit took the rights away, so those before it don't count.
        pytest.param(
            transaction_edited(
                CANNOT_CHANGE | {"can_change": True}, CANNOT_CHANGE, edited_by="Ana", user=BEN
            ),
            "Ana edited this Transaction.",
            id="edited",
        ),
        pytest.param(
            transaction_deleted(CANNOT_CHANGE, deleted_by="Ana", user=BEN),
            "Ana deleted this Transaction.",
            id="deleted",
        ),
    ],
)
async def test_a_transaction_that_the_recipient_cannot_change_has_no_buttons(
    item: dict[str, object],
    start: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    backend.queue_notifications(item)

    async with running_loop(bot, backend, hand_time):
        pass

    [(_, text)] = sent(telegram)
    assert text.startswith(start)
    assert buttons_of_messages(telegram) == [[]]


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
        assert backend.calls == ["leaseNotifications", "leaseNotifications"]
        assert len(sent(telegram)) == 1


async def test_a_full_pull_is_followed_by_another_at_once(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(*(member_joined(user=ANA) for _ in range(50)))
    backend.queue_notifications(member_joined("Cara", user=ANA))

    async with running_loop(bot, backend, hand_time):
        assert backend.calls.count("leaseNotifications") == 2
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
    ],
)
async def test_a_message_that_telegram_does_not_take_now_is_sent_again(
    error: Exception, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    telegram.fail_sends(ANA, error, error)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(0.9)
        assert len(sent(telegram)) == 1
        await hand_time.move(0.1)
        assert len(sent(telegram)) == 2
        await hand_time.move(1.9)
        assert len(sent(telegram)) == 2
        assert backend.acks == []
        await hand_time.move(0.1)

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B")] * 3
    assert backend.acks == [(to_ana["id"], "delivered")]


async def test_a_message_that_is_sent_again_still_has_its_buttons(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    item = shared_expense("Groceries", {"Ana": 1230, "Ben": 1230})
    recorded = transaction_recorded(item, my_share=1230, user=BEN)
    backend.queue_notifications(recorded)
    telegram.fail_sends(BEN, SERVER_ERROR)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(1)

    first, second = sent(telegram)
    assert first == second
    assert buttons_of_messages(telegram) == [receipt_buttons(), receipt_buttons()]
    assert backend.acks == [(recorded["id"], "delivered")]


async def test_a_chat_waits_as_long_as_telegram_says_and_holds_up_no_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat, to_ana, to_ben = (
        member_joined(chat=CHAT_ID),
        member_joined(user=ANA),
        member_joined(user=BEN),
    )
    backend.queue_notifications(to_chat, to_ana)
    telegram.fail_sends(CHAT_ID, too_fast(40), too_fast(7))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert backend.acks == [(to_ana["id"], "delivered")]
        backend.queue_notifications(to_ben)
        await hand_time.move(2)
        await hand_time.move(2)
        assert backend.acks == [(to_ana["id"], "delivered"), (to_ben["id"], "delivered")]

        await hand_time.move(33.9)
        assert [chat for chat, _ in sent(telegram)].count(CHAT_ID) == 1
        await hand_time.move(0.1)
        assert [chat for chat, _ in sent(telegram)].count(CHAT_ID) == 2
        await hand_time.move(6.9)
        assert [chat for chat, _ in sent(telegram)].count(CHAT_ID) == 2
        await hand_time.move(0.1)

    assert [chat for chat, _ in sent(telegram)].count(CHAT_ID) == 3
    assert backend.acks[-1] == (to_chat["id"], "delivered")


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(
            '{"ok": true, "result": {"message_id": "Zeldamina"}}', id="unreadable message"
        ),
        pytest.param('{"ok": true, "result": "Zeldamina"}', id="no message"),
    ],
)
async def test_a_message_that_telegram_took_is_delivered_even_if_its_answer_is_unreadable(
    content: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    to_zelda = member_joined("Zeldamina", user=ZELDA)
    backend.queue_notifications(to_zelda)
    telegram.answer_send_with(ZELDA, 200, content)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)

    assert len(sent(telegram)) == 1
    assert backend.acks == [(to_zelda["id"], "delivered")]
    assert len(logs.messages("WARNING")) == 1
    assert logs.messages("ERROR") == []
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


@pytest.mark.parametrize(
    ("status", "content"),
    [
        pytest.param(502, "<html>Bad Gateway</html>", id="error page"),
        pytest.param(200, "<html>Welcome</html>", id="page with status 200"),
        pytest.param(200, '["ok"]', id="JSON of something else"),
        pytest.param(500, '{"ok": false, "description": []}', id="unreadable failure"),
    ],
)
async def test_a_message_is_sent_again_after_an_answer_that_does_not_say_it_was_taken(
    status: int,
    content: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    telegram.answer_send_with(ANA, status, content)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(1)

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B")] * 2
    assert backend.acks == [(to_ana["id"], "delivered")]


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
        # Past the 5 minutes that one lease lasts.
        for _ in range(LEASE_SECONDS // 10 + 4):
            await hand_time.move(10)
        assert len(logs.messages("WARNING")) == 1
        later = member_joined(user=ANA)
        backend.queue_notifications(later)
        await hand_time.move(2)

    assert backend.acks == [(to_ben["id"], "delivered"), (later["id"], "delivered")]
    assert (ZELDA, "Emil joined Flat 3B") not in sent(telegram)
    # One after 5 minutes, and one at the stop.
    assert len(logs.messages("WARNING")) == 2
    assert logs.messages("ERROR") == []
    assert_holds_no_private_value(logs.getvalue(), ZELDAS_VALUES)


async def test_a_failure_that_says_nothing_about_the_recipient_is_not_acked(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, WRONG_TOKEN)

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == [2]

    assert len(sent(telegram)) == 1
    assert backend.acks == []


def moves(backend: FakeBackend) -> list[Write]:
    """The requests that move a link to a new chat id, without the lease renewals."""
    return [write for write in backend.writes if write.chat_id is not None]


def move_to_new_chat(key: int, *, old: str = CHAT_ID, new: str = NEW_CHAT_ID) -> Write:
    """A move whose key was this UUID of the generator. The first one is 1."""
    return Write({"new_chat_id": new}, str(UUID(int=key)), chat_id=old, is_channel_call=True)


@pytest.mark.parametrize(
    "has_moved", [pytest.param(False, id="moves"), pytest.param(True, id="has already moved")]
)
async def test_a_chat_that_became_a_supergroup_gets_its_notification_once_at_its_new_id(
    has_moved: bool,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    if has_moved:
        backend.refuse_migration(problem(404, "chat_not_linked"))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, LEASE_SECONDS + 4)

    assert sent(telegram) == [
        (CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
    ]
    assert moves(backend) == [move_to_new_chat(1)]
    assert backend.acks == [(to_chat["id"], "delivered")]
    assert logs.getvalue() == ""


async def test_all_that_waits_for_the_old_chat_goes_to_the_new_one_in_order_after_one_move(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    items = [member_joined(name, chat=CHAT_ID) for name in ("Ben", "Cara", "Dora")]
    backend.queue_notifications(*items)
    telegram.fail_sends(CHAT_ID, MIGRATED)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)

    assert sent(telegram) == [
        (CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
        (NEW_CHAT_ID, "Dora joined Flat 3B"),
    ]
    assert moves(backend) == [move_to_new_chat(1)]
    assert backend.acks == [(item["id"], "delivered") for item in items]


async def test_a_newer_one_that_names_the_new_chat_waits_until_the_link_has_moved(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    older, newer = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=NEW_CHAT_ID)
    backend.queue_notifications(older)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    # The backend has moved the link, but its answer takes a while.
    backend.hold_migrations()

    async with running_loop(bot, backend, hand_time):
        backend.queue_notifications(newer)
        await let_pass(hand_time, 10)
        assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")]
        backend.answer_migrations()
        await hand_time.move(2)

    assert sent(telegram)[1:] == [
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
    ]
    assert backend.acks == [(older["id"], "delivered"), (newer["id"], "delivered")]


async def test_a_new_chat_that_already_gets_messages_gets_those_of_the_old_one_from_one_sender(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_new, to_old, last = (
        member_joined("Ben", chat=NEW_CHAT_ID),
        member_joined("Cara", chat=CHAT_ID),
        member_joined("Dora", chat=NEW_CHAT_ID),
    )
    backend.queue_notifications(to_new, to_old, last)
    telegram.fail_sends(NEW_CHAT_ID, too_fast(20))
    telegram.fail_sends(CHAT_ID, MIGRATED)

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 18)
        # The sender of the new chat waits as long as Telegram says, also with what came over.
        assert sent(telegram) == [
            (NEW_CHAT_ID, "Ben joined Flat 3B"),
            (CHAT_ID, "Cara joined Flat 3B"),
        ]
        await let_pass(hand_time, 4)

    assert sent(telegram)[2:] == [
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
        (NEW_CHAT_ID, "Dora joined Flat 3B"),
    ]
    assert backend.acks == [(item["id"], "delivered") for item in (to_new, to_old, last)]


async def test_a_move_that_fails_is_tried_again_with_the_same_key(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    first, second = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first, second)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    backend.fail_migrations(*no_answers(2))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert len(moves(backend)) == 1
        await hand_time.move(1)
        assert len(moves(backend)) == 2
        assert len(sent(telegram)) == 1
        await hand_time.move(2)

    assert moves(backend) == [move_to_new_chat(1)] * 3
    assert sent(telegram)[1:] == [
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
    ]
    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]
    assert logs.getvalue() == ""


async def test_a_long_outage_during_a_move_keeps_the_leases_and_ends_in_one_delivery(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, second = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first, second)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    # The pauses are 1, 2, 4, 8, and 16 seconds, and then 30.
    backend.fail_migrations(*no_answers(20))

    async with running_loop(bot, backend, hand_time):
        for _ in range(LEASE_SECONDS):
            await hand_time.move(2)
            assert backend.leased in (0, 2)

    assert moves(backend) == [move_to_new_chat(1)] * 21
    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, NEW_CHAT_ID, NEW_CHAT_ID]
    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]


async def test_a_move_that_the_backend_refuses_is_tried_again_when_the_notifications_come_back(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    first, second = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first, second)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    backend.refuse_migration(problem(401, "invalid_api_key"))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, LEASE_SECONDS - 2)
        assert len(moves(backend)) == 1
        assert len(sent(telegram)) == 1
        assert logs.messages("WARNING") == ["A Notification wasn't sent"]
        await let_pass(hand_time, 4)

    assert moves(backend) == [move_to_new_chat(1)] * 2
    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, NEW_CHAT_ID, NEW_CHAT_ID]
    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]


@pytest.mark.parametrize(
    "refusal",
    [
        # Such as a new chat that already has a link of its own.
        pytest.param(BackendError("the backend failed", is_server_error=True), id="unconfirmed"),
        pytest.param(failure(problem(401, "invalid_api_key")), id="refused"),
    ],
)
async def test_a_move_that_never_works_holds_up_the_new_chat_for_one_lease_only(
    refusal: BackendError,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    to_old = member_joined("Ben", chat=CHAT_ID)
    to_new = [member_joined(name, chat=NEW_CHAT_ID) for name in ("Cara", "Dora")]
    backend.queue_notifications(to_old, *to_new)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    backend.fail_migrations(*[refusal] * 1000)

    async with running_loop(bot, backend, hand_time):
        # The first try is 2 seconds after the start.
        await let_pass(hand_time, LEASE_SECONDS)
        assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")]
        await let_pass(hand_time, 2)
        assert sent(telegram)[1:] == [
            (NEW_CHAT_ID, "Cara joined Flat 3B"),
            (NEW_CHAT_ID, "Dora joined Flat 3B"),
        ]
        tries = len(moves(backend))

        later = member_joined("Emil", chat=NEW_CHAT_ID)
        backend.queue_notifications(later)
        await hand_time.move(2)
        assert sent(telegram)[3:] == [(NEW_CHAT_ID, "Emil joined Flat 3B")]
        await let_pass(hand_time, 2 * LEASE_SECONDS)

    assert len(moves(backend)) > tries
    assert moves(backend) == [move_to_new_chat(1)] * len(moves(backend))
    assert len(sent(telegram)) == 4
    assert backend.acks == [(item["id"], "delivered") for item in (*to_new, later)]


async def test_a_newer_one_that_names_the_new_chat_waits_during_a_short_outage(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    older, newer = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=NEW_CHAT_ID)
    backend.queue_notifications(older, newer)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    # The pauses are 1, 2, 4, 8, 16, and then 30 seconds, so the last try is after 241.
    backend.fail_migrations(*no_answers(12))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 240)
        assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")]
        await let_pass(hand_time, 4)

    assert moves(backend) == [move_to_new_chat(1)] * 13
    assert sent(telegram)[1:] == [
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
    ]
    assert backend.acks == [(older["id"], "delivered"), (newer["id"], "delivered")]


async def test_a_move_that_works_late_brings_the_older_ones_to_the_sender_of_the_new_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_old = [member_joined(name, chat=CHAT_ID) for name in ("Ben", "Cara")]
    to_new = [member_joined(name, chat=NEW_CHAT_ID) for name in ("Dora", "Emil")]
    backend.queue_notifications(*to_old, *to_new)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    # The last try is 331 seconds after the first one.
    backend.fail_migrations(*no_answers(15))
    # Telegram asks the sender of the new chat to wait until after that.
    telegram.fail_sends(NEW_CHAT_ID, too_fast(60))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, LEASE_SECONDS + 2)
        first_try = [(CHAT_ID, "Ben joined Flat 3B"), (NEW_CHAT_ID, "Dora joined Flat 3B")]
        assert sent(telegram) == first_try
        await let_pass(hand_time, 58)
        assert moves(backend) == [move_to_new_chat(1)] * 16
        assert sent(telegram) == first_try
        await let_pass(hand_time, 2)

    assert sent(telegram)[2:] == [
        (NEW_CHAT_ID, "Dora joined Flat 3B"),
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Cara joined Flat 3B"),
        (NEW_CHAT_ID, "Emil joined Flat 3B"),
    ]
    assert backend.acks == [(item["id"], "delivered") for item in (to_new[0], *to_old, to_new[1])]


async def test_a_notification_whose_lease_runs_out_during_a_move_goes_out_when_it_comes_back(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    backend.hold_migrations()

    async with running_loop(bot, backend, hand_time):
        backend.fail_renewals(*no_answers(75))
        backend.fail_pulls(*no_answers(151))
        await let_pass(hand_time, LEASE_SECONDS)
        backend.answer_migrations()
        await let_the_bot_act()
        assert len(sent(telegram)) == 1
        await let_pass(hand_time, 4)

    assert sent(telegram) == [
        (CHAT_ID, "Ben joined Flat 3B"),
        (NEW_CHAT_ID, "Ben joined Flat 3B"),
    ]
    assert moves(backend) == [move_to_new_chat(1)]
    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_shutdown_does_not_wait_for_a_move_and_sends_nothing_after_it(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, MIGRATED)
    backend.hold_migrations()

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert len(moves(backend)) == 1

    # It wasn't acked, so the next start gets it again.
    assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")]
    assert backend.acks == []


async def test_a_message_that_the_new_chat_does_not_take_now_is_sent_again_with_no_second_move(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    telegram.fail_sends(NEW_CHAT_ID, SERVER_ERROR, too_fast(7))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 12)

    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID] + [NEW_CHAT_ID] * 3
    assert moves(backend) == [move_to_new_chat(1)]
    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_a_new_chat_that_refuses_the_message_is_unreachable(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, MIGRATED)
    telegram.fail_sends(NEW_CHAT_ID, BLOCKED)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)

    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, NEW_CHAT_ID]
    assert backend.acks == [(to_chat["id"], "unreachable")]


async def test_a_later_notification_that_names_the_old_chat_moves_the_link_with_another_key(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, later = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first)
    telegram.fail_sends(CHAT_ID, MIGRATED)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        # Such as from a `/start` in the old chat that the bot got late.
        backend.queue_notifications(later)
        await hand_time.move(2)

    assert moves(backend) == [move_to_new_chat(1), move_to_new_chat(2)]
    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, NEW_CHAT_ID, NEW_CHAT_ID]
    assert backend.acks == [(first["id"], "delivered"), (later["id"], "delivered")]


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


async def test_an_ack_that_fails_goes_out_again_before_a_later_pull(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.fail_acks(BackendError("the backend gave no readable answer"))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert backend.acks == []
        await hand_time.move(2)
        assert backend.acks == [(to_ana["id"], "delivered")]
        assert backend.calls == [
            "leaseNotifications",
            "ackNotifications",
            "leaseNotifications",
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


# The other Member recorded each of these, and Ben sees his own side.
@pytest.mark.parametrize(
    ("item", "direction", "text"),
    [
        pytest.param(
            loan("Ben", "Ana", recorded_by="Ana"),
            "paid",
            "Ana recorded a Loan in Flat 3B. You lent Ana €50.00."
            " The money came from your Untracked money.",
            id="paid for a Loan",
        ),
        pytest.param(
            loan("Ana", "Ben"),
            "received",
            "Ana recorded a Loan in Flat 3B. Ana lent you €50.00."
            " The money went to your Untracked money.",
            id="received from a Loan",
        ),
        pytest.param(
            settlement("Ben", "Ana", recorded_by="Ana"),
            "paid",
            "Ana recorded a Settlement in Flat 3B. You paid Ana €50.00 against the Shared balance."
            " The money came from your Untracked money.",
            id="paid for a Settlement",
        ),
        pytest.param(
            settlement("Ana", "Ben", balance="loan"),
            "received",
            "Ana recorded a Settlement in Flat 3B. Ana paid you €50.00 against the Loan balance."
            " The money went to your Untracked money.",
            id="received from a Settlement",
        ),
    ],
)
async def test_untracked_money_from_another_member_has_its_own_message(
    item: dict[str, object],
    direction: str,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    added = untracked_money_added(item, direction=direction, my_share=None, user=BEN)
    backend.queue_notifications(added)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(BEN, text)]
    assert backend.acks == [(added["id"], "delivered")]
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("item", "sides"),
    [
        pytest.param(
            loan("Ana", "Ben"), "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben", id="loan"
        ),
        pytest.param(
            settlement("Ana", "Ben"),
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Shared balance",
            id="settlement",
        ),
    ],
)
async def test_recorded_money_between_two_members_shows_its_receipt(
    item: dict[str, object],
    sides: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    recorded = transaction_recorded(item, my_share=None, user=BEN)
    backend.queue_notifications(recorded)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [
        (
            BEN,
            f"Ana recorded this Transaction.\n\n{sides}\nYour Account: Untracked money\n"
            "24 Nov 2025\nAdd your Accounts with /account new.",
        )
    ]
    assert backend.acks == [(recorded["id"], "delivered")]
    assert logs.getvalue() == ""


async def test_a_change_that_has_no_message_yet_leaks_nothing_and_the_next_one_is_still_sent(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand, logs: LogOutput
) -> None:
    renamed = notification(
        "category_renamed",
        {
            "group": {"id": FLAT_GROUP_ID, "name": "Flat 3B"},
            "category": category("Knoblauch"),
            "old_name": "Quarkhaus",
            "new_name": "Knoblauch",
            "renamed_by": {"id": BENS_FLAT_MEMBER_ID, "name": "Zeldamina"},
        },
        user=BEN,
    )
    following = member_joined("Cara", user=BEN)
    backend.queue_notifications(renamed, following)

    async with running_loop(bot, backend, hand_time):
        pass

    assert sent(telegram) == [(BEN, GENERIC), (BEN, "Cara joined Flat 3B")]
    assert backend.acks == [(renamed["id"], "delivered"), (following["id"], "delivered")]
    [warning] = logs.lines()
    assert warning["level"] == "WARNING"
    assert warning["message"] == (
        "The bot has no message for a Notification, so it sends a generic one"
    )
    assert warning["notification_type"] == "category_renamed"
    in_data = {
        "Member": "Zeldamina",
        "Group": "Flat 3B",
        "old name": "Quarkhaus",
        "Category": "Knoblauch",
    }
    assert_holds_no_private_value(logs.getvalue(), in_data)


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


async def test_a_send_gets_10_seconds(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(user=ANA))

    async with running_loop(bot, backend, hand_time):
        pass

    assert telegram.send_timeouts == [10]


async def test_shutdown_does_not_wait_to_send_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ben = member_joined(user=BEN)
    backend.queue_notifications(member_joined(user=ANA), to_ben)
    telegram.fail_sends(ANA, SERVER_ERROR)

    async with running_loop(bot, backend, hand_time):
        assert sorted(hand_time.waits) == [1, 2]

    assert len(sent(telegram)) == 2
    assert backend.acks == [(to_ben["id"], "delivered")]


async def test_shutdown_tries_acks_that_failed_once_more(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.fail_acks(BackendError("the backend gave no readable answer"))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert backend.calls.count("ackNotifications") == 1
        assert backend.acks == []

    assert backend.acks == [(to_ana["id"], "delivered")]


async def test_shutdown_does_not_wait_for_a_pull(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.hold_pulls()

    async with running_loop(bot, backend, hand_time):
        assert hand_time.waits == []

    assert backend.calls == ["leaseNotifications"]


async def test_a_newer_notification_waits_for_an_older_one_whose_lease_ran_out(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined("Ben", user=ANA), member_joined("Cara", user=ANA))
    # A bug, so the bot doesn't try Ben's again under the same lease.
    telegram.fail_sends(ANA, KeyError("a bug"))

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(LEASE_SECONDS - 4)
        backend.queue_notifications(member_joined("Dora", user=ANA))
        await hand_time.move(2)
        assert sent(telegram) == [(ANA, "Ben joined Flat 3B")]

        await hand_time.move(2)

    assert [text for _, text in sent(telegram)] == [
        "Ben joined Flat 3B",
        "Ben joined Flat 3B",
        "Cara joined Flat 3B",
        "Dora joined Flat 3B",
    ]
    assert len(backend.acks) == 3


async def test_a_notification_is_not_sent_after_its_lease(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, second = member_joined("Ben", user=ANA), member_joined("Cara", user=ANA)
    backend.queue_notifications(first, second)
    telegram.hold_messages()

    async with running_loop(bot, backend, hand_time):
        backend.fail_pulls(*[BackendError("no answer")] * 2)
        await hand_time.move(LEASE_SECONDS)
        telegram.take_messages()
        await let_the_bot_act()
        # Telegram took Ben's, but by then the lease of Cara's had run out too.
        assert sent(telegram) == [(ANA, "Ben joined Flat 3B")]

        await hand_time.move(2)
        await hand_time.move(2)
        assert sent(telegram) == [(ANA, "Ben joined Flat 3B"), (ANA, "Cara joined Flat 3B")]

    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]


async def test_a_notification_that_comes_back_while_it_is_sent_is_not_sent_twice(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    telegram.hold_messages()

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(LEASE_SECONDS)
        assert backend.calls == ["leaseNotifications"] * 2
        telegram.take_messages()
        await hand_time.move(2)

    assert len(sent(telegram)) == 1
    assert backend.acks == [(to_ana["id"], "delivered")]


async def test_a_notification_that_never_comes_back_does_not_block_its_recipient_forever(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    lost, later = member_joined("Ben", user=ANA), member_joined("Cara", user=ANA)
    backend.queue_notifications(lost)
    telegram.fail_sends(ANA, KeyError("a bug"))

    async with running_loop(bot, backend, hand_time):
        backend.forget_notification(lost)
        backend.queue_notifications(later)
        await hand_time.move(LEASE_SECONDS)
        assert len(sent(telegram)) == 1
        # The answer to a pull can get lost, so it may be under one more lease.
        await hand_time.move(LEASE_SECONDS)

    assert sent(telegram) == [(ANA, "Ben joined Flat 3B"), (ANA, "Cara joined Flat 3B")]
    assert backend.acks == [(later["id"], "delivered")]


async def test_a_wait_that_outlasts_the_lease_ends_in_one_delivery(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, second = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first, second)
    telegram.fail_sends(CHAT_ID, too_fast(1000))

    async with running_loop(bot, backend, hand_time):
        for _ in range(998 // 2):
            await hand_time.move(2)
            # Neither lease ever runs out, so no pull can hand one out again.
            assert backend.leased == 2
        assert len(sent(telegram)) == 1
        assert backend.acks == []
        await let_pass(hand_time, 4)

    # Telegram refused the first of these.
    assert [text for _, text in sent(telegram)] == [
        "Ben joined Flat 3B",
        "Ben joined Flat 3B",
        "Cara joined Flat 3B",
    ]
    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]
    # A key that repeats would replay the first answer and renew nothing.
    assert [write.body for write in backend.writes] == [{"ids": [first["id"], second["id"]]}] * 6
    assert renewal_keys(backend) == [1, 2, 3, 4, 5, 6]


async def test_a_failed_renewal_is_tried_again_with_the_same_key(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(400))
    backend.fail_renewals(*no_answers(2))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 160)
        assert renewal_keys(backend) == [1, 1, 1]
        assert len({str(write.body) for write in backend.writes}) == 1
        await let_pass(hand_time, 238)
        assert renewal_keys(backend) == [1, 1, 1, 2]
        await let_pass(hand_time, 2)

    assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")] * 2
    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_a_notification_whose_renewal_fails_until_the_lease_ran_out_is_not_sent(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, too_fast(310))

    async with running_loop(bot, backend, hand_time):
        backend.fail_renewals(*no_answers(1000))
        backend.fail_pulls(*no_answers(1000))
        await let_pass(hand_time, 298)
        assert len(backend.writes) > 1
        assert set(renewal_keys(backend)) == {1}
        await let_pass(hand_time, 100)

    assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")]
    assert backend.acks == []


async def test_a_lost_notification_is_never_sent_and_never_acked(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    lost, later = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(lost, later)
    telegram.fail_sends(CHAT_ID, too_fast(200))

    async with running_loop(bot, backend, hand_time):
        backend.take_lease(lost)
        await let_pass(hand_time, 160)
        # The other process delivers and acks it.
        backend.forget_notification(lost)
        await let_pass(hand_time, 1000)

    # Telegram refused Ben's, and it never goes out again.
    assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B"), (CHAT_ID, "Cara joined Flat 3B")]
    assert backend.acks == [(later["id"], "delivered")]


async def test_a_lost_notification_that_comes_back_goes_out_before_a_newer_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    lost, later = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(lost, later)
    telegram.fail_sends(CHAT_ID, too_fast(200))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 100)
        # The other process never acks it, so its lease runs out at 400 seconds.
        backend.take_lease(lost)
        await let_pass(hand_time, 298)
        assert len(sent(telegram)) == 1
        await let_pass(hand_time, 4)

    assert [text for _, text in sent(telegram)] == [
        "Ben joined Flat 3B",
        "Ben joined Flat 3B",
        "Cara joined Flat 3B",
    ]
    assert backend.acks == [(lost["id"], "delivered"), (later["id"], "delivered")]


async def test_a_renewal_whose_answer_got_lost_counts_from_its_first_try(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, too_fast(500))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 148)
        backend.drop_next_renewal_answer()
        await let_pass(hand_time, 2)
        # The backend renewed the lease at 150 seconds, so it ends at 450. The bot learns that only
        # from a try at the very end of the first lease.
        backend.fail_renewals(*no_answers(73))
        await let_pass(hand_time, 148)
        assert backend.leased == 1
        assert set(renewal_keys(backend)) == {1}

        backend.fail_renewals(*no_answers(1000))
        backend.fail_pulls(*no_answers(1000))
        await let_pass(hand_time, 210)

    assert len(sent(telegram)) == 1
    assert backend.acks == []


async def test_an_old_answer_does_not_lose_a_notification_that_came_back_since(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat, to_ana = member_joined(chat=CHAT_ID), member_joined(user=ANA)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(310))
    telegram.fail_sends(ANA, too_fast(1000))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 100)
        backend.queue_notifications(to_ana)
        await let_pass(hand_time, 48)
        # The backend says that the chat's one is lost, but the answer never reaches the bot.
        backend.forget_notification(to_chat)
        backend.drop_next_renewal_answer()
        backend.fail_pulls(*no_answers(1))
        await hand_time.move(2)
        # A pull brings it back, and then the retry gets that old answer.
        backend.fail_renewals(*no_answers(51))
        await let_pass(hand_time, 100)
        backend.queue_notifications(to_chat)
        await let_pass(hand_time, 70)
        assert renewal_keys(backend)[:54] == [1] * 53 + [2]

    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_after_a_failure_that_a_wait_does_not_cure_the_chat_gets_no_renewals(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, second = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first, second)
    telegram.fail_sends(CHAT_ID, WRONG_TOKEN)

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 298)
        assert backend.writes == []
        # By the time they come back, they go to someone else.
        for item in (first, second):
            backend.forget_notification(item)
        moved = [member_joined(name, user=ANA) for name in ("Ben", "Cara")]
        backend.queue_notifications(moved[0] | {"id": first["id"]}, moved[1] | {"id": second["id"]})
        await let_pass(hand_time, 4)

    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, ANA, ANA]
    assert backend.acks == [(first["id"], "delivered"), (second["id"], "delivered")]


async def test_a_renewal_that_keeps_failing_holds_up_no_acks_pulls_or_later_leases(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat, to_ana, to_ben, to_cara = (
        member_joined(chat=CHAT_ID),
        member_joined(user=ANA),
        member_joined(user=BEN),
        member_joined(user=CARA),
    )
    telegram.fail_sends(CHAT_ID, too_fast(296))
    for chat_id in (ANA, CARA):
        telegram.fail_sends(chat_id, too_fast(1000))
    backend.queue_notifications(to_chat)
    backend.fail_renewals(*no_answers(1000))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 140)
        backend.queue_notifications(to_ana)
        await let_pass(hand_time, 20)
        assert backend.writes[-1].body == {"ids": [to_chat["id"], to_ana["id"]]}
        backend.queue_notifications(to_cara, to_ben)
        await let_pass(hand_time, 4)
        assert backend.acks == [(to_ben["id"], "delivered")]

        # The chat gets its one just before the lease ends, and the same call goes on for Ana's.
        await let_pass(hand_time, 146)
        assert backend.acks[-1] == (to_chat["id"], "delivered")
        assert set(renewal_keys(backend)) == {1}

        # Now the lease to Cara ends soon too. Another body needs another key.
        await let_pass(hand_time, 6)
        assert backend.writes[-1].body == {"ids": [to_ana["id"], to_cara["id"]]}
        assert set(renewal_keys(backend)) == {1, 2}


async def test_shutdown_does_not_wait_for_a_renewal_or_for_telegram(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    backend.queue_notifications(member_joined(chat=CHAT_ID))
    telegram.fail_sends(CHAT_ID, too_fast(1000))
    backend.hold_next_renewal()

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 160)
        assert backend.calls[-1] == "renewNotificationLeases"
        # Only the wait that Telegram asked for is left.
        assert len(hand_time.waits) == 1

    assert len(sent(telegram)) == 1
    assert backend.acks == []


async def test_a_lost_notification_does_not_block_1000_others_to_its_recipient_forever(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    names = [f"Ben {number}" for number in range(1100)]
    items = [member_joined(name, chat=CHAT_ID) for name in names]
    for start in range(0, 1100, 50):
        backend.queue_notifications(*items[start : start + 50])
    telegram.fail_sends(CHAT_ID, too_fast(200))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 100)
        backend.take_lease(items[0])
        backend.forget_notification(items[0])
        await let_pass(hand_time, 60)
        # The bot lost the first one, so it has room for one more, and keeps all of these.
        for _ in range(100):
            assert backend.leased == 1000
            await hand_time.move(2)
        await let_pass(hand_time, 200)

    assert [text for _, text in sent(telegram)[1:]] == [
        f"{name} joined Flat 3B" for name in names[1:]
    ]
    assert len(backend.acks) == 1099


async def test_a_notification_that_moves_to_another_chat_during_a_wait_is_sent_once(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(320))
    telegram.fail_sends(ANA, too_fast(100))

    async with running_loop(bot, backend, hand_time):
        # The lease runs out, and by the time it comes back, it goes to Ana instead.
        backend.fail_renewals(*no_answers(75))
        await let_pass(hand_time, 298)
        backend.forget_notification(to_chat)
        backend.queue_notifications(member_joined(user=ANA) | {"id": to_chat["id"]})
        await let_pass(hand_time, 200)

    assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, ANA, ANA]
    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_a_renewal_whose_answer_comes_after_the_lease_still_leads_to_one_delivery(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(301))

    async with running_loop(bot, backend, hand_time):
        backend.fail_renewals(*no_answers(74))
        await let_pass(hand_time, 296)
        backend.hold_next_renewal()
        await hand_time.move(2)
        # The backend renews the lease in time, at 298 seconds. The bot can't know that, because the
        # answer comes only when the old lease has run out. So it waits for a pull.
        await hand_time.move(3)
        backend.answer_held_renewal()
        await let_the_bot_act()
        await let_pass(hand_time, 296)
        assert len(sent(telegram)) == 1
        await let_pass(hand_time, 4)

    assert sent(telegram) == [(CHAT_ID, "Ben joined Flat 3B")] * 2
    assert backend.acks == [(to_chat["id"], "delivered")]


async def test_a_notification_whose_renewal_came_too_late_goes_out_before_a_newer_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    first, later = member_joined("Ben", chat=CHAT_ID), member_joined("Cara", chat=CHAT_ID)
    backend.queue_notifications(first)
    telegram.fail_sends(CHAT_ID, too_fast(200))

    async with running_loop(bot, backend, hand_time):
        # The first pull took 5 seconds to get to the backend, so each lease ends later there.
        backend.clock = lambda: hand_time.clock() - 5
        await let_pass(hand_time, 100)
        backend.queue_notifications(later)
        backend.fail_renewals(*no_answers(74))
        telegram.fail_sends(CHAT_ID, too_fast(110))
        await let_pass(hand_time, 196)
        backend.delay_next_renewal()
        await hand_time.move(2)
        # The backend renews the lease from now on, which is too late for the bot.
        await hand_time.move(5)
        backend.answer_held_renewal()
        await let_the_bot_act()
        await let_pass(hand_time, 298)
        assert [text for _, text in sent(telegram)] == ["Ben joined Flat 3B"] * 2
        await let_pass(hand_time, 4)

    assert [text for _, text in sent(telegram)[2:]] == ["Ben joined Flat 3B", "Cara joined Flat 3B"]
    assert backend.acks == [(first["id"], "delivered"), (later["id"], "delivered")]


async def test_a_retried_renewal_does_not_bring_back_what_a_second_puller_has_by_now(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat, to_ana = member_joined(chat=CHAT_ID), member_joined(user=ANA)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(310))
    telegram.fail_sends(ANA, too_fast(1000))

    async with running_loop(bot, backend, hand_time):
        await let_pass(hand_time, 100)
        backend.queue_notifications(to_ana)
        backend.fail_renewals(*no_answers(76))
        await let_pass(hand_time, 198)
        assert backend.writes[-1].body == {"ids": [to_chat["id"], to_ana["id"]]}
        # The first lease runs out, and the other process pulls before the bot does.
        backend.fail_pulls(*no_answers(1))
        await hand_time.move(2)
        backend.lease_to_second_puller(to_chat)
        await let_pass(hand_time, 100)
        # Only the other process sends and acks it now.
        assert [chat for chat, _ in sent(telegram)] == [CHAT_ID, ANA]
        assert backend.acks == []
        # The lease to Ana goes on. Without the lost one, it is another call.
        assert backend.writes[-1].body == {"ids": [to_ana["id"]]}
        assert renewal_keys(backend) == [1] * 75 + [2] * 2


async def test_a_late_renewal_does_not_bring_back_what_a_second_puller_has_by_now(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_chat = member_joined(chat=CHAT_ID)
    backend.queue_notifications(to_chat)
    telegram.fail_sends(CHAT_ID, too_fast(310))

    async with running_loop(bot, backend, hand_time):
        backend.fail_renewals(*no_answers(74))
        await let_pass(hand_time, 296)
        backend.delay_next_renewal()
        await hand_time.move(2)
        # The bot asks in time, but the other process pulls before the backend gets that call. So
        # the backend renews the lease of the other process, and tells the bot that it did.
        await hand_time.move(3)
        backend.lease_to_second_puller(to_chat)
        backend.answer_held_renewal()
        await let_the_bot_act()
        await let_pass(hand_time, 200)

    assert len(sent(telegram)) == 1
    assert backend.acks == []
    assert renewal_keys(backend) == [1] * 75


async def test_a_recipient_that_keeps_failing_does_not_hold_up_the_others(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ben, to_cara = member_joined(user=BEN), member_joined(user=CARA)
    backend.queue_notifications(member_joined(user=ANA), to_ben)
    telegram.fail_sends(ANA, *[SERVER_ERROR] * 100)

    async with running_loop(bot, backend, hand_time):
        backend.queue_notifications(to_cara)
        await hand_time.move(2)
        assert backend.acks == [(to_ben["id"], "delivered")]
        await hand_time.move(2)
        assert backend.acks == [(to_ben["id"], "delivered"), (to_cara["id"], "delivered")]


async def test_the_bot_leases_no_more_than_1000_and_still_delivers_all_in_order(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    names = [f"Ben {number}" for number in range(1100)]
    # The contract allows 50 in one answer, and the fake checks each answer.
    for start in range(0, 1100, 50):
        some = names[start : start + 50]
        backend.queue_notifications(*(member_joined(name, user=ANA) for name in some))
    telegram.fail_sends(ANA, KeyError("a bug"))

    async with running_loop(bot, backend, hand_time):
        for _ in range(3):
            await hand_time.move(2)
        assert backend.leased == 1000
        assert len(sent(telegram)) == 1

        # Now all the leases run out, and Telegram takes the messages.
        await hand_time.move(LEASE_SECONDS)
        for _ in range(5):
            await hand_time.move(2)

    assert [text for _, text in sent(telegram)[1:]] == [f"{name} joined Flat 3B" for name in names]
    assert len(backend.acks) == 1100


async def test_acks_that_the_backend_refuses_do_not_stop_pulls_and_cause_no_second_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana, to_ben = member_joined(user=ANA), member_joined(user=BEN)
    backend.queue_notifications(to_ana)
    backend.fail_acks(*[BackendError("the backend answered 400")] * 200)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        backend.queue_notifications(to_ben)
        await hand_time.move(2)
        assert sent(telegram) == [(ANA, "Ben joined Flat 3B"), (BEN, "Ben joined Flat 3B")]

        # Both come back. They were sent, so they only get their acks again.
        await hand_time.move(LEASE_SECONDS)
        assert backend.leased == 2
        backend.answer_acks()
        await hand_time.move(2)

    assert len(sent(telegram)) == 2
    assert sorted(backend.acks) == sorted(
        [(to_ana["id"], "delivered"), (to_ben["id"], "delivered")]
    )


async def test_an_ack_that_is_always_refused_does_not_hold_up_the_later_ones(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    refused, *others = [member_joined(user=ANA) for _ in range(51)]
    last = others.pop()
    backend.queue_notifications(refused, *others)
    backend.queue_notifications(last)
    backend.refuse_acks_of(refused)

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        await hand_time.move(2)
        assert {ack_id for ack_id, _ in backend.acks} == {item["id"] for item in (*others, last)}


async def test_shutdown_does_not_wait_for_an_ack_that_hangs(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    to_ana = member_joined(user=ANA)
    backend.queue_notifications(to_ana)
    backend.hold_next_ack()

    async with running_loop(bot, backend, hand_time):
        await hand_time.move(2)
        assert backend.calls == ["leaseNotifications", "ackNotifications"]

    # The bot sends it again, because it doesn't know if the backend took it.
    assert backend.acks == [(to_ana["id"], "delivered")]


async def test_an_error_in_the_loop_does_not_stop_polling(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
    logs: LogOutput,
) -> None:
    backend.fail_pulls(KeyError("a bug"), BackendError("no answer"))
    start = {"update_id": 1, "message": message(ANA_ON_TELEGRAM, text="/start")}

    async with running_bot(bot, backend, hand_time, int(ANA)):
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

    async with running_bot(bot, backend, hand_time, int(ANA)):
        assert backend.acks == []
        asyncio.get_running_loop().call_soon(telegram.take_messages)

    assert backend.acks == [(to_ana["id"], "delivered")]
