"""The reply to a command that the bot can't use: what is wrong, the usage line, and an example.

The reply is plain text, so send it without a parse mode.
"""

from collections.abc import Container, Sequence
from typing import assert_never

from kitty_bot.amounts import AmountProblemKind
from kitty_bot.drafts import (
    MOST_NOTE_CHARACTERS,
    AccountAction,
    AccountDraft,
    CommandProblemKind,
    Draft,
    DraftProblem,
    NameProblemKind,
    SplitProblemKind,
)
from kitty_bot.happened_at import DateProblemKind
from kitty_bot.match_key import as_one_word, match_key

# Each one is the usage line and an example.
_COMMANDS = {
    "expense": (
        "/expense <amount> <category> [at:] [by:] [from:] [split:] [in:] [on:] [note:]",
        "/expense 36.90 eating-out at:Pizza Hut on:20.11 18:30",
    ),
    "transfer": (
        "/transfer <amount> <from-account> <to-account> [on:] [note:]",
        "/transfer 200 bank cash note:for the market",
    ),
    "income": (
        "/income <amount> [account] [on:] [note:]",
        "/income 2400 bank note:salary november",
    ),
    "timezone": ("/timezone [zone]", "/timezone lisbon"),
}
_ACCOUNT_ACTIONS = {
    AccountAction.NEW: ("/account new <name> [opening balance]", "/account new bank 150"),
    AccountAction.RENAME: (
        "/account rename <name> <new name>",
        "/account rename visa Credit card",
    ),
    AccountAction.OPENING: ("/account opening <name> <amount>", "/account opening cash 40"),
    AccountAction.DEFAULT: ("/account default <name>", "/account default cash"),
    AccountAction.CLOSE: ("/account close <name>", "/account close revolut"),
    AccountAction.REOPEN: ("/account reopen <name>", "/account reopen revolut"),
    AccountAction.DELETE: ("/account delete <name>", "/account delete credit-card"),
}

# A Telegram message can be 4096 UTF-16 code units, and a reply that repeats all of one wouldn't
# fit. The 20 Accounts that a User can have do fit, because that list comes only once.
_MOST_PROBLEMS = 5
_MOST_UNITS = 40
_MOST_NAMES = 10

_ADD_AN_ACCOUNT = "Add an Account with /account new."
_RENAME_ONE = "Their names match, so one of them needs a new name."


def usage_reply(
    draft: Draft,
    *found_later: DraftProblem,
    actions: Container[AccountAction | None] = tuple(AccountAction),
) -> str:
    """Say what is wrong with a draft, and how to type the command.

    `found_later` has the problems that only a look at the names finds. `actions` has the actions
    of `/account` that work, and the reply lists no others.
    """
    if not isinstance(draft, AccountDraft):
        usage, example = _COMMANDS[draft.command]
    elif draft.action is not None:
        usage, example = _ACCOUNT_ACTIONS[draft.action]
    else:
        usage = "\n/account\n" + "\n".join(
            usage for action, (usage, _) in _ACCOUNT_ACTIONS.items() if action in actions
        )
        _, example = _ACCOUNT_ACTIONS[AccountAction.NEW]
    # Two names in one command can both mean Untracked money, and one explanation is enough.
    problems = (*draft.problems, *found_later)[:_MOST_PROBLEMS]
    lines = dict.fromkeys(_explain(problem, actions) for problem in problems)
    explanations = "\n".join(lines)
    gap = "" if usage.startswith("\n") else " "
    return f"{explanations}\n\nUsage:{gap}{usage}\nExample: {example}"


