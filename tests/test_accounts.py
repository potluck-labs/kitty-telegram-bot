"""Whole updates with `/account` in the private chat."""

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot.privacy_notice import BACKEND_FAILED
from tests.harness.backend import FakeBackend, Write, account, problem, untracked_money
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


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
