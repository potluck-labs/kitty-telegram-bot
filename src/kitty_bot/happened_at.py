"""Turns the value of `on:` into the moment a Transaction happened (ADR 0014)."""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

# The day always comes before the month, so `11/20` is day 11 of month 20.
_DATES = (
    re.compile(r"(?P<year>[0-9]{4})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"),
    re.compile(r"(?P<day>[0-9]{2})\.(?P<month>[0-9]{2})(?:\.(?P<year>[0-9]{4})?)?"),
    re.compile(r"(?P<day>[0-9]{2})/(?P<month>[0-9]{2})(?:/(?P<year>[0-9]{4}))?"),
)
_TIME = re.compile(r"([0-9]{2}):([0-9]{2})")


class DateProblemKind(StrEnum):
    NOT_A_DATE = "not_a_date"
    # The form is right, but no calendar or clock has it, as in `11/20` or `18.11 24:00`.
    NO_SUCH_DATE = "no_such_date"
    IN_FUTURE = "in_future"


@dataclass(frozen=True)
class DateProblem:
    """Why the bot can't use a date. `repr` leaves the input out, so no log line shows it."""

    kind: DateProblemKind
    input: str = field(repr=False)


def read_happened_at(text: str, sent_at: datetime, time_zone: str) -> datetime | DateProblem:
    """Read the value of `on:` as a moment in UTC.

    `sent_at` is the send time of the Telegram message. `time_zone` is the sender's IANA zone.
    """
    zone = ZoneInfo(time_zone)
    day_text, *time_text = re.split(r"\s+", text, maxsplit=1)
    try:
        day = _read_day(day_text, today=sent_at.astimezone(zone).date())
        local_time = _read_time(time_text[0]) if time_text else time(12)
        if day is None or local_time is None:
            return DateProblem(DateProblemKind.NOT_A_DATE, text)
        # `fold` is 0. So a time that clocks skip moves forward by the gap, and a time that
        # happens twice is the first one.
        happened_at = datetime.combine(day, local_time, zone).astimezone(UTC)
    except ValueError, OverflowError:
        return DateProblem(DateProblemKind.NO_SUCH_DATE, text)
    if happened_at > sent_at:
        return DateProblem(DateProblemKind.IN_FUTURE, text)
    return happened_at


def _read_day(text: str, today: date) -> date | None:
    """Return None for another form. Raise ValueError for a day that no calendar has."""
    if text == "today":
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    match = next((match for form in _DATES if (match := form.fullmatch(text))), None)
    if match is None:
        return None
    month, day = int(match["month"]), int(match["day"])
    if match["year"] is not None:
        return date(int(match["year"]), month, day)
    is_after_today = (month, day) > (today.month, today.day)
    return date(today.year - is_after_today, month, day)


def _read_time(text: str) -> time | None:
    """Return None for another form. Raise ValueError for a time that no clock has."""
    match = _TIME.fullmatch(text)
    return time(int(match[1]), int(match[2])) if match else None
