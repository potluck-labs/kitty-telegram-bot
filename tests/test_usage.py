"""The reply to a command that the bot can't use."""

import re

import pytest

from kitty_bot.parser import parse_command
from kitty_bot.usage import usage_reply


def reply_to(text: str) -> str:
    draft = parse_command(text)
    assert draft is not None
    assert draft.problems
    return usage_reply(draft)


@pytest.mark.parametrize(
    ("text", "usage", "example"),
    [
        (
            "/expense",
            "/expense <amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]",
            "/expense 36.90 eating-out at:Pizza Hut on:20.11 18:30",
        ),
        (
            "/transfer",
            "/transfer <amount> <from-account> <to-account> [on:] [note:]",
            "/transfer 200 bank cash note:for the market",
        ),
        (
            "/income",
            "/income <amount> [account] [on:] [note:]",
            "/income 2400 bank note:salary november",
        ),
        ("/timezone New York", "/timezone [zone]", "/timezone lisbon"),
        (
            "/account new",
            "/account new <name> [opening balance]",
            "/account new bank 150",
        ),
        (
            "/account rename",
            "/account rename <name> <new name>",
            "/account rename visa Credit card",
        ),
        ("/account opening", "/account opening <name> <amount>", "/account opening cash 40"),
        ("/account default", "/account default <name>", "/account default cash"),
        ("/account close", "/account close <name>", "/account close revolut"),
        ("/account reopen", "/account reopen <name>", "/account reopen revolut"),
        ("/account delete", "/account delete <name>", "/account delete credit-card"),
    ],
)
def test_the_reply_ends_with_the_usage_line_and_an_example_that_works(
    text: str, usage: str, example: str
) -> None:
    assert reply_to(text).endswith(f"\n\nUsage: {usage}\nExample: {example}")

    draft = parse_command(example)
    assert draft is not None
    assert draft.problems == ()


@pytest.mark.parametrize("text", ["/account bank", "/account when:now"])
def test_account_without_a_known_action_gets_every_usage_line(text: str) -> None:
    usage = """

Usage:
/account
/account new <name> [opening balance]
/account rename <name> <new name>
/account opening <name> <amount>
/account default <name>
/account close <name>
/account reopen <name>
/account delete <name>
Example: /account new bank 150"""

    assert reply_to(text).endswith(usage)


@pytest.mark.parametrize(
    ("text", "explanation"),
    [
        ("/expense groceries 8", '"groceries" is not an amount. Type it like 36.90.'),
        (
            "/expense 1,000 rent",
            '"1,000" doesn\'t work as an amount. Type thousands without a separator, such as 1000.'
            " Use at most two decimals, such as 36.90.",
        ),
        # This person can mean €36.90 or €36,901.
        (
            "/expense 36.901 rent",
            '"36.901" doesn\'t work as an amount. Type thousands without a separator, such as 1000.'
            " Use at most two decimals, such as 36.90.",
        ),
        (
            "/expense 1234567890 rent",
            '"1234567890" is too large. An amount has at most 9 digits before the decimals.',
        ),
        ("/expense 0 rent", '"0" is not above zero, and the amount must be.'),
        ("/expense 12", "Something is missing from the command."),
        (
            "/expense 12 eating out",
            'The command has no place for "out".'
            " Type a name with hyphens instead of spaces, such as eating-out.",
        ),
        (
            "/expense 12 groceries when:yesterday",
            '"when:" is not an option of this command.'
            " Its options are at:, by:, from:, split:, in:, on:, and note:.",
        ),
        (
            "/transfer 200 bank cash from:visa",
            '"from:" is not an option of this command. Its options are on: and note:.',
        ),
        ("/timezone lisbon on:today", '"on:" is not an option. This command has none.'),
        ("/expense 12 rent at:a At:b", '"At:" is there more than once.'),
        ("/expense 12 rent from:", '"from:" has nothing after it.'),
        (
            "/account show",
            '"show" is not something /account does.'
            " It has new, rename, opening, default, close, reopen, and delete.",
        ),
        (
            "/expense 12 rent\n/expense 5 household",
            "A command is one line. Send each command as its own message.",
        ),
    ],
)
def test_the_reply_starts_with_what_is_wrong(text: str, explanation: str) -> None:
    assert reply_to(text).partition("\n\n")[0] == explanation


def test_each_problem_gets_its_own_line() -> None:
    explanations = reply_to("/expense 0 rent from:").partition("\n\n")[0]

    assert explanations.split("\n") == [
        '"0" is not above zero, and the amount must be.',
        '"from:" has nothing after it.',
    ]


@pytest.mark.parametrize(
    "text",
    [
        "/expense " + "9" * 4000,
        "/expense 12 rent " + "x" * 4000,
        "/expense 12 rent " + "a: " * 1300,
    ],
)
def test_the_reply_to_the_longest_message_still_fits_in_one(text: str) -> None:
    assert len(reply_to(text)) < 4096


def test_a_long_input_is_cut() -> None:
    assert re.match(r'"x{40}…" is not an amount', reply_to("/expense " + "x" * 4000 + " rent"))
