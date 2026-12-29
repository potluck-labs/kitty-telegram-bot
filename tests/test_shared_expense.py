"""Whole updates with `/expense` in the private chat, for a Group that has other Members.

Ana is in her Personal Group, in Flat 3B with Ben and Cara, and in Lisbon trip with Ben. Her
Default Account is Cash.
"""

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import (
    ANAS_MEMBER_ID,
    BANK,
    CASH,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    PERSONAL_GROUP_ID,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    category,
    expense,
    flat_group,
    flat_member_id,
    problem,
    shared_expense,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent

CATEGORIES = {"categories": [category("Rent"), category("Groceries"), category("Eating out")]}
FLAT = flat_group() | CATEGORIES
FLAT_WITH_DAD = flat_group(placeholders=["Dad"]) | CATEGORIES
LISBON = LISBON_GROUP | CATEGORIES


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram, backend: FakeBackend) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    backend.answer_directory(CASH, BANK, REVOLUT, untracked_money(0), more_groups=[FLAT, LISBON])
    backend.answer_transaction(shared_expense("Groceries", {"Ana": 1000, "Ben": 1000}))


def equal(*names: str) -> dict[str, object]:
    return {"kind": "equal", "member_ids": [flat_member_id(name) for name in names]}


def request_body(
    category_name: str,
    amount: int,
    split: dict[str, object],
    *,
    payer: str = "Ana",
    **others: object,
) -> dict[str, object]:
    """Build the request of an Expense in Flat 3B."""
    return {
        "kind": "expense",
        "amount": amount,
        "group_id": FLAT_GROUP_ID,
        "category_id": category(category_name)["id"],
        "payer_member_id": flat_member_id(payer),
        "split": split,
        "happened_at": SENT_AT,
        "origin_chat_id": "5550001",
    } | others


@pytest.mark.parametrize(
    ("text", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/expense 36.90 groceries in:flat3b",
            request_body("Groceries", 3690, equal("Ana", "Ben", "Cara")),
            shared_expense("Groceries", {"Ana": 1230, "Ben": 1230, "Cara": 1230}, paid_from=CASH),
            "Expense €36.90 for Groceries from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€12.30 each: Ana, Ben, Cara\n24 Nov 2025",
            id="every member shares",
        ),
        pytest.param(
            "/expense 20 eating-out split:@ana,@cara",
            request_body("Eating out", 2000, equal("Ana", "Cara")),
            shared_expense("Eating out", {"Ana": 1000, "Cara": 1000}, paid_from=CASH),
            "Expense €20.00 for Eating out from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€10.00 each: Ana, Cara\n24 Nov 2025",
            id="the only group with cara",
        ),
        pytest.param(
            "/expense 20 eating-out split:@ana,@ben in:lisbon",
            request_body("Eating out", 2000, equal("Ana", "Ben"), group_id=LISBON_GROUP["id"]),
            shared_expense(
                "Eating out",
                {"Ana": 1000, "Ben": 1000},
                paid_from=CASH,
                group_name="Lisbon trip",
            ),
            "Expense €20.00 for Eating out from Cash\nGroup: Lisbon trip\nPaid by Ana\n"
            "€10.00 each: Ana, Ben\n24 Nov 2025",
            id="the command names the group",
        ),
        pytest.param(
            "/expense 36.90 groceries split:@ana=20,@ben=16.90 from:bank in:flat3b",
            request_body(
                "Groceries",
                3690,
                {
                    "kind": "exact",
                    "shares": [
                        {"member_id": flat_member_id("Ana"), "amount": 2000},
                        {"member_id": flat_member_id("Ben"), "amount": 1690},
                    ],
                },
                account_id=BANK["id"],
            ),
            shared_expense("Groceries", {"Ana": 2000, "Ben": 1690}, paid_from=BANK),
            "Expense €36.90 for Groceries from Bank\nGroup: Flat 3B\nPaid by Ana\n"
            "€20.00: Ana\n€16.90: Ben\n24 Nov 2025",
            id="exact amounts, from an account",
        ),
        pytest.param(
            "/expense 50 rent split:cara=60%,ben=40%",
            request_body(
                "Rent",
                5000,
                {
                    "kind": "percent",
                    "shares": [
                        {"member_id": flat_member_id("Cara"), "percent": 60},
                        {"member_id": flat_member_id("Ben"), "percent": 40},
                    ],
                },
            ),
            shared_expense("Rent", {"Cara": 3000, "Ben": 2000}, paid_from=CASH),
            "Expense €50.00 for Rent from Cash\nGroup: Flat 3B\nPaid by Ana\n"
            "€30.00: Cara\n€20.00: Ben\n24 Nov 2025",
            id="percentages, and the payer has no share",
        ),
        pytest.param(
            "/expense 20 groceries by:@ben split:me,cara",
            request_body("Groceries", 2000, equal("Ana", "Cara"), payer="Ben"),
            shared_expense("Groceries", {"Ana": 1000, "Cara": 1000}, payer="Ben"),
            "Expense €20.00 for Groceries\nGroup: Flat 3B\nPaid by Ben\n"
            "€10.00 each: Ana, Cara\n24 Nov 2025",
            id="another payer, who is not added to the split",
        ),
    ],
)
async def test_a_shared_expense_is_recorded_and_the_receipt_shows_who_pays_what(
    text: str,
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_transaction(recorded)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == receipt


@pytest.mark.parametrize(
    ("text", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/expense 60 eating-out by:dad split:dad,@ana",
            request_body("Eating out", 6000, equal("Dad", "Ana"), payer="Dad"),
            shared_expense("Eating out", {"Dad": 3000, "Ana": 3000}, payer="Dad"),
            "Expense €60.00 for Eating out\nGroup: Flat 3B\nPaid by Dad\n"
            "€30.00 each: Dad, Ana\n24 Nov 2025",
            id="a placeholder member pays and has a share",
        ),
        pytest.param(
            "/expense 40 eating-out by:dad",
            request_body("Eating out", 4000, equal("Ana", "Ben", "Cara", "Dad"), payer="Dad"),
            shared_expense(
                "Eating out", dict.fromkeys(["Ana", "Ben", "Cara", "Dad"], 1000), payer="Dad"
            ),
            "Expense €40.00 for Eating out\nGroup: Flat 3B\nPaid by Dad\n"
            "€10.00 each: Ana, Ben, Cara, Dad\n24 Nov 2025",
            id="the payer chooses the group",
        ),
    ],
)
async def test_a_placeholder_member_can_pay_and_have_a_share(
    text: str,
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, untracked_money(0), more_groups=[FLAT_WITH_DAD, LISBON])
    backend.answer_transaction(recorded)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == receipt


