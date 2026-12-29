"""What the parser makes of a command's text."""

from typing import Annotated

import pytest
from pydantic import Field, TypeAdapter

from kitty_bot.amounts import AmountProblemKind
from kitty_bot.channel_api.models import BalanceKind
from kitty_bot.drafts import (
    AccountAction,
    AccountDraft,
    BalanceDraft,
    CommandDraft,
    CommandProblemKind,
    DraftProblem,
    ExpenseDraft,
    GroupAction,
    GroupDraft,
    IncomeDraft,
    LoanDraft,
    MemberAction,
    MemberDraft,
    SettleDraft,
    SplitDraft,
    SplitKind,
    SplitProblemKind,
    TimezoneDraft,
    TransferDraft,
)
from tests.harness.commands import parse_command


@pytest.mark.parametrize(
    ("text", "draft"),
    [
        (
            "/expense 36.90 eat at:Pizza Hut",
            ExpenseDraft(amount=3690, category="eat", merchant="Pizza Hut"),
        ),
        (
            "/expense 12 household note:light bulbs for the hall from:x",
            ExpenseDraft(amount=1200, category="household", note="light bulbs for the hall from:x"),
        ),
        (
            "/expense 12 groceries on:20.11 18:30",
            ExpenseDraft(amount=1200, category="groceries", on="20.11 18:30"),
        ),
    ],
)
def test_an_expense_becomes_a_draft(text: str, draft: CommandDraft) -> None:
    assert parse_command(text) == draft


EXPENSE_KEYS = ("at:", "by:", "from:", "split:", "in:", "on:", "note:")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "/expense groceries 8",
            DraftProblem(kind=AmountProblemKind.NOT_AN_AMOUNT, input="groceries"),
        ),
        (
            "/expense 1,000 rent",
            DraftProblem(kind=AmountProblemKind.THOUSANDS_SEPARATOR, input="1,000"),
        ),
        ("/expense 0 rent", DraftProblem(kind=AmountProblemKind.NOT_POSITIVE, input="0")),
        (
            "/expense 12 groceries when:yesterday",
            DraftProblem(
                kind=CommandProblemKind.UNKNOWN_OPTION, input="when:", candidates=EXPENSE_KEYS
            ),
        ),
        ("/expense", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/expense 12", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/expense 12 at:lidl", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        (
            "/expense 12 eating out late",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="out late"),
        ),
        # Without this problem, the Expense would quietly leave the Default Account.
        (
            "/expense 12 groceries from: at:lidl",
            DraftProblem(kind=CommandProblemKind.EMPTY_OPTION, input="from:"),
        ),
        (
            "/expense 12 groceries from:bank From:cash",
            DraftProblem(kind=CommandProblemKind.REPEATED_OPTION, input="From:"),
        ),
        # Without this problem, the second Expense would be lost with no word about it.
        (
            "/expense 12 groceries\n/expense 5 household",
            DraftProblem(kind=CommandProblemKind.MORE_LINES, input="/expense 5 household"),
        ),
    ],
)
def test_a_wrong_expense_has_one_problem(text: str, problem: DraftProblem) -> None:
    draft = parse_command(text)

    assert draft is not None
    assert draft.problems == (problem,)


