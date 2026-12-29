"""Whole updates that edit a Loan, a Settlement, a Transfer, and an Income.

`test_edit_button.py` does the same for an Expense, and has the parts that no kind changes. Ana,
Ben, and Cara are Members of Flat 3B. A Transfer and an Income are Ana's own.
"""

from typing import Any, NamedTuple

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import EditMessageText, SendMessage

from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    REVOLUT,
    FakeBackend,
    account,
    flat_member_id,
    income,
    loan,
    problem,
    read_transaction,
    settlement,
    transfer,
)
from tests.harness.edits import (
    CANT_EDIT_HERE,
    CHANGED_SINCE,
    FROM_BEN,
    GROUP_KEY,
    PRIVATE_KEY,
    REPLY_AGAIN,
    UNTRACKED,
    answer_directory,
    answer_of,
    as_message,
    asked,
    changed_receipt,
    edit_write,
    entity_texts,
    flat,
    reply_to,
    tap_edit,
)
from tests.harness.logs import LogOutput
from tests.harness.receipts import SHORT_ID, link_flat_chat, popup, receipt_buttons
from tests.harness.telegram import FakeTelegram, buttons
from tests.harness.updates import ANA, CARA, PRIVATE, TELEGRAM_GROUP

pytestmark = pytest.mark.usefixtures("started_bot", "flat_chat")

BENS_CHAT = {"id": 5550002, "type": "private", "first_name": "Ben"}


@pytest.fixture
def flat_chat(backend: FakeBackend, telegram: FakeTelegram) -> None:
    """Link the chat to Flat 3B, where Ana is a Member. Her Default Account is Cash."""
    link_flat_chat(backend, telegram)
    answer_directory(backend)


class Case(NamedTuple):
    """A Transaction, the command that the bot writes, and an edit that changes only the amount."""

    chat: dict[str, Any]
    sender: dict[str, Any]
    item: dict[str, object]
    receipt: str
    command: str
    reference: str
    edit: str
    body: dict[str, object]
    edited_receipt: str

    @property
    def edited(self) -> dict[str, object]:
        """The Transaction after the edit."""
        return self.item | {"amount": self.body["amount"], "revision": 2}

    @property
    def key(self) -> str:
        return PRIVATE_KEY if self.chat == PRIVATE else GROUP_KEY

    @property
    def actor(self) -> str:
        return str(self.sender["id"])


IN_FLAT = {"group_id": FLAT_GROUP_ID, "origin_chat_id": "-1001234567890"}
LOAN = Case(
    TELEGRAM_GROUP,
    FROM_BEN,
    loan("Ana", "Ben"),
    "Loan €50.00\nLent by Ana to Ben\n24 Nov 2025",
    "/loan 50 @ben by:@ana in:flat3b",
    f"Reference: {SHORT_ID}:1:3:-1001234567890:7",
    "/loan 60 @ben by:@ana in:flat3b",
    IN_FLAT
    | {
        "kind": "loan",
        "amount": 6000,
        "lender_member_id": flat_member_id("Ana"),
        "borrower_member_id": flat_member_id("Ben"),
    },
    "Loan €60.00\nLent by Ana to Ben\n24 Nov 2025",
)
SETTLEMENT = Case(
    TELEGRAM_GROUP,
    FROM_BEN,
    settlement("Ben", "Ana", amount=2340),
    "Settlement €23.40\nPaid by Ben to Ana\nAgainst the Shared balance\n24 Nov 2025",
    "/settle 23.40 @ana shared by:@ben in:flat3b",
    f"Reference: {SHORT_ID}:1:3:-1001234567890:7",
    "/settle 24.30 @ana shared by:@ben in:flat3b",
    IN_FLAT
    | {
        "kind": "settlement",
        "amount": 2430,
        "payer_member_id": flat_member_id("Ben"),
        "payee_member_id": flat_member_id("Ana"),
        "balance": "shared",
    },
    "Settlement €24.30\nPaid by Ben to Ana\nAgainst the Shared balance\n24 Nov 2025",
)
TRANSFER = Case(
    PRIVATE,
    ANA,
    transfer(BANK, CASH, amount=20000),
    "Transfer €200.00 from Bank to Cash\n24 Nov 2025",
    "/transfer 200 bank cash",
    f"Reference: {SHORT_ID}:1:1:5550001:7",
    "/transfer 220 bank cash",
    {
        "kind": "transfer",
        "amount": 22000,
        "from_account_id": BANK["id"],
        "to_account_id": CASH["id"],
    },
    "Transfer €220.00 from Bank to Cash\n24 Nov 2025",
)
INCOME = Case(
    PRIVATE,
    ANA,
    income(BANK, amount=240000),
    "Income €2,400.00 into Bank\n24 Nov 2025",
    "/income 2400",
    f"Reference: {SHORT_ID}:1:1:5550001:7",
    "/income 2450",
    # Without an Account, she keeps Bank. Her Default Account is Cash.
    {"kind": "income", "amount": 245000},
    "Income €2,450.00 into Bank\n24 Nov 2025",
)
EVERY_KIND = pytest.mark.parametrize(
    "case",
    [
        pytest.param(LOAN, id="Loan"),
        pytest.param(SETTLEMENT, id="Settlement"),
        pytest.param(TRANSFER, id="Transfer"),
        pytest.param(INCOME, id="Income"),
    ],
)


