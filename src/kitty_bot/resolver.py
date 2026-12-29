"""Finds what the names in a draft mean, in the directory of the User who sent it.

Each function that takes a name gives the one item that it means, or a problem with every
candidate. It never picks one of several. The one exception is `check_only_group`: the group chat or
the Transaction already says which Group it is, so it takes that one, or gives a problem with that
one alone. `check_linked_group` is the same for the chat.
`default_account` and `own_member` give what a command means when it names nothing. The functions
that end in `_problem` only build a problem.
"""

from collections.abc import Callable, Iterable, Sequence
from difflib import SequenceMatcher
from typing import Protocol

from kitty_bot.channel_api.models import (
    Category,
    Directory,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    GroupRef,
)
from kitty_bot.drafts import DraftProblem, NameProblemKind
from kitty_bot.match_key import match_key, username_key

# How many names a problem lists when nothing has the name that was typed.
MOST_CLOSE_NAMES = 5

# The backend reserves these two names, so no Member and no Account that a User adds has one.
_ME = "me"
UNTRACKED_KEY = "untracked"


class _Named(Protocol):
    name: str


def find_category(group: DirectoryGroup, name: str) -> Category | DraftProblem:
    matches = _by_key_or_prefix(name, group.categories)
    return _only_one(name, matches, group.categories, NameProblemKind.UNKNOWN_CATEGORY)


def find_account(directory: Directory, name: str) -> DirectoryAccount | DraftProblem:
    """Find an open or closed Account, for a command such as `/account reopen`."""
    return _find_account(directory, name, can_use=lambda _: True)


def find_open_account(directory: Directory, name: str) -> DirectoryAccount | DraftProblem:
    """Find an Account for a command that needs an open one, such as to record on it."""
    found = _find_account(directory, name, can_use=_is_open)
    if isinstance(found, DirectoryAccount) and found.is_closed:
        return closed_account_problem(found, name)
    return found


def _is_open(account: DirectoryAccount) -> bool:
    return not account.is_closed


def closed_account_problem(account: DirectoryAccount, name: str) -> DraftProblem:
    """Give the problem of a Closed Account that a command uses.

    `name` is what was typed. It is empty if the command uses the Default Account without a name.
    """
    return DraftProblem(
        kind=NameProblemKind.CLOSED_ACCOUNT, input=name, candidates=_names([account])
    )


def untracked_money_problem(
    directory: Directory, name: str, *, can_use: Callable[[DirectoryAccount], bool] = _is_open
) -> DraftProblem:
    """Give the problem of Untracked money. `name` is what was typed.

    The candidates are the Accounts that the command can use, which are the open ones for most.
    """
    usable = [
        account for account in directory.accounts if not account.is_untracked and can_use(account)
    ]
    return DraftProblem(kind=NameProblemKind.UNTRACKED_MONEY, input=name, candidates=_names(usable))


def default_account(directory: Directory) -> DirectoryAccount | None:
    """Give the Account that a command uses when it names none. A new User doesn't have one."""
    return next((account for account in directory.accounts if account.is_default), None)


def own_member(group: DirectoryGroup) -> DirectoryMember:
    """Give the sender's Member. The directory has only Groups that the sender is in."""
    return next(member for member in group.members if member.is_me)


def own_group(directory: Directory, linked: GroupRef) -> DirectoryGroup | None:
    """Give the Group that a chat is linked to, or `None` if the sender isn't a Member of it."""
    return next((group for group in directory.groups if group.id == linked.id), None)


def find_member(group: DirectoryGroup, name: str) -> DirectoryMember | DraftProblem:
    """Find a Member by the whole Member name or Username, with or without `@`. `me` is the sender.

    A prefix finds nobody, because a wrong match puts money on the wrong person.
    """
    matches = _members_named(name, group)
    return _only_one(name, matches, group.members, NameProblemKind.UNKNOWN_MEMBER)


def choose_group(
    directory: Directory, name: str | None, members: Iterable[str] = ()
) -> DirectoryGroup | DraftProblem:
    """Choose the Group that a command in the private chat records in.

    `name` is what `in:` names. `members` has each Member that the command names, as typed. A
    Group that `in:` names can lack some of them, and then `find_member` gives the problem.
    """
    if name is not None:
        return _find_group(directory, name)

    typed_names = [name for name in dict.fromkeys(members) if not is_me(name)]
    for typed_name in typed_names:
        if not any(_members_named(typed_name, group) for group in directory.groups):
            everyone = [member for group in directory.groups for member in group.members]
            return _unknown(typed_name, everyone, NameProblemKind.UNKNOWN_MEMBER)
    matches_anywhere = [
        match
        for group in directory.groups
        for typed_name in typed_names
        for match in _members_named(typed_name, group)
    ]
    # The sender can also name themselves by their Member name or Username.
    if all(match.is_me for match in matches_anywhere):
        return next(group for group in directory.groups if group.is_personal)

    has_all = [
        group
        for group in directory.groups
        if all(_members_named(typed_name, group) for typed_name in typed_names)
    ]
    if len(has_all) == 1:
        return has_all[0]
    if has_all:
        kind, candidates = NameProblemKind.SEVERAL_GROUPS_HAVE_ALL, has_all
    else:
        kind = NameProblemKind.NO_GROUP_HAS_ALL
        candidates = [
            group
            for group in directory.groups
            if any(_members_named(typed_name, group) for typed_name in typed_names)
        ]
    return DraftProblem(kind=kind, input=", ".join(typed_names), candidates=_names(candidates))