@pytest.mark.parametrize(
    ("text", "draft"),
    [
        (
            "/expense 12 rent by:@ben split:@ana,@ben in:Flat 3B from:bank",
            ExpenseDraft(
                amount=1200,
                category="rent",
                payer="@ben",
                split=SplitDraft(kind=SplitKind.EQUAL, members=("@ana", "@ben")),
                group="Flat 3B",
                from_account="bank",
            ),
        ),
        (
            "/transfer 200 bank cash note:for the market",
            TransferDraft(
                amount=20000, from_account="bank", to_account="cash", note="for the market"
            ),
        ),
        (
            "/transfer 200 bank cash on:yesterday",
            TransferDraft(amount=20000, from_account="bank", to_account="cash", on="yesterday"),
        ),
        ("/income 50", IncomeDraft(amount=5000)),
        (
            "/income 2400 bank on:20.11 note:salary november",
            IncomeDraft(amount=240000, account="bank", on="20.11", note="salary november"),
        ),
        ("/loan 50 @ben", LoanDraft(amount=5000, receiver="@ben")),
        (
            "/loan 50 me by:@ana into:bank",
            LoanDraft(amount=5000, receiver="me", giver="@ana", into_account="bank"),
        ),
        (
            "/loan 50 ben-n by:me from:My bank in:Flat 3B on:20.11 18:30 note:deposit into:x",
            LoanDraft(
                amount=5000,
                receiver="ben-n",
                giver="me",
                from_account="My bank",
                group="Flat 3B",
                on="20.11 18:30",
                note="deposit into:x",
            ),
        ),
        ("/settle 23.40 @ana", SettleDraft(amount=2340, receiver="@ana")),
        (
            "/settle 23.40 me shared by:@ben",
            SettleDraft(amount=2340, receiver="me", giver="@ben", balance=BalanceKind.shared),
        ),
        (
            "/settle 50 ana-n Loan by:me from:My bank in:Flat 3B on:20.11 18:30 note:rent into:x",
            SettleDraft(
                amount=5000,
                receiver="ana-n",
                balance=BalanceKind.loan,
                giver="me",
                from_account="My bank",
                group="Flat 3B",
                on="20.11 18:30",
                note="rent into:x",
            ),
        ),
        # The payee comes first, so this names a Member.
        ("/settle 50 shared", SettleDraft(amount=5000, receiver="shared")),
        ("/balance", BalanceDraft()),
        ("/balance in:Flat 3B", BalanceDraft(group="Flat 3B")),
        ("/timezone", TimezoneDraft()),
        ("/timezone Europe/Lisbon", TimezoneDraft(zone="Europe/Lisbon")),
        ("/timezone +01:00", TimezoneDraft(zone="+01:00")),
        ("/timezone  New   York ", TimezoneDraft(zone="New York")),
        ("/timezone UTC +1", TimezoneDraft(zone="UTC +1")),
        ("/account", AccountDraft()),
        (
            "/account new Credit card",
            AccountDraft(action=AccountAction.NEW, new_name="Credit card"),
        ),
        (
            "/account new bank 150",
            AccountDraft(action=AccountAction.NEW, new_name="bank", opening_balance=15000),
        ),
        (
            "/account new visa -320",
            AccountDraft(action=AccountAction.NEW, new_name="visa", opening_balance=-32000),
        ),
        (
            "/account new cash 0",
            AccountDraft(action=AccountAction.NEW, new_name="cash", opening_balance=0),
        ),
        (
            "/account rename visa Credit card 2",
            AccountDraft(action=AccountAction.RENAME, account="visa", new_name="Credit card 2"),
        ),
        (
            "/account opening cash -40",
            AccountDraft(action=AccountAction.OPENING, account="cash", opening_balance=-4000),
        ),
        ("/account default cash", AccountDraft(action=AccountAction.DEFAULT, account="cash")),
        ("/account close bank", AccountDraft(action=AccountAction.CLOSE, account="bank")),
        ("/account reopen bank", AccountDraft(action=AccountAction.REOPEN, account="bank")),
        ("/account delete bank", AccountDraft(action=AccountAction.DELETE, account="bank")),
        ("/group", GroupDraft()),
        ("/group in:Lisbon trip", GroupDraft(group="Lisbon trip")),
        ("/group link in:lisbon", GroupDraft(action=GroupAction.LINK, group="lisbon")),
        ("/group unlink in:lisbon", GroupDraft(action=GroupAction.UNLINK, group="lisbon")),
        (
            "/group new Lisbon  trip",
            GroupDraft(action=GroupAction.NEW, new_name="Lisbon trip"),
        ),
        ("/group invite", GroupDraft(action=GroupAction.INVITE)),
        (
            "/group invite in:Lisbon trip",
            GroupDraft(action=GroupAction.INVITE, group="Lisbon trip"),
        ),
        (
            "/group new Trip in:flat",
            GroupDraft(action=GroupAction.NEW, new_name="Trip in:flat"),
        ),
        (
            "/group rename Lisbon  trip in:flat 3b",
            GroupDraft(action=GroupAction.RENAME, group="flat 3b", new_name="Lisbon trip"),
        ),
        ("/member", MemberDraft()),
        ("/member in:Lisbon trip", MemberDraft(group="Lisbon trip")),
        (
            "/member add Uncle  Tom in:flat 3b",
            MemberDraft(action=MemberAction.ADD, group="flat 3b", new_name="Uncle Tom"),
        ),
        (
            "/member rename ben-n Big  Ben in:flat 3b",
            MemberDraft(
                action=MemberAction.RENAME, group="flat 3b", member="ben-n", new_name="Big Ben"
            ),
        ),
    ],
)
def test_every_command_becomes_a_draft_without_problems(text: str, draft: CommandDraft) -> None:
    assert parse_command(text) == draft
    assert draft.problems == ()


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("/transfer 200 bank", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        (
            "/transfer 200 bank cash from:visa",
            DraftProblem(
                kind=CommandProblemKind.UNKNOWN_OPTION, input="from:", candidates=("on:", "note:")
            ),
        ),
        ("/income", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/loan 50", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/loan 50 by:@ben", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/loan 0 @ben", DraftProblem(kind=AmountProblemKind.NOT_POSITIVE, input="0")),
        (
            "/loan 50 Ben Novak",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="Novak"),
        ),
        # Without this problem, the Loan would quietly leave the Default Account.
        (
            "/loan 50 @ben from:",
            DraftProblem(kind=CommandProblemKind.EMPTY_OPTION, input="from:"),
        ),
        (
            "/loan 50 @ben split:me",
            DraftProblem(
                kind=CommandProblemKind.UNKNOWN_OPTION,
                input="split:",
                candidates=("by:", "from:", "into:", "in:", "on:", "note:"),
            ),
        ),
        ("/settle 50", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/settle 50 by:@ben", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        ("/settle 0 @ben", DraftProblem(kind=AmountProblemKind.NOT_POSITIVE, input="0")),
        # Without this problem, the bot would quietly pick a balance itself.
        (
            "/settle 50 @ben loans",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="loans"),
        ),
        (
            "/settle 50 @ben shared loan",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="loan"),
        ),
        (
            "/settle 50 @ben split:me",
            DraftProblem(
                kind=CommandProblemKind.UNKNOWN_OPTION,
                input="split:",
                candidates=("by:", "from:", "into:", "in:", "on:", "note:"),
            ),
        ),
        (
            "/timezone New York on:today",
            DraftProblem(kind=CommandProblemKind.UNKNOWN_OPTION, input="on:"),
        ),
        (
            "/account bank 150",
            DraftProblem(kind=CommandProblemKind.UNKNOWN_ACTION, input="bank"),
        ),
        ("/account new", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        # The last word is the opening balance, so the name is what is missing.
        ("/account new 150", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        # Without these two problems, the amount would quietly become part of the name.
        (
            "/account new bank 1,000",
            DraftProblem(kind=AmountProblemKind.THOUSANDS_SEPARATOR, input="1,000"),
        ),
        (
            "/account new bank 1234567890",
            DraftProblem(kind=AmountProblemKind.TOO_LARGE, input="1234567890"),
        ),
        (
            "/account new bank note:mine",
            DraftProblem(kind=CommandProblemKind.UNKNOWN_OPTION, input="note:"),
        ),
        ("/account rename visa", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        (
            "/account opening cash lots",
            DraftProblem(kind=AmountProblemKind.NOT_AN_AMOUNT, input="lots"),
        ),
        ("/account close", DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input="")),
        (
            "/account close credit card",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="card"),
        ),
    ],
)
def test_a_wrong_command_has_one_problem(text: str, problem: DraftProblem) -> None:
    draft = parse_command(text)

    assert draft is not None
    assert draft.problems == (problem,)


