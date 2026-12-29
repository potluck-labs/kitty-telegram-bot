"""What the names in a command mean, by the User's directory."""

from collections.abc import Callable
from uuid import UUID

import pytest

from kitty_bot.channel_api.models import (
    Category,
    Directory,
    DirectoryAccount,
    DirectoryGroup,
    DirectoryMember,
    Id,
)
from kitty_bot.drafts import DraftProblem, NameProblemKind
from kitty_bot.resolver import (
    choose_group,
    choose_group_to_manage,
    find_account,
    find_category,
    find_member,
    find_open_account,
)

type FindAccount = Callable[[Directory, str], DirectoryAccount | DraftProblem]

_ids = iter(range(1, 10_000))


def new_id() -> Id:
    return Id(UUID(int=next(_ids)))


def member(name: str, username: str | None = None, *, is_me: bool = False) -> DirectoryMember:
    return DirectoryMember(
        id=new_id(),
        name=name,
        username=username,
        is_me=is_me,
        is_placeholder=not is_me and username is None,
    )


def group(name: str, *members: DirectoryMember, categories: tuple[str, ...] = ()) -> DirectoryGroup:
    return DirectoryGroup(
        id=new_id(),
        name=name,
        is_personal=name == "Personal",
        has_chat=False,
        members=list(members),
        categories=[Category(id=new_id(), name=category) for category in categories],
    )


def account(
    name: str, *, is_default: bool = False, is_untracked: bool = False, is_closed: bool = False
) -> DirectoryAccount:
    return DirectoryAccount(
        id=new_id(),
        name=name,
        is_default=is_default,
        is_untracked=is_untracked,
        is_closed=is_closed,
    )


def ana() -> DirectoryMember:
    return member("Ana", "ana_berlin", is_me=True)


PERSONAL = group("Personal", ana(), categories=("Groceries", "Eating out", "Household", "Health"))
FLAT = group("Flat 3B", ana(), member("Ben", "ben_k"), member("Cara"))
LISBON = group("Lisbon trip", ana(), member("Ben", "ben_k"))
CASH = account("Cash", is_default=True)
BANK = account("Bank")
REVOLUT = account("Revolut", is_closed=True)
UNTRACKED = account("Untracked", is_untracked=True)


def directory(*groups: DirectoryGroup, accounts: tuple[DirectoryAccount, ...] = ()) -> Directory:
    return Directory(
        user_id=new_id(), time_zone="Europe/Berlin", groups=list(groups), accounts=list(accounts)
    )


ANAS = directory(PERSONAL, FLAT, LISBON, accounts=(CASH, BANK, REVOLUT, UNTRACKED))


@pytest.mark.parametrize("typed", ["eat", "eating-out", "Eating_Out", "EATINGOUT"])
def test_a_category_matches_by_its_key_or_by_a_prefix(typed: str) -> None:
    category = find_category(PERSONAL, typed)

    assert isinstance(category, Category)
    assert category.name == "Eating out"


def test_an_unknown_category_lists_the_closest_ones() -> None:
    many = group(
        "Personal",
        categories=("Rent", "Groceries", "Pets", "Pharmacies", "Gifts", "Travel", "Farm"),
    )

    problem = find_category(many, "pharmacy")

    assert isinstance(problem, DraftProblem)
    assert (problem.kind, problem.input) == (NameProblemKind.UNKNOWN_CATEGORY, "pharmacy")
    assert problem.candidates[:2] == ("Pharmacies", "Farm")
    assert len(problem.candidates) == 5


def test_a_prefix_of_several_categories_lists_them_all() -> None:
    assert find_category(PERSONAL, "h") == DraftProblem(
        kind=NameProblemKind.SEVERAL_MATCHES, input="h", candidates=("Household", "Health")
    )


def test_an_exact_match_wins_over_longer_names() -> None:
    house = group("Personal", categories=("Household", "House", "House repairs"))

    category = find_category(house, "house")

    assert isinstance(category, Category)
    assert category.name == "House"


@pytest.mark.parametrize("typed", ["🏠", "!!!", "-"])
def test_a_name_without_a_letter_or_digit_matches_nothing(typed: str) -> None:
    """Its key is empty, and every key starts with an empty one."""
    only_one = group("Personal", categories=("Groceries",))

    assert find_category(only_one, typed) == DraftProblem(
        kind=NameProblemKind.UNKNOWN_CATEGORY, input=typed, candidates=("Groceries",)
    )
    assert isinstance(find_account(ANAS, typed), DraftProblem)
    assert isinstance(find_member(FLAT, typed), DraftProblem)
    assert isinstance(find_member(FLAT, "@"), DraftProblem)
    assert isinstance(choose_group(ANAS, typed), DraftProblem)


@pytest.mark.parametrize("find", [find_account, find_open_account])
def test_an_account_matches_by_its_key_or_by_a_prefix(find: FindAccount) -> None:
    assert find(ANAS, "bank") == BANK
    assert find(ANAS, "c") == CASH


