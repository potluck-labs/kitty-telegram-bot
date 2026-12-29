"""Whole updates with `/member` in both chat types."""

from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.utils.formatting import sizeof

from tests.harness.backend import (
    ANAS_MEMBER_ID,
    BENS_FLAT_MEMBER_ID,
    FLAT_GROUP,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    PERSONAL_GROUP_ID,
    FakeBackend,
    Write,
    chat_link,
    flat_group,
    group_member,
    placeholder_id,
    problem,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram
from tests.harness.updates import (
    ANA,
    BEN,
    CARA,
    TELEGRAM_GROUP,
    send,
    sent,
    sent_to_group,
)

pytestmark = pytest.mark.usefixtures("started_bot")

RESERVED = "The name me and names that start with @ are reserved. Choose another name."
INVALID = "A Member name needs a letter or digit, and at most 64 characters."
FULL = "Flat 3B is full. A Group can have at most 50 Members, Placeholder Members included."
NO_PLACEHOLDERS = "A Personal Group has no Placeholder Members."
BACKEND_FAILED = "Something went wrong on our side. Please send your command again shortly."
SHOWN_FLAT = "Flat 3B\n\nAna\nBen\nCara\nDad (Placeholder Member)"


async def test_member_lists_the_members_of_the_only_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(more_groups=[flat_group(placeholders=["Dad"])])

    await send("/member", bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == SHOWN_FLAT
    assert logs.getvalue() == ""


async def test_member_in_a_group_chat_lists_the_members_of_its_group(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[LISBON_GROUP, flat_group(placeholders=["Dad"])])

    await send("/member@kitty_test_bot", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == SHOWN_FLAT
    assert logs.getvalue() == ""


async def test_member_asks_a_user_with_several_groups_which_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/member", bot, backend)

    [reply] = sent(telegram)
    assert reply.text.startswith(
        "You are in more than one Group: Flat 3B and Lisbon trip."
        " Name one with in:, such as in:flat-3b.\n\n"
    )


async def test_member_lists_the_members_of_the_group_that_in_names(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])

    await send("/member in:lisbon", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == "Lisbon trip\n\nAna\nBen"


@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
async def test_the_longest_list_of_members_still_fits_in_one_message(
    letter: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    """A Group can have 50 Members. Telegram counts a money bag as two characters."""
    numbers = range(10, 57)
    placeholders = [f"{number} {letter * 61}" for number in numbers]
    backend.answer_directory(more_groups=[flat_group(placeholders=placeholders)])

    await send("/member", bot, backend)

    [reply] = sent(telegram)
    assert sizeof(reply.text) <= 4096
    assert all(f"\n{number} {letter}" in reply.text for number in numbers)


LISBON_CHAT = chat_link("Lisbon trip", str(LISBON_GROUP["id"]))


async def test_a_placeholder_member_is_added_to_the_group_of_the_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(LISBON_CHAT)
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_new_placeholder("Dad")

    await send("/member add Dad", bot, backend, TELEGRAM_GROUP)

    assert backend.calls == ["getChat", "getDirectory", "addPlaceholderMember"]
    assert backend.writes == [
        Write({"name": "Dad"}, "tg:-1001234567890:7", group_id=str(LISBON_GROUP["id"]))
    ]
    assert sent_to_group(telegram).text == "Dad is now a Placeholder Member of Lisbon trip."
    assert logs.getvalue() == ""


async def test_the_name_of_a_placeholder_member_runs_to_the_next_key(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP, LISBON_GROUP])
    backend.answer_new_placeholder("Uncle Tom")

    await send("/member add Uncle  Tom in:flat", bot, backend)

    assert backend.writes == [Write({"name": "Uncle Tom"}, "tg:5550001:7", group_id=FLAT_GROUP_ID)]
    [reply] = sent(telegram)
    assert reply.text == "Uncle Tom is now a Placeholder Member of Flat 3B."


async def test_a_group_with_49_members_takes_the_50th(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    # Ana, Ben, and Cara are there too.
    placeholders = [f"P{number}" for number in range(46)]
    backend.answer_directory(more_groups=[flat_group(placeholders=placeholders)])
    backend.answer_new_placeholder("Dad")

    await send("/member add Dad", bot, backend)

    assert backend.calls == ["getDirectory", "addPlaceholderMember"]
    [reply] = sent(telegram)
    assert reply.text == "Dad is now a Placeholder Member of Flat 3B."


@pytest.mark.parametrize(
    ("text", "placeholders", "reply_text"),
    [
        pytest.param("/member add Dad in:personal", [], NO_PLACEHOLDERS, id="Personal Group"),
        pytest.param(
            "/member add DAD",
            ["Dad"],
            "Flat 3B already has a Member named Dad.",
            id="taken by a Placeholder Member",
        ),
        pytest.param(
            "/member add ben", [], "Flat 3B already has a Member named Ben.", id="taken by a User"
        ),
        pytest.param("/member add Me", [], RESERVED, id="me"),
        pytest.param("/member add @dad", [], RESERVED, id="@"),
        pytest.param("/member add Dad", [f"P{number}" for number in range(47)], FULL, id="limit"),
    ],
)
async def test_a_placeholder_member_that_cannot_be_added_is_a_problem_before_the_write(
    text: str,
    placeholders: list[str],
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[flat_group(placeholders=placeholders)])

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/member add 🏠",
            problem(422, "validation_failed", {"name": "name_invalid"}),
            INVALID,
            id="invalid",
        ),
        # Another Member can change the Group after the bot reads the directory.
        pytest.param(
            "/member add Dad",
            problem(409, "name_taken"),
            "Flat 3B already has a Member named Dad.",
            id="taken",
        ),
        pytest.param(
            "/member add Dad",
            problem(409, "limit_reached", limit="group_members"),
            FULL,
            id="limit",
        ),
        pytest.param(
            "/member add Dad",
            problem(422, "validation_failed", {"name": "name_reserved"}),
            RESERVED,
            id="reserved",
        ),
        pytest.param(
            "/member add Dad",
            problem(409, "personal_group_restricted"),
            NO_PLACEHOLDERS,
            id="Personal Group",
        ),
    ],
)
async def test_a_placeholder_member_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.refuse_new_placeholder(refusal)

    await send(text, bot, backend)

    assert backend.calls == ["getDirectory", "addPlaceholderMember"]
    [reply] = sent(telegram)
    assert reply.text == reply_text
    assert logs.getvalue() == ""


async def test_a_placeholder_member_that_fails_for_another_reason_gets_the_short_error(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.refuse_new_placeholder(problem(404, "not_found"))

    await send("/member add Dad", bot, backend)

    [reply] = sent(telegram)
    assert reply.text == BACKEND_FAILED
    assert logs.messages("WARNING") == ["A command failed"]


ALL_THREE = frozenset({5550001, 5550002, 5550003})
ONLY_BEN = "Only Ben can rename Ben."


async def send_in_flat_chat(
    text: str, bot: Bot, backend: FakeBackend, sender: dict[str, Any] = ANA
) -> None:
    """Send a command to the chat of Flat 3B, which has Ana, Ben, Cara, and Dad."""
    backend.answer_chat(chat_link("Flat 3B"))
    flat = flat_group(me=sender["first_name"], placeholders=["Dad"])
    backend.answer_directory(more_groups=[flat])
    await send(text, bot, backend, TELEGRAM_GROUP, sender, allowed_users=ALL_THREE)


@pytest.mark.parametrize("sender", [ANA, CARA], ids=["Ana", "Cara"])
async def test_any_member_renames_a_placeholder_member(
    sender: dict[str, Any], bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_member_rename(group_member(placeholder_id("Dad"), "Father", is_placeholder=True))

    await send_in_flat_chat("/member rename dad Father", bot, backend, sender)

    assert backend.calls == ["getChat", "getDirectory", "renameMember"]
    assert backend.writes == [
        Write(
            {"name": "Father"},
            "tg:-1001234567890:7",
            group_id=FLAT_GROUP_ID,
            member_id=placeholder_id("Dad"),
        )
    ]
    assert sent_to_group(telegram).text == "Dad is now Father in Flat 3B."
    assert logs.getvalue() == ""


@pytest.mark.parametrize("mentioned", ["Ben Novak", "BÉN NOVÁK", "Ben, Novak"])
async def test_a_tap_to_mention_names_a_placeholder_member(
    mentioned: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[flat_group(placeholders=["Ben Novak"])])
    backend.answer_member_rename(
        group_member(placeholder_id("Ben Novak"), "Big Ben", is_placeholder=True)
    )
    text = f"/member rename {mentioned} Big Ben"

    await send(text, bot, backend, TELEGRAM_GROUP, mentions=[mentioned])

    assert backend.calls == ["getChat", "getDirectory", "renameMember"]
    assert backend.writes == [
        Write(
            {"name": "Big Ben"},
            "tg:-1001234567890:7",
            group_id=FLAT_GROUP_ID,
            member_id=placeholder_id("Ben Novak"),
        )
    ]
    assert sent_to_group(telegram).text == "Ben Novak is now Big Ben in Flat 3B."
    assert logs.getvalue() == ""


# The Member is named Ben, so the first one is too long, and the second one is only a prefix.
@pytest.mark.parametrize("mentioned", ["Ben Novak", "Be"])
async def test_a_tap_to_mention_that_matches_no_member_gets_the_closest_names(
    mentioned: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_chat(chat_link("Flat 3B"))
    backend.answer_directory(more_groups=[FLAT_GROUP])
    text = f"/member rename {mentioned} Benny"

    await send(text, bot, backend, TELEGRAM_GROUP, mentions=[mentioned])

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == (
        f'No Member is named "{mentioned}". Type the whole name or username.'
        " The closest are Ben and Ana.\n\n"
        "Usage: /member@kitty_test_bot rename <name> <new name> [in:]\n"
        "Example: /member@kitty_test_bot rename me Benny"
    )
    assert logs.getvalue() == ""


# A name isn't compared with itself, so Ben can become BEN.
@pytest.mark.parametrize("named", ["me", "ben", "@ben_lisbon"])
@pytest.mark.parametrize("new_name", ["Benny", "BEN"])
async def test_a_user_renames_their_own_member(
    named: str,
    new_name: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_member_rename(group_member(BENS_FLAT_MEMBER_ID, new_name))

    await send_in_flat_chat(f"/member rename {named} {new_name}", bot, backend, BEN)

    assert backend.writes == [
        Write(
            {"name": new_name},
            "tg:-1001234567890:7",
            group_id=FLAT_GROUP_ID,
            member_id=BENS_FLAT_MEMBER_ID,
        )
    ]
    assert sent_to_group(telegram).text == (
        f"You are now {new_name} in Flat 3B. Your names in other Groups don't change."
    )
    assert logs.getvalue() == ""


async def test_a_rename_in_the_private_chat_is_about_the_group_that_in_names(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(more_groups=[FLAT_GROUP])
    backend.answer_member_rename(group_member(ANAS_MEMBER_ID, "Ana Maria"))

    await send("/member rename me Ana  Maria in:personal", bot, backend)

    assert backend.writes == [
        Write(
            {"name": "Ana Maria"},
            "tg:5550001:7",
            group_id=PERSONAL_GROUP_ID,
            member_id=ANAS_MEMBER_ID,
        )
    ]
    [reply] = sent(telegram)
    assert reply.text.startswith("You are now Ana Maria in Personal.")


@pytest.mark.parametrize(
    ("text", "reply_text"),
    [
        pytest.param(
            "/member rename me Ben", "Flat 3B already has a Member named Ben.", id="taken by a User"
        ),
        pytest.param(
            "/member rename me dad",
            "Flat 3B already has a Member named Dad.",
            id="taken by a Placeholder Member",
        ),
        pytest.param("/member rename ben Bob", ONLY_BEN, id="another User"),
        # The name is not Cara's to choose, so nothing about it matters.
        pytest.param("/member rename ben me", ONLY_BEN, id="another User and a reserved name"),
        pytest.param("/member rename me @cara", RESERVED, id="@"),
        pytest.param("/member rename me me", RESERVED, id="me"),
        pytest.param("/member rename dad me", RESERVED, id="me for a Placeholder Member"),
        pytest.param(
            "/member rename da Father",
            'No Member is named "da". Type the whole name or username.'
            " The closest are Dad, Ana, Cara, and Ben.\n\n"
            "Usage: /member@kitty_test_bot rename <name> <new name> [in:]\n"
            "Example: /member@kitty_test_bot rename me Benny",
            id="a prefix",
        ),
    ],
)
async def test_a_rename_that_cannot_work_is_a_problem_before_the_write(
    text: str,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await send_in_flat_chat(text, bot, backend, CARA)

    assert backend.calls == ["getChat", "getDirectory"]
    assert sent_to_group(telegram).text == reply_text
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("text", "refusal", "reply_text"),
    [
        pytest.param(
            "/member rename me \N{HOUSE BUILDING}",
            problem(422, "validation_failed", {"name": "name_invalid"}),
            INVALID,
            id="invalid",
        ),
        # Another Member can change the Group after the bot reads the directory.
        pytest.param(
            "/member rename me Benny",
            problem(409, "name_taken"),
            "Flat 3B already has a Member named Benny.",
            id="taken",
        ),
        pytest.param(
            "/member rename me Benny",
            problem(422, "validation_failed", {"name": "name_reserved"}),
            RESERVED,
            id="reserved",
        ),
        pytest.param(
            "/member rename dad Father",
            problem(403, "not_permitted"),
            "Only Dad can rename Dad.",
            id="claimed",
        ),
        pytest.param(
            "/member rename dad Father", problem(404, "not_found"), BACKEND_FAILED, id="any other"
        ),
    ],
)
async def test_a_rename_that_the_backend_refuses_says_what_went_wrong(
    text: str,
    refusal: httpx.Response,
    reply_text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.refuse_member_rename(refusal)

    await send_in_flat_chat(text, bot, backend)

    assert backend.calls == ["getChat", "getDirectory", "renameMember"]
    assert sent_to_group(telegram).text == reply_text


@pytest.mark.parametrize(
    "text", ["/member rename", "/member rename dad", "/member rename dad in:flat"]
)
async def test_a_rename_without_a_new_name_gets_the_usage_reply(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(text, bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        "Something is missing from the command.\n\n"
        "Usage: /member rename <name> <new name> [in:]\nExample: /member rename me Benny"
    )


@pytest.mark.parametrize("action", ["remove", "claim"])
async def test_an_action_that_does_not_work_yet_gets_the_usage_reply(
    action: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    await send(f"/member {action} dad", bot, backend)

    assert backend.calls == []
    [reply] = sent(telegram)
    assert reply.text == (
        f'"{action}" is not something /member does. Its actions are add and rename.\n\n'
        "Usage:\n/member [in:]\n/member add <name> [in:]\n"
        "/member rename <name> <new name> [in:]\nExample: /member add Dad"
    )
