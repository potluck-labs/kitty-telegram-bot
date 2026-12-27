"""Whole updates with `/group` in the private chat."""

import httpx
import pytest
from aiogram import Bot
from aiogram.utils.formatting import sizeof

from tests.harness.backend import (
    CASH,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    PERSONAL_GROUP_ID,
    FakeBackend,
    Write,
    group,
    new_group,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, links
from tests.harness.updates import send, sent

pytestmark = pytest.mark.usefixtures("started_bot")

ADD_BUTTON = ("Add to a group chat", "https://t.me/kitty_test_bot?startgroup=Lk7_t-9Zp")
WITH_THE_BUTTON = (
    "\n\nTo record in a group chat, tap the button and choose the chat."
    " The button works once, for 1 hour."
)


async def test_a_new_group_gets_a_reply_with_its_join_link_and_a_button_for_a_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_new_group(new_group("Lisbon trip"))
    backend.answer_invite_code("Zx9_q-Trip")
    backend.answer_link_code("Lk7_t-9Zp")

    await send("/group new Lisbon trip", bot, backend)

    assert backend.calls == ["createGroup", "getInviteCode", "createChatLinkCode"]
    # The backend refuses one key for two different requests.
    assert backend.writes == [
        Write({"name": "Lisbon trip"}, "tg:5550001:7"),
        Write(None, "tg:5550001:7:link"),
    ]
    [reply] = sent(telegram)
    assert reply.text == (
        "Lisbon trip is ready. Share this link to invite people:"
        " https://t.me/kitty_test_bot?start=Zx9_q-Trip"
        f"{WITH_THE_BUTTON}"
    )
    assert links(reply) == [ADD_BUTTON]
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(problem(404, "not_found"), id="refusal"),
        pytest.param(problem(403, "notice_not_accepted", current_version=4), id="new notice"),
        pytest.param(problem(403, "actor_not_registered"), id="not signed up"),
    ],
)
async def test_a_new_group_without_its_link_code_names_the_command_for_a_new_button(
    refusal: httpx.Response,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_new_group(new_group("Lisbon trip"))
    backend.refuse_link_code(refusal)

    await send("/group new Lisbon trip", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Lisbon trip is ready. Share this link to invite people:"
        " https://t.me/kitty_test_bot?start=x7Kq_2-mPz\n\n"
        "To record in a group chat, send /group link."
    )
    assert reply.reply_markup is None
    assert logs.messages("WARNING") == ["The Link code of a new Group didn't load"]


# No option has a place there, so a word such as `in:` is a part of the name.
@pytest.mark.parametrize("name", ["Trip: Lisbon", "WG:Berlin", "Trip in:flat", "in:flat"])
async def test_the_name_of_a_new_group_runs_to_the_end_of_the_line(
    name: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_new_group(new_group(name))

    await send(f"/group new {name}", bot, backend)

    assert backend.writes[0] == Write({"name": name}, "tg:5550001:7")
    [reply] = sent(telegram)
    assert reply.text.startswith(f"{name} is ready.")


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/group new Personal",
            problem(422, "validation_failed", {"name": "name_reserved"}),
            "The name Personal is reserved for your Personal Group. Choose another name.",
            id="reserved",
        ),
        pytest.param(
            "/group new 🏠🏠",
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "A Group name needs a letter or digit, and at most 64 characters.",
            id="invalid",
        ),
        pytest.param(
            "/group new Lisbon trip",
            problem(409, "limit_reached", limit="user_groups"),
            "You can be in at most 50 Groups, so this one wasn't made.",
            id="limit",
        ),
    ],
)
async def test_a_new_group_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.refuse_new_group(refusal)

    await send(text, bot, backend)

    assert backend.calls == ["createGroup"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


async def test_a_new_group_without_its_invite_code_is_ready_all_the_same(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_new_group(new_group("Lisbon trip"))
    backend.refuse_invite_code(problem(404, "not_found"))

    await send("/group new Lisbon trip", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Lisbon trip is ready, but its Join link didn't load. Send /group invite to see it."
        f"{WITH_THE_BUTTON}"
    )
    assert links(reply) == [ADD_BUTTON]
    assert logs.messages("WARNING") == ["The Invite code of a new Group didn't load"]
    assert '"backend_code": "not_found"' in logs.getvalue()


# After the notice, the bot would ask for the command again, and that would make a second Group.
@pytest.mark.parametrize(
    "refusal",
    [
        pytest.param(problem(403, "notice_not_accepted", current_version=4), id="new notice"),
        pytest.param(problem(403, "actor_not_registered"), id="not signed up"),
    ],
)
async def test_a_new_group_is_ready_even_if_the_notice_blocks_its_invite_code(
    refusal: httpx.Response,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_new_group(new_group("Lisbon trip"))
    backend.refuse_invite_code(refusal)

    await send("/group new Lisbon trip", bot, backend)

    assert backend.calls == ["createGroup", "getInviteCode", "createChatLinkCode"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Lisbon trip is ready, but its Join link didn't load. Send /group invite to see it."
        f"{WITH_THE_BUTTON}"
    )
    assert links(reply) == [ADD_BUTTON]
    assert logs.messages("WARNING") == ["The Invite code of a new Group didn't load"]


# Two Groups can have the same name, so sending the command again could make a second one.
async def test_a_new_group_that_the_backend_may_have_made_asks_to_check_first(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.stop_answering()

    await send("/group new Lisbon trip", bot, backend)

    assert backend.calls == ["createGroup"]
    [reply] = sent(telegram)
    assert reply.text == (
        "I couldn't confirm that this Group was made. Check /group before you send it again."
    )
    assert logs.messages("WARNING") == ["A command failed"]


async def test_a_new_group_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.refuse_new_group(problem(400, "invalid_request"))

    await send("/group new Lisbon trip", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == "Something went wrong on our side. Please send your command again shortly."


LISBON_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}


@pytest.mark.parametrize(
    ("chat_title", "last_line"),
    [("Flatmates", "Linked chat: Flatmates"), (None, "This Group has no linked chat.")],
)
async def test_group_shows_the_members_and_the_linked_chat(
    chat_title: str | None,
    last_line: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.answer_group(group("Flat 3B", placeholders=["Dad"], chat_title=chat_title))

    await send("/group", bot, backend)

    assert backend.calls == ["getDirectory", "getGroup"]
    [reply] = sent(telegram)
    assert reply.text == (
        f"Flat 3B\n\nAna\nBen (Group owner)\nDad (Placeholder Member)\n\n{last_line}"
    )


@pytest.mark.parametrize(
    ("text", "name", "group_id"),
    [
        ("/group in:lisbon", "Lisbon trip", str(LISBON_GROUP["id"])),
        ("/group in:personal", "Personal", PERSONAL_GROUP_ID),
    ],
)
async def test_group_shows_the_group_that_in_names(
    text: str,
    name: str,
    group_id: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_group(group(name, group_id=group_id))

    await send(text, bot, backend)

    [reply] = sent(telegram)
    assert reply.text.startswith(f"{name}\n")


async def test_group_lists_the_groups_of_a_user_with_several(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/group", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text.startswith(
        "You are in more than one Group: Flat 3B and Lisbon trip."
        " Name one with in:, such as in:flat-3b.\n\n"
    )


@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
async def test_group_lists_every_group_of_a_user_with_the_most_groups(
    letter: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """A User can have 50 with the Personal Group. Telegram counts a money bag as two characters."""
    numbers = range(10, 59)
    groups = [
        FLAT_GROUP
        | {
            "id": f"01890a5d-ac96-774b-bcce-b302099a81{number}",
            "name": f"{number} {letter * 61}",
        }
        for number in numbers
    ]
    backend.answer_directory(CASH, more_groups=groups)

    await send("/group", bot, backend)

    [reply] = sent(telegram)
    assert all(f"{number} {letter}" in reply.text for number in numbers)
    assert "more." not in reply.text
    assert sizeof(reply.text) <= 4096


async def test_group_shows_a_user_with_no_group_how_to_make_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text.startswith(
        "You have no Group besides your Personal Group. Make one with /group new <name>.\n\n"
    )


async def test_group_invite_shows_the_join_link_of_the_only_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.answer_invite_code("Zx9_q-Flat")

    await send("/group invite", bot, backend)

    assert backend.calls == ["getDirectory", "getInviteCode"]
    [reply] = sent(telegram)
    assert reply.text == (
        "Share this link to invite people to Flat 3B: https://t.me/kitty_test_bot?start=Zx9_q-Flat"
    )
    assert reply.reply_markup is None
    assert logs.getvalue() == ""


async def test_group_invite_asks_a_user_with_several_groups_which_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/group invite", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == (
        "You are in more than one Group: Flat 3B and Lisbon trip."
        " Name one with in:, such as in:flat-3b.\n\n"
        "Usage: /group invite [in:]\nExample: /group invite in:flat-3b"
    )


async def test_group_invite_shows_the_join_link_of_the_group_that_in_names(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_invite_code("Zx9_q-Trip", group_id=str(LISBON_GROUP["id"]))

    await send("/group invite in:lisbon", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == (
        "Share this link to invite people to Lisbon trip:"
        " https://t.me/kitty_test_bot?start=Zx9_q-Trip"
    )


async def test_group_invite_says_that_no_one_can_join_a_personal_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.refuse_invite_code(problem(409, "personal_group_restricted"))

    await send("/group invite in:personal", bot, backend)

    assert backend.calls == ["getDirectory", "getInviteCode"]
    [reply] = sent(telegram)
    assert reply.text == "No one can join a Personal Group."
    assert logs.getvalue() == ""


# Until `new` works, the reply must not look as if it gave the Group a new code.
async def test_group_invite_new_gets_the_usage_reply_without_an_invite_code(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])

    await send("/group invite new", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text.startswith('The command has no place for "new".')
    assert reply.text.endswith("\n\nUsage: /group invite [in:]\nExample: /group invite in:flat-3b")


@pytest.mark.parametrize(
    ("text", "more_groups"),
    [
        pytest.param("/group rename Flat 3C", [FLAT_GROUP], id="only Group"),
        pytest.param("/group rename Flat 3C in:flat", [FLAT_GROUP, LISBON_GROUP], id="in:"),
    ],
)
async def test_a_rename_in_the_private_chat_is_confirmed_there(
    text: str,
    more_groups: list[dict[str, object]],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=more_groups)
    # The Group has a chat too, which hears about it through a Notification.
    backend.answer_group_rename(group("Flat 3C", chat_title="Flatmates"))

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "renameGroup"]
    assert backend.writes == [Write({"name": "Flat 3C"}, "tg:5550001:7", group_id=FLAT_GROUP_ID)]
    [reply] = sent(telegram)
    assert reply.text == "Flat 3B is now Flat 3C."
    assert logs.getvalue() == ""


async def test_a_rename_to_the_name_that_the_group_has_says_so(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.answer_group_rename(group("Flat 3B"))

    await send("/group rename Flat 3B", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == "This Group already has the name Flat 3B."


@pytest.mark.parametrize(
    ("text", "group_id", "refusal", "reply_text"),
    [
        pytest.param(
            "/group rename Home in:personal",
            PERSONAL_GROUP_ID,
            problem(409, "personal_group_restricted"),
            "A Personal Group can't be renamed.",
            id="Personal Group",
        ),
        pytest.param(
            "/group rename Personal",
            FLAT_GROUP_ID,
            problem(422, "validation_failed", {"name": "name_reserved"}),
            "The name Personal is reserved for your Personal Group. Choose another name.",
            id="reserved",
        ),
        pytest.param(
            "/group rename 🏠🏠",
            FLAT_GROUP_ID,
            problem(422, "validation_failed", {"name": "name_invalid"}),
            "A Group name needs a letter or digit, and at most 64 characters.",
            id="invalid",
        ),
    ],
)
async def test_a_rename_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    group_id: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.refuse_group_rename(refusal)

    await send(text, bot, backend)

    assert [write.group_id for write in backend.writes] == [group_id]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


# `in:` starts an option, so it can't be the name.
@pytest.mark.parametrize("text", ["/group rename", "/group rename in:flat"])
async def test_a_rename_without_a_name_gets_the_usage_reply(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        "Something is missing from the command.\n\n"
        "Usage: /group rename <name> [in:]\nExample: /group rename Flat 3C"
    )


async def test_an_action_that_does_not_work_yet_gets_the_usage_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send("/group leave", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        '"leave" is not something /group does.'
        " Its actions are new, invite, rename, and link.\n\n"
        "Usage:\n/group [in:]\n/group new <name>\n/group invite [in:]\n"
        "/group rename <name> [in:]\n/group link [in:]\n"
        "Example: /group new Lisbon trip"
    )


@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
async def test_the_largest_group_still_fits_in_one_message(
    letter: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """A Group can have 50 Members. Telegram counts a money bag as two characters."""
    placeholders = [f"{number} {letter * 61}" for number in range(10, 58)]
    backend.answer_directory(CASH, more_groups=[FLAT_GROUP])
    backend.answer_group(group("x" * 64, placeholders=placeholders, chat_title=letter * 128))

    await send("/group", bot, backend)

    [reply] = sent(telegram)
    assert sizeof(reply.text) <= 4096
    assert all(f"\n{number} {letter}" in reply.text for number in range(10, 58))
