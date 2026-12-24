"""Whole updates with `/start` go into the dispatcher, and the privacy notice comes out."""

from typing import Any

import pytest
from aiogram import Bot
from aiogram.methods import SendMessage
from aiogram.types import Message, Update

from kitty_bot.dispatcher import build_dispatcher
from tests.harness.backend import FakeBackend
from tests.harness.logs import LogOutput
from tests.harness.telegram import FakeTelegram, buttons, start_up
from tests.harness.updates import ANA, PRIVATE, TELEGRAM_GROUP, assert_no_trace, message


@pytest.fixture(autouse=True)
def canned_answers(telegram: FakeTelegram) -> None:
    telegram.answer(SendMessage, Message.model_validate(message(None)))


async def send(text: str, bot: Bot, backend: FakeBackend, chat: dict[str, Any] = PRIVATE) -> None:
    update = Update.model_validate({"update_id": 1, "message": message(ANA, chat, text)})
    await build_dispatcher(frozenset({5550001}), backend).feed_update(bot, update)


def sent(telegram: FakeTelegram) -> list[SendMessage]:
    """Every call the bot made. Each one must send a message to Ana."""
    messages = [call for call in telegram.calls if isinstance(call, SendMessage)]
    assert messages == telegram.calls
    assert {call.chat_id for call in messages} <= {5550001}
    return messages


