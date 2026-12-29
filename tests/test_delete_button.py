"""Whole updates with the Delete button of a receipt, and the Yes and No that come after it.

Ana recorded each Transaction, and Cash is her Account on it. Ben is a Member of the same Group.
"""

from typing import Any, NamedTuple

import httpx
import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramMigrateToChat
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, TelegramMethod
from aiogram.types import Update
from aiogram.utils.formatting import sizeof

from kitty_bot.backend import BackendClient
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import (
    BANK,
    CASH,
    FakeBackend,
    Write,
    chat_link,
    expense,
    flat_group,
    income,
    loan,
    problem,
    read_transaction,
    settlement,
    shared_expense,
    transfer,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons, rate_limited
from tests.harness.time import FakeTime
from tests.harness.updates import (
    ANA,
    BEN,
    CARA,
    PRIVATE,
    TELEGRAM_GROUP,
    assert_no_trace,
    send,
    sent,
    sent_to_group_and_sender,
    tap,
)

pytestmark = pytest.mark.usefixtures("started_bot", "flat_chat")

TRANSACTION_ID = "01890a5d-ac96-774b-bcce-b302099a805d"
SHORT_ID = "AYkKXayWd0u8zrMCCZqAXQ"
DELETE = f"tx:delete:{SHORT_ID}:1"
YES = f"tx:yes:{SHORT_ID}:1"
NO = f"tx:no:{SHORT_ID}:1"


@pytest.fixture
def flat_chat(backend: FakeBackend, telegram: FakeTelegram) -> None:
    """Link the chat to Flat 3B, where Ana is a Member."""
    telegram.answer(EditMessageText, True)
    telegram.answer(AnswerCallbackQuery, True)
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(CASH, BANK, untracked_money(0), more_groups=[flat_group()])


def receipt_buttons(revision: int = 1, kind: str = "expense") -> list[tuple[str, str | None]]:
    """The buttons of a receipt. That of an Expense has the Edit button too."""
    delete = ("Delete", f"tx:delete:{SHORT_ID}:{revision}")
    return [("Edit", f"tx:edit:{SHORT_ID}:{revision}"), delete] if kind == "expense" else [delete]


class Case(NamedTuple):
    """A Transaction, the command that records it, and its receipt in one kind of chat."""

    chat: dict[str, Any]
    command: str
    item: dict[str, object]
    receipt: str


GROCERIES = shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=CASH, merchant="Lidl")
GROCERIES_IN_GROUP = (
    "Expense €36.90 for Groceries at Lidl\nPaid by Ana\n€18.45 each: Ana, Ben\n24 Nov 2025"
)
CASES = [
    pytest.param(
        Case(
            PRIVATE,
            "/expense 36.90 groceries at:Lidl in:flat3b",
            GROCERIES,
            "Expense €36.90 for Groceries at Lidl from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€18.45 each: Ana, Ben\n24 Nov 2025",
        ),
        id="shared Expense in the private chat",
    ),
    pytest.param(
        Case(
            PRIVATE,
            "/expense 12 groceries in:personal",
            expense("Groceries", CASH, amount=1200),
            "Expense €12.00 for Groceries from Cash\n24 Nov 2025",
        ),
        id="Expense of Ana alone in the private chat",
    ),
    pytest.param(
        Case(PRIVATE, "/income 50", income(CASH), "Income €50.00 into Cash\n24 Nov 2025"),
        id="Income in the private chat",
    ),
    pytest.param(
        Case(
            PRIVATE,
            "/transfer 50 cash bank",
            transfer(CASH, BANK),
            "Transfer €50.00 from Cash to Bank\n24 Nov 2025",
        ),
        id="Transfer in the private chat",
    ),
    pytest.param(
        Case(
            PRIVATE,
            "/loan 50 @ben_lisbon in:flat3b",
            loan("Ana", "Ben", own_account=CASH),
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Cash\n24 Nov 2025",
        ),
        id="Loan in the private chat",
    ),
    pytest.param(
        Case(
            PRIVATE,
            "/settle 50 @ben_lisbon loan in:flat3b",
            settlement("Ana", "Ben", balance="loan", own_account=CASH),
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Loan balance\n"
            "Your Account: Cash\n24 Nov 2025",
        ),
        id="Settlement in the private chat",
    ),
    pytest.param(
        Case(
            TELEGRAM_GROUP,
            "/expense@kitty_test_bot 36.90 groceries at:Lidl",
            GROCERIES,
            GROCERIES_IN_GROUP,
        ),
        id="Expense in a group chat",
    ),
    pytest.param(
        Case(
            TELEGRAM_GROUP,
            "/loan@kitty_test_bot 50 @ben_lisbon",
            loan("Ana", "Ben", own_account=CASH),
            "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025",
        ),
        id="Loan in a group chat",
    ),
    pytest.param(
        Case(
            TELEGRAM_GROUP,
            "/settle@kitty_test_bot 50 @ben_lisbon loan",
            settlement("Ana", "Ben", balance="loan", own_account=CASH),
            "Settlement €50.00\nPaid by Ana to Ben\nAgainst the Loan balance\n24 Nov 2025",
        ),
        id="Settlement in a group chat",
    ),
]
EVERY_KIND = pytest.mark.parametrize("case", CASES)


