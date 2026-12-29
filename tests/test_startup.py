"""The checks the bot runs before it starts polling, and what it does when they fail."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace

import pytest
from aiogram import Bot
from aiogram.exceptions import ClientDecodeError, TelegramNetworkError
from aiogram.methods import GetMe, GetUpdates, SendMessage, SetMyCommands
from aiogram.types import Message

from kitty_bot.app import run
from kitty_bot.command_list import COMMANDS, Action, Chats, Command
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.commands import PET, parse_pet, show_pets
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, bot_user
from tests.harness.updates import message, send, sent


async def start_and_stop(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    commands: Sequence[Command] = COMMANDS,
) -> int:
    """Run the bot until it has polled Telegram once, or until it stops on its own."""
    dispatcher = build_dispatcher(frozenset(), backend, commands=commands)
    running = asyncio.create_task(run(bot, dispatcher, backend))
    polled = asyncio.create_task(telegram.polled.wait())
    async with asyncio.timeout(5):
        await asyncio.wait({running, polled}, return_when=asyncio.FIRST_COMPLETED)
        if polled.done() and not running.done():
            await dispatcher.stop_polling()
        polled.cancel()
        return await running


def menus(telegram: FakeTelegram) -> dict[str, list[tuple[str, str]]]:
    """The commands and descriptions that the bot set for each scope."""
    calls = [call for call in telegram.calls if isinstance(call, SetMyCommands)]
    scopes = [call.scope.type if call.scope else "default" for call in calls]
    assert len(set(scopes)) == len(scopes)
    return {
        scope: [(command.command, command.description) for command in call.commands]
        for scope, call in zip(scopes, calls, strict=True)
    }


async def test_privacy_mode_off_stops_the_bot(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    telegram.answer(GetMe, bot_user(can_read_all_group_messages=True))

    exit_code = await start_and_stop(bot, telegram, backend)

    assert exit_code != 0
    assert [type(call) for call in telegram.calls] == [GetMe]
    assert backend.calls == []
    [reason] = logs.messages("ERROR")
    assert "privacy mode" in reason


async def test_the_bot_polls_when_its_contract_equals_the_backends(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    exit_code = await start_and_stop(bot, telegram, backend)

    assert exit_code == 0
    assert [type(call) for call in telegram.calls] == [
        GetMe,
        SetMyCommands,
        SetMyCommands,
        GetUpdates,
    ]
    assert backend.calls == ["getHealth", "leaseNotifications"]
    assert {line["level"] for line in logs.lines()} == {"INFO"}


ABOUT_GROUP = "See, make, or change a Group, invite people to it, and link or unlink its chat"


async def test_the_menu_of_group_chats_lists_only_the_commands_that_work_there(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await start_and_stop(bot, telegram, backend)

    assert menus(telegram) == {
        "all_private_chats": [
            ("expense", "Record money that you spent"),
            ("transfer", "Record money moved between two of your Accounts"),
            ("income", "Record money that enters an Account from outside"),
            ("loan", "Record money that you lent or borrowed"),
            ("settle", "Record money that you or another Member paid back"),
            ("account", "See your Accounts, add one, or change one"),
            ("balance", "See who owes whom"),
            ("group", ABOUT_GROUP),
            ("member", "See the Members of a Group, add a Placeholder Member, or rename a Member"),
            ("timezone", "See or change your time zone"),
        ],
        "all_group_chats": [
            ("expense", "Record money that you spent"),
            ("loan", "Record money that you lent or borrowed"),
            ("settle", "Record money that you or another Member paid back"),
            ("balance", "See who owes whom"),
            ("group", ABOUT_GROUP),
            ("member", "See the Members of a Group, add a Placeholder Member, or rename a Member"),
        ],
    }


async def test_each_menu_lists_the_commands_that_do_something_in_its_chats(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    private_only = Command("nap", "Take a nap", parse_pet, {None: Action(show_pets)})
    group_only = replace(private_only, name="party", description="Start one", works_in=Chats.GROUP)

    await start_and_stop(bot, telegram, backend, commands=(private_only, PET, group_only))

    # `/pet` is in both, because some of its actions work in each.
    pet = ("pet", "See your pets, adopt one, or feed one")
    assert menus(telegram) == {
        "all_private_chats": [("nap", "Take a nap"), pet],
        "all_group_chats": [pet, ("party", "Start one")],
    }


async def test_the_reply_to_start_lists_the_same_commands_as_the_private_chat_menu(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    await start_and_stop(bot, telegram, backend)
    menu = menus(telegram)["all_private_chats"]
    telegram.calls.clear()

    await send("/start", bot, backend)

    [reply] = sent(telegram)
    listed = [line for line in reply.text.splitlines() if line.startswith("/")]
    assert listed == [f"/{name} - {description}" for name, description in menu]


async def test_polling_asks_for_each_kind_of_update_that_the_bot_acts_on(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await start_and_stop(bot, telegram, backend)

    [poll] = [call for call in telegram.calls if isinstance(call, GetUpdates)]
    assert poll.allowed_updates is not None
    assert set(poll.allowed_updates) == {
        "message",
        "edited_message",
        "callback_query",
        "my_chat_member",
    }


async def test_an_older_backend_contract_logs_a_warning(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_health("0.99.0")

    assert await start_and_stop(bot, telegram, backend) == 0

    [warning] = [line for line in logs.lines() if line["level"] == "WARNING"]
    assert warning["backend_version"] == "0.99.0"


async def test_a_newer_backend_contract_logs_no_warning(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_health("99.0.0")

    assert await start_and_stop(bot, telegram, backend) == 0

    assert logs.messages("WARNING") == []


async def test_a_backend_that_does_not_answer_logs_a_warning_and_the_bot_starts(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.stop_answering()

    assert await start_and_stop(bot, telegram, backend) == 0

    assert GetUpdates in [type(call) for call in telegram.calls]
    # The first pull of Notifications fails too.
    [warning, _] = logs.messages("WARNING")
    assert warning == "The backend gave no usable answer to GET /health"


async def test_a_backend_without_its_database_logs_a_warning_and_the_bot_starts(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_health("99.0.0", ok=False)

    assert await start_and_stop(bot, telegram, backend) == 0

    assert GetUpdates in [type(call) for call in telegram.calls]
    assert len(logs.messages("WARNING")) == 1


async def test_a_refused_menu_logs_a_warning_and_the_bot_starts(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    telegram.refuse(SetMyCommands, "Bad Request: BOT_COMMAND_INVALID")

    assert await start_and_stop(bot, telegram, backend) == 0

    assert GetUpdates in [type(call) for call in telegram.calls]
    assert logs.messages("WARNING") == ["The bot couldn't set the command menus"]
    assert logs.messages("ERROR") == []


@pytest.mark.parametrize(
    "error",
    [
        TelegramNetworkError(SetMyCommands(commands=[]), "Request timeout error"),
        # A proxy in front of Telegram can answer with a page of HTML.
        ClientDecodeError("Failed to decode object", ValueError("no JSON"), "<html>"),
    ],
    ids=["no answer", "unreadable answer"],
)
async def test_a_menu_call_without_a_usable_answer_logs_a_warning_and_the_bot_starts(
    error: Exception, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    telegram.fail(SetMyCommands, error)

    assert await start_and_stop(bot, telegram, backend) == 0

    assert GetUpdates in [type(call) for call in telegram.calls]
    assert logs.messages("WARNING") == ["The bot couldn't set the command menus"]


async def test_the_startup_logs_hold_no_telegram_id_username_or_first_name(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await start_and_stop(bot, telegram, backend)

    for personal in ("4200000042", "kitty_test_bot", "Kitty test bot"):
        assert personal not in logs.getvalue()
