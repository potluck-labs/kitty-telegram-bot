"""Whole updates with a made-up command, for the actions and the chats that a command declares."""

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message

from tests.harness.backend import FakeBackend
from tests.harness.commands import PET
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import message, send, sent


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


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