async def get_question(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> dict[str, Any]:
    """Tap Edit, and forget what the bot did. This gives the message to reply to."""
    await tap_edit(bot, backend, case.chat, case.sender)
    question = asked(telegram, case.chat)
    telegram.calls.clear()
    backend.calls.clear()
    return as_message(question, case.chat)


@EVERY_KIND
async def test_each_kind_is_edited_with_its_own_command(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(case.item))
    backend.answer_edit(case.edited)
    if case.sender == FROM_BEN:
        answer_directory(backend, me="Ben")

    await tap_edit(bot, backend, case.chat, case.sender)

    assert backend.calls == ["getTransaction", "getDirectory"]
    question = asked(telegram, case.chat)
    assert ("code", case.command) in entity_texts(question)
    assert question.text.endswith(f"\n\n{case.command}\n\n{case.reference}")
    telegram.calls.clear()
    backend.calls.clear()

    to = as_message(question, case.chat)
    await reply_to(to, case.edit, bot, backend, case.chat, case.sender)

    assert backend.calls == ["getTransaction", "getDirectory", "replaceTransaction"]
    # Without a date and an Account in the request, both stay.
    assert backend.writes == [edit_write(case.body, case.key, case.actor)]
    assert changed_receipt(telegram, case.chat) == case.edited_receipt
    assert logs.getvalue() == ""


# --- The two sides of a Loan or a Settlement ---


async def test_ben_moves_the_money_of_a_loan_into_his_bank(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """Ana sent `/loan 50 @ben`. His side was his Untracked money until now."""
    backend.answer_read(read_transaction(loan("Ana", "Ben", own_account=UNTRACKED)))
    backend.answer_edit(loan("Ana", "Ben", own_account=BANK) | {"revision": 2})
    answer_directory(backend, me="Ben")
    await tap_edit(bot, backend, BENS_CHAT, FROM_BEN)
    question = asked(telegram, BENS_CHAT)
    telegram.calls.clear()

    command = "/loan 50 @ben by:@ana in:flat3b into:bank"
    to = as_message(question, BENS_CHAT)
    await reply_to(to, command, bot, backend, BENS_CHAT, FROM_BEN)

    body = LOAN.body | {
        "amount": 5000,
        "account_id": BANK["id"],
        "origin_chat_id": "5550002",
    }
    assert backend.writes == [edit_write(body, "tg:5550002:12")]
    assert changed_receipt(telegram, BENS_CHAT) == (
        "Loan €50.00\nGroup: Flat 3B\nLent by Ana to Ben\nYour Account: Bank\n24 Nov 2025"
    )


async def test_a_new_account_shows_only_in_the_private_line_after_an_edit_in_a_group_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(loan("Ana", "Ben", own_account=UNTRACKED)))
    backend.answer_edit(loan("Ana", "Ben", own_account=BANK) | {"revision": 2})
    answer_directory(backend, me="Ben")
    to = await get_question(LOAN, bot, telegram, backend)

    await reply_to(to, f"{LOAN.command} into:bank", bot, backend)

    change, private_line = telegram.calls
    assert isinstance(change, EditMessageText)
    assert change.text == LOAN.receipt
    assert isinstance(private_line, SendMessage)
    assert (private_line.chat_id, private_line.text) == (5550002, "Received into your Bank")


LOAN_USAGE = (
    "\n\nUsage: /loan@kitty_test_bot <amount> <borrower> [by:] [from:] [into:] [in:] [on:] [note:]"
    "\nExample: /loan@kitty_test_bot 50 @ben note:for the deposit"
)
SETTLE_USAGE = (
    "\n\nUsage: /settle@kitty_test_bot <amount> <payee> [shared|loan]"
    " [by:] [from:] [into:] [in:] [on:] [note:]"
    "\nExample: /settle@kitty_test_bot 23.40 @ana"
)
ON_NO_SIDE = "You are on neither side. Only one of the two Members can record this."


@pytest.mark.parametrize(
    ("case", "sender", "text", "problem_text"),
    [
        pytest.param(
            LOAN,
            ANA,
            "/settle 50 @ben",
            '"/settle" can\'t edit this Transaction. Reply with /loan@kitty_test_bot instead.'
            f" To record something new, send the command without replying.{LOAN_USAGE}",
            id="another kind",
        ),
        pytest.param(
            LOAN,
            ANA,
            "/loan 50 @cara by:@ben in:flat3b",
            f"{ON_NO_SIDE}{LOAN_USAGE}",
            id="Ana takes herself off a Loan",
        ),
        pytest.param(
            SETTLEMENT,
            ANA,
            "/settle 23.40 @cara shared by:@ben in:flat3b",
            f"{ON_NO_SIDE}{SETTLE_USAGE}",
            id="Ana takes herself off a Settlement",
        ),
        pytest.param(
            LOAN,
            ANA,
            "/loan 50 @ben by:@ben",
            f"The same Member is on both sides. Without by:, the money comes from you.{LOAN_USAGE}",
            id="one Member on both sides",
        ),
        pytest.param(
            LOAN,
            ANA,
            f"{LOAN.command} into:bank",
            "into: works only when you received the money. If it comes from you, use from:."
            f"{LOAN_USAGE}",
            id="into: names the side of Ben",
        ),
        pytest.param(
            SETTLEMENT,
            ANA,
            f"{SETTLEMENT.command} from:bank",
            "from: works only when the money comes from you. If you received it, use into:."
            f"{SETTLE_USAGE}",
            id="from: names the side of Ben",
        ),
        pytest.param(
            LOAN,
            ANA,
            "/loan 50 @ben by:@ana in:lisbon",
            '"lisbon" is not the Group of this Transaction. An edit keeps it in Flat 3B.'
            f"{LOAN_USAGE}",
            id="another Group",
        ),
        pytest.param(
            LOAN,
            ANA,
            f"{LOAN.command} from:revolut",
            'The Account "revolut" is closed.'
            f" Send /account in our private chat to see your Accounts.{LOAN_USAGE}",
            id="a Closed Account",
        ),
    ],
)
async def test_a_problem_with_an_edit_between_two_members_changes_nothing(
    case: Case,
    sender: dict[str, Any],
    text: str,
    problem_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(case.item))
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, text, bot, backend, sender=sender)

    assert answer_of(telegram).text == problem_text + REPLY_AGAIN
    assert backend.writes == []


