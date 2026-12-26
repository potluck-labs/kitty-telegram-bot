"""Whole updates with `/account` in the private chat."""

from collections.abc import Awaitable, Callable

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot.accounts import (
    add_account,
    change_opening_balance,
    choose_default_account,
    close_account,
    delete_account,
    rename_account,
    reopen_account,
)
from kitty_bot.backend import Actor
from kitty_bot.command_call import CommandCall
from kitty_bot.dispatcher import utc_now
from kitty_bot.drafts import AccountAction, AccountDraft
from kitty_bot.usage import CommandUsage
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
    backend.answer_directory(untracked_money(0))
    backend.answer_new_account(account("bank", 15000, is_default=True))

    await send("/account new bank 150", bot, backend)

    assert backend.calls == ["getDirectory", "createAccount"]
    assert backend.writes == [Write({"name": "bank", "opening_balance": 15000}, "tg:5550001:7")]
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

    assert backend.writes == [Write({"name": name, "opening_balance": cents}, "tg:5550001:7")]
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
    backend.answer_directory(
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
    backend.answer_directory(BANK, CASH, VISA, REVOLUT, untracked_money(0))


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
    assert backend.writes == [Write({"name": new_name}, "tg:5550001:7", str(renamed["id"]))]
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
    assert backend.writes == [Write({"opening_balance": cents}, "tg:5550001:7", str(changed["id"]))]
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
async def test_an_account_at_zero_is_closed(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_account_close(account("Cash", 0, is_closed=True))

    await send("/account close cash", bot, backend)

    assert backend.calls == ["getDirectory", "closeAccount"]
    assert backend.writes == [Write(None, "tg:5550001:7", str(CASH["id"]))]
    [reply] = sent(telegram)
    assert reply.text == "Cash is closed."


@pytest.mark.parametrize(
    ("name", "balance", "reply_text"),
    [
        pytest.param(
            "Revolut",
            4000,
            "Revolut holds €40.00, and only an Account at zero can be closed."
            " Send /transfer 40 revolut bank first.",
            id="above zero",
        ),
        pytest.param(
            "Revolut",
            -1200,
            "Revolut holds \N{MINUS SIGN}€12.00, and only an Account at zero can be closed."
            " Send /transfer 12 bank revolut first.",
            id="below zero",
        ),
        pytest.param(
            "Credit card",
            123_450,
            "Credit card holds €1,234.50, and only an Account at zero can be closed."
            " Send /transfer 1234.50 credit-card bank first.",
            id="name of two words and an amount with cents",
        ),
    ],
)
async def test_an_account_above_or_below_zero_gets_the_transfer_that_brings_it_to_zero(
    name: str,
    balance: int,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    listed = (CASH, account(name, balance), BANK, untracked_money(0))
    backend.answer_directory(*listed)
    backend.answer_accounts(*listed)
    backend.refuse_account_close(problem(409, "account_not_empty"))

    await send(f"/account close {name.replace(' ', '-')}", bot, backend)

    assert backend.calls == ["getDirectory", "closeAccount", "listAccounts"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    "code",
    [
        "default_account",
        # The contract doesn't say which refusal wins when the Default Account holds money.
        "account_not_empty",
    ],
)
async def test_the_default_account_cannot_be_closed_until_another_one_is_chosen(
    code: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_accounts(BANK, CASH, untracked_money(0))
    backend.refuse_account_close(problem(409, code))

    await send("/account close bank", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Bank is your Default Account. Choose another with /account default <name> first."
    )
    assert logs.getvalue() == ""


UNTRACKED_STAYS_OPEN = "Untracked money can never be closed."


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize("text", ["/account close untracked", "/account reopen untracked"])
async def test_untracked_money_is_never_closed_so_the_backend_gets_no_write(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == UNTRACKED_STAYS_OPEN


@pytest.mark.usefixtures("four_accounts")
async def test_a_close_that_the_backend_refuses_for_untracked_money_says_so(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_account_close(problem(409, "untracked_money_restricted"))

    await send("/account close cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == UNTRACKED_STAYS_OPEN
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
async def test_an_account_that_reached_zero_after_the_refusal_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_accounts(BANK, CASH, untracked_money(0))
    backend.refuse_account_close(problem(409, "account_not_empty"))

    await send("/account close cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]


@pytest.mark.usefixtures("four_accounts")
async def test_a_closed_account_is_open_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_account_reopen(account("Revolut", 0))

    await send("/account reopen revolut", bot, backend)

    assert backend.calls == ["getDirectory", "reopenAccount"]
    assert backend.writes == [Write(None, "tg:5550001:7", str(REVOLUT["id"]))]
    [reply] = sent(telegram)
    assert reply.text == "Revolut is open again."


@pytest.mark.usefixtures("four_accounts")
async def test_closing_a_closed_account_or_reopening_an_open_one_is_no_problem(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_account_close(REVOLUT)
    backend.answer_account_reopen(CASH)

    await send("/account close revolut", bot, backend)
    await send("/account reopen cash", bot, backend)

    assert [reply.text for reply in sent(telegram)] == ["Revolut is closed.", "Cash is open again."]


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize("action", ["close", "reopen"])
async def test_an_unknown_account_to_close_or_reopen_is_a_problem_before_the_write(
    action: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/account {action} viza", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        'No Account is named "viza". The closest are Visa, Bank, Cash, and Revolut.\n\n'
        f"Usage: /account {action} <name>\n"
        f"Example: /account {action} revolut"
    )


@pytest.mark.usefixtures("four_accounts")
async def test_a_close_or_reopen_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_account_close(problem(422, "idempotency_key_reused"))
    backend.refuse_account_reopen(problem(422, "idempotency_key_reused"))

    await send("/account close cash", bot, backend)
    await send("/account reopen revolut", bot, backend)

    assert [reply.text for reply in sent(telegram)] == [BACKEND_FAILED, BACKEND_FAILED]
    assert logs.messages("WARNING") == ["A command failed", "A command failed"]


@pytest.mark.usefixtures("four_accounts")
async def test_an_account_becomes_the_default_account(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_default_account(CASH | {"is_default": True})

    await send("/account default cash", bot, backend)

    assert backend.calls == ["getDirectory", "setDefaultAccount"]
    assert backend.writes == [Write({"account_id": CASH["id"]}, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Cash is now your Default Account."


UNTRACKED_NOT_DEFAULT = "Untracked money can't be the Default Account."


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param("/account default untracked", UNTRACKED_NOT_DEFAULT, id="untracked"),
        pytest.param(
            "/account default revolut",
            "Revolut is closed. Open it again with /account reopen revolut.\n\n"
            "Usage: /account default <name>\n"
            "Example: /account default cash",
            id="closed",
        ),
        pytest.param(
            "/account default viza",
            'No Account is named "viza". The closest are Visa, Bank, Cash, and Revolut.\n\n'
            "Usage: /account default <name>\n"
            "Example: /account default cash",
            id="unknown",
        ),
    ],
)
async def test_an_account_that_cannot_be_the_default_is_a_problem_before_the_write(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("code", "reply_text"),
    [
        # The Account can close after the bot reads the directory.
        pytest.param(
            "account_closed",
            "Visa is closed. Open it again with /account reopen visa.\n\n"
            "Usage: /account default <name>\n"
            "Example: /account default cash",
            id="closed",
        ),
        pytest.param("untracked_money_restricted", UNTRACKED_NOT_DEFAULT, id="untracked"),
    ],
)
async def test_a_default_account_that_the_backend_refuses_says_what_went_wrong(
    code: str,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_default_account(problem(409, code))

    await send("/account default visa", bot, backend)

    assert backend.calls == ["getDirectory", "setDefaultAccount"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
async def test_a_default_account_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_default_account(problem(404, "not_found"))

    await send("/account default cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]


async def test_an_account_with_only_its_opening_balance_is_deleted(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    credit_card = account("Credit card", -32000)
    backend.answer_directory(BANK, credit_card, untracked_money(0))

    await send("/account delete credit-card", bot, backend)

    assert backend.calls == ["getDirectory", "deleteAccount"]
    assert backend.writes == [Write(None, "tg:5550001:7", str(credit_card["id"]))]
    [reply] = sent(telegram)
    assert reply.text == "Credit card is deleted."


UNTRACKED_STAYS = "Untracked money can never be deleted."


@pytest.mark.usefixtures("four_accounts")
@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param("/account delete untracked", UNTRACKED_STAYS, id="untracked"),
        pytest.param(
            "/account delete viza",
            'No Account is named "viza". The closest are Visa, Bank, Cash, and Revolut.\n\n'
            "Usage: /account delete <name>\n"
            "Example: /account delete credit-card",
            id="unknown",
        ),
    ],
)
async def test_an_account_that_cannot_be_deleted_is_a_problem_before_the_write(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    assert backend.writes == []
    [reply] = sent(telegram)
    assert reply.text == reply_text


@pytest.mark.parametrize(
    ("text", "code", "reply_text"),
    [
        pytest.param(
            "/account delete bank",
            "account_has_postings",
            "Bank has Transactions. Close it instead with /account close bank.",
            id="has Transactions",
        ),
        pytest.param(
            "/account delete credit-card",
            "account_has_postings",
            "Credit card has Transactions. Close it instead with /account close credit-card.",
            id="has Transactions and a name of two words",
        ),
        pytest.param(
            "/account delete revolut",
            "account_has_postings",
            "Revolut has Transactions, so it can't be deleted. It is already closed.",
            id="has Transactions and is closed",
        ),
        pytest.param(
            "/account delete cash",
            "default_account",
            "Cash is your Default Account. Choose another with /account default <name> first.",
            id="Default Account",
        ),
        pytest.param(
            "/account delete bank", "untracked_money_restricted", UNTRACKED_STAYS, id="untracked"
        ),
    ],
)
async def test_a_deletion_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    code: str,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(
        account("Cash", 0, is_default=True),
        account("Bank", 15000),
        account("Credit card", 0),
        REVOLUT,
        untracked_money(0),
    )
    backend.refuse_account_deletion(problem(409, code))

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "deleteAccount"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("four_accounts")
async def test_a_deletion_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_account_deletion(problem(404, "not_found"))

    await send("/account delete cash", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]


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
        pytest.param(
            choose_default_account, AccountDraft(action=AccountAction.DEFAULT), id="default"
        ),
        pytest.param(close_account, AccountDraft(action=AccountAction.CLOSE), id="close"),
        pytest.param(reopen_account, AccountDraft(action=AccountAction.REOPEN), id="reopen"),
        pytest.param(delete_account, AccountDraft(action=AccountAction.DELETE), id="delete"),
    ],
)
async def test_a_draft_that_lacks_a_required_argument_is_an_error_and_not_a_write(
    handler: Callable[[CommandCall[AccountDraft]], Awaitable[str]],
    draft: AccountDraft,
    bot: Bot,
    backend: FakeBackend,
) -> None:
    """The parser never gives such a draft without a problem, so this takes a bug."""
    sent_message = Message.model_validate(message(ANA))
    actor = Actor("5550001", "ana_berlin")
    usage = CommandUsage("/account", {})
    call = CommandCall(draft, sent_message, actor, utc_now, backend, bot, usage)

    with pytest.raises(ValueError, match="required argument"):
        await handler(call)

    assert backend.calls == []