@pytest.mark.parametrize(
    ("typed", "split"),
    [
        ("@ana,@ben", SplitDraft(kind=SplitKind.EQUAL, members=("@ana", "@ben"))),
        ("Ana Maria, me", SplitDraft(kind=SplitKind.EQUAL, members=("Ana Maria", "me"))),
        (
            "@ana=20,@ben=16.90",
            SplitDraft(kind=SplitKind.EXACT, members=("@ana", "@ben"), numbers=(2000, 1690)),
        ),
        # A decimal comma works in every amount, so it works here too.
        (
            "@ana=16,90,@ben=€18,50, me=1,5",
            SplitDraft(
                kind=SplitKind.EXACT, members=("@ana", "@ben", "me"), numbers=(1690, 1850, 150)
            ),
        ),
        (
            "@ana=60%,@ben=40%",
            SplitDraft(kind=SplitKind.PERCENT, members=("@ana", "@ben"), numbers=(60, 40)),
        ),
        ("me=100%", SplitDraft(kind=SplitKind.PERCENT, members=("me",), numbers=(100,))),
    ],
)
def test_a_split_has_one_of_three_forms(typed: str, split: SplitDraft) -> None:
    draft = parse_command(f"/expense 36.90 groceries split:{typed}")

    assert draft == ExpenseDraft(amount=3690, category="groceries", split=split)


