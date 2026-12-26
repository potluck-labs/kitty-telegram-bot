"""When a Transaction happened, read from the value of `on:`."""

import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import tzdata

from kitty_bot.drafts import DraftProblem, ExpenseDraft
from kitty_bot.happened_at import DateProblem, DateProblemKind, read_happened_at
from tests.harness.commands import parse_command
from tests.harness.contract import document
from tests.harness.tables import read_table

CONTRACT_TEXT: str = document()["info"]["description"]
# 15:00 in Berlin.
SENT_AT = datetime.fromisoformat("2026-11-20T14:00:00Z")


@pytest.mark.parametrize(
    ("text", "moment"),
    [
        ("yesterday", "2026-11-19T11:00:00Z"),
        ("today", "2026-11-20T11:00:00Z"),
        ("today 09:15", "2026-11-20T08:15:00Z"),
        ("2026-11-02", "2026-11-02T11:00:00Z"),
        ("02.11", "2026-11-02T11:00:00Z"),
        ("02.11.", "2026-11-02T11:00:00Z"),
        ("02.11.2026", "2026-11-02T11:00:00Z"),
        ("02/11", "2026-11-02T11:00:00Z"),
        ("02/11/2026", "2026-11-02T11:00:00Z"),
        ("18.11 18:30", "2026-11-18T17:30:00Z"),
        ("18.11. 18:30", "2026-11-18T17:30:00Z"),
        ("2026-11-18 18:30", "2026-11-18T17:30:00Z"),
        ("18/11/2026 18:30", "2026-11-18T17:30:00Z"),
        ("20.11 15:00", "2026-11-20T14:00:00Z"),
        # Any white space can stand before the time.
        ("18.11  18:30", "2026-11-18T17:30:00Z"),
        ("18.11\t18:30", "2026-11-18T17:30:00Z"),
        ("18.11\N{NO-BREAK SPACE}18:30", "2026-11-18T17:30:00Z"),
        # With no year, a date after today is last year's.
        ("25.12", "2025-12-25T11:00:00Z"),
        ("21.11", "2025-11-21T11:00:00Z"),
        ("21/11 18:30", "2025-11-21T17:30:00Z"),
        ("29.02.2024", "2024-02-29T11:00:00Z"),
    ],
)
def test_a_date_becomes_a_moment_in_utc(text: str, moment: str) -> None:
    happened_at = read_happened_at(text, SENT_AT, "Europe/Berlin")

    assert happened_at == datetime.fromisoformat(moment)
    assert isinstance(happened_at, datetime)
    assert happened_at.tzinfo is UTC


@pytest.mark.parametrize(
    ("text", "sent_at", "moment"),
    [
        # 00:30 on 1 December in Berlin.
        ("yesterday", "2026-11-30T23:30:00Z", "2026-11-30T11:00:00Z"),
        # 00:30 on 1 January 2027 in Berlin.
        ("01.01 00:15", "2026-12-31T23:30:00Z", "2026-12-31T23:15:00Z"),
        # 2025 has no 29 February, but it is still to come in January, so 2024 counts.
        ("29.02", "2025-01-15T12:00:00Z", "2024-02-29T11:00:00Z"),
    ],
)
def test_the_day_and_the_year_are_the_ones_in_the_senders_zone(
    text: str, sent_at: str, moment: str
) -> None:
    happened_at = read_happened_at(text, datetime.fromisoformat(sent_at), "Europe/Berlin")

    assert happened_at == datetime.fromisoformat(moment)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("25.12.2026", DateProblemKind.IN_FUTURE),
        ("20.11 18:00", DateProblemKind.IN_FUTURE),
        ("today 15:01", DateProblemKind.IN_FUTURE),
        ("11/20", DateProblemKind.NO_SUCH_DATE),
        ("11/20/2026", DateProblemKind.NO_SUCH_DATE),
        ("31.04", DateProblemKind.NO_SUCH_DATE),
        ("29.02", DateProblemKind.NO_SUCH_DATE),
        ("0000-01-01", DateProblemKind.NO_SUCH_DATE),
        # In UTC, this is before the first year that Python has.
        ("0001-01-01 00:00", DateProblemKind.NO_SUCH_DATE),
        ("18.11 24:00", DateProblemKind.NO_SUCH_DATE),
        ("", DateProblemKind.NOT_A_DATE),
        ("tomorrow", DateProblemKind.NOT_A_DATE),
        ("18:30", DateProblemKind.NOT_A_DATE),
        ("18.11 ", DateProblemKind.NOT_A_DATE),
        ("18.11 6pm", DateProblemKind.NOT_A_DATE),
        ("18.11 18:30:00", DateProblemKind.NOT_A_DATE),
        ("18.11.26", DateProblemKind.NOT_A_DATE),
        ("18/11/", DateProblemKind.NOT_A_DATE),
        ("18.11/2026", DateProblemKind.NOT_A_DATE),
        ("18.11\n", DateProblemKind.NOT_A_DATE),
        ("٢٦.03", DateProblemKind.NOT_A_DATE),
    ],
)
def test_a_wrong_date_is_a_problem_with_its_input(text: str, kind: DateProblemKind) -> None:
    assert read_happened_at(text, SENT_AT, "Europe/Berlin") == DateProblem(kind, text)


