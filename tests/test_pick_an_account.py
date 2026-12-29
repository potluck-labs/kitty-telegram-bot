"""Whole updates with the Pick an Account button of a Notification about Untracked money.

Ana recorded each Transaction, and Ben is on one side of the money. Cash and Bank are his Accounts.
"""

import pytest
from aiogram import Bot

from tests.harness.backend import (
    BANK,
    CASH,
    REVOLUT,
    FakeBackend,
    Write,
    category,
    flat_group,
    flat_member_id,
    read_transaction,
    shared_expense,
    untracked_money,
    untracked_money_added,
)
from tests.harness.receipts import (
    TRANSACTION_ID,
    changed_message,
    link_flat_chat,
    receipt_buttons,
    tap_button,
)
from tests.harness.running import deliver_to_user
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.time import TimeByHand
from tests.harness.updates import BEN

pytestmark = pytest.mark.usefixtures("started_bot", "bens_accounts")

TO_BEN = "5550002"
BENS_CHAT = {"id": 5550002, "type": "private", "first_name": "Ben"}
UNTRACKED = untracked_money(0)
DINNER = shared_expense("Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", paid_from=UNTRACKED)
DINNER_FROM_CASH = shared_expense(
    "Eating out", {"Ana": 1500, "Ben": 1500}, payer="Ben", paid_from=CASH
) | {"revision": 2}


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
                "group_id": DINNER["group"]["id"],  # type: ignore[index]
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
