"""Drafts: what a command asks for, as typed, before anything looks up its names."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from kitty_bot.amounts import AmountProblem, AmountProblemKind
from kitty_bot.channel_api.models import BalanceKind
from kitty_bot.happened_at import DateProblem, DateProblemKind

# The contract doesn't say how it counts a character. This is the limit in Unicode code points. A
# count in UTF-16 units is never lower, so with either count the bot refuses no Note that fits.
MOST_NOTE_CHARACTERS = 200


class CommandProblemKind(StrEnum):
    MISSING_ARGUMENT = "missing_argument"
    UNEXPECTED_ARGUMENT = "unexpected_argument"
    UNKNOWN_OPTION = "unknown_option"
    REPEATED_OPTION = "repeated_option"
    EMPTY_OPTION = "empty_option"
    UNKNOWN_ACTION = "unknown_action"
    MORE_LINES = "more_lines"
    NOTE_TOO_LONG = "note_too_long"
    # `from:` names an Account of the sender, but another Member is the Payer.
    NOT_THE_PAYER = "not_the_payer"
    # These four are about money that one Member gives another. The first two have no input.
    SAME_MEMBER = "same_member"
    SENDER_ON_NO_SIDE = "sender_on_no_side"
    # `from:` works only for a sender who gives the money, and `into:` for one who receives it.
    NOT_THE_GIVER = "not_the_giver"
    NOT_THE_RECEIVER = "not_the_receiver"
    # A reply that edits has another command than the Transaction needs. The only candidate is the
    # right one, such as `/expense`.
    OTHER_COMMAND = "other_command"


class SplitProblemKind(StrEnum):
    """What is wrong with `split:`. The input of the first three is all of what was typed there."""

    # Some Members have amounts, and others have percentages.
    MIXED = "mixed_split"
    # It has none of the three forms, as in `@ana=20,@ben`.
    UNCLEAR = "unclear_split"
    DOES_NOT_ADD_UP = "split_does_not_add_up"
    # The input is the second name.
    LISTED_TWICE = "member_listed_twice"
    # The input is the percentage.
    INVALID_PERCENT = "invalid_percent"


class NameProblemKind(StrEnum):
    """What the resolver finds, or the search for a time zone.

    The candidates are names, as the directory or the time zone data spells them.
    """

    # These five carry the closest names.
    UNKNOWN_CATEGORY = "unknown_category"
    UNKNOWN_ACCOUNT = "unknown_account"
    UNKNOWN_GROUP = "unknown_group"
    UNKNOWN_MEMBER = "unknown_member"
    UNKNOWN_TIME_ZONE = "unknown_time_zone"
    SEVERAL_MATCHES = "several_matches"
    # Like `SEVERAL_MATCHES`, for Accounts. In a group chat, the reply must not name them.
    SEVERAL_ACCOUNTS = "several_accounts"
    # The candidates are the Accounts that the command could name instead.
    UNTRACKED_MONEY = "untracked_money"
    # The only candidate is the Closed Account. The input is empty when the command names none, so
    # that it uses the Default Account.
    CLOSED_ACCOUNT = "closed_account"
    # The input is the Members that the command names, and the candidates are Groups.
    NO_GROUP_HAS_ALL = "no_group_has_all"
    SEVERAL_GROUPS_HAVE_ALL = "several_groups_have_all"
    # These two are about a command that manages a Group and names none, so the input is empty. The
    # candidates of the first are the Groups besides the Personal Group.
    SEVERAL_GROUPS = "several_groups"
    ONLY_PERSONAL_GROUP = "only_personal_group"
    # `in:` in a group chat names another Group. The only candidate is the linked Group.
    NOT_THE_LINKED_GROUP = "not_the_linked_group"
    # `in:` in an edit names another Group. The only candidate is the Group of the Transaction.
    NOT_THE_SAME_GROUP = "not_the_same_group"
    # Someone typed `+01:00` instead of a time zone.
    UTC_OFFSET = "utc_offset"


class DraftProblem(BaseModel):
    """Why the bot can't use a draft. `repr` shows only the kind, so no log line shows the rest."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    kind: (
        AmountProblemKind
        | DateProblemKind
        | CommandProblemKind
        | SplitProblemKind
        | NameProblemKind
    )
    # What was typed. It is empty when something is missing.
    input: str = Field(repr=False)
    # What the person could have meant, such as the keys that a command has,
    # or the names that are close to the one typed.
    candidates: tuple[str, ...] = Field(default=(), repr=False)

    @classmethod
    def of(cls, problem: AmountProblem | DateProblem) -> Self:
        """Take over a problem that the reader of an amount or a date found."""
        return cls(kind=problem.kind, input=problem.input)


