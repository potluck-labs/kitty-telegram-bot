"""Whole updates with a tap on Edit or Delete of a Notification that the loop delivered.

Ana is the recipient, and Cash is her Account on the Transaction.
"""

import pytest
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from tests.harness.backend import (
    CASH,
    SENT_AT,
    FakeBackend,
    Write,
    read_transaction,
    shared_expense,
    transaction_edited,
    transaction_recorded,
    untracked_money_added,
)
from tests.harness.edits import (
    COPY_THIS,
    answer_directory,
    as_message,
    asked,
    reply_to,
)
from tests.harness.receipts import (
    SHORT_ID,
    TRANSACTION_ID,
    link_flat_chat,
    receipt_buttons,
    tap_button,
)
from tests.harness.running import running_loop
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import TimeByHand
from tests.harness.updates import ANA, PRIVATE

pytestmark = pytest.mark.usefixtures("started_bot", "flat_chat")

TO_ANA = "5550001"
GROCERIES = shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=CASH)
SECOND = shared_expense("Groceries", {"Ana": 2000, "Ben": 2000}, paid_from=CASH) | {"revision": 2}
SECOND_RECEIPT = (
    "Expense €40.00 for Groceries from Cash\nGroup: Flat 3B\nPaid by Ana\n"
    "€20.00 each: Ana, Ben\n24 Nov 2025"
)
# Each Notification that has buttons, about the second revision.
EVERY_TYPE = pytest.mark.parametrize(
    "item",
    [
        pytest.param(transaction_recorded(SECOND, my_share=2000, user=TO_ANA), id="recorded"),
        pytest.param(
            untracked_money_added(SECOND, my_share=2000, user=TO_ANA), id="Untracked money"
        ),
        pytest.param(
            transaction_edited(GROCERIES, SECOND, edited_by="Ben", user=TO_ANA), id="edited"
        ),
    ],
)
EVERY_BUTTON = pytest.mark.parametrize("label", ["Edit", "Delete"])


@pytest.fixture
def flat_chat(backend: FakeBackend, telegram: FakeTelegram) -> None:
    link_flat_chat(backend, telegram)
    answer_directory(backend)


async def deliver(
    item: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> dict[str, str]:
    """Let the loop send a Notification to Ana, and give the data of each button by its label."""
    backend.queue_notifications(item)
    async with running_loop(bot, backend, hand_time):
        pass
    [notification] = telegram.calls
    assert isinstance(notification, SendMessage)
    assert notification.chat_id == TO_ANA
    telegram.calls.clear()
    backend.calls.clear()
    return {label: data for label, data in buttons(notification) if data is not None}


def changed(telegram: FakeTelegram) -> EditMessageText:
    """The one thing that the bot did besides answering the tap: a change of the Notification."""
    answer, change = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.text is None
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (PRIVATE["id"], 7)
    telegram.calls.clear()
    return change


@EVERY_TYPE
async def test_edit_changes_the_notification_into_the_new_receipt(
    item: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    data = await deliver(item, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(SECOND))
    backend.answer_edit(GROCERIES | {"revision": 3})

    await tap_button(data["Edit"], bot, backend)

    question = asked(telegram, PRIVATE)
    command = "/expense 40 groceries by:@ana split:@ana,@ben in:flat3b"
    assert question.text == (
        f"@ana_berlin, {COPY_THIS}\n\n{command}\n\nReference: {SHORT_ID}:2:3:5550001:7"
    )
    telegram.calls.clear()

    await reply_to(
        as_message(question, PRIVATE),
        command.replace("40", "36.90"),
        bot,
        backend,
        PRIVATE,
        ANA,
    )

    [write] = backend.writes
    assert (write.transaction_id, write.revision, write.actor_id) == (TRANSACTION_ID, 2, TO_ANA)
    [change] = telegram.calls
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (PRIVATE["id"], 7)
    assert change.text == (
        "Expense €36.90 for Groceries from Cash\nGroup: Flat 3B\nPaid by Ana\n"
        "€18.45 each: Ana, Ben\n24 Nov 2025"
    )
    assert buttons(change) == receipt_buttons(revision=3)


@EVERY_TYPE
async def test_delete_asks_first_and_changes_the_notification_in_place(
    item: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    data = await deliver(item, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(SECOND))

    await tap_button(data["Delete"], bot, backend)

    question = changed(telegram)
    assert question.text == f"Delete this?\n\n{SECOND_RECEIPT}"
    yes, _ = buttons(question)
    assert yes == ("Yes", f"tx:yes:{SHORT_ID}:2")

    await tap_button(f"tx:yes:{SHORT_ID}:2", bot, backend)

    assert backend.writes == [
        Write(None, "tg:cb:99", transaction_id=TRANSACTION_ID, revision=2, actor_id=TO_ANA)
    ]
    deleted = changed(telegram)
    assert deleted.text == f"Deleted: {SECOND_RECEIPT}"
    assert buttons(deleted) == []


@EVERY_BUTTON
async def test_a_button_of_an_old_revision_shows_the_current_receipt(
    label: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    recorded = transaction_recorded(GROCERIES, my_share=1845, user=TO_ANA)
    data = await deliver(recorded, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(SECOND))

    await tap_button(data[label], bot, backend)

    current = changed(telegram)
    assert current.text == (
        f"This Transaction has changed. This is how it is now:\n\n{SECOND_RECEIPT}"
    )
    assert buttons(current) == receipt_buttons(revision=2)
    assert backend.writes == []


@EVERY_BUTTON
async def test_a_button_of_a_deleted_transaction_says_that_it_is_deleted(
    label: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    edited = transaction_edited(GROCERIES, SECOND, edited_by="Ben", user=TO_ANA)
    data = await deliver(edited, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(SECOND | {"deleted_at": SENT_AT}))

    await tap_button(data[label], bot, backend)

    deleted = changed(telegram)
    assert deleted.text == f"Deleted: {SECOND_RECEIPT}"
    assert buttons(deleted) == []
    assert backend.writes == []