@EVERY_KIND
async def test_the_receipt_that_a_command_sends_has_a_delete_button(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(case.item)

    await send(case.command, bot, backend, case.chat)

    if case.chat == PRIVATE:
        [receipt] = sent(telegram)
    else:
        receipt, private_line = sent_to_group_and_sender(telegram)
        assert buttons(private_line) == []
    assert receipt.text == case.receipt
    assert buttons(receipt) == receipt_buttons(kind=str(case.item["kind"]))


async def tap_button(
    data: str,
    bot: Bot,
    backend: BackendClient,
    chat: dict[str, Any] = PRIVATE,
    sender: dict[str, Any] = ANA,
    time: FakeTime | None = None,
) -> None:
    """Tap a button of a message in this chat. Ana and Ben are on the allowlist."""
    wait = (time or FakeTime()).wait
    dispatcher = build_dispatcher(frozenset({5550001, 5550002}), backend, wait=wait)
    await dispatcher.feed_update(bot, tap(data, sender, chat, query_id="99"))


def changed(telegram: FakeTelegram, chat: dict[str, Any] = PRIVATE) -> EditMessageText:
    """The one thing that the bot did besides answering the tap: a change of the message."""
    answer, change = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert (answer.callback_query_id, answer.text) == ("99", None)
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (chat["id"], 7)
    return change


def changed_text(telegram: FakeTelegram, chat: dict[str, Any] = PRIVATE) -> str:
    """The new text of the message, when nothing else matters about the change."""
    text = changed(telegram, chat).text
    assert text is not None
    return text


@EVERY_KIND
async def test_a_tap_on_delete_asks_first(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(case.item))

    await tap_button(DELETE, bot, backend, case.chat)

    assert backend.calls == ["getTransaction"]
    question = changed(telegram, case.chat)
    assert question.text == f"Delete this?\n\n{case.receipt}"
    assert buttons(question) == [("Yes", YES), ("No", NO)]


@EVERY_KIND
async def test_a_tap_on_yes_deletes_the_transaction_and_says_what_it_was(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(case.item))

    await tap_button(YES, bot, backend, case.chat)

    assert backend.calls == ["getTransaction", "deleteTransaction"]
    assert backend.writes == [
        Write(None, "tg:cb:99", transaction_id=TRANSACTION_ID, revision=1, actor_id="5550001")
    ]
    deleted = changed(telegram, case.chat)
    assert deleted.text == f"Deleted: {case.receipt}"
    assert deleted.reply_markup is None


@EVERY_KIND
async def test_a_tap_on_no_brings_the_receipt_back(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(case.item))

    await tap_button(NO, bot, backend, case.chat)

    assert backend.calls == ["getTransaction"]
    receipt = changed(telegram, case.chat)
    # In a group chat, the receipt of each case leaves out Cash.
    assert receipt.text == case.receipt
    assert buttons(receipt) == receipt_buttons(kind=str(case.item["kind"]))


BOTH_CHATS = pytest.mark.parametrize(
    "chat", [pytest.param(PRIVATE, id="private"), pytest.param(TELEGRAM_GROUP, id="group")]
)
EVERY_BUTTON = pytest.mark.parametrize(
    "data",
    [pytest.param(DELETE, id="Delete"), pytest.param(YES, id="Yes"), pytest.param(NO, id="No")],
)
NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)
NOT_FOUND = "This Transaction doesn't exist, or you can't see it."
SIGN_UP = (
    "You need to sign up first. Open our private chat and send /start. Then tap the button again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, tap the button again."
)
FORMER_MEMBER = "A Former Member has a part in this Transaction, so it can't be deleted."
FAILED = "Something went wrong on our side. Please tap the button again shortly."


