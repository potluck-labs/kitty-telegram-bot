"""Whole updates with the Pick an Account button of a Notification about Untracked money.

Ana recorded each Transaction, and Ben is on one side of the money. Cash and Bank are his Accounts.
"""

from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, EditMessageText

from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    account,
    category,
    flat_group,
    flat_member_id,
    income,
    loan,
    problem,
    read_transaction,
    settlement,
    shared_expense,
    transaction_edited,
    transaction_recorded,
    transfer,
    untracked_money,
    untracked_money_added,
)
from tests.harness.edits import CHANGED_SINCE, answer_of, as_message, asked, reply_to, tap_edit
from tests.harness.logs import LogOutput
from tests.harness.receipts import (
    SHORT_ID,
    TRANSACTION_ID,
    changed_message,
    link_flat_chat,
    popup,
    receipt_buttons,
    short_id_of,
    tap_button,
)
from tests.harness.running import deliver_to_user
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import TimeByHand
from tests.harness.updates import BEN, TELEGRAM_GROUP

pytestmark = pytest.mark.usefixtures("started_bot", "bens_accounts")

TO_BEN = "5550002"
BENS_CHAT = {"id": 5550002, "type": "private", "first_name": "Ben"}
UNTRACKED = untracked_money(0)
DINNER = shared_expense("Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", paid_from=UNTRACKED)
DINNER_FROM_CASH = shared_expense(
    "Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", paid_from=CASH
) | {"revision": 2}

RECEIPT = (
    "Expense €30.00 for Eating out from Untracked money\nGroup: Flat 3B\nPaid by Ben\n"
    "€15.00 each: Ana, Ben\n24 Nov 2025\nFrom Untracked money."
    " Add your Accounts with /account new."
)
HAS_CHANGED = "This Transaction has changed. This is how it is now:\n\n"
NOT_FOUND = "This Transaction doesn't exist, or you can't see it."
NO_ACCOUNT = (
    "You have no open Account to pick. Add one with /account new <name> [opening balance]."
    " Then tap the button again."
)
PICK = f"tx:pick:{SHORT_ID}:1"
PICK_CASH = f"a:{SHORT_ID}:{short_id_of(CASH)}:1"
CASH_AND_BANK = [("Cash", PICK_CASH), ("Bank", f"a:{SHORT_ID}:{short_id_of(BANK)}:1")]
BOTH_TAPS = pytest.mark.parametrize(
    "data", [pytest.param(PICK, id="Pick an Account"), pytest.param(PICK_CASH, id="Cash")]
)


def with_pick(revision: int = 1) -> list[tuple[str, str | None]]:
    """The buttons of a Transaction with Ben on Untracked money."""
    return [("Pick an Account", f"tx:pick:{SHORT_ID}:{revision}"), *receipt_buttons(revision)]


@pytest.fixture
def bens_accounts(backend: FakeBackend, telegram: FakeTelegram) -> None:
    link_flat_chat(backend, telegram)
    backend.answer_directory(CASH, BANK, REVOLUT, UNTRACKED, more_groups=[flat_group(me="Ben")])


async def test_ben_picks_the_account_that_paid_for_what_ana_recorded(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, hand_time: TimeByHand
) -> None:
    """The example in the docs."""
    added = untracked_money_added(DINNER, my_share=1500, user=TO_BEN)
    data = await deliver_to_user(TO_BEN, added, bot, telegram, backend, hand_time)
    assert list(data) == ["Pick an Account", "Edit", "Delete"]
    backend.answer_read(read_transaction(DINNER), user=TO_BEN)

    await tap_button(data["Pick an Account"], bot, backend, BENS_CHAT, BEN)

    question = changed_message(telegram, BENS_CHAT)
    assert question.text is not None
    assert question.text.startswith("Pick an Account:\n\nExpense €30.00 for Eating out")
    # Revolut is closed.
    accounts = dict(buttons(question))
    assert list(accounts) == ["Cash", "Bank"]
    assert backend.writes == []
    backend.answer_edit(DINNER_FROM_CASH)

    await tap_button(accounts["Cash"] or "", bot, backend, BENS_CHAT, BEN)

    assert backend.writes == [
        Write(
            {
                "kind": "expense",
                "amount": 3000,
                "group_id": FLAT_GROUP_ID,
                "category_id": category("Eating out")["id"],
                "payer_member_id": flat_member_id("Ben"),
                "split": {
                    "kind": "equal",
                    "member_ids": [flat_member_id("Ana"), flat_member_id("Ben")],
                },
                "account_id": CASH["id"],
            },
            "tg:cb:99",
            transaction_id=TRANSACTION_ID,
            revision=1,
            actor_id=TO_BEN,
        )
    ]
    receipt = changed_message(telegram, BENS_CHAT)
    assert receipt.text == (
        "Expense €30.00 for Eating out from Cash\nGroup: Flat 3B\nPaid by Ben\n"
        "€15.00 each: Ana, Ben\n24 Nov 2025"
    )
    assert buttons(receipt) == receipt_buttons(revision=2)