def choose_group_to_manage(directory: Directory, name: str | None) -> DirectoryGroup | DraftProblem:
    """Choose the Group that `/group` or `/member` in the private chat is about.

    `name` is what `in:` names. Unlike `choose_group`, this never falls back to the Personal Group.
    """
    if name is not None:
        return _find_group(directory, name)
    groups = [group for group in directory.groups if not group.is_personal]
    if not groups:
        return DraftProblem(kind=NameProblemKind.ONLY_PERSONAL_GROUP, input="")
    if len(groups) > 1:
        return DraftProblem(
            kind=NameProblemKind.SEVERAL_GROUPS, input="", candidates=_names(groups)
        )
    return groups[0]


def check_linked_group(
    directory: Directory, linked: DirectoryGroup, name: str | None
) -> DirectoryGroup | DraftProblem:
    """Give the Group of a group chat, or a problem if `in:` names another one."""
    return check_only_group(directory, linked, name, NameProblemKind.NOT_THE_LINKED_GROUP)


def check_only_group(
    directory: Directory, only: DirectoryGroup, name: str | None, problem: NameProblemKind
) -> DirectoryGroup | DraftProblem:
    """Give the one Group that a command can be about, or this problem if `in:` names another one.

    `name` is what `in:` names. If it fits several Groups, it means this one. The problem doesn't
    say if the sender has a Group with that name, because a group chat can read it.
    """
    if name is None or only in _by_key_or_prefix(name, directory.groups):
        return only
    return DraftProblem(kind=problem, input=name, candidates=_names([only]))


def _find_group(directory: Directory, name: str) -> DirectoryGroup | DraftProblem:
    matches = _by_key_or_prefix(name, directory.groups)
    return _only_one(name, matches, directory.groups, NameProblemKind.UNKNOWN_GROUP)


def _find_account(
    directory: Directory, name: str, *, can_use: Callable[[DirectoryAccount], bool]
) -> DirectoryAccount | DraftProblem:
    accounts = [account for account in directory.accounts if not account.is_untracked]
    untracked = [account for account in directory.accounts if account.is_untracked]
    # This comes first, because `untracked` is also a prefix of a name like "Untracked savings".
    if match_key(name) == UNTRACKED_KEY or _by_key(name, untracked):
        return untracked_money_problem(directory, name, can_use=can_use)
    matches = _by_key_or_prefix(name, accounts)
    return _only_one(
        name,
        matches,
        accounts,
        NameProblemKind.UNKNOWN_ACCOUNT,
        several=NameProblemKind.SEVERAL_ACCOUNTS,
    )


def is_me(typed: str) -> bool:
    """Say if a name means the sender. The backend gives it to no Member."""
    return match_key(typed) == _ME


def _members_named(typed: str, group: DirectoryGroup) -> list[DirectoryMember]:
    """List each Member that a name fits. One Member's Username can be another one's name."""
    if is_me(typed):
        return [member for member in group.members if member.is_me]
    username = username_key(typed)
    by_name = _by_key(typed, group.members)
    return [
        member
        for member in group.members
        if member in by_name or (member.username and username_key(member.username) == username)
    ]


def _by_key[T: _Named](typed: str, items: Iterable[T]) -> list[T]:
    key = match_key(typed)
    return [item for item in items if key and match_key(item.name) == key]


def _by_key_or_prefix[T: _Named](typed: str, items: Sequence[T]) -> list[T]:
    """List the items with the same key. If there are none, list those whose key starts with it."""
    key = match_key(typed)
    return _by_key(typed, items) or [
        item for item in items if key and match_key(item.name).startswith(key)
    ]


def _only_one[T: _Named](
    typed: str,
    matches: Sequence[T],
    items: Iterable[T],
    unknown: NameProblemKind,
    *,
    several: NameProblemKind = NameProblemKind.SEVERAL_MATCHES,
) -> T | DraftProblem:
    if not matches:
        return _unknown(typed, items, unknown)
    if len(matches) > 1:
        return DraftProblem(kind=several, input=typed, candidates=_names(matches))
    return matches[0]


def _unknown(typed: str, items: Iterable[_Named], kind: NameProblemKind) -> DraftProblem:
    key = match_key(typed)

    def likeness(name: str) -> float:
        return SequenceMatcher(a=match_key(name), b=key).ratio()

    # Members of several Groups can have the same name.
    names = sorted(dict.fromkeys(_names(items)), key=likeness, reverse=True)
    return DraftProblem(kind=kind, input=typed, candidates=tuple(names[:MOST_CLOSE_NAMES]))


def _names(items: Iterable[_Named]) -> tuple[str, ...]:
    return tuple(item.name for item in items)
