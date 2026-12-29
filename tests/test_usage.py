"""The reply to a command that the bot can't use."""

import re
from datetime import datetime

import pytest
from aiogram.utils.formatting import sizeof

from kitty_bot.drafts import DraftProblem, NameProblemKind
from kitty_bot.happened_at import DateProblem, read_happened_at
from tests.harness.commands import parse_command, usage_reply


def reply_to(text: str) -> str:
    draft = parse_command(text)
    assert draft is not None
    assert draft.problems
    return usage_reply(text)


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
        (
            "/loan",
            "/loan <amount> <borrower> [by:] [from:] [into:] [in:] [on:] [note:]",
            "/loan 50 @ben note:for the deposit",
        ),
        (
            "/settle",
            "/settle <amount> <payee> [shared|loan] [by:] [from:] [into:] [in:] [on:] [note:]",
            "/settle 23.40 @ana",
        ),
        ("/balance x", "/balance [in:]", "/balance in:flat-3b"),
        ("/timezone lisbon on:today", "/timezone [zone]", "/timezone lisbon"),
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
        ("/group new", "/group new <name>", "/group new Lisbon trip"),
        ("/group invite new", "/group invite [in:]", "/group invite in:flat-3b"),
        ("/group rename", "/group rename <name> [in:]", "/group rename Flat 3C"),
        ("/group link x", "/group link [in:]", "/group link in:flat-3b"),
        ("/member add", "/member add <name> [in:]", "/member add Dad"),
        (
            "/member rename dad",
            "/member rename <name> <new name> [in:]",
            "/member rename me Benny",
        ),
        ("/group unlink x", "/group unlink [in:]", "/group unlink in:flat-3b"),
    ],
)
def test_the_reply_ends_with_the_usage_line_and_an_example_that_works(
    text: str, usage: str, example: str
) -> None:
    assert reply_to(text).endswith(f"\n\nUsage: {usage}\nExample: {example}")

    draft = parse_command(example)
    assert draft is not None
    assert draft.problems == ()


@pytest.mark.parametrize(
    "command",
    [
        "/expense",
        "/transfer",
        "/income",
        "/loan",
        "/settle",
        "/balance",
        "/group",
        "/member",
        "/timezone",
    ],
)
def test_the_usage_line_names_every_option_of_the_command(command: str) -> None:
    text = f"{command} x:1"
    draft = parse_command(text)
    assert draft is not None
    [options] = [problem.candidates for problem in draft.problems if problem.input == "x:"]

    _, _, usage = usage_reply(text).partition("\n\nUsage:")

    # Several actions of a command can have the same option.
    assert tuple(dict.fromkeys(re.findall(r"\[(\w+:)\]", usage))) == options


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
        ("/group on:today", '"on:" is not an option of this command. Its option is in:.'),
        ("/expense 12 rent at:a At:b", '"At:" is there more than once.'),
        ("/expense 12 rent from:", '"from:" has nothing after it.'),
        (
            "/account show",
            '"show" is not something /account does.'
            " Its actions are new, rename, opening, default, close, reopen, and delete.",
        ),
        (
            "/expense 12 rent\n/expense 5 household",
            "A command is one line. Send each command as its own message.",
        ),
        (
            f"/expense 12 rent note:{'x' * 201}",
            "A Note has at most 200 characters, and this one is longer.",
        ),
        (
            "/expense 36.90 groceries split:@ana=20,@ben=50%",
            "A Split can't mix amounts and percentages."
            " Give every Member an amount, or give every Member a percentage.",
        ),
        (
            "/expense 36.90 groceries split:@ana=20,@ben",
            '"@ana=20,@ben" doesn\'t work as a Split.'
            " Type it like @ana,@ben or @ana=20,@ben=16.90 or @ana=60%,@ben=40%.",
        ),
        (
            "/expense 36.90 groceries split:@ana=20,@ben=16",
            '"@ana=20,@ben=16" doesn\'t add up.'
            " Amounts must add up to the amount of the Expense, and percentages to 100.",
        ),
        ("/expense 12 rent split:@ana,Ana", '"Ana" is in the Split more than once.'),
        (
            "/expense 12 rent split:@ana=33.5%,@ben=66.5%",
            '"33.5%" doesn\'t work as a percentage. Type a whole number from 1 to 100,'
            " such as 60%.\n"
            '"66.5%" doesn\'t work as a percentage. Type a whole number from 1 to 100,'
            " such as 60%.",
        ),
    ],
)
def test_the_reply_starts_with_what_is_wrong(text: str, explanation: str) -> None:
    assert reply_to(text).partition("\n\n")[0] == explanation