def test_a_prefix_of_several_accounts_lists_them_all() -> None:
    """The kind says that these are Accounts, because a group chat must not see their names."""
    two = directory(accounts=(CASH, account("Card")))

    assert find_open_account(two, "ca") == DraftProblem(
        kind=NameProblemKind.SEVERAL_ACCOUNTS, input="ca", candidates=("Cash", "Card")
    )


def test_a_closed_account_can_be_named_but_not_recorded_on() -> None:
    assert find_account(ANAS, "revolut") == REVOLUT
    assert find_open_account(ANAS, "rev") == DraftProblem(
        kind=NameProblemKind.CLOSED_ACCOUNT, input="rev", candidates=("Revolut",)
    )


def test_an_unknown_account_lists_the_closest_ones_but_not_untracked_money() -> None:
    problem = find_open_account(ANAS, "revolution")

    assert isinstance(problem, DraftProblem)
    assert (problem.kind, problem.input) == (NameProblemKind.UNKNOWN_ACCOUNT, "revolution")
    assert problem.candidates[0] == "Revolut"
    assert set(problem.candidates) == {"Revolut", "Cash", "Bank"}


def test_untracked_money_is_never_matched() -> None:
    assert find_account(ANAS, "Untracked") == DraftProblem(
        kind=NameProblemKind.UNTRACKED_MONEY,
        input="Untracked",
        candidates=("Cash", "Bank", "Revolut"),
    )
    # Nobody can record on a Closed Account, so the list leaves it out.
    assert find_open_account(ANAS, "untracked") == DraftProblem(
        kind=NameProblemKind.UNTRACKED_MONEY, input="untracked", candidates=("Cash", "Bank")
    )


@pytest.mark.parametrize("typed", ["untracked", "old-cash"])
def test_untracked_money_is_never_matched_under_another_name_either(typed: str) -> None:
    renamed = directory(accounts=(CASH, account("Old cash", is_untracked=True)))

    problem = find_open_account(renamed, typed)

    assert isinstance(problem, DraftProblem)
    assert problem.kind is NameProblemKind.UNTRACKED_MONEY


def test_the_word_untracked_is_no_prefix_of_an_account() -> None:
    savings = account("Untracked savings")
    both = directory(accounts=(UNTRACKED, savings))

    assert isinstance(find_account(both, "untracked"), DraftProblem)
    assert find_account(both, "untracked-s") == savings


@pytest.mark.parametrize("typed", ["ben", "@ben", "BEN", "ben_k", "@Ben_K"])
def test_a_member_is_named_by_member_name_or_username(typed: str) -> None:
    assert find_member(FLAT, typed) == FLAT.members[1]


@pytest.mark.parametrize("typed", ["me", "ME", "@me"])
def test_me_is_the_sender(typed: str) -> None:
    # The backend reserves the name, so only a Username could be `me`.
    with_me = group("Flat 3B", member("Ben", "me"), ana())

    found = find_member(with_me, typed)

    assert isinstance(found, DirectoryMember)
    assert found.is_me


def test_a_prefix_never_selects_a_member() -> None:
    with_jonas = group("Flat 3B", ana(), member("Jonas", "jonas_b"))

    for typed in ("jo", "jona", "jonasb"):
        problem = find_member(with_jonas, typed)
        assert isinstance(problem, DraftProblem)
        assert (problem.kind, problem.input) == (NameProblemKind.UNKNOWN_MEMBER, typed)
        assert problem.candidates == ("Jonas", "Ana")


def test_a_username_that_is_another_members_name_selects_neither() -> None:
    with_clash = group("Flat 3B", ana(), member("Ben", "cara"), member("Cara", "cara_m"))

    for typed in ("cara", "@cara"):
        assert find_member(with_clash, typed) == DraftProblem(
            kind=NameProblemKind.SEVERAL_MATCHES, input=typed, candidates=("Ben", "Cara")
        )
    assert find_member(with_clash, "ben") == with_clash.members[1]
    assert find_member(with_clash, "cara_m") == with_clash.members[2]


def test_a_member_of_another_group_is_unknown_in_this_one() -> None:
    problem = find_member(LISBON, "cara")

    assert isinstance(problem, DraftProblem)
    assert problem.kind is NameProblemKind.UNKNOWN_MEMBER
    assert set(problem.candidates) == {"Ana", "Ben"}


@pytest.mark.parametrize("typed", ["lisbon", "Lisbon trip", "lisbon-trip"])
def test_a_named_group_wins(typed: str) -> None:
    assert choose_group(ANAS, typed) == LISBON
    assert choose_group(ANAS, typed, ["cara"]) == LISBON


def test_the_personal_group_can_be_named() -> None:
    assert choose_group(ANAS, "personal") == PERSONAL
    assert choose_group(ANAS, "personal", ["ben"]) == PERSONAL


