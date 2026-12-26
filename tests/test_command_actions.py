"""Whole updates with a made-up command, for the actions and the chats that a command declares."""

from dataclasses import replace

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update

from kitty_bot.command_list import Chats
from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.commands import PET
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, start_up
from tests.harness.updates import (
    ANA,
    TELEGRAM_GROUP,
    assert_no_trace,
    message,
    send,
    sent,
)


@pytest.fixture(autouse=True)
async def started_bot(bot: Bot, telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))
    await start_up(bot, telegram)


def sent_to_group(telegram: FakeTelegram) -> SendMessage:
    """The one thing the bot did: a reply to the command in the group chat."""
    [reply] = telegram.calls
    assert isinstance(reply, SendMessage)
    assert reply.chat_id == TELEGRAM_GROUP["id"]
    assert reply.reply_parameters is not None
    assert reply.reply_parameters.message_id == 7
    return reply


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("/pet", "You have two pets."),
        ("/pet adopt Tom", "Tom is yours."),
        ("/pet FEED Tom", "Tom is full."),
    ],
)
async def test_each_action_has_its_own_handler(
    text: str, answer: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, commands=(PET,))

    [reply] = sent(telegram)
    assert reply.text == answer


async def test_an_action_that_the_command_does_not_have_gets_a_reply_that_lists_the_actions(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/pet wash Tom", bot, backend, commands=(PET,))

    [reply] = sent(telegram)
    assert reply.text == (
        '"wash" is not something /pet does. Its actions are adopt and feed.\n\n'
        "Usage:\n/pet\n/pet adopt <name>\n/pet feed <name>\n"
        "Example: /pet adopt tom"
    )


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("/pet@kitty_test_bot feed Tom", "Tom is full."),
        ("/pet feed Tom", "Tom is full."),
        ("/pet@kitty_test_bot vet", "The vet is open."),
    ],
)
async def test_an_action_that_works_in_group_chats_answers_there(
    text: str, answer: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, commands=(PET,))

    assert sent_to_group(telegram).text == answer


# The bot says nothing in the group about what is wrong with a command for the private chat.
@pytest.mark.parametrize("text", ["/pet", "/pet@kitty_test_bot adopt Tom", "/pet adopt"])
async def test_an_action_for_the_private_chat_gets_a_button_to_it_in_a_group_chat(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, commands=(PET,))

    reply = sent_to_group(telegram)
    assert reply.text == "This command works only in our private chat. Nothing was recorded."
    assert reply.reply_markup == InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Open private chat", url="https://t.me/kitty_test_bot")]
        ]
    )


async def test_an_action_for_group_chats_says_so_in_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/pet vet", bot, backend, commands=(PET,))

    [reply] = sent(telegram)
    assert reply.text == "This command works only in a group chat."


@pytest.mark.parametrize("text", ["/pet wash Tom", "/pet@Kitty_Test_Bot wash Tom"])
async def test_a_usage_reply_in_a_group_chat_names_the_bot_and_the_actions_that_work_there(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, commands=(PET,))

    assert sent_to_group(telegram).text == (
        '"wash" is not something /pet@kitty_test_bot does. Its actions are feed and vet.\n\n'
        "Usage:\n/pet@kitty_test_bot feed <name>\n/pet@kitty_test_bot vet\n"
        "Example: /pet@kitty_test_bot feed tom"
    )


async def test_an_unknown_action_when_only_the_bare_command_works_in_a_group_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    show = replace(PET.actions[None], works_in=Chats.BOTH)
    command = replace(PET, actions={None: show, "adopt": PET.actions["adopt"]})

    await send("/pet wash Tom", bot, backend, TELEGRAM_GROUP, commands=(command,))

    assert sent_to_group(telegram).text == (
        '"wash" is not something /pet@kitty_test_bot does.\n\n'
        "Usage: /pet@kitty_test_bot\nExample: /pet@kitty_test_bot"
    )


@pytest.mark.parametrize("problem", ["", " nobody"], ids=["the parser's", "the handler's"])
async def test_only_a_group_chat_gets_the_name_of_the_bot_in_a_usage_reply(
    problem: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/pet@kitty_test_bot feed{problem}", bot, backend, commands=(PET,))
    [in_private_chat] = sent(telegram)
    telegram.calls.clear()
    await send(f"/pet feed{problem}", bot, backend, TELEGRAM_GROUP, commands=(PET,))
    in_group_chat = sent_to_group(telegram)

    assert in_private_chat.text.endswith("\n\nUsage: /pet feed <name>\nExample: /pet feed tom")
    assert in_group_chat.text.endswith(
        "\n\nUsage: /pet@kitty_test_bot feed <name>\nExample: /pet@kitty_test_bot feed tom"
    )


@pytest.mark.parametrize(
    "text", ["37 lidl", "our /pet feed Tom", "/pets", "/roll@kitty_test_bot", "/pet@other_bot"]
)
async def test_any_other_message_in_a_group_chat_leaves_no_trace(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP, commands=(PET,))

    assert_no_trace(telegram, backend, logs)


async def test_an_edited_command_in_a_group_chat_gets_a_reply_if_the_command_does(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    edited = message(ANA, TELEGRAM_GROUP, "/pet feed Tom") | {"edit_date": 1764000001}
    dispatcher = build_dispatcher(frozenset({5550001}), backend, commands=(PET,))

    await dispatcher.feed_update(
        bot, Update.model_validate({"update_id": 1, "edited_message": edited})
    )

    assert sent_to_group(telegram).text.startswith("Editing a sent command changes nothing.")