def reply_about(*problems: DraftProblem) -> str:
    return usage_reply("/expense 12 rent", *problems)


@pytest.mark.parametrize(
    ("problem", "explanation"),
    [
        (
            DraftProblem(
                kind=NameProblemKind.UNKNOWN_CATEGORY,
                input="pharmacy",
                candidates=("Health", "Groceries", "Gifts"),
            ),
            'No Category is named "pharmacy". The closest are Health, Groceries, and Gifts.',
        ),
        (
            DraftProblem(kind=NameProblemKind.UNKNOWN_CATEGORY, input="pharmacy"),
            'No Category is named "pharmacy".',
        ),
        (
            DraftProblem(kind=NameProblemKind.UNKNOWN_ACCOUNT, input="visa", candidates=("Bank",)),
            'No Account is named "visa". The closest is Bank.',
        ),
        (
            DraftProblem(kind=NameProblemKind.UNKNOWN_ACCOUNT, input="visa"),
            'No Account is named "visa". Add an Account with /account new.',
        ),
        (
            DraftProblem(
                kind=NameProblemKind.UNKNOWN_GROUP, input="work", candidates=("Personal",)
            ),
            'No Group is named "work". The closest is Personal.',
        ),
        (
            DraftProblem(
                kind=NameProblemKind.UNKNOWN_MEMBER, input="jo", candidates=("Jonas", "Ana")
            ),
            'No Member is named "jo". Type the whole name or username.'
            " The closest are Jonas and Ana.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_MATCHES, input="h", candidates=("Household", "Health")
            ),
            '"h" could be Household or Health.',
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_ACCOUNTS, input="ca", candidates=("Cash", "Card")
            ),
            '"ca" could be Cash or Card.',
        ),
        (
            DraftProblem(
                kind=NameProblemKind.UNTRACKED_MONEY, input="untracked", candidates=("Cash", "Bank")
            ),
            "Untracked money can't be picked. You can pick Cash or Bank.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.UNTRACKED_MONEY, input="untracked", candidates=("Cash",)
            ),
            "Untracked money can't be picked. You can pick Cash.",
        ),
        (
            DraftProblem(kind=NameProblemKind.UNTRACKED_MONEY, input="untracked"),
            "Untracked money can't be picked. Add an Account with /account new.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.CLOSED_ACCOUNT, input="cred", candidates=("Credit card",)
            ),
            "Credit card is closed. Open it again with /account reopen credit-card.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.NO_GROUP_HAS_ALL,
                input="cara, dan",
                candidates=("Flat 3B", "Work"),
            ),
            'No Group has all of "cara, dan". Some of them are in Flat 3B and Work.',
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL,
                input="@ben",
                candidates=("Flat 3B", "Lisbon trip"),
            ),
            '"@ben" fits more than one Group: Flat 3B and Lisbon trip.'
            " Name one with in:, such as in:flat-3b.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS, input="", candidates=("Flat 3B", "Lisbon trip")
            ),
            "You are in more than one Group: Flat 3B and Lisbon trip."
            " Name one with in:, such as in:flat-3b.",
        ),
        (
            DraftProblem(kind=NameProblemKind.ONLY_PERSONAL_GROUP, input=""),
            "You have no Group besides your Personal Group. Make one with /group new <name>.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.NOT_THE_LINKED_GROUP, input="lisbon", candidates=("Flat 3B",)
            ),
            '"lisbon" is not the Group of this chat. Here you can manage only Flat 3B.'
            " For another Group, send the command in our private chat.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.UNKNOWN_TIME_ZONE,
                input="lisboa",
                candidates=("Europe/Lisbon", "Africa/Lagos"),
            ),
            'No time zone is named "lisboa". The closest are Europe/Lisbon and Africa/Lagos.',
        ),
        (
            DraftProblem(kind=NameProblemKind.UTC_OFFSET, input="+01:00"),
            "UTC offsets don't follow summer time. Send a city, such as /timezone lisbon.",
        ),
    ],
)
def test_the_reply_says_what_is_wrong_with_a_name(problem: DraftProblem, explanation: str) -> None:
    assert reply_about(problem).partition("\n\n")[0] == explanation


