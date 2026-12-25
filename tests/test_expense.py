"""Whole updates with `/expense` in the private chat. Ana's Default Account is Cash."""

from datetime import datetime

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import (
    ANAS_FLAT_MEMBER_ID,
    ANAS_MEMBER_ID,
    BENS_FLAT_MEMBER_ID,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    PERSONAL_GROUP_ID,
    FakeBackend,
    Write,
    account,
    category,
    expense,
    problem,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent

CASH = account("Cash", 0, is_default=True)
BANK = account("Bank", 15000)
DEFAULT_BANK = account("Bank", 15000, is_default=True)
REVOLUT = account("Revolut", 0, is_closed=True)
UNTRACKED = untracked_money(0)


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram, backend: FakeBackend) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    backend.answer_directory_accounts(CASH, BANK, REVOLUT, UNTRACKED)
    backend.answer_transaction(expense("Groceries", CASH))


def request_body(category_name: str, amount: int, **others: object) -> dict[str, object]:
    """Build the request of an Expense of Ana alone in her Personal Group."""
    return {
        "kind": "expense",
        "amount": amount,
        "group_id": PERSONAL_GROUP_ID,
        "category_id": category(category_name)["id"],
        "payer_member_id": ANAS_MEMBER_ID,
        "split": {"kind": "equal", "member_ids": [ANAS_MEMBER_ID]},
        # `message()` was sent at 17:00 in Berlin, which is Ana's time zone.
        "happened_at": "2025-11-24T16:00:00Z",
        "origin_chat_id": "5550001",
    } | others


