"""The reply to a command that the bot can't use: what is wrong, the usage line, and an example.

The reply is plain text, so send it without a parse mode.
"""

from collections.abc import Sequence
from typing import assert_never

from kitty_bot.amounts import AmountProblemKind
from kitty_bot.drafts import AccountAction, AccountDraft, CommandProblemKind, Draft, Problem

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

# A Telegram message can be 4096 characters, and a reply that repeats all of one wouldn't fit.
_MOST_PROBLEMS = 5
_MOST_CHARACTERS = 40


def usage_reply(draft: Draft) -> str:
    """Say what is wrong with a draft that has problems, and how to type the command."""
    if not isinstance(draft, AccountDraft):
        usage, example = _COMMANDS[draft.command]
    elif draft.action is not None:
        usage, example = _ACCOUNT_ACTIONS[draft.action]
    else:
        usage = "\n/account\n" + "\n".join(usage for usage, _ in _ACCOUNT_ACTIONS.values())
        _, example = _ACCOUNT_ACTIONS[AccountAction.NEW]
    explanations = "\n".join(_explain(problem) for problem in draft.problems[:_MOST_PROBLEMS])
    gap = "" if usage.startswith("\n") else " "
    return f"{explanations}\n\nUsage:{gap}{usage}\nExample: {example}"


def _explain(problem: Problem) -> str:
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
            return f"{typed} is not something /account does. It has {_list(problem.candidates)}."
        case CommandProblemKind.MORE_LINES:
            return "A command is one line. Send each command as its own message."
        case _:
            assert_never(problem.kind)


def _quote(typed: str) -> str:
    is_long = len(typed) > _MOST_CHARACTERS
    return f'"{typed[:_MOST_CHARACTERS]}…"' if is_long else f'"{typed}"'


def _list(words: Sequence[str]) -> str:
    *first, last = words
    comma = "," if len(first) > 1 else ""
    return f"{', '.join(first)}{comma} and {last}"