def popup(telegram: FakeTelegram) -> str:
    """The text of the one thing that the bot did: a popup that only the person who tapped sees."""
    [answer] = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.callback_query_id == "99"
    assert answer.show_alert is True
    assert answer.text is not None
    # Telegram takes no longer one.
    assert len(answer.text) <= 200
    return answer.text


@BOTH_CHATS
@EVERY_BUTTON
@pytest.mark.parametrize(
    ("found", "text"),
    [
        pytest.param(
            read_transaction(GROCERIES | {"can_change": False}), NOT_PERMITTED, id="can't change"
        ),
        pytest.param(
            read_transaction(GROCERIES | {"can_change": False, "revision": 2}),
            NOT_PERMITTED,
            id="can't change, and an old receipt",
        ),
        pytest.param(problem(404, "not_found"), NOT_FOUND, id="not found"),
        pytest.param(problem(403, "actor_not_registered"), SIGN_UP, id="not signed up"),
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4), NEW_NOTICE, id="new notice"
        ),
    ],
)
async def test_someone_who_may_not_change_it_gets_only_a_popup(
    found: httpx.Response,
    text: str,
    data: str,
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(found)

    await tap_button(data, bot, backend, chat)

    assert popup(telegram) == text
    assert backend.calls == ["getTransaction"]
    assert logs.getvalue() == ""


@BOTH_CHATS
@pytest.mark.parametrize(
    ("refusal", "text"),
    [
        pytest.param(problem(403, "not_permitted"), NOT_PERMITTED, id="not permitted"),
        pytest.param(problem(404, "not_found"), NOT_FOUND, id="not found"),
        pytest.param(problem(403, "actor_not_registered"), SIGN_UP, id="not signed up"),
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4), NEW_NOTICE, id="new notice"
        ),
        # The table of the ticket doesn't have this one, but the contract does.
        pytest.param(problem(409, "former_member_affected"), FORMER_MEMBER, id="former member"),
    ],
)
async def test_a_refused_delete_gives_only_a_popup(
    refusal: httpx.Response,
    text: str,
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.refuse_transaction_deletion(refusal)

    await tap_button(YES, bot, backend, chat)

    assert popup(telegram) == text
    assert backend.calls == ["getTransaction", "deleteTransaction"]
    assert logs.getvalue() == ""


DELETED = read_transaction(GROCERIES | {"deleted_at": "2025-11-24T17:00:00Z"})


@EVERY_BUTTON
@pytest.mark.parametrize("can_change", [True, False])
async def test_a_tap_on_a_deleted_transaction_says_that_it_is_deleted(
    can_change: bool, data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DELETED.json() | {"can_change": can_change}))

    await tap_button(data, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getTransaction"]
    deleted = changed(telegram, TELEGRAM_GROUP)
    assert deleted.text == f"Deleted: {GROCERIES_IN_GROUP}"
    assert deleted.reply_markup is None


async def test_a_yes_that_comes_after_the_yes_of_someone_else_says_that_it_is_deleted(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.refuse_transaction_deletion(problem(409, "transaction_deleted"))

    await tap_button(YES, bot, backend, TELEGRAM_GROUP)

    deleted = changed(telegram, TELEGRAM_GROUP)
    assert deleted.text == f"Deleted: {GROCERIES_IN_GROUP}"
    assert deleted.reply_markup is None


SECOND_REVISION = read_transaction(
    shared_expense("Groceries", {"Ana": 1980, "Ben": 1980}, paid_from=CASH, merchant="Lidl")
    | {"revision": 2}
)
CHANGED_GROCERIES = (
    "This Transaction has changed. This is how it is now:\n\n"
    "Expense €39.60 for Groceries at Lidl\nPaid by Ana\n€19.80 each: Ana, Ben\n24 Nov 2025"
)


@EVERY_BUTTON
async def test_a_tap_on_an_old_receipt_shows_the_current_one(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(SECOND_REVISION)

    await tap_button(data, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getTransaction"]
    current = changed(telegram, TELEGRAM_GROUP)
    assert current.text == CHANGED_GROCERIES
    assert buttons(current) == receipt_buttons(revision=2)


async def test_a_yes_just_after_an_edit_deletes_nothing_and_shows_the_current_receipt(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES), SECOND_REVISION)
    backend.refuse_transaction_deletion(problem(412, "revision_conflict", current_revision=2))

    await tap_button(YES, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getTransaction", "deleteTransaction", "getTransaction"]
    current = changed(telegram, TELEGRAM_GROUP)
    assert current.text == CHANGED_GROCERIES
    assert buttons(current) == receipt_buttons(revision=2)


async def test_a_yes_just_after_an_edit_that_took_the_rights_away_gives_only_a_popup(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(
        read_transaction(GROCERIES),
        read_transaction(SECOND_REVISION.json() | {"can_change": False}),
    )
    backend.refuse_transaction_deletion(problem(412, "revision_conflict", current_revision=2))

    await tap_button(YES, bot, backend, TELEGRAM_GROUP)

    assert popup(telegram) == NOT_PERMITTED


@BOTH_CHATS
@EVERY_BUTTON
async def test_a_tap_without_an_answer_of_the_backend_asks_for_another_one(
    data: str,
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.stop_answering()

    await tap_button(data, bot, backend, chat)

    assert popup(telegram) == FAILED
    assert logs.messages("WARNING") == ["A tap on a button failed"]


async def test_a_delete_that_may_have_worked_asks_for_another_tap(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.refuse_transaction_deletion(problem(409, "request_in_progress"))

    await tap_button(YES, bot, backend)

    # The next tap reads the Transaction again, so it finds out.
    assert popup(telegram) == FAILED
    assert logs.messages("WARNING") == ["A tap on a button failed"]
    assert logs.lines()[0]["backend_code"] == "request_in_progress"


async def test_the_rights_of_the_one_who_taps_yes_count_and_not_of_the_one_who_tapped_delete(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES), user="5550001")
    backend.answer_read(read_transaction(GROCERIES | {"can_change": False}), user="5550002")
    await tap_button(DELETE, bot, backend, TELEGRAM_GROUP, ANA)
    assert buttons(changed(telegram, TELEGRAM_GROUP))[0] == ("Yes", YES)
    telegram.calls.clear()

    await tap_button(YES, bot, backend, TELEGRAM_GROUP, BEN)

    assert popup(telegram) == NOT_PERMITTED
    assert backend.writes == []


async def test_someone_else_than_the_one_who_tapped_delete_can_tap_yes(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    await tap_button(DELETE, bot, backend, TELEGRAM_GROUP, ANA)
    telegram.calls.clear()

    await tap_button(YES, bot, backend, TELEGRAM_GROUP, BEN)

    assert [write.actor_id for write in backend.writes] == ["5550002"]
    assert changed_text(telegram, TELEGRAM_GROUP) == f"Deleted: {GROCERIES_IN_GROUP}"


NOT_MODIFIED = (
    "Bad Request: message is not modified: specified new message content and reply markup are"
    " exactly the same as a current content and reply markup of the message"
)


async def test_a_second_tap_on_yes_does_nothing_more(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES), DELETED)
    await tap_button(YES, bot, backend, TELEGRAM_GROUP)
    telegram.calls.clear()
    telegram.refuse(EditMessageText, NOT_MODIFIED)

    await tap_button(YES, bot, backend, TELEGRAM_GROUP)

    # The change asks for what the message shows already, so there is no new message.
    assert changed_text(telegram, TELEGRAM_GROUP) == f"Deleted: {GROCERIES_IN_GROUP}"
    assert backend.calls == ["getTransaction", "deleteTransaction", "getTransaction"]
    assert logs.getvalue() == ""


@pytest.mark.parametrize("data", [DELETE, NO])
async def test_a_second_tap_on_another_button_does_nothing_more(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.refuse(EditMessageText, NOT_MODIFIED)

    await tap_button(data, bot, backend)

    changed(telegram)
    assert logs.getvalue() == ""


def new_message(telegram: FakeTelegram, chat: dict[str, Any]) -> SendMessage:
    """The message that the bot sent because Telegram refused to change the old one."""
    *before, message = telegram.calls
    assert [type(call) for call in before[:2]] == [AnswerCallbackQuery, EditMessageText]
    assert isinstance(message, SendMessage)
    assert message.chat_id == chat["id"]
    return message


@BOTH_CHATS
@pytest.mark.parametrize(
    ("data", "start", "labels"),
    [
        pytest.param(DELETE, "Delete this?\n\nExpense", ["Yes", "No"], id="Delete"),
        pytest.param(YES, "Deleted: Expense", [], id="Yes"),
        pytest.param(NO, "Expense", ["Edit", "Delete"], id="No"),
    ],
)
async def test_a_message_that_telegram_cannot_change_any_more_gets_a_new_one(
    data: str,
    start: str,
    labels: list[str],
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.refuse(EditMessageText, "Bad Request: message can't be edited")

    await tap_button(data, bot, backend, chat)

    assert len(telegram.calls) == 3
    message = new_message(telegram, chat)
    assert message.text.startswith(start)
    assert [label for label, _ in buttons(message)] == labels


async def test_a_deleted_transaction_says_so_after_the_wait_that_telegram_asks_for(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, time: FakeTime
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.fail_next(EditMessageText, rate_limited(5))

    await tap_button(YES, bot, backend, TELEGRAM_GROUP, time=time)

    assert time.now == 5
    del telegram.calls[1]
    assert changed_text(telegram, TELEGRAM_GROUP) == f"Deleted: {GROCERIES_IN_GROUP}"


async def test_another_tap_says_that_it_is_deleted_if_telegram_asked_for_a_long_wait(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, time: FakeTime, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES), DELETED)
    telegram.fail_next(EditMessageText, rate_limited(3600))
    await tap_button(YES, bot, backend, TELEGRAM_GROUP, time=time)
    assert time.now == 0
    assert logs.messages("WARNING") == ["Telegram made the bot wait too long to send a message"]
    telegram.calls.clear()

    await tap_button(NO, bot, backend, TELEGRAM_GROUP, time=time)

    assert changed_text(telegram, TELEGRAM_GROUP) == f"Deleted: {GROCERIES_IN_GROUP}"


@EVERY_BUTTON
async def test_a_tap_in_a_chat_that_is_no_longer_linked_works(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_chat(problem(404, "chat_not_linked"))
    backend.answer_read(read_transaction(GROCERIES))

    await tap_button(data, bot, backend, TELEGRAM_GROUP)

    assert "getChat" not in backend.calls
    assert GROCERIES_IN_GROUP in changed_text(telegram, TELEGRAM_GROUP)


# A group chat that became a supergroup, as issue #87 found it by hand.
OLD_CHAT = {"id": -735100200, "type": "group", "title": "Flat 3B"}
NEW_CHAT = {"id": -1007351002003, "type": "supergroup", "title": "Flat 3B"}


@EVERY_BUTTON
async def test_a_receipt_from_before_the_supergroup_changes_with_the_old_chat_id(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))

    await tap_button(data, bot, backend, OLD_CHAT)

    assert GROCERIES_IN_GROUP in changed_text(telegram, OLD_CHAT)


async def test_a_receipt_from_before_the_supergroup_that_cannot_change_goes_to_the_new_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.refuse(EditMessageText, "Bad Request: message to edit not found")
    telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))

    await tap_button(NO, bot, backend, OLD_CHAT)

    assert [call.chat_id for call in telegram.calls if isinstance(call, SendMessage)] == [
        OLD_CHAT["id"],
        NEW_CHAT["id"],
    ]
    message = new_message(telegram, NEW_CHAT)
    assert message.text == GROCERIES_IN_GROUP
    assert buttons(message) == receipt_buttons()
    assert logs.getvalue() == ""


async def test_a_change_that_telegram_refuses_because_of_the_supergroup_gets_a_new_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.fail(EditMessageText, upgraded(EditMessageText(text="x")))
    telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))

    await tap_button(NO, bot, backend, OLD_CHAT)

    assert new_message(telegram, NEW_CHAT).text == GROCERIES_IN_GROUP


def upgraded(method: TelegramMethod[Any]) -> TelegramMigrateToChat:
    """The refusal of a call with the old chat id."""
    return TelegramMigrateToChat(
        method,
        "Bad Request: group chat was upgraded to a supergroup chat",
        migrate_to_chat_id=-1007351002003,
    )


@EVERY_BUTTON
@pytest.mark.parametrize(
    "item",
    [
        shared_expense("Groceries", {"Ana": 1845, "Ben": 1845}, paid_from=untracked_money(0)),
        loan("Ana", "Ben", own_account=BANK),
        settlement("Ana", "Ben", own_account=BANK),
    ],
    ids=["Expense", "Loan", "Settlement"],
)
async def test_a_message_in_a_group_chat_never_shows_the_account_of_the_person_who_tapped(
    item: dict[str, object], data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(item))

    await tap_button(data, bot, backend, TELEGRAM_GROUP, BEN)

    text = changed_text(telegram, TELEGRAM_GROUP)
    assert "Bank" not in text
    assert "Account" not in text
    assert "Untracked" not in text


@EVERY_BUTTON
@pytest.mark.parametrize("item", [income(CASH), transfer(CASH, BANK)], ids=["Income", "Transfer"])
async def test_a_made_up_tap_never_shows_an_account_in_a_group_chat(
    item: dict[str, object], data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    # No receipt of these kinds is ever in a group chat, but someone can make up the data.
    backend.answer_read(read_transaction(item))

    await tap_button(data, bot, backend, TELEGRAM_GROUP)

    assert popup(telegram) == NOT_FOUND
    assert backend.writes == []


async def test_the_question_about_a_long_receipt_still_fits_in_one_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    names = [f"Member number {number} with a very long name" for number in range(150)]
    everyone = shared_expense("Groceries", {"Ana": 100} | dict.fromkeys(names, 100))
    backend.answer_read(read_transaction(everyone))

    await tap_button(DELETE, bot, backend, TELEGRAM_GROUP)

    question = changed_text(telegram, TELEGRAM_GROUP)
    assert question.startswith("Delete this?\n\nExpense €151.00")
    assert " more\n" in question
    assert sizeof(question) <= 4096


async def test_a_tap_on_a_message_that_telegram_no_longer_shows_the_bot_works(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    update = tap(NO, ANA, TELEGRAM_GROUP, query_id="99").model_dump(mode="json", by_alias=True)
    update["callback_query"]["message"] = {"chat": TELEGRAM_GROUP, "message_id": 7, "date": 0}

    await build_dispatcher(frozenset({5550001}), backend).feed_update(
        bot, Update.model_validate(update)
    )

    assert changed_text(telegram, TELEGRAM_GROUP) == GROCERIES_IN_GROUP


async def test_a_tap_that_telegram_takes_no_answer_for_still_changes_the_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    telegram.refuse(AnswerCallbackQuery, "Bad Request: query is too old")

    await tap_button(NO, bot, backend)

    changed(telegram)
    assert logs.messages("WARNING") == ["The bot couldn't answer a tap"]


@EVERY_BUTTON
async def test_a_tap_by_someone_outside_the_allowlist_leaves_no_trace(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await tap_button(data, bot, backend, TELEGRAM_GROUP, CARA)

    assert_no_trace(telegram, backend, logs)