@pytest.mark.parametrize("text", ["/start", "/start@kitty_test_bot", "/start from_a_link"])
async def test_start_in_a_private_chat_shows_the_notice_with_an_agree_button(
    text: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(3, "Kitty keeps your name.")
    await start_up(bot, telegram)

    await send(text, bot, backend)

    assert backend.calls == ["getPrivacyNotice"]
    [notice] = sent(telegram)
    assert notice.text == "Kitty keeps your name."
    assert buttons(notice) == [("I agree", "sign_up:3")]


async def test_start_that_names_another_bot_leaves_no_trace(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await start_up(bot, telegram)

    await send("/start@other_bot", bot, backend)

    assert_no_trace(telegram, backend, logs)


@pytest.mark.parametrize("text", ["/start", "/start@kitty_test_bot"])
@pytest.mark.parametrize("kind", ["group", "supergroup"])
async def test_start_in_a_telegram_group_leaves_no_trace(
    text: str, kind: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend, logs: LogOutput
) -> None:
    await send(text, bot, backend, TELEGRAM_GROUP | {"type": kind})

    assert_no_trace(telegram, backend, logs)


async def test_start_shows_a_short_error_when_the_backend_fails(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.stop_answering()

    await send("/start", bot, backend)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send /start again shortly."
    assert buttons(error) == []


@pytest.mark.parametrize("markdown", ["", " \n", "![](https://kitty.example/cat.png)"])
async def test_start_shows_a_short_error_when_the_notice_has_no_text(
    markdown: str, bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(1, markdown)

    await send("/start", bot, backend)

    [error] = sent(telegram)
    assert error.text == "Something went wrong on our side. Please send /start again shortly."
    assert buttons(error) == []


async def test_a_backend_failure_is_logged_without_the_sender(
    bot: Bot, backend: FakeBackend, logs: LogOutput
) -> None:
    backend.stop_answering()

    await send("/start", bot, backend)

    assert len(logs.messages("WARNING")) == 1
    for personal in ("5550001", "Ana", "ana_berlin"):
        assert personal not in logs.getvalue()


def formatted(call: SendMessage) -> list[tuple[str, str]]:
    """The parts of the text that have formatting, as Telegram will cut them out."""
    return [(entity.type, entity.extract_from(call.text)) for entity in call.entities or []]


NOTICE = """\
# Privacy notice 🐱

Kitty keeps your **name** and
your *currency*, and never `tokens`.\\
Ask us anything.

## What we keep

- Your name
- Your **Accounts**
  1. Cash
  2. Bank

> Nothing is sold.

```
/erase
```

---

Read [the full text](https://kitty.example/privacy) or [write to us](mailto:hi@kitty.example).
Or <hi@kitty.example>.
"""


async def test_the_markdown_of_the_notice_becomes_telegram_formatting(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(1, NOTICE)

    await send("/start", bot, backend)

    [notice] = sent(telegram)
    assert (
        notice.text
        == """\
Privacy notice 🐱

Kitty keeps your name and your currency, and never tokens.
Ask us anything.

What we keep

• Your name
• Your Accounts
  1. Cash
  2. Bank

Nothing is sold.

/erase

───

Read the full text or write to us (hi@kitty.example). Or hi@kitty.example."""
    )
    assert formatted(notice) == [
        ("bold", "Privacy notice 🐱"),
        ("bold", "name"),
        ("italic", "currency"),
        ("code", "tokens"),
        ("bold", "What we keep"),
        ("bold", "Accounts"),
        ("blockquote", "Nothing is sold."),
        ("pre", "/erase"),
        ("text_link", "the full text"),
    ]
    [link] = [entity for entity in notice.entities or [] if entity.type == "text_link"]
    assert link.url == "https://kitty.example/privacy"


async def test_special_characters_in_the_notice_arrive_as_they_are(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    text = "1.5 * 2 = 3! <b>a</b> & snake_case [x] (y) {z} ~ | + - # > 100%"
    backend.answer_privacy_notice(1, text + r" \*star\*")

    await send("/start", bot, backend)

    [notice] = sent(telegram)
    assert notice.text == text + " *star*"
    assert formatted(notice) == []
    assert notice.parse_mode is None


async def test_a_notice_too_long_for_one_message_is_split_with_the_button_on_the_last(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    first, second, third = "a" * 3000, "b" * 2000, "c" * 2000
    backend.answer_privacy_notice(3, f"{first}\n\n**{second}**\n\n{third}\n\n*the end*")

    await send("/start", bot, backend)

    one, two = sent(telegram)
    assert one.text == first
    assert two.text == f"{second}\n\n{third}\n\nthe end"
    assert formatted(one) == []
    assert formatted(two) == [("bold", second), ("italic", "the end")]
    assert buttons(one) == []
    assert buttons(two) == [("I agree", "sign_up:3")]


async def test_a_long_paragraph_is_split_between_words(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(1, "**" + " ".join(["privacy"] * 1000) + "**")

    await send("/start", bot, backend)

    # 512 words of 7 letters and the 511 spaces between them make 4,095 characters.
    words = [call.text.split(" ") for call in sent(telegram)]
    assert words == [["privacy"] * 512, ["privacy"] * 488]
    assert [formatted(call) for call in sent(telegram)] == [
        [("bold", call.text)] for call in sent(telegram)
    ]


@pytest.mark.parametrize(
    ("markdown", "sizes"),
    [
        pytest.param("x" * 4096, [4096], id="exactly one message"),
        pytest.param("x" * 4097, [4096, 1], id="one character too long"),
        # Telegram counts UTF-16 code units, and a cat has two of them.
        pytest.param("🐱" * 2048, [2048], id="exactly one message of emoji"),
        pytest.param("x" + "🐱" * 2048, [2048, 1], id="an emoji across the limit"),
    ],
)
async def test_text_with_no_place_to_break_is_split_at_the_limit(
    markdown: str, sizes: list[int], bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(1, markdown)

    await send("/start", bot, backend)

    texts = [call.text for call in sent(telegram)]
    assert [len(text) for text in texts] == sizes
    assert "".join(texts) == markdown


async def test_a_table_in_the_notice_becomes_one_block_of_lines_for_each_row(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    table = """\
| Data | Why | Kept for |
|---|:-:|--:|
| Your **name** | To show it to Members | Until Erasure |
| Amounts \\| dates | | 10 years |
"""
    backend.answer_privacy_notice(1, f"What we keep:\n\n{table}\nNothing else.")

    await send("/start", bot, backend)

    [notice] = sent(telegram)
    assert (
        notice.text
        == """\
What we keep:

Data: Your name
Why: To show it to Members
Kept for: Until Erasure

Data: Amounts | dates
Kept for: 10 years

Nothing else."""
    )
    assert formatted(notice) == [
        ("bold", "Data:"),
        ("bold", "name"),
        ("bold", "Why:"),
        ("bold", "Kept for:"),
        ("bold", "Data:"),
        ("bold", "Kept for:"),
    ]


async def test_a_table_with_only_a_header_row_keeps_its_text(
    bot: Bot, telegram: FakeTelegram, backend: FakeBackend
) -> None:
    backend.answer_privacy_notice(1, "| Data | Why |\n|---|---|")

    await send("/start", bot, backend)

    [notice] = sent(telegram)
    assert notice.text == "Data\nWhy"