@pytest.mark.parametrize(
    ("typed", "problem"),
    [
        (
            "@ana=20,@ben=50%",
            DraftProblem(kind=SplitProblemKind.MIXED, input="@ana=20,@ben=50%"),
        ),
        ("@ana=20,@ben", DraftProblem(kind=SplitProblemKind.UNCLEAR, input="@ana=20,@ben")),
        ("@ana,", DraftProblem(kind=SplitProblemKind.UNCLEAR, input="@ana,")),
        ("=36.90", DraftProblem(kind=SplitProblemKind.UNCLEAR, input="=36.90")),
        ("@ana=", DraftProblem(kind=SplitProblemKind.UNCLEAR, input="@ana=")),
        ("@ana,@ben,Ana", DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input="Ana")),
        (
            "@ana=20,@ana=16.90",
            DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input="@ana"),
        ),
        (
            "@ana=20,@ben=16.89",
            DraftProblem(kind=SplitProblemKind.DOES_NOT_ADD_UP, input="@ana=20,@ben=16.89"),
        ),
        (
            "@ana=60%,@ben=39%",
            DraftProblem(kind=SplitProblemKind.DOES_NOT_ADD_UP, input="@ana=60%,@ben=39%"),
        ),
        (
            "@ana=36.90,@ben=0",
            DraftProblem(kind=AmountProblemKind.NOT_POSITIVE, input="0"),
        ),
        (
            "@ana=1,000,@ben=5",
            DraftProblem(kind=AmountProblemKind.THOUSANDS_SEPARATOR, input="1,000"),
        ),
        (
            "@ana=33.5%,@ben=66%",
            DraftProblem(kind=SplitProblemKind.INVALID_PERCENT, input="33.5%"),
        ),
        ("@ana=100%,@ben=0%", DraftProblem(kind=SplitProblemKind.INVALID_PERCENT, input="0%")),
    ],
)
def test_a_wrong_split_has_one_problem(typed: str, problem: DraftProblem) -> None:
    draft = parse_command(f"/expense 36.90 groceries split:{typed}")

    assert isinstance(draft, ExpenseDraft)
    assert draft.problems == (problem,)
    assert draft.split is None


def test_a_split_is_not_added_up_without_the_amount_of_the_expense() -> None:
    draft = parse_command("/expense 0 groceries split:@ana=20,@ben=16.90")

    assert draft is not None
    assert draft.problems == (DraftProblem(kind=AmountProblemKind.NOT_POSITIVE, input="0"),)


# The second and the third have what cuts a Split, and the last one has what looks like an option.
MENTIONED_NAMES = ("Ben Novak", "Novak, Ben", "Ben = Novak", "Ben by: Novak")


@pytest.mark.parametrize("name", MENTIONED_NAMES)
def test_a_mention_is_one_fixed_argument(name: str) -> None:
    draft = parse_command(f"/member rename {name} Big Ben", [name])

    assert draft == MemberDraft(action=MemberAction.RENAME, member=name, new_name="Big Ben")


@pytest.mark.parametrize("name", MENTIONED_NAMES)
def test_a_mention_is_one_borrower(name: str) -> None:
    draft = parse_command(f"/loan 50 {name} from:bank", [name])

    assert draft == LoanDraft(amount=5000, receiver=name, from_account="bank")


# A Member can have the name Shared, and a tap-to-mention always means a person.
@pytest.mark.parametrize("name", [*MENTIONED_NAMES, "Shared"])
def test_a_mention_is_one_payee(name: str) -> None:
    draft = parse_command(f"/settle 50 {name} shared from:bank", [name])

    assert draft == SettleDraft(
        amount=5000, receiver=name, balance=BalanceKind.shared, from_account="bank"
    )


def test_a_mention_is_no_balance() -> None:
    draft = parse_command("/settle 50 @ana Loan", ["Loan"])

    assert draft is not None
    assert draft.problems == (
        DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="Loan"),
    )


@pytest.mark.parametrize("name", MENTIONED_NAMES)
def test_a_mention_is_one_name_in_by(name: str) -> None:
    draft = parse_command(f"/expense 12 rent by:{name} from:bank", [name])

    assert draft == ExpenseDraft(amount=1200, category="rent", payer=name, from_account="bank")