BETWEEN_TWO = {"kind": "loan", "amount": 5000, "group_id": FLAT_GROUP_ID, "note": "for the trip"}
ANA_ID, BEN_ID = flat_member_id("Ana"), flat_member_id("Ben")


@pytest.mark.parametrize(
    ("item", "direction", "body", "sides"),
    [
        pytest.param(
            loan("Ana", "Ben", note="for the trip"),
            "received",
            BETWEEN_TWO | {"lender_member_id": ANA_ID, "borrower_member_id": BEN_ID},
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben",
            id="received a Loan",
        ),
        pytest.param(
            loan("Ben", "Ana", recorded_by="Ana", note="for the trip"),
            "paid",
            BETWEEN_TWO | {"lender_member_id": BEN_ID, "borrower_member_id": ANA_ID},
            "Loan €50.00\nGroup: Flat 3B\nLent by Ben to Ana",
            id="gave a Loan",
        ),
        pytest.param(
            settlement("Ana", "Ben", balance="loan", note="for the trip"),
            "received",
            BETWEEN_TWO
            | {"kind": "settlement", "payer_member_id": ANA_ID, "payee_member_id": BEN_ID}
            | {"balance": "loan"},
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Ben\nAgainst the Loan balance",
            id="received a Settlement",
        ),
        pytest.param(
            settlement("Ben", "Ana", recorded_by="Ana", note="for the trip"),
            "paid",
            BETWEEN_TWO
            | {"kind": "settlement", "payer_member_id": BEN_ID, "payee_member_id": ANA_ID}
            | {"balance": "shared"},
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ben to Ana\nAgainst the Shared balance",
            id="paid a Settlement",
        ),
    ],
)
async def test_ben_picks_an_account_on_either_side_of_a_loan_and_a_settlement(
    item: dict[str, object],
    direction: str,
    body: dict[str, object],
    sides: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    added = untracked_money_added(item, direction=direction, my_share=None, user=TO_BEN)
    data = await deliver_to_user(TO_BEN, added, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(item))
    backend.answer_edit(
        item | {"revision": 2, "my_account": income(BANK)["account"]}  # As `loan()` shows it.
    )

    await tap_button(data["Pick an Account"], bot, backend, BENS_CHAT, BEN)

    question = changed_message(telegram, BENS_CHAT)
    assert question.text is not None
    assert question.text.startswith(f"Pick an Account:\n\n{sides}")
    assert buttons(question) == CASH_AND_BANK

    await tap_button(f"a:{SHORT_ID}:{short_id_of(BANK)}:1", bot, backend, BENS_CHAT, BEN)

    assert backend.writes == [
        Write(
            body | {"account_id": BANK["id"]},
            "tg:cb:99",
            transaction_id=TRANSACTION_ID,
            revision=1,
            actor_id=TO_BEN,
        )
    ]
    receipt = changed_message(telegram, BENS_CHAT)
    assert receipt.text == f"{sides}\nYour Account: Bank\n24 Nov 2025\nNote: for the trip"
    assert buttons(receipt) == receipt_buttons(revision=2)


@pytest.mark.parametrize(
    "listed",
    [pytest.param([UNTRACKED], id="none"), pytest.param([REVOLUT, UNTRACKED], id="only closed")],
)
async def test_without_an_open_account_a_popup_explains_how_to_add_one(
    listed: list[dict[str, object]], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(*listed, more_groups=[flat_group(me="Ben")])
    backend.answer_read(read_transaction(DINNER))

    await tap_button(PICK, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == NO_ACCOUNT


async def test_each_of_twenty_open_accounts_is_a_button(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    names = [f"{number:02} {'x' * 61}" for number in range(20)]
    backend.answer_directory(*(account(name, 0) for name in names), UNTRACKED)
    backend.answer_read(read_transaction(DINNER))

    await tap_button(PICK, bot, backend, BENS_CHAT, BEN)

    assert [label for label, _ in buttons(changed_message(telegram, BENS_CHAT))] == names


# What the Transaction is after someone else edited it.
CHANGED = pytest.mark.parametrize(
    ("current", "text", "expected"),
    [
        pytest.param(DINNER | {"revision": 2}, RECEIPT, with_pick(2), id="still Untracked money"),
        pytest.param(
            DINNER_FROM_CASH,
            "Expense €30.00 for Eating out from Cash\nGroup: Flat 3B\nPaid by Ben\n"
            "€15.00 each: Ana, Ben\n24 Nov 2025",
            receipt_buttons(2),
            id="from an Account already",
        ),
        pytest.param(
            shared_expense("Eating out", {"Ana": 1500, "Ben": 1500}) | {"revision": 2},
            "Expense €30.00 for Eating out\nGroup: Flat 3B\nPaid by Ana\n"
            "€15.00 each: Ana, Ben\n24 Nov 2025",
            receipt_buttons(2),
            id="no longer on that side",
        ),
    ],
)


@CHANGED
@pytest.mark.parametrize(
    "data",
    [PICK, PICK_CASH, f"tx:edit:{SHORT_ID}:1", f"tx:delete:{SHORT_ID}:1"],
    ids=["Pick an Account", "Cash", "Edit", "Delete"],
)
async def test_a_tap_after_an_edit_shows_the_current_transaction(
    data: str,
    current: dict[str, object],
    text: str,
    expected: list[tuple[str, str | None]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(current))

    await tap_button(data, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == HAS_CHANGED + text
    assert buttons(change) == expected
    assert backend.writes == []


@CHANGED
async def test_an_edit_just_before_the_pick_wins_and_the_message_shows_it(
    current: dict[str, object],
    text: str,
    expected: list[tuple[str, str | None]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(DINNER), read_transaction(current))
    backend.refuse_edit(problem(412, "revision_conflict", current_revision=2))

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == HAS_CHANGED + text
    assert buttons(change) == expected


# Ana gave Ben's side to Cara. Only the two sides may change a Loan or a Settlement.
TAKEN_OFF = {"revision": 2, "my_account": None, "can_change": False}
TAKES_BEN_OFF = pytest.mark.parametrize(
    ("before", "current", "text"),
    [
        pytest.param(
            loan("Ana", "Ben"),
            loan("Ana", "Cara") | TAKEN_OFF,
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Cara\n24 Nov 2025",
            id="Loan",
        ),
        pytest.param(
            settlement("Ana", "Ben"),
            settlement("Ana", "Cara") | TAKEN_OFF,
            "Settlement €50.00\nGroup: Flat 3B\nPaid by Ana to Cara\nAgainst the Shared balance\n"
            "24 Nov 2025",
            id="Settlement",
        ),
    ],
)


@BOTH_TAPS
@TAKES_BEN_OFF
async def test_a_tap_after_ben_was_taken_off_shows_the_transaction_without_buttons(
    data: str,
    before: dict[str, object],
    current: dict[str, object],
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    added = untracked_money_added(before, direction="received", my_share=None, user=TO_BEN)
    await deliver_to_user(TO_BEN, added, bot, telegram, backend, hand_time)
    backend.answer_read(read_transaction(current))

    await tap_button(data, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == HAS_CHANGED + text
    assert buttons(change) == []
    assert backend.writes == []


@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(problem(412, "revision_conflict", current_revision=2), id="old revision"),
        # The contract doesn't say which of the two the backend checks first.
        pytest.param(problem(403, "not_permitted"), id="no rights"),
    ],
)
@TAKES_BEN_OFF
async def test_an_edit_that_takes_ben_off_just_before_the_pick_shows_the_transaction(
    refusal: httpx.Response,
    before: dict[str, object],
    current: dict[str, object],
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(before), read_transaction(current))
    backend.refuse_edit(refusal)

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == HAS_CHANGED + text
    assert buttons(change) == []


@BOTH_TAPS
async def test_a_side_that_is_not_on_untracked_money_is_never_moved(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """The bot makes no such button, so someone made up its data."""
    backend.answer_read(read_transaction(DINNER_FROM_CASH | {"revision": 1}))

    await tap_button(data, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert (change.text or "").startswith(HAS_CHANGED)
    assert buttons(change) == receipt_buttons()
    assert backend.writes == []


GONE = pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(problem(409, "account_closed"), id="closed"),
        pytest.param(problem(404, "not_found"), id="deleted"),
    ],
)


@GONE
async def test_an_account_that_was_closed_or_deleted_since_brings_the_list_again(
    refusal: httpx.Response, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER))
    backend.refuse_edit(refusal)
    backend.answer_directory(BANK, UNTRACKED)

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == (
        f"This Account was closed or deleted, so nothing has changed. Pick an Account:\n\n{RECEIPT}"
    )
    assert buttons(change) == [("Bank", f"a:{SHORT_ID}:{short_id_of(BANK)}:1")]


@GONE
async def test_without_another_open_account_the_message_gets_its_first_buttons_back(
    refusal: httpx.Response, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER))
    backend.refuse_edit(refusal)
    backend.answer_directory(UNTRACKED)

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    answer, change = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.text == NO_ACCOUNT
    assert isinstance(change, EditMessageText)
    assert change.text == RECEIPT
    assert buttons(change) == with_pick()


async def test_a_transaction_that_ben_can_no_longer_see_gives_only_a_popup(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """The refusal of the edit has the same code as one about the Account."""
    backend.answer_read(read_transaction(DINNER), problem(404, "not_found"))
    backend.refuse_edit(problem(404, "not_found"))

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == NOT_FOUND


DELETED_DINNER = read_transaction(DINNER | {"deleted_at": SENT_AT})


@BOTH_TAPS
async def test_a_deleted_transaction_says_so_and_loses_its_buttons(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(DELETED_DINNER)

    await tap_button(data, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == f"Deleted: {RECEIPT}"
    assert buttons(change) == []


async def test_a_delete_just_before_the_pick_says_so(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER), DELETED_DINNER)
    backend.refuse_edit(problem(409, "transaction_deleted"))

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == f"Deleted: {RECEIPT}"
    assert buttons(change) == []


NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)
SIGN_UP = (
    "You need to sign up first. Open our private chat and send /start. Then tap the button again."
)
NEW_NOTICE = (
    "Kitty has a new privacy notice. Open our private chat and send /start to read it."
    " When you have agreed to it, tap the button again."
)
TAP_FAILED = "Something went wrong on our side. Please tap the button again shortly."
NOT_SIGNED_UP = problem(403, "actor_not_registered")
NOTICE_CHANGED = problem(403, "notice_not_accepted", current_version=4)


@BOTH_TAPS
@pytest.mark.parametrize(
    ("found", "text"),
    [
        pytest.param(read_transaction(DINNER | {"can_change": False}), NOT_PERMITTED, id="rights"),
        pytest.param(problem(404, "not_found"), NOT_FOUND, id="not found"),
        pytest.param(NOT_SIGNED_UP, SIGN_UP, id="not signed up"),
        pytest.param(NOTICE_CHANGED, NEW_NOTICE, id="new notice"),
    ],
)
async def test_someone_who_may_not_change_it_gets_only_a_popup(
    data: str,
    found: httpx.Response,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(found)

    await tap_button(data, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == text
    assert backend.calls == ["getTransaction"]


@pytest.mark.parametrize(
    ("refusal", "text"),
    [
        pytest.param(problem(403, "not_permitted"), NOT_PERMITTED, id="not permitted"),
        pytest.param(NOT_SIGNED_UP, SIGN_UP, id="not signed up"),
        pytest.param(NOTICE_CHANGED, NEW_NOTICE, id="new notice"),
        pytest.param(
            problem(409, "former_member_affected"),
            "A Former Member has a part in this Transaction, so its Account can't be changed.",
            id="former member",
        ),
    ],
)
async def test_a_refused_pick_gives_only_a_popup(
    refusal: httpx.Response,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(DINNER))
    backend.refuse_edit(refusal)

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == text
    assert logs.getvalue() == ""


async def test_a_pick_that_may_have_worked_asks_for_another_tap(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(DINNER))
    backend.lose_edit_answer()

    await tap_button(PICK_CASH, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == TAP_FAILED
    [line] = logs.lines()
    assert (line["level"], line["message"]) == ("WARNING", "A tap on a button failed")


@pytest.mark.parametrize(
    ("refusal", "text"),
    [
        pytest.param(NOT_SIGNED_UP, SIGN_UP, id="not signed up"),
        pytest.param(NOTICE_CHANGED, NEW_NOTICE, id="new notice"),
    ],
)
async def test_a_list_of_accounts_that_the_backend_refuses_gives_only_a_popup(
    refusal: httpx.Response, text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER))
    backend.refuse_directory(refusal)

    await tap_button(PICK, bot, backend, BENS_CHAT, BEN)

    assert popup(telegram) == text


@BOTH_TAPS
async def test_a_made_up_tap_never_shows_accounts_in_a_group_chat(
    data: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER))

    await tap_button(data, bot, backend, TELEGRAM_GROUP, BEN)

    assert popup(telegram) == NOT_FOUND
    assert backend.writes == []


async def test_no_after_delete_brings_pick_an_account_back(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(DINNER))

    await tap_button(f"tx:no:{SHORT_ID}:1", bot, backend, BENS_CHAT, BEN)

    change = changed_message(telegram, BENS_CHAT)
    assert change.text == RECEIPT
    assert buttons(change) == with_pick()


LOAN = loan("Ana", "Ben")


async def edit_loan(bot: Bot, telegram: FakeTelegram, backend: FakeBackend) -> None:
    """Let Ben tap Edit and send a command back. Forget what the bot did before the reply."""
    await tap_edit(bot, backend, BENS_CHAT, BEN)
    to = as_message(asked(telegram, BENS_CHAT), BENS_CHAT)
    telegram.calls.clear()
    command = "/loan 50 @ben_lisbon by:@ana_berlin in:flat3b"
    await reply_to(to, command, bot, backend, BENS_CHAT, BEN)


# What Ben's private chat shows after his edit reply, and the buttons under it.
AFTER_A_REPLY = pytest.mark.parametrize(
    ("current", "expected"),
    [
        pytest.param(LOAN | {"revision": 2}, with_pick(2), id="Untracked money"),
        pytest.param(
            loan("Ana", "Ben", own_account=CASH) | {"revision": 2},
            receipt_buttons(2),
            id="from an Account",
        ),
        pytest.param(loan("Ana", "Cara") | TAKEN_OFF, [], id="no rights"),
    ],
)


@AFTER_A_REPLY
async def test_the_receipt_after_an_edit_reply_follows_the_side_of_ben(
    current: dict[str, object],
    expected: list[tuple[str, str | None]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(LOAN))
    backend.answer_edit(current)

    await edit_loan(bot, telegram, backend)

    [change] = telegram.calls
    assert isinstance(change, EditMessageText)
    assert buttons(change) == expected


@AFTER_A_REPLY
async def test_the_new_message_after_an_edit_of_an_old_revision_follows_the_side_of_ben(
    current: dict[str, object],
    expected: list[tuple[str, str | None]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    # The tap and the reply read the first revision. The backend then refuses the edit of it.
    first = read_transaction(LOAN)
    backend.answer_read(first, first, read_transaction(current))
    backend.refuse_edit(problem(412, "revision_conflict", current_revision=2))

    await edit_loan(bot, telegram, backend)

    answer = answer_of(telegram, BENS_CHAT)
    # Without the button, the message doesn't ask for a tap on it.
    start = (
        CHANGED_SINCE if expected else CHANGED_SINCE.replace(" Tap Edit again to change it.", "")
    )
    assert answer.text.startswith(f"{start}\n\nLoan €50.00\n")
    assert buttons(answer) == expected


@pytest.mark.parametrize(
    "item",
    [
        pytest.param(transaction_recorded(DINNER, my_share=1500, user=TO_BEN), id="recorded"),
        pytest.param(transaction_edited(DINNER, DINNER, edited_by="Ana", user=TO_BEN), id="edited"),
    ],
)
async def test_the_first_message_of_another_notification_has_only_edit_and_delete(
    item: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    hand_time: TimeByHand,
) -> None:
    data = await deliver_to_user(TO_BEN, item, bot, telegram, backend, hand_time)

    assert list(data) == ["Edit", "Delete"]


@pytest.mark.parametrize(
    ("item", "chat"),
    [
        pytest.param(DINNER, TELEGRAM_GROUP, id="group chat"),
        pytest.param(transfer(UNTRACKED, CASH), BENS_CHAT, id="Transfer"),
    ],
)
async def test_other_messages_never_get_pick_an_account(
    item: dict[str, object],
    chat: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(item))

    await tap_button(f"tx:no:{SHORT_ID}:1", bot, backend, chat, BEN)

    assert buttons(changed_message(telegram, chat)) == receipt_buttons()
