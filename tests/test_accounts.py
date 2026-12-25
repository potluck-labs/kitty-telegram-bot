"""Whole updates with `/account` in the private chat."""

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import FakeBackend, account, untracked_money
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
