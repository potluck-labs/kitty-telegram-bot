"""Whole updates with `/group` in a group chat, which is about the Group of that chat.

`test_group_chat_rules.py` has the test of `/group` from an anonymous admin.
"""

import httpx
import pytest
from aiogram import Bot

from tests.harness.backend import (
    ANAS_FLAT_MEMBER_ID,
    BENS_FLAT_MEMBER_ID,
    FLAT_GROUP,
    FakeBackend,
    chat_link,
    group,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    TELEGRAM_GROUP,
    assert_points_to_private_chat,
    send,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

CARAS_FLAT_MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8063"
# Ana made this Group, and Ben and Cara joined it.
ANAS_FLAT = group("Flat 3B", chat_title="Flat 3B") | {
    "owner_member_id": ANAS_FLAT_MEMBER_ID,
    "members": [
        {"id": ANAS_FLAT_MEMBER_ID, "name": "Ana", "is_placeholder": False},
        {"id": BENS_FLAT_MEMBER_ID, "name": "Ben", "is_placeholder": False},
        {"id": CARAS_FLAT_MEMBER_ID, "name": "Cara", "is_placeholder": False},
    ],
}
SHOWN_FLAT = "Flat 3B\n\nAna (Group owner)\nBen\nCara\n\nLinked chat: Flat 3B"


@pytest.fixture
def flat_chat(backend: FakeBackend) -> None:
    """Link the chat to Flat 3B, where Ana is a Member."""
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.answer_group(ANAS_FLAT)


@pytest.mark.usefixtures("flat_chat")
@pytest.mark.parametrize("kind", ["group", "supergroup"])
async def test_group_shows_the_group_that_the_chat_is_linked_to(
    kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send("/group@kitty_test_bot", bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert backend.calls == ["getChat", "getDirectory", "getGroup"]
    reply = sent_to_group(telegram)
    assert reply.text == SHOWN_FLAT
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_group_in_a_chat_with_no_link_shows_how_to_get_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send("/group@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    assert sent_to_group(telegram).text == (
        "This chat has no Group yet. Send /start@kitty_test_bot to make a new one."
        " To use a Group that you have, send /group link in our private chat."
    )
    assert logs.getvalue() == ""


# With `in:`, the reply must not say that the chat has another Group, or which one.
@pytest.mark.parametrize("text", ["/group@kitty_test_bot", "/group in:flat3b", "/group in:lisbon"])
async def test_group_shows_nothing_about_the_group_to_a_user_who_is_not_a_member(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    reply = sent_to_group(telegram)
    assert reply.text == "You aren't a Member of this Group. Ask a Member for the Join button."
    assert logs.getvalue() == ""


LISBON_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}
FLAT = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8071", "name": "Flat"}
SAME_NAME = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8072", "name": "flat 3b"}


@pytest.mark.parametrize(
    ("typed", "more_groups"),
    [
        pytest.param("flat3b", [LISBON_GROUP], id="name"),
        pytest.param("Flat 3B", [LISBON_GROUP], id="name with a space"),
        pytest.param("flat", [LISBON_GROUP], id="prefix"),
        pytest.param("flat3b", [SAME_NAME], id="two Groups with that name"),
    ],
)
@pytest.mark.usefixtures("flat_chat")
async def test_in_with_the_name_of_the_linked_group_shows_it(
    typed: str,
    more_groups: list[dict[str, object]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(more_groups=[*more_groups, FLAT_GROUP])

    await send(f"/group@kitty_test_bot in:{typed}", bot, backend, TELEGRAM_GROUP)

    assert sent_to_group(telegram).text == SHOWN_FLAT


# The reply is the same whether the sender is in such a Group or not, because the chat reads it.
@pytest.mark.parametrize(
    ("typed", "more_groups"),
    [
        pytest.param("lisbon", [LISBON_GROUP], id="another Group of the sender"),
        pytest.param("lisbon", [], id="no Group of the sender"),
        pytest.param("personal", [], id="Personal Group"),
        pytest.param("flat", [FLAT], id="a Group whose whole name is a prefix of the linked one"),
    ],
)
@pytest.mark.usefixtures("flat_chat")
async def test_in_with_another_name_points_to_the_private_chat(
    typed: str,
    more_groups: list[dict[str, object]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[*more_groups, FLAT_GROUP])

    await send(f"/group@kitty_test_bot in:{typed}", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == (
        f'"{typed}" is not the Group of this chat. Here you can manage only Flat 3B.'
        " For another Group, send the command in our private chat.\n\n"
        "Usage:\n/group@kitty_test_bot [in:]\n/group@kitty_test_bot invite [in:]\n"
        "Example: /group@kitty_test_bot invite in:flat-3b"
    )
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("refusal", "text", "label"),
    [
        pytest.param(
            problem(403, "actor_not_registered"),
            "You need to sign up before you can use Kitty here. Open our private chat and send"
            " /start. Then send your command here again.",
            "Sign up first",
            id="not signed up",
        ),
        pytest.param(
            problem(403, "notice_not_accepted", current_version=4),
            "Kitty has a new privacy notice. Open our private chat and send /start to read it."
            " When you have agreed to it, send your command here again.",
            "Open private chat",
            id="new notice",
        ),
    ],
)
async def test_group_from_a_sender_who_must_agree_first_points_to_the_private_chat(
    refusal: httpx.Response,
    text: str,
    label: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_chat(refusal)

    await send("/group@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat"]
    reply = sent_to_group(telegram)
    assert reply.text == text
    assert links(reply) == [(label, "https://t.me/kitty_test_bot")]


# Everyone in the chat reads the reply, so only a button holds the Join link there.
async def test_group_invite_posts_the_join_button_of_the_linked_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_invite_code("Zx9_q-Flat")

    await send("/group@kitty_test_bot invite", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "getInviteCode"]
    reply = sent_to_group(telegram)
    assert reply.text == "To join Flat 3B, tap the button."
    assert links(reply) == [("Join", "https://t.me/kitty_test_bot?start=Zx9_q-Flat")]
    assert logs.getvalue() == ""


async def test_group_invite_gives_no_code_to_a_user_who_is_not_a_member(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[LISBON_GROUP])

    await send("/group@kitty_test_bot invite", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    reply = sent_to_group(telegram)
    assert reply.text == "You aren't a Member of this Group. Ask a Member for the Join button."
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_group_invite_new_in_a_group_chat_gets_the_usage_reply_without_an_invite_code(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP])

    await send("/group@kitty_test_bot invite new", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    reply = sent_to_group(telegram)
    assert reply.text.startswith('The command has no place for "new".')
    assert reply.text.endswith(
        "\n\nUsage: /group@kitty_test_bot invite [in:]"
        "\nExample: /group@kitty_test_bot invite in:flat-3b"
    )
    assert reply.reply_markup is None


async def test_group_new_in_a_group_chat_points_to_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group new Trip", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    assert_points_to_private_chat(sent_to_group(telegram))


async def test_an_action_that_does_not_work_yet_gets_the_usage_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group@kitty_test_bot leave", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    assert sent_to_group(telegram).text == (
        '"leave" is not something /group@kitty_test_bot does. Its action is invite.\n\n'
        "Usage:\n/group@kitty_test_bot [in:]\n/group@kitty_test_bot invite [in:]\n"
        "Example: /group@kitty_test_bot invite in:flat-3b"
    )
