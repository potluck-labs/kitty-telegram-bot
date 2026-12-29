"""Turns a command's text into a draft. It never looks up a name.

/word fixed arguments key:value key:value note:the rest of the line

Each parser gets the text after the command word, and the actions that the command has.
"""

import re
from collections.abc import Callable, Sequence
from enum import StrEnum

from kitty_bot.amounts import (
    AmountProblem,
    AmountProblemKind,
    read_opening_balance,
    read_transaction_amount,
)
from kitty_bot.channel_api.models import BalanceKind
from kitty_bot.command_text import CommandText
from kitty_bot.drafts import (
    MOST_NOTE_CHARACTERS,
    AccountAction,
    AccountDraft,
    BalanceDraft,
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
    TimezoneDraft,
    TransferDraft,
)
from kitty_bot.splits import read_split

# Letters and a colon at the start of a word. `18:30` is no key, because `18` is not letters.
_KEY = re.compile(r"(?<!\S)([^\W\d_]+):")


def parse_expense(text: CommandText, _: Sequence[str]) -> ExpenseDraft:
    arguments = Arguments(text, keys=("at", "by", "from", "split", "in", "on", "note"))
    amount = arguments.amount(read_transaction_amount)
    return ExpenseDraft(
        amount=amount,
        category=arguments.word(),
        merchant=arguments.option("at"),
        payer=arguments.option("by"),
        from_account=arguments.option("from"),
        split=arguments.split(amount),
        group=arguments.option("in"),
        on=arguments.option("on"),
        note=arguments.option("note"),
        problems=arguments.problems(),
    )


def parse_transfer(text: CommandText, _: Sequence[str]) -> TransferDraft:
    arguments = Arguments(text, keys=("on", "note"))
    return TransferDraft(
        amount=arguments.amount(read_transaction_amount),
        from_account=arguments.word(),
        to_account=arguments.word(),
        on=arguments.option("on"),
        note=arguments.option("note"),
        problems=arguments.problems(),
    )


def parse_income(text: CommandText, _: Sequence[str]) -> IncomeDraft:
    arguments = Arguments(text, keys=("on", "note"))
    return IncomeDraft(
        amount=arguments.amount(read_transaction_amount),
        account=arguments.optional_word(),
        on=arguments.option("on"),
        note=arguments.option("note"),
        problems=arguments.problems(),
    )


def parse_loan(text: CommandText, _: Sequence[str]) -> LoanDraft:
    arguments = Arguments(text, keys=("by", "from", "into", "in", "on", "note"))
    return LoanDraft(
        amount=arguments.amount(read_transaction_amount),
        receiver=arguments.word(),
        giver=arguments.option("by"),
        from_account=arguments.option("from"),
        into_account=arguments.option("into"),
        group=arguments.option("in"),
        on=arguments.option("on"),
        note=arguments.option("note"),
        problems=arguments.problems(),
    )


def parse_settle(text: CommandText, _: Sequence[str]) -> SettleDraft:
    arguments = Arguments(text, keys=("by", "from", "into", "in", "on", "note"))
    return SettleDraft(
        amount=arguments.amount(read_transaction_amount),
        receiver=arguments.word(),
        balance=arguments.choice(BalanceKind),
        giver=arguments.option("by"),
        from_account=arguments.option("from"),
        into_account=arguments.option("into"),
        group=arguments.option("in"),
        on=arguments.option("on"),
        note=arguments.option("note"),
        problems=arguments.problems(),
    )


def parse_account(text: CommandText, actions: Sequence[str]) -> AccountDraft:
    arguments = Arguments(text)
    action = arguments.action(actions)
    account = new_name = opening_balance = None
    match action:
        case None:
            pass
        case AccountAction.NEW:
            opening_balance = arguments.last_word_as_opening_balance()
            new_name = arguments.rest()
        case AccountAction.RENAME:
            account = arguments.word()
            new_name = arguments.rest()
        case AccountAction.OPENING:
            account = arguments.word()
            opening_balance = arguments.amount(read_opening_balance)
        case _:
            account = arguments.word()
    return AccountDraft(
        action=action,
        account=account,
        new_name=new_name,
        opening_balance=opening_balance,
        problems=arguments.problems(),
    )


def parse_balance(text: CommandText, _: Sequence[str]) -> BalanceDraft:
    arguments = Arguments(text, keys=("in",))
    return BalanceDraft(group=arguments.option("in"), problems=arguments.problems())


def parse_group(text: CommandText, actions: Sequence[str]) -> GroupDraft:
    action = Arguments(text).action(actions)
    makes_one = action == GroupAction.NEW
    gives_name = action in (GroupAction.NEW, GroupAction.RENAME)
    # The name of a new Group runs to the end of the line, also when it has `in:` in it.
    arguments = Arguments(text, keys=None if makes_one else ("in",))
    return GroupDraft(
        action=arguments.action(actions),
        group=None if makes_one else arguments.option("in"),
        new_name=arguments.rest() if gives_name else None,
        problems=arguments.problems(),
    )


def parse_member(text: CommandText, actions: Sequence[str]) -> MemberDraft:
    arguments = Arguments(text, keys=("in",))
    action = arguments.action(actions)
    member = arguments.word() if action == MemberAction.RENAME else None
    return MemberDraft(
        action=action,
        group=arguments.option("in"),
        member=member,
        new_name=arguments.rest() if action else None,
        problems=arguments.problems(),
    )


def parse_timezone(text: CommandText, _: Sequence[str]) -> TimezoneDraft:
    arguments = Arguments(text)
    return TimezoneDraft(zone=arguments.optional_rest(), problems=arguments.problems())