@pytest.mark.parametrize(
    ("text", "changes"),
    [
        pytest.param("/loan 60 @ben", {}, id="no by: means the sender"),
        pytest.param(f"{LOAN.edit} from:bank", {"account_id": BANK["id"]}, id="from:"),
        pytest.param(f"{LOAN.edit} on:20.11", {"happened_at": "2025-11-20T11:00:00Z"}, id="on:"),
        pytest.param(f"{LOAN.edit} note:for rent", {"note": "for rent"}, id="note:"),
        pytest.param(
            "/loan 60 @ana by:@ben into:bank",
            {
                "lender_member_id": flat_member_id("Ben"),
                "borrower_member_id": flat_member_id("Ana"),
                "account_id": BANK["id"],
            },
            id="the other way around",
        ),
        pytest.param(
            "/loan 60 @cara by:@ana",
            {"borrower_member_id": flat_member_id("Cara")},
            id="another borrower",
        ),
    ],
)
async def test_ana_changes_other_parts_of_her_loan(
    text: str,
    changes: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(LOAN.item))
    backend.answer_edit(LOAN.edited)
    to = await get_question(LOAN, bot, telegram, backend)

    await reply_to(to, text, bot, backend, sender=ANA)

    assert backend.writes == [edit_write(LOAN.body | changes, actor="5550001")]
    changed_receipt(telegram)


