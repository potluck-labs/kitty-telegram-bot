"""Whole updates with `/group unlink`, in the linked chat and in the private chat."""

import httpx
import pytest
from aiogram import Bot

from tests.harness.backend import (
    CHAT_ID,
    FLAT_GROUP,
    LISBON_GROUP,
    PERSONAL_GROUP_ID,
    FakeBackend,
    Write,
    chat_link,
    group,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import TELEGRAM_GROUP, send, sent, sent_to_group

pytestmark = pytest.mark.usefixtures("started_bot")


@pytest.fixture
def flat_chat(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B, where Ana is a Member."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])


# The Notification to the chat is the confirmation, so a reply would say the same thing twice.
@pytest.mark.usefixtures("flat_chat")
@pytest.mark.parametrize("text", ["/group unlink", "/group@kitty_test_bot unlink in:flat3b"])
async def test_an_unlink_in_the_linked_chat_gets_no_reply(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "unlinkChat"]
    assert backend.writes == [Write(None, "tg:-1001234567890:7", chat_id=CHAT_ID)]
    assert telegram.calls == []
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "more_groups"),
    [
        pytest.param("/group unlink", [FLAT_GROUP], id="only Group"),
        pytest.param("/group unlink in:flat", [FLAT_GROUP, LISBON_GROUP], id="in:"),
    ],
)
async def test_an_unlink_in_the_private_chat_is_confirmed_there(
    text: str,
    more_groups: list[dict[str, object]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=more_groups)
    backend.answer_group(group("Flat 3B", chat_title="Flatmates"))

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "getGroup", "unlinkChat"]
    assert backend.writes == [Write(None, "tg:5550001:7", chat_id=CHAT_ID)]
    [reply] = sent(telegram)
    assert reply.text == (
        "The chat Flatmates is no longer linked to Flat 3B. The Group and its Transactions stay."
    )
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "group_id", "reply_text"),
    [
        ("/group unlink in:lisbon", str(LISBON_GROUP["id"]), "Lisbon trip has no chat to unlink."),
        ("/group unlink in:personal", PERSONAL_GROUP_ID, "Personal has no chat to unlink."),
    ],
)
async def test_a_group_with_no_chat_has_nothing_to_unlink(
    text: str,
    group_id: str,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_group(group("Lisbon trip", group_id=group_id))

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "getGroup"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


REFUSALS = pytest.mark.parametrize(
    ("refusal", "reply_text", "warnings"),
    [
        pytest.param(
            problem(403, "not_permitted"),
            "Only a Member of the Group can unlink its chat.",
            [],
            id="not a Member",
        ),
        pytest.param(
            problem(404, "chat_not_linked"),
            "Flat 3B has no chat to unlink.",
            [],
            id="link that is gone",
        ),
        pytest.param(
            problem(422, "idempotency_key_reused"),
            "Something went wrong on our side. Please send your command again shortly.",
            ["A command failed"],
            id="any other",
        ),
    ],
)


@REFUSALS
@pytest.mark.usefixtures("flat_chat")
async def test_an_unlink_that_the_backend_refuses_gets_a_reply_in_the_chat(
    refusal: httpx.Response,
    reply_text: str,
    warnings: list[str],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_unlink(refusal)

    await send("/group unlink", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "unlinkChat"]
    assert sent_to_group(telegram).text == reply_text
    assert logs.messages("WARNING") == warnings


@REFUSALS
async def test_an_unlink_that_the_backend_refuses_gets_a_reply_in_the_private_chat(
    refusal: httpx.Response,
    reply_text: str,
    warnings: list[str],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.answer_group(group("Flat 3B", chat_title="Flatmates"))
    backend.refuse_unlink(refusal)

    await send("/group unlink", bot, backend)

    assert backend.calls == ["getDirectory", "getGroup", "unlinkChat"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.messages("WARNING") == warnings


async def test_a_user_who_is_not_a_member_unlinks_nothing_in_the_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[LISBON_GROUP])

    await send("/group unlink", bot, backend, TELEGRAM_GROUP)

    assert backend.writes == []
    assert sent_to_group(telegram).text == (
        "You aren't a Member of this Group. Ask a Member for the Join button."
    )
    assert logs.getvalue() == ""


async def test_an_unlink_in_a_chat_with_no_link_says_that_it_has_no_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send("/group unlink", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    assert sent_to_group(telegram).text.startswith("This chat has no Group yet.")
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("flat_chat")
async def test_the_chat_of_another_group_is_not_unlinked_from_a_group_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group unlink in:lisbon", bot, backend, TELEGRAM_GROUP)

    assert backend.writes == []
    assert sent_to_group(telegram).text == (
        '"lisbon" is not the Group of this chat. Here you can manage only Flat 3B.'
        " For another Group, send the command in our private chat.\n\n"
        "Usage: /group@kitty_test_bot unlink [in:]\n"
        "Example: /group@kitty_test_bot unlink in:flat-3b"
    )
