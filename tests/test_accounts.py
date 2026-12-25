"""Whole updates with `/account` in the private chat."""

from collections.abc import Awaitable, Callable

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot.accounts import add_account, change_opening_balance, rename_account
from kitty_bot.backend import Actor
from kitty_bot.command_call import CommandCall
from kitty_bot.dispatcher import utc_now
from kitty_bot.drafts import AccountAction, AccountDraft
from tests.harness.backend import FakeBackend, Write, account, problem, untracked_money
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import ANA, message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


BACKEND_FAILED = "Something went wrong on our side. Please send your command again shortly."


async def test_account_lists_open_accounts_then_closed_ones_with_money_then_closed_ones_at_zero(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_accounts(
        account("Revolut", 0, is_closed=True),
        account("Savings", 500, is_closed=True),
        account("Bank", 15000, is_default=True),
        account("Cash", 0),
        untracked_money(0),
    )

    await send("/account", bot, backend)

    assert backend.calls == ["listAccounts"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Bank €150.00 (default)\nCash €0.00\nSavings €5.00 (closed)\nClosed: Revolut"
    )


async def test_untracked_money_with_a_balance_is_the_last_account(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_accounts(
        untracked_money(-450),
        account("Bank", 240_000, is_default=True),
        account("Visa", -32_000),
        account("Savings", 500, is_closed=True),
        account("Revolut", 0, is_closed=True),
        account("Old cash", 0, is_closed=True),
    )

    await send("/account", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Bank €2,400.00 (default)\n"
        "Visa \N{MINUS SIGN}€320.00\n"
        "Savings €5.00 (closed)\n"
        "Untracked money \N{MINUS SIGN}€4.50\n"
        "Closed: Revolut, Old cash"
    )


NO_ACCOUNTS = "You have no Accounts yet. Add one with /account new <name> [opening balance]."


@pytest.mark.parametrize(
    ("balance", "text"),
    [
        (0, NO_ACCOUNTS),
        (-450, f"{NO_ACCOUNTS}\nUntracked money \N{MINUS SIGN}€4.50"),
    ],
)
async def test_a_user_with_only_untracked_money_reads_how_to_add_an_account(
    balance: int, text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_accounts(untracked_money(balance))

    await send("/account", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == text


async def test_a_first_account_opens_at_its_amount_and_is_the_default_account(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory_accounts(untracked_money(0))
    backend.answer_new_account(account("bank", 15000, is_default=True))

    await send("/account new bank 150", bot, backend)

    assert backend.calls == ["getDirectory", "createAccount"]
    assert backend.account_writes == [
        Write({"name": "bank", "opening_balance": 15000}, "tg:5550001:7")
    ]
    [reply] = sent(telegram)
    assert reply.text == "bank opens at €150.00. It's your Default Account."


@pytest.mark.parametrize(
    ("text", "name", "cents", "reply_text"),
    [
        ("/account new cash", "cash", 0, "cash opens at €0.00."),
        ("/account new visa -320", "visa", -32000, "visa opens at \N{MINUS SIGN}€320.00."),
        ("/account new Credit card", "Credit card", 0, "Credit card opens at €0.00."),
    ],
)
async def test_another_account_opens_at_its_amount_or_at_zero(
    text: str,
    name: str,
    cents: int,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_new_account(account(name, cents))

    await send(text, bot, backend)

    assert backend.account_writes == [
        Write({"name": name, "opening_balance": cents}, "tg:5550001:7")
    ]
    [reply] = sent(telegram)
    assert reply.text == reply_text


ALREADY_NAMED_BANK = "You already have an Account named Bank."
RESERVED = "The name untracked is reserved for Untracked money. Choose another name."
REVOLUT_IS_CLOSED = (
    "You already have an Account named Revolut, and it is closed."
    " Open it again with /account reopen revolut."
)
CREDIT_CARD_IS_CLOSED = (
    "You already have an Account named Credit card, and it is closed."
    " Open it again with /account reopen credit-card."
)


@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        ("/account new Bank", ALREADY_NAMED_BANK),
        ("/account new BÁNK! 150", ALREADY_NAMED_BANK),
        ("/account new untracked", RESERVED),
        ("/account new Un-tracked 20", RESERVED),
        ("/account new revolut", REVOLUT_IS_CLOSED),
        ("/account new credit_card", CREDIT_CARD_IS_CLOSED),
        ("/account new untracked money", "You already have an Account named Untracked money."),
    ],
)
async def test_a_name_that_the_sender_cannot_use_is_a_problem_before_the_write(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory_accounts(
        account("Bank", 15000, is_default=True),
        account("Revolut", 0, is_closed=True),
        account("Credit card", 0, is_closed=True),
        untracked_money(0),
    )

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.parametrize(
    ("refusal", "reply_text"),
    [
        pytest.param(
            problem(409, "name_taken"), "You already have an Account named cash.", id="taken"
        ),
        pytest.param(
            problem(409, "limit_reached", limit="user_accounts"),
            "You can have at most 20 Accounts, so this one wasn't added.",
            id="limit",
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_reserved"}), RESERVED, id="reserved"
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "An Account name needs a letter or digit, and at most 64 characters.",
            id="invalid",
        ),
    ],
)
async def test_a_new_account_that_the_backend_refuses_says_what_went_wrong(
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_new_account(refusal)

    await send("/account new cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


async def test_a_new_account_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_new_account(problem(422, "idempotency_key_reused"))

    await send("/account new cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]
    assert "cash" not in logs.getvalue()


BANK = account("Bank", 15000, is_default=True)
CASH = account("Cash", 0)
VISA = account("Visa", -32000)
REVOLUT = account("Revolut", 0, is_closed=True)


@pytest.fixture
def four_accounts(backend: FakeBackend) -> None:
    backend.answer_directory_accounts(BANK, CASH, VISA, REVOLUT, untracked_money(0))


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "renamed", "new_name", "reply_text"),
    [
        pytest.param(
            "/account rename visa credit-card",
            VISA,
            "credit-card",
            "Visa is now credit-card.",
            id="one word",
        ),
        pytest.param(
            "/account rename visa Credit card",
            VISA,
            "Credit card",
            "Visa is now Credit card.",
            id="several words",
        ),
        pytest.param(
            "/account rename visa VISA", VISA, "VISA", "Visa is now VISA.", id="only the spelling"
        ),
        pytest.param(
            "/account rename revolut Old card",
            REVOLUT,
            "Old card",
            "Revolut is now Old card.",
            id="closed",
        ),
    ],
)
async def test_an_account_gets_its_new_name(
    text: str,
    renamed: dict[str, object],
    new_name: str,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_account_update(renamed | {"name": new_name})

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "updateAccount"]
    assert backend.account_writes == [Write({"name": new_name}, "tg:5550001:7", str(renamed["id"]))]
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        ("/account rename visa bank", ALREADY_NAMED_BANK),
        ("/account rename visa Revolut", REVOLUT_IS_CLOSED),
        ("/account rename visa untracked", RESERVED),
    ],
)
async def test_a_new_name_that_the_sender_cannot_use_is_a_problem_before_the_write(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


UNTRACKED_RESTRICTED = "Untracked money can't be renamed and has no opening balance."


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param(
            "/account rename untracked Savings",
            UNTRACKED_RESTRICTED,
            id="rename untracked",
        ),
        pytest.param(
            "/account rename viza Savings",
            'No Account is named "viza". The closest are Visa, Bank, Cash, and Revolut.\n\n'
            "Usage: /account rename <name> <new name>\n"
            "Example: /account rename visa Credit card",
            id="rename unknown",
        ),
        pytest.param(
            "/account opening untracked 40",
            UNTRACKED_RESTRICTED,
            id="opening untracked",
        ),
        pytest.param(
            "/account opening revolut 5",
            "Revolut is closed. Open it again with /account reopen revolut.\n\n"
            "Usage: /account opening <name> <amount>\n"
            "Example: /account opening cash 40",
            id="opening closed",
        ),
    ],
)
async def test_an_account_that_the_command_cannot_change_is_a_problem_before_the_write(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("refusal", "reply_text"),
    [
        pytest.param(
            problem(409, "name_taken"), "You already have an Account named credit-card.", id="taken"
        ),
        pytest.param(
            problem(409, "untracked_money_restricted"), UNTRACKED_RESTRICTED, id="untracked"
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_reserved"}), RESERVED, id="reserved"
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "An Account name needs a letter or digit, and at most 64 characters.",
            id="invalid",
        ),
    ],
)
async def test_a_rename_that_the_backend_refuses_says_what_went_wrong(
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_account_update(refusal)

    await send("/account rename visa credit-card", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "changed", "cents", "reply_text"),
    [
        pytest.param(
            "/account opening cash 40", CASH, 4000, "Cash now opens at €40.00.", id="above zero"
        ),
        pytest.param("/account opening cash 0", CASH, 0, "Cash now opens at €0.00.", id="zero"),
        pytest.param(
            "/account opening visa -320",
            VISA,
            -32000,
            "Visa now opens at \N{MINUS SIGN}€320.00.",
            id="below zero",
        ),
    ],
)
async def test_an_account_gets_its_new_opening_balance(
    text: str,
    changed: dict[str, object],
    cents: int,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    # The Account holds more than it opens with, so the reply can't mix the two up.
    backend.answer_account_update(changed | {"opening_balance": cents, "balance": cents + 1250})

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "updateAccount"]
    assert backend.account_writes == [
        Write({"opening_balance": cents}, "tg:5550001:7", str(changed["id"]))
    ]
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.usefixtures("four_accounts")
async def test_an_opening_balance_that_the_backend_refuses_says_what_went_wrong(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_account_update(problem(409, "untracked_money_restricted"))

    await send("/account opening cash 40", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == UNTRACKED_RESTRICTED
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize("text", ["/account rename visa credit-card", "/account opening visa 40"])
async def test_a_change_that_fails_for_another_reason_gets_the_short_error(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_account_update(problem(422, "idempotency_key_reused"))

    await send(text, bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]
    assert "visa" not in logs.getvalue().lower()


@pytest.mark.parametrize(
    ("handler", "draft"),
    [
        pytest.param(add_account, AccountDraft(action=AccountAction.NEW), id="new"),
        pytest.param(
            rename_account,
            AccountDraft(action=AccountAction.RENAME, account="visa"),
            id="rename without a new name",
        ),
        pytest.param(
            rename_account,
            AccountDraft(action=AccountAction.RENAME, new_name="Savings"),
            id="rename without an account",
        ),
        pytest.param(
            change_opening_balance,
            AccountDraft(action=AccountAction.OPENING, account="visa"),
            id="opening without an amount",
        ),
        pytest.param(
            change_opening_balance,
            AccountDraft(action=AccountAction.OPENING, opening_balance=4000),
            id="opening without an account",
        ),
    ],
)
async def test_a_draft_that_lacks_a_required_argument_is_an_error_and_not_a_write(
    handler: Callable[[CommandCall[AccountDraft]], Awaitable[str]],
    draft: AccountDraft,
    backend: FakeBackend,
) -> None:
    """The parser never gives such a draft without a problem, so this takes a bug."""
    sent_message = Message.model_validate(message(ANA))
    call = CommandCall(draft, sent_message, Actor("5550001", "ana_berlin"), utc_now, backend)

    with pytest.raises(ValueError, match="required argument"):
        await handler(call)

    assert backend.calls == []