@pytest.mark.parametrize(
    ("word", "balance"),
    [
        pytest.param("", "loan", id="no balance"),
        pytest.param(" loan", "loan", id="the same balance"),
        pytest.param(" shared", "shared", id="the other balance"),
    ],
)
async def test_a_settlement_keeps_its_balance_until_the_reply_names_the_other_one(
    word: str, balance: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    item = settlement("Ben", "Ana", amount=2340, balance="loan")
    backend.answer_read(read_transaction(item))
    backend.answer_edit(item | {"amount": 2430, "revision": 2})
    to = await get_question(SETTLEMENT._replace(item=item), bot, telegram, backend)

    await reply_to(to, f"/settle 24.30 @ana{word} by:@ben", bot, backend)

    # The open balances count this Settlement already, so the bot doesn't read them.
    assert backend.calls == ["getTransaction", "getDirectory", "replaceTransaction"]
    assert backend.writes == [edit_write(SETTLEMENT.body | {"balance": balance})]


# --- What the written-out command says, and what it reads back as ---

TRICKY = ["Novak, Eva", "Dr: Who", "a=b"]
CREDIT_CARD = account("Credit card", 0)
ODD_ACCOUNT = account("N26: Main = Ana, Ben", 0)
BANK_SAVINGS = account("Bank savings", 0)


def named_like_dad() -> dict[str, object]:
    """Build a Group where the Username of Ben is the name of a Placeholder Member."""
    group = flat(placeholders=["Dad"])
    members: Any = group["members"]
    return group | {
        "members": [
            each | ({"username": "dad"} if each["name"] == "Ben" else {}) for each in members
        ]
    }


ROUND_TRIPS = [
    pytest.param(loan("Ana", "Ben"), flat(), "/loan 50 @ben by:@ana in:flat3b", id="Loan"),
    pytest.param(
        loan("Ana", "Uncle Tom", amount=1234, note="by: the way in:side"),
        flat(placeholders=["Uncle Tom"]),
        "/loan 12.34 uncle-tom by:@ana in:flat3b note:by: the way in:side",
        id="Loan to a Placeholder Member, with a Note",
    ),
    pytest.param(
        loan("Dr: Who", "Ana"),
        flat(placeholders=TRICKY),
        "/loan 50 @ana by:dr-who in:flat3b",
        id="Loan of a Placeholder Member",
    ),
    pytest.param(
        loan("Dad", "Ana"),
        named_like_dad(),
        "/loan 50 @ana by:dad- in:flat3b",
        id="Loan of someone whose name is the Username of another Member",
    ),
    pytest.param(
        settlement("Ana", "Ben", amount=2340),
        flat(),
        "/settle 23.40 @ben shared by:@ana in:flat3b",
        id="Settlement of the Shared balance",
    ),
    pytest.param(
        settlement("Ana", "Ben", amount=2340, balance="loan", note="thanks!"),
        flat(),
        "/settle 23.40 @ben loan by:@ana in:flat3b note:thanks!",
        id="Settlement of the Loan balance, with a Note",
    ),
    pytest.param(
        settlement("Novak, Eva", "Ana", balance="loan"),
        flat(placeholders=TRICKY),
        "/settle 50 @ana loan by:novak-eva in:flat3b",
        id="Settlement of a Placeholder Member",
    ),
    pytest.param(
        settlement("Ana", "Loan"),
        flat(placeholders=["Loan"]),
        "/settle 50 loan shared by:@ana in:flat3b",
        id="Settlement with someone named like a balance",
    ),
    pytest.param(
        transfer(CREDIT_CARD, BANK_SAVINGS, amount=20000),
        flat(),
        "/transfer 200 credit-card bank-savings",
        id="Transfer between Accounts with a space",
    ),
    pytest.param(
        transfer(ODD_ACCOUNT, BANK, amount=20050, note="in: time"),
        flat(),
        "/transfer 200.50 n26-main-ana-ben bank note:in: time",
        id="Transfer from an Account with signs in its name, with a Note",
    ),
    pytest.param(income(BANK, amount=240000), flat(), "/income 2400", id="Income"),
    pytest.param(
        income(CREDIT_CARD, amount=1, note="cash"),
        flat(),
        "/income 0.01 note:cash",
        id="Income with a Note that is the name of an Account",
    ),
]


def request_that_records(item: dict[str, Any]) -> dict[str, object]:
    """Build the request for the same Transaction, without a date and the Account of the sender."""
    body = {"kind": item["kind"], "amount": item["amount"]}
    if item["note"]:
        body["note"] = item["note"]
    if "group" in item:
        body |= {"group_id": item["group"]["id"], "origin_chat_id": "5550001"}
    for side in ("lender", "borrower", "payer", "payee"):
        if side in item:
            body[f"{side}_member_id"] = item[side]["id"]
    for side in ("from_account", "to_account"):
        if side in item:
            body[f"{side}_id"] = item[side]["id"]
    if "balance" in item:
        body["balance"] = item["balance"]
    return body


@pytest.mark.parametrize(("item", "group", "command"), ROUND_TRIPS)
async def test_the_written_command_reads_back_as_the_same_transaction(
    item: dict[str, object],
    group: dict[str, object],
    command: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    listed = (CASH, BANK, BANK_SAVINGS, CREDIT_CARD, ODD_ACCOUNT, REVOLUT, UNTRACKED)
    backend.answer_directory(*listed, more_groups=[group])
    backend.answer_read(read_transaction(item))
    backend.answer_edit(item | {"revision": 2})
    await tap_edit(bot, backend, PRIVATE, ANA)
    question = asked(telegram, PRIVATE)
    assert ("code", command) in entity_texts(question)

    await reply_to(as_message(question, PRIVATE), command, bot, backend, PRIVATE, ANA)

    assert backend.writes == [edit_write(request_that_records(item), PRIVATE_KEY, "5550001")]


@pytest.mark.parametrize(
    "item",
    [
        pytest.param(loan("Ana", "Dad"), id="Loan to Dad, who left"),
        pytest.param(settlement("Dad", "Ana"), id="Settlement of Dad, who left"),
        *(
            pytest.param(case.item | {"note": "two\nlines"}, id=f"{case.item['kind']} with lines")
            for case in (LOAN, SETTLEMENT, TRANSFER, INCOME)
        ),
        pytest.param(transfer(account("Old one", 0), CASH), id="Transfer from an unknown Account"),
        pytest.param(transfer(UNTRACKED, CASH), id="Transfer from Untracked money"),
    ],
)
async def test_what_a_command_cannot_hold_cannot_be_edited_here(
    item: dict[str, object], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(item))

    await tap_edit(bot, backend, PRIVATE, ANA)

    assert popup(telegram) == CANT_EDIT_HERE


# --- Closed Accounts, and the Accounts of an Income and a Transfer ---


async def test_an_income_keeps_its_closed_account(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    case = INCOME._replace(item=income(REVOLUT, amount=240000))
    # Ana has no Default Account either, and an edit doesn't need one.
    backend.answer_directory(REVOLUT, UNTRACKED)
    backend.answer_read(read_transaction(case.item))
    backend.answer_edit(case.edited)
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, case.edit, bot, backend, PRIVATE, ANA)

    assert backend.writes == [edit_write(case.body, PRIVATE_KEY, "5550001")]
    assert changed_receipt(telegram, PRIVATE) == (
        "Income €2,450.00 into Revolut (closed)\n24 Nov 2025"
    )


async def test_an_income_moves_to_the_account_that_the_reply_names(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(INCOME.item))
    backend.answer_edit(income(CASH, amount=245000) | {"revision": 2})
    to = await get_question(INCOME, bot, telegram, backend)

    await reply_to(to, "/income 2450 cash on:20.11", bot, backend, PRIVATE, ANA)

    body = INCOME.body | {"account_id": CASH["id"], "happened_at": "2025-11-20T11:00:00Z"}
    assert backend.writes == [edit_write(body, PRIVATE_KEY, "5550001")]
    # The private chat shows the Account in the receipt, so there is no private line.
    assert changed_receipt(telegram, PRIVATE) == "Income €2,450.00 into Cash\n24 Nov 2025"


TRANSFER_USAGE = (
    "\n\nUsage: /transfer <amount> <from-account> <to-account> [on:] [note:]"
    "\nExample: /transfer 200 bank cash note:for the market"
)
INCOME_USAGE = (
    "\n\nUsage: /income <amount> [account] [on:] [note:]"
    "\nExample: /income 2400 bank note:salary november"
)
REVOLUT_IS_CLOSED = "Revolut is closed. Open it again with /account reopen revolut."


@pytest.mark.parametrize(
    ("case", "text", "problem_text"),
    [
        pytest.param(
            TRANSFER._replace(item=transfer(REVOLUT, CASH, amount=20000)),
            "/transfer 200 revolut cash",
            f"{REVOLUT_IS_CLOSED}{TRANSFER_USAGE}",
            id="Transfer that has a Closed Account already",
        ),
        pytest.param(
            TRANSFER,
            "/transfer 200 bank revolut",
            f"{REVOLUT_IS_CLOSED}{TRANSFER_USAGE}",
            id="Transfer to a Closed Account",
        ),
        pytest.param(
            TRANSFER,
            "/transfer 200 bank bank",
            "Both names mean the same Account. A Transfer needs two different ones.",
            id="Transfer to the same Account",
        ),
        pytest.param(
            INCOME,
            "/income 2400 revolut",
            f"{REVOLUT_IS_CLOSED}{INCOME_USAGE}",
            id="Income into another Account that is closed",
        ),
        pytest.param(
            INCOME,
            "/income 2400 untracked",
            "Income can't go into Untracked money.",
            id="Income into Untracked money",
        ),
    ],
)
async def test_a_problem_with_an_account_changes_nothing(
    case: Case,
    text: str,
    problem_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(case.item))
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, text, bot, backend, PRIVATE, ANA)

    assert answer_of(telegram, PRIVATE).text == problem_text + REPLY_AGAIN
    assert backend.writes == []


# --- What the backend can refuse ---


@EVERY_KIND
async def test_an_edit_of_an_old_revision_shows_the_current_one(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(case.item), read_transaction(case.edited))
    backend.refuse_edit(problem(412, "revision_conflict", current_revision=2))
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, case.edit, bot, backend, case.chat, case.sender)

    assert backend.writes == [edit_write(case.body, case.key, case.actor)]
    current = answer_of(telegram, case.chat)
    assert current.text == f"{CHANGED_SINCE}\n\n{case.edited_receipt}"
    assert buttons(current) == receipt_buttons(revision=2)
    assert logs.getvalue() == ""


