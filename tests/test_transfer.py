"""Whole updates with `/transfer` in the private chat."""

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import FakeBackend, Write, account, problem, transfer, untracked_money
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent

CASH = account("Cash", 0, is_default=True)
BANK = account("Bank", 15000)
REVOLUT = account("Revolut", 0, is_closed=True)
# `message()` was sent at 17:00 in Berlin, which is Ana's time zone.
SENT_AT = "2025-11-24T16:00:00Z"


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram, backend: FakeBackend) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    backend.answer_directory_accounts(CASH, BANK, REVOLUT, untracked_money(0))
    backend.answer_transaction(transfer(BANK, CASH, amount=20_000, happened_on="2025-11-24"))


async def test_a_transfer_goes_from_the_first_account_to_the_second(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/transfer 200 bank cash", bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    body = {
        "kind": "transfer",
        "amount": 20_000,
        "from_account_id": BANK["id"],
        "to_account_id": CASH["id"],
        "happened_at": SENT_AT,
    }
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Transfer €200.00 from Bank to Cash\n24 Nov 2025"


async def test_a_transfer_can_have_a_note(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(
        transfer(BANK, CASH, amount=20_000, happened_on="2025-11-24", note="for the market")
    )

    await send("/transfer 200 bank cash note:for the market", bot, backend)

    body = {
        "kind": "transfer",
        "amount": 20_000,
        "from_account_id": BANK["id"],
        "to_account_id": CASH["id"],
        "note": "for the market",
        "happened_at": SENT_AT,
    }
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == ("Transfer €200.00 from Bank to Cash\n24 Nov 2025\nNote: for the market")


async def test_a_transfer_on_another_day_happened_at_noon_in_the_time_zone_of_the_sender(
    bot: Bot, backend: FakeBackend
) -> None:
    await send("/transfer 200 bank cash on:yesterday", bot, backend)

    [write] = backend.writes
    assert write.body is not None
    assert write.body["happened_at"] == "2025-11-23T11:00:00Z"


USAGE = (
    "\n\nUsage: /transfer <amount> <from-account> <to-account> [on:] [note:]\n"
    "Example: /transfer 200 bank cash note:for the market"
)
UNTRACKED = f"Untracked money can't be picked. You can pick Cash or Bank.{USAGE}"
REVOLUT_IS_CLOSED = f"Revolut is closed. Open it again with /account reopen revolut.{USAGE}"
SAME_ACCOUNT = "Both names mean the same Account. A Transfer needs two different ones."


@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param("/transfer 200 untracked cash", UNTRACKED, id="from untracked"),
        pytest.param("/transfer 200 bank untracked", UNTRACKED, id="to untracked"),
        pytest.param("/transfer 200 untracked untracked", UNTRACKED, id="untracked twice"),
        pytest.param("/transfer 200 revolut cash", REVOLUT_IS_CLOSED, id="from closed"),
        pytest.param("/transfer 200 bank revolut", REVOLUT_IS_CLOSED, id="to closed"),
        pytest.param("/transfer 200 bank bank", SAME_ACCOUNT, id="same account"),
        pytest.param("/transfer 200 bank BA", SAME_ACCOUNT, id="same account by a prefix"),
        pytest.param(
            "/transfer 200 banc revolut on:31.02",
            'No Account is named "banc". The closest are Bank, Cash, and Revolut.\n'
            "Revolut is closed. Open it again with /account reopen revolut.\n"
            'No calendar or clock has "31.02". The day comes before the month, such as 20.11.'
            f"{USAGE}",
            id="unknown, closed, and no such date",
        ),
    ],
)
async def test_a_transfer_with_a_problem_is_not_recorded(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    assert backend.writes == []
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.parametrize(
    ("refusal", "reply_text"),
    [
        # The backend doesn't say which of the two is closed.
        pytest.param(
            problem(409, "account_closed"),
            "Bank or Cash is closed. Send /account to see which one."
            " Open it again with /account reopen bank or /account reopen cash.",
            id="closed",
        ),
        pytest.param(
            problem(422, "validation_failed", {"to_account_id": "account_is_untracked"}),
            UNTRACKED,
            id="untracked",
        ),
        pytest.param(
            problem(422, "validation_failed", {"to_account_id": "same_account"}),
            SAME_ACCOUNT,
            id="same account",
        ),
    ],
)
async def test_a_transfer_that_the_backend_refuses_says_what_went_wrong(
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_transaction(refusal)

    await send("/transfer 200 bank cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""
