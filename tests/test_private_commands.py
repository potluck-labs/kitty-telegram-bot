"""What the bot does with every command that works in the private chat, before its own handler."""

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from kitty_bot.accounts import add_account, rename_account, show_accounts
from kitty_bot.command_call import CommandCall
from kitty_bot.drafts import AccountAction, AccountDraft
from kitty_bot.private_commands import PrivateCommand
from tests.harness.backend import FakeBackend, problem
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons, start_up
from tests.harness.updates import assert_no_trace, message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


# One command with one action, so a later action doesn't change these tests.
COMMANDS = (PrivateCommand("account", "See your Accounts", {None: show_accounts}),)


async def test_a_command_that_names_this_bot_runs(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await start_up(bot, telegram)

    await send("/account@Kitty_Test_Bot", bot, backend, commands=COMMANDS)

    [reply] = sent(telegram)
    assert reply.text.startswith("Bank €150.00")


async def test_a_handler_gets_an_idempotency_key_made_from_the_chat_and_the_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    async def show_key(call: CommandCall[AccountDraft]) -> str:
        return call.idempotency_key

    command = PrivateCommand("account", "See your Accounts", {None: show_key})

    await send("/account", bot, backend, commands=(command,))

    [reply] = sent(telegram)
    assert reply.text == "tg:5550001:7"


@pytest.mark.parametrize("text", ["/timezone lisbon", "/accounts", "our /account", "37 lidl"])
async def test_a_message_with_no_command_that_works_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, commands=COMMANDS)

    assert_no_trace(telegram, backend, logs)


async def test_an_unknown_action_gets_the_actions_that_work_and_no_backend_request(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    handlers = {
        None: show_accounts,
        AccountAction.NEW: add_account,
        AccountAction.RENAME: rename_account,
    }
    command = PrivateCommand("account", "See your Accounts", handlers)

    await send("/account bank", bot, backend, commands=(command,))

    [reply] = sent(telegram)
    assert reply.text == (
        '"bank" is not something /account does. Its actions are new and rename.\n\n'
        "Usage:\n"
        "/account\n"
        "/account new <name> [opening balance]\n"
        "/account rename <name> <new name>\n"
        "Example: /account new bank 150"
    )
    assert backend.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize("text", ["/account close bank", "/account close"])
async def test_an_action_that_does_not_work_yet_says_so(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, commands=COMMANDS)

    [reply] = sent(telegram)
    assert reply.text == "/account close doesn't work yet."
    assert backend.calls == []


async def test_a_command_from_an_unknown_person_shows_the_notice(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_accounts(problem(403, "actor_not_registered"))
    backend.answer_privacy_notice(3, "Kitty keeps your name.")

    await send("/account", bot, backend, commands=COMMANDS)

    assert backend.calls == ["listAccounts", "getPrivacyNotice"]
    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "sign_up_command:3")]


async def test_a_command_from_a_user_who_must_accept_a_new_notice_shows_it(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_accounts(problem(403, "notice_not_accepted", current_version=4))
    backend.answer_privacy_notice(4, "Kitty keeps your name.")

    await send("/account", bot, backend, commands=COMMANDS)

    [notice] = sent(telegram)
    assert buttons(notice) == [("I agree", "accept_notice:4")]


async def test_a_command_that_the_backend_fails_gets_a_short_error_and_a_warning(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.refuse_accounts(problem(400, "invalid_request"))

    await send("/account", bot, backend, commands=COMMANDS)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send your command again shortly."
    assert logs.messages("WARNING") == ["A command failed"]
    assert '"backend_code": "invalid_request"' in logs.getvalue()
    for personal in ("5550001", "Ana", "ana_berlin"):
        assert personal not in logs.getvalue()
