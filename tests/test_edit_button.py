"""Whole updates with the Edit button of a receipt, and the replies to what it sends.

Ana recorded each Expense in Flat 3B. Ben and Cara are Members of it too.
"""

from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramMigrateToChat
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, TelegramMethod
from aiogram.types import ForceReply, Update
from aiogram.utils.formatting import sizeof

from kitty_bot.dispatcher import build_dispatcher
from kitty_bot.utf16 import index_of_unit
from tests.harness.backend import (
    BANK,
    CASH,
    FLAT_GROUP_ID,
    LISBON_GROUP,
    REVOLUT,
    SENT_AT,
    FakeBackend,
    Write,
    category,
    chat_link,
    expense,
    flat_group,
    flat_member_id,
    income,
    loan,
    problem,
    read_transaction,
    settlement,
    shared_expense,
    transfer,
    untracked_money,
)
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons, rate_limited
from tests.harness.time import FakeTime
from tests.harness.updates import (
    ANA,
    BEN,
    CARA,
    IN_REPLY_THREAD,
    IN_TOPIC,
    KITTY,
    PRIVATE,
    TELEGRAM_GROUP,
    assert_no_trace,
    message,
    send,
    sent,
    tap,
)

pytestmark = pytest.mark.usefixtures("started_bot", "flat_chat")

TRANSACTION_ID = "01890a5d-ac96-774b-bcce-b302099a805d"
SHORT_ID = "AYkKXayWd0u8zrMCCZqAXQ"
EDIT = f"tx:edit:{SHORT_ID}:1"
# Revision 1, and a Group of three Members. Then comes the receipt.
GROUP_REFERENCE = f"Reference: {SHORT_ID}:1:3:-1001234567890:7"
PRIVATE_REFERENCE = f"Reference: {SHORT_ID}:1:3:5550001:7"
COPY_THIS = "copy this command, change it, and send it as a reply to this message:"
# The ticket names Ana's Username like this.
USERNAMES = {"Ana": "ana", "Ben": "ben", "Cara": "cara"}
UNTRACKED = untracked_money(0)
FROM_BEN = BEN | {"username": "ben"}


def flat(me: str = "Ana", placeholders: Sequence[str] = ()) -> dict[str, object]:
    """Build Flat 3B with the Usernames of the ticket."""
    group = flat_group(me=me, placeholders=placeholders)
    members: Any = group["members"]
    return group | {
        "members": [each | {"username": USERNAMES.get(each["name"])} for each in members]
    }


@pytest.fixture
def flat_chat(backend: FakeBackend, telegram: FakeTelegram) -> None:
    """Link the chat to Flat 3B, where Ana is a Member. Her Default Account is Cash."""
    telegram.answer(EditMessageText, True)
    telegram.answer(AnswerCallbackQuery, True)
    backend.answer_chat(chat_link("Flat 3B"))
    answer_directory(backend)


def answer_directory(
    backend: FakeBackend, group: dict[str, object] | None = None, me: str = "Ana"
) -> None:
    backend.answer_directory(CASH, BANK, REVOLUT, UNTRACKED, more_groups=[group or flat(me)])


SHARES = {"Ana": 1230, "Ben": 1230, "Cara": 1230}
GROCERIES = shared_expense("Groceries", SHARES, paid_from=BANK, merchant="lidl")
# Ben sees no Account of Ana.
GROCERIES_FOR_BEN = GROCERIES | {"my_account": None}
EDITED = shared_expense(
    "Groceries", dict.fromkeys(SHARES, 1320), paid_from=BANK, merchant="lidl"
) | {"revision": 2}
EDITED_FOR_BEN = EDITED | {"my_account": None}
COMMAND = "/expense 36.90 groceries at:lidl by:@ana in:flat3b"
RECEIPT = (
    "Expense €36.90 for Groceries at lidl\nPaid by Ana\n€12.30 each: Ana, Ben, Cara\n24 Nov 2025"
)
EDITED_RECEIPT = (
    "Expense €39.60 for Groceries at lidl\nPaid by Ana\n€13.20 each: Ana, Ben, Cara\n24 Nov 2025"
)


def receipt_buttons(revision: int = 1) -> list[tuple[str, str | None]]:
    return [
        ("Edit", f"tx:edit:{SHORT_ID}:{revision}"),
        ("Delete", f"tx:delete:{SHORT_ID}:{revision}"),
    ]


async def feed(
    update: Update, bot: Bot, backend: FakeBackend, time: FakeTime | None = None
) -> None:
    """Feed an update to a bot that has Ana, Ben, and Cara on its allowlist."""
    wait = (time or FakeTime()).wait
    dispatcher = build_dispatcher(frozenset({5550001, 5550002, 5550003}), backend, wait=wait)
    await dispatcher.feed_update(bot, update)


async def tap_button(
    bot: Bot,
    backend: FakeBackend,
    chat: dict[str, Any] = TELEGRAM_GROUP,
    sender: dict[str, Any] = FROM_BEN,
    time: FakeTime | None = None,
    place: dict[str, Any] | None = None,
) -> None:
    """Tap Edit under the receipt, which is message 7 of the chat."""
    await feed(tap(EDIT, sender, chat, query_id="99", place=place), bot, backend, time)


