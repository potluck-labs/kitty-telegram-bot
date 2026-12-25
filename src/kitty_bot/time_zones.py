"""Finds the IANA time zone that a typed name means, in the pinned `tzdata` package."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from importlib import resources

from kitty_bot.drafts import DraftProblem, NameProblemKind
from kitty_bot.match_key import match_key
from kitty_bot.resolver import MOST_CLOSE_NAMES

_AREAS = frozenset(
    {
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
)
# Hours, with minutes as in `5:30` or `0530`, or with decimals as in `5.5` or `5,5`.
_HOURS = r"[0-9]{1,2}(?::?[0-9]{2}|[.,][0-9]{1,2})?"
# `UTC` and `GMT` alone are the offset zero. A phone can type a minus sign instead of a hyphen.
_UTC_OFFSET = re.compile(
    rf"(?:etc/)?(?:utc|gmt)(?: ?[+\-\u2212]? ?{_HOURS})?|[+\-\u2212] ?{_HOURS}", re.IGNORECASE
)


@dataclass(frozen=True)
class _Zone:
    name: str
    city_key: str
    full_key: str
    # The current name of the zone, when this is an old or a second name for the same city.
    same_city_as: str | None


def _read_zones() -> tuple[_Zone, ...]:
    data = resources.files("tzdata")
    names = data.joinpath("zones").read_text("utf-8").split()
    # A line such as `L Europe/Istanbul Asia/Istanbul` makes the second name a link to the first.
    lines = data.joinpath("zoneinfo", "tzdata.zi").read_text("utf-8").splitlines()
    links = {link: target for _, target, link in (li.split() for li in lines if li[:2] == "L ")}
    zones = []
    for name in sorted(names):
        area, _, location = name.partition("/")
        if area not in _AREAS or not location:
            continue
        target = links.get(name)
        is_same_city = target is not None and _city_key(target) == _city_key(name)
        zones.append(
            _Zone(name, _city_key(name), match_key(name), target if is_same_city else None)
        )
    return tuple(zones)


def _city_key(name: str) -> str:
    return match_key(name.rpartition("/")[2])


_ZONES = _read_zones()


def find_time_zone(typed: str) -> str | DraftProblem:
    """Find a zone by its city, such as `lisbon`, or by its full name, such as `Europe/Lisbon`.

    An exact match wins, and otherwise a unique prefix does.
    """
    if _UTC_OFFSET.fullmatch(typed):
        return DraftProblem(kind=NameProblemKind.UTC_OFFSET, input=typed)
    key = match_key(typed)
    matches = _once_per_city(
        [zone for zone in _ZONES if key in (zone.city_key, zone.full_key)]
        or [
            zone
            for zone in _ZONES
            if key and (zone.city_key.startswith(key) or zone.full_key.startswith(key))
        ]
    )
    if len(matches) == 1:
        return matches[0]
    if matches:
        return DraftProblem(
            kind=NameProblemKind.SEVERAL_MATCHES, input=typed, candidates=tuple(matches)
        )
    return DraftProblem(
        kind=NameProblemKind.UNKNOWN_TIME_ZONE, input=typed, candidates=_closest(key)
    )


def _once_per_city(zones: list[_Zone]) -> list[str]:
    """Give the names, without a second name for a city whose current name is there too."""
    names = {zone.name for zone in zones}
    return [zone.name for zone in zones if zone.same_city_as not in names]


def _closest(key: str) -> tuple[str, ...]:
    # The matcher keeps what it learns about `b`, so only `a` changes from zone to zone.
    matcher = SequenceMatcher(b=key)

    def likeness(zone: _Zone) -> float:
        ratios = []
        for zone_key in (zone.city_key, zone.full_key):
            matcher.set_seq1(zone_key)
            ratios.append(matcher.ratio())
        return max(ratios)

    names = _once_per_city(sorted(_ZONES, key=likeness, reverse=True))
    return tuple(names[:MOST_CLOSE_NAMES])