class SplitKind(StrEnum):
    EQUAL = "equal"
    EXACT = "exact"
    PERCENT = "percent"


class SplitDraft(BaseModel):
    """What `split:` asks for. `repr` shows only the kind, so no log line shows the rest."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    kind: SplitKind
    # The names as typed, in the order typed.
    members: tuple[str, ...] = Field(repr=False)
    # One number for each Member: cents if the Split is exact, whole percentages if it is percent.
    # An equal Split has none.
    numbers: tuple[int, ...] = Field(default=(), repr=False)


class CommandDraft(BaseModel):
    """The draft of any command. The parser of each command fills a subclass.

    A field is `None` when nobody typed it, or when `problems` says what is wrong with it.

    With no problems, every fixed argument that a command requires is there.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    # `None` is the command without an action, or with one that it doesn't have.
    action: str | None = None
    problems: tuple[DraftProblem, ...] = ()

    @property
    def has_unknown_action(self) -> bool:
        """Say if someone typed an action that the command doesn't have."""
        return any(problem.kind is CommandProblemKind.UNKNOWN_ACTION for problem in self.problems)

    def __repr_args__(self) -> Iterable[tuple[str | None, Any]]:
        """Show only the problems, so no log line shows what was typed."""
        yield "problems", self.problems


class ExpenseDraft(CommandDraft):
    command: Literal["expense"] = "expense"
    amount: int | None = None
    category: str | None = None
    merchant: str | None = None
    payer: str | None = None
    from_account: str | None = None
    split: SplitDraft | None = None
    group: str | None = None
    on: str | None = None
    note: str | None = None


class TransferDraft(CommandDraft):
    command: Literal["transfer"] = "transfer"
    amount: int | None = None
    from_account: str | None = None
    to_account: str | None = None
    on: str | None = None
    note: str | None = None


class IncomeDraft(CommandDraft):
    command: Literal["income"] = "income"
    amount: int | None = None
    account: str | None = None
    on: str | None = None
    note: str | None = None


class TwoMemberDraft(CommandDraft):
    """What the drafts of a Loan and of a Settlement share: one Member gives another one money."""

    amount: int | None = None
    # The lender or the payer. `None` is the sender.
    giver: str | None = None
    # The borrower or the payee.
    receiver: str | None = None
    # Someone can type both, but one of them is always a problem. The sender has only one side.
    from_account: str | None = None
    into_account: str | None = None
    group: str | None = None
    on: str | None = None
    note: str | None = None


class LoanDraft(TwoMemberDraft):
    command: Literal["loan"] = "loan"


class SettleDraft(TwoMemberDraft):
    command: Literal["settle"] = "settle"
    # Which balance the money pays back. `None` leaves the choice to the open balances.
    balance: BalanceKind | None = None


class AccountAction(StrEnum):
    NEW = "new"
    RENAME = "rename"
    OPENING = "opening"
    DEFAULT = "default"
    CLOSE = "close"
    REOPEN = "reopen"
    DELETE = "delete"


class AccountDraft(CommandDraft):
    """Without an action and without problems, the command asks to see the Accounts.

    `command_list.py` says which of the actions work.
    """

    command: Literal["account"] = "account"
    action: AccountAction | None = None
    # An Account that exists. `new_name` is a name to give, so nothing looks it up.
    account: str | None = None
    new_name: str | None = None
    opening_balance: int | None = None


class BalanceDraft(CommandDraft):
    command: Literal["balance"] = "balance"
    group: str | None = None


class TimezoneDraft(CommandDraft):
    """Without a zone and without problems, the command asks to see the time zone."""

    command: Literal["timezone"] = "timezone"
    zone: str | None = None


class GroupAction(StrEnum):
    NEW = "new"
    INVITE = "invite"
    RENAME = "rename"
    LINK = "link"
    UNLINK = "unlink"


class GroupDraft(CommandDraft):
    """Without an action and without problems, the command asks to see a Group."""

    command: Literal["group"] = "group"
    action: GroupAction | None = None
    # A Group that exists. `new_name` is a name to give, so nothing looks it up.
    group: str | None = None
    new_name: str | None = None


class MemberAction(StrEnum):
    ADD = "add"
    RENAME = "rename"


class MemberDraft(CommandDraft):
    """Without an action and without problems, the command asks to see the Members of a Group."""

    command: Literal["member"] = "member"
    action: MemberAction | None = None
    group: str | None = None
    # A Member that exists. `new_name` is a name to give, so nothing looks it up.
    member: str | None = None
    new_name: str | None = None


def required[T](argument: T | None) -> T:
    """Give an argument that a draft without problems always has. A missing one is a bug."""
    if argument is None:
        raise ValueError("the draft has no problem, but it lacks a required argument")
    return argument
