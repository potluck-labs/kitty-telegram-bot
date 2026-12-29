"""Whole updates with `/expense` in a group chat, which records for the Group of that chat.

Ana, Ben, and Cara are in Flat 3B, and the chat is linked to it. Ana is in Lisbon trip too. Her
Default Account is Cash.
"""

from datetime import datetime

import httpx
import pytest
from aiogram import Bot
from aiogram.exceptions import ClientDecodeError, TelegramForbiddenError
from aiogram.methods import SendMessage

from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    account,
    category,
    chat_link,
    flat_group,
    flat_member_id,
    problem,
    shared_expense,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    BEN,
    TELEGRAM_GROUP,
    assert_no_trace,
    send,
    sent_to_group,
    sent_to_group_and_sender,
)

pytestmark = pytest.mark.usefixtures("started_bot", "flat_chat")

CATEGORIES = {
    "categories": [
        category(name) for name in ("Rent", "Groceries", "Eating out", "Utilities", "Household")
    ]
}
FLAT = flat_group() | CATEGORIES
FLAT_WITH_DAD = flat_group(placeholders=["Dad"]) | CATEGORIES
LISBON = LISBON_GROUP | CATEGORIES
UNTRACKED = untracked_money(0)
KEY = "tg:-1001234567890:7"


@pytest.fixture
def flat_chat(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B, where Ana is a Member."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(CASH, BANK, REVOLUT, UNTRACKED, more_groups=[FLAT, LISBON])


def equal(*names: str) -> dict[str, object]:
    return {"kind": "equal", "member_ids": [flat_member_id(name) for name in names]}


EVERYONE = equal("Ana", "Ben", "Cara")


def request_body(
    category_name: str,
    amount: int,
    split: dict[str, object] = EVERYONE,
    *,
    payer: str = "Ana",
    **others: object,
) -> dict[str, object]:
    """Build the request of an Expense in Flat 3B that someone sent in its chat."""
    return {
        "kind": "expense",
        "amount": amount,
        "group_id": FLAT_GROUP_ID,
        "category_id": category(category_name)["id"],
        "payer_member_id": flat_member_id(payer),
        "split": split,
        "happened_at": SENT_AT,
        "origin_chat_id": "-1001234567890",
    } | others


@pytest.mark.parametrize("kind", ["group", "supergroup"])
async def test_an_expense_in_a_group_chat_is_recorded_and_everyone_reads_the_receipt(
    kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_transaction(
        shared_expense(
            "Groceries",
            {"Ana": 1230, "Ben": 1230, "Cara": 1230},
            paid_from=CASH,
            merchant="lidl",
        )
    )

    text = "/expense@kitty_test_bot 36.90 groceries at:lidl"
    await send(text, bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert backend.writes == [Write(request_body("Groceries", 3690, merchant="lidl"), KEY)]
    receipt, private_line = sent_to_group_and_sender(telegram)
    assert receipt.text == (
        "Expense €36.90 for Groceries at lidl\nPaid by Ana\n"
        "€12.30 each: Ana, Ben, Cara\n24 Nov 2025"
    )
    assert private_line.text == "Paid from your Cash (default)"
    assert logs.getvalue() == ""


THREE_SHARES = {"Ana": 1230, "Ben": 1230, "Cara": 1230}
TO_ALL = "€12.30 each: Ana, Ben, Cara\n24 Nov 2025"
FROM_CASH = "Paid from your Cash (default)"


# Every command is from Ana.
@pytest.mark.parametrize(
    ("text", "body", "recorded", "receipt", "private_line"),
    [
        pytest.param(
            "/expense 36,90 groceries at:lidl",
            request_body("Groceries", 3690, merchant="lidl"),
            shared_expense("Groceries", THREE_SHARES, paid_from=CASH, merchant="lidl"),
            f"Expense €36.90 for Groceries at lidl\nPaid by Ana\n{TO_ALL}",
            FROM_CASH,
            id="a comma for the decimals",
        ),
        pytest.param(
            "/expense 36.90 groceries at:lidl from:bank",
            request_body("Groceries", 3690, merchant="lidl", account_id=BANK["id"]),
            shared_expense("Groceries", THREE_SHARES, paid_from=BANK, merchant="lidl"),
            f"Expense €36.90 for Groceries at lidl\nPaid by Ana\n{TO_ALL}",
            "Paid from your Bank",
            id="from an account",
        ),
        pytest.param(
            "/expense 36.90 eat at:Pizza Hut",
            request_body("Eating out", 3690, merchant="Pizza Hut"),
            shared_expense("Eating out", THREE_SHARES, paid_from=CASH, merchant="Pizza Hut"),
            f"Expense €36.90 for Eating out at Pizza Hut\nPaid by Ana\n{TO_ALL}",
            FROM_CASH,
            id="a prefix of one category",
        ),
        pytest.param(
            "/expense 8 groceries split:@ben,@cara",
            request_body("Groceries", 800, equal("Ben", "Cara")),
            shared_expense("Groceries", {"Ben": 400, "Cara": 400}, paid_from=CASH),
            "Expense €8.00 for Groceries\nPaid by Ana\n€4.00 each: Ben, Cara\n24 Nov 2025",
            FROM_CASH,
            id="the payer has no share",
        ),
        pytest.param(
            "/expense 36.90 groceries split:@ana=20,@ben=16.90",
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
            ),
            shared_expense("Groceries", {"Ana": 2000, "Ben": 1690}, paid_from=CASH),
            "Expense €36.90 for Groceries\nPaid by Ana\n€20.00: Ana\n€16.90: Ben\n24 Nov 2025",
            FROM_CASH,
            id="exact amounts",
        ),
        pytest.param(
            "/expense 50 utilities split:@ana=60%,@ben=40%",
            request_body(
                "Utilities",
                5000,
                {
                    "kind": "percent",
                    "shares": [
                        {"member_id": flat_member_id("Ana"), "percent": 60},
                        {"member_id": flat_member_id("Ben"), "percent": 40},
                    ],
                },
            ),
            shared_expense("Utilities", {"Ana": 3000, "Ben": 2000}, paid_from=CASH),
            "Expense €50.00 for Utilities\nPaid by Ana\n€30.00: Ana\n€20.00: Ben\n24 Nov 2025",
            FROM_CASH,
            id="percentages",
        ),
        pytest.param(
            "/expense 12 household note:light bulbs for the hall",
            request_body("Household", 1200, note="light bulbs for the hall"),
            shared_expense(
                "Household",
                {"Ana": 400, "Ben": 400, "Cara": 400},
                paid_from=CASH,
                note="light bulbs for the hall",
            ),
            "Expense €12.00 for Household\nPaid by Ana\n€4.00 each: Ana, Ben, Cara\n24 Nov 2025\n"
            "Note: light bulbs for the hall",
            FROM_CASH,
            id="a note",
        ),
        pytest.param(
            "/expense 36.90 groceries in:flat-3b",
            request_body("Groceries", 3690),
            shared_expense("Groceries", THREE_SHARES, paid_from=CASH),
            f"Expense €36.90 for Groceries\nPaid by Ana\n{TO_ALL}",
            FROM_CASH,
            id="the name of the group of the chat",
        ),
    ],
)
async def test_the_chat_gets_the_receipt_and_the_payer_gets_the_account(
    text: str,
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    private_line: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_transaction(recorded)

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert backend.writes == [Write(body, KEY)]
    in_chat, private = sent_to_group_and_sender(telegram)
    assert in_chat.text == receipt
    assert private.text == private_line


# The backend shows a sender only their own Account, and here Ana has no side.
@pytest.mark.parametrize(
    ("text", "group", "body", "recorded", "receipt"),
    [
        pytest.param(
            "/expense 36.90 groceries by:@ben",
            FLAT,
            request_body("Groceries", 3690, payer="Ben"),
            shared_expense("Groceries", THREE_SHARES, payer="Ben"),
            f"Expense €36.90 for Groceries\nPaid by Ben\n{TO_ALL}",
            id="another user",
        ),
        pytest.param(
            "/expense 60 eating-out by:dad",
            FLAT_WITH_DAD,
            request_body("Eating out", 6000, equal("Ana", "Ben", "Cara", "Dad"), payer="Dad"),
            shared_expense(
                "Eating out", dict.fromkeys(["Ana", "Ben", "Cara", "Dad"], 1500), payer="Dad"
            ),
            "Expense €60.00 for Eating out\nPaid by Dad\n"
            "€15.00 each: Ana, Ben, Cara, Dad\n24 Nov 2025",
            id="a placeholder member",
        ),
    ],
)
async def test_a_sender_who_is_not_the_payer_gets_no_private_line(
    text: str,
    group: dict[str, object],
    body: dict[str, object],
    recorded: dict[str, object],
    receipt: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, UNTRACKED, more_groups=[group])
    backend.answer_transaction(recorded)

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.writes == [Write(body, KEY)]
    assert sent_to_group(telegram).text == receipt


async def test_the_receipt_shows_the_date_in_the_time_zone_of_the_sender(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """The backend works out the date. In Berlin, it is already 1 December."""
    sent_at = "2026-11-30T23:30:00Z"
    backend.answer_directory(CASH, UNTRACKED, more_groups=[flat_group(me="Ben") | CATEGORIES])
    shares = {"Ana": 667, "Ben": 667, "Cara": 666}
    backend.answer_transaction(
        shared_expense("Groceries", shares, payer="Ben", paid_from=CASH)
        | {
            "recorded_by": {"id": flat_member_id("Ben"), "name": "Ben"},
            "happened_at": sent_at,
            "happened_on": "2026-11-30",
        }
    )

    await send(
        "/expense 20 groceries",
        bot,
        backend,
        TELEGRAM_GROUP,
        sender=BEN,
        sent_at=datetime.fromisoformat(sent_at),
        allowed_users=frozenset({5550002}),
    )

    body = request_body("Groceries", 2000, payer="Ben", happened_at=sent_at)
    assert backend.writes == [Write(body, KEY)]
    receipt, private_line = sent_to_group_and_sender(telegram, BEN)
    assert receipt.text == (
        "Expense €20.00 for Groceries\nPaid by Ben\n€6.67 each: Ana, Ben\n€6.66: Cara\n30 Nov 2026"
    )
    assert private_line.text == FROM_CASH


# Telegram names someone without a username like this, and the name has a space.
@pytest.mark.parametrize(
    ("text", "body", "recorded"),
    [
        pytest.param(
            "/expense 36.90 groceries by:Eva Novak",
            request_body(
                "Groceries", 3690, equal("Ana", "Ben", "Cara", "Eva Novak"), payer="Eva Novak"
            ),
            shared_expense("Groceries", THREE_SHARES, payer="Eva Novak"),
            id="the payer",
        ),
        pytest.param(
            "/expense 8 groceries by:@ben split:Eva Novak,me",
            request_body("Groceries", 800, equal("Eva Novak", "Ana"), payer="Ben"),
            shared_expense("Groceries", {"Eva Novak": 400, "Ana": 400}, payer="Ben"),
            id="in the split",
        ),
    ],
)
async def test_a_tap_to_mention_of_a_two_word_name_is_one_member(
    text: str,
    body: dict[str, object],
    recorded: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    group = flat_group(placeholders=["Eva Novak"]) | CATEGORIES
    backend.answer_directory(CASH, UNTRACKED, more_groups=[group])
    backend.answer_transaction(recorded)

    await send(text, bot, backend, TELEGRAM_GROUP, mentions=["Eva Novak"])

    assert backend.writes == [Write(body, KEY)]
    assert "Eva Novak" in sent_to_group(telegram).text


async def test_a_sender_without_accounts_reads_that_they_paid_from_untracked_money(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(UNTRACKED, more_groups=[FLAT])
    backend.answer_transaction(shared_expense("Groceries", THREE_SHARES, paid_from=UNTRACKED))

    await send("/expense 36.90 groceries", bot, backend, TELEGRAM_GROUP)

    receipt, private_line = sent_to_group_and_sender(telegram)
    assert receipt.text == f"Expense €36.90 for Groceries\nPaid by Ana\n{TO_ALL}"
    assert private_line.text == ("Paid from Untracked money. Add your Accounts with /account new.")


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(
            TelegramForbiddenError(
                SendMessage(chat_id=5550001, text="Paid from your Bank"),
                "Forbidden: bot was blocked by the user",
            ),
            id="blocked",
        ),
        # A proxy in front of Telegram can answer with a page of HTML.
        pytest.param(
            ClientDecodeError("Failed to decode object", ValueError("no JSON"), "<html>"),
            id="unreadable answer",
        ),
    ],
)
async def test_a_private_line_that_telegram_refuses_changes_nothing_else(
    error: Exception, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_transaction(shared_expense("Groceries", THREE_SHARES, paid_from=BANK))
    telegram.fail_sends("5550001", error)

    await send("/expense 36.90 groceries from:bank", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    receipt, _ = sent_to_group_and_sender(telegram)
    assert receipt.text == f"Expense €36.90 for Groceries\nPaid by Ana\n{TO_ALL}"
    assert [line["level"] for line in logs.lines()] == ["WARNING"]
    for personal in ("5550001", "Bank"):
        assert personal not in logs.getvalue()


USAGE = (
    "\n\nUsage: /expense@kitty_test_bot <amount> <category>"
    " [at:] [by:] [from:] [split:] [in:] [on:] [note:]\n"
    "Example: /expense@kitty_test_bot 36.90 eating-out at:Pizza Hut on:20.11 18:30"
)
SEE_ACCOUNTS = "Send /account in our private chat to see your Accounts."
# Two of them start with "rev".
ACCOUNTS = (CASH, BANK, REVOLUT, account("Revolving credit", 0), UNTRACKED)


def assert_names_no_account_but(typed: str, reply: SendMessage) -> None:
    # The reply quotes what was typed. "Revolut" must not pass because someone typed "rev".
    text = reply.text.replace(f'"{typed}"', "").casefold()
    for item in ACCOUNTS:
        name = str(item["name"])
        # "Untracked money" is a term of Kitty, which the reply needs to say what can't be picked.
        assert item is UNTRACKED or name.casefold() not in text


# Everyone in the chat reads the reply.
@pytest.mark.parametrize(
    ("typed", "explanation"),
    [
        pytest.param("visa", f'No Account is named "visa". {SEE_ACCOUNTS}', id="unknown"),
        pytest.param("bankk", f'No Account is named "bankk". {SEE_ACCOUNTS}', id="a typo"),
        pytest.param("revolut", f'The Account "revolut" is closed. {SEE_ACCOUNTS}', id="closed"),
        pytest.param(
            "revolu", f'The Account "revolu" is closed. {SEE_ACCOUNTS}', id="prefix of a closed one"
        ),
        pytest.param(
            "rev", f'"rev" fits more than one Account. {SEE_ACCOUNTS}', id="prefix of two"
        ),
        pytest.param(
            "untracked", f"Untracked money can't be picked. {SEE_ACCOUNTS}", id="untracked"
        ),
    ],
)
async def test_a_problem_with_from_names_only_what_the_sender_typed(
    typed: str, explanation: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(*ACCOUNTS, more_groups=[FLAT])

    await send(f"/expense 36.90 groceries from:{typed}", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    reply = sent_to_group(telegram)
    assert reply.text == f"{explanation}{USAGE}"
    assert_names_no_account_but(typed, reply)


@pytest.mark.parametrize(
    ("typed", "refusal", "explanation"),
    [
        pytest.param(
            "ban",
            problem(409, "account_closed"),
            f'The Account "ban" is closed. {SEE_ACCOUNTS}',
            id="closed, by a prefix",
        ),
        pytest.param(
            "",
            problem(409, "account_closed"),
            f"Your Default Account is closed. {SEE_ACCOUNTS}",
            id="closed default account",
        ),
        pytest.param(
            "ban",
            problem(422, "validation_failed", {"account_id": "account_is_untracked"}),
            f"Untracked money can't be picked. {SEE_ACCOUNTS}",
            id="untracked",
        ),
    ],
)
async def test_an_account_that_the_backend_refuses_is_named_only_as_typed(
    typed: str,
    refusal: httpx.Response,
    explanation: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(*ACCOUNTS, more_groups=[FLAT])
    backend.refuse_transaction(refusal)
    option = f" from:{typed}" if typed else ""

    await send(f"/expense 36.90 groceries{option}", bot, backend, TELEGRAM_GROUP)

    reply = sent_to_group(telegram)
    assert reply.text == f"{explanation}{USAGE}"
    assert_names_no_account_but(typed, reply)
    assert logs.getvalue() == ""


@pytest.mark.parametrize("typed", ["bank", "ban", ""])
async def test_a_receipt_in_the_chat_names_no_account(
    typed: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    paid_from = BANK if typed else CASH
    backend.answer_transaction(shared_expense("Groceries", THREE_SHARES, paid_from=paid_from))
    option = f" from:{typed}" if typed else ""

    await send(f"/expense 36.90 groceries{option}", bot, backend, TELEGRAM_GROUP)

    receipt, _ = sent_to_group_and_sender(telegram)
    assert_names_no_account_but("", receipt)


IN_FLAT_CHAT = ["getChat", "getDirectory"]


@pytest.mark.parametrize(
    ("text", "calls", "explanation"),
    [
        pytest.param(
            "/expense groceries 8",
            [],
            '"groceries" is not an amount. Type it like 36.90.',
            id="the wrong order",
        ),
        pytest.param(
            "/expense 1,000 rent",
            [],
            '"1,000" doesn\'t work as an amount.'
            " Type thousands without a separator, such as 1000."
            " Use at most two decimals, such as 36.90.",
            id="a thousands separator",
        ),
        pytest.param(
            "/expense 36.90 lunch",
            IN_FLAT_CHAT,
            'No Category is named "lunch".'
            " The closest are Rent, Groceries, Eating out, Utilities, and Household.",
            id="unknown category",
        ),
        pytest.param(
            "/expense 36.90 groceries by:@ben from:bank",
            IN_FLAT_CHAT,
            "from: works only when you are the Payer. Only the Payer can pick the Account.",
            id="an account and another payer",
        ),
        pytest.param(
            "/expense 36.90 groceries split:@ana=20,@ben=50%",
            [],
            "A Split can't mix amounts and percentages."
            " Give every Member an amount, or give every Member a percentage.",
            id="amounts and percentages",
        ),
        pytest.param(
            "/expense 36.90 groceries in:lisbon",
            IN_FLAT_CHAT,
            '"lisbon" is not the Group of this chat. This chat is only for Flat 3B.'
            " For another Group, send the command in our private chat.",
            id="another group",
        ),
        pytest.param(
            "/expense 12 groceries when:yesterday",
            [],
            '"when:" is not an option of this command.'
            " Its options are at:, by:, from:, split:, in:, on:, and note:.",
            id="an unknown key",
        ),
    ],
)
async def test_an_expense_with_a_problem_is_not_recorded(
    text: str,
    calls: list[str],
    explanation: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == calls
    assert sent_to_group(telegram).text == f"{explanation}{USAGE}"
    assert logs.getvalue() == ""


async def test_an_expense_in_a_chat_with_no_group_shows_how_to_get_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(problem(404, "chat_not_linked"))

    await send("/expense 36.90 groceries", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    assert sent_to_group(telegram).text == (
        "This chat has no Group yet. Send /start@kitty_test_bot to make a new one."
        " To use a Group that you have, send /group link in our private chat."
    )
    assert logs.getvalue() == ""


# With `in:` and a wrong name, the reply must not say anything about the Group either.
@pytest.mark.parametrize("options", ["", " in:lisbon", " by:@ben from:visa"])
async def test_an_expense_of_a_user_who_is_not_a_member_is_not_recorded(
    options: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, UNTRACKED, more_groups=[LISBON])

    await send(f"/expense 36.90 groceries{options}", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == IN_FLAT_CHAT
    assert sent_to_group(telegram).text == (
        "You aren't a Member of this Group. Ask a Member for the Join button."
    )
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("refusal", "text", "label"),
    [
        pytest.param(
            problem(403, "actor_not_registered"),
            "You need to sign up before you can use Kitty here. Open our private chat and send"
            " /start. Then send your command here again.",
            "Sign up first",
            id="not signed up",
        ),
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4),
            "Kitty has a new privacy notice. Open our private chat and send /start to read it."
            " When you have agreed to it, send your command here again.",
            "Open private chat",
            id="new notice",
        ),
    ],
)
async def test_an_expense_of_a_sender_who_must_agree_first_points_to_the_private_chat(
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_chat(refusal)

    await send("/expense 36.90 groceries", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    reply = sent_to_group(telegram)
    assert reply.text == text
    assert links(reply) == [(label, "https://t.me/kitty_test_bot")]


async def test_an_expense_that_the_backend_may_have_recorded_says_to_check_first(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.break_transaction(httpx.Response(502, text="<html>"))

    await send("/expense 36.90 groceries from:bank", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == [*IN_FLAT_CHAT, "createTransaction"]
    # Nobody knows yet if Ana paid from Bank, so there is no private line.
    assert sent_to_group(telegram).text == (
        "I couldn't confirm that this was recorded."
        " Check /balance@kitty_test_bot here, or /account in our private chat, before you send it"
        " again."
    )


async def test_an_expense_for_another_bot_in_a_group_chat_leaves_no_trace(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send("/expense@other_bot 36.90 groceries", bot, backend, TELEGRAM_GROUP)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/expense 12 groceries", "/expense@kitty_test_bot 12 groceries"])
async def test_an_expense_in_a_group_chat_from_outside_the_allowlist_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, sender=BEN)

    assert_no_trace(telegram, backend, logs)
