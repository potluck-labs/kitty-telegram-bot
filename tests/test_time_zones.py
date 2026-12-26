"""Which time zone a typed name means."""

from string import ascii_lowercase

import pytest

from kitty_bot.drafts import DraftProblem, NameProblemKind
from kitty_bot.time_zones import find_time_zone


@pytest.mark.parametrize(
    ("typed", "zone"),
    [
        ("lisbon", "Europe/Lisbon"),
        ("Europe/Lisbon", "Europe/Lisbon"),
        ("europe/lisbon", "Europe/Lisbon"),
        ("New_York", "America/New_York"),
        ("new york", "America/New_York"),
        ("santiago", "America/Santiago"),
    ],
)
def test_a_time_zone_matches_by_its_city_or_its_full_name(typed: str, zone: str) -> None:
    assert find_time_zone(typed) == zone


@pytest.mark.parametrize(
    ("typed", "zone"), [("lisb", "Europe/Lisbon"), ("europe/lis", "Europe/Lisbon")]
)
def test_a_time_zone_matches_by_a_prefix_that_only_it_has(typed: str, zone: str) -> None:
    assert find_time_zone(typed) == zone


def test_an_exact_match_wins_over_longer_names() -> None:
    """`bahia` is also a prefix of `America/Bahia_Banderas`."""
    assert find_time_zone("bahia") == "America/Bahia"


def test_a_prefix_of_several_time_zones_lists_them_all() -> None:
    assert find_time_zone("san") == DraftProblem(
        kind=NameProblemKind.SEVERAL_MATCHES,
        input="san",
        candidates=(
            "America/Argentina/San_Juan",
            "America/Argentina/San_Luis",
            "America/Santa_Isabel",
            "America/Santarem",
            "America/Santiago",
            "America/Santo_Domingo",
            "Europe/San_Marino",
        ),
    )


@pytest.mark.parametrize(
    ("typed", "zone"),
    [
        # tzdata has `America/Buenos_Aires` too, as an old name of the same zone.
        ("buenos-aires", "America/Argentina/Buenos_Aires"),
        ("buenos", "America/Argentina/Buenos_Aires"),
        ("istanbul", "Europe/Istanbul"),
        ("nicosia", "Asia/Nicosia"),
        # The full name of the second one still finds it.
        ("Europe/Nicosia", "Europe/Nicosia"),
    ],
)
def test_a_city_that_one_zone_has_under_two_names_is_one_match(typed: str, zone: str) -> None:
    assert find_time_zone(typed) == zone


@pytest.mark.parametrize("typed", ["lisboa", "Europe/Lisboa"])
def test_an_unknown_time_zone_lists_the_closest_ones(typed: str) -> None:
    problem = find_time_zone(typed)

    assert isinstance(problem, DraftProblem)
    assert (problem.kind, problem.input) == (NameProblemKind.UNKNOWN_TIME_ZONE, typed)
    assert problem.candidates[0] == "Europe/Lisbon"
    assert len(problem.candidates) == 5


@pytest.mark.parametrize("typed", ["🏠", "!!!", "/"])
def test_a_name_without_a_letter_or_digit_matches_nothing(typed: str) -> None:
    problem = find_time_zone(typed)

    assert isinstance(problem, DraftProblem)
    assert problem.kind == NameProblemKind.UNKNOWN_TIME_ZONE


@pytest.mark.parametrize(
    "typed",
    [
        "+01:00",
        "-3",
        "+0530",
        "\N{MINUS SIGN}3",
        "UTC+1",
        "GMT-3",
        "utc+05:30",
        "Etc/GMT+1",
        "UTC",
        "UTC +1",
        "GMT - 3",
        "+ 1",
        "UTC+5,5",
        "utc +5.75",
        "-3.5",
    ],
)
def test_a_utc_offset_is_a_problem(typed: str) -> None:
    assert find_time_zone(typed) == DraftProblem(kind=NameProblemKind.UTC_OFFSET, input=typed)


def test_only_zones_named_by_area_and_location_are_candidates() -> None:
    """No zone such as `Etc/GMT+1`, `UTC`, `US/Pacific`, or `Cuba` is a candidate."""
    found = [find_time_zone(letter) for letter in ascii_lowercase]
    candidates = {
        name for problem in found if not isinstance(problem, str) for name in problem.candidates
    }

    assert {name.partition("/")[0] for name in candidates} == {
        "Africa",
        "America",
        "Antarctica",
        "Arctic",
        "Asia",
        "Atlantic",
        "Australia",
        "Europe",
        "Indian",
        "Pacific",
    }
    assert "Etc/GMT+1" not in candidates
    assert "UTC" not in candidates
