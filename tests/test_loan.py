"""Whole updates with `/loan`, in a group chat and in the private chat.

Ana shares Flat 3B with Ben and Cara, and Lisbon trip with Ben. The Default Account of the sender
is Cash.
"""

import httpx
import pytest
from aiogram import Bot

from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    chat_link,
    flat_group,
    flat_member_id,
    loan,
    problem,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import (
    ANA,
    BEN,
    TELEGRAM_GROUP,
    send,
    sent,
    sent_to_group,
    sent_to_group_and_sender,
)

pytestmark = pytest.mark.usefixtures("started_bot", "groups")

UNTRACKED = untracked_money(0)
PEOPLE = {"Ana": ANA, "Ben": BEN}
EVERYONE = frozenset({5550001, 5550002})
GROUP_KEY = "tg:-1001234567890:7"


@pytest.fixture
def groups(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B. The sender is Ana."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(
        CASH, BANK, REVOLUT, UNTRACKED, more_groups=[flat_group(), LISBON_GROUP]
    )


def request_body(lender: str, borrower: str, **others: object) -> dict[str, object]:
    """Build the request of a Loan of €50 in Flat 3B that someone sent in its chat."""
    return {
        "kind": "loan",
        "amount": 5000,
        "group_id": FLAT_GROUP_ID,
        "lender_member_id": flat_member_id(lender),
        "borrower_member_id": flat_member_id(borrower),
        "happened_at": SENT_AT,
        "origin_chat_id": "-1001234567890",
    } | others