async def test_an_expense_that_names_no_other_member_goes_to_the_personal_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(expense("Eating out", CASH, amount=450))

    await send("/expense 4.50 eating-out", bot, backend)

    [write] = backend.writes
    assert write.body is not None
    assert write.body["group_id"] == PERSONAL_GROUP_ID
    assert write.body["split"] == {"kind": "equal", "member_ids": [ANAS_MEMBER_ID]}
    [reply] = sent(telegram)
    assert reply.text == "Expense €4.50 for Eating out from Cash\n24 Nov 2025"


USAGE = (
    "\n\nUsage: /expense <amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]\n"
    "Example: /expense 36.90 eating-out at:Pizza Hut on:20.11 18:30"
)
NOT_THE_PAYER = "from: works only when you are the Payer. Only the Payer can pick the Account."


@pytest.mark.parametrize(
    ("text", "calls", "explanation"),
    [
        pytest.param(
            "/expense 20 eating-out split:@ana,@ben",
            ["getDirectory"],
            '"@ana, @ben" fits more than one Group: Flat 3B and Lisbon trip.'
            " Name one with in:, such as in:flat-3b.",
            id="two groups have both",
        ),
        pytest.param(
            "/expense 20 eating-out by:@cara split:@dan",
            ["getDirectory"],
            'No Member is named "@dan". Type the whole name or username.'
            " The closest are Ana, Ben, and Cara.",
            id="no group has the member",
        ),
        pytest.param(
            "/expense 36.90 groceries by:@ben from:bank in:flat3b",
            ["getDirectory"],
            NOT_THE_PAYER,
            id="an account and another payer",
        ),
        pytest.param(
            "/expense 36.90 groceries by:@cara from:revolut",
            ["getDirectory"],
            NOT_THE_PAYER,
            id="a closed account and another payer",
        ),
        pytest.param(
            "/expense 20 lunch by:@cara from:bank",
            ["getDirectory"],
            'No Category is named "lunch". The closest are Rent, Groceries, and Eating out.\n'
            f"{NOT_THE_PAYER}",
            id="another problem too",
        ),
        pytest.param(
            "/expense 36.90 groceries split:@ana=20,@ben=50% in:flat3b",
            [],
            "A Split can't mix amounts and percentages."
            " Give every Member an amount, or give every Member a percentage.",
            id="amounts and percentages",
        ),
    ],
)
async def test_a_shared_expense_with_a_problem_is_not_recorded(
    text: str,
    calls: list[str],
    explanation: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    await send(text, bot, backend)

    assert backend.calls == calls
    [reply] = sent(telegram)
    assert reply.text == f"{explanation}{USAGE}"


async def test_a_shared_expense_that_the_backend_may_have_recorded_says_to_check_first(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """No Account of Ana changes here, so only /balance can show her if it was recorded."""
    backend.break_transaction(httpx.Response(502, text="<html>"))

    await send("/expense 36.90 groceries by:@ben in:flat3b", bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    [reply] = sent(telegram)
    assert reply.text == (
        "I couldn't confirm that this was recorded."
        " Check /balance or /account before you send it again."
    )


async def test_a_backend_that_finds_no_side_of_the_sender_gets_the_same_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    refusal = problem(422, "validation_failed", {"account_id": "sender_has_no_side"})
    backend.refuse_transaction(refusal)

    await send("/expense 36.90 groceries from:bank in:flat3b", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == f"{NOT_THE_PAYER}{USAGE}"
    assert logs.getvalue() == ""