@pytest.mark.parametrize(
    ("text", "accounts", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/expense 4.50 eating-out",
            [CASH, BANK, UNTRACKED],
            request_body("Eating out", 450),
            expense("Eating out", CASH, amount=450),
            "Expense €4.50 for Eating out from Cash\n20 Nov 2026",
            id="default account",
        ),
        pytest.param(
            "/expense 4.50 eating-out",
            [UNTRACKED],
            request_body("Eating out", 450),
            expense("Eating out", UNTRACKED, amount=450),
            "Expense €4.50 for Eating out from Untracked money\n20 Nov 2026\n"
            "From Untracked money. Add your Accounts with /account new.",
            id="user with no account",
        ),
        pytest.param(
            "/expense 3 eating-out",
            [DEFAULT_BANK, UNTRACKED],
            request_body("Eating out", 300),
            expense("Eating out", DEFAULT_BANK, amount=300),
            "Expense €3.00 for Eating out from Bank\n20 Nov 2026",
            id="first account is the default",
        ),
        pytest.param(
            "/expense 36.90 eat at:Pizza Hut",
            [CASH, BANK, UNTRACKED],
            request_body("Eating out", 3690, merchant="Pizza Hut"),
            expense("Eating out", CASH, amount=3690, merchant="Pizza Hut"),
            "Expense €36.90 for Eating out at Pizza Hut from Cash\n20 Nov 2026",
            id="category prefix and merchant",
        ),
        pytest.param(
            "/expense 36,90 groceries at:lidl from:bank",
            [CASH, BANK, UNTRACKED],
            request_body("Groceries", 3690, merchant="lidl", account_id=BANK["id"]),
            expense("Groceries", BANK, amount=3690, merchant="lidl"),
            "Expense €36.90 for Groceries at lidl from Bank\n20 Nov 2026",
            id="decimal comma and account",
        ),
        pytest.param(
            "/expense 12 household note:light bulbs for the hall",
            [CASH, BANK, UNTRACKED],
            request_body("Household", 1200, note="light bulbs for the hall"),
            expense("Household", CASH, amount=1200, note="light bulbs for the hall"),
            "Expense €12.00 for Household from Cash\n20 Nov 2026\nNote: light bulbs for the hall",
            id="note",
        ),
        pytest.param(
            "/expense 12 groceries in:personal",
            [CASH, BANK, UNTRACKED],
            request_body("Groceries", 1200),
            expense("Groceries", CASH, amount=1200),
            "Expense €12.00 for Groceries from Cash\n20 Nov 2026",
            id="personal group by name",
        ),
    ],
)
async def test_an_expense_is_recorded_in_the_personal_group(
    text: str,
    accounts: list[dict[str, object]],
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory_accounts(*accounts)
    backend.answer_transaction(recorded)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == receipt


async def test_an_expense_with_a_date_and_a_time_happened_then_in_the_time_zone_of_the_sender(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(expense("Groceries", CASH, amount=1200, happened_on="2026-11-18"))
    sent_at = datetime.fromisoformat("2026-11-20T08:00:00Z")

    await send("/expense 12 groceries on:18.11 18:30", bot, backend, sent_at=sent_at)

    body = request_body("Groceries", 1200, happened_at="2026-11-18T17:30:00Z")
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Expense €12.00 for Groceries from Cash\n18 Nov 2026"


async def test_a_long_merchant_is_recorded_in_full_and_shortened_in_the_receipt(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    merchant = "x" * 4000
    backend.answer_transaction(expense("Groceries", CASH, amount=1200, merchant=merchant))

    await send(f"/expense 12 groceries at:{merchant}", bot, backend)

    body = request_body("Groceries", 1200, merchant=merchant)
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == f"Expense €12.00 for Groceries at {'x' * 200}… from Cash\n20 Nov 2026"


USAGE = (
    "\n\nUsage: /expense <amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]\n"
    "Example: /expense 36.90 eating-out at:Pizza Hut on:20.11 18:30"
)
NOT_FROM_UNTRACKED = f"Untracked money can't be picked. You can pick Cash or Bank.{USAGE}"
UNKNOWN_CATEGORY = (
    'No Category is named "pharmacy". The closest are Groceries, Eating out, and Household.'
)


@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param("/expense 36.90 groceries from:untracked", NOT_FROM_UNTRACKED, id="untracked"),
        pytest.param(
            "/expense 12 groceries from:revolut",
            f"Revolut is closed. Open it again with /account reopen revolut.{USAGE}",
            id="closed",
        ),
        pytest.param("/expense 4.50 pharmacy", f"{UNKNOWN_CATEGORY}{USAGE}", id="unknown category"),
        pytest.param(
            "/expense 12 pharmacy in:work",
            f'No Group is named "work". The closest is Personal.{USAGE}',
            id="unknown group",
        ),
        pytest.param(
            "/expense 12 pharmacy from:revolut on:tomorrow",
            f"{UNKNOWN_CATEGORY}\n"
            "Revolut is closed. Open it again with /account reopen revolut.\n"
            '"tomorrow" doesn\'t work as a date.'
            f" Type it like 20.11 or 20.11 18:30, or type yesterday.{USAGE}",
            id="several problems",
        ),
    ],
)
async def test_an_expense_with_a_problem_is_not_recorded(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


async def test_a_split_that_mixes_amounts_and_percentages_is_refused_before_any_call(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/expense 36.90 groceries split:@ana=20,@ben=50%", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        "A Split can't mix amounts and percentages."
        f" Give every Member an amount, or give every Member a percentage.{USAGE}"
    )


@pytest.mark.parametrize(
    ("options", "fields"),
    [
        pytest.param(
            "split:me=100%",
            {
                "split": {
                    "kind": "percent",
                    "shares": [{"member_id": ANAS_MEMBER_ID, "percent": 100}],
                }
            },
            id="percent",
        ),
        pytest.param(
            "split:@ana=12",
            {
                "split": {
                    "kind": "exact",
                    "shares": [{"member_id": ANAS_MEMBER_ID, "amount": 1200}],
                }
            },
            id="exact",
        ),
        pytest.param("split:@ana_berlin", {}, id="equal"),
        pytest.param("by:me from:bank", {"account_id": BANK["id"]}, id="by me from an account"),
        pytest.param(
            "by:@ana from:bank", {"account_id": BANK["id"]}, id="by the own name from an account"
        ),
    ],
)
async def test_the_sender_can_name_themselves_in_the_split_and_as_the_payer(
    options: str, fields: dict[str, object], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/expense 12 groceries {options}", bot, backend)

    assert backend.writes == [Write(request_body("Groceries", 1200, **fields), "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Expense €50.00 for Groceries from Cash\n20 Nov 2026"


FLAT = {
    "group_id": FLAT_GROUP_ID,
    "payer_member_id": ANAS_FLAT_MEMBER_ID,
    "split": {"kind": "equal", "member_ids": [ANAS_FLAT_MEMBER_ID, BENS_FLAT_MEMBER_ID]},
}


@pytest.mark.parametrize(
    ("options", "fields"),
    [
        pytest.param("in:flat", {}, id="no split"),
        pytest.param(
            "split:@ben",
            {"split": {"kind": "equal", "member_ids": [BENS_FLAT_MEMBER_ID]}},
            id="only ben, and the payer is not added",
        ),
        pytest.param(
            "split:@ben=16.90,me=20",
            {
                "split": {
                    "kind": "exact",
                    "shares": [
                        {"member_id": BENS_FLAT_MEMBER_ID, "amount": 1690},
                        {"member_id": ANAS_FLAT_MEMBER_ID, "amount": 2000},
                    ],
                }
            },
            id="exact",
        ),
        pytest.param(
            "split:@ana=60%,@ben=40%",
            {
                "split": {
                    "kind": "percent",
                    "shares": [
                        {"member_id": ANAS_FLAT_MEMBER_ID, "percent": 60},
                        {"member_id": BENS_FLAT_MEMBER_ID, "percent": 40},
                    ],
                }
            },
            id="percent",
        ),
    ],
)
async def test_the_members_that_a_command_names_choose_the_group(
    options: str, fields: dict[str, object], bot: Bot, backend: FakeBackend
) -> None:
    backend.answer_directory_accounts(CASH, BANK, UNTRACKED, more_groups=[FLAT_GROUP])

    await send(f"/expense 36.90 rent {options}", bot, backend)

    assert backend.writes == [Write(request_body("Rent", 3690, **(FLAT | fields)), "tg:5550001:7")]


UNKNOWN_BEN = 'No Member is named "@ben". Type the whole name or username. The closest is Ana.'


@pytest.mark.parametrize(
    ("options", "explanations"),
    [
        pytest.param("split:@ben,me", UNKNOWN_BEN, id="split"),
        pytest.param("by:@ben", UNKNOWN_BEN, id="payer"),
        pytest.param("by:@ben split:@ben in:personal", UNKNOWN_BEN, id="named group"),
        pytest.param("split:me,@ana", '"@ana" is in the Split more than once.', id="two names"),
    ],
)
async def test_an_expense_that_names_a_wrong_member_is_not_recorded(
    options: str, explanations: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/expense 12 groceries {options}", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == f"{explanations}{USAGE}"


@pytest.mark.parametrize(
    "options",
    [
        pytest.param("by:@ben", id="the payer chooses the group"),
        pytest.param("by:@ben in:flat", id="the command names the group"),
        pytest.param("by:@ben split:@ben,me", id="the payer has a share"),
        pytest.param("by:@ben from:bank", id="an account of the sender"),
    ],
)
async def test_an_expense_that_another_member_paid_is_not_recorded(
    options: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory_accounts(CASH, BANK, UNTRACKED, more_groups=[FLAT_GROUP])

    await send(f"/expense 12 rent {options}", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        '"@ben" can\'t be the Payer, because you can only record an Expense that you paid.'
        f" Leave out by:.{USAGE}"
    )


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/expense 12 groceries from:bank",
            problem(409, "account_closed"),
            f"Bank is closed. Open it again with /account reopen bank.{USAGE}",
            id="closed",
        ),
        pytest.param(
            "/expense 12 groceries",
            problem(409, "account_closed"),
            f"Cash is closed. Open it again with /account reopen cash.{USAGE}",
            id="closed default account",
        ),
        pytest.param(
            "/expense 12 groceries from:bank",
            problem(422, "validation_failed", {"account_id": "account_is_untracked"}),
            NOT_FROM_UNTRACKED,
            id="untracked",
        ),
        pytest.param(
            "/expense 12 gro",
            problem(422, "validation_failed", {"category_id": "category_not_in_group"}),
            "Groceries is not a Category of Personal. Name another one.",
            id="category of another group",
        ),
        pytest.param(
            "/expense 12 groceries on:today",
            problem(422, "validation_failed", {"happened_at": "happened_at_in_future"}),
            f'"today" is in the future. A date without a time means 12:00.{USAGE}',
            id="in the future",
        ),
        pytest.param(
            "/expense 12 groceries note:milk",
            problem(422, "validation_failed", {"note": "note_too_long"}),
            f"A Note has at most 200 characters, and this one is longer.{USAGE}",
            id="note too long",
        ),
        pytest.param(
            "/expense 12 groceries by:me from:bank",
            problem(422, "validation_failed", {"split": "split_does_not_add_up"}),
            "The Split doesn't add up. Amounts must add up to the amount of the Expense,"
            " and percentages to 100.",
            id="split does not add up",
        ),
        pytest.param(
            "/expense 12 groceries split:me",
            problem(422, "validation_failed", {"split": "member_listed_twice"}),
            "The Split has a Member more than once.",
            id="member listed twice",
        ),
        pytest.param(
            "/expense 12 groceries split:me=100%",
            problem(422, "validation_failed", {"split": "percent_invalid"}),
            "A percentage in the Split doesn't work."
            " Type a whole number from 1 to 100, such as 60%.",
            id="percentage",
        ),
        pytest.param(
            "/expense 12 groceries",
            problem(422, "validation_failed", {"split": "member_not_in_group"}),
            "Someone in this Expense is no longer a Member of Personal. Send the command again.",
            id="former member",
        ),
    ],
)
async def test_an_expense_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_transaction(refusal)

    await send(text, bot, backend)

    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("accounts", "refusal"),
    [
        pytest.param([CASH, UNTRACKED], problem(404, "not_found"), id="another code"),
        # Without a Default Account, there is no Account to reopen.
        pytest.param([UNTRACKED], problem(409, "account_closed"), id="no account to name"),
    ],
)
async def test_an_expense_that_fails_for_another_reason_gets_the_short_error_and_a_warning(
    accounts: list[dict[str, object]],
    refusal: httpx.Response,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory_accounts(*accounts)
    backend.refuse_transaction(refusal)

    await send("/expense 12 groceries at:Lidl note:milk", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Something went wrong on our side. Please send your command again shortly."
    )
    assert logs.messages("WARNING") == ["A command failed"]
    for personal in ("Lidl", "milk", "Cash"):
        assert personal not in logs.getvalue()
