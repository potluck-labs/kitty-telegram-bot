"""The reply to a command that the bot can't use: what is wrong, the usage line, and an example.

The reply is plain text, so send it without a parse mode.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import assert_never

from kitty_bot.amounts import AmountProblemKind
from kitty_bot.drafts import (
    MOST_NOTE_CHARACTERS,
    CommandDraft,
    CommandProblemKind,
    DraftProblem,
    NameProblemKind,
    SplitProblemKind,
)
from kitty_bot.happened_at import DateProblemKind
from kitty_bot.match_key import as_one_word, match_key
from kitty_bot.utf16 import cut

# A Telegram message can be 4096 UTF-16 code units, and a reply that repeats all of one wouldn't
# fit. Two lists show every name, and fit because each comes only once: the 20 Accounts of a User,
# and the 49 Groups besides the Personal Group, which are in a reply with no other problem.
_MOST_PROBLEMS = 5
_MOST_UNITS = 40
_MOST_NAMES = 10

HOW_A_SPLIT_ADDS_UP = "Amounts must add up to the amount of the Expense, and percentages to 100."
HOW_TO_TYPE_A_PERCENTAGE = "Type a whole number from 1 to 100, such as 60%."
_ADD_AN_ACCOUNT = "Add an Account with /account new."
_SEE_YOUR_ACCOUNTS = "Send /account in our private chat to see your Accounts."
_RENAME_ONE = "Their names match, so one of them needs a new name."


@dataclass(frozen=True)
class Usage:
    """How to type a command, or one action of it. Both fields leave out the command and the action.

    `/account new <name>` has the arguments `<name>`, and its example can be `bank`.
    """

    arguments: str = ""
    example: str = ""


@dataclass(frozen=True)
class CommandUsage:
    """How to type a command, for the reply to someone who typed it wrong."""

    # What the reply calls the command, such as `/account` or `/group@kitty_bot`.
    command: str
    # Only the actions that work in the chat. `None` is the command without an action.
    usages: Mapping[str | None, Usage]
    # Everyone in a group chat reads the reply, so there it names an Account only as it was typed.
    hides_accounts: bool = False

    def reply(self, draft: CommandDraft, *found_later: DraftProblem) -> str:
        """Say what is wrong with a draft, and how to type the command.

        `found_later` has the problems that only a look at the names finds.
        """
        # Without an action, the reply lists every one, and its example is that of the first.
        has_action = draft.action is not None and draft.action in self.usages
        shown_actions = [draft.action] if has_action else [*self.usages]
        lines = [self._line(action, self.usages[action].arguments) for action in shown_actions]
        first = next((action for action in shown_actions if action is not None), None)
        example = self._line(first, self.usages[first].example)
        # Two names in one command can both mean Untracked money, and one explanation is enough.
        problems = (*draft.problems, *found_later)[:_MOST_PROBLEMS]
        explanations = "\n".join(dict.fromkeys(_explain(problem, self) for problem in problems))
        usage = f" {lines[0]}" if len(lines) == 1 else "\n" + "\n".join(lines)
        return f"{explanations}\n\nUsage:{usage}\nExample: {example}"

    def _line(self, action: str | None, arguments: str) -> str:
        return " ".join(word for word in (self.command, action, arguments) if word)


def _explain(problem: DraftProblem, usage: CommandUsage) -> str:
    if usage.hides_accounts and (explanation := _explain_without_accounts(problem)):
        return explanation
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
            verb = "option is" if len(problem.candidates) == 1 else "options are"
            options = _list(problem.candidates)
            return f"{typed} is not an option of this command. Its {verb} {options}."
        case CommandProblemKind.UNKNOWN_OPTION:
            return f"{typed} is not an option. This command has none."
        case CommandProblemKind.REPEATED_OPTION:
            return f"{typed} is there more than once."
        case CommandProblemKind.EMPTY_OPTION:
            return f"{typed} has nothing after it."
        case CommandProblemKind.UNKNOWN_ACTION:
            explanation = f"{typed} is not something {usage.command} does."
            actions = [action for action in usage.usages if action is not None]
            if not actions:
                return explanation
            verb = "action is" if len(actions) == 1 else "actions are"
            return f"{explanation} Its {verb} {_list(actions)}."
        case CommandProblemKind.MORE_LINES:
            return "A command is one line. Send each command as its own message."
        case CommandProblemKind.NOTE_TOO_LONG:
            return f"A Note has at most {MOST_NOTE_CHARACTERS} characters, and this one is longer."
        case CommandProblemKind.NOT_THE_PAYER:
            return "from: works only when you are the Payer. Only the Payer can pick the Account."
        case CommandProblemKind.SAME_MEMBER:
            return "The same Member is on both sides. Without by:, the money comes from you."
        case CommandProblemKind.SENDER_ON_NO_SIDE:
            return "You are on neither side. Only one of the two Members can record this."
        case CommandProblemKind.NOT_THE_GIVER:
            return "from: works only when the money comes from you. If you received it, use into:."
        case CommandProblemKind.NOT_THE_RECEIVER:
            return "into: works only when you received the money. If it comes from you, use from:."
        case CommandProblemKind.OTHER_COMMAND:
            [command] = problem.candidates
            return (
                f"{typed} can't edit this Transaction. Reply with {command} instead."
                " To record something new, send the command without replying."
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
            return f"{typed} doesn't add up. {HOW_A_SPLIT_ADDS_UP}"
        case SplitProblemKind.LISTED_TWICE:
            return f"{typed} is in the Split more than once."
        case SplitProblemKind.INVALID_PERCENT:
            return f"{typed} doesn't work as a percentage. {HOW_TO_TYPE_A_PERCENTAGE}"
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
        case NameProblemKind.SEVERAL_MATCHES | NameProblemKind.SEVERAL_ACCOUNTS:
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
            return f"{typed} fits more than one Group: {_list(names)}. {_name_one(names)}"
        case NameProblemKind.SEVERAL_GROUPS:
            names = problem.candidates
            return f"You are in more than one Group: {_list_all(names, 'and')}. {_name_one(names)}"
        case NameProblemKind.ONLY_PERSONAL_GROUP:
            return "You have no Group besides your Personal Group. Make one with /group new <name>."
        case NameProblemKind.NOT_THE_LINKED_GROUP:
            linked = _list(problem.candidates)
            return (
                f"{typed} is not the Group of this chat. Here you can manage only {linked}."
                " For another Group, send the command in our private chat."
            )
        case NameProblemKind.NOT_THE_SAME_GROUP:
            kept = _list(problem.candidates)
            return f"{typed} is not the Group of this Transaction. An edit keeps it in {kept}."
        case _:
            assert_never(problem.kind)


def _explain_without_accounts(problem: DraftProblem) -> str | None:
    """Explain a problem with an Account without its candidates. Give `None` for any other one."""
    typed = _quote(problem.input)
    match problem.kind:
        case NameProblemKind.UNKNOWN_ACCOUNT:
            explanation = f"No Account is named {typed}."
        case NameProblemKind.SEVERAL_ACCOUNTS:
            explanation = f"{typed} fits more than one Account."
        case NameProblemKind.UNTRACKED_MONEY:
            explanation = "Untracked money can't be picked."
        case NameProblemKind.CLOSED_ACCOUNT if problem.input:
            explanation = f"The Account {typed} is closed."
        case NameProblemKind.CLOSED_ACCOUNT:
            explanation = "Your Default Account is closed."
        case _:
            return None
    return f"{explanation} {_SEE_YOUR_ACCOUNTS}"


def _name_one(groups: Sequence[str]) -> str:
    """Say how to choose one of several Groups with `in:`."""
    usable = _name_with_its_own_key(groups)
    return f"Name one with in:, such as in:{as_one_word(usable)}." if usable else _RENAME_ONE


def _name_with_its_own_key(names: Sequence[str]) -> str | None:
    """Find a name that a command can use. Two Groups can have names that match, and those can't."""
    keys = [match_key(name) for name in names]
    return next((name for name, key in zip(names, keys, strict=True) if keys.count(key) == 1), None)


def _closest(names: Sequence[str]) -> str:
    if not names:
        return ""
    return f" The closest {'is' if len(names) == 1 else 'are'} {_list(names)}."


def _quote(typed: str) -> str:
    return f'"{cut(typed, _MOST_UNITS)}"'


def _list(words: Sequence[str], conjunction: str = "and") -> str:
    """List the first words, and say how many more there are."""
    if len(words) <= _MOST_NAMES:
        return _list_all(words, conjunction)
    return _list_all([*words[:_MOST_NAMES], f"{len(words) - _MOST_NAMES} more"], conjunction)


def _list_all(words: Sequence[str], conjunction: str) -> str:
    *first, last = (cut(word, _MOST_UNITS) for word in words)
    if not first:
        return last
    comma = "," if len(first) > 1 else ""
    return f"{', '.join(first)}{comma} {conjunction} {last}"