def test_an_unknown_group_lists_the_closest_ones() -> None:
    problem = choose_group(ANAS, "lisabon", ["ben"])

    assert isinstance(problem, DraftProblem)
    assert (problem.kind, problem.input) == (NameProblemKind.UNKNOWN_GROUP, "lisabon")
    assert problem.candidates[0] == "Lisbon trip"


def test_two_groups_with_matching_names_are_both_listed() -> None:
    """Group names are not unique, so an exact match can fit several."""
    twins = directory(PERSONAL, group("Flat 3B"), group("flat-3b"), group("Flat 3B old"))

    assert choose_group(twins, "flat3b") == DraftProblem(
        kind=NameProblemKind.SEVERAL_MATCHES, input="flat3b", candidates=("Flat 3B", "flat-3b")
    )


# Ana's own Username and name count as `me`.
@pytest.mark.parametrize("members", [[], ["me"], ["@ana"], ["ana_berlin", "me"]])
def test_without_another_member_it_is_the_personal_group(members: list[str]) -> None:
    assert choose_group(ANAS, None, members) == PERSONAL


@pytest.mark.parametrize("members", [["cara"], ["@ana", "@cara"], ["ben", "me", "cara"]])
def test_other_members_choose_the_one_group_with_all_of_them(members: list[str]) -> None:
    assert choose_group(ANAS, None, members) == FLAT


@pytest.mark.parametrize("members", [["@ben"], ["me", "@ben", "@ben"]])
def test_members_who_share_several_groups_with_the_sender_choose_none(members: list[str]) -> None:
    assert choose_group(ANAS, None, members) == DraftProblem(
        kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL,
        input="@ben",
        candidates=("Flat 3B", "Lisbon trip"),
    )


def test_members_who_are_never_in_one_group_together_choose_none() -> None:
    apart = directory(PERSONAL, FLAT, group("Work", ana(), member("Dan")), group("Club", ana()))

    assert choose_group(apart, None, ["cara", "dan"]) == DraftProblem(
        kind=NameProblemKind.NO_GROUP_HAS_ALL,
        input="cara, dan",
        candidates=("Flat 3B", "Work"),
    )


def test_a_member_who_is_in_no_group_lists_the_closest_members() -> None:
    assert choose_group(ANAS, None, ["ben", "karo"]) == DraftProblem(
        kind=NameProblemKind.UNKNOWN_MEMBER, input="karo", candidates=("Cara", "Ana", "Ben")
    )
    # A sender can have only the Personal Group.
    assert choose_group(directory(PERSONAL), None, ["@ben", "me"]) == DraftProblem(
        kind=NameProblemKind.UNKNOWN_MEMBER, input="@ben", candidates=("Ana",)
    )


def test_another_member_with_the_senders_name_is_not_taken_for_the_sender() -> None:
    """Ana joined second there, so the other Ana has the plain name."""
    namesake = group("Work", member("Ana B.", "ana_berlin", is_me=True), member("Ana"))

    assert choose_group(directory(PERSONAL, namesake), None, ["ana"]) == DraftProblem(
        kind=NameProblemKind.SEVERAL_GROUPS_HAVE_ALL, input="ana", candidates=("Personal", "Work")
    )


TWIN = group("flat-3b", ana())


@pytest.mark.parametrize(
    ("groups", "typed", "chosen"),
    [
        pytest.param([PERSONAL, FLAT], None, FLAT, id="one Group"),
        pytest.param([PERSONAL, FLAT, LISBON], "flat3b", FLAT, id="in: with a match"),
        pytest.param([PERSONAL, FLAT, LISBON], "lis", LISBON, id="in: with a prefix"),
        pytest.param([PERSONAL, FLAT, LISBON], "personal", PERSONAL, id="in:personal"),
        pytest.param([PERSONAL], "personal", PERSONAL, id="in:personal and no other Group"),
        pytest.param(
            [PERSONAL, FLAT, LISBON],
            None,
            DraftProblem(
                kind=NameProblemKind.SEVERAL_GROUPS,
                input="",
                candidates=("Flat 3B", "Lisbon trip"),
            ),
            id="several",
        ),
        pytest.param(
            [PERSONAL],
            None,
            DraftProblem(kind=NameProblemKind.ONLY_PERSONAL_GROUP, input=""),
            id="none",
        ),
        pytest.param(
            [PERSONAL, FLAT, TWIN],
            "flat3b",
            DraftProblem(
                kind=NameProblemKind.SEVERAL_MATCHES,
                input="flat3b",
                candidates=("Flat 3B", "flat-3b"),
            ),
            id="in: with two matches",
        ),
        pytest.param(
            [PERSONAL, FLAT],
            "lisbon",
            DraftProblem(
                kind=NameProblemKind.UNKNOWN_GROUP,
                input="lisbon",
                candidates=("Personal", "Flat 3B"),
            ),
            id="in: with no match",
        ),
    ],
)
def test_the_group_that_a_command_manages(
    groups: list[DirectoryGroup], typed: str | None, chosen: DirectoryGroup | DraftProblem
) -> None:
    assert choose_group_to_manage(directory(*groups), typed) == chosen