class Arguments:
    """What follows the command word. The fixed arguments are taken one by one, in order.

    `keys` has the options of the command. With `None`, a word such as `in:` is no option, but a
    part of a fixed argument.

    A tap-to-mention stays one mark until its part is taken, so nothing in the name cuts the text.
    """

    def __init__(self, text: CommandText, keys: tuple[str, ...] | None = ()) -> None:
        self._text = text
        line, *more_lines = text.marked.splitlines() or [""]
        first_key = None if keys is None else _KEY.search(line)
        self._words = line[: first_key.start() if first_key else None].split()
        self._more_lines = self._text.with_names("\n".join(more_lines).strip())
        self._problems: list[DraftProblem] = []
        self._is_missing_one = False
        # Every key is in here, so `option()` fails for one that the command doesn't have.
        self._options: dict[str, str | None] = dict.fromkeys(keys or ())
        self._option_problems: list[DraftProblem] = []
        self._read_options(line, first_key, keys or ())

    def optional_word(self) -> str | None:
        return self._text.with_names(self._words.pop(0)) if self._words else None

    def word(self) -> str | None:
        """Take a word that the command requires."""
        word = self.optional_word()
        self._is_missing_one |= word is None
        return word

    def choice[E: StrEnum](self, choices: type[E]) -> E | None:
        """Take the next word if it is one of these. Any other word stays, and is a problem."""
        if self._words and self._words[0].lower() in choices:
            return choices(self._words.pop(0).lower())
        return None

    def optional_rest(self) -> str | None:
        """Take every word that is left, such as the city `New York`."""
        rest = self._text.with_names(" ".join(self._words))
        self._words = []
        return rest or None

    def rest(self) -> str | None:
        """Take every word that is left, such as a new name. The command requires at least one."""
        rest = self.optional_rest()
        self._is_missing_one |= rest is None
        return rest

    def amount(self, read: Callable[[str], int | AmountProblem]) -> int | None:
        word = self.word()
        return None if word is None else self._cents_or_record_problem(read(word))

    def last_word_as_opening_balance(self) -> int | None:
        """Take the last word if it is an amount, also one that the bot can't use, as in `1,000`."""
        amount = read_opening_balance(self._words[-1] if self._words else "")
        if isinstance(amount, AmountProblem) and amount.kind is AmountProblemKind.NOT_AN_AMOUNT:
            return None
        self._words.pop()
        return self._cents_or_record_problem(amount)

    def action(self, actions: Sequence[str]) -> str | None:
        """Take the first word if it is one of these actions. Any other word is a problem."""
        word = self.optional_word()
        if word is None:
            return None
        if word.lower() in actions:
            return word.lower()
        # Nobody can say what the words after an unknown action mean.
        self._words = []
        self._problems.append(DraftProblem(kind=CommandProblemKind.UNKNOWN_ACTION, input=word))
        return None

    def option(self, key: str) -> str | None:
        value = self._options[key]
        return None if value is None else self._text.with_names(value)

    def split(self, amount: int | None) -> SplitDraft | None:
        """Read `split:`. `amount` is that of the Expense, or `None` if it has a problem."""
        marked = self._options["split"]
        if marked is None:
            return None
        split = read_split(self._text.part(marked), amount)
        if isinstance(split, SplitDraft):
            return split
        self._option_problems += split
        return None

    def problems(self) -> tuple[DraftProblem, ...]:
        """List every problem. Call it last, because a word that nothing took is one of them."""
        problems = list(self._problems)
        if self._is_missing_one:
            problems.append(DraftProblem(kind=CommandProblemKind.MISSING_ARGUMENT, input=""))
        if self._words:
            extra = self._text.with_names(" ".join(self._words))
            problems.append(DraftProblem(kind=CommandProblemKind.UNEXPECTED_ARGUMENT, input=extra))
        problems += self._option_problems
        if self._more_lines:
            problems.append(
                DraftProblem(kind=CommandProblemKind.MORE_LINES, input=self._more_lines)
            )
        return tuple(problems)

    def _cents_or_record_problem(self, amount: int | AmountProblem) -> int | None:
        if isinstance(amount, AmountProblem):
            self._problems.append(DraftProblem.of(amount))
            return None
        return amount

    def _read_options(self, line: str, match: re.Match[str] | None, keys: tuple[str, ...]) -> None:
        seen: set[str] = set()
        while match:
            key = match[1].lower()
            # A Note takes the rest of the line, so nothing in it is a key.
            next_match = None if key == "note" else _KEY.search(line, match.end())
            value = line[match.end() : next_match.start() if next_match else None].strip()
            if key not in keys:
                self._add_option_problem(
                    CommandProblemKind.UNKNOWN_OPTION, match[0], tuple(f"{key}:" for key in keys)
                )
            elif key in seen:
                self._add_option_problem(CommandProblemKind.REPEATED_OPTION, match[0])
            elif key == "note" and len(self._text.with_names(value)) > MOST_NOTE_CHARACTERS:
                self._add_option_problem(CommandProblemKind.NOTE_TOO_LONG, match[0])
            elif value:
                self._options[key] = value
            else:
                self._add_option_problem(CommandProblemKind.EMPTY_OPTION, match[0])
            seen.add(key)
            match = next_match

    def _add_option_problem(
        self, kind: CommandProblemKind, key: str, candidates: tuple[str, ...] = ()
    ) -> None:
        self._option_problems.append(DraftProblem(kind=kind, input=key, candidates=candidates))