@pytest.mark.parametrize("space", ["  ", "\t", "\N{NO-BREAK SPACE}"])
def test_any_white_space_typed_before_the_time_reaches_the_date(space: str) -> None:
    draft = parse_command(f"/expense 12 groceries on:18.11{space}14:30 at:lidl")

    assert isinstance(draft, ExpenseDraft)
    assert draft.on is not None
    happened_at = read_happened_at(draft.on, SENT_AT, "Europe/Berlin")
    assert happened_at == datetime.fromisoformat("2026-11-18T13:30:00Z")


def test_today_with_no_time_is_in_the_future_before_noon() -> None:
    # 09:00 in Berlin.
    sent_at = datetime.fromisoformat("2026-11-20T08:00:00Z")

    assert read_happened_at("today", sent_at, "Europe/Berlin") == DateProblem(
        DateProblemKind.IN_FUTURE, "today"
    )


def test_the_repr_of_a_problem_leaves_out_what_was_typed() -> None:
    assert "11/20" not in repr(read_happened_at("11/20", SENT_AT, "Europe/Berlin"))


def test_a_draft_can_carry_a_date_problem() -> None:
    problem = DraftProblem.of(DateProblem(DateProblemKind.NO_SUCH_DATE, "11/20"))
    draft = ExpenseDraft(problems=(problem,))

    assert problem == DraftProblem(kind=DateProblemKind.NO_SUCH_DATE, input="11/20")
    assert ExpenseDraft.model_validate_json(draft.model_dump_json()) == draft
    assert "no_such_date" in repr(draft)
    assert "11/20" not in repr(draft)


@pytest.mark.parametrize("row", read_table(CONTRACT_TEXT, "Dates"))
def test_a_local_date_and_time_is_the_moment_in_the_contract(row: dict[str, str]) -> None:
    sent_at = datetime.fromisoformat("2027-01-01T00:00:00Z")

    happened_at = read_happened_at(row["Local date and time"], sent_at, row["Time zone"])

    assert happened_at == datetime.fromisoformat(row["Moment (UTC)"])


@pytest.mark.parametrize(
    ("text", "moment"),
    [
        # Clocks went from 02:00 to 03:00, so this is 03:30 in summer time.
        ("2026-03-29 02:30", "2026-03-29T01:30:00Z"),
        # Clocks went from 03:00 back to 02:00. The first 02:30 is in summer time.
        ("2026-10-25 02:30", "2026-10-25T00:30:00Z"),
    ],
    ids=["a time that doesn't exist moves forward", "a time that happens twice is the first"],
)
def test_a_time_on_the_day_clocks_change(text: str, moment: str) -> None:
    assert read_happened_at(text, SENT_AT, "Europe/Berlin") == datetime.fromisoformat(moment)


def test_the_time_zone_data_is_the_release_that_the_backend_uses() -> None:
    release = re.search(r"IANA time zone data release (\w+)", CONTRACT_TEXT)

    assert release is not None
    assert release[1] == tzdata.IANA_VERSION


def test_the_bot_never_reads_the_time_zone_data_of_the_system(tmp_path: Path) -> None:
    # A system that has Tokyo's data under the name of Berlin.
    tokyo = Path(tzdata.__file__).parent / "zoneinfo" / "Asia" / "Tokyo"
    (tmp_path / "Europe").mkdir()
    (tmp_path / "Europe" / "Berlin").write_bytes(tokyo.read_bytes())
    script = (
        "from datetime import datetime\n"
        "from kitty_bot.happened_at import read_happened_at\n"
        "sent_at = datetime.fromisoformat('2026-11-20T14:00:00Z')\n"
        "print(read_happened_at('yesterday', sent_at, 'Europe/Berlin'))\n"
    )

    # A new process, because Python reads PYTHONTZPATH once, when it starts.
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        env=os.environ | {"PYTHONTZPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )

    assert done.stdout == "2026-11-19 11:00:00+00:00\n"