def _explain(problem: DraftProblem, actions: Container[AccountAction | None]) -> str:
    typed = _quote(problem.input)
    match problem.kind:
        case AmountProblemKind.NOT_AN_AMOUNT:
            return f"{typed} is not an amount. Type it like 36.90."
        case AmountProblemKind.THOUSANDS_SEPARATOR:
            # `36.901` gets this too, so the reply covers someone who meant €36.90.
            return (
                f"{typed} doesn't work as an amount."
                " Type thousands without a separator, such as 1000."
                " Use at most two decimals, such as 36.90."
            )
        case AmountProblemKind.TOO_LARGE:
            return f"{typed} is too large. An amount has at most 9 digits before the decimals."
        case AmountProblemKind.NOT_POSITIVE:
            return f"{typed} is not above zero, and the amount must be."
        case DateProblemKind.NOT_A_DATE:
            return (
                f"{typed} doesn't work as a date."
                " Type it like 20.11 or 20.11 18:30, or type yesterday."
            )
        case DateProblemKind.NO_SUCH_DATE:
            return (
                f"No calendar or clock has {typed}. The day comes before the month, such as 20.11."
            )
        case DateProblemKind.IN_FUTURE:
            return f"{typed} is in the future. A date without a time means 12:00."
        case CommandProblemKind.MISSING_ARGUMENT:
            return "Something is missing from the command."
        case CommandProblemKind.UNEXPECTED_ARGUMENT:
            return (
                f"The command has no place for {typed}."
                " Type a name with hyphens instead of spaces, such as eating-out."
            )
        case CommandProblemKind.UNKNOWN_OPTION if problem.candidates:
            options = _list(problem.candidates)
            return f"{typed} is not an option of this command. Its options are {options}."
        case CommandProblemKind.UNKNOWN_OPTION:
            return f"{typed} is not an option. This command has none."
        case CommandProblemKind.REPEATED_OPTION:
            return f"{typed} is there more than once."
        case CommandProblemKind.EMPTY_OPTION:
            return f"{typed} has nothing after it."
        case CommandProblemKind.UNKNOWN_ACTION:
            working = _list([name for name in problem.candidates if AccountAction(name) in actions])
            return f"{typed} is not something /account does. Its actions are {working}."
        case CommandProblemKind.MORE_LINES:
            return "A command is one line. Send each command as its own message."
        case CommandProblemKind.NOTE_TOO_LONG:
            return f"A Note has at most {MOST_NOTE_CHARACTERS} characters, and this one is longer."
        case CommandProblemKind.ANOTHER_MEMBER_PAID:
            return (
                f"{typed} can't be the Payer, because you can only record an Expense that you paid."
                " Leave out by:."
            )
        case SplitProblemKind.MIXED:
            return (
                "A Split can't mix amounts and percentages."
                " Give every Member an amount, or give every Member a percentage."
            )
        case SplitProblemKind.UNCLEAR:
            return (
                f"{typed} doesn't work as a Split."
                " Type it like @ana,@ben or @ana=20,@ben=16.90 or @ana=60%,@ben=40%."
            )
        case SplitProblemKind.DOES_NOT_ADD_UP:
            return (
                f"{typed} doesn't add up."
                " Amounts must add up to the amount of the Expense, and percentages to 100."
            )
        case SplitProblemKind.LISTED_TWICE:
            return f"{typed} is in the Split more than once."
        case SplitProblemKind.INVALID_PERCENT:
            return (
                f"{typed} doesn't work as a percentage."
                " Type a whole number from 1 to 100, such as 60%."
            )
        case NameProblemKind.UNKNOWN_CATEGORY:
            return f"No Category is named {typed}.{_closest(problem.candidates)}"
        case NameProblemKind.UNKNOWN_ACCOUNT:
            closest = _closest(problem.candidates) or f" {_ADD_AN_ACCOUNT}"
            return f"No Account is named {typed}.{closest}"
        case NameProblemKind.UNKNOWN_GROUP:
            return f"No Group is named {typed}.{_closest(problem.candidates)}"
        case NameProblemKind.UNKNOWN_MEMBER:
            closest = _closest(problem.candidates)
            return f"No Member is named {typed}. Type the whole name or username.{closest}"
        case NameProblemKind.UNKNOWN_TIME_ZONE:
            return f"No time zone is named {typed}.{_closest(problem.candidates)}"
        case NameProblemKind.UTC_OFFSET:
            return "UTC offsets don't follow summer time. Send a city, such as /timezone lisbon."
        case NameProblemKind.SEVERAL_MATCHES:
            names = problem.candidates
            rename = "" if _name_with_its_own_key(names) else f" {_RENAME_ONE}"
            return f"{typed} could be {_list(names, 'or')}.{rename}"
        case NameProblemKind.UNTRACKED_MONEY:
            names = problem.candidates
            instead = f"You can pick {_list_all(names, 'or')}." if names else _ADD_AN_ACCOUNT
            return f"Untracked money can't be picked. {instead}"
        case NameProblemKind.CLOSED_ACCOUNT:
            [name] = problem.candidates
            return f"{name} is closed. Open it again with /account reopen {as_one_word(name)}."
        case NameProblemKind.NO_GROUP_HAS_ALL:
            groups = _list(problem.candidates)
            return f"No Group has all of {typed}. Some of them are in {groups}."
        case NameProblemKind.SEVERAL_GROUPS_HAVE_ALL:
            names = problem.candidates
            usable = _name_with_its_own_key(names)
            instead = (
                f"Name one with in:, such as in:{as_one_word(usable)}." if usable else _RENAME_ONE
            )
            return f"{typed} fits more than one Group: {_list(names)}. {instead}"
        case _:
            assert_never(problem.kind)


def _name_with_its_own_key(names: Sequence[str]) -> str | None:
    """Find a name that a command can use. Two Groups can have names that match, and those can't."""
    keys = [match_key(name) for name in names]
    return next((name for name, key in zip(names, keys, strict=True) if keys.count(key) == 1), None)


def _closest(names: Sequence[str]) -> str:
    if not names:
        return ""
    return f" The closest {'is' if len(names) == 1 else 'are'} {_list(names)}."


def _quote(typed: str) -> str:
    return f'"{_cut(typed)}"'


def _cut(text: str) -> str:
    # `ignore` drops half an emoji at the end.
    fitting = text.encode("utf-16-le")[: _MOST_UNITS * 2].decode("utf-16-le", "ignore")
    return text if fitting == text else f"{fitting}…"


def _list(words: Sequence[str], conjunction: str = "and") -> str:
    """List the first words, and say how many more there are."""
    if len(words) <= _MOST_NAMES:
        return _list_all(words, conjunction)
    return _list_all([*words[:_MOST_NAMES], f"{len(words) - _MOST_NAMES} more"], conjunction)


def _list_all(words: Sequence[str], conjunction: str) -> str:
    *first, last = (_cut(word) for word in words)
    if not first:
        return last
    comma = "," if len(first) > 1 else ""
    return f"{', '.join(first)}{comma} {conjunction} {last}"