@pytest.mark.parametrize(
    ("sender", "text", "body", "account", "private_line"),
    [
        pytest.param(
            "Ana",
            "/loan 50 @ben",
            request_body("Ana", "Ben"),
            CASH,
            "Paid from your Cash (default)",
            id="the sender lends",
        ),
        pytest.param(
            "Ana",
            "/loan 50 @ben from:bank",
            request_body("Ana", "Ben", account_id=BANK["id"]),
            BANK,
            "Paid from your Bank",
            id="the sender lends from an account",
        ),
        pytest.param(
            "Ben",
            "/loan 50 me by:@ana",
            request_body("Ana", "Ben"),
            CASH,
            "Received into your Cash (default)",
            id="the sender borrows",
        ),
        pytest.param(
            "Ben",
            "/loan 50 me by:@ana into:bank",
            request_body("Ana", "Ben", account_id=BANK["id"]),
            BANK,
            "Received into your Bank",
            id="the sender borrows into an account",
        ),
    ],
)
async def test_a_loan_in_a_group_chat_shows_the_account_only_to_the_sender(
    sender: str,
    text: str,
    body: dict[str, object],
    account: dict[str, object],
    private_line: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[flat_group(me=sender)])
    backend.answer_transaction(loan("Ana", "Ben", recorded_by=sender, own_account=account))

    await send(text, bot, backend, TELEGRAM_GROUP, sender=PEOPLE[sender], allowed_users=EVERYONE)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, GROUP_KEY)]
    receipt, private = sent_to_group_and_sender(telegram, PEOPLE[sender])
    assert receipt.text == "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025"
    assert private.text == private_line
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "group", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/loan 50 @cara",
            flat_group(),
            request_body("Ana", "Cara"),
            loan("Ana", "Cara", own_account=CASH),
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Cara\nYour Account: Cash\n24 Nov 2025",
            id="the only group with cara",
        ),
        pytest.param(
            "/loan 50 @ben in:lisbon",
            flat_group(),
            request_body("Ana", "Ben", group_id=LISBON_GROUP["id"]),
            loan("Ana", "Ben", own_account=CASH, group_name="Lisbon trip"),
            "Loan €50.00\nGroup: Lisbon trip\nLent by Ana to Ben\nYour Account: Cash\n24 Nov 2025",
            id="the command names the group",
        ),
        pytest.param(
            "/loan 50 me by:@cara into:bank on:23.11 note:for the deposit",
            flat_group(),
            request_body(
                "Cara",
                "Ana",
                account_id=BANK["id"],
                note="for the deposit",
                happened_at="2025-11-23T11:00:00Z",
            ),
            loan("Cara", "Ana", recorded_by="Ana", own_account=BANK, note="for the deposit")
            | {"happened_at": "2025-11-23T11:00:00Z", "happened_on": "2025-11-23"},
            "Loan €50.00\nGroup: Flat 3B\nLent by Cara to Ana\nYour Account: Bank\n23 Nov 2025\n"
            "Note: for the deposit",
            id="the lender chooses the group, with every option",
        ),
        pytest.param(
            "/loan 50 dad from:bank",
            flat_group(placeholders=["Dad"]),
            request_body("Ana", "Dad", account_id=BANK["id"]),
            loan("Ana", "Dad", own_account=BANK),
            "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Dad\nYour Account: Bank\n24 Nov 2025",
            id="a placeholder member borrows",
        ),
        pytest.param(
            "/loan 50 me by:dad",
            flat_group(placeholders=["Dad"]),
            request_body("Dad", "Ana"),
            loan("Dad", "Ana", recorded_by="Ana", own_account=CASH),
            "Loan €50.00\nGroup: Flat 3B\nLent by Dad to Ana\nYour Account: Cash\n24 Nov 2025",
            id="a placeholder member lends",
        ),
        pytest.param(
            "/loan 50 @ana_berlin by:@cara",
            flat_group(),
            request_body("Cara", "Ana"),
            loan("Cara", "Ana", recorded_by="Ana", own_account=CASH),
            "Loan €50.00\nGroup: Flat 3B\nLent by Cara to Ana\nYour Account: Cash\n24 Nov 2025",
            id="the sender by username",
        ),
    ],
)
async def test_a_loan_in_the_private_chat_shows_the_group_and_the_own_account(
    text: str,
    group: dict[str, object],
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[group, LISBON_GROUP])
    backend.answer_transaction(recorded)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    assert backend.writes == [Write(body | {"origin_chat_id": "5550001"}, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == receipt


# Telegram names someone without a username like this, and the name has a space.
@pytest.mark.parametrize(
    ("text", "lender", "borrower"),
    [
        pytest.param("/loan 50 Eva Novak from:bank", "Ana", "Eva Novak", id="the borrower"),
        pytest.param("/loan 50 me by:Eva Novak into:bank", "Eva Novak", "Ana", id="the lender"),
    ],
)
async def test_a_tap_to_mention_of_a_two_word_name_is_one_member(
    text: str, lender: str, borrower: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    group = flat_group(placeholders=["Eva Novak"])
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[group])
    backend.answer_transaction(loan(lender, borrower, recorded_by="Ana", own_account=BANK))

    await send(text, bot, backend, TELEGRAM_GROUP, mentions=["Eva Novak"])

    assert backend.writes == [
        Write(request_body(lender, borrower, account_id=BANK["id"]), GROUP_KEY)
    ]
    receipt, _ = sent_to_group_and_sender(telegram)
    assert receipt.text == f"Loan €50.00\nLent by {lender} to {borrower}\n24 Nov 2025"


@pytest.mark.parametrize(
    ("sender", "text", "private_line"),
    [
        ("Ana", "/loan 50 @ben", "Paid from Untracked money. Add your Accounts with /account new."),
        (
            "Ben",
            "/loan 50 me by:@ana",
            "Received into Untracked money. Add your Accounts with /account new.",
        ),
    ],
)
async def test_a_sender_without_accounts_reads_that_untracked_money_was_used(
    sender: str,
    text: str,
    private_line: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(UNTRACKED, more_groups=[flat_group(me=sender)])
    backend.answer_transaction(loan("Ana", "Ben", recorded_by=sender))

    await send(text, bot, backend, TELEGRAM_GROUP, sender=PEOPLE[sender], allowed_users=EVERYONE)

    receipt, private = sent_to_group_and_sender(telegram, PEOPLE[sender])
    assert receipt.text == "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025"
    assert private.text == private_line


USAGE = (
    "\n\nUsage: /loan@kitty_test_bot <amount> <borrower>"
    " [by:] [from:] [into:] [in:] [on:] [note:]\n"
    "Example: /loan@kitty_test_bot 50 @ben note:for the deposit"
)
PRIVATE_USAGE = USAGE.replace("@kitty_test_bot", "")
SAME_MEMBER = "The same Member is on both sides. Without by:, the money comes from you."
NOT_A_SIDE = "You are on neither side. Only one of the two Members can record this."
NOT_THE_GIVER = "from: works only when the money comes from you. If you received it, use into:."
NOT_THE_RECEIVER = "into: works only when you received the money. If it comes from you, use from:."
SEE_ACCOUNTS = "Send /account in our private chat to see your Accounts."


# Every command is from Ana, and everyone in the chat reads the reply.
@pytest.mark.parametrize(
    ("text", "explanation"),
    [
        pytest.param("/loan 50 me", SAME_MEMBER, id="the sender on both sides"),
        pytest.param("/loan 50 @ana_berlin", SAME_MEMBER, id="the sender by username"),
        pytest.param("/loan 50 @ben by:ben", SAME_MEMBER, id="another member on both sides"),
        pytest.param(
            "/loan 50 me from:visa into:bank", SAME_MEMBER, id="both sides, and an unknown account"
        ),
        pytest.param("/loan 50 @ben by:@cara", NOT_A_SIDE, id="two other members"),
        pytest.param(
            "/loan 50 @ben by:@cara from:visa into:bank",
            NOT_A_SIDE,
            id="two other members, and accounts",
        ),
        pytest.param("/loan 50 @ben into:bank", NOT_THE_RECEIVER, id="a lender uses into"),
        pytest.param("/loan 50 me by:@ben from:bank", NOT_THE_GIVER, id="a borrower uses from"),
        pytest.param(
            "/loan 50 @ben into:visa",
            NOT_THE_RECEIVER,
            id="another name of the account would not help",
        ),
        pytest.param(
            "/loan 50 @ben from:visa into:cash",
            f'No Account is named "visa". {SEE_ACCOUNTS}\n{NOT_THE_RECEIVER}',
            id="both options",
        ),
        pytest.param(
            "/loan 50 me by:@ben into:rev",
            f'The Account "rev" is closed. {SEE_ACCOUNTS}',
            id="a closed account of a borrower",
        ),
        pytest.param(
            "/loan 50 @ben from:untracked",
            f"Untracked money can't be picked. {SEE_ACCOUNTS}",
            id="untracked money",
        ),
        pytest.param(
            "/loan 50 jo",
            'No Member is named "jo". Type the whole name or username.'
            " The closest are Jonas, Ana, Ben, and Cara.",
            id="a prefix of a member",
        ),
        pytest.param(
            "/loan 50 @ben by:jo on:tomorrow",
            'No Member is named "jo". Type the whole name or username.'
            " The closest are Jonas, Ana, Ben, and Cara.\n"
            '"tomorrow" doesn\'t work as a date.'
            " Type it like 20.11 or 20.11 18:30, or type yesterday.",
            id="more than one problem",
        ),
        pytest.param(
            "/loan 50 @ben in:lisbon",
            '"lisbon" is not the Group of this chat. Here you can manage only Flat 3B.'
            " For another Group, send the command in our private chat.",
            id="another group",
        ),
    ],
)
async def test_a_loan_with_a_problem_in_a_group_chat_is_not_recorded(
    text: str,
    explanation: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    flat = flat_group(placeholders=["Jonas"])
    backend.answer_directory(CASH, BANK, REVOLUT, UNTRACKED, more_groups=[flat, LISBON_GROUP])

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == f"{explanation}{USAGE}"
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "calls", "explanation"),
    [
        pytest.param(
            "/loan 50 @ben",
            ["getDirectory"],
            '"@ben" fits more than one Group: Flat 3B and Lisbon trip.'
            " Name one with in:, such as in:flat-3b.",
            id="two groups with ben",
        ),
        pytest.param(
            "/loan 50 @ben into:bank in:flat3b",
            ["getDirectory"],
            NOT_THE_RECEIVER,
            id="a lender uses into",
        ),
        # Only the Personal Group is left, where Ana is alone.
        pytest.param("/loan 50 me", ["getDirectory"], SAME_MEMBER, id="no other member"),
        pytest.param("/loan 50 @ben by:@cara", ["getDirectory"], NOT_A_SIDE, id="two others"),
        pytest.param(
            "/loan 50 @ben from:visa",
            ["getDirectory"],
            '"@ben" fits more than one Group: Flat 3B and Lisbon trip.'
            " Name one with in:, such as in:flat-3b.\n"
            'No Account is named "visa". The closest are Cash, Bank, and Revolut.',
            id="no group and no account",
        ),
        pytest.param(
            "/loan @ben 50",
            [],
            '"@ben" is not an amount. Type it like 36.90.',
            id="the wrong order",
        ),
    ],
)
async def test_a_loan_with_a_problem_in_the_private_chat_is_not_recorded(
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
    assert reply.text == f"{explanation}{PRIVATE_USAGE}"


# The bot finds the first two itself, so the backend refuses one only if the two disagree.
@pytest.mark.parametrize(
    ("text", "refusal", "explanation"),
    [
        pytest.param(
            "/loan 50 @ben",
            problem(422, "validation_failed", {"borrower_member_id": "same_member"}),
            f"{SAME_MEMBER}{USAGE}",
            id="same member",
        ),
        pytest.param(
            "/loan 50 @ben", problem(403, "not_permitted"), f"{NOT_A_SIDE}{USAGE}", id="no side"
        ),
        pytest.param(
            "/loan 50 @ben",
            problem(422, "validation_failed", {"borrower_member_id": "member_not_in_group"}),
            "Someone in this command is no longer a Member of Flat 3B. Send the command again.",
            id="someone left",
        ),
        pytest.param(
            "/loan 50 @ben",
            problem(409, "account_closed"),
            f"Your Default Account is closed. {SEE_ACCOUNTS}{USAGE}",
            id="closed default account",
        ),
        pytest.param(
            "/loan 50 @ben from:ban",
            problem(409, "account_closed"),
            f'The Account "ban" is closed. {SEE_ACCOUNTS}{USAGE}',
            id="closed account of a lender",
        ),
        pytest.param(
            "/loan 50 me by:@ben into:ban",
            problem(409, "account_closed"),
            f'The Account "ban" is closed. {SEE_ACCOUNTS}{USAGE}',
            id="closed account of a borrower",
        ),
        pytest.param(
            "/loan 50 me by:@ben into:ban",
            problem(422, "validation_failed", {"account_id": "account_is_untracked"}),
            f"Untracked money can't be picked. {SEE_ACCOUNTS}{USAGE}",
            id="untracked money",
        ),
    ],
)
async def test_a_loan_that_the_backend_refuses_gets_its_own_reply(
    text: str,
    refusal: httpx.Response,
    explanation: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_transaction(refusal)

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert sent_to_group(telegram).text == explanation
    assert logs.getvalue() == ""
