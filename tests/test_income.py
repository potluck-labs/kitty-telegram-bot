"""Whole updates with `/income` in the private chat. Ana's Default Account is Cash."""

from datetime import datetime

import httpx
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import (
    BANK,
    CASH,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    income,
    problem,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram, backend: FakeBackend) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    backend.answer_directory(CASH, BANK, REVOLUT, untracked_money(0))


async def test_an_income_goes_into_the_account_that_the_command_names(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(income(BANK, amount=240_000, note="salary november"))

    await send("/income 2400 bank note:salary november", bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    body = {
        "kind": "income",
        "amount": 240_000,
        "account_id": BANK["id"],
        "note": "salary november",
        "happened_at": SENT_AT,
    }
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Income €2,400.00 into Bank\n24 Nov 2025\nNote: salary november"


async def test_an_income_without_an_account_leaves_the_default_account_to_the_backend(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(income(CASH, amount=5000))

    await send("/income 50", bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    body = {"kind": "income", "amount": 5000, "happened_at": SENT_AT}
    assert backend.writes == [Write(body, "tg:5550001:7")]
    [reply] = sent(telegram)
    assert reply.text == "Income €50.00 into Cash\n24 Nov 2025"


async def test_an_income_on_another_day_happened_at_noon_in_the_time_zone_of_the_sender(
    bot: Bot, backend: FakeBackend
) -> None:
    await send("/income 50 on:yesterday", bot, backend)

    body = {"kind": "income", "amount": 5000, "happened_at": "2025-11-23T11:00:00Z"}
    assert backend.writes == [Write(body, "tg:5550001:7")]


async def test_the_receipt_shows_the_transaction_date_and_not_the_date_in_utc(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    # 00:30 on 1 December in Berlin.
    sent_at = "2026-11-30T23:30:00Z"
    backend.answer_transaction(income(CASH, amount=5000, happened_at=sent_at))

    await send("/income 50", bot, backend, sent_at=datetime.fromisoformat(sent_at))

    [reply] = sent(telegram)
    assert reply.text == "Income €50.00 into Cash\n1 Dec 2026"


UNTRACKED = "Income can't go into Untracked money."
NO_ACCOUNT = "Make an Account first with /account new."
USAGE = (
    "\n\nUsage: /income <amount> [account] [on:] [note:]\n"
    "Example: /income 2400 bank note:salary november"
)
REVOLUT_IS_CLOSED = f"Revolut is closed. Open it again with /account reopen revolut.{USAGE}"


@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param("/income 50 untracked", UNTRACKED, id="untracked"),
        pytest.param("/income 50 revolut", REVOLUT_IS_CLOSED, id="closed"),
        pytest.param(
            "/income 50 banc",
            f'No Account is named "banc". The closest are Bank, Cash, and Revolut.{USAGE}',
            id="unknown",
        ),
        pytest.param(
            "/income 50 on:31.02",
            'No calendar or clock has "31.02". The day comes before the month, such as 20.11.'
            f"{USAGE}",
            id="no such date",
        ),
        pytest.param(
            "/income 50 revolut on:24.11 17:01",
            "Revolut is closed. Open it again with /account reopen revolut.\n"
            '"24.11 17:01" is in the future. A date without a time means 12:00.'
            f"{USAGE}",
            id="closed and in the future",
        ),
    ],
)
async def test_an_income_with_a_problem_is_not_recorded(
    text: str, reply_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text


NOTE_TOO_LONG = f"A Note has at most 200 characters, and this one is longer.{USAGE}"


async def test_a_note_that_is_too_long_gets_the_limit_and_no_backend_request(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/income 50 bank note:{'x' * 201}", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == NOTE_TOO_LONG


async def test_an_income_from_a_user_with_no_account_says_to_make_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(untracked_money(0))

    await send("/income 2400", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == NO_ACCOUNT


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/income 50 bank",
            problem(409, "account_closed"),
            f"Bank is closed. Open it again with /account reopen bank.{USAGE}",
            id="closed",
        ),
        pytest.param(
            "/income 50",
            problem(409, "account_closed"),
            f"Cash is closed. Open it again with /account reopen cash.{USAGE}",
            id="closed default account",
        ),
        pytest.param(
            "/income 50 bank",
            problem(422, "validation_failed", {"account_id": "account_is_untracked"}),
            UNTRACKED,
            id="untracked",
        ),
        pytest.param(
            "/income 50",
            problem(422, "validation_failed", {"account_id": "no_account"}),
            NO_ACCOUNT,
            id="no account",
        ),
        pytest.param(
            "/income 50 on:today",
            problem(422, "validation_failed", {"happened_at": "happened_at_in_future"}),
            f'"today" is in the future. A date without a time means 12:00.{USAGE}',
            id="in the future",
        ),
        pytest.param(
            "/income 50 note:salary",
            problem(422, "validation_failed", {"note": "note_too_long"}),
            NOTE_TOO_LONG,
            id="note too long",
        ),
    ],
)
async def test_an_income_that_the_backend_refuses_says_what_went_wrong(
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
    "answer",
    [
        pytest.param(httpx.Response(502, text="<html>"), id="server error without a code"),
        pytest.param(problem(500, "internal_error"), id="server error with a code"),
        pytest.param(problem(409, "request_in_progress"), id="first request still running"),
        # The backend has handled a request with this key, and its answer never reached the sender.
        pytest.param(problem(422, "idempotency_key_reused"), id="key used before"),
    ],
)
async def test_an_income_that_the_backend_may_have_recorded_says_to_check_first(
    answer: httpx.Response,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    if answer.is_server_error:
        backend.break_transaction(answer)
    else:
        backend.refuse_transaction(answer)

    await send("/income 50 bank note:salary", bot, backend)

    assert backend.calls == ["getDirectory", "createTransaction"]
    [reply] = sent(telegram)
    assert reply.text == (
        "I couldn't confirm that this was recorded."
        " Check /balance or /account before you send it again."
    )
    assert logs.messages("WARNING") == ["A command failed"]
    for personal in ("salary", "Bank"):
        assert personal not in logs.getvalue()


async def test_an_income_that_fails_before_the_recording_can_be_sent_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()

    await send("/income 50 bank", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Something went wrong on our side. Please send your command again shortly."
    )


@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(problem(404, "not_found"), id="another code"),
        pytest.param(
            problem(422, "validation_failed", {"amount": "amount_not_positive"}),
            id="another field code",
        ),
        # Nobody typed a date, so only a wrong clock on our side can cause this one.
        pytest.param(
            problem(422, "validation_failed", {"happened_at": "happened_at_in_future"}),
            id="send time in the future",
        ),
    ],
)
async def test_an_income_that_fails_for_another_reason_gets_the_short_error_and_a_warning(
    refusal: httpx.Response,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_transaction(refusal)

    await send("/income 50 bank note:salary", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Something went wrong on our side. Please send your command again shortly."
    )
    assert logs.messages("WARNING") == ["A command failed"]
    for personal in ("salary", "Bank"):
        assert personal not in logs.getvalue()