def asked(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> SendMessage:
    """The message with the command, which is all that the bot sent besides answering the tap."""
    answer, question = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert (answer.callback_query_id, answer.text) == ("99", None)
    assert isinstance(question, SendMessage)
    assert question.chat_id == chat["id"]
    return question


def entity_texts(question: SendMessage) -> list[tuple[str, str]]:
    """The type and the text of each entity."""
    return [
        (
            entity.type,
            question.text[
                index_of_unit(question.text, entity.offset) : index_of_unit(
                    question.text, entity.offset + entity.length
                )
            ],
        )
        for entity in question.entities or []
    ]


def popup(telegram: FakeTelegram) -> str:
    """The text of the one thing that the bot did: a popup that only the person who tapped sees."""
    [answer] = telegram.calls
    assert isinstance(answer, AnswerCallbackQuery)
    assert answer.show_alert is True
    assert answer.text is not None
    assert len(answer.text) <= 200
    return answer.text


# --- The button ---


async def test_the_receipt_of_an_expense_has_an_edit_button_next_to_delete(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(GROCERIES)

    await send(
        "/expense 36.90 groceries at:lidl from:bank", bot, backend, TELEGRAM_GROUP, sender=ANA
    )

    receipt, private_line = telegram.calls
    assert isinstance(receipt, SendMessage)
    assert isinstance(private_line, SendMessage)
    # The receipt leaves out Bank.
    assert receipt.text == RECEIPT
    assert buttons(receipt) == receipt_buttons()
    assert private_line.text == "Paid from your Bank"


@pytest.mark.parametrize(
    ("text", "item"),
    [
        ("/income 50", income(CASH)),
        ("/transfer 50 cash bank", transfer(CASH, BANK)),
        ("/loan 50 @ben in:flat3b", loan("Ana", "Ben", own_account=CASH)),
        ("/settle 50 @ben loan in:flat3b", settlement("Ana", "Ben", own_account=CASH)),
    ],
    ids=["Income", "Transfer", "Loan", "Settlement"],
)
async def test_the_other_four_kinds_have_no_edit_button(
    text: str, item: dict[str, object], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(item)

    await send(text, bot, backend)

    [receipt] = sent(telegram)
    assert buttons(receipt) == [("Delete", f"tx:delete:{SHORT_ID}:1")]


async def test_a_tap_on_edit_sends_the_command_to_copy_with_the_reference(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    answer_directory(backend, me="Ben")

    await tap_button(bot, backend)

    assert backend.calls == ["getTransaction", "getDirectory"]
    question = asked(telegram)
    assert question.text == f"@ben, {COPY_THIS}\n\n{COMMAND}\n\n{GROUP_REFERENCE}"
    assert entity_texts(question) == [("code", COMMAND)]
    # Telegram opens a selective box for the person that the text mentions.
    assert question.reply_markup == ForceReply(selective=True)
    assert logs.getvalue() == ""


async def test_someone_without_a_username_is_mentioned_by_name(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    eva = {"id": 5550003, "is_bot": False, "first_name": "Eva 🏠"}

    await tap_button(bot, backend, sender=eva)

    question = asked(telegram)
    assert question.text.startswith(f"Eva 🏠, {COPY_THIS}")
    assert entity_texts(question) == [("text_mention", "Eva 🏠"), ("code", COMMAND)]
    assert question.entities is not None
    user = question.entities[0].user
    assert user is not None
    assert user.id == 5550003


async def test_a_tap_in_the_private_chat_works_the_same_way(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(expense("Eating out", UNTRACKED, amount=450)))

    await tap_button(bot, backend, PRIVATE, ANA)

    question = asked(telegram, PRIVATE)
    command = "/expense 4.50 eating-out by:@ana_berlin in:personal"
    # Ana is alone in her Personal Group.
    reference = PRIVATE_REFERENCE.replace(":3:", ":1:")
    assert question.text == f"@ana_berlin, {COPY_THIS}\n\n{command}\n\n{reference}"


NOT_PERMITTED = (
    "You can't change this Transaction."
    " Only the Member who recorded it and the Members with a part in it can."
)
NOT_FOUND = "This Transaction doesn't exist, or you can't see it."
SIGN_UP = (
    "You need to sign up first. Open our private chat and send /start. Then tap the button again."
)
CANT_EDIT_HERE = "This Transaction can't be edited here, because one command can't hold all of it."
FAILED = "Something went wrong on our side. Please tap the button again shortly."


@pytest.mark.parametrize(
    ("found", "text"),
    [
        pytest.param(
            read_transaction(GROCERIES_FOR_BEN | {"can_change": False}),
            NOT_PERMITTED,
            id="not a Party",
        ),
        pytest.param(problem(404, "not_found"), NOT_FOUND, id="not found"),
        pytest.param(problem(403, "actor_not_registered"), SIGN_UP, id="not a User"),
    ],
)
async def test_someone_who_may_not_edit_gets_only_a_popup(
    found: httpx.Response,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(found)

    await tap_button(bot, backend, sender=CARA)

    assert popup(telegram) == text
    assert backend.calls == ["getTransaction"]
    assert logs.getvalue() == ""


async def test_a_tap_on_an_old_receipt_shows_the_current_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(EDITED_FOR_BEN))

    await tap_button(bot, backend)

    _, change = telegram.calls
    assert isinstance(change, EditMessageText)
    assert change.text == (
        f"This Transaction has changed. This is how it is now:\n\n{EDITED_RECEIPT}"
    )
    assert buttons(change) == receipt_buttons(revision=2)


async def test_a_tap_without_a_directory_asks_for_another_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.break_directory()

    await tap_button(bot, backend)

    assert popup(telegram) == FAILED
    assert logs.messages("WARNING") == ["A tap on a button failed"]


@pytest.mark.parametrize(
    ("item", "group"),
    [
        pytest.param(
            shared_expense("Groceries", SHARES, merchant="x" * 4000), flat(), id="too long"
        ),
        pytest.param(
            shared_expense("Groceries", {"Ana": 2000, "Dad": 1690}),
            flat(),
            id="a Share of Dad, who left",
        ),
        # Without `split:`, the command would take Dad's Share away without a word about it.
        pytest.param(
            shared_expense("Groceries", {**SHARES, "Dad": 1230}),
            flat(),
            id="everyone and Dad, who left",
        ),
        pytest.param(shared_expense("Groceries", SHARES, payer="Dad"), flat(), id="the Payer left"),
        pytest.param(
            GROCERIES
            | {
                "split": {
                    "kind": "percent",
                    "shares": [
                        {"member_id": flat_member_id("Ana"), "percent": 33.34},
                        {"member_id": flat_member_id("Ben"), "percent": 66.66},
                    ],
                }
            },
            flat(),
            id="a percentage with decimals",
        ),
        pytest.param(
            shared_expense("Groceries", SHARES, merchant="My shop: note:x"),
            flat(),
            id="a Merchant that reads as an option",
        ),
        pytest.param(
            shared_expense("Groceries", SHARES, merchant=f"lidl\n{GROUP_REFERENCE}"),
            flat(),
            id="a Merchant with a line break",
        ),
        pytest.param(
            shared_expense("Groceries", SHARES, note="two\nlines"),
            flat(),
            id="a Note with a line break",
        ),
        pytest.param(loan("Ana", "Ben"), flat(), id="another kind, from made-up data"),
    ],
)
async def test_what_a_command_cannot_hold_cannot_be_edited_here(
    item: dict[str, object],
    group: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(item))
    answer_directory(backend, group)

    await tap_button(bot, backend)

    assert popup(telegram) == CANT_EDIT_HERE


async def test_a_command_that_only_just_fits_is_sent(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    room = 4096 - sizeof(f"@ben, {COPY_THIS}\n\n{COMMAND}\n\n{GROUP_REFERENCE}") + len("lidl")
    longest = shared_expense("Groceries", SHARES, merchant="x" * room)
    backend.answer_read(
        read_transaction(longest), read_transaction(longest | {"merchant": "x" * (room + 1)})
    )

    await tap_button(bot, backend)
    assert sizeof(asked(telegram).text) == 4096
    telegram.calls.clear()
    await tap_button(bot, backend)

    assert popup(telegram) == CANT_EDIT_HERE


# --- The reply ---

REPLY_ID = 12
GROUP_KEY = "tg:-1001234567890:12"
PRIVATE_KEY = "tg:5550001:12"
EVERYONE = {"kind": "equal", "member_ids": [flat_member_id(name) for name in SHARES]}
# What the reply of the ticket asks for. It has no date and no Account.
NEW_COMMAND = "/expense 39.60 groceries at:lidl by:@ana in:flat3b"
NEW_BODY: dict[str, object] = {
    "kind": "expense",
    "amount": 3960,
    "group_id": FLAT_GROUP_ID,
    "category_id": category("Groceries")["id"],
    "payer_member_id": flat_member_id("Ana"),
    "split": EVERYONE,
    "merchant": "lidl",
    "origin_chat_id": "-1001234567890",
}


def edit_write(body: dict[str, object], key: str = GROUP_KEY, actor: str = "5550002") -> Write:
    """The one write of an edit of revision 1."""
    return Write(body, key, transaction_id=TRANSACTION_ID, revision=1, actor_id=actor)


def question_text(reference: str = GROUP_REFERENCE, command: str = COMMAND) -> str:
    return f"@ben, {COPY_THIS}\n\n{command}\n\n{reference}"


def code_entity(text: str, command: str = COMMAND) -> dict[str, Any]:
    return {
        "type": "code",
        "offset": sizeof(text[: text.index(command)]),
        "length": sizeof(command),
    }


def question_message(text: str | None = None) -> dict[str, Any]:
    """The message with the command, as Telegram puts it into a reply."""
    text = text or question_text()
    raw = message(KITTY, TELEGRAM_GROUP, text) | {"message_id": 11}
    return raw | {"entities": [code_entity(text)] if COMMAND in text else []}


def as_message(question: SendMessage, chat: dict[str, Any]) -> dict[str, Any]:
    """Turn what the bot sent into the message that a reply holds."""
    entities = [entity.model_dump(exclude_none=True) for entity in question.entities or []]
    return message(KITTY, chat, question.text) | {"message_id": 11, "entities": entities}


async def reply(
    content: str | dict[str, Any],
    bot: Bot,
    backend: FakeBackend,
    chat: dict[str, Any] = TELEGRAM_GROUP,
    sender: dict[str, Any] = FROM_BEN,
    to: dict[str, Any] | None = None,
    time: FakeTime | None = None,
) -> None:
    """Reply with a text, or with other content such as a photo."""
    fields = {"text": content} if isinstance(content, str) else content
    raw = message(sender, chat) | {"message_id": REPLY_ID}
    del raw["text"]
    raw |= fields | {"reply_to_message": to or question_message()}
    await feed(Update.model_validate({"update_id": 1, "message": raw}), bot, backend, time)


def changed_receipt(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> str:
    """The one thing that the bot did: the receipt shows the new revision, with fresh buttons."""
    [change] = telegram.calls
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (chat["id"], 7)
    assert buttons(change) == receipt_buttons(revision=2)
    assert change.text is not None
    return change.text


def answer_of(telegram: FakeTelegram, chat: dict[str, Any] = TELEGRAM_GROUP) -> SendMessage:
    """The one thing that the bot did: an answer to the reply. In a group chat it points at it."""
    [answer] = telegram.calls
    assert isinstance(answer, SendMessage)
    assert answer.chat_id == chat["id"]
    if chat != PRIVATE:
        assert answer.reply_parameters is not None
        assert answer.reply_parameters.message_id == REPLY_ID
    return answer


async def test_ben_edits_an_expense_that_ana_paid(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    answer_directory(backend, me="Ben")
    await tap_button(bot, backend)
    question = asked(telegram)
    assert COMMAND in question.text
    telegram.calls.clear()
    backend.calls.clear()

    await reply(NEW_COMMAND, bot, backend, to=as_message(question, TELEGRAM_GROUP))

    assert backend.calls == ["getTransaction", "getDirectory", "replaceTransaction"]
    # Ana is still the Payer. Without a date and an Account in the request, she keeps both.
    assert backend.writes == [edit_write(NEW_BODY)]
    assert changed_receipt(telegram) == EDITED_RECEIPT
    assert logs.getvalue() == ""


async def test_the_same_command_without_a_reply_records_a_second_expense(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(EDITED_FOR_BEN | {"revision": 1})
    answer_directory(backend, me="Ben")
    raw = message(FROM_BEN, TELEGRAM_GROUP, NEW_COMMAND) | {"message_id": REPLY_ID}

    await feed(Update.model_validate({"update_id": 1, "message": raw}), bot, backend)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    assert backend.writes == [Write(NEW_BODY | {"happened_at": SENT_AT}, GROUP_KEY)]
    assert answer_of(telegram).text == EDITED_RECEIPT


async def test_ana_adds_her_account_in_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    lunch = expense("Eating out", UNTRACKED, amount=450)
    backend.answer_read(read_transaction(lunch))
    backend.answer_edit(expense("Eating out", BANK, amount=450) | {"revision": 2})
    await tap_button(bot, backend, PRIVATE, ANA)
    question = asked(telegram, PRIVATE)
    telegram.calls.clear()

    command = "/expense 4.50 eating-out by:@ana_berlin in:personal from:bank"
    await reply(command, bot, backend, PRIVATE, ANA, as_message(question, PRIVATE))

    [write] = backend.writes
    assert (write.idempotency_key, write.revision) == (PRIVATE_KEY, 1)
    assert write.body is not None
    assert write.body["account_id"] == BANK["id"]
    assert "happened_at" not in write.body
    # In the private chat, the receipt shows the Account, so there is no private line.
    assert changed_receipt(telegram, PRIVATE) == (
        "Expense €4.50 for Eating out from Bank\n24 Nov 2025"
    )


# --- What the written-out command says, and what it reads back as ---


def names(kind: str, **numbers: float) -> dict[str, object]:
    """Build an exact or a percent Split from the number of each Member."""
    number = "amount" if kind == "exact" else "percent"
    shares: list[dict[str, object]] = [
        {"member_id": flat_member_id(name), number: n} for name, n in numbers.items()
    ]
    return {"kind": kind, "shares": shares}


def equal(*members: str) -> dict[str, object]:
    return {"kind": "equal", "member_ids": [flat_member_id(name) for name in members]}


def renamed(group: dict[str, object], **changes: dict[str, object]) -> dict[str, object]:
    """Change fields of some Members, by their name."""
    members: Any = group["members"]
    return group | {"members": [each | changes.get(each["name"], {}) for each in members]}


TRICKY = ["Novak, Eva", "Dr: Who", "a=b"]
ROUND_TRIPS = [
    pytest.param(flat(), {}, "/expense 36.90 groceries by:@ana in:flat3b", id="equal"),
    pytest.param(flat(), {"amount": 4000}, "/expense 40 groceries by:@ana in:flat3b", id="€40"),
    pytest.param(
        flat(),
        {"split": equal("Ben", "Cara")},
        "/expense 36.90 groceries by:@ana split:@ben,@cara in:flat3b",
        id="equal between some",
    ),
    pytest.param(
        flat(placeholders=["Dan"]),
        {},
        "/expense 36.90 groceries by:@ana split:@ana,@ben,@cara in:flat3b",
        id="Dan joined since",
    ),
    pytest.param(
        flat(),
        {"split": names("exact", Ana=2000, Ben=1690)},
        "/expense 36.90 groceries by:@ana split:@ana=20,@ben=16.90 in:flat3b",
        id="exact",
    ),
    pytest.param(
        flat(),
        {"split": names("percent", Ana=60, Ben=40)},
        "/expense 36.90 groceries by:@ana split:@ana=60%,@ben=40% in:flat3b",
        id="percent",
    ),
    pytest.param(
        flat(placeholders=["Uncle Tom"]),
        {"payer": "Uncle Tom", "split": equal("Ana", "Uncle Tom")},
        "/expense 36.90 groceries by:uncle-tom split:@ana,uncle-tom in:flat3b",
        id="a Placeholder Member",
    ),
    pytest.param(
        flat(placeholders=TRICKY),
        {
            "payer": "Dr: Who",
            "split": {
                "kind": "exact",
                "shares": [{"member_id": flat_member_id(name), "amount": 1230} for name in TRICKY],
            },
        },
        "/expense 36.90 groceries by:dr-who split:novak-eva=12.30,dr-who=12.30,a-b=12.30 in:flat3b",
        id="a comma, a colon, and an equals sign in names",
    ),
    pytest.param(
        renamed(flat(placeholders=["Dad"]), Ben={"username": "dad"}),
        {"payer": "Dad", "split": equal("Ben", "Dad")},
        "/expense 36.90 groceries by:dad- split:ben,dad- in:flat3b",
        id="a Username that is the name of another Member",
    ),
    pytest.param(
        flat(),
        {"merchant": "Pizza Hut", "note": "for Ana, by: the way in:side"},
        "/expense 36.90 groceries at:Pizza Hut by:@ana in:flat3b note:for Ana, by: the way in:side",
        id="a Merchant with a space, and a Note",
    ),
    pytest.param(
        flat() | {"categories": [category("Eating out"), category("Eating")]},
        {"category": "Eating"},
        "/expense 36.90 eating by:@ana in:flat3b",
        id="a Category that starts like another one",
    ),
]


@pytest.mark.parametrize(("group", "fields", "command"), ROUND_TRIPS)
async def test_the_written_command_reads_back_as_the_same_expense(
    group: dict[str, object],
    fields: dict[str, Any],
    command: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    payer, split = fields.get("payer", "Ana"), fields.get("split", EVERYONE)
    amount, category_name = fields.get("amount", 3690), fields.get("category", "Groceries")
    texts: dict[str, object] = {
        name: fields[name] for name in ("merchant", "note") if name in fields
    }
    item = shared_expense(category_name, SHARES, payer=payer) | {
        "amount": amount,
        "split": split,
        **texts,
    }
    backend.answer_read(read_transaction(item))
    backend.answer_edit(item | {"revision": 2})
    answer_directory(backend, group)
    await tap_button(bot, backend)
    question = asked(telegram)
    assert ("code", command) in entity_texts(question)

    await reply(command, bot, backend, to=as_message(question, TELEGRAM_GROUP))

    body = {
        "kind": "expense",
        "amount": amount,
        "group_id": FLAT_GROUP_ID,
        "category_id": category(category_name)["id"],
        "payer_member_id": flat_member_id(payer),
        "split": split,
        "origin_chat_id": "-1001234567890",
    }
    assert backend.writes == [edit_write(body | texts)]


# --- Which replies edit ---

# It names another Expense and another message.
FAKE_REFERENCE = "Reference: AYkKXayWd0u8zrMCCZqAAA:9:8:-1005550009999:3"


@pytest.mark.parametrize("field", ["note", "merchant"])
async def test_a_fake_reference_in_a_field_of_the_expense_changes_nothing(
    field: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN | {field: FAKE_REFERENCE}))
    backend.answer_edit(EDITED_FOR_BEN)
    await tap_button(bot, backend)
    question = asked(telegram)
    assert FAKE_REFERENCE in question.text
    telegram.calls.clear()

    await reply(NEW_COMMAND, bot, backend, to=as_message(question, TELEGRAM_GROUP))

    assert backend.writes == [edit_write(NEW_BODY)]
    changed_receipt(telegram)


@pytest.mark.parametrize(
    "replied_to",
    [
        pytest.param(question_message() | {"from": ANA}, id="the message of another person"),
        pytest.param(
            question_message() | {"from": KITTY | {"id": 4200000043}},
            id="the message of another bot",
        ),
        pytest.param(question_message(RECEIPT), id="a receipt"),
        # Another Channel can record a Note with a line break.
        pytest.param(
            question_message(f"{RECEIPT}\nNote: hi\n{GROUP_REFERENCE}"),
            id="a receipt whose Note ends with a reference",
        ),
        pytest.param(
            question_message(f"{question_text()}\nthe end"), id="a reference above the last line"
        ),
        *(
            pytest.param(question_message(question_text(line)), id=line)
            for line in (
                f"x {GROUP_REFERENCE}",
                f"{GROUP_REFERENCE} ",
                GROUP_REFERENCE.replace(":1:", ":0:"),
                GROUP_REFERENCE.replace(":1:", ":01:"),
                GROUP_REFERENCE.replace(":3:", ":0:"),
                GROUP_REFERENCE.replace(":3:", ":03:"),
                GROUP_REFERENCE.replace(":3:", ":+3:"),
                GROUP_REFERENCE.replace(":3:", "::"),
                # Without the number of Members.
                GROUP_REFERENCE.replace(":3:", ":"),
                GROUP_REFERENCE.replace("AXQ", "AX!"),
                GROUP_REFERENCE.replace(SHORT_ID, TRANSACTION_ID),
                GROUP_REFERENCE.replace(":7", ":"),
                GROUP_REFERENCE.replace(":7", ":\u0667"),
                # The receipt of a private chat, which this chat must never see or change.
                PRIVATE_REFERENCE,
            )
        ),
    ],
)
async def test_a_reply_to_any_other_message_records_a_new_expense(
    replied_to: dict[str, Any], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_transaction(EDITED_FOR_BEN | {"revision": 1})

    await reply(NEW_COMMAND, bot, backend, to=replied_to)

    assert backend.calls == ["getChat", "getDirectory", "createTransaction"]
    answer_of(telegram)


async def test_a_reference_of_a_group_chat_does_not_count_in_a_private_chat(
    bot: Bot, backend: FakeBackend
) -> None:
    await reply(NEW_COMMAND, bot, backend, PRIVATE, ANA)

    assert backend.calls == ["getDirectory", "createTransaction"]


REPLY_AGAIN = (
    "\n\nTo edit the Transaction, reply to the message with the command again, not to this one."
)
NOT_COMMANDS = pytest.mark.parametrize(
    "content",
    [
        "39.60",
        "thanks!",
        "/unknown 39.60",
        {"photo": [{"file_id": "x", "file_unique_id": "y", "width": 1, "height": 1}]},
    ],
    ids=["amount", "words", "unknown command", "photo"],
)


@NOT_COMMANDS
async def test_a_reply_that_is_no_command_gets_a_hint_in_the_private_chat(
    content: str | dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    to = question_message(question_text(PRIVATE_REFERENCE))

    await reply(content, bot, backend, PRIVATE, ANA, to)

    assert answer_of(telegram, PRIVATE).text == (
        f"Nothing was changed. Copy the whole command, change it, and send it.{REPLY_AGAIN}"
    )
    assert backend.calls == []
    assert logs.getvalue() == ""


@NOT_COMMANDS
async def test_a_reply_that_is_no_command_leaves_no_trace_in_a_group_chat(
    content: str | dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    await reply(content, bot, backend)

    assert_no_trace(telegram, backend, logs)


# --- How the reply differs from the command that records ---


@pytest.mark.parametrize(
    ("text", "changes"),
    [
        pytest.param(f"{NEW_COMMAND} on:20.11", {"happened_at": "2025-11-20T11:00:00Z"}, id="on:"),
        pytest.param(f"{NEW_COMMAND} from:cash", {"account_id": CASH["id"]}, id="from:"),
        pytest.param("/expense 39.60 groceries at:lidl by:@ana", {}, id="no in:"),
        # Ana has another Group whose name starts like this.
        pytest.param(NEW_COMMAND.replace("flat3b", "flat"), {}, id="in: fits two Groups"),
        pytest.param(NEW_COMMAND.replace("by:@ana ", ""), {}, id="no by: means the sender"),
        pytest.param(
            NEW_COMMAND.replace("@ana", "@ben"),
            {"payer_member_id": flat_member_id("Ben")},
            id="by:",
        ),
        pytest.param(
            NEW_COMMAND.replace("/expense", "/expense@kitty_test_bot"), {}, id="names the bot"
        ),
    ],
)
async def test_the_reply_is_read_like_a_command_except_for_what_it_leaves_out(
    text: str,
    changes: dict[str, object],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    second_flat = LISBON_GROUP | {"name": "Flat 3C"}
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[second_flat, flat()])
    backend.answer_read(read_transaction(GROCERIES))
    backend.answer_edit(EDITED)

    await reply(text, bot, backend, sender=ANA)

    assert backend.writes == [edit_write(NEW_BODY | changes, actor="5550001")]
    changed_receipt(telegram)


async def test_a_reply_without_by_makes_the_sender_the_payer(
    bot: Bot, backend: FakeBackend
) -> None:
    answer_directory(backend, me="Ben")
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)

    await reply("/expense 39.60 groceries at:lidl", bot, backend)

    assert backend.writes == [edit_write(NEW_BODY | {"payer_member_id": flat_member_id("Ben")})]


USAGE = (
    "\n\nUsage: /expense@kitty_test_bot"
    " <amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]"
    "\nExample: /expense@kitty_test_bot 36.90 eating-out at:Pizza Hut on:20.11 18:30"
)
OTHER_GROUP = '"lisbon" is not the Group of this Transaction. An edit keeps it in Flat 3B.' + USAGE
OTHER_COMMAND = (
    " can't edit this Transaction. Reply with /expense@kitty_test_bot instead."
    " To record something new, send the command without replying." + USAGE
)


@pytest.mark.parametrize(
    ("text", "problem_text"),
    [
        pytest.param(NEW_COMMAND.replace("flat3b", "lisbon"), OTHER_GROUP, id="another Group"),
        pytest.param(
            NEW_COMMAND.replace("flat3b", "nowhere"),
            OTHER_GROUP.replace("lisbon", "nowhere"),
            id="no Group",
        ),
        pytest.param("/loan 39.60 @ben", f'"/loan"{OTHER_COMMAND}', id="/loan"),
        pytest.param("/loan", f'"/loan"{OTHER_COMMAND}', id="/loan with problems"),
        # The chat hears nothing about an Account.
        pytest.param("/transfer 5 cash bank", f'"/transfer"{OTHER_COMMAND}', id="/transfer"),
        pytest.param("/balance", f'"/balance"{OTHER_COMMAND}', id="/balance"),
        pytest.param(
            NEW_COMMAND.replace("39.60", "lots"),
            f'"lots" is not an amount. Type it like 36.90.{USAGE}',
            id="no amount",
        ),
        pytest.param(
            NEW_COMMAND.replace("@ana", "@dan"),
            'No Member is named "@dan". Type the whole name or username.'
            f" The closest are Ana, Ben, and Cara.{USAGE}",
            id="nobody",
        ),
        pytest.param(
            f"{NEW_COMMAND.replace('@ana', '@ben')} from:bank",
            f"from: works only when you are the Payer. Only the Payer can pick the Account.{USAGE}",
            id="from: of someone else",
        ),
        pytest.param(
            f"{NEW_COMMAND} on:25.11.2025",
            f'"25.11.2025" is in the future. A date without a time means 12:00.{USAGE}',
            id="the future",
        ),
    ],
)
async def test_a_problem_in_the_reply_gets_the_usage_reply_and_changes_nothing(
    text: str, problem_text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_directory(CASH, BANK, UNTRACKED, more_groups=[flat(), LISBON_GROUP])
    backend.answer_read(read_transaction(GROCERIES))

    await reply(text, bot, backend, sender=ANA)

    # Without the last line, someone can send the right command on its own, which records another.
    assert answer_of(telegram).text == problem_text + REPLY_AGAIN
    assert backend.writes == []


# --- When the Members of the Group change between the tap and the reply ---

MEMBERS_CHANGED = (
    "The Members of the Group have changed since you tapped Edit, so your edit wasn't saved."
    " Tap Edit again to get the right command."
)
BOTH_CHATS = pytest.mark.parametrize(
    ("chat", "sender"),
    [pytest.param(TELEGRAM_GROUP, FROM_BEN, id="group"), pytest.param(PRIVATE, ANA, id="private")],
)


def without_cara() -> dict[str, object]:
    group = flat()
    members: Any = group["members"]
    return group | {"members": [each for each in members if each["name"] != "Cara"]}


CHANGED_GROUPS = pytest.mark.parametrize(
    "group",
    [
        pytest.param(flat(placeholders=["Dan"]), id="Dan joined"),
        pytest.param(without_cara(), id="Cara left"),
    ],
)


async def tap_and_get_question(
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    chat: dict[str, Any],
    sender: dict[str, Any],
) -> SendMessage:
    """Tap Edit, and forget what the bot did."""
    await tap_button(bot, backend, chat, sender)
    question = asked(telegram, chat)
    telegram.calls.clear()
    return question


@BOTH_CHATS
@CHANGED_GROUPS
async def test_nobody_gets_or_loses_a_share_because_the_members_changed(
    group: dict[str, object],
    chat: dict[str, Any],
    sender: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    question = await tap_and_get_question(bot, telegram, backend, chat, sender)
    answer_directory(backend, group)

    await reply(NEW_COMMAND, bot, backend, chat, sender, as_message(question, chat))

    assert answer_of(telegram, chat).text == MEMBERS_CHANGED
    assert backend.writes == []
    assert logs.getvalue() == ""


@BOTH_CHATS
@CHANGED_GROUPS
async def test_an_edit_with_a_typed_split_is_saved_after_the_members_changed(
    group: dict[str, object],
    chat: dict[str, Any],
    sender: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.answer_edit(EDITED)
    question = await tap_and_get_question(bot, telegram, backend, chat, sender)
    answer_directory(backend, group)

    command = f"{NEW_COMMAND} split:@ana,@ben"
    await reply(command, bot, backend, chat, sender, as_message(question, chat))

    [write] = backend.writes
    assert write.body is not None
    assert write.body["split"] == equal("Ana", "Ben")


@BOTH_CHATS
async def test_a_new_tap_after_dan_joined_writes_a_command_that_keeps_the_shares(
    chat: dict[str, Any],
    sender: dict[str, Any],
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.answer_edit(EDITED)
    question = await tap_and_get_question(bot, telegram, backend, chat, sender)
    answer_directory(backend, flat(placeholders=["Dan"]))
    await reply(NEW_COMMAND, bot, backend, chat, sender, as_message(question, chat))
    telegram.calls.clear()

    question = await tap_and_get_question(bot, telegram, backend, chat, sender)
    command = "/expense 36.90 groceries at:lidl by:@ana split:@ana,@ben,@cara in:flat3b"
    assert ("code", command) in entity_texts(question)
    edited = command.replace("36.90", "39.60")
    await reply(edited, bot, backend, chat, sender, as_message(question, chat))

    [write] = backend.writes
    assert write.body is not None
    assert (write.body["amount"], write.body["split"]) == (3960, EVERYONE)


async def test_a_problem_with_the_group_comes_before_the_changed_members(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    answer_directory(backend, flat(placeholders=["Dan"]))

    await reply(NEW_COMMAND.replace("flat3b", "lisbon"), bot, backend)

    assert answer_of(telegram).text == OTHER_GROUP + REPLY_AGAIN


# --- What the backend can refuse ---

CHANGED_SINCE = (
    "This Transaction has changed since you tapped Edit, so your edit wasn't saved."
    " Tap Edit again to change it. This is how it is now:"
)


async def test_ana_replies_after_ben_changed_the_expense(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(EDITED))
    backend.refuse_edit(problem(412, "revision_conflict", current_revision=2))

    await reply("/expense 40 groceries by:@ana in:flat3b", bot, backend, sender=ANA)

    assert [write.revision for write in backend.writes] == [1]
    current = answer_of(telegram)
    # The chat never sees that Ana paid from Bank.
    assert current.text == f"{CHANGED_SINCE}\n\n{EDITED_RECEIPT}"
    assert buttons(current) == receipt_buttons(revision=2)
    assert logs.getvalue() == ""


async def test_the_current_expense_still_fits_in_one_message(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    many = {f"Member number {number} with a very long name": 100 for number in range(150)}
    backend.answer_read(read_transaction(shared_expense("Groceries", many)))
    backend.refuse_edit(problem(412, "revision_conflict", current_revision=2))

    await reply(NEW_COMMAND, bot, backend)

    text = answer_of(telegram).text
    assert text.startswith(CHANGED_SINCE)
    assert " more\n" in text
    assert sizeof(text) <= 4096


async def test_a_reply_after_a_delete_shows_the_receipt_as_deleted(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES | {"deleted_at": "2025-11-24T17:00:00Z"}))
    backend.refuse_edit(problem(409, "transaction_deleted"))

    await reply(NEW_COMMAND, bot, backend)

    change = telegram.calls.pop(0)
    assert isinstance(change, EditMessageText)
    assert (change.chat_id, change.message_id) == (TELEGRAM_GROUP["id"], 7)
    assert change.text == f"Deleted: {RECEIPT}"
    assert change.reply_markup is None
    # The receipt can say "Deleted" already, and then nothing changes on screen.
    assert answer_of(telegram).text == ("This Transaction was deleted, so your edit wasn't saved.")
    assert logs.getvalue() == ""


@pytest.mark.parametrize(
    ("refusal", "text"),
    [
        pytest.param(problem(403, "not_permitted"), NOT_PERMITTED, id="no rights"),
        pytest.param(problem(404, "not_found"), NOT_FOUND, id="not found"),
        pytest.param(
            problem(422, "validation_failed", {"group_id": "group_changed"}),
            '"flat3b" is not the Group of this Transaction. An edit keeps it in Flat 3B.'
            + USAGE
            + REPLY_AGAIN,
            id="another Group",
        ),
        pytest.param(
            problem(422, "validation_failed", {"note": "note_too_long"}),
            f"A Note has at most 200 characters, and this one is longer.{USAGE}{REPLY_AGAIN}",
            id="long Note",
        ),
        pytest.param(
            problem(422, "validation_failed", {"category_id": "category_not_in_group"}),
            "Groceries is not a Category of Flat 3B. Name another one." + REPLY_AGAIN,
            id="Category",
        ),
        pytest.param(
            problem(422, "validation_failed", {"split": "member_not_in_group"}),
            "Someone in this Expense is no longer a Member of Flat 3B. Send the command again."
            + REPLY_AGAIN,
            id="Member",
        ),
        # The ticket doesn't have this one, but the contract does.
        pytest.param(
            problem(409, "former_member_affected"),
            "A Former Member has a part in this Transaction, so an edit can't change their part."
            " Nothing was changed." + REPLY_AGAIN,
            id="Former Member",
        ),
    ],
)
async def test_a_refused_edit_gets_a_reply_that_says_why(
    refusal: httpx.Response,
    text: str,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.refuse_edit(refusal)

    await reply(NEW_COMMAND, bot, backend, sender=ANA)

    assert answer_of(telegram).text == text
    assert logs.getvalue() == ""


async def test_an_edit_without_an_answer_asks_to_check_first(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES))
    backend.lose_edit_answer()

    await reply(NEW_COMMAND, bot, backend)

    assert answer_of(telegram).text == (
        "I couldn't confirm that this edit was saved."
        " Check /balance@kitty_test_bot here, or /account in our private chat, before you send it"
        " again." + REPLY_AGAIN
    )
    assert logs.messages("WARNING") == ["An edit failed"]


async def test_a_reply_that_never_reaches_the_edit_can_be_sent_again(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.stop_answering()

    await reply(NEW_COMMAND, bot, backend)

    assert answer_of(telegram).text == (
        "Something went wrong on our side. Please send your command again shortly." + REPLY_AGAIN
    )
    assert backend.writes == []
    assert logs.messages("WARNING") == ["A command failed"]


# --- Who replies ---


async def test_someone_else_than_the_person_who_tapped_can_reply(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    await tap_button(bot, backend, sender=FROM_BEN)
    question = asked(telegram)
    telegram.calls.clear()
    answer_directory(backend, me="Cara")

    to = as_message(question, TELEGRAM_GROUP)
    await reply(NEW_COMMAND, bot, backend, sender=CARA, to=to)

    assert backend.writes == [edit_write(NEW_BODY, actor="5550003")]
    assert changed_receipt(telegram) == EDITED_RECEIPT


async def test_a_replier_who_cannot_see_the_expense_learns_nothing_about_it(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(problem(404, "not_found"))

    await reply(NEW_COMMAND, bot, backend, sender=CARA)

    assert answer_of(telegram).text == NOT_FOUND
    assert backend.calls == ["getTransaction"]


async def test_a_replier_who_is_not_a_user_is_asked_to_sign_up_in_the_private_chat(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(problem(403, "actor_not_registered"))

    await reply(NEW_COMMAND, bot, backend, sender=CARA)

    assert answer_of(telegram).text.startswith("You need to sign up before you can use Kitty here.")


# --- A chat that became a supergroup ---

OLD_CHAT = {"id": -735100200, "type": "group", "title": "Flat 3B"}
NEW_CHAT = {"id": -1007351002003, "type": "supergroup", "title": "Flat 3B"}


def upgraded(method: TelegramMethod[Any]) -> TelegramMigrateToChat:
    """The refusal of a new message to the old chat id."""
    return TelegramMigrateToChat(
        method,
        "Bad Request: group chat was upgraded to a supergroup chat",
        migrate_to_chat_id=-1007351002003,
    )


@pytest.mark.parametrize("migrates_before_the_tap", [True, False])
async def test_the_receipt_changes_with_the_old_chat_id_after_a_migration(
    migrates_before_the_tap: bool, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    if migrates_before_the_tap:
        telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))
    await tap_button(bot, backend, OLD_CHAT)
    questions = [call for call in telegram.calls if isinstance(call, SendMessage)]
    tried = [OLD_CHAT, NEW_CHAT] if migrates_before_the_tap else [OLD_CHAT]
    assert [each.chat_id for each in questions] == [chat["id"] for chat in tried]
    question = questions[-1]
    assert question.text.endswith(f"\nReference: {SHORT_ID}:1:3:-735100200:7")
    assert question.reply_markup == ForceReply(selective=True)
    assert ("code", COMMAND) in entity_texts(question)
    telegram.calls.clear()

    await reply(NEW_COMMAND, bot, backend, NEW_CHAT, to=as_message(question, NEW_CHAT))

    body = NEW_BODY | {"origin_chat_id": "-1007351002003"}
    assert backend.writes == [edit_write(body, "tg:-1007351002003:12")]
    assert changed_receipt(telegram, OLD_CHAT) == EDITED_RECEIPT


# --- What the bot can't change any more, and the private line ---


PLACES = pytest.mark.parametrize(
    ("place", "thread_id"),
    [
        pytest.param(IN_TOPIC, 31, id="a topic"),
        pytest.param(IN_REPLY_THREAD, None, id="a thread of replies"),
        pytest.param({}, None, id="no thread"),
    ],
)


@PLACES
async def test_the_command_to_copy_goes_to_the_topic_of_the_receipt(
    place: dict[str, Any],
    thread_id: int | None,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))

    await tap_button(bot, backend, place=place)

    assert asked(telegram).message_thread_id == thread_id


@PLACES
async def test_a_new_receipt_after_an_edit_goes_to_the_topic_of_the_reply(
    place: dict[str, Any],
    thread_id: int | None,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.refuse(EditMessageText, "Bad Request: message can't be edited")

    await reply({"text": NEW_COMMAND} | place, bot, backend)

    receipt = telegram.calls[-1]
    assert isinstance(receipt, SendMessage)
    assert (receipt.text, receipt.message_thread_id) == (EDITED_RECEIPT, thread_id)


async def test_only_the_chat_of_the_reply_gets_its_topic_after_a_migration(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.refuse(EditMessageText, "Bad Request: message can't be edited")
    telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))
    old_reference = GROUP_REFERENCE.replace("-1001234567890", "-735100200")
    to = question_message(question_text(old_reference))

    await reply({"text": NEW_COMMAND} | IN_TOPIC, bot, backend, NEW_CHAT, to=to)

    receipts = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert [(receipt.chat_id, receipt.message_thread_id) for receipt in receipts] == [
        (OLD_CHAT["id"], None),
        (NEW_CHAT["id"], 31),
    ]


async def test_a_topic_of_the_old_chat_does_not_go_to_the_new_one(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))

    await tap_button(bot, backend, OLD_CHAT, place=IN_TOPIC)

    questions = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert [(question.chat_id, question.message_thread_id) for question in questions] == [
        (OLD_CHAT["id"], 31),
        (NEW_CHAT["id"], None),
    ]


@pytest.mark.parametrize("is_migrated", [False, True])
async def test_a_receipt_that_telegram_cannot_change_gets_a_new_message(
    is_migrated: bool, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.refuse(EditMessageText, "Bad Request: message can't be edited")
    chat, to = TELEGRAM_GROUP, question_message()
    if is_migrated:
        telegram.fail_sends(str(OLD_CHAT["id"]), upgraded(SendMessage(chat_id=1, text="x")))
        old_reference = GROUP_REFERENCE.replace("-1001234567890", "-735100200")
        chat, to = NEW_CHAT, question_message(question_text(old_reference))

    await reply(NEW_COMMAND, bot, backend, chat, to=to)

    receipt = telegram.calls[-1]
    assert isinstance(receipt, SendMessage)
    assert (receipt.chat_id, receipt.text) == (chat["id"], EDITED_RECEIPT)
    assert buttons(receipt) == receipt_buttons(revision=2)


async def test_the_receipt_changes_after_the_wait_that_telegram_asks_for(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, time: FakeTime, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.fail_next(EditMessageText, rate_limited(20), rate_limited(40))

    await reply(NEW_COMMAND, bot, backend, time=time)

    assert time.now == 60
    assert [type(call) for call in telegram.calls] == [EditMessageText] * 3
    del telegram.calls[:2]
    assert changed_receipt(telegram) == EDITED_RECEIPT
    assert logs.getvalue() == ""


async def test_the_new_message_for_a_receipt_waits_for_telegram_too(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, time: FakeTime
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.refuse(EditMessageText, "Bad Request: message can't be edited")
    telegram.fail_next(SendMessage, rate_limited(20))

    await reply(NEW_COMMAND, bot, backend, time=time)

    assert time.now == 20
    receipts = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert [receipt.text for receipt in receipts] == [EDITED_RECEIPT] * 2


@pytest.mark.parametrize(
    ("limits", "waited"),
    [
        pytest.param([61], 0, id="one long wait"),
        pytest.param([40, 21], 40, id="two waits that are too long together"),
        pytest.param([1, 1, 1], 2, id="too many tries"),
    ],
)
async def test_the_sender_hears_that_the_edit_was_saved_if_the_receipt_cannot_change_soon(
    limits: list[int],
    waited: int,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
    time: FakeTime,
    logs: LogOutput,
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    backend.answer_edit(EDITED_FOR_BEN)
    telegram.fail_next(EditMessageText, *(rate_limited(seconds) for seconds in limits))

    await reply(NEW_COMMAND, bot, backend, time=time)

    assert time.now == waited
    *changes, private = telegram.calls
    assert [type(call) for call in changes] == [EditMessageText] * len(limits)
    # Telegram limits the group chat, and not the private one.
    assert isinstance(private, SendMessage)
    assert private.chat_id == BEN["id"]
    assert private.text == (
        "Your edit was saved, but Telegram didn't let me change the receipt."
        " Tap a button on the receipt to see the Transaction as it is now."
    )
    assert logs.messages("WARNING") == ["Telegram made the bot wait too long to send a message"]


async def test_the_command_to_copy_waits_for_telegram_too(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, time: FakeTime
) -> None:
    backend.answer_read(read_transaction(GROCERIES_FOR_BEN))
    telegram.fail_next(SendMessage, rate_limited(5))

    await tap_button(bot, backend, time=time)

    assert time.now == 5
    del telegram.calls[1]
    assert COMMAND in asked(telegram).text


def with_account(item: dict[str, object], paid_from: dict[str, object] | None) -> dict[str, object]:
    """Show an Expense to Ana with this Account, or with none if she isn't the Payer."""
    seen = shared_expense("Groceries", SHARES, paid_from=paid_from)["my_account"]
    return item | {"my_account": seen}


@pytest.mark.parametrize(
    ("before", "after", "private_text"),
    [
        pytest.param(CASH, BANK, "Paid from your Bank", id="another Account"),
        pytest.param(None, CASH, "Paid from your Cash (default)", id="Ana is the Payer now"),
        pytest.param(BANK, BANK, None, id="the same Account"),
        pytest.param(None, None, None, id="no Account"),
        pytest.param(CASH, None, None, id="Ana isn't the Payer any more"),
    ],
)
async def test_the_private_line_comes_only_if_the_account_of_the_sender_changed(
    before: dict[str, object] | None,
    after: dict[str, object] | None,
    private_text: str | None,
    bot: Bot,
    telegram: FakeTelegram,
    backend: FakeBackend,
) -> None:
    backend.answer_read(read_transaction(with_account(GROCERIES, before)))
    backend.answer_edit(with_account(EDITED, after))

    await reply(NEW_COMMAND, bot, backend, sender=ANA)

    change, *private = telegram.calls
    assert isinstance(change, EditMessageText)
    assert change.text == EDITED_RECEIPT
    sent_privately = [
        (call.chat_id, call.text) for call in private if isinstance(call, SendMessage)
    ]
    assert sent_privately == ([] if private_text is None else [(5550001, private_text)])
    assert len(private) == len(sent_privately)


async def test_a_private_line_that_telegram_refuses_is_only_logged(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.answer_read(read_transaction(with_account(GROCERIES, CASH)))
    backend.answer_edit(EDITED)
    blocked = TelegramForbiddenError(SendMessage(chat_id=1, text="x"), "Forbidden: bot was blocked")
    telegram.fail_sends("5550001", blocked)

    await reply(NEW_COMMAND, bot, backend, sender=ANA)

    assert logs.messages("WARNING") == ["The bot couldn't send the private part of a reply"]