@pytest.mark.parametrize(
    ("text", "explanation"),
    [
        (
            "tomorrow",
            '"tomorrow" doesn\'t work as a date.'
            " Type it like 20.11 or 20.11 18:30, or type yesterday.",
        ),
        (
            "11/20",
            'No calendar or clock has "11/20". The day comes before the month, such as 20.11.',
        ),
        # `today` gets this before 12:00.
        ("today", '"today" is in the future. A date without a time means 12:00.'),
    ],
)
def test_the_reply_says_what_is_wrong_with_a_date(text: str, explanation: str) -> None:
    # 09:00 in Berlin.
    sent_at = datetime.fromisoformat("2026-11-20T08:00:00Z")
    problem = read_happened_at(text, sent_at, "Europe/Berlin")

    assert isinstance(problem, DateProblem)
    assert reply_about(DraftProblem.of(problem)).partition("\n\n")[0] == explanation


@pytest.mark.parametrize(
    ("problem", "explanation"),
    [
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL,
                input="@ben",
                candidates=("Flat", "flat"),
            ),
            '"@ben" fits more than one Group: Flat and flat.'
            " Their names match, so one of them needs a new name.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS, input="", candidates=("Flat", "flat")
            ),
            "You are in more than one Group: Flat and flat."
            " Their names match, so one of them needs a new name.",
        ),
        # `in:flat` still fits two Groups, but `in:lisbon-trip` fits one.
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL,
                input="@ben",
                candidates=("Flat", "flat", "Lisbon trip"),
            ),
            '"@ben" fits more than one Group: Flat, flat, and Lisbon trip.'
            " Name one with in:, such as in:lisbon-trip.",
        ),
        (
            DraftProblem(
                kind=NameProblemKind.SEVERAL_MATCHES, input="flat", candidates=("Flat", "flat")
            ),
            '"flat" could be Flat or flat. Their names match, so one of them needs a new name.',
        ),
    ],
)
def test_the_reply_never_suggests_a_group_name_that_fits_two_groups(
    problem: DraftProblem, explanation: str
) -> None:
    assert reply_about(problem).partition("\n\n")[0] == explanation


def test_a_long_list_of_long_names_still_fits_in_one_message() -> None:
    """A User can be in 50 Groups, and a name can have 64 characters."""
    names = tuple(f"{number} {'x' * 61}" for number in range(10, 60))
    groups = DraftProblem(
        kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL, input="x" * 4000, candidates=names
    )

    reply = reply_about(*[groups] * 5)

    assert len(reply) < 4096
    assert "and 40 more" in reply


def test_the_reply_about_untracked_money_lists_every_account() -> None:
    names = [f"Account {number}" for number in range(1, 21)]
    problem = DraftProblem(
        kind=NameProblemKind.UNTRACKED_MONEY, input="untracked", candidates=tuple(names)
    )

    explanation = reply_about(problem).partition("\n\n")[0]

    assert explanation == (
        f"Untracked money can't be picked. You can pick {', '.join(names[:19])}, or Account 20."
    )


@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
def test_the_longest_list_of_accounts_still_fits_in_one_message(letter: str) -> None:
    """A User can have 20 Accounts. Telegram counts a money bag as two characters."""
    accounts = tuple(f"{number} {letter * 61}" for number in range(10, 30))
    untracked = DraftProblem(
        kind=NameProblemKind.UNTRACKED_MONEY, input="untracked", candidates=accounts
    )
    others = [
        DraftProblem(
            kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL,
            input=f"{number}{letter * 2000}",
            candidates=accounts,
        )
        for number in range(4)
    ]

    # `/transfer 5 untracked untracked` has the first problem twice.
    for problems in ([untracked, untracked], [untracked, *others]):
        reply = reply_about(*problems)
        assert all(f"{number} {letter}" in reply for number in range(10, 30))
        assert sizeof(reply) <= 4096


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