@pytest.mark.parametrize("name", MENTIONED_NAMES)
@pytest.mark.parametrize(
    ("typed", "kind", "numbers"),
    [
        ("split:@ana,{},me", SplitKind.EQUAL, ()),
        ("split:@ana=20,{}=16,40,me=0.50", SplitKind.EXACT, (2000, 1640, 50)),
        ("split:@ana=50%, {} = 40%, me=10%", SplitKind.PERCENT, (50, 40, 10)),
    ],
)
def test_a_mention_is_one_name_in_each_form_of_a_split(
    typed: str, kind: SplitKind, numbers: tuple[int, ...], name: str
) -> None:
    draft = parse_command(f"/expense 36.90 groceries {typed.format(name)}", [name])

    split = SplitDraft(kind=kind, members=("@ana", name, "me"), numbers=numbers)
    assert draft == ExpenseDraft(amount=3690, category="groceries", split=split)


def test_a_mention_alone_is_a_rename_without_a_new_name() -> None:
    draft = parse_command("/member rename Ben Novak", ["Ben Novak"])

    assert draft is not None
    assert draft.problems == (DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input=""),)


def test_the_order_in_which_telegram_lists_the_mentions_does_not_matter() -> None:
    draft = parse_command("/expense 12 rent split:Novak, Ben,Wu, Li", ["Wu, Li", "Novak, Ben"])

    assert isinstance(draft, ExpenseDraft)
    assert draft.split == SplitDraft(kind=SplitKind.EQUAL, members=("Novak, Ben", "Wu, Li"))


def test_a_mention_on_the_command_word_changes_nothing() -> None:
    text = "/member rename dad Father"

    assert parse_command(text, ["/member"]) == parse_command(text)


def test_an_emoji_before_or_in_a_mention_does_not_move_it() -> None:
    """Telegram counts each of these emoji as two characters, and Python as one."""
    names = ("Novak, Ben", "Wu \N{FOX FACE}, Li", "Roy, Al")
    text = f"/expense 12 rent at:\N{MONEY BAG}\N{HOUSE BUILDING} split:{','.join(names)}"
    draft = parse_command(text, names)

    assert draft == ExpenseDraft(
        amount=1200,
        category="rent",
        merchant="\N{MONEY BAG}\N{HOUSE BUILDING}",
        split=SplitDraft(kind=SplitKind.EQUAL, members=names),
    )


def test_a_typed_private_use_character_stays_as_typed_next_to_a_mention() -> None:
    draft = parse_command("/member rename Ben Novak \ue000 Ben", ["Ben Novak"])

    assert draft == MemberDraft(
        action=MemberAction.RENAME, member="Ben Novak", new_name="\ue000 Ben"
    )


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "/account close bank Novak, Ben",
            DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input="Novak, Ben"),
        ),
        (
            "/expense Novak, Ben rent",
            DraftProblem(kind=AmountProblemKind.NOT_AN_AMOUNT, input="Novak, Ben"),
        ),
        (
            "/income 50\nNovak, Ben",
            DraftProblem(kind=CommandProblemKind.MORE_LINES, input="Novak, Ben"),
        ),
        (
            "/expense 12 rent split:Novak, Ben=5,me",
            DraftProblem(kind=SplitProblemKind.UNCLEAR, input="Novak, Ben=5,me"),
        ),
        (
            "/expense 12 rent split:Novak, Ben=5,me=6",
            DraftProblem(kind=SplitProblemKind.DOES_NOT_ADD_UP, input="Novak, Ben=5,me=6"),
        ),
        (
            f"/income 50 note:Novak, Ben{'x' * 191}",
            DraftProblem(kind=CommandProblemKind.NOTE_TOO_LONG, input="note:"),
        ),
    ],
)
def test_a_problem_shows_and_counts_a_mention_as_its_name(text: str, problem: DraftProblem) -> None:
    draft = parse_command(text, ["Novak, Ben"])

    assert draft is not None
    assert draft.problems == (problem,)


def test_a_name_mentioned_twice_in_a_split_is_a_problem() -> None:
    draft = parse_command(
        "/expense 12 rent split:Novak, Ben,novak, ben", ["Novak, Ben", "novak, ben"]
    )

    assert draft is not None
    assert draft.problems == (DraftProblem(kind=SplitProblemKind.LISTED_TWICE, input="novak, ben"),)


RECORDING_COMMANDS = (
    "/expense 12 groceries",
    "/transfer 200 bank cash",
    "/income 50",
    "/loan 50 @ben",
    "/settle 50 @ben",
)