@EVERY_KIND
async def test_an_edit_after_a_delete_shows_the_receipt_as_deleted(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    deleted = case.item | {"deleted_at": "2025-11-24T17:00:00Z"}
    backend.answer_read(read_transaction(case.item), read_transaction(deleted))
    backend.refuse_edit(problem(409, "transaction_deleted"))
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, case.edit, bot, backend, case.chat, case.sender)

    change = telegram.calls.pop(0)
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (case.chat["id"], 7)
    assert change.text == f"Deleted: {case.receipt}"
    assert change.reply_markup is None
    assert answer_of(telegram, case.chat).text == (
        "This Transaction was deleted, so your edit wasn't saved."
    )
    assert logs.getvalue() == ""


NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)


BETWEEN_TWO = pytest.mark.parametrize(
    "case", [pytest.param(LOAN, id="Loan"), pytest.param(SETTLEMENT, id="Settlement")]
)


@BETWEEN_TWO
async def test_someone_on_neither_side_who_sends_the_command_back_has_no_rights(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    """Ben tapped, and Cara replies. To name herself wouldn't help, so the reply doesn't say it."""
    for_cara = case.item | {"my_account": None, "can_change": False}
    backend.answer_read(read_transaction(case.item))
    to = await get_question(case, bot, telegram, backend)
    backend.answer_read(read_transaction(for_cara))
    answer_directory(backend, me="Cara")

    await reply_to(to, case.edit, bot, backend, sender=CARA)

    assert answer_of(telegram).text == NOT_PERMITTED
    assert backend.calls == ["getTransaction"]
    assert logs.getvalue() == ""


@BETWEEN_TWO
async def test_the_backend_has_the_last_word_on_who_may_edit(
    case: Case, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    """Cara names herself, so the bot finds no problem. She lost her rights after it read them."""
    backend.answer_read(read_transaction(case.item))
    backend.refuse_edit(problem(403, "not_permitted"))
    to = await get_question(case, bot, telegram, backend)
    answer_directory(backend, me="Cara")

    text = case.edit.replace("by:@ana", "by:@cara").replace("by:@ben", "by:@cara")
    await reply_to(to, text, bot, backend, sender=CARA)

    assert len(backend.writes) == 1
    assert answer_of(telegram).text == NOT_PERMITTED
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("case", "refusal", "text"),
    [
        pytest.param(
            LOAN,
            problem(422, "validation_failed", {"group_id": "group_changed"}),
            '"flat3b" is not the Group of this Transaction. An edit keeps it in Flat 3B.'
            f"{LOAN_USAGE}",
            id="Loan in another Group",
        ),
        pytest.param(
            SETTLEMENT,
            problem(422, "validation_failed", {"group_id": "group_changed"}),
            '"flat3b" is not the Group of this Transaction. An edit keeps it in Flat 3B.'
            f"{SETTLE_USAGE}",
            id="Settlement in another Group",
        ),
        pytest.param(
            SETTLEMENT,
            problem(422, "validation_failed", {"payee_member_id": "member_not_in_group"}),
            "Someone in this command is no longer a Member of Flat 3B. Send the command again.",
            id="Settlement with someone who left",
        ),
        pytest.param(
            TRANSFER,
            problem(409, "account_closed"),
            "Bank or Cash is closed. Send /account to see which one."
            " Open it again with /account reopen bank or /account reopen cash.",
            id="Transfer with an Account that closed just now",
        ),
        pytest.param(
            INCOME,
            problem(422, "validation_failed", {"note": "note_too_long"}),
            f"A Note has at most 200 characters, and this one is longer.{INCOME_USAGE}",
            id="Income with a long Note",
        ),
    ],
)
async def test_a_refused_edit_gets_a_reply_that_says_why(
    case: Case,
    refusal: httpx.Response,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(case.item))
    backend.refuse_edit(refusal)
    to = await get_question(case, bot, telegram, backend)

    await reply_to(to, case.edit, bot, backend, case.chat, case.sender)

    assert answer_of(telegram, case.chat).text == text + REPLY_AGAIN
    assert logs.getvalue() == ""
