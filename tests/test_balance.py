"""Whole updates with `/balance` in both chat types, and the texts that nearly fill a message."""

import re
from itertools import combinations
from typing import Any

import pytest
from aiogram import Bot
from aiogram.utils.formatting import sizeof

from kitty_bot.balances import write_group_balances, write_own_balances
from kitty_bot.channel_api.models import Account, BalanceLine, MyBalanceLine
from tests.harness.backend import (
    FLAT_GROUP,
    LISBON_GROUP,
    FakeBackend,
    account,
    balance_line,
    chat_link,
    flat_group,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import TELEGRAM_GROUP, send, sent, sent_to_group

pytestmark = pytest.mark.usefixtures("started_bot")


@pytest.fixture
def flat_chat(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B, where Ana is a Member."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[LISBON_GROUP, flat_group(placeholders=["Dad"])])


OPEN_IN_FLAT = (
    balance_line("Ben", "Ana", 1230),
    balance_line("Ana", "Ben", 5000, kind="loan"),
    balance_line("Cara", "Ben", 240_000),
    balance_line("Dad", "Ana", 850),
    balance_line("Cara", "Dad", 1500, kind="loan"),
)
SHOWN_FLAT = (
    "Ben owes Ana €12.30\n"
    "Ana owes Ben €50.00 in Loans\n"
    "Cara owes Ben €2,400.00\n"
    "Dad owes Ana €8.50\n"
    "Cara owes Dad €15.00 in Loans"
)


# The calls show that the bot asks for no Accounts, because everyone in the chat reads the reply.
@pytest.mark.usefixtures("flat_chat")
async def test_balance_in_a_group_chat_shows_every_pair_and_asks_for_no_accounts(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_group_balances(*OPEN_IN_FLAT)

    await send("/balance@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "getGroupBalances"]
    reply = sent_to_group(telegram)
    assert reply.text == SHOWN_FLAT
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


SHOWN_ACCOUNTS = "Bank €150.00 (default)\nUntracked money \N{MINUS SIGN}€4.50"


@pytest.fixture
def two_groups(backend: FakeBackend) -> None:
    """Make Ana a Member of Flat 3B and of Lisbon trip, with an Account of her own."""
    backend.answer_directory(more_groups=[flat_group(placeholders=["Dad"]), LISBON_GROUP])
    backend.answer_accounts(account("Bank", 15000, is_default=True), untracked_money(-450))


@pytest.mark.usefixtures("two_groups")
async def test_balance_in_the_private_chat_shows_the_senders_lines_and_then_the_accounts(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_my_balances(
        balance_line("Ben", "Ana", 1230, in_group=FLAT_GROUP),
        balance_line("Ana", "Ben", 5000, kind="loan", in_group=FLAT_GROUP),
        balance_line("Dad", "Ana", 850, kind="loan", in_group=FLAT_GROUP),
        balance_line("Ana", "Ben", 1230, in_group=LISBON_GROUP),
    )

    await send("/balance", bot, backend)

    assert backend.calls == ["getDirectory", "getMyBalances", "listAccounts"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Flat 3B: Ben owes you €12.30\n"
        "Flat 3B: You owe Ben €50.00 in Loans\n"
        "Flat 3B: Dad owes you €8.50 in Loans\n"
        "Lisbon trip: You owe Ben €12.30\n"
        f"\n{SHOWN_ACCOUNTS}"
    )
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("two_groups")
async def test_in_shows_a_group_in_the_private_chat_as_its_own_chat_does(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_group_balances(*OPEN_IN_FLAT)

    await send("/balance in:flat3b", bot, backend)

    assert backend.calls == ["getDirectory", "getGroupBalances"]
    [reply] = sent(telegram)
    assert reply.text == SHOWN_FLAT
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("flat_chat")
async def test_a_settled_group_says_so_in_its_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/balance", bot, backend, TELEGRAM_GROUP)

    assert sent_to_group(telegram).text == "Everyone is settled."


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("/balance in:flat3b", "Everyone is settled."),
        ("/balance", f"Everyone is settled.\n\n{SHOWN_ACCOUNTS}"),
    ],
)
@pytest.mark.usefixtures("two_groups")
async def test_a_settled_sender_reads_so_in_the_private_chat(
    text: str, shown: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    [reply] = sent(telegram)
    assert reply.text == shown


@pytest.mark.parametrize("text", ["/balance@kitty_test_bot", "/balance in:flat3b"])
async def test_balance_in_a_chat_with_no_group_says_how_to_get_one(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    assert sent_to_group(telegram).text == (
        "This chat has no Group yet. Send /start@kitty_test_bot to make a new one."
        " To use a Group that you have, send /group link in our private chat."
    )


async def test_balance_shows_nothing_to_a_user_who_is_not_a_member(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_group_balances(*OPEN_IN_FLAT)

    await send("/balance", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == (
        "You aren't a Member of this Group. Ask a Member for the Join button."
    )


@pytest.mark.usefixtures("flat_chat")
async def test_in_with_another_group_points_to_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/balance in:lisbon", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == (
        '"lisbon" is not the Group of this chat. Here you can manage only Flat 3B.'
        " For another Group, send the command in our private chat.\n\n"
        "Usage: /balance@kitty_test_bot [in:]\nExample: /balance@kitty_test_bot in:flat-3b"
    )


@pytest.mark.usefixtures("two_groups")
async def test_an_unknown_group_gets_the_closest_ones(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/balance in:flat4", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        'No Group is named "flat4". The closest are Flat 3B, Lisbon trip, and Personal.\n\n'
        "Usage: /balance [in:]\nExample: /balance in:flat-3b"
    )


async def test_an_extra_argument_is_a_problem(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/balance ben", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        'The command has no place for "ben".'
        " Type a name with hyphens instead of spaces, such as eating-out.\n\n"
        "Usage: /balance [in:]\nExample: /balance in:flat-3b"
    )


def fifty_names(letter: str) -> list[str]:
    """Give the names of a full Group, each with the most characters that a name can have."""
    return [f"{number} {letter * 61}" for number in range(10, 60)]


def assert_is_cut_to_one_message(text: str, balances: str, whole: list[str]) -> None:
    """Check that `balances` has the first of the whole lines, and says how many are left out."""
    *shown, last = balances.splitlines()
    left_out = re.fullmatch(r"and (\d+) more", last)
    assert left_out is not None
    assert shown == whole[: len(shown)]
    assert int(left_out[1]) == len(whole) - len(shown) > 0
    # One more line wouldn't fit.
    assert sizeof(text) <= 4096 < sizeof(text) + sizeof(f"{whole[len(shown)]}\n")


# Telegram counts a money bag as two characters.
@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
def test_a_full_group_where_everyone_owes_everyone_fits_in_one_message(letter: str) -> None:
    names = fifty_names(letter)
    pairs = list(combinations(names, 2))
    lines: list[dict[str, Any]] = [
        balance_line(debtor, creditor, 1230, kind=kind)
        for kind in ("shared", "loan")
        for debtor, creditor in pairs
    ]

    text = write_group_balances([BalanceLine.model_validate(line) for line in lines])

    whole = [f"{debtor} owes {creditor} €12.30" for debtor, creditor in pairs]
    whole += [f"{line} in Loans" for line in whole]
    assert_is_cut_to_one_message(text, text, whole)


@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
@pytest.mark.parametrize("is_closed", [False, True])
def test_all_20_accounts_are_there_when_the_balances_are_cut(letter: str, is_closed: bool) -> None:
    names = fifty_names(letter)
    lines = [balance_line(name, "Ana", 1230, in_group=FLAT_GROUP) for name in names[:49]]
    account_names = names[:20]
    most = 99_999_999_999
    accounts = [account(name, -most, is_closed=is_closed) for name in account_names]

    text = write_own_balances(
        [MyBalanceLine.model_validate(line) for line in lines],
        [BalanceLine.model_validate(lines[0]).creditor.id],
        [Account.model_validate(item) for item in (*accounts, untracked_money(-most))],
    )

    balances, _, shown_accounts = text.partition("\n\n")
    mark = " (closed)" if is_closed else ""
    assert shown_accounts.splitlines() == [
        *(f"{name} \N{MINUS SIGN}€999,999,999.99{mark}" for name in account_names),
        "Untracked money \N{MINUS SIGN}€999,999,999.99",
    ]
    whole = [f"Flat 3B: {name} owes you €12.30" for name in names[:49]]
    assert_is_cut_to_one_message(text, balances, whole)