@pytest.mark.parametrize("command", RECORDING_COMMANDS)
def test_a_note_over_200_characters_is_a_problem(command: str) -> None:
    draft = parse_command(f"{command} note:{'x' * 201}")

    assert draft is not None
    assert draft.problems == (DraftProblem(kind=CommandProblemKind.NOTE_TOO_LONG, input="note:"),)


# Telegram counts a money bag as two characters.
@pytest.mark.parametrize("letter", ["x", "\N{MONEY BAG}"])
@pytest.mark.parametrize("command", RECORDING_COMMANDS)
def test_a_note_of_200_characters_fits(command: str, letter: str) -> None:
    draft = parse_command(f"{command} note: {letter * 200} ")

    assert isinstance(draft, ExpenseDraft | TransferDraft | IncomeDraft | LoanDraft | SettleDraft)
    assert draft.problems == ()
    assert draft.note == letter * 200


def test_a_draft_lists_every_problem_in_the_order_typed() -> None:
    draft = parse_command("/expense 1,000 when:now from:")

    assert draft is not None
    assert [(problem.kind, problem.input) for problem in draft.problems] == [
        (AmountProblemKind.THOUSANDS_SEPARATOR, "1,000"),
        (CommandProblemKind.MISSING_ARGUMENT, ""),
        (CommandProblemKind.UNKNOWN_OPTION, "when:"),
        (CommandProblemKind.EMPTY_OPTION, "from:"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "/expense@kitty_test_bot 12 groceries at:lidl note:Milk: 2 litres",
        "/expense 12 groceries AT:lidl Note:Milk: 2 litres",
        "/expense  12   groceries  at: lidl  note: Milk: 2 litres \n",
        "/expense 12 groceries note:Milk: 2 litres",
    ],
)
def test_the_bot_name_key_case_and_extra_spaces_change_nothing(text: str) -> None:
    draft = parse_command(text)

    assert isinstance(draft, ExpenseDraft)
    assert (draft.amount, draft.category) == (1200, "groceries")
    assert draft.note == "Milk: 2 litres"
    assert draft.problems == ()


def test_account_actions_ignore_case() -> None:
    assert parse_command("/account Close bank") == parse_command("/account close bank")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "37 lidl",
        "/start",
        "/expenses 12 rent",
        "/",
        " /expense 12 rent",
        "expense 12",
        # A bot's username has only ASCII letters, digits, and underscores.
        "/expense@kítty_test_bot 12 rent",
    ],
)
def test_other_texts_give_no_draft(text: str) -> None:
    assert parse_command(text) is None


# The field `command` says which draft to load.
type AnyDraft = Annotated[
    ExpenseDraft
    | TransferDraft
    | IncomeDraft
    | LoanDraft
    | SettleDraft
    | AccountDraft
    | BalanceDraft
    | GroupDraft
    | MemberDraft
    | TimezoneDraft,
    Field(discriminator="command"),
]


@pytest.mark.parametrize(
    "text",
    [
        "/expense 36.90 eat at:Pizza Hut from:bank on:20.11 18:30 note:with Ben",
        "/expense 1,000 rent when:now",
        "/expense 12 rent split:@ana=4,@ben=8",
        "/transfer 200 bank cash",
        "/income 50",
        "/loan 50 me by:@ana into:bank note:deposit",
        "/settle 50 me loan by:@ana into:bank note:deposit",
        "/account",
        "/account new visa -320",
        "/account bank",
        "/balance in:flat3b",
        "/group new Lisbon trip",
        "/member rename dad Father",
        "/timezone lisbon",
    ],
)
def test_a_draft_loads_back_unchanged(text: str) -> None:
    draft = parse_command(text)
    drafts: TypeAdapter[AnyDraft] = TypeAdapter(AnyDraft)

    assert draft is not None
    assert drafts.validate_json(draft.model_dump_json()) == draft


def test_the_repr_of_a_draft_leaves_out_what_was_typed() -> None:
    draft = parse_command("/expense 1,000 pharmacy at:Lidl secret:x")

    for shown in (repr(draft), str(draft)):
        assert "thousands_separator" in shown
        for typed in ("1,000", "pharmacy", "Lidl", "secret"):
            assert typed not in shown


def test_the_repr_of_a_split_leaves_out_the_members_and_the_numbers() -> None:
    draft = parse_command("/expense 12 rent split:@ana=4,@ben=8")

    assert isinstance(draft, ExpenseDraft)
    assert repr(draft.split) == "SplitDraft(kind=<SplitKind.EXACT: 'exact'>)"
