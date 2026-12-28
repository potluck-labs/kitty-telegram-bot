"""Whole updates with `/group` in a group chat, which is about the Group of that chat.

`test_group_chat_rules.py` has the test of `/group` from an anonymous admin.
"""

import httpx
import pytest
from aiogram import Bot
from aiogram.types import Update

from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import (
    ANAS_FLAT_MEMBER_ID,
    BENS_FLAT_MEMBER_ID,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    FakeBackend,
    Write,
    chat_link,
    group,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import (
    ANA,
    TELEGRAM_GROUP,
    assert_no_trace,
    assert_points_to_private_chat,
    message,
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
        "/group@kitty_test_bot rename <name> [in:]\n/group@kitty_test_bot unlink [in:]\n"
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


# The Notification to the chat is the confirmation, so a reply would say the same thing twice.
@pytest.mark.usefixtures("flat_chat")
@pytest.mark.parametrize(
    "text",
    ["/group rename Flat 3C", "/group@kitty_test_bot rename Flat  3C in:flat3b"],
    ids=["without in:", "with in:"],
)
async def test_a_rename_of_the_group_of_the_chat_gets_no_reply(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_group_rename(ANAS_FLAT | {"name": "Flat 3C"})

    await send(text, bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "renameGroup"]
    assert backend.writes == [
        Write({"name": "Flat 3C"}, "tg:-1001234567890:7", group_id=FLAT_GROUP_ID)
    ]
    assert telegram.calls == []
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("flat_chat")
async def test_a_rename_to_the_name_that_the_group_has_says_so(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    """The backend writes no Notification for it, so without a reply the chat would hear nothing."""
    backend.answer_group_rename(ANAS_FLAT)

    await send("/group rename Flat 3B", bot, backend, TELEGRAM_GROUP)

    assert sent_to_group(telegram).text == "This Group already has the name Flat 3B."
    assert logs.getvalue() == ""


@pytest.mark.usefixtures("flat_chat")
@pytest.mark.parametrize(
    ("refusal", "reply_text"),
    [
        pytest.param(
            problem(422, "validation_failed", {"name": "name_reserved"}),
            "The name Personal is reserved for your Personal Group. Choose another name.",
            id="reserved",
        ),
        pytest.param(
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "A Group name needs a letter or digit, and at most 64 characters.",
            id="invalid",
        ),
        pytest.param(
            problem(409, "personal_group_restricted"),
            "A Personal Group can't be renamed.",
            id="Personal Group",
        ),
        pytest.param(
            problem(404, "not_found"),
            "Something went wrong on our side. Please send your command again shortly.",
            id="any other",
        ),
    ],
)
async def test_a_rename_that_the_backend_refuses_gets_a_reply_in_the_chat(
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.refuse_group_rename(refusal)

    await send("/group rename Flat 3C", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "renameGroup"]
    assert sent_to_group(telegram).text == reply_text


@pytest.mark.usefixtures("flat_chat")
async def test_a_rename_of_another_group_is_refused_in_a_group_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group rename Home in:personal", bot, backend, TELEGRAM_GROUP)

    assert backend.writes == []
    assert sent_to_group(telegram).text == (
        '"personal" is not the Group of this chat. Here you can manage only Flat 3B.'
        " For another Group, send the command in our private chat.\n\n"
        "Usage: /group@kitty_test_bot rename <name> [in:]\n"
        "Example: /group@kitty_test_bot rename Flat 3C"
    )


async def test_a_rename_without_a_name_gets_the_usage_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group@kitty_test_bot rename", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == []
    assert sent_to_group(telegram).text == (
        "Something is missing from the command.\n\n"
        "Usage: /group@kitty_test_bot rename <name> [in:]\n"
        "Example: /group@kitty_test_bot rename Flat 3C"
    )


@pytest.mark.usefixtures("flat_chat")
async def test_a_new_title_of_the_chat_does_not_rename_the_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    title = "Flat 3C 🎄"
    raw = message(ANA, TELEGRAM_GROUP | {"title": title}) | {"new_chat_title": title}
    del raw["text"]
    dispatcher = build_dispatcher(frozenset({5550001}), backend)

    await dispatcher.feed_update(bot, Update.model_validate({"update_id": 1, "message": raw}))

    assert_no_trace(telegram, backend, logs)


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
        '"leave" is not something /group@kitty_test_bot does.'
        " Its actions are invite, rename, and unlink.\n\n"
        "Usage:\n/group@kitty_test_bot [in:]\n/group@kitty_test_bot invite [in:]\n"
        "/group@kitty_test_bot rename <name> [in:]\n/group@kitty_test_bot unlink [in:]\n"
        "Example: /group@kitty_test_bot invite in:flat-3b"
    )
